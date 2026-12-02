"""Metadata inspector, editor, and one-click privacy anonymizer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz

from .utils import format_bytes, get_pdf_info, unique_output_path


def inspect_metadata(pdf_path: str | Path) -> dict[str, Any]:
    """Read standard PDF metadata and technical document properties."""
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {p}")

    size = p.stat().st_size
    with fitz.open(str(p)) as doc:
        encrypted = bool(doc.is_encrypted and not doc.authenticate(""))
        if encrypted:
            raise ValueError("Die PDF-Datei ist passwortgeschützt.")

        meta = doc.metadata or {}
        has_xmp = bool(doc.get_xml_metadata())
        fonts_set: set[str] = set()
        img_xrefs: set[int] = set()
        for pg in doc:
            for f in pg.get_fonts():
                if f[3]:
                    fonts_set.add(f[3])
            for im in pg.get_images(full=True):
                img_xrefs.add(im[0])

        return {
            "path": str(p),
            "name": p.name,
            "size": size,
            "size_formatted": format_bytes(size),
            "pages": len(doc),
            "pdf_format": meta.get("format", "PDF"),
            "has_xmp": has_xmp,
            "font_count": len(fonts_set),
            "image_count": len(img_xrefs),
            "fields": {
                "title": meta.get("title") or "",
                "author": meta.get("author") or "",
                "subject": meta.get("subject") or "",
                "keywords": meta.get("keywords") or "",
                "creator": meta.get("creator") or "",
                "producer": meta.get("producer") or "",
                "creationDate": meta.get("creationDate") or "",
                "modDate": meta.get("modDate") or "",
            },
        }


def update_metadata(
    pdf_path: str | Path,
    fields: dict[str, str],
    output_dir: Path,
    anonymize: bool = False,
) -> dict[str, Any]:
    """Edit PDF metadata or completely anonymize & scrub hidden properties."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    suffix = "_anonymisiert" if anonymize else "_metadaten"
    out_path = unique_output_path(output_dir, f"{src.stem}{suffix}", ".pdf")

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die PDF-Datei ist passwortgeschützt.")

        if anonymize:
            try:
                doc.scrub(
                    metadata=True,
                    xml_metadata=True,
                    thumbnails=True,
                    embedded_files=False,
                    attached_files=False,
                    clean_pages=False,
                )
            except Exception:
                pass
            doc.del_xml_metadata()
            doc.set_metadata({})
        else:
            existing = doc.metadata or {}
            updated = {
                "title": str(fields.get("title", "")),
                "author": str(fields.get("author", "")),
                "subject": str(fields.get("subject", "")),
                "keywords": str(fields.get("keywords", "")),
                "creator": str(fields.get("creator", "")),
                "producer": str(fields.get("producer", "")),
                "creationDate": existing.get("creationDate") or "",
                "modDate": existing.get("modDate") or "",
            }
            doc.del_xml_metadata()
            doc.set_metadata(updated)

        doc.save(str(out_path), garbage=4, deflate=True, use_objstms=True)

    return get_pdf_info(out_path, include_thumbnail=True)
