"""Non-destructive asset extraction and black-background removal for Project Miko.

Reads from:
  - assets/expressions/miko_expressions_sheet.jpg
  - assets/body_parts/miko_body_parts_sheet.jpg

Writes transparent RGBA PNGs to:
  - assets/processed/expressions/
  - assets/processed/body_parts/

Never modifies files in assets/original/, assets/body_parts/, or assets/expressions/.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image


EXPRESSION_NAMES: tuple[str, ...] = (
    "01_happy_wink",
    "02_neutral",
    "03_surprised",
    "04_angry",
    "05_sad",
    "06_sleepy",
    "07_joyful",
    "08_excited_stars",
    "09_crying",
    "10_blushing",
    "11_curious",
    "12_begging_hearts",
)


def remove_black_background(
    rgb: np.ndarray,
    bg_threshold: int = 18,
    strip_dark_red_bokeh: bool = False,
) -> Image.Image:
    """Remove connected exterior black background and feather 1px edge fringe.

    Uses exterior flood-fill so dark interior pupils, eyelashes, and outlines
    inside the character silhouette are preserved.
    """
    h, w, _ = rgb.shape
    lum = rgb.max(axis=2)
    is_dark = lum <= bg_threshold
    if strip_dark_red_bokeh:
        r_minus_b = rgb[:, :, 0].astype(np.int16) - rgb[:, :, 2].astype(np.int16)
        is_dark = is_dark | ((r_minus_b > 2) & (lum < 165))

    bg_mask = np.zeros((h, w), dtype=bool)
    queue: deque[tuple[int, int]] = deque()

    for x in range(w):
        if is_dark[0, x] and not bg_mask[0, x]:
            bg_mask[0, x] = True
            queue.append((0, x))
        if is_dark[h - 1, x] and not bg_mask[h - 1, x]:
            bg_mask[h - 1, x] = True
            queue.append((h - 1, x))
    for y in range(h):
        if is_dark[y, 0] and not bg_mask[y, 0]:
            bg_mask[y, 0] = True
            queue.append((y, 0))
        if is_dark[y, w - 1] and not bg_mask[y, w - 1]:
            bg_mask[y, w - 1] = True
            queue.append((y, w - 1))

    while queue:
        cy, cx = queue.popleft()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and not bg_mask[ny, nx] and is_dark[ny, nx]:
                bg_mask[ny, nx] = True
                queue.append((ny, nx))

    alpha = np.where(bg_mask, 0, 255).astype(np.uint8)
    out_rgb = rgb.copy().astype(np.float32)

    fg = ~bg_mask
    touches_bg = np.zeros((h, w), dtype=bool)
    touches_bg[1:, :] |= fg[1:, :] & bg_mask[:-1, :]
    touches_bg[:-1, :] |= fg[:-1, :] & bg_mask[1:, :]
    touches_bg[:, 1:] |= fg[:, 1:] & bg_mask[:, :-1]
    touches_bg[:, :-1] |= fg[:, :-1] & bg_mask[:, 1:]

    edge_fringe = touches_bg & (lum < 42)
    if np.any(edge_fringe):
        frac = np.clip((lum[edge_fringe].astype(np.float32) - bg_threshold) / 26.0, 0.15, 1.0)
        alpha[edge_fringe] = (frac * 255.0).astype(np.uint8)
        out_rgb[edge_fringe] = np.clip(out_rgb[edge_fringe] / frac[:, None], 0.0, 255.0)

    rgba = np.dstack([out_rgb.astype(np.uint8), alpha])
    return Image.fromarray(rgba, mode="RGBA")


def filter_stray_islands(
    img: Image.Image,
    keep_only_largest: bool = False,
    min_area_ratio: float = 0.12,
    min_island_area: int = 25,
) -> Image.Image:
    """Remove stray neighboring slivers from cropped RGBA sprites.

    When keep_only_largest is False, small disconnected components (< min_area_ratio
    of the main component) that touch the crop border are discarded while floating
    interior icons (e.g., '?' or anger mark) are preserved.
    """
    arr = np.array(img)
    fg = arr[:, :, 3] > 0
    h, w = fg.shape
    visited = np.zeros((h, w), dtype=bool)
    components: list[tuple[list[tuple[int, int]], bool]] = []

    for y in range(h):
        for x in range(w):
            if fg[y, x] and not visited[y, x]:
                q: deque[tuple[int, int]] = deque([(y, x)])
                visited[y, x] = True
                pixels: list[tuple[int, int]] = []
                touches_edge = False
                while q:
                    cy, cx = q.popleft()
                    pixels.append((cy, cx))
                    if cy == 0 or cy == h - 1 or cx == 0 or cx == w - 1:
                        touches_edge = True
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and not visited[ny, nx]:
                            visited[ny, nx] = True
                            q.append((ny, nx))
                components.append((pixels, touches_edge))

    if not components:
        return img

    largest_len = max(len(c[0]) for c in components)
    for pixels, touches_edge in components:
        area = len(pixels)
        if area == largest_len:
            continue
        drop = (
            keep_only_largest
            or (touches_edge and area < largest_len * min_area_ratio)
            or area < min_island_area
        )
        if drop:
            ys, xs = zip(*pixels)
            arr[list(ys), list(xs), 3] = 0

    return Image.fromarray(arr, mode="RGBA")


def crop_to_alpha_bbox(img: Image.Image, padding: int = 4) -> Image.Image:
    """Tightly crop an RGBA image around its non-transparent pixels with padding."""
    alpha = np.array(img)[:, :, 3]
    ys, xs = np.where(alpha > 0)
    if len(xs) == 0 or len(ys) == 0:
        return img
    x0 = max(0, int(xs.min()) - padding)
    y0 = max(0, int(ys.min()) - padding)
    x1 = min(img.width, int(xs.max()) + 1 + padding)
    y1 = min(img.height, int(ys.max()) + 1 + padding)
    return img.crop((x0, y0, x1, y1))


def find_min_energy_seam_horizontal(
    lum: np.ndarray, approx_y: int, window: int = 16
) -> np.ndarray:
    """Find a smooth minimum-brightness horizontal seam near approx_y.

    Curves naturally between overlapping chins, hair tufts, and ear tips so
    adjacent expression cells do not clip into each other.
    """
    h, w = lum.shape
    y_start = max(0, approx_y - window)
    y_end = min(h, approx_y + window + 1)
    band = lum[y_start:y_end, :].astype(np.float32)
    band_h = band.shape[0]

    dp = np.zeros_like(band)
    back = np.zeros((band_h, w), dtype=np.int32)
    dp[:, 0] = band[:, 0]

    for x in range(1, w):
        prev = dp[:, x - 1]
        for y in range(band_h):
            best_py = y
            best_cost = prev[y]
            if y > 0 and prev[y - 1] + 2.0 < best_cost:
                best_cost = prev[y - 1] + 2.0
                best_py = y - 1
            if y + 1 < band_h and prev[y + 1] + 2.0 < best_cost:
                best_cost = prev[y + 1] + 2.0
                best_py = y + 1
            dp[y, x] = band[y, x] + best_cost
            back[y, x] = best_py

    seam = np.empty(w, dtype=np.int32)
    cur_y = int(np.argmin(dp[:, w - 1]))
    for x in range(w - 1, -1, -1):
        seam[x] = y_start + cur_y
        cur_y = int(back[cur_y, x])
    return seam


def find_min_energy_seam_vertical(
    lum: np.ndarray, approx_x: int, window: int = 20
) -> np.ndarray:
    """Find a smooth minimum-brightness vertical seam near approx_x."""
    return find_min_energy_seam_horizontal(lum.T, approx_x, window=window)


def extract_expressions(src_path: Path, out_dir: Path) -> dict[str, dict[str, object]]:
    """Slice the 3x4 expression sheet into 12 clean transparent PNG files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rgb = np.array(Image.open(src_path).convert("RGB"))
    h, w, _ = rgb.shape
    lum = rgb.max(axis=2)

    row_seams = [
        np.zeros(w, dtype=np.int32),
        find_min_energy_seam_horizontal(lum, h // 3, window=18),
        find_min_energy_seam_horizontal(lum, (2 * h) // 3, window=18),
        np.full(w, h, dtype=np.int32),
    ]
    col_seams = [
        np.zeros(h, dtype=np.int32),
        find_min_energy_seam_vertical(lum, w // 4, window=24),
        find_min_energy_seam_vertical(lum, w // 2, window=24),
        find_min_energy_seam_vertical(lum, (3 * w) // 4, window=24),
        np.full(h, w, dtype=np.int32),
    ]

    metadata: dict[str, dict[str, object]] = {}
    idx = 0
    for r in range(3):
        for c in range(4):
            name = EXPRESSION_NAMES[idx]
            idx += 1
            top_seam = row_seams[r]
            bot_seam = row_seams[r + 1]
            left_seam = col_seams[c]
            right_seam = col_seams[c + 1]

            y0 = int(top_seam.min())
            y1 = int(bot_seam.max())
            x0 = int(left_seam.min())
            x1 = int(right_seam.max())

            yy_crop = np.arange(y0, y1)[:, None]
            xx_crop = np.arange(x0, x1)[None, :]
            cell_mask = (
                (yy_crop >= top_seam[None, x0:x1])
                & (yy_crop < bot_seam[None, x0:x1])
                & (xx_crop >= left_seam[y0:y1, None])
                & (xx_crop < right_seam[y0:y1, None])
            )
            cell_rgb = np.where(cell_mask[:, :, None], rgb[y0:y1, x0:x1], 0)
            rgba = remove_black_background(
                cell_rgb, bg_threshold=26, strip_dark_red_bokeh=True
            )
            rgba = filter_stray_islands(
                rgba, keep_only_largest=False, min_area_ratio=0.12, min_island_area=200
            )
            rgba = crop_to_alpha_bbox(rgba, padding=4)
            out_file = out_dir / f"{name}.png"
            rgba.save(out_file)
            metadata[name] = {
                "file": out_file.name,
                "width": rgba.width,
                "height": rgba.height,
                "source_cell_box": [x0, y0, x1, y1],
            }
    return metadata


def extract_body_parts(src_path: Path, out_dir: Path) -> dict[str, dict[str, object]]:
    """Extract named body parts from the composite body-parts sheet."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rgb = np.array(Image.open(src_path).convert("RGB"))

    part_boxes: dict[str, tuple[int, int, int, int]] = {
        "body_sitting": (10, 28, 360, 424),
        "head_wink": (360, 2, 764, 348),
        "ear_left": (752, 70, 888, 270),
        "ear_right": (888, 70, 1024, 270),
        "eye_left": (718, 326, 834, 426),
        "eye_right": (904, 326, 1022, 428),
        "nose": (372, 448, 406, 476),
        "mouth_fangs_a": (458, 466, 532, 532),
        "mouth_surprised": (556, 466, 616, 532),
        "mouth_fangs_b": (642, 466, 714, 532),
        "leg_front_left": (8, 498, 160, 786),
        "leg_front_right": (166, 498, 302, 786),
        "leg_hind_left": (302, 544, 470, 822),
        "leg_hind_right": (474, 558, 634, 826),
        "tail": (608, 550, 854, 918),
        "collar": (844, 566, 1014, 646),
        "bell": (888, 648, 962, 720),
        "paw_tag": (872, 716, 974, 832),
        "fur_tuft": (36, 788, 356, 935),
    }

    metadata: dict[str, dict[str, object]] = {}
    for name, (x0, y0, x1, y1) in part_boxes.items():
        crop_rgb = rgb[y0:y1, x0:x1]
        rgba = remove_black_background(crop_rgb, bg_threshold=18)
        rgba = filter_stray_islands(rgba, keep_only_largest=True)
        rgba = crop_to_alpha_bbox(rgba, padding=3)
        out_file = out_dir / f"{name}.png"
        rgba.save(out_file)
        metadata[name] = {
            "file": out_file.name,
            "width": rgba.width,
            "height": rgba.height,
            "source_box": [x0, y0, x1, y1],
        }
    return metadata


def main() -> int:
    """Run extraction for both sheets and save manifest under assets/processed/."""
    project_root = Path(__file__).resolve().parent.parent
    processed_dir = project_root / "assets" / "processed"

    expr_meta = extract_expressions(
        project_root / "assets" / "expressions" / "miko_expressions_sheet.jpg",
        processed_dir / "expressions",
    )
    parts_meta = extract_body_parts(
        project_root / "assets" / "body_parts" / "miko_body_parts_sheet.jpg",
        processed_dir / "body_parts",
    )

    manifest = {
        "expressions": expr_meta,
        "body_parts": parts_meta,
    }
    manifest_path = processed_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(
        f"Extracted {len(expr_meta)} expressions and {len(parts_meta)} body parts -> {processed_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
