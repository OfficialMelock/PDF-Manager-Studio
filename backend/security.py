"""Security studio: AES-256 encryption, unlocking, and irreversible content redaction."""

from __future__ import annotations

from pathlib import Path
import secrets
from typing import Any

import pymupdf as fitz

from .utils import get_pdf_info, unique_output_path


def encrypt_pdf(
    pdf_path: str | Path,
    output_dir: Path,
    user_password: str,
    owner_password: str = "",
    allow_print: bool = True,
    allow_copy: bool = True,
    allow_edit: bool = False,
) -> dict[str, Any]:
    """Protect a PDF with strong AES-256 encryption and granular permission flags."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")
    if not user_password and not owner_password:
        raise ValueError("Bitte gib mindestens ein Passwort zum Verschlüsseln ein.")

    perms = fitz.PDF_PERM_ACCESSIBILITY
    if allow_print:
        perms |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    if allow_copy:
        perms |= fitz.PDF_PERM_COPY
    if allow_edit:
        perms |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM | fitz.PDF_PERM_ASSEMBLE

    effective_owner = owner_password or secrets.token_urlsafe(24)
    out_path = unique_output_path(output_dir, f"{src.stem}_geschuetzt", ".pdf")

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die Quelldatei ist bereits passwortgeschützt. Bitte entsperre sie zuerst.")
        doc.save(
            str(out_path),
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_password,
            owner_pw=effective_owner,
            permissions=perms,
            garbage=3,
            deflate=True,
        )

    return {
        "path": str(out_path),
        "name": out_path.name,
        "size": out_path.stat().st_size,
        "encrypted": True,
        "encryption_method": "AES-256",
    }


def decrypt_pdf(
    pdf_path: str | Path,
    password: str,
    output_dir: Path,
) -> dict[str, Any]:
    """Remove password protection from a PDF using the user's known password."""
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    out_path = unique_output_path(output_dir, f"{src.stem}_entsperrt", ".pdf")

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted:
            auth = doc.authenticate(password or "")
            if auth == 0:
                raise ValueError("Das eingegebene Passwort ist nicht korrekt.")
        doc.save(
            str(out_path),
            encryption=fitz.PDF_ENCRYPT_NONE,
            garbage=3,
            deflate=True,
            use_objstms=True,
        )

    return get_pdf_info(out_path, include_thumbnail=True)


def redact_pdf(
    pdf_path: str | Path,
    output_dir: Path,
    boxes: list[dict[str, Any]] | None = None,
    search_terms: list[str] | None = None,
) -> dict[str, Any]:
    """
    Irreversibly redact content from a PDF using PyMuPDF true redactions.
    Deletes underlying text characters and blanks image pixels inside every redacted zone.
    boxes: [{ page: 0-based, x_pct, y_pct, w_pct, h_pct }]
    search_terms: optional strings to automatically find & redact across all pages.
    """
    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {src}")

    boxes = boxes or []
    terms = [t.strip() for t in (search_terms or []) if t and t.strip()]
    if not boxes and not terms:
        raise ValueError("Bitte markiere mindestens einen Bereich oder gib einen Suchbegriff zum Schwärzen ein.")

    out_path = unique_output_path(output_dir, f"{src.stem}_geschwaerzt", ".pdf")
    total_redactions = 0

    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("PDF ist passwortgeschützt. Bitte entsperre sie zuerst.")

        # Apply manual drawn boxes
        pages_touched: set[int] = set()
        for b in boxes:
            p_idx = int(b.get("page", 0))
            if not (0 <= p_idx < len(doc)):
                continue
            page = doc[p_idx]
            r = page.rect
            x0 = r.width * float(b["x_pct"])
            y0 = r.height * float(b["y_pct"])
            x1 = x0 + r.width * float(b["w_pct"])
            y1 = y0 + r.height * float(b["h_pct"])
            redact_rect = fitz.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            if redact_rect.width >= 2 and redact_rect.height >= 2:
                page.add_redact_annot(redact_rect, fill=(0, 0, 0))
                pages_touched.add(p_idx)
                total_redactions += 1

        # Apply automatic search-term redactions across all pages
        if terms:
            for p_idx in range(len(doc)):
                page = doc[p_idx]
                for term in terms:
                    hits = page.search_for(term)
                    for hit_rect in hits:
                        page.add_redact_annot(hit_rect, fill=(0, 0, 0))
                        pages_touched.add(p_idx)
                        total_redactions += 1

        # Physically strip underlying text, image pixels, and covered vector graphics
        for p_idx in sorted(pages_touched):
            doc[p_idx].apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_PIXELS,
                graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
            )

        doc.save(str(out_path), garbage=4, deflate=True, clean=True, use_objstms=True)

    meta = get_pdf_info(out_path, include_thumbnail=True)
    meta["redactions_applied"] = total_redactions
    meta["pages_redacted"] = len(pages_touched)
    return meta
