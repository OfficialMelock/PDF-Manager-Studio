"""Interactive PDF Viewer & Full PDF Editor Engine.

Provides:
- High-DPI page rendering + thumbnail strip + TOC bookmarks
- Extraction of existing text blocks with full original typography (exact PDF font family,
  decimal font size, color, bold/italic, alignment, baseline origin, line height, sampled
  paper background) for seamless, indistinguishable click-to-edit UX
- Extraction of embedded images AND visual graphic/logo/signature regions on scanned PDFs
- 1-Click "Scan erkennen (OCR)" inside the Editor: runs offline Windows 11 OCR on scanned
  pages, embeds exact invisible searchable Unicode text, detects visual graphic/image regions,
  and makes the entire scanned PDF immediately editable
- Full-text search across all pages with exact highlight rectangles
- Seamless edit baking engine:
    * Exact Windows TTF / embedded PDF font rendering via fitz.TextWriter at 0.00pt baseline drift
    * Seamless 4-edge bilinear paper-texture patch for edits over scanned/shaded pages
    * Replace/delete existing PDF text, insert new styled text boxes
    * Replace, move/resize, or remove embedded images & scanned graphic regions + insert new images
    * Translucent highlighter boxes, vector shapes/Tipp-Ex, freehand ink, signatures, true redaction
    * Page-level rotate, blank-page insert, and page delete
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import html as html_mod
import io
import math
import os
import tempfile
import threading
from collections import Counter, deque
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz

from .utils import (
    ensure_writable_output_dir,
    format_bytes,
    get_pdf_info,
    unique_output_path,
)


def list_available_editor_fonts() -> list[dict[str, str]]:
    from .font_matcher import list_available_editor_fonts as _list_fonts
    return _list_fonts()


# ---------------------------------------------------------------------------
# Thread-safe Active Viewer Document Handle Cache (avoids re-parsing on every page!)
# ---------------------------------------------------------------------------
class _ViewerDocCache:
    _IN_MEMORY_LIMIT = 64 * 1024 * 1024  # 64 MB -> load in RAM so Windows never locks the PDF file!

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._key: tuple[str, int, int] | None = None
        self._doc: fitz.Document | None = None

    def get(self, pdf_path: Path) -> tuple[threading.RLock, fitz.Document]:
        rp = str(pdf_path.resolve())
        st = pdf_path.stat()
        key = (rp, st.st_mtime_ns, st.st_size)
        self._lock.acquire()
        try:
            if self._doc is not None and self._key == key and not self._doc.is_closed:
                return self._lock, self._doc
            self._close_unlocked()
            if st.st_size <= self._IN_MEMORY_LIMIT:
                raw = pdf_path.read_bytes()
                doc = fitz.open(stream=raw, filetype="pdf")
            else:
                doc = fitz.open(rp)
            if doc.is_encrypted and not doc.authenticate(""):
                doc.close()
                raise ValueError("Die PDF-Datei ist passwortgeschützt. Bitte entsperre sie zuerst unter „Schutz & Schwärzen“.")
            self._doc = doc
            self._key = key
            return self._lock, doc
        except Exception:
            self._lock.release()
            raise

    def evict(self, pdf_path: Path | None = None) -> None:
        with self._lock:
            if pdf_path is None:
                self._close_unlocked()
            elif self._key is not None:
                try:
                    if str(pdf_path.resolve()).lower() == self._key[0].lower():
                        self._close_unlocked()
                except Exception:
                    self._close_unlocked()

    def _close_unlocked(self) -> None:
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
            self._key = None


_DOC_CACHE = _ViewerDocCache()
atexit.register(_DOC_CACHE.evict)


def _int_color_to_hex(color_int: int) -> str:
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _rgb_tuple_to_hex(rgb: tuple[float, float, float]) -> str:
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    return f"#{r:02x}{g:02x}{b:02x}"


def _hex_to_rgb_float(hex_color: str, fallback: tuple[float, float, float] = (0.08, 0.1, 0.15)) -> tuple[float, float, float]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
        except ValueError:
            pass
    return fallback


def _normalize_extracted_text(text: str) -> str:
    """Normalize non-breaking spaces / soft hyphens emitted by some Windows TTF CMaps back to clean text."""
    return (
        text.replace("\xa0", " ")
        .replace("\xad", "-")
        .replace("\u2010", "-")
        .replace("\u2011", "-")
    )


def _decode_data_url(data_url: str) -> bytes:
    if "," in data_url:
        _, payload = data_url.split(",", 1)
    else:
        payload = data_url
    return base64.b64decode(payload)


# ---------------------------------------------------------------------------
# Fast Pixel Analysis Helpers (Background Sampling, Seamless Paper Patches,
# Scan Ink Sampling & Visual Graphic/Logo Detection)
# ---------------------------------------------------------------------------
def _sample_bg_from_array(
    arr: Any,
    pw: float,
    ph: float,
    page_x0: float,
    page_y0: float,
    bbox_pt: tuple[float, float, float, float],
) -> tuple[tuple[int, int, int], float]:
    """Sample median RGB border color and border std-dev directly from an already-rendered page RGB array."""
    import numpy as np

    H, W = arr.shape[:2]
    sx = W / max(pw, 1.0)
    sy = H / max(ph, 1.0)
    pad_px = max(2, int(round(2.5 * sx)))
    x0 = max(0, int(math.floor((bbox_pt[0] - page_x0) * sx)) - pad_px)
    y0 = max(0, int(math.floor((bbox_pt[1] - page_y0) * sy)) - pad_px)
    x1 = min(W - 1, int(math.ceil((bbox_pt[2] - page_x0) * sx)) + pad_px)
    y1 = min(H - 1, int(math.ceil((bbox_pt[3] - page_y0) * sy)) + pad_px)
    if x1 <= x0 + 2 or y1 <= y0 + 2:
        return (255, 255, 255), 0.0

    top = arr[y0, x0 : x1 + 1]
    bot = arr[y1, x0 : x1 + 1]
    left = arr[y0 : y1 + 1, x0]
    right = arr[y0 : y1 + 1, x1]
    border = np.concatenate([top, bot, left, right], axis=0)
    if border.size == 0:
        return (255, 255, 255), 0.0
    med = np.median(border, axis=0)
    std = float(np.std(border))
    return (int(med[0]), int(med[1]), int(med[2])), std


def _analyze_scan_block_lines(
    arr: Any,
    pw: float,
    ph: float,
    page_x0: float,
    page_y0: float,
    block_bbox_pt: tuple[float, float, float, float],
    line_bboxes_pt: list[tuple[float, float, float, float]],
    lines_text: list[str],
    bg_rgb_255: tuple[int, int, int],
) -> dict[str, Any]:
    """
    Analyze real scanned pixels inside an OCR text block using horizontal ink-band projection
    (so tightly spaced multi-line blocks NEVER bleed into neighboring lines!) to measure:
      - true ink color (median core ink pixels)
      - exact tight snapped ink bounding box (so letters never peek outside the edit box!)
      - exact per-line cap-height/descender-calibrated font size (works on 1-line AND multi-line blocks!)
      - exact per-line baselines & measured vertical line spacing (`line_step_pt`)
      - perimeter-based stroke thickness ratio (`stroke_ratio = 2*area/perim / em_px`),
        which detects Bold vs Regular accurately regardless of line length or empty right margin!
    """
    import numpy as np

    H, W = arr.shape[:2]
    sx = W / max(pw, 1.0)
    sy = H / max(ph, 1.0)
    bg = np.array(bg_rgb_255, dtype=np.float32)

    # Crop full block once with gentle horizontal & vertical search padding
    x0 = max(0, int(math.floor((block_bbox_pt[0] - 4.0 - page_x0) * sx)))
    y0 = max(0, int(math.floor((block_bbox_pt[1] - 3.0 - page_y0) * sy)))
    x1 = min(W, int(math.ceil((block_bbox_pt[2] + 6.5 - page_x0) * sx)))
    y1 = min(H, int(math.ceil((block_bbox_pt[3] + 3.5 - page_y0) * sy)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return {
            "color": "#1a1d24",
            "est_font_size": None,
            "stroke_ratio": 0.09,
            "first_origin": None,
            "line_step_pt": None,
            "snapped_bbox": None,
        }

    crop = arr[y0:y1, x0:x1].astype(np.float32)
    dist = np.linalg.norm(crop - bg, axis=2)

    strong = dist[dist > 26.0]
    if strong.size < 6:
        return {
            "color": "#1a1d24",
            "est_font_size": None,
            "stroke_ratio": 0.09,
            "first_origin": None,
            "line_step_pt": None,
            "snapped_bbox": None,
        }

    p90 = float(np.percentile(strong, 90))
    thresh = max(32.0, p90 * 0.46)
    ink_mask = dist > thresh
    if int(ink_mask.sum()) < 6:
        return {
            "color": "#1a1d24",
            "est_font_size": None,
            "stroke_ratio": 0.09,
            "first_origin": None,
            "line_step_pt": None,
            "snapped_bbox": None,
        }

    # Core ink color (darkest/highest-contrast 40% of strokes across block)
    core_thresh = max(thresh, float(np.percentile(dist[ink_mask], 60)))
    core_px = crop[dist >= core_thresh]
    med_c = np.median(core_px, axis=0) if core_px.size > 0 else np.array([24, 24, 28])
    ink_hex = f"#{int(med_c[0]):02x}{int(med_c[1]):02x}{int(med_c[2]):02x}"

    # Segment real printed text lines via horizontal ink-row projection profile!
    row_counts = ink_mask.sum(axis=1)
    min_r = max(2, int((x1 - x0) * 0.008))
    active = row_counts >= min_r
    if not active.any():
        active = row_counts > 0

    bands: list[tuple[int, int]] = []
    in_band = False
    b_start = 0
    for ry, flag in enumerate(active.tolist()):
        if flag and not in_band:
            b_start = ry
            in_band = True
        elif not flag and in_band:
            if ry - b_start >= 3:
                bands.append((b_start, ry - 1))
            in_band = False
    if in_band and (len(active) - b_start) >= 3:
        bands.append((b_start, len(active) - 1))

    # Merge tiny 1-2px gaps inside a single line (e.g., dot above 'i' or umlaut dots 'äöü'!)
    merged_bands: list[tuple[int, int]] = []
    max_dot_gap = max(2, int(round(2.4 * sy)))
    for b0, b1 in bands:
        if merged_bands and (b0 - merged_bands[-1][1] - 1) <= max_dot_gap:
            # Only merge if the preceding fragment looks like tiny accent/umlaut dots (<= 3.5pt tall)
            prev_h = merged_bands[-1][1] - merged_bands[-1][0] + 1
            cur_h = b1 - b0 + 1
            if prev_h <= int(round(3.8 * sy)) or cur_h <= int(round(3.8 * sy)):
                merged_bands[-1] = (merged_bands[-1][0], b1)
                continue
        merged_bands.append((b0, b1))

    # Keep only bands that fall within the block's expected lines (drop stray 1-line slivers from adjacent paragraphs)
    expected_n = max(1, len(lines_text))
    if len(merged_bands) > expected_n:
        # Match each OCR line center to its closest ink band!
        chosen: list[tuple[int, int]] = []
        for lb in line_bboxes_pt[:expected_n]:
            mid_px = ((0.5 * (lb[1] + lb[3]) - page_y0) * sy) - y0
            best = min(merged_bands, key=lambda bd: abs(0.5 * (bd[0] + bd[1]) - mid_px))
            if best not in chosen:
                chosen.append(best)
        if chosen:
            chosen.sort(key=lambda bd: bd[0])
            merged_bands = chosen

    est_pts: list[float] = []
    stroke_ratios: list[float] = []
    baselines_pt: list[float] = []

    snap_x0_px = x1 - x0
    snap_x1_px = 0
    snap_y0_px = y1 - y0
    snap_y1_px = 0
    first_x0_pt: float | None = None

    for idx_b, (r0, r1) in enumerate(merged_bands):
        band_mask = ink_mask[r0 : r1 + 1, :]
        col_counts = band_mask.sum(axis=0)
        cols = np.where(col_counts >= 1)[0]
        if len(cols) < 2:
            continue
        c0, c1 = int(cols[0]), int(cols[-1])
        sub = band_mask[:, c0 : c1 + 1]
        ink_area = float(sub.sum())
        if ink_area < 6:
            continue

        snap_x0_px = min(snap_x0_px, c0)
        snap_x1_px = max(snap_x1_px, c1)
        snap_y0_px = min(snap_y0_px, r0)
        snap_y1_px = max(snap_y1_px, r1)
        if first_x0_pt is None:
            first_x0_pt = page_x0 + (x0 + c0) / max(sx, 1e-6)

        ln_txt = lines_text[idx_b] if idx_b < len(lines_text) else (lines_text[-1] if lines_text else "A")
        ink_h_px = float(r1 - r0 + 1)
        has_desc = any(ch in ln_txt for ch in "gjpqyQ,;()")
        has_asc = any(ch.isupper() or ch.isdigit() or ch in "bdfhkltÄÖÜß!?" for ch in ln_txt)
        if has_asc and has_desc:
            ratio = 0.92
            desc_frac = 0.21
        elif has_asc:
            ratio = 0.72
            desc_frac = 0.0
        elif has_desc:
            ratio = 0.73
            desc_frac = 0.26
        else:
            ratio = 0.54
            desc_frac = 0.0

        em_px = ink_h_px / ratio
        pt_val = max(6.0, min(52.0, em_px / max(sy, 1e-6)))
        est_pts.append(pt_val)

        real_bot_pt = page_y0 + (y0 + r1 + 1) / max(sy, 1e-6)
        baselines_pt.append(real_bot_pt - pt_val * desc_frac)

        # Perimeter-based stroke width ratio on tight band crop
        p_h = float(np.sum(sub[:, 1:] != sub[:, :-1]))
        p_v = float(np.sum(sub[1:, :] != sub[:-1, :]))
        perim = p_h + p_v
        stroke_px = 2.0 * ink_area / max(perim, 1.0)
        stroke_ratios.append(stroke_px / max(em_px, 1.0))

    est_font_size = round(float(np.median(est_pts)), 1) if est_pts else None
    med_stroke_ratio = float(np.median(stroke_ratios)) if stroke_ratios else 0.09

    line_step_pt = None
    if len(baselines_pt) >= 2 and est_font_size:
        deltas = [
            baselines_pt[k + 1] - baselines_pt[k]
            for k in range(len(baselines_pt) - 1)
            if (baselines_pt[k + 1] - baselines_pt[k]) > est_font_size * 0.75
        ]
        if deltas:
            line_step_pt = round(float(np.median(deltas)), 2)

    snapped_bbox = None
    if snap_x1_px > snap_x0_px and snap_y1_px > snap_y0_px:
        snapped_bbox = [
            round(max(page_x0, page_x0 + (x0 + snap_x0_px) / max(sx, 1e-6) - 1.2), 2),
            round(max(page_y0, page_y0 + (y0 + snap_y0_px) / max(sy, 1e-6) - 1.2), 2),
            round(min(page_x0 + pw, page_x0 + (x0 + snap_x1_px + 1) / max(sx, 1e-6) + 1.6), 2),
            round(min(page_y0 + ph, page_y0 + (y0 + snap_y1_px + 1) / max(sy, 1e-6) + 1.4), 2),
        ]

    first_origin = None
    if baselines_pt and first_x0_pt is not None:
        first_origin = [round(first_x0_pt, 2), round(baselines_pt[0], 2)]

    return {
        "color": ink_hex,
        "est_font_size": est_font_size,
        "stroke_ratio": round(med_stroke_ratio, 4),
        "first_origin": first_origin,
        "line_step_pt": line_step_pt,
        "snapped_bbox": snapped_bbox,
    }


def _sample_background_rgb(page: fitz.Page, rect: fitz.Rect) -> tuple[float, float, float]:
    """Sample the median border pixel color just outside a rect so edits blend cleanly."""
    try:
        import numpy as np

        pr = page.rect
        pad = 2.5
        clip = fitz.Rect(
            max(pr.x0, rect.x0 - pad),
            max(pr.y0, rect.y0 - pad),
            min(pr.x1, rect.x1 + pad),
            min(pr.y1, rect.y1 + pad),
        )
        if clip.width < 2 or clip.height < 2:
            return (1.0, 1.0, 1.0)
        pix = page.get_pixmap(clip=clip, dpi=96, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
        med = np.median(border, axis=0)
        return (float(med[0]) / 255.0, float(med[1]) / 255.0, float(med[2]) / 255.0)
    except Exception:
        return (1.0, 1.0, 1.0)


def _create_seamless_bg_patch(page: fitz.Page, rect: fitz.Rect) -> tuple[bool, bytes | None, tuple[float, float, float]]:
    """
    Analyze the background around `rect` at 150 DPI.
    - If the background is flat/uniform (digital PDF, std-dev < 5.0): returns `(False, None, flat_rgb)`
      so pure vector redaction fill is used (zero raster bloat).
    - If the background is shaded, warm/textured scanned paper, or has a gradient: synthesizes a
      smooth 4-edge bilinear-interpolated paper patch matching the surrounding top/bottom/left/right
      pixels so the erased area blends invisibly into the scan!
    """
    try:
        import numpy as np
        from PIL import Image

        pr = page.rect
        pad = 3.5
        clip = fitz.Rect(
            max(pr.x0, rect.x0 - pad),
            max(pr.y0, rect.y0 - pad),
            min(pr.x1, rect.x1 + pad),
            min(pr.y1, rect.y1 + pad),
        )
        if clip.width < 3 or clip.height < 3:
            return False, None, (1.0, 1.0, 1.0)

        pix = page.get_pixmap(clip=clip, dpi=150, alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        h, w = arr.shape[:2]
        if h < 6 or w < 6:
            return False, None, (1.0, 1.0, 1.0)

        # Sample 2-pixel border strips (filtering out any accidental dark ink touches on the rim via high-luminance median)
        def _clean_strip(strip: np.ndarray) -> np.ndarray:
            # strip shape: (N, 3) -> use luminance upper-half to avoid neighboring ink strokes polluting paper tone
            lum = 0.299 * strip[:, 0] + 0.587 * strip[:, 1] + 0.114 * strip[:, 2]
            p35 = np.percentile(lum, 35)
            good = strip[lum >= p35]
            return good if len(good) >= 2 else strip

        top_raw = arr[0:2, :, :].reshape(-1, 3)
        bot_raw = arr[-2:, :, :].reshape(-1, 3)
        left_raw = arr[:, 0:2, :].reshape(-1, 3)
        right_raw = arr[:, -2:, :].reshape(-1, 3)

        all_border = _clean_strip(np.concatenate([top_raw, bot_raw, left_raw, right_raw], axis=0))
        med = np.median(all_border, axis=0)
        flat_rgb = (float(med[0]) / 255.0, float(med[1]) / 255.0, float(med[2]) / 255.0)
        std_val = float(np.std(all_border))

        # Check if background is uniform flat white/solid color
        if std_val < 4.5 and float(np.max(np.abs(np.median(_clean_strip(top_raw), axis=0) - np.median(_clean_strip(bot_raw), axis=0)))) < 4.0:
            return False, None, flat_rgb

        # Build smooth 4-edge bilinear-interpolated patch from smoothed border rows/cols
        # Compute per-column top/bottom smooth color (windowed median/mean rejecting dark outlier pixels)
        bg_med = med.astype(np.float32)

        def _row_profile(strip_2d: np.ndarray) -> np.ndarray:
            # strip_2d: (2, w, 3) -> pick brighter pixel of the 2 border rows per column
            lum0 = strip_2d[0].mean(axis=1)
            lum1 = strip_2d[1].mean(axis=1)
            pick = np.where((lum0 >= lum1)[:, None], strip_2d[0], strip_2d[1]).astype(np.float32)
            # Replace dark ink touches (>25 away from paper median) with paper median
            d = np.linalg.norm(pick - bg_med, axis=1)
            pick[d > 26.0] = bg_med
            # Smooth horizontally with simple box blur
            k = max(3, min(15, w // 6))
            kernel = np.ones(k, dtype=np.float32) / k
            out = np.empty_like(pick)
            for c in range(3):
                out[:, c] = np.convolve(np.pad(pick[:, c], k // 2, mode="edge"), kernel, mode="valid")[:w]
            return out

        def _col_profile(strip_2d: np.ndarray) -> np.ndarray:
            # strip_2d: (h, 2, 3)
            lum0 = strip_2d[:, 0].mean(axis=1)
            lum1 = strip_2d[:, 1].mean(axis=1)
            pick = np.where((lum0 >= lum1)[:, None], strip_2d[:, 0], strip_2d[:, 1]).astype(np.float32)
            d = np.linalg.norm(pick - bg_med, axis=1)
            pick[d > 26.0] = bg_med
            k = max(3, min(11, h // 4))
            kernel = np.ones(k, dtype=np.float32) / k
            out = np.empty_like(pick)
            for c in range(3):
                out[:, c] = np.convolve(np.pad(pick[:, c], k // 2, mode="edge"), kernel, mode="valid")[:h]
            return out

        top_p = _row_profile(arr[0:2, :, :])     # (w, 3)
        bot_p = _row_profile(arr[-2:, :, :])     # (w, 3)
        left_p = _col_profile(arr[:, 0:2, :])    # (h, 3)
        right_p = _col_profile(arr[:, -2:, :])   # (h, 3)

        ty = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
        tx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]

        # Coons patch interpolation (exact match at all 4 edges + all 4 corners!)
        horiz = (1.0 - tx) * left_p[:, None, :] + tx * right_p[:, None, :]
        vert = (1.0 - ty) * top_p[None, :, :] + ty * bot_p[None, :, :]
        c00 = 0.5 * (top_p[0] + left_p[0])
        c10 = 0.5 * (top_p[-1] + right_p[0])
        c01 = 0.5 * (bot_p[0] + left_p[-1])
        c11 = 0.5 * (bot_p[-1] + right_p[-1])
        corners = (
            (1.0 - tx) * (1.0 - ty) * c00
            + tx * (1.0 - ty) * c10
            + (1.0 - tx) * ty * c01
            + tx * ty * c11
        )
        patch = np.clip(horiz + vert - corners, 0, 255).astype(np.uint8)

        # Crop inner region corresponding to `rect` inside `clip`
        ix0 = max(0, int(round((rect.x0 - clip.x0) / max(clip.width, 1e-6) * w)))
        iy0 = max(0, int(round((rect.y0 - clip.y0) / max(clip.height, 1e-6) * h)))
        ix1 = min(w, int(round((rect.x1 - clip.x0) / max(clip.width, 1e-6) * w)))
        iy1 = min(h, int(round((rect.y1 - clip.y0) / max(clip.height, 1e-6) * h)))
        if ix1 - ix0 >= 2 and iy1 - iy0 >= 2:
            patch = patch[iy0:iy1, ix0:ix1]

        im = Image.fromarray(patch, mode="RGB")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return True, buf.getvalue(), flat_rgb
    except Exception:
        return False, None, (1.0, 1.0, 1.0)


def _detect_scanned_graphic_regions(
    arr: Any,
    pw: float,
    ph: float,
    page_x0: float,
    page_y0: float,
    text_bboxes_pt: list[list[float]],
    page_idx: int,
) -> list[dict[str, Any]]:
    """
    Fast pure-NumPy visual detector for non-text graphic/logo/photo/signature regions
    on scanned pages (excludes OCR text areas and thin ruled form/table lines).
    Takes ~15-25 ms per page and needs zero external CV libraries.
    """
    import numpy as np
    from PIL import Image

    H, W = arr.shape[:2]
    if H < 40 or W < 40:
        return []

    # Downsample to a fast ~240px-wide working grid for connected-component clustering
    grid_w = min(240, W)
    grid_h = max(40, int(round(H * (grid_w / W))))
    small = np.array(Image.fromarray(arr, mode="RGB").resize((grid_w, grid_h), Image.Resampling.BILINEAR), dtype=np.float32)

    # Estimate page paper background from outer margins (median color)
    margins = np.concatenate([
        small[:4, :, :].reshape(-1, 3),
        small[-4:, :, :].reshape(-1, 3),
        small[:, :4, :].reshape(-1, 3),
        small[:, -4:, :].reshape(-1, 3),
    ], axis=0)
    paper_bg = np.median(margins, axis=0)
    diff = np.linalg.norm(small - paper_bg, axis=2)

    # Also detect strong chromatic saturation (colored logos, stamps, blue signatures, photos!)
    cmax = np.max(small, axis=2)
    cmin = np.min(small, axis=2)
    chroma = cmax - cmin

    fg = (diff > 32.0) | ((chroma > 28.0) & (diff > 18.0))

    # Ignore 3% outer scanner border shadows
    bx = max(2, int(grid_w * 0.025))
    by = max(2, int(grid_h * 0.025))
    fg[:by, :] = False
    fg[-by:, :] = False
    fg[:, :bx] = False
    fg[:, -bx:] = False

    # Mask out all detected text bounding boxes (with slight padding)
    sx = grid_w / max(pw, 1.0)
    sy = grid_h / max(ph, 1.0)
    for tb in text_bboxes_pt:
        tx0 = max(0, int(math.floor((tb[0] - page_x0) * sx)) - 2)
        ty0 = max(0, int(math.floor((tb[1] - page_y0) * sy)) - 2)
        tx1 = min(grid_w, int(math.ceil((tb[2] - page_x0) * sx)) + 2)
        ty1 = min(grid_h, int(math.ceil((tb[3] - page_y0) * sy)) + 2)
        fg[ty0:ty1, tx0:tx1] = False

    # Suppress thin horizontal/vertical table & form grid lines (keep filled/rich graphic areas)
    # A pixel belongs to a 1px horizontal line if it has empty space above & below; drop isolated 1px lines
    if grid_h > 6 and grid_w > 6:
        # Horizontal line suppression: row with >50% continuous fg pixels & thin vertically
        row_sum = fg.sum(axis=1)
        for ry in np.where(row_sum > grid_w * 0.45)[0]:
            above = fg[ry - 1] if ry > 0 else np.zeros(grid_w, dtype=bool)
            below = fg[ry + 1] if ry + 1 < grid_h else np.zeros(grid_w, dtype=bool)
            thin = ~(above & below)
            fg[ry, thin] = False
        col_sum = fg.sum(axis=0)
        for rx in np.where(col_sum > grid_h * 0.45)[0]:
            left = fg[:, rx - 1] if rx > 0 else np.zeros(grid_h, dtype=bool)
            right = fg[:, rx + 1] if rx + 1 < grid_w else np.zeros(grid_h, dtype=bool)
            thin = ~(left & right)
            fg[thin, rx] = False

    # Dilate by 2 cells so multi-stroke logos/signatures merge into one clean box
    dil = fg.copy()
    for dy in (-2, -1, 0, 1, 2):
        for dx in (-2, -1, 0, 1, 2):
            if dx == 0 and dy == 0:
                continue
            src_y0 = max(0, -dy)
            src_y1 = grid_h - max(0, dy)
            src_x0 = max(0, -dx)
            src_x1 = grid_w - max(0, dx)
            dst_y0 = max(0, dy)
            dst_y1 = grid_h - max(0, -dy)
            dst_x0 = max(0, dx)
            dst_x1 = grid_w - max(0, -dx)
            dil[dst_y0:dst_y1, dst_x0:dst_x1] |= fg[src_y0:src_y1, src_x0:src_x1]

    # Connected components BFS
    visited = np.zeros_like(dil, dtype=bool)
    regions: list[dict[str, Any]] = []
    min_w_pt = 28.0
    min_h_pt = 22.0
    max_area_ratio = 0.65

    ys_fg, xs_fg = np.where(dil)
    for start_y, start_x in zip(ys_fg.tolist(), xs_fg.tolist()):
        if visited[start_y, start_x]:
            continue
        q: deque[tuple[int, int]] = deque([(start_y, start_x)])
        visited[start_y, start_x] = True
        min_x = max_x = start_x
        min_y = max_y = start_y
        orig_ink = 0
        while q:
            cy, cx = q.popleft()
            if fg[cy, cx]:
                orig_ink += 1
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < grid_h and 0 <= nx < grid_w and dil[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))

        # Convert back to PDF points (trim dilation margin by 1 cell)
        gx0 = max(0, min_x + 1)
        gy0 = max(0, min_y + 1)
        gx1 = min(grid_w, max_x)
        gy1 = min(grid_h, max_y)
        if gx1 <= gx0 or gy1 <= gy0:
            continue

        bx0 = page_x0 + (gx0 / grid_w) * pw
        by0 = page_y0 + (gy0 / grid_h) * ph
        bx1 = page_x0 + (gx1 / grid_w) * pw
        by1 = page_y0 + (gy1 / grid_h) * ph
        rw = bx1 - bx0
        rh = by1 - by0
        area_ratio = (rw * rh) / max(pw * ph, 1.0)
        box_cells = max((gx1 - gx0) * (gy1 - gy0), 1)
        fill_density = orig_ink / box_cells

        # Filter out tiny specks, giant full-page shadows, and empty hollow borders
        if rw < min_w_pt or rh < min_h_pt or area_ratio > max_area_ratio:
            continue
        if orig_ink < 18 or fill_density < 0.08:
            continue
        # Reject extreme thin bars/rules (aspect > 16:1)
        aspect = max(rw / max(rh, 1.0), rh / max(rw, 1.0))
        if aspect > 14.0:
            continue

        regions.append({
            "id": f"sb_{page_idx}_{len(regions)}",
            "xref": 0,
            "kind": "scan_region",
            "x_pct": round(max(0.0, (bx0 - page_x0) / pw), 5),
            "y_pct": round(max(0.0, (by0 - page_y0) / ph), 5),
            "w_pct": round(min(1.0, rw / pw), 5),
            "h_pct": round(min(1.0, rh / ph), 5),
            "bbox_pt": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
            "pixel_w": int(round((rw / pw) * W)),
            "pixel_h": int(round((rh / ph) * H)),
        })
        if len(regions) >= 18:
            break

    return regions


# ---------------------------------------------------------------------------
# Document Open, Fast Lazy Thumbnails & Rich Page Inspector
# ---------------------------------------------------------------------------
def open_viewer_document(pdf_path: str | Path, max_thumbs: int = 1, include_first_page: bool = True) -> dict[str, Any]:
    """
    Open a PDF for the Viewer with near-instant startup:
    - Keeps the document open in the thread-safe viewer cache
    - Returns page geometry for ALL pages immediately (<5 ms even on 100-page PDFs)
    - Renders Page 1 (and optionally only the first thumbnail) synchronously so Page 1
      appears on screen immediately while remaining thumbnails stream in asynchronously!
    """
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"PDF nicht gefunden: {p}")

    size = p.stat().st_size
    lock, doc = _DOC_CACHE.get(p)
    try:
        total = len(doc)
        if total == 0:
            raise ValueError("Die PDF-Datei enthält keine Seiten.")

        toc_raw = doc.get_toc() or []
        toc = [{"level": int(t[0]), "title": str(t[1]), "page": max(0, int(t[2]) - 1)} for t in toc_raw[:100]]

        thumbs: list[dict[str, Any]] = []
        scanned_pages = 0
        # Only render up to max_thumbs synchronously (default 1: instant startup!)
        sync_thumbs = max(1, int(max_thumbs)) if max_thumbs > 0 else 0
        for i in range(total):
            pg = doc[i]
            r = pg.rect
            thumb_url = ""
            if i < sync_thumbs:
                scale = min(max(130 / max(r.width, 1.0), 0.16), 1.0)
                pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                thumb_url = f"data:image/jpeg;base64,{base64.b64encode(pix.tobytes('jpeg', jpg_quality=72)).decode('ascii')}"
            needs_ocr = False
            # Fast scan check on first 3 pages only during open (avoid scanning 100 pages synchronously)
            if i < 3:
                has_text = len(pg.get_text("text").strip()) >= 12
                needs_ocr = (not has_text) and (len(pg.get_images()) > 0)
                if needs_ocr:
                    scanned_pages += 1
            thumbs.append({
                "index": i,
                "page_num": i + 1,
                "width_pt": round(r.width, 2),
                "height_pt": round(r.height, 2),
                "thumbnail": thumb_url,
                "needs_ocr": needs_ocr,
            })

        first_page_data_url = ""
        first_page_text_layer: list[dict[str, Any]] = []
        if include_first_page:
            from .utils import extract_page_text_layer
            p0 = doc[0]
            pix0 = p0.get_pixmap(dpi=144, alpha=False)
            first_page_data_url = f"data:image/jpeg;base64,{base64.b64encode(pix0.tobytes('jpeg', jpg_quality=90)).decode('ascii')}"
            first_page_text_layer = extract_page_text_layer(p0)
    finally:
        lock.release()

    return {
        "path": str(p.resolve()),
        "name": p.name,
        "stem": p.stem,
        "size": size,
        "size_formatted": format_bytes(size),
        "total_pages": total,
        "scanned_pages": scanned_pages,
        "toc": toc,
        "thumbs": thumbs,
        "first_page_data_url": first_page_data_url,
        "first_page_text_layer": first_page_text_layer,
    }


def render_viewer_thumbnails(pdf_path: str | Path, start_index: int = 0, count: int = 16) -> dict[str, Any]:
    """Render a lightweight batch of sidebar thumbnails asynchronously from the cached PDF."""
    p = Path(pdf_path)
    if not p.exists():
        return {"items": [], "total": 0}

    items: list[dict[str, Any]] = []
    lock, doc = _DOC_CACHE.get(p)
    try:
        total = len(doc)
        start = max(0, int(start_index))
        end = min(total, start + max(1, min(40, int(count))))
        for i in range(start, end):
            pg = doc[i]
            r = pg.rect
            scale = min(max(130 / max(r.width, 1.0), 0.16), 1.0)
            pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            thumb_url = f"data:image/jpeg;base64,{base64.b64encode(pix.tobytes('jpeg', jpg_quality=70)).decode('ascii')}"
            items.append({"index": i, "thumbnail": thumb_url})
    finally:
        lock.release()
    return {"items": items, "total": total}


def render_viewer_page(
    pdf_path: str | Path,
    page_index: int = 0,
    zoom: float = 1.0,
    include_elements: bool = True,
) -> dict[str, Any]:
    """
    Render one crisp page for the PDF Viewer & Editor (from the cached document handle!),
    plus rich original-typography text-block metadata and image-region boxes when
    `include_elements=True` (skipped in fast read-only Viewer mode!).
    """
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {p}")

    zoom = max(0.5, min(2.6, float(zoom)))
    dpi = min(280, max(110, int(144 * zoom)))

    lock, doc = _DOC_CACHE.get(p)
    try:
        total = len(doc)
        if total == 0:
            raise ValueError("Die PDF-Datei enthält keine Seiten.")
        idx = max(0, min(int(page_index), total - 1))
        page = doc[idx]
        rect = page.rect
        pw = max(rect.width, 1.0)
        ph = max(rect.height, 1.0)

        pix = page.get_pixmap(dpi=dpi, alpha=False)
        img_url = f"data:image/jpeg;base64,{base64.b64encode(pix.tobytes('jpeg', jpg_quality=90)).decode('ascii')}"

        from .utils import extract_page_text_layer
        text_layer = extract_page_text_layer(page)

        text_blocks: list[dict[str, Any]] = []
        image_blocks: list[dict[str, Any]] = []
        is_scanned_without_text = False
        has_ocr_layer = False

        if include_elements:
            import numpy as np
            from .font_matcher import parse_pdf_font_info

            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)

            # Collect exact bounding rects of invisible OCR text traces (render_mode == 3)
            # so hybrid / re-edited pages NEVER misclassify visible vector edits as scan OCR!
            ocr_rects: list[fitz.Rect] = []
            try:
                for tr in page.get_texttrace():
                    if tr.get("type") == 3 and tr.get("bbox"):
                        ocr_rects.append(fitz.Rect(tr["bbox"]))
                has_ocr_layer = len(ocr_rects) > 0
            except Exception:
                has_ocr_layer = False

            img_infos = page.get_image_info(xrefs=True)
            has_fullpage_bg_img = False
            for im_info in img_infos:
                bbox = im_info.get("bbox")
                if bbox:
                    iw = bbox[2] - bbox[0]
                    ih = bbox[3] - bbox[1]
                    if (iw / pw) >= 0.78 and (ih / ph) >= 0.78:
                        has_fullpage_bg_img = True
                        break

            raw_dict = page.get_text("dict")
            b_idx = 0
            text_bboxes_pt: list[list[float]] = []

            for block in raw_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue

                lines_out: list[str] = []
                line_origins: list[tuple[float, float]] = []
                line_bboxes: list[tuple[float, float, float, float]] = []
                font_weights: Counter[tuple[str, int]] = Counter()
                size_weighted_sum = 0.0
                color_weights: Counter[int] = Counter()
                total_chars = 0

                for line in block.get("lines", []):
                    span_texts: list[str] = []
                    first_origin = None
                    for sp in line.get("spans", []):
                        t = _normalize_extracted_text(sp.get("text", ""))
                        if not t:
                            continue
                        span_texts.append(t)
                        stripped = t.strip()
                        if stripped:
                            n_ch = len(stripped)
                            total_chars += n_ch
                            size_weighted_sum += float(sp.get("size", 11.0)) * n_ch
                            font_weights[(str(sp.get("font", "")), int(sp.get("flags", 0)))] += n_ch
                            color_weights[int(sp.get("color", 0))] += n_ch
                            if first_origin is None and sp.get("origin"):
                                first_origin = (float(sp["origin"][0]), float(sp["origin"][1]))
                    joined_line = "".join(span_texts)
                    if joined_line.strip():
                        lines_out.append(joined_line.rstrip())
                        if first_origin is not None:
                            line_origins.append(first_origin)
                        lb = line.get("bbox")
                        if lb:
                            line_bboxes.append((float(lb[0]), float(lb[1]), float(lb[2]), float(lb[3])))

                full_text = "\n".join(lines_out).strip()
                if not full_text:
                    continue

                bx0, by0, bx1, by1 = [float(v) for v in block["bbox"]]
                text_bboxes_pt.append([bx0, by0, bx1, by1])

                dom_font_raw, dom_flags = font_weights.most_common(1)[0][0] if font_weights else ("Helvetica", 0)
                dom_color_int = color_weights.most_common(1)[0][0] if color_weights else 0
                font_info = parse_pdf_font_info(dom_font_raw, dom_flags)

                avg_size = round(size_weighted_sum / max(total_chars, 1), 1)
                color_hex = _int_color_to_hex(dom_color_int)
                is_bold = font_info["bold"]
                is_italic = font_info["italic"]

                if line_origins:
                    origin_pt = [round(line_origins[0][0], 2), round(line_origins[0][1], 2)]
                else:
                    origin_pt = [round(bx0, 2), round(by0 + avg_size * 0.86, 2)]

                line_step_pt = round(avg_size * 1.22, 2)
                if len(line_origins) >= 2:
                    deltas = [
                        line_origins[k + 1][1] - line_origins[k][1]
                        for k in range(len(line_origins) - 1)
                        if (line_origins[k + 1][1] - line_origins[k][1]) > avg_size * 0.65
                    ]
                    if deltas:
                        deltas.sort()
                        line_step_pt = round(deltas[len(deltas) // 2], 2)
                line_height = round(max(1.02, min(1.85, line_step_pt / max(avg_size, 1.0))), 2)

                align = "left"
                if len(line_bboxes) >= 2:
                    block_mid = 0.5 * (bx0 + bx1)
                    left_var = max(abs(lb[0] - bx0) for lb in line_bboxes)
                    right_var = max(abs(lb[2] - bx1) for lb in line_bboxes)
                    mid_var = max(abs(0.5 * (lb[0] + lb[2]) - block_mid) for lb in line_bboxes)
                    if mid_var < left_var * 0.55 and mid_var < 5.0 and left_var > 4.0:
                        align = "center"
                    elif right_var < left_var * 0.5 and right_var < 3.5 and left_var > 6.0:
                        align = "right"

                bg_rgb_255, bg_std = _sample_bg_from_array(arr, pw, ph, rect.x0, rect.y0, (bx0, by0, bx1, by1))
                bg_hex = f"#{bg_rgb_255[0]:02x}{bg_rgb_255[1]:02x}{bg_rgb_255[2]:02x}"

                # Per-block check: only classify as invisible scan OCR if this specific block overlaps a render_mode=3 trace!
                blk_rect = fitz.Rect(bx0, by0, bx1, by1)
                blk_is_invisible_ocr = bool(
                    has_fullpage_bg_img
                    and ocr_rects
                    and any(blk_rect.intersects(orc) for orc in ocr_rects)
                )
                is_scan_text = blk_is_invisible_ocr
                stroke_ratio = 0.0
                if is_scan_text:
                    scan_info = _analyze_scan_block_lines(
                        arr,
                        pw,
                        ph,
                        rect.x0,
                        rect.y0,
                        (bx0, by0, bx1, by1),
                        line_bboxes,
                        lines_out,
                        bg_rgb_255,
                    )
                    color_hex = scan_info["color"]
                    stroke_ratio = float(scan_info["stroke_ratio"])
                    is_bold = stroke_ratio >= 0.106
                    if scan_info["est_font_size"]:
                        avg_size = scan_info["est_font_size"]
                    if scan_info["first_origin"]:
                        origin_pt = scan_info["first_origin"]
                    if scan_info["line_step_pt"] and avg_size > 0:
                        line_step_pt = scan_info["line_step_pt"]
                        line_height = round(max(1.02, min(1.85, line_step_pt / avg_size)), 2)
                    if scan_info["snapped_bbox"]:
                        bx0, by0, bx1, by1 = scan_info["snapped_bbox"]
                        text_bboxes_pt[-1] = [bx0, by0, bx1, by1]
                        bg_rgb_255, bg_std = _sample_bg_from_array(arr, pw, ph, rect.x0, rect.y0, (bx0, by0, bx1, by1))
                        bg_hex = f"#{bg_rgb_255[0]:02x}{bg_rgb_255[1]:02x}{bg_rgb_255[2]:02x}"

                x_pct = max(0.0, (bx0 - rect.x0) / pw)
                y_pct = max(0.0, (by0 - rect.y0) / ph)
                w_pct = min(1.0 - x_pct, max(0.01, (bx1 - bx0) / pw))
                h_pct = min(1.0 - y_pct, max(0.01, (by1 - by0) / ph))

                text_blocks.append({
                    "id": f"tb_{idx}_{b_idx}",
                    "text": full_text,
                    "x_pct": round(x_pct, 5),
                    "y_pct": round(y_pct, 5),
                    "w_pct": round(w_pct, 5),
                    "h_pct": round(h_pct, 5),
                    "bbox_pt": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
                    "origin_pt": origin_pt,
                    "line_step_pt": line_step_pt,
                    "line_height": line_height,
                    "align": align,
                    "font_raw": font_info["font_raw"],
                    "font_family": font_info["font_family"],
                    "font_display": "Scan-Text (Arial)" if is_scan_text else font_info["font_display"],
                    "font_category": font_info["font_category"],
                    "css_family": font_info["css_family"],
                    "font_size": avg_size,
                    "color": color_hex,
                    "bg_color": bg_hex,
                    "bg_textured": bg_std >= 4.5 or has_fullpage_bg_img,
                    "bold": is_bold,
                    "italic": is_italic,
                    "is_scan_text": is_scan_text,
                    "_stroke_ratio": stroke_ratio,
                })
                b_idx += 1

            scan_blks = [b for b in text_blocks if b.get("is_scan_text") and b.get("_stroke_ratio", 0) > 0]
            if len(scan_blks) >= 4:
                srs = sorted(b["_stroke_ratio"] for b in scan_blks)
                body_sr = srs[int(len(srs) * 0.4)]
                bold_thresh = max(0.106, min(0.145, body_sr * 1.15))
                for b in scan_blks:
                    b["bold"] = b["_stroke_ratio"] >= bold_thresh
            for b in text_blocks:
                b.pop("_stroke_ratio", None)

            for im_idx, im_info in enumerate(img_infos):
                bbox = im_info.get("bbox")
                xref = int(im_info.get("xref", 0))
                if not bbox or xref <= 0:
                    continue
                ix0, iy0, ix1, iy1 = bbox
                iw, ih = ix1 - ix0, iy1 - iy0
                if iw < 14 or ih < 14:
                    continue
                is_backdrop = (iw / pw) >= 0.85 and (ih / ph) >= 0.85
                if is_backdrop and (has_ocr_layer or len(text_blocks) >= 3):
                    continue
                image_blocks.append({
                    "id": f"ib_{idx}_{im_idx}",
                    "xref": xref,
                    "kind": "embedded",
                    "x_pct": round(max(0.0, (ix0 - rect.x0) / pw), 5),
                    "y_pct": round(max(0.0, (iy0 - rect.y0) / ph), 5),
                    "w_pct": round(min(1.0, max(0.02, iw / pw)), 5),
                    "h_pct": round(min(1.0, max(0.02, ih / ph)), 5),
                    "bbox_pt": [round(ix0, 2), round(iy0, 2), round(ix1, 2), round(iy1, 2)],
                    "pixel_w": int(im_info.get("width", 0)),
                    "pixel_h": int(im_info.get("height", 0)),
                })

            if has_fullpage_bg_img and (has_ocr_layer or len(text_blocks) >= 2):
                scan_regions = _detect_scanned_graphic_regions(arr, pw, ph, rect.x0, rect.y0, text_bboxes_pt, idx)
                image_blocks.extend(scan_regions)

            is_scanned_without_text = bool(has_fullpage_bg_img and len(text_blocks) <= 2)
    finally:
        lock.release()

    return {
        "page_index": idx,
        "page_num": idx + 1,
        "total_pages": total,
        "width_pt": round(pw, 2),
        "height_pt": round(ph, 2),
        "data_url": img_url,
        "text_layer": text_layer,
        "text_blocks": text_blocks,
        "image_blocks": image_blocks,
        "is_scanned_without_text": is_scanned_without_text,
        "has_ocr_layer": has_ocr_layer,
    }


# ---------------------------------------------------------------------------
# 1-Click Scan -> Editable PDF Engine (OCR + Smart Field Splitting + Regions)
# ---------------------------------------------------------------------------
def _split_ocr_line_into_segments(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """
    Split a horizontal OCR line wherever a large horizontal column/form gap appears
    (> 2.4x median word height) so form labels, values, and table columns become separate clickable fields!
    """
    if len(words) <= 1:
        return [words] if words else []
    sorted_w = sorted(words, key=lambda w: w["x"])
    heights = sorted(w["h"] for w in sorted_w if w["h"] > 1)
    med_h = heights[len(heights) // 2] if heights else 18.0
    gap_thresh = max(med_h * 2.3, 28.0)

    segments: list[list[dict[str, Any]]] = [[sorted_w[0]]]
    for w in sorted_w[1:]:
        prev = segments[-1][-1]
        gap = w["x"] - (prev["x"] + prev["w"])
        if gap > gap_thresh:
            segments.append([w])
        else:
            segments[-1].append(w)
    return segments


def convert_pdf_to_editable(
    pdf_path: str | Path,
    output_dir: Path,
    language_tag: str = "",
    dpi: int = 240,
    force_ocr: bool = False,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """
    Scan an open PDF directly from the Viewer-Editor and convert scanned pages into
    a fully editable, searchable PDF:
      - Runs Windows 11 Offline OCR on pages without text (or all pages if force_ocr=True)
      - Embeds exact invisible Unicode text segments (render_mode=3) so every text field
        becomes clickable in 'Text ändern' AND searchable via Strg+F
      - Counts detected text blocks & non-text visual graphic/logo/photo regions
    """
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"PDF nicht gefunden: {src}")

    import numpy as np
    from .ocr_engine import recognize_png_structured

    target_dir = ensure_writable_output_dir(output_dir)
    out_path = unique_output_path(target_dir, f"{src.stem}_bearbeitbar", ".pdf")
    dpi = max(160, min(320, int(dpi)))

    # Pick crisp Unicode font for the invisible OCR layer
    ocr_ttf = None
    for cand in ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf", "C:/Windows/Fonts/segoeui.ttf"):
        if Path(cand).exists():
            ocr_ttf = cand
            break

    stats = {
        "pages_scanned": 0,
        "pages_already_editable": 0,
        "text_blocks_found": 0,
        "image_regions_found": 0,
        "word_count": 0,
    }

    async def _run() -> None:
        with fitz.open(str(src)) as doc:
            if doc.is_encrypted and not doc.authenticate(""):
                raise ValueError("Die PDF-Datei ist passwortgeschützt.")

            total = len(doc)
            for idx in range(total):
                page = doc[idx]
                if progress_cb:
                    progress_cb(
                        0.06 + 0.86 * (idx / max(total, 1)),
                        f"Analysiere Seite {idx + 1}/{total} (Text, Schriftstil & Bilder)…",
                    )

                existing_text = page.get_text("text").strip()
                if not force_ocr and len(existing_text) >= 30:
                    stats["pages_already_editable"] += 1
                    stats["text_blocks_found"] += sum(1 for b in page.get_text("dict").get("blocks", []) if b.get("type") == 0)
                    stats["image_regions_found"] += len(page.get_images())
                    continue

                pix = page.get_pixmap(dpi=dpi, alpha=False)
                png_bytes = pix.tobytes("png")
                ocr_res = await recognize_png_structured(png_bytes, language_tag=language_tag)
                lines = ocr_res.get("lines", [])
                stats["pages_scanned"] += 1

                rect = page.rect
                pw, ph = max(rect.width, 1.0), max(rect.height, 1.0)
                scale_x = pw / max(pix.width, 1)
                scale_y = ph / max(pix.height, 1)

                fname = "helv"
                if ocr_ttf:
                    page.insert_font(fontname="ocrfont", fontfile=ocr_ttf)
                    fname = "ocrfont"

                text_bboxes_pt: list[list[float]] = []

                for line in lines:
                    segments = _split_ocr_line_into_segments(line.get("words", []))
                    for seg in segments:
                        if not seg:
                            continue
                        seg_x0 = rect.x0 + min(w["x"] for w in seg) * scale_x
                        seg_y0 = rect.y0 + min(w["y"] for w in seg) * scale_y
                        seg_x1 = rect.x0 + max(w["x"] + w["w"] for w in seg) * scale_x
                        seg_y1 = rect.y0 + max(w["y"] + w["h"] for w in seg) * scale_y
                        text_bboxes_pt.append([seg_x0, seg_y0, seg_x1, seg_y1])
                        stats["text_blocks_found"] += 1

                        # Insert word-by-word invisibly at exact coordinates matching full pixel width & height
                        seg_text = " ".join(w["text"] for w in seg if w["text"])
                        seg_h_pt = max(6.0, seg_y1 - seg_y0)
                        has_desc = any(ch in seg_text for ch in "gjpqyQ,;()")
                        est_em_pt = max(6.0, min(56.0, seg_h_pt / (0.92 if has_desc else 0.74)))
                        for wi, w in enumerate(seg):
                            txt = w["text"]
                            if not txt:
                                continue
                            x_pt = rect.x0 + w["x"] * scale_x
                            w_pt = max(2.0, w["w"] * scale_x)
                            # Match horizontal glyph advance to real scanned word width so bbox covers 100% of ink!
                            word_fsize = est_em_pt
                            y_base = rect.y0 + (w["y"] + w["h"] * (0.80 if has_desc else 0.96)) * scale_y
                            suffix = " " if wi < len(seg) - 1 else ""
                            # Fit horizontal scale precisely to OCR word width using morph matrix if needed
                            txt_out = txt + suffix
                            ref_len = fitz.get_text_length(txt, fontname="helv", fontsize=word_fsize)
                            h_scale = max(0.7, min(1.5, w_pt / max(ref_len, 1.0)))
                            morph = (fitz.Point(x_pt, y_base), fitz.Matrix(h_scale, 1.0))
                            page.insert_text(
                                fitz.Point(x_pt, y_base),
                                txt_out,
                                fontsize=word_fsize,
                                fontname=fname,
                                render_mode=3,  # Invisible searchable & clickable text layer
                                morph=morph,
                            )
                            stats["word_count"] += 1

                # Count detected visual graphic/logo/signature regions on this scanned page
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                regions = _detect_scanned_graphic_regions(arr, pw, ph, rect.x0, rect.y0, text_bboxes_pt, idx)
                stats["image_regions_found"] += len(regions)

            if progress_cb:
                progress_cb(0.95, "Speichere bearbeitbare PDF…")
            try:
                doc.subset_fonts()
            except Exception:
                pass
            doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)

    asyncio.run(_run())

    if progress_cb:
        progress_cb(1.0, "Abgeschlossen")

    meta = get_pdf_info(out_path, include_thumbnail=True)
    meta.update(stats)
    return meta


def search_pdf_text(pdf_path: str | Path, query: str) -> dict[str, Any]:
    """Search for text across all pages of a PDF and return exact normalized highlight boxes."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "total": 0, "matches": []}

    matches: list[dict[str, Any]] = []
    lock, doc = _DOC_CACHE.get(Path(pdf_path))
    try:
        for p_idx in range(len(doc)):
            page = doc[p_idx]
            r = page.rect
            pw, ph = max(r.width, 1.0), max(r.height, 1.0)
            hits = page.search_for(q)
            for h_rect in hits:
                matches.append({
                    "page": p_idx,
                    "page_num": p_idx + 1,
                    "x_pct": round(max(0.0, (h_rect.x0 - r.x0) / pw), 5),
                    "y_pct": round(max(0.0, (h_rect.y0 - r.y0) / ph), 5),
                    "w_pct": round(min(1.0, max(0.005, h_rect.width / pw)), 5),
                    "h_pct": round(min(1.0, max(0.005, h_rect.height / ph)), 5),
                })
                if len(matches) >= 300:
                    break
            if len(matches) >= 300:
                break
    finally:
        lock.release()

    return {"query": q, "total": len(matches), "matches": matches}


