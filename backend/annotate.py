"""Annotations studio: Digital signature placement, watermarks & automatic page numbering."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

from .utils import get_pdf_info, parse_page_ranges, unique_output_path


def _hex_to_rgb_tuple(hex_color: str, fallback: tuple[int, int, int] = (30, 41, 59)) -> tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _hex_to_rgb_float(hex_color: str, fallback: tuple[float, float, float] = (0.2, 0.25, 0.35)) -> tuple[float, float, float]:
    fb_int = (int(round(fallback[0] * 255)), int(round(fallback[1] * 255)), int(round(fallback[2] * 255)))
    r, g, b = _hex_to_rgb_tuple(hex_color, fb_int)
    return (r / 255.0, g / 255.0, b / 255.0)


def _load_windows_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf"]
        if bold
        else ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _get_pdf_font_path(bold: bool = False) -> str | None:
    candidates = (
        ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf", "C:/Windows/Fonts/segoeuib.ttf"]
        if bold
        else ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf", "C:/Windows/Fonts/segoeui.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            return fp
    return None


def _decode_data_url(data_url: str) -> bytes:
    if "," in data_url:
        _, payload = data_url.split(",", 1)
    else:
        payload = data_url
    return base64.b64decode(payload)


def apply_signatures(
    pdf_path: str | Path,
    placements: list[dict[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    """
    Place one or more transparent PNG signatures (and optional date/place caption) onto PDF pages.
    Each placement: { page: 0-based, x_pct, y_pct, w_pct, h_pct, image_data_url, caption }
    """
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")
    if not placements:
        raise ValueError("Bitte platziere zuerst mindestens eine Unterschrift auf einer Seite.")

    out_path = unique_output_path(output_dir, f"{src.stem}_signiert", ".pdf")
    font_path = _get_pdf_font_path(bold=False)

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")

        for pl in placements:
            p_idx = int(pl.get("page", 0))
            if not (0 <= p_idx < len(doc)):
                continue
            page = doc[p_idx]
            rect = page.rect

            x0 = rect.width * float(pl["x_pct"])
            y0 = rect.height * float(pl["y_pct"])
            w = rect.width * float(pl["w_pct"])
            h = rect.height * float(pl["h_pct"])
            sig_rect = fitz.Rect(x0, y0, x0 + w, y0 + h)

            img_bytes = _decode_data_url(str(pl["image_data_url"]))
            page.insert_image(sig_rect, stream=img_bytes, keep_proportion=True, overlay=True)

            caption = str(pl.get("caption") or "").strip()
            if caption:
                caption_y = min(rect.height - 10, sig_rect.y1 + 11)
                if font_path:
                    page.insert_font(fontname="sigcap", fontfile=font_path)
                    page.insert_text(
                        fitz.Point(x0, caption_y),
                        caption,
                        fontsize=8.5,
                        fontname="sigcap",
                        color=(0.22, 0.25, 0.32),
                        overlay=True,
                    )
                else:
                    page.insert_text(
                        fitz.Point(x0, caption_y),
                        caption,
                        fontsize=8.5,
                        color=(0.22, 0.25, 0.32),
                        overlay=True,
                    )

        try:
            doc.subset_fonts()
        except Exception:
            pass
        doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)

    return get_pdf_info(out_path, include_thumbnail=True)


def _render_text_watermark_png(
    page_w_pt: float,
    page_h_pt: float,
    text: str,
    font_size_pt: int,
    color_hex: str,
    opacity: float,
    angle: float,
    layout: str,
) -> bytes:
    """Render a crisp antialiased RGBA watermark overlay matching exact page aspect ratio."""
    scale = 2.0  # 144 DPI crisp vector-like appearance
    w = max(int(page_w_pt * scale), 200)
    h = max(int(page_h_pt * scale), 200)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    r, g, b = _hex_to_rgb_tuple(color_hex, (99, 102, 241))
    alpha = max(10, min(230, int(opacity * 255)))
    font = _load_windows_font(max(18, int(font_size_pt * scale)), bold=True)

    # Render single stamp onto tight canvas and rotate smoothly
    tmp = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(tmp)
    bbox = tdraw.textbbox((0, 0), text, font=font)
    tw = max(bbox[2] - bbox[0], 10)
    th = max(bbox[3] - bbox[1], 10)
    pad = 24
    stamp = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(stamp)
    sdraw.text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=(r, g, b, alpha))
    rotated = stamp.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)

    if layout == "tile":
        step_x = max(rotated.width + 110, 260)
        step_y = max(rotated.height + 110, 220)
        for y in range(-rotated.height // 2, h + rotated.height, step_y):
            for x in range(-rotated.width // 2, w + rotated.width, step_x):
                overlay.alpha_composite(rotated, (x, y))
    elif layout == "top":
        x = (w - rotated.width) // 2
        y = int(h * 0.08)
        overlay.alpha_composite(rotated, (x, y))
    elif layout == "bottom":
        x = (w - rotated.width) // 2
        y = max(0, int(h * 0.88) - rotated.height)
        overlay.alpha_composite(rotated, (x, y))
    else:
        # Center
        x = (w - rotated.width) // 2
        y = (h - rotated.height) // 2
        overlay.alpha_composite(rotated, (x, y))

    buf = io.BytesIO()
    overlay.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def apply_watermark(
    pdf_path: str | Path,
    options: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    """Stamp a customizable text watermark across selected or all pages of a PDF."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    text = str(options.get("text") or "").strip()
    if not text:
        raise ValueError("Bitte gib einen Wasserzeichen-Text ein (z. B. 'VERTRAULICH').")

    font_size = max(14, min(120, int(options.get("font_size", 46))))
    color_hex = str(options.get("color", "#6366f1"))
    opacity = max(0.05, min(0.85, float(options.get("opacity", 0.22))))
    angle = max(-75.0, min(75.0, float(options.get("angle", 35))))
    layout = str(options.get("layout", "center"))
    page_range = str(options.get("page_range", "") or "")

    out_path = unique_output_path(output_dir, f"{src.stem}_wasserzeichen", ".pdf")

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")
        indices = parse_page_ranges(page_range, len(doc))
        cache: dict[tuple[int, int], bytes] = {}

        for p_idx in indices:
            page = doc[p_idx]
            rect = page.rect
            key = (round(rect.width), round(rect.height))
            if key not in cache:
                cache[key] = _render_text_watermark_png(
                    rect.width, rect.height, text, font_size, color_hex, opacity, angle, layout
                )
            page.insert_image(rect, stream=cache[key], overlay=True)

        try:
            doc.subset_fonts()
        except Exception:
            pass
        doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)

    return get_pdf_info(out_path, include_thumbnail=True)


