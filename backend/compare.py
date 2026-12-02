"""Visual & text PDF comparison engine (Version A vs Version B)."""

from __future__ import annotations

import base64
import difflib
import io
from pathlib import Path
from typing import Any

import pymupdf as fitz
from PIL import Image, ImageChops, ImageEnhance

from .utils import get_pdf_info, unique_output_path


def _img_to_b64_jpeg(im: Image.Image, quality: int = 82) -> str:
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _render_page_rgb(doc: fitz.Document, idx: int, target_width: int = 620) -> Image.Image:
    page = doc[idx]
    rect = page.rect
    scale = min(max(target_width / max(rect.width, 1.0), 0.35), 2.0)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return Image.frombytes("RGB", [pix.width, pix.height], pix.samples)


def _compute_visual_diff(im_a: Image.Image, im_b: Image.Image) -> tuple[Image.Image, float]:
    """Compare two page images and highlight differing pixels vibrantly."""
    w = max(im_a.width, im_b.width)
    h = max(im_a.height, im_b.height)

    canvas_a = Image.new("RGB", (w, h), (255, 255, 255))
    canvas_b = Image.new("RGB", (w, h), (255, 255, 255))
    canvas_a.paste(im_a, (0, 0))
    canvas_b.paste(im_b, (0, 0))

    diff = ImageChops.difference(canvas_a, canvas_b)
    gray_diff = diff.convert("L")
    # Threshold minor anti-aliasing noise
    mask = gray_diff.point(lambda p: 255 if p > 18 else 0)

    hist = mask.histogram()
    changed_pixels = hist[255] if len(hist) > 255 else 0
    total_pixels = max(w * h, 1)
    diff_pct = round((changed_pixels / total_pixels) * 100.0, 2)

    # Create readable visual composite: dimmed grayscale of B + vivid coral highlights where changed
    base = canvas_b.convert("L").convert("RGB")
    base = ImageEnhance.Brightness(base).enhance(0.92)
    highlight = Image.new("RGB", (w, h), (244, 63, 94))  # Vivid Rose-Coral
    composite = Image.composite(highlight, base, mask)
    return composite, diff_pct


def _compute_text_diff(text_a: str, text_b: str) -> list[dict[str, str]]:
    lines_a = [l.strip() for l in text_a.splitlines() if l.strip()]
    lines_b = [l.strip() for l in text_b.splitlines() if l.strip()]
    sm = difflib.SequenceMatcher(None, lines_a, lines_b)
    changes: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("delete", "replace"):
            for line in lines_a[i1:i2]:
                changes.append({"kind": "removed", "text": line})
        if tag in ("insert", "replace"):
            for line in lines_b[j1:j2]:
                changes.append({"kind": "added", "text": line})
    return changes[:80]


def compare_pdfs(
    path_a: str | Path,
    path_b: str | Path,
    max_pages: int = 25,
) -> dict[str, Any]:
    """Perform side-by-side visual and text comparison between two PDF documents."""
    pa, pb = Path(path_a), Path(path_b)
    if not pa.exists():
        raise FileNotFoundError(f"Datei A nicht gefunden: {pa}")
    if not pb.exists():
        raise FileNotFoundError(f"Datei B nicht gefunden: {pb}")

    pages_result: list[dict[str, Any]] = []
    changed_count = 0

    with fitz.open(str(pa)) as doc_a, fitz.open(str(pb)) as doc_b:
        if (doc_a.is_encrypted and not doc_a.authenticate("")) or (doc_b.is_encrypted and not doc_b.authenticate("")):
            raise ValueError("Mindestens eine der PDF-Dateien ist passwortgeschützt.")

        len_a, len_b = len(doc_a), len(doc_b)
        total = max(len_a, len_b)
        limit = min(total, max_pages)

        for i in range(limit):
            has_a = i < len_a
            has_b = i < len_b
            text_a = doc_a[i].get_text("text") if has_a else ""
            text_b = doc_b[i].get_text("text") if has_b else ""
            text_changes = _compute_text_diff(text_a, text_b)

            if has_a and has_b:
                im_a = _render_page_rgb(doc_a, i)
                im_b = _render_page_rgb(doc_b, i)
                diff_im, diff_pct = _compute_visual_diff(im_a, im_b)
                is_changed = diff_pct > 0.05 or len(text_changes) > 0
                img_a_url = _img_to_b64_jpeg(im_a)
                img_b_url = _img_to_b64_jpeg(im_b)
                img_diff_url = _img_to_b64_jpeg(diff_im)
            elif has_a:
                im_a = _render_page_rgb(doc_a, i)
                diff_pct = 100.0
                is_changed = True
                img_a_url = _img_to_b64_jpeg(im_a)
                img_b_url = ""
                img_diff_url = img_a_url
            else:
                im_b = _render_page_rgb(doc_b, i)
                diff_pct = 100.0
                is_changed = True
                img_a_url = ""
                img_b_url = _img_to_b64_jpeg(im_b)
                img_diff_url = img_b_url

            if is_changed:
                changed_count += 1

            from .utils import extract_page_text_layer
            tl_a = extract_page_text_layer(doc_a[i]) if has_a else []
            tl_b = extract_page_text_layer(doc_b[i]) if has_b else []
            w_a = round(doc_a[i].rect.width, 2) if has_a else 595.0
            h_a = round(doc_a[i].rect.height, 2) if has_a else 842.0
            w_b = round(doc_b[i].rect.width, 2) if has_b else 595.0
            h_b = round(doc_b[i].rect.height, 2) if has_b else 842.0

            pages_result.append({
                "page": i + 1,
                "has_a": has_a,
                "has_b": has_b,
                "changed": is_changed,
                "diff_percent": diff_pct,
                "img_a": img_a_url,
                "img_b": img_b_url,
                "img_diff": img_diff_url,
                "text_layer_a": tl_a,
                "width_pt_a": w_a,
                "height_pt_a": h_a,
                "text_layer_b": tl_b,
                "width_pt_b": w_b,
                "height_pt_b": h_b,
                "text_changes": text_changes,
            })

    return {
        "name_a": pa.name,
        "name_b": pb.name,
        "pages_a": len_a,
        "pages_b": len_b,
        "compared_pages": len(pages_result),
        "changed_pages": changed_count,
        "identical_pages": len(pages_result) - changed_count,
        "pages": pages_result,
    }


