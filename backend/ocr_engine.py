"""Offline Windows 11 Native OCR engine (Windows.Media.Ocr) -> Searchable PDF & Text."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz

from .converter import IMAGE_EXTS, convert_file_to_pdf
from .utils import get_pdf_info, get_session_temp_dir, unique_output_path


def get_ocr_languages() -> list[dict[str, str]]:
    """Return available Windows OCR recognizer languages installed on this PC."""
    try:
        from winrt.windows.media.ocr import OcrEngine

        return [
            {"tag": lang.language_tag, "name": lang.display_name}
            for lang in OcrEngine.available_recognizer_languages
        ]
    except Exception:
        return []


async def recognize_png_structured(png_bytes: bytes, language_tag: str = "") -> dict[str, Any]:
    """Run Windows 11 native OCR and return structured lines + words with exact pixel bounding boxes."""
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    bitmap = None
    try:
        writer.write_bytes(png_bytes)
        await writer.store_async()
        await writer.flush_async()
        writer.detach_stream()
        stream.seek(0)

        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()

        engine = None
        if language_tag:
            try:
                engine = OcrEngine.try_create_from_language(Language(language_tag))
            except Exception:
                engine = None
        if engine is None:
            engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            avail = list(OcrEngine.available_recognizer_languages)
            if avail:
                engine = OcrEngine.try_create_from_language(avail[0])
        if engine is None:
            raise RuntimeError("Kein Windows-OCR-Sprachpaket verfügbar.")

        result = await engine.recognize_async(bitmap)
        words: list[dict[str, Any]] = []
        lines_out: list[dict[str, Any]] = []
        lines_text: list[str] = []

        for line in result.lines:
            lines_text.append(line.text)
            line_words: list[dict[str, Any]] = []
            lx0, ly0, lx1, ly1 = 1e9, 1e9, -1e9, -1e9
            for w in line.words:
                r = w.bounding_rect
                wx, wy, ww, wh = float(r.x), float(r.y), float(r.width), float(r.height)
                wd = {"text": w.text, "x": wx, "y": wy, "w": ww, "h": wh}
                words.append(wd)
                line_words.append(wd)
                lx0 = min(lx0, wx)
                ly0 = min(ly0, wy)
                lx1 = max(lx1, wx + ww)
                ly1 = max(ly1, wy + wh)
            if line_words and lx1 > lx0 and ly1 > ly0:
                lines_out.append({
                    "text": line.text,
                    "bbox": [lx0, ly0, lx1, ly1],
                    "words": line_words,
                })

        return {
            "text": "\n".join(lines_text),
            "lines": lines_out,
            "words": words,
        }
    finally:
        for obj in (bitmap, writer, stream):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass


async def _recognize_png_bytes(png_bytes: bytes, language_tag: str = "") -> tuple[str, list[dict[str, Any]]]:
    res = await recognize_png_structured(png_bytes, language_tag=language_tag)
    return res["text"], res["words"]


def _pick_unicode_font() -> str | None:
    for p in ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf", "C:/Windows/Fonts/segoeui.ttf"):
        if Path(p).exists():
            return p
    return None


def ocr_document(
    input_path: str | Path,
    output_dir: Path,
    language_tag: str = "",
    dpi: int = 240,
    skip_existing_text: bool = False,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """
    Run offline Windows OCR on a scanned PDF (or image) and embed an invisible
    exact-positioned Unicode text layer (render_mode=3) so the PDF is fully searchable.
    """
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    # Allow images directly by converting to a temporary PDF first
    working_pdf = src
    if src.suffix.lower() in IMAGE_EXTS:
        if progress_cb:
            progress_cb(0.05, "Wandle Bild für OCR vor…")
        tmp_dir = get_session_temp_dir()
        conv = convert_file_to_pdf(src, tmp_dir, options={"page_size": "fit", "margin_mm": 0})
        working_pdf = Path(conv["path"])
    elif src.suffix.lower() != ".pdf":
        raise ValueError("OCR unterstützt PDF-Dateien sowie Bilder (PNG, JPG, HEIC, TIFF, WebP).")

    dpi = max(150, min(350, int(dpi)))
    out_path = unique_output_path(output_dir, f"{src.stem}_OCR", ".pdf")
    font_file = _pick_unicode_font()

    all_pages_text: list[str] = []
    total_words = 0
    pages_ocred = 0

    async def _process_all() -> None:
        nonlocal total_words, pages_ocred
        with fitz.open(str(working_pdf)) as doc:
            if doc.is_encrypted and not doc.authenticate(""):
                raise ValueError("Die PDF-Datei ist passwortgeschützt.")

            total = len(doc)
            for idx in range(total):
                page = doc[idx]
                if progress_cb:
                    progress_cb(0.08 + 0.86 * (idx / max(total, 1)), f"Erkenne Text auf Seite {idx + 1}/{total}…")

                existing = page.get_text("text").strip()
                if skip_existing_text and len(existing) >= 25:
                    all_pages_text.append(f"=== Seite {idx + 1} (vorhandener Text) ===\n{existing}")
                    continue

                pix = page.get_pixmap(dpi=dpi, alpha=False)
                png_bytes = pix.tobytes("png")
                page_text, words = await _recognize_png_bytes(png_bytes, language_tag=language_tag)
                all_pages_text.append(f"=== Seite {idx + 1} ===\n{page_text}")
                pages_ocred += 1

                if words:
                    scale_x = page.rect.width / max(pix.width, 1)
                    scale_y = page.rect.height / max(pix.height, 1)

                    fname = "helv"
                    if font_file:
                        page.insert_font(fontname="ocrfont", fontfile=font_file)
                        fname = "ocrfont"

                    for w in words:
                        txt = w["text"]
                        if not txt:
                            continue
                        x_pt = w["x"] * scale_x
                        y_bottom_pt = (w["y"] + w["h"] * 0.86) * scale_y
                        h_pt = max(5.0, w["h"] * scale_y)
                        page.insert_text(
                            fitz.Point(x_pt, y_bottom_pt),
                            txt + " ",
                            fontsize=h_pt,
                            fontname=fname,
                            render_mode=3,  # Invisible selectable/searchable text layer!
                        )
                        total_words += 1

            if progress_cb:
                progress_cb(0.96, "Speichere durchsuchbare PDF…")
            try:
                doc.subset_fonts()
            except Exception:
                pass
            doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)

    asyncio.run(_process_all())

    if progress_cb:
        progress_cb(1.0, "Abgeschlossen")

    meta = get_pdf_info(out_path, include_thumbnail=True)
    meta.update({
        "recognized_text": "\n\n".join(all_pages_text),
        "word_count": total_words,
        "pages_ocred": pages_ocred,
    })
    return meta
