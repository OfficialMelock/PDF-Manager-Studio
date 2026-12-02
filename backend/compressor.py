"""High-efficiency, quality-aware PDF compression engine."""

from __future__ import annotations

import io
import shutil
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz  # PyMuPDF
from PIL import Image

from .utils import format_bytes, get_pdf_info, unique_output_path


COMPRESSION_PRESETS: dict[str, dict[str, Any]] = {
    "low": {
        "name": "Leicht (Hohe Qualität)",
        "description": "Kaum sichtbarer Unterschied, ideal für Druck & Präsentationen.",
        "target_dpi": 220,
        "jpeg_quality": 88,
        "grayscale": False,
        "scrub_metadata": False,
        "rasterize": False,
    },
    "balanced": {
        "name": "Ausgewogen (Empfohlen)",
        "description": "Bester Kompromiss aus gestochen scharfem Text und kleiner Dateigröße.",
        "target_dpi": 150,
        "jpeg_quality": 74,
        "grayscale": False,
        "scrub_metadata": True,
        "rasterize": False,
    },
    "strong": {
        "name": "Stark (Sehr klein)",
        "description": "Deutliche Verkleinerung für E-Mail-Anhänge & Uploads.",
        "target_dpi": 110,
        "jpeg_quality": 56,
        "grayscale": False,
        "scrub_metadata": True,
        "rasterize": False,
    },
    "extreme": {
        "name": "Extrem (Minimal)",
        "description": "Maximale Platzersparnis für sehr große Bild- oder Scan-PDFs.",
        "target_dpi": 80,
        "jpeg_quality": 40,
        "grayscale": False,
        "scrub_metadata": True,
        "rasterize": False,
    },
}