def export_compare_report(path_a: str | Path, path_b: str | Path, output_dir: Path) -> dict[str, Any]:
    """Create a visual side-by-side comparison PDF report."""
    pa, pb = Path(path_a), Path(path_b)
    if not pa.exists():
        raise FileNotFoundError(f"Datei A nicht gefunden: {pa}")
    if not pb.exists():
        raise FileNotFoundError(f"Datei B nicht gefunden: {pb}")
    out_path = unique_output_path(output_dir, f"Vergleich_{pa.stem}_vs_{pb.stem}", ".pdf")

    with fitz.open(str(pa)) as doc_a, fitz.open(str(pb)) as doc_b:
        if doc_a.is_encrypted and not doc_a.authenticate(""):
            raise ValueError(f"'{pa.name}' ist passwortgeschützt.")
        if doc_b.is_encrypted and not doc_b.authenticate(""):
            raise ValueError(f"'{pb.name}' ist passwortgeschützt.")
        out_doc = fitz.open()
        try:
            total = max(len(doc_a), len(doc_b))
            if total == 0:
                raise ValueError("Beide PDFs enthalten keine Seiten.")
            for i in range(total):
                page = out_doc.new_page(width=842, height=595)  # A4 Landscape
                page.insert_text((28, 28), f"Seite {i + 1}: {pa.name}  vs.  {pb.name}", fontsize=11, color=(0.15, 0.2, 0.3))
                if i < len(doc_a) and i < len(doc_b):
                    im_a = _render_page_rgb(doc_a, i, target_width=520)
                    im_b = _render_page_rgb(doc_b, i, target_width=520)
                    diff_im, pct = _compute_visual_diff(im_a, im_b)
                    page.insert_text((28, 44), f"Visuelle Abweichung: {pct} %", fontsize=9.5, color=(0.8, 0.15, 0.25) if pct > 0.05 else (0.06, 0.55, 0.35))
                    for col_idx, im in enumerate((im_a, diff_im, im_b)):
                        buf = io.BytesIO()
                        im.save(buf, format="JPEG", quality=84)
                        x0 = 24 + col_idx * 268
                        page.insert_image(fitz.Rect(x0, 56, x0 + 256, 565), stream=buf.getvalue(), keep_proportion=True)
                elif i < len(doc_a):
                    im_a = _render_page_rgb(doc_a, i, target_width=520)
                    buf = io.BytesIO()
                    im_a.save(buf, format="JPEG", quality=84)
                    page.insert_text((28, 44), "Nur in Version A vorhanden", fontsize=9.5, color=(0.8, 0.15, 0.25))
                    page.insert_image(fitz.Rect(24, 56, 400, 565), stream=buf.getvalue(), keep_proportion=True)
                else:
                    im_b = _render_page_rgb(doc_b, i, target_width=520)
                    buf = io.BytesIO()
                    im_b.save(buf, format="JPEG", quality=84)
                    page.insert_text((28, 44), "Nur in Version B vorhanden", fontsize=9.5, color=(0.06, 0.55, 0.35))
                    page.insert_image(fitz.Rect(420, 56, 818, 565), stream=buf.getvalue(), keep_proportion=True)
            out_doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)
        finally:
            out_doc.close()

    return get_pdf_info(out_path, include_thumbnail=True)
