"""Seiten-Studio: Multi-source page-level visual reordering, deletion, insertion, rotation & splitting."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pymupdf as fitz

from .converter import convert_file_to_pdf
from .utils import (
    format_bytes,
    get_pdf_info,
    get_session_temp_dir,
    parse_page_ranges,
    sanitize_filename,
    unique_output_path,
)


def inspect_pdf_pages(pdf_path: str | Path, max_thumb_width: int = 220) -> dict[str, Any]:
    """Return metadata and a crisp thumbnail for every single page of a PDF."""
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {p}")

    size = p.stat().st_size
    pages_out: list[dict[str, Any]] = []
    with fitz.open(str(p)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die PDF-Datei ist passwortgeschützt. Bitte entsperre sie zuerst im Sicherheits-Tool.")

        total = len(doc)
        for i in range(total):
            page = doc[i]
            r = page.rect
            scale = min(max(max_thumb_width / max(r.width, 1.0), 0.2), 1.6)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            b64 = base64.b64encode(pix.tobytes("jpeg", jpg_quality=78)).decode("ascii")
            pages_out.append({
                "source_path": str(p),
                "source_name": p.name,
                "orig_index": i,
                "page_num": i + 1,
                "width_mm": round(r.width * 25.4 / 72.0),
                "height_mm": round(r.height * 25.4 / 72.0),
                "rotation": 0,
                "is_blank": False,
                "thumbnail": f"data:image/jpeg;base64,{b64}",
            })

    return {
        "path": str(p),
        "name": p.name,
        "stem": p.stem,
        "size": size,
        "size_formatted": format_bytes(size),
        "total_pages": len(pages_out),
        "pages": pages_out,
    }


def inspect_files_as_pages(
    file_paths: list[str | Path],
    max_thumb_width: int = 220,
) -> dict[str, Any]:
    """
    Convert any non-PDF files (images, Office docs, text, etc.) into temporary PDFs
    and return all pages as ready-to-insert Seiten-Studio page entries.
    """
    temp_dir = get_session_temp_dir()
    pages_collected: list[dict[str, Any]] = []
    skipped = 0

    for raw in file_paths:
        p = Path(raw)
        if not p.exists() or not p.is_file():
            skipped += 1
            continue
        try:
            if p.suffix.lower() == ".pdf":
                inspected = inspect_pdf_pages(p, max_thumb_width=max_thumb_width)
                for pg in inspected["pages"]:
                    pg["source_label"] = p.name
                    pages_collected.append(pg)
            else:
                tmp_pdf = unique_output_path(temp_dir, p.stem, ".pdf")
                convert_file_to_pdf(p, temp_dir, custom_output_path=tmp_pdf)
                inspected = inspect_pdf_pages(tmp_pdf, max_thumb_width=max_thumb_width)
                for pg in inspected["pages"]:
                    pg["source_name"] = p.name
                    pg["source_label"] = p.name
                    pages_collected.append(pg)
        except Exception:
            skipped += 1

    return {
        "pages": pages_collected,
        "count": len(pages_collected),
        "skipped": skipped,
    }


def save_edited_pages(
    pdf_path: str | Path,
    page_specs: list[dict[str, Any]],
    output_dir: Path,
    output_name: str | None = None,
) -> dict[str, Any]:
    """
    Build a new PDF from explicit multi-source page specs.
    Each spec supports:
      - is_blank: bool (optional; creates a clean A4 blank page)
      - source_path: str (optional; falls back to pdf_path)
      - orig_index: int (0-based page index in source_path)
      - rotation: int (0, 90, 180, 270)
    Supports deleting, reordering, inserting pages from other PDFs/images/docs,
    inserting blank pages, rotating, duplicating, and extracting selected pages.
    """
    base_src = Path(pdf_path) if pdf_path else None
    if not page_specs:
        raise ValueError("Mindestens eine Seite muss vorhanden sein.")

    fallback_stem = f"{base_src.stem}_bearbeitet" if base_src else "Bearbeitetes_Dokument"
    clean_out = (output_name or "").strip()
    stem = Path(clean_out).stem if clean_out.lower().endswith(".pdf") else (clean_out or fallback_stem)
    out_path = unique_output_path(output_dir, stem or fallback_stem, ".pdf")

    opened_docs: dict[str, fitz.Document] = {}
    out_doc = fitz.open()
    try:
        for spec in page_specs:
            if spec.get("is_blank"):
                w_pt = float(spec.get("width_pt", 595.28))
                h_pt = float(spec.get("height_pt", 841.89))
                rot = int(spec.get("rotation", 0)) % 360
                pg = out_doc.new_page(width=w_pt, height=h_pt)
                if rot != 0:
                    pg.set_rotation(rot)
                continue

            src_str = str(spec.get("source_path") or (str(base_src) if base_src else ""))
            if not src_str:
                continue
            if src_str not in opened_docs:
                sp = Path(src_str)
                if not sp.exists():
                    raise FileNotFoundError(f"Quelldatei nicht gefunden: {sp.name}")
                d = fitz.open(str(sp))
                if d.is_encrypted and not d.authenticate(""):
                    d.close()
                    raise ValueError(f"'{sp.name}' ist passwortgeschützt.")
                opened_docs[src_str] = d

            src_doc = opened_docs[src_str]
            idx = int(spec["orig_index"])
            rot = int(spec.get("rotation", 0)) % 360
            if not (0 <= idx < len(src_doc)):
                continue

            out_doc.insert_pdf(src_doc, from_page=idx, to_page=idx, rotate=-1)
            if rot != 0:
                p = out_doc[-1]
                p.set_rotation((p.rotation + rot) % 360)

        if len(out_doc) == 0:
            raise ValueError("Keine gültigen Seiten zum Speichern.")
        out_doc.save(str(out_path), garbage=3, deflate=True, clean=True, use_objstms=True)
    finally:
        out_doc.close()
        for d in opened_docs.values():
            try:
                d.close()
            except Exception:
                pass

    return get_pdf_info(out_path, include_thumbnail=True)


def split_pdf(
    pdf_path: str | Path,
    mode: str,
    param: str | int,
    output_dir: Path,
) -> dict[str, Any]:
    """
    Split a PDF into multiple files inside a clean subfolder.
    mode:
      - 'each': every page becomes its own PDF
      - 'every_n': groups of N pages (param = int)
      - 'ranges': semicolon-separated page ranges like '1-3; 4-6; 7-10'
    """
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    folder = output_dir / sanitize_filename(f"{src.stem}_Aufgeteilt")
    counter = 1
    while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        folder = output_dir / sanitize_filename(f"{src.stem}_Aufgeteilt_{counter}")
        counter += 1
    folder.mkdir(parents=True, exist_ok=True)

    created: list[dict[str, Any]] = []

    with fitz.open(str(src)) as src_doc:
        if src_doc.is_encrypted and not src_doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt.")
        total = len(src_doc)
        if total == 0:
            raise ValueError("Die PDF enthält keine Seiten.")

        groups: list[tuple[str, list[int]]] = []
        if mode == "each":
            for i in range(total):
                groups.append((f"{src.stem}_Seite_{i + 1:03d}", [i]))
        elif mode == "every_n":
            n = max(1, int(param or 1))
            part = 1
            for start in range(0, total, n):
                end = min(start + n, total)
                groups.append((f"{src.stem}_Teil_{part:02d}_S{start + 1}-{end}", list(range(start, end))))
                part += 1
        elif mode == "ranges":
            raw_groups = [g.strip() for g in str(param or "").split(";") if g.strip()]
            if not raw_groups:
                raise ValueError("Bitte gib Bereiche getrennt durch Semikolon an, z. B. '1-3; 4-6'.")
            for part_idx, g_str in enumerate(raw_groups, start=1):
                indices = parse_page_ranges(g_str, total)
                groups.append((f"{src.stem}_Bereich_{part_idx:02d}", indices))
        else:
            raise ValueError(f"Unbekannter Split-Modus: {mode}")

        for label, indices in groups:
            out_p = unique_output_path(folder, label, ".pdf")
            out_doc = fitz.open()
            try:
                for p_idx in indices:
                    out_doc.insert_pdf(src_doc, from_page=p_idx, to_page=p_idx)
                out_doc.save(str(out_p), garbage=3, deflate=True, use_objstms=True)
            finally:
                out_doc.close()
            created.append(get_pdf_info(out_p, include_thumbnail=False))

    return {
        "folder": str(folder),
        "count": len(created),
        "files": created,
    }