def load_image_file_as_data_url(image_path: str | Path) -> dict[str, Any]:
    """Read an image file (PNG/JPG/WebP/HEIC/etc.) as a clean PNG data URL for the editor."""
    from PIL import Image, ImageOps

    p = Path(image_path)
    if p.suffix.lower() in {".heic", ".heif", ".avif"}:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception:
            pass
    with Image.open(p) as im:
        work = ImageOps.exif_transpose(im)
        if work.mode not in ("RGB", "RGBA"):
            work = work.convert("RGBA")
        if max(work.size) > 2200:
            work.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        work.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return {
            "name": p.name,
            "width": work.width,
            "height": work.height,
            "aspect": round(work.width / max(work.height, 1), 4),
            "data_url": f"data:image/png;base64,{b64}",
        }


# ---------------------------------------------------------------------------
# Word-Wrapping & Exact-Baseline Typography Renderer
# ---------------------------------------------------------------------------
def _wrap_text_lines(text: str, font: fitz.Font, fontsize: float, max_width: float) -> list[str]:
    """Wrap text cleanly into lines using exact TrueType glyph advance widths."""
    out: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        if max_width <= 0 or font.text_length(para, fontsize=fontsize) <= max_width + 1.0:
            out.append(para)
            continue
        words = para.split(" ")
        cur = words[0]
        for w in words[1:]:
            trial = f"{cur} {w}"
            if font.text_length(trial, fontsize=fontsize) <= max_width + 1.0:
                cur = trial
            else:
                out.append(cur)
                cur = w
        out.append(cur)
    return out


