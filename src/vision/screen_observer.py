"""Local screen capture, Windows OCR, error detection, and context observer."""

from __future__ import annotations

import logging
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import ImageGrab
from PySide6.QtCore import QObject, QThread, QTimer, Signal

from src.core.process import run_hidden
from src.vision.window_inspector import ActiveWindowInfo, get_active_window_info

_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Traceback \(most recent call last\):.*", re.I),
    re.compile(r"\b(?:SyntaxError|TypeError|NameError|ValueError|ImportError|ModuleNotFoundError|AttributeError|KeyError|IndexError|RuntimeError)\b[^\n]*"),
    re.compile(r"\berror\s*(?:C\d{4}|LNK\d{4})?:[^\n]+", re.I),
    re.compile(r"\bfatal error:[^\n]+", re.I),
    re.compile(r"\bException\b[^\n]{0,120}"),
    re.compile(r"\bundefined reference to\b[^\n]+", re.I),
)


def extract_errors_from_text(text: str) -> list[str]:
    """Extract likely compiler/runtime error lines from OCR screen text."""
    if not text:
        return []
    found: list[str] = []
    for pat in _ERROR_PATTERNS:
        for m in pat.finditer(text):
            line = re.sub(r"\s+", " ", m.group(0)).strip()
            if line and line not in found:
                found.append(line[:180])
            if len(found) >= 5:
                return found
    return found


def run_windows_ocr(image_path: Path) -> str:
    """Run built-in Windows.Media.Ocr on an image file without showing a console."""
    escaped = str(image_path.resolve()).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop'; "
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
        "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
        "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
        "Function Await($WinRtTask, $ResultType) { "
        "$asTask = $asTaskGeneric.MakeGenericMethod($ResultType); "
        "$netTask = $asTask.Invoke($null, @($WinRtTask)); "
        "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
        "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null; "
        f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}')) ([Windows.Storage.StorageFile]); "
        "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
        "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
        "$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
        "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
        "if ($null -eq $engine) { '' } else { "
        "$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]); "
        "$res.Text }"
    )
    proc = run_hidden(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=18)
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


@dataclass(slots=True, frozen=True)
class ScreenContext:
    """Snapshot of what is currently happening on the user's screen."""

    window: ActiveWindowInfo
    ocr_text: str = ""
    detected_errors: list[str] = field(default_factory=list)
    captured_at: float = 0.0
    screenshot_path: Path | None = None

    def summary(self) -> str:
        app = self.window.process_name or self.window.title
        base = f"Active app: {app} ({self.window.category}) — '{self.window.title[:70]}'"
        if self.detected_errors:
            base += f" | Errors visible: {self.detected_errors[0][:100]}"
        elif self.ocr_text:
            snippet = re.sub(r"\s+", " ", self.ocr_text).strip()[:200]
            base += f" | Screen text: {snippet}"
        return base


class _OCRWorker(QThread):
    """Runs Windows OCR off the main Qt UI thread."""

    finished_ocr = Signal(object, str)  # (ActiveWindowInfo, ocr_text)

    def __init__(self, win: ActiveWindowInfo, image_path: Path, delete_after: bool = True) -> None:
        super().__init__()
        self._win = win
        self._image_path = image_path
        self._delete_after = delete_after

    def run(self) -> None:
        text = ""
        try:
            text = run_windows_ocr(self._image_path)
        except Exception:  # noqa: BLE001
            text = ""
        finally:
            if self._delete_after:
                try:
                    self._image_path.unlink(missing_ok=True)
                except OSError:
                    pass
        self.finished_ocr.emit(self._win, text)