def apply_page_numbers(
    pdf_path: str | Path,
    options: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    """Add clean page numbers and optional running header text to a PDF."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    template = str(options.get("template") or "Seite {n} von {total}")
    position = str(options.get("position") or "bottom-center")
    header_text = str(options.get("header_text") or "").strip()
    font_size = max(7.0, min(22.0, float(options.get("font_size", 10))))
    start_num = max(1, int(options.get("start_number", 1)))
    skip_first = bool(options.get("skip_first", False))
    color_rgb = _hex_to_rgb_float(str(options.get("color", "#475569")))
    margin_pt = max(12.0, float(options.get("margin_mm", 12)) * 72.0 / 25.4)

    out_path = unique_output_path(output_dir, f"{src.stem}_nummeriert", ".pdf")
    font_path = _get_pdf_font_path(bold=False)

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")
        total = len(doc)

        for i in range(total):
            if skip_first and i == 0:
                continue
            page = doc[i]
            rect = page.rect
            num = start_num + i
            total_display = start_num + total - 1
            label = template.replace("{n}", str(num)).replace("{total}", str(total_display))

            fname = "helv"
            if font_path:
                page.insert_font(fontname="pgnum", fontfile=font_path)
                fname = "pgnum"

            # Horizontal alignment
            if position.endswith("left"):
                align = fitz.TEXT_ALIGN_LEFT
            elif position.endswith("right"):
                align = fitz.TEXT_ALIGN_RIGHT
            else:
                align = fitz.TEXT_ALIGN_CENTER

            # Vertical box
            box_h = font_size * 2.2
            if position.startswith("top"):
                box = fitz.Rect(margin_pt, margin_pt * 0.55, rect.width - margin_pt, margin_pt * 0.55 + box_h)
            else:
                box = fitz.Rect(margin_pt, rect.height - margin_pt - box_h * 0.55, rect.width - margin_pt, rect.height - margin_pt * 0.35)

            page.insert_textbox(box, label, fontsize=font_size, fontname=fname, color=color_rgb, align=align, overlay=True)

            if header_text:
                h_box = fitz.Rect(margin_pt, margin_pt * 0.55, rect.width - margin_pt, margin_pt * 0.55 + box_h)
                h_align = fitz.TEXT_ALIGN_LEFT if position == "top-right" else fitz.TEXT_ALIGN_RIGHT if position == "top-left" else fitz.TEXT_ALIGN_LEFT
                page.insert_textbox(h_box, header_text, fontsize=max(8.0, font_size - 1), fontname=fname, color=color_rgb, align=h_align, overlay=True)

        try:
            doc.subset_fonts()
        except Exception:
            pass
        doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)

    return get_pdf_info(out_path, include_thumbnail=True)