def _draw_matched_text(
    doc: fitz.Document,
    page: fitz.Page,
    box: fitz.Rect,
    text: str,
    fsize: float,
    color_hex: str,
    bold: bool = False,
    italic: bool = False,
    font_raw: str = "",
    font_family: str = "",
    font_category: str = "sans",
    align: str = "left",
    origin_pt: list[float] | None = None,
    line_step_pt: float | None = None,
    line_height: float = 1.22,
    is_single_line_replace: bool = False,
) -> None:
    """
    Render edited or new text using the exact matching Windows TrueType/OpenType font
    (or embedded PDF font) via `fitz.TextWriter`, placing line 0 at the EXACT original
    baseline `(origin_x, origin_y)` for 0.00 pt drift and indistinguishable appearance!
    """
    if not text or not text.strip():
        return

    from .font_matcher import resolve_fitz_font

    rgb = _hex_to_rgb_float(color_hex, (0.08, 0.1, 0.15))
    font = resolve_fitz_font(
        doc=doc,
        page=page,
        font_raw=font_raw,
        font_family=font_family,
        font_category=font_category,
        bold=bold,
        italic=italic,
        text=text,
    )

    # Check if every non-whitespace glyph is present in the matched TTF font; otherwise fall back to htmlbox
    missing_glyphs = any((not ch.isspace()) and (not font.has_glyph(ord(ch))) for ch in text)
    if missing_glyphs:
        escaped = html_mod.escape(text).replace("\n", "<br/>")
        fw = "bold" if bold else "normal"
        fs = "italic" if italic else "normal"
        col = color_hex if (color_hex and color_hex.startswith("#")) else "#111827"
        css_cat = "monospace" if font_category == "mono" else ("serif" if font_category == "serif" else "sans-serif")
        css = (
            f"body {{ font-family: {css_cat}; font-size: {fsize:.1f}pt; color: {col}; "
            f"font-weight: {fw}; font-style: {fs}; line-height: {line_height:.2f}; "
            f"text-align: {align}; margin: 0; padding: 0; }}"
        )
        page.insert_htmlbox(box, escaped, css=css, scale_low=0.5, overlay=True)
        return

    step = float(line_step_pt) if (line_step_pt and line_step_pt > fsize * 0.7) else round(fsize * max(1.05, line_height), 2)

    # For single-line replacements (headings, form fields, prices), allow extending rightward up to the page margin
    # so typing a slightly longer word never wraps onto a second line and collides with text below!
    if is_single_line_replace and "\n" not in text:
        wrap_width = max(box.width, page.rect.x1 - 14.0 - box.x0)
    else:
        wrap_width = max(box.width, 40.0)

    lines = _wrap_text_lines(text, font, fsize, wrap_width)

    if origin_pt and len(origin_pt) == 2:
        start_x = float(origin_pt[0])
        base_y = float(origin_pt[1])
    else:
        start_x = box.x0
        asc = getattr(font, "ascender", 0.85) or 0.85
        base_y = box.y0 + fsize * max(0.75, min(1.0, float(asc)))

    tw = fitz.TextWriter(page.rect, color=rgb)
    for i, line in enumerate(lines):
        if not line:
            continue
        ly = base_y + i * step
        if ly > page.rect.y1 - 4.0:
            break
        lx = start_x
        if align in ("center", "right"):
            lw = font.text_length(line, fontsize=fsize)
            if align == "center":
                lx = box.x0 + max(0.0, (box.width - lw) * 0.5)
            elif align == "right":
                lx = max(box.x0, box.x1 - lw)
        tw.append(fitz.Point(lx, ly), line, font=font, fontsize=fsize)

    tw.write_text(page, overlay=True)


