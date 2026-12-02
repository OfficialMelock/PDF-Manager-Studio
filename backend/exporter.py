"""PDF Export tools: PDF -> PNG/JPG/WebP images, embedded raw image extraction, and text export."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz
from PIL import Image

from .utils import format_bytes, parse_page_ranges, sanitize_filename, unique_output_path


def export_pdf_to_images(
    pdf_path: str | Path,
    output_dir: Path,
    fmt: str = "png",
    dpi: int = 200,
    page_range: str = "",
    jpeg_quality: int = 92,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Render selected or all PDF pages as high-resolution PNG/JPG/WebP images."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    fmt_clean = fmt.lower().strip(".")
    if fmt_clean not in {"png", "jpg", "jpeg", "webp"}:
        fmt_clean = "png"
    ext = "jpg" if fmt_clean in {"jpg", "jpeg"} else fmt_clean
    dpi = max(72, min(400, int(dpi)))

    folder = output_dir / sanitize_filename(f"{src.stem}_Bilder")
    c = 1
    while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        folder = output_dir / sanitize_filename(f"{src.stem}_Bilder_{c}")
        c += 1
    folder.mkdir(parents=True, exist_ok=True)

    exported: list[dict[str, Any]] = []
    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")
        indices = list(dict.fromkeys(parse_page_ranges(page_range, len(doc))))
        total = len(indices)

        for step, p_idx in enumerate(indices, start=1):
            if progress_cb:
                progress_cb(step / max(total, 1), f"Rendere Seite {p_idx + 1} ({step}/{total})…")
            page = doc[p_idx]
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            out_file = folder / f"{sanitize_filename(src.stem)}_Seite_{p_idx + 1:03d}.{ext}"

            if ext == "png":
                pix.save(str(out_file))
            elif ext == "jpg":
                out_file.write_bytes(pix.tobytes("jpeg", jpg_quality=jpeg_quality))
            else:
                im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                im.save(out_file, format="WEBP", quality=jpeg_quality, method=4)

            thumb = ""
            if step <= 12:
                # Tiny preview thumbnail for UI gallery
                t_pix = page.get_pixmap(matrix=fitz.Matrix(0.35, 0.35), alpha=False)
                thumb = f"data:image/jpeg;base64,{base64.b64encode(t_pix.tobytes('jpeg', jpg_quality=76)).decode('ascii')}"

            fsize = out_file.stat().st_size
            exported.append({
                "path": str(out_file),
                "name": out_file.name,
                "page": p_idx + 1,
                "width": pix.width,
                "height": pix.height,
                "size": fsize,
                "size_formatted": format_bytes(fsize),
                "thumbnail": thumb,
            })

    return {
        "folder": str(folder),
        "count": len(exported),
        "format": ext.upper(),
        "dpi": dpi,
        "files": exported,
    }


def extract_embedded_images(
    pdf_path: str | Path,
    output_dir: Path,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Extract all unique original images embedded inside a PDF."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    folder = output_dir / sanitize_filename(f"{src.stem}_Originalbilder")
    c = 1
    while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        folder = output_dir / sanitize_filename(f"{src.stem}_Originalbilder_{c}")
        c += 1

    extracted_files: list[dict[str, Any]] = []
    seen_xrefs: set[int] = set()
    smasks: set[int] = set()

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")

        candidates: list[tuple[int, int, int]] = []
        for p_idx in range(len(doc)):
            for info in doc[p_idx].get_images(full=True):
                xref, smask = info[0], info[1]
                if smask > 0:
                    smasks.add(smask)
                if xref not in seen_xrefs:
                    seen_xrefs.add(xref)
                    candidates.append((p_idx + 1, xref, smask))

        candidates = [c_item for c_item in candidates if c_item[1] not in smasks]
        if not candidates:
            return {"folder": "", "count": 0, "files": []}

        folder.mkdir(parents=True, exist_ok=True)
        total = len(candidates)

        for idx, (page_num, xref, smask) in enumerate(candidates, start=1):
            if progress_cb:
                progress_cb(idx / max(total, 1), f"Extrahiere Bild {idx}/{total}…")
            try:
                img_dict = doc.extract_image(xref)
                raw = img_dict["image"]
                ext = img_dict.get("ext", "png").lower()
                w = int(img_dict.get("width", 0))
                h = int(img_dict.get("height", 0))

                if smask > 0:
                    # Recombine alpha channel cleanly into RGBA PNG
                    mask_dict = doc.extract_image(smask)
                    with Image.open(io.BytesIO(raw)) as base_im, Image.open(io.BytesIO(mask_dict["image"])) as m_im:
                        rgba = base_im.convert("RGBA")
                        alpha = m_im.convert("L").resize(rgba.size)
                        rgba.putalpha(alpha)
                        out_file = folder / f"Bild_{idx:03d}_S{page_num}.png"
                        rgba.save(out_file, format="PNG")
                else:
                    if ext == "jpeg":
                        ext = "jpg"
                    out_file = folder / f"Bild_{idx:03d}_S{page_num}.{ext}"
                    out_file.write_bytes(raw)

                thumb = ""
                if idx <= 16:
                    try:
                        with Image.open(out_file) as tim:
                            tim.thumbnail((220, 220))
                            rgb = tim.convert("RGB")
                            tb = io.BytesIO()
                            rgb.save(tb, format="JPEG", quality=78)
                            thumb = f"data:image/jpeg;base64,{base64.b64encode(tb.getvalue()).decode('ascii')}"
                    except Exception:
                        pass

                fsize = out_file.stat().st_size
                extracted_files.append({
                    "path": str(out_file),
                    "name": out_file.name,
                    "page": page_num,
                    "width": w,
                    "height": h,
                    "size": fsize,
                    "size_formatted": format_bytes(fsize),
                    "thumbnail": thumb,
                })
            except Exception:
                continue

    return {
        "folder": str(folder),
        "count": len(extracted_files),
        "files": extracted_files,
    }


def extract_pdf_text(
    pdf_path: str | Path,
    page_range: str = "",
    output_dir: Path | None = None,
    save_file: bool = False,
) -> dict[str, Any]:
    """Extract text from a PDF, returning preview text, stats, and optional .txt output."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    sections: list[str] = []
    raw_texts: list[str] = []
    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")
        indices = list(dict.fromkeys(parse_page_ranges(page_range, len(doc))))
        for p_idx in indices:
            txt = doc[p_idx].get_text("text").strip()
            raw_texts.append(txt)
            sections.append(f"=== Seite {p_idx + 1} ===\n{txt}")

    full_text = "\n\n".join(sections)
    real_text = "\n".join(t for t in raw_texts if t)
    words = len(real_text.split())
    chars = len(real_text)

    saved_path = ""
    if save_file and output_dir is not None:
        out_txt = unique_output_path(output_dir, f"{src.stem}_Text", ".txt")
        out_txt.write_text(full_text, encoding="utf-8")
        saved_path = str(out_txt)

    return {
        "text": full_text,
        "words": words,
        "chars": chars,
        "pages": len(sections),
        "saved_path": saved_path,
    }