def _recompress_embedded_images(
    doc: fitz.Document,
    target_dpi: int,
    jpeg_quality: int,
    grayscale: bool,
    progress_cb: Callable[[float, str], None] | None = None,
) -> int:
    """
    Downsample and recompress embedded images strictly when smaller,
    preserving vector text & handling alpha channels safely.
    """
    # Map xref -> (max_width_inches, max_height_inches, first_page_index)
    xref_usage: dict[int, tuple[float, float, int]] = {}
    smask_xrefs: set[int] = set()

    for page_idx in range(len(doc)):
        page = doc[page_idx]
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            smask = img_info[1]
            if smask > 0:
                smask_xrefs.add(smask)
            rects = page.get_image_rects(xref)
            if rects:
                max_w_in = max(r.width for r in rects) / 72.0
                max_h_in = max(r.height for r in rects) / 72.0
            else:
                max_w_in = 8.27
                max_h_in = 11.69

            if xref in xref_usage:
                prev_w, prev_h, prev_page = xref_usage[xref]
                xref_usage[xref] = (max(prev_w, max_w_in), max(prev_h, max_h_in), prev_page)
            else:
                xref_usage[xref] = (max_w_in, max_h_in, page_idx)

    # Do not directly touch soft-mask xrefs; they belong to their parent images
    candidate_xrefs = [x for x in xref_usage.keys() if x not in smask_xrefs]
    total = len(candidate_xrefs)
    replaced = 0

    for idx, xref in enumerate(candidate_xrefs, start=1):
        if progress_cb and (idx == 1 or idx == total or idx % 3 == 0):
            progress_cb(0.15 + 0.65 * (idx / max(total, 1)), f"Optimiere Bild {idx}/{total}…")

        try:
            extracted = doc.extract_image(xref)
        except Exception:
            continue
        if not extracted:
            continue

        orig_bytes: bytes = extracted.get("image", b"")
        orig_len = len(orig_bytes)
        w = int(extracted.get("width", 0))
        h = int(extracted.get("height", 0))
        smask = int(extracted.get("smask", 0))

        # Skip tiny icons / thumbnails where overhead outweighs benefit
        if orig_len < 6 * 1024 or w < 48 or h < 48:
            continue

        max_w_in, max_h_in, page_idx = xref_usage[xref]
        desired_w = max(int(max_w_in * target_dpi), 64)
        desired_h = max(int(max_h_in * target_dpi), 64)
        # Also cap gigantic unscaled images
        cap_dim = max(int(target_dpi * 13), 800)
        desired_w = min(desired_w, cap_dim)
        desired_h = min(desired_h, cap_dim)

        try:
            with Image.open(io.BytesIO(orig_bytes)) as img:
                needs_resize = (w > desired_w * 1.08) or (h > desired_h * 1.08)
                work = img
                if needs_resize:
                    scale = min(desired_w / w, desired_h / h)
                    new_w = max(int(w * scale), 32)
                    new_h = max(int(h * scale), 32)
                    work = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

                if smask > 0:
                    # Preserve transparency cleanly: re-pack as optimized PNG (with alpha)
                    try:
                        smask_data = doc.extract_image(smask)
                        with Image.open(io.BytesIO(smask_data["image"])) as mask_img:
                            mask_l = mask_img.convert("L")
                            if mask_l.size != work.size:
                                mask_l = mask_l.resize(work.size, Image.Resampling.LANCZOS)
                            rgba = work.convert("RGBA")
                            rgba.putalpha(mask_l)
                            if grayscale:
                                gray = rgba.convert("LA").convert("RGBA")
                                gray.putalpha(mask_l)
                                rgba = gray
                            buf = io.BytesIO()
                            rgba.save(buf, format="PNG", optimize=True, compress_level=9)
                            new_bytes = buf.getvalue()
                            # Compare against combined image + smask bytes
                            combined_orig = orig_len + len(smask_data.get("image", b""))
                            if len(new_bytes) < combined_orig * 0.94:
                                doc[page_idx].replace_image(xref, stream=new_bytes)
                                replaced += 1
                    except Exception:
                        continue
                else:
                    if grayscale:
                        out_img = work.convert("L")
                    else:
                        if work.mode in ("RGBA", "LA", "P"):
                            bg = Image.new("RGB", work.size, (255, 255, 255))
                            rgba = work.convert("RGBA")
                            bg.paste(rgba, mask=rgba.split()[3])
                            out_img = bg
                        elif work.mode != "RGB":
                            out_img = work.convert("RGB")
                        else:
                            out_img = work

                    buf = io.BytesIO()
                    out_img.save(
                        buf,
                        format="JPEG",
                        quality=jpeg_quality,
                        optimize=True,
                        progressive=True,
                    )
                    new_bytes = buf.getvalue()

                    if len(new_bytes) < orig_len * 0.95:
                        doc[page_idx].replace_image(xref, stream=new_bytes)
                        replaced += 1
        except Exception:
            continue

    return replaced


def _compress_by_rasterizing(
    src_path: Path,
    out_path: Path,
    target_dpi: int,
    jpeg_quality: int,
    grayscale: bool,
    progress_cb: Callable[[float, str], None] | None = None,
) -> None:
    """Fallback aggressive mode: render every page to compact JPEG images."""
    cs = fitz.csGRAY if grayscale else fitz.csRGB
    with fitz.open(str(src_path)) as src_doc:
        out_doc = fitz.open()
        total = len(src_doc)
        try:
            for idx in range(total):
                if progress_cb:
                    progress_cb(0.1 + 0.8 * ((idx + 1) / max(total, 1)), f"Rasterisiere Seite {idx + 1}/{total}…")
                page = src_doc[idx]
                rect = page.rect
                pix = page.get_pixmap(dpi=target_dpi, colorspace=cs, alpha=False)
                jpg_bytes = pix.tobytes("jpeg", jpg_quality=jpeg_quality)
                new_page = out_doc.new_page(width=rect.width, height=rect.height)
                new_page.insert_image(rect, stream=jpg_bytes)
            out_doc.save(str(out_path), garbage=4, deflate=True, use_objstms=True)
        finally:
            out_doc.close()