# ---------------------------------------------------------------------------
# Full Non-Destructive Edit Baking Engine
# ---------------------------------------------------------------------------
def save_viewer_edits(
    pdf_path: str | Path,
    edits: list[dict[str, Any]],
    page_ops: list[dict[str, Any]] | None = None,
    output_path: str | Path | None = None,
    output_dir: Path | None = None,
    overwrite_original: bool = False,
) -> dict[str, Any]:
    """
    Bake all interactive editor operations cleanly into a PDF file with exact original-font
    preservation and seamless paper-texture background patching.
    """
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    if overwrite_original:
        ensure_writable_output_dir(src.parent)
        final_path = src
    elif output_path:
        final_path = Path(output_path)
        ensure_writable_output_dir(final_path.parent)
    else:
        target_dir = ensure_writable_output_dir(output_dir or src.parent)
        final_path = unique_output_path(target_dir, f"{src.stem}_bearbeitet", ".pdf")

    # Evict any open cached viewer handle before saving/overwriting so Windows never hits a file lock!
    _DOC_CACHE.evict(final_path)
    if overwrite_original:
        _DOC_CACHE.evict(src)

    fd, tmp_str = tempfile.mkstemp(dir=str(final_path.parent), prefix=".pdfmgr_save_", suffix=".tmp.pdf")
    os.close(fd)
    tmp_path = Path(tmp_str)

    try:
        with fitz.open(str(src)) as doc:
            if doc.is_encrypted and not doc.authenticate(""):
                raise ValueError("PDF ist passwortgeschützt.")

            # Phase 1: Soft destructive replacements (text_replace, image_delete/replace) preserving table lines
            pages_needing_soft_redact: set[int] = set()
            deferred_bg_patches: list[tuple[int, fitz.Rect, bytes]] = []
            deferred_text_inserts: list[tuple[int, fitz.Rect, dict[str, Any]]] = []
            deferred_image_inserts: list[tuple[int, fitz.Rect, bytes, int]] = []
            hard_redacts: list[tuple[int, fitz.Rect]] = []

            for ed in edits or []:
                etype = ed.get("type")
                p_idx = int(ed.get("page", 0))
                if not (0 <= p_idx < len(doc)):
                    continue
                page = doc[p_idx]
                pr = page.rect

                if etype == "text_replace":
                    b = ed["bbox_pt"]
                    orig_rect = fitz.Rect(float(b[0]), float(b[1]), float(b[2]), float(b[3]))
                    is_scan = bool(ed.get("is_scan_text") or ed.get("bg_textured"))
                    pad_l = 2.5 if is_scan else 1.5
                    pad_t = 2.2 if is_scan else 1.2
                    pad_r = 5.5 if is_scan else 2.0
                    pad_b = 2.5 if is_scan else 1.8
                    pad_rect = fitz.Rect(
                        max(pr.x0, orig_rect.x0 - pad_l),
                        max(pr.y0, orig_rect.y0 - pad_t),
                        min(pr.x1, orig_rect.x1 + pad_r),
                        min(pr.y1, orig_rect.y1 + pad_b),
                    )
                    use_patch, patch_bytes, sampled_rgb = _create_seamless_bg_patch(page, pad_rect)
                    if use_patch and patch_bytes:
                        page.add_redact_annot(pad_rect, fill=sampled_rgb)
                        deferred_bg_patches.append((p_idx, pad_rect, patch_bytes))
                    else:
                        bg_rgb = (
                            _hex_to_rgb_float(ed["bg_color"], sampled_rgb)
                            if (ed.get("bg_color") and not ed.get("bg_textured"))
                            else sampled_rgb
                        )
                        page.add_redact_annot(pad_rect, fill=bg_rgb)
                    pages_needing_soft_redact.add(p_idx)

                    new_text = str(ed.get("new_text", ""))
                    if new_text.strip():
                        ex_x1 = max(orig_rect.x1, min(pr.x1 - 8.0, max(orig_rect.x1 + 6.0, orig_rect.x0 + orig_rect.width * 1.15)))
                        ex_y1 = max(orig_rect.y1, min(pr.y1 - 8.0, max(orig_rect.y1 + 24.0, orig_rect.y0 + orig_rect.height * 1.6)))
                        expanded = fitz.Rect(orig_rect.x0, orig_rect.y0, ex_x1, ex_y1)
                        deferred_text_inserts.append((p_idx, expanded, ed))

                elif etype in ("image_delete", "image_replace"):
                    b = ed["bbox_pt"]
                    orig_rect = fitz.Rect(float(b[0]), float(b[1]), float(b[2]), float(b[3]))
                    use_patch, patch_bytes, sampled_rgb = _create_seamless_bg_patch(page, orig_rect)
                    page.add_redact_annot(orig_rect, fill=sampled_rgb)
                    if use_patch and patch_bytes:
                        deferred_bg_patches.append((p_idx, orig_rect, patch_bytes))
                    pages_needing_soft_redact.add(p_idx)
                    if etype == "image_replace" and ed.get("image_data_url"):
                        new_rect = fitz.Rect(
                            pr.x0 + pr.width * float(ed["x_pct"]),
                            pr.y0 + pr.height * float(ed["y_pct"]),
                            pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                            pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                        )
                        deferred_image_inserts.append((p_idx, new_rect, _decode_data_url(ed["image_data_url"]), int(ed.get("rotation", 0))))

                elif etype == "redact":
                    rr = fitz.Rect(
                        pr.x0 + pr.width * float(ed["x_pct"]),
                        pr.y0 + pr.height * float(ed["y_pct"]),
                        pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                        pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                    )
                    hard_redacts.append((p_idx, rr))

            for p_idx in sorted(pages_needing_soft_redact):
                doc[p_idx].apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_PIXELS,
                    graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                )

            # Phase 1.5: Apply seamless paper-gradient patches BEFORE drawing replacement text
            for p_idx, patch_rect, patch_bytes in deferred_bg_patches:
                doc[p_idx].insert_image(patch_rect, stream=patch_bytes, keep_proportion=False, overlay=True)

            # Phase 2: Insert deferred text replacements (matching exact original font & baseline!) & image replacements
            for p_idx, box, ed in deferred_text_inserts:
                orig_text_lines = str(ed.get("orig_text", "")).count("\n") + 1
                _draw_matched_text(
                    doc=doc,
                    page=doc[p_idx],
                    box=box,
                    text=str(ed.get("new_text", "")),
                    fsize=max(5.5, float(ed.get("font_size", 11.0))),
                    color_hex=str(ed.get("color", "#111827")),
                    bold=bool(ed.get("bold", False)),
                    italic=bool(ed.get("italic", False)),
                    font_raw=str(ed.get("font_raw", "")),
                    font_family=str(ed.get("font_family", "")),
                    font_category=str(ed.get("font_category", "sans")),
                    align=str(ed.get("align", "left")),
                    origin_pt=ed.get("origin_pt"),
                    line_step_pt=ed.get("line_step_pt"),
                    line_height=float(ed.get("line_height", 1.22)),
                    is_single_line_replace=(orig_text_lines == 1),
                )

            for p_idx, rect_img, raw_bytes, rot in deferred_image_inserts:
                if rot % 360 != 0:
                    from PIL import Image
                    with Image.open(io.BytesIO(raw_bytes)) as im:
                        rot_im = im.rotate(-(rot % 360), expand=True)
                        b = io.BytesIO()
                        rot_im.save(b, format="PNG")
                        raw_bytes = b.getvalue()
                doc[p_idx].insert_image(rect_img, stream=raw_bytes, keep_proportion=True, overlay=True)

            # Phase 3: Apply all additive edits in exact creation order
            for ed in edits or []:
                etype = ed.get("type")
                p_idx = int(ed.get("page", 0))
                if not (0 <= p_idx < len(doc)):
                    continue
                page = doc[p_idx]
                pr = page.rect

                if etype == "text_add":
                    box = fitz.Rect(
                        pr.x0 + pr.width * float(ed["x_pct"]),
                        pr.y0 + pr.height * float(ed["y_pct"]),
                        pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                        pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                    )
                    if ed.get("bg_color"):
                        sh = page.new_shape()
                        sh.draw_rect(box)
                        sh.finish(color=None, fill=_hex_to_rgb_float(ed["bg_color"], (1.0, 1.0, 1.0)))
                        sh.commit(overlay=True)
                    _draw_matched_text(
                        doc=doc,
                        page=page,
                        box=box,
                        text=str(ed.get("text", "")),
                        fsize=max(5.5, float(ed.get("font_size", 13.0))),
                        color_hex=str(ed.get("color", "#111827")),
                        bold=bool(ed.get("bold", False)),
                        italic=bool(ed.get("italic", False)),
                        font_family=str(ed.get("font_family", "Arial")),
                        font_category=str(ed.get("font_category", "sans")),
                        align=str(ed.get("align", "left")),
                    )

                elif etype == "image_add" and ed.get("image_data_url"):
                    box = fitz.Rect(
                        pr.x0 + pr.width * float(ed["x_pct"]),
                        pr.y0 + pr.height * float(ed["y_pct"]),
                        pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                        pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                    )
                    raw = _decode_data_url(ed["image_data_url"])
                    rot = int(ed.get("rotation", 0)) % 360
                    if rot != 0:
                        from PIL import Image
                        with Image.open(io.BytesIO(raw)) as im:
                            b = io.BytesIO()
                            im.rotate(-rot, expand=True).save(b, format="PNG")
                            raw = b.getvalue()
                    page.insert_image(box, stream=raw, keep_proportion=True, overlay=True)

                elif etype == "highlight":
                    box = fitz.Rect(
                        pr.x0 + pr.width * float(ed["x_pct"]),
                        pr.y0 + pr.height * float(ed["y_pct"]),
                        pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                        pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                    )
                    rgb = _hex_to_rgb_float(str(ed.get("color", "#fde047")), (0.99, 0.88, 0.28))
                    opacity = max(0.15, min(0.65, float(ed.get("opacity", 0.36))))
                    sh = page.new_shape()
                    sh.draw_rect(box)
                    sh.finish(color=None, fill=rgb, fill_opacity=opacity)
                    sh.commit(overlay=True)

                elif etype == "shape":
                    box = fitz.Rect(
                        pr.x0 + pr.width * float(ed["x_pct"]),
                        pr.y0 + pr.height * float(ed["y_pct"]),
                        pr.x0 + pr.width * (float(ed["x_pct"]) + float(ed["w_pct"])),
                        pr.y0 + pr.height * (float(ed["y_pct"]) + float(ed["h_pct"])),
                    )
                    kind = str(ed.get("shape_kind", "rect"))
                    stroke_rgb = _hex_to_rgb_float(str(ed.get("stroke_color", "#6366f1")))
                    fill_hex = ed.get("fill_color")
                    fill_rgb = _hex_to_rgb_float(fill_hex) if fill_hex else None
                    sw = max(0.5, float(ed.get("stroke_width", 2.0)))
                    op = max(0.1, min(1.0, float(ed.get("opacity", 1.0))))
                    sh = page.new_shape()
                    if kind == "whiteout":
                        sh.draw_rect(box)
                        sh.finish(color=None, fill=(1.0, 1.0, 1.0), fill_opacity=1.0)
                    elif kind == "ellipse":
                        sh.draw_oval(box)
                        sh.finish(color=stroke_rgb, fill=fill_rgb, width=sw, stroke_opacity=op, fill_opacity=op * 0.25 if fill_rgb else 1.0)
                    elif kind == "line":
                        sh.draw_line(fitz.Point(box.x0, box.y0), fitz.Point(box.x1, box.y1))
                        sh.finish(color=stroke_rgb, width=sw, stroke_opacity=op)
                    else:
                        sh.draw_rect(box)
                        sh.finish(color=stroke_rgb, fill=fill_rgb, width=sw, stroke_opacity=op, fill_opacity=op * 0.25 if fill_rgb else 1.0)
                    sh.commit(overlay=True)

                elif etype == "ink":
                    pts_norm = ed.get("points") or []
                    if len(pts_norm) >= 2:
                        pts = [fitz.Point(pr.x0 + pr.width * float(pt[0]), pr.y0 + pr.height * float(pt[1])) for pt in pts_norm]
                        rgb = _hex_to_rgb_float(str(ed.get("color", "#ef4444")))
                        sw = max(1.0, float(ed.get("width", 2.4)))
                        sh = page.new_shape()
                        sh.draw_polyline(pts)
                        sh.finish(color=rgb, width=sw, lineCap=1, lineJoin=1)
                        sh.commit(overlay=True)

            # Phase 3.5: Irreversible true redactions run AFTER additive edits and strip covered vector art too!
            if hard_redacts:
                hard_pages: set[int] = set()
                for p_idx, rr in hard_redacts:
                    doc[p_idx].add_redact_annot(rr, fill=(0, 0, 0))
                    hard_pages.add(p_idx)
                for p_idx in sorted(hard_pages):
                    doc[p_idx].apply_redactions(
                        images=fitz.PDF_REDACT_IMAGE_PIXELS,
                        graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                    )

            # Phase 4: Page-level operations normalized per original page & applied in strictly descending index order!
            if page_ops:
                orig_len = len(doc)
                rot_map: dict[int, int] = {}
                blanks_after: dict[int, int] = {}
                deleted_set: set[int] = set()
                for op in page_ops:
                    p_idx = int(op.get("page", 0))
                    if not (0 <= p_idx < orig_len):
                        continue
                    kind = op.get("op")
                    if kind == "rotate":
                        rot_map[p_idx] = (rot_map.get(p_idx, 0) + int(op.get("angle", 90))) % 360
                    elif kind == "insert_blank_after":
                        blanks_after[p_idx] = blanks_after.get(p_idx, 0) + 1
                    elif kind == "delete":
                        deleted_set.add(p_idx)

                remaining_total = orig_len - len(deleted_set) + sum(blanks_after.values())
                if remaining_total < 1:
                    raise ValueError("Es muss mindestens eine Seite im Dokument erhalten bleiben.")

                for p_idx, angle in rot_map.items():
                    if angle % 360 != 0:
                        pg = doc[p_idx]
                        pg.set_rotation((pg.rotation + angle) % 360)

                # Strictly descending original page index prevents ANY index shift corruption!
                for orig_idx in range(orig_len - 1, -1, -1):
                    n_blanks = blanks_after.get(orig_idx, 0)
                    if n_blanks > 0:
                        r = doc[orig_idx].rect
                        for _ in range(n_blanks):
                            doc.new_page(pno=orig_idx + 1, width=r.width, height=r.height)
                    if orig_idx in deleted_set and len(doc) > 1:
                        doc.delete_page(orig_idx)

            try:
                doc.subset_fonts()
            except Exception:
                pass
            doc.save(str(tmp_path), garbage=3, deflate=True, clean=True, use_objstms=True)

        os.replace(str(tmp_path), str(final_path))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    meta = get_pdf_info(final_path, include_thumbnail=True)
    meta["edits_applied"] = len(edits or []) + len(page_ops or [])
    return meta


__all__ = [
    "convert_pdf_to_editable",
    "list_available_editor_fonts",
    "load_image_file_as_data_url",
    "open_viewer_document",
    "render_viewer_page",
    "render_viewer_thumbnails",
    "save_viewer_edits",
    "search_pdf_text",
]