class ScreenObserver(QObject):
    """Privacy-aware screen awareness and OCR observer."""

    context_updated = Signal(object)  # ScreenContext
    error_detected = Signal(str)

    def __init__(
        self,
        logger: logging.Logger,
        enabled: bool = True,
        interval_seconds: int = 8,
        auto_ocr: bool = False,
    ) -> None:
        super().__init__()
        self._logger = logger
        self._enabled = enabled
        self._paused = False
        self._auto_ocr = auto_ocr
        self._interval_ms = max(2000, interval_seconds * 1000)
        self._temp_dir = Path(tempfile.mkdtemp(prefix="miko_vis_"))
        self._counter = 0
        self._active_workers: set[_OCRWorker] = set()
        self._shutting_down = False
        self._last_context = ScreenContext(window=get_active_window_info(), captured_at=time.time())
        self._last_reported_error = ""

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        if self._enabled:
            self._timer.start(self._interval_ms)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def last_context(self) -> ScreenContext:
        return self._last_context

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if enabled and not self._paused:
            self._timer.start(self._interval_ms)
        else:
            self._timer.stop()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused or not self._enabled:
            self._timer.stop()
        else:
            self._timer.start(self._interval_ms)

    def set_interval_seconds(self, seconds: int) -> None:
        self._interval_ms = max(2000, seconds * 1000)
        if self._timer.isActive():
            self._timer.start(self._interval_ms)

    def _on_tick(self) -> None:
        if self._paused or not self._enabled or self._shutting_down:
            return
        self.observe_now(run_ocr=self._auto_ocr)

    def observe_now(self, run_ocr: bool = True, keep_screenshot: bool = False) -> ScreenContext:
        """Inspect the active window and optionally capture + OCR the screen."""
        win = get_active_window_info()
        if not run_ocr or self._paused or not self._enabled:
            ctx = ScreenContext(window=win, captured_at=time.time())
            self._last_context = ctx
            self.context_updated.emit(ctx)
            return ctx

        self._counter += 1
        shot_path = self._temp_dir / f"screen_{self._counter}.png"
        try:
            img = ImageGrab.grab(all_screens=False)
            img.save(shot_path, format="PNG")
        except Exception as exc:  # noqa: BLE001
            self._logger.debug("Screen capture skipped: %s", exc)
            ctx = ScreenContext(window=win, captured_at=time.time())
            self._last_context = ctx
            return ctx

        worker = _OCRWorker(win=win, image_path=shot_path, delete_after=not keep_screenshot)
        worker.finished_ocr.connect(self._on_ocr_done)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.add(worker)
        worker.start()
        return self._last_context

    def observe_blocking(self, keep_screenshot: bool = False) -> ScreenContext:
        """Synchronously capture and OCR the current screen (use for explicit user queries)."""
        win = get_active_window_info()
        self._counter += 1
        shot_path = self._temp_dir / f"screen_sync_{self._counter}.png"
        try:
            img = ImageGrab.grab(all_screens=False)
            img.save(shot_path, format="PNG")
            ocr_text = run_windows_ocr(shot_path)
        except Exception as exc:  # noqa: BLE001
            self._logger.debug("Sync screen capture failed: %s", exc)
            ocr_text = ""
        finally:
            if not keep_screenshot:
                shot_path.unlink(missing_ok=True)

        errors = extract_errors_from_text(ocr_text)
        ctx = ScreenContext(
            window=win,
            ocr_text=ocr_text,
            detected_errors=errors,
            captured_at=time.time(),
            screenshot_path=shot_path if keep_screenshot and shot_path.exists() else None,
        )
        self._last_context = ctx
        self.context_updated.emit(ctx)
        return ctx

    def _on_ocr_done(self, win: ActiveWindowInfo, ocr_text: str) -> None:
        if self._shutting_down:
            return
        errors = extract_errors_from_text(ocr_text)
        ctx = ScreenContext(
            window=win,
            ocr_text=ocr_text,
            detected_errors=errors,
            captured_at=time.time(),
        )
        self._last_context = ctx
        self.context_updated.emit(ctx)
        if errors and errors[0] != self._last_reported_error:
            self._last_reported_error = errors[0]
            self.error_detected.emit(errors[0])

    def _cleanup_worker(self, worker: _OCRWorker) -> None:
        self._active_workers.discard(worker)
        worker.deleteLater()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._timer.stop()
        for w in list(self._active_workers):
            if w.isRunning():
                w.wait(4000)
            self._active_workers.discard(w)
        import shutil
        shutil.rmtree(self._temp_dir, ignore_errors=True)