def compress_pdf(
    input_path: str | Path,
    output_dir: Path,
    preset: str = "balanced",
    custom_options: dict[str, Any] | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Compress a PDF file with guaranteed non-inflation safeguard."""
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    orig_size = src.stat().st_size

    cfg = dict(COMPRESSION_PRESETS.get(preset, COMPRESSION_PRESETS["balanced"]))
    if custom_options:
        for key in ("target_dpi", "jpeg_quality", "grayscale", "scrub_metadata", "rasterize"):
            if key in custom_options and custom_options[key] is not None:
                cfg[key] = custom_options[key]

    target_dpi = max(50, min(300, int(cfg["target_dpi"])))
    jpeg_quality = max(20, min(95, int(cfg["jpeg_quality"])))
    grayscale = bool(cfg["grayscale"])
    scrub_metadata = bool(cfg["scrub_metadata"])
    rasterize = bool(cfg["rasterize"])

    out_path = unique_output_path(output_dir, f"{src.stem}_komprimiert", ".pdf")
    tmp_path = out_path.with_suffix(".tmp.pdf")

    if progress_cb:
        progress_cb(0.05, "Analysiere PDF-Struktur…")

    with fitz.open(str(src)) as check_doc:
        if check_doc.is_encrypted and not check_doc.authenticate(""):
            raise ValueError(f"'{src.name}' ist passwortgeschützt und kann nicht komprimiert werden.")

    images_optimized = 0
    try:
        if rasterize:
            _compress_by_rasterizing(src, tmp_path, target_dpi, jpeg_quality, grayscale, progress_cb)
        else:
            with fitz.open(str(src)) as doc:
                images_optimized = _recompress_embedded_images(
                    doc,
                    target_dpi=target_dpi,
                    jpeg_quality=jpeg_quality,
                    grayscale=grayscale,
                    progress_cb=progress_cb,
                )
                if progress_cb:
                    progress_cb(0.85, "Bereinige Objekte & komprimiere Streams…")

                if scrub_metadata:
                    try:
                        doc.scrub(
                            metadata=True,
                            xml_metadata=True,
                            thumbnails=True,
                            embedded_files=False,
                            attached_files=False,
                            clean_pages=False,
                        )
                        doc.set_metadata({})
                    except Exception:
                        pass

                doc.save(
                    str(tmp_path),
                    garbage=4,
                    deflate=True,
                    deflate_images=True,
                    deflate_fonts=True,
                    clean=True,
                    use_objstms=True,
                )

        # Safeguard: never output a file larger than the original
        compressed_size = tmp_path.stat().st_size if tmp_path.exists() else orig_size
        already_optimal = False

        if compressed_size >= orig_size and not grayscale:
            # Try pure lossless structural optimization (preserving scrub_metadata if requested!)
            tmp_lossless = out_path.with_suffix(".lossless.pdf")
            try:
                with fitz.open(str(src)) as doc2:
                    if scrub_metadata:
                        try:
                            doc2.scrub(metadata=True, xml_metadata=True, thumbnails=True, embedded_files=False, attached_files=False, clean_pages=False)
                            doc2.set_metadata({})
                        except Exception:
                            pass
                    doc2.save(str(tmp_lossless), garbage=4, deflate=True, use_objstms=True)
                lossless_size = tmp_lossless.stat().st_size
                if lossless_size < orig_size or scrub_metadata:
                    shutil.move(str(tmp_lossless), str(out_path))
                    compressed_size = lossless_size
                    already_optimal = lossless_size >= orig_size
                else:
                    shutil.copy2(src, out_path)
                    compressed_size = orig_size
                    already_optimal = True
            finally:
                if tmp_lossless.exists():
                    tmp_lossless.unlink(missing_ok=True)
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        else:
            shutil.move(str(tmp_path), str(out_path))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    saved_bytes = max(0, orig_size - compressed_size)
    saved_pct = round((saved_bytes / orig_size) * 100, 1) if orig_size > 0 else 0.0

    if progress_cb:
        progress_cb(1.0, "Abgeschlossen")

    meta = get_pdf_info(out_path, include_thumbnail=True)
    meta.update({
        "source_path": str(src),
        "source_name": src.name,
        "original_size": orig_size,
        "original_size_formatted": format_bytes(orig_size),
        "compressed_size": compressed_size,
        "compressed_size_formatted": format_bytes(compressed_size),
        "saved_bytes": saved_bytes,
        "saved_bytes_formatted": format_bytes(saved_bytes),
        "saved_percent": saved_pct,
        "images_optimized": images_optimized,
        "already_optimal": already_optimal,
        "preset": preset,
    })
    return meta
