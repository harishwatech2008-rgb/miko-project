"""Asynchronous conversational brain orchestrator for Project Miko."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThread, Signal

from src.brain.ollama_client import (
    OllamaClient,
    OllamaError,
    build_system_prompt,
    parse_brain_response,
)
from src.memory.extractor import extract_user_facts
from src.personality.mood import MoodEngine, MoodReaction, MoodState

if TYPE_CHECKING:
    from src.memory.store import MemoryStore


@dataclass(slots=True, frozen=True)
class BrainReply:
    """Completed conversational turn returned to the UI."""

    user_text: str
    reaction: MoodReaction
    used_llm: bool
    model_name: str | None = None
    fallback_reason: str | None = None


class _HealthCheckWorker(QThread):
    """Checks Ollama connectivity and available models off the Qt GUI thread."""

    completed = Signal(bool, list, str)

    def __init__(self, client: OllamaClient) -> None:
        super().__init__()
        self._client = client

    def run(self) -> None:
        try:
            models = self._client.list_models()
            self.completed.emit(True, models, "")
        except OllamaError as exc:
            self.completed.emit(False, [], str(exc))
        except Exception as exc:  # noqa: BLE001
            self.completed.emit(False, [], str(exc))


class _ChatWorker(QThread):
    """Runs an Ollama /api/chat request off the Qt GUI thread."""

    succeeded = Signal(int, str, str)
    failed = Signal(int, str, str)

    def __init__(
        self,
        request_id: int,
        user_text: str,
        model: str,
        messages: list[dict[str, str]],
        client: OllamaClient,
    ) -> None:
        super().__init__()
        self._request_id = request_id
        self._user_text = user_text
        self._model = model
        self._messages = messages
        self._client = client

    def run(self) -> None:
        try:
            content = self._client.chat(model=self._model, messages=self._messages)
            self.succeeded.emit(self._request_id, self._user_text, content)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self._request_id, self._user_text, str(exc))


class MikoBrain(QObject):
    """Coordinates local Ollama LLM chat with safe fallback to MoodEngine."""

    thinking_started = Signal()
    reply_ready = Signal(object)  # BrainReply
    status_changed = Signal()

    MAX_HISTORY_TURNS = 6  # 12 messages (user + assistant)

    def __init__(
        self,
        mood_engine: MoodEngine,
        logger: logging.Logger,
        enabled: bool = True,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5:3b",
        timeout_seconds: float = 25.0,
        memory_store: MemoryStore | None = None,
    ) -> None:
        super().__init__()
        self._mood = mood_engine
        self._logger = logger
        self._enabled = enabled
        self._model = model
        self._client = OllamaClient(base_url=base_url, timeout_seconds=timeout_seconds)
        self._memory = memory_store

        self._ollama_online: bool | None = None
        self._available_models: list[str] = []
        self._last_error: str | None = None

        self._history: deque[dict[str, str]] = deque(maxlen=self.MAX_HISTORY_TURNS * 2)
        if self._memory is not None:
            for rec in self._memory.recent_conversations(limit=self.MAX_HISTORY_TURNS * 2):
                self._history.append({"role": rec.role, "content": rec.content})

        self._request_counter = 0
        self._active_workers: set[QThread] = set()
        self._shutting_down = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def model(self) -> str:
        return self._model

    @property
    def base_url(self) -> str:
        return self._client.base_url

    @property
    def ollama_online(self) -> bool | None:
        return self._ollama_online

    @property
    def available_models(self) -> list[str]:
        return list(self._available_models)

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def status_summary(self) -> str:
        """Return a concise UI status string for the context menu."""
        if not self._enabled:
            return "Disabled (Local Mood Mode)"
        if self._ollama_online is True:
            return f"Connected ({self._model})"
        if self._ollama_online is False:
            return "Offline (Fallback Mode)"
        return f"Ready ({self._model}, unchecked)"

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._request_counter += 1  # invalidate any in-flight request
        self.status_changed.emit()

    def set_model(self, model_name: str) -> None:
        cleaned = model_name.strip()
        if cleaned:
            self._model = cleaned
            self.status_changed.emit()

    def clear_history(self) -> None:
        """Reset multi-turn conversation memory for the current session and DB."""
        self._history.clear()
        if self._memory is not None:
            self._memory.clear_conversations()

    def check_connection_async(self) -> None:
        """Probe Ollama /api/tags in a background QThread."""
        if self._shutting_down:
            return
        worker = _HealthCheckWorker(self._client)
        worker.completed.connect(self._on_health_checked)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.add(worker)
        worker.start()

    def _extract_and_store_facts(self, user_text: str) -> None:
        if self._memory is None or not user_text:
            return
        for fact in extract_user_facts(user_text):
            self._memory.remember_fact(
                fact.key,
                fact.fact_text,
                category=fact.category,
                importance=fact.importance,
            )

    def _record_turn(self, user_text: str, reaction: MoodReaction, used_llm: bool) -> None:
        if not user_text:
            return
        self._history.append({"role": "user", "content": user_text})
        self._history.append({"role": "assistant", "content": reaction.line})
        if self._memory is not None:
            self._memory.append_conversation("user", user_text, mood_label=reaction.mood_label)
            self._memory.append_conversation(
                "assistant",
                reaction.line,
                mood_label=reaction.mood_label,
                expression=reaction.expression,
                used_llm=used_llm,
            )
            self._memory.record_interaction("chat")
            self._memory.save_mood_state(self._mood.state)

    def ask(
        self,
        user_text: str,
        *,
        screen_summary: str | None = None,
        wellbeing_summary: str | None = None,
    ) -> None:
        """Process a user chat message via Ollama if enabled, else immediate fallback."""
        if self._shutting_down:
            return

        cleaned = user_text.strip()
        if cleaned:
            self._extract_and_store_facts(cleaned)

        if not cleaned or not self._enabled or self._ollama_online is False:
            reaction = self._mood.respond_to_message(cleaned, memory=self._memory)
            self._record_turn(cleaned, reaction, used_llm=False)
            reason = None if self._enabled else "AI Brain disabled"
            if self._enabled and self._ollama_online is False:
                reason = self._last_error or "Ollama offline"
            self.reply_ready.emit(
                BrainReply(
                    user_text=cleaned,
                    reaction=reaction,
                    used_llm=False,
                    fallback_reason=reason,
                )
            )
            return

        self._request_counter += 1
        req_id = self._request_counter
        messages = self._build_messages(
            cleaned,
            self._mood.state,
            screen_summary=screen_summary,
            wellbeing_summary=wellbeing_summary,
        )

        self.thinking_started.emit()
        worker = _ChatWorker(
            request_id=req_id,
            user_text=cleaned,
            model=self._model,
            messages=messages,
            client=self._client,
        )
        worker.succeeded.connect(self._on_chat_succeeded)
        worker.failed.connect(self._on_chat_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.add(worker)
        worker.start()

    def _build_messages(
        self,
        user_text: str,
        mood: MoodState,
        *,
        screen_summary: str | None = None,
        wellbeing_summary: str | None = None,
    ) -> list[dict[str, str]]:
        memories: list[str] = []
        stats_summary: str | None = None
        if self._memory is not None:
            memories = [f.fact_text for f in self._memory.search_relevant_facts(user_text, limit=5)]
            stats = self._memory.get_stats()
            stats_summary = (
                f"pets={stats.pet_count}, treats={stats.treat_count}, chats={stats.chat_count}"
            )
        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": build_system_prompt(
                    mood,
                    memories=memories,
                    stats_summary=stats_summary,
                    screen_summary=screen_summary,
                    wellbeing_summary=wellbeing_summary,
                ),
            },
        ]
        messages.extend(self._history)
        messages.append({"role": "user", "content": user_text})
        return messages

    def _cleanup_worker(self, worker: QThread) -> None:
        self._active_workers.discard(worker)
        worker.deleteLater()

    def _on_health_checked(self, online: bool, models: list, error: str) -> None:
        self._ollama_online = online
        self._available_models = [str(m) for m in models]
        self._last_error = error or None
        if online:
            self._logger.info(
                "Ollama online at %s (%d models: %s)",
                self._client.base_url,
                len(self._available_models),
                ", ".join(self._available_models[:5]) or "none pulled yet",
            )
            if self._available_models and self._model not in self._available_models:
                # Keep configured model if base prefix matches (e.g. qwen2.5:3b vs qwen2.5:3b-instruct)
                if not any(m.startswith(self._model) for m in self._available_models):
                    self._logger.info(
                        "Configured model %r not found in Ollama; available: %s",
                        self._model,
                        self._available_models,
                    )
        else:
            self._logger.info("Ollama offline (%s); using local fallback personality.", error)
        self.status_changed.emit()

    def _on_chat_succeeded(self, request_id: int, user_text: str, raw_content: str) -> None:
        if self._shutting_down or request_id != self._request_counter or not self._enabled:
            return

        self._ollama_online = True
        self._last_error = None
        try:
            parsed = parse_brain_response(
                raw_content,
                fallback_expression=self._mood.preferred_idle_expression(),
            )
        except OllamaError as exc:
            self._on_chat_failed(request_id, user_text, str(exc))
            return

        # Apply subtle natural mood engagement for conversational turns
        self._mood.state.affection += 0.03
        self._mood.state.curiosity += 0.03
        if parsed.expression == "angry":
            self._mood.state.annoyance += 0.08
        elif parsed.expression in ("blushing", "joyful", "excited", "happy_wink"):
            self._mood.state.annoyance = max(0.0, self._mood.state.annoyance - 0.1)
        self._mood.state.clamp_all()

        reaction = MoodReaction(
            expression=parsed.expression,
            line=parsed.reply,
            mood_label=self._mood.state.summary_label(),
            duration_sec=3.2,
            action_hint=parsed.action_hint,
        )
        self._record_turn(user_text, reaction, used_llm=True)
        self.status_changed.emit()
        self.reply_ready.emit(
            BrainReply(
                user_text=user_text,
                reaction=reaction,
                used_llm=True,
                model_name=self._model,
            )
        )

    def _on_chat_failed(self, request_id: int, user_text: str, error_msg: str) -> None:
        if self._shutting_down or request_id != self._request_counter:
            return

        self._ollama_online = False
        self._last_error = error_msg
        self._logger.warning("Ollama unavailable (%s); falling back to MoodEngine.", error_msg)

        reaction = self._mood.respond_to_message(user_text, memory=self._memory)
        self._record_turn(user_text, reaction, used_llm=False)

        self.status_changed.emit()
        self.reply_ready.emit(
            BrainReply(
                user_text=user_text,
                reaction=reaction,
                used_llm=False,
                fallback_reason=error_msg,
            )
        )

    def shutdown(self) -> None:
        """Invalidate pending callbacks and wait cleanly for all active workers."""
        self._shutting_down = True
        self._request_counter += 1
        for worker in list(self._active_workers):
            if worker.isRunning():
                worker.wait(5000)
            self._active_workers.discard(worker)
