"""Comprehensive automated tests for all 8 Pro tools in PDF Manager Studio 2.0."""

from __future__ import annotations

import base64
import io
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.annotate import apply_page_numbers, apply_signatures, apply_watermark
from backend.compare import compare_pdfs, export_compare_report
from backend.converter import convert_file_to_pdf
from backend.exporter import export_pdf_to_images, extract_embedded_images, extract_pdf_text
from backend.metadata_tool import inspect_metadata, update_metadata
from backend.ocr_engine import get_ocr_languages, ocr_document
from backend.pages_tool import inspect_files_as_pages, inspect_pdf_pages, save_edited_pages, split_pdf
from backend.security import decrypt_pdf, encrypt_pdf, redact_pdf


def _make_sample_pdf(path: Path, pages_text: list[str], embed_img: bool = False) -> Path:
    doc = fitz.open()
    for idx, txt in enumerate(pages_text, start=1):
        p = doc.new_page(width=595, height=842)
        p.insert_text((60, 72), f"Seite {idx}", fontsize=18)
        p.insert_text((60, 120), txt, fontsize=12)
        if embed_img and idx == 1:
            im = Image.new("RGB", (320, 200), (99, 102, 241))
            d = ImageDraw.Draw(im)
            d.ellipse([60, 30, 260, 170], fill=(6, 182, 212))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            p.insert_image(fitz.Rect(60, 180, 320, 340), stream=buf.getvalue())
    doc.set_metadata({"title": "Originaltitel", "author": "Max Mustermann", "creator": "TestSuite"})
    doc.save(str(path))
    doc.close()
    return path


def test_1_seiten_studio(tmp: Path) -> None:
    pdf = _make_sample_pdf(tmp / "multi.pdf", ["Eins", "Zwei", "Drei", "Vier"])
    info = inspect_pdf_pages(pdf)
    assert info["total_pages"] == 4 and len(info["pages"]) == 4

    # Reorder (4, 1, 1 duplicated) + rotate
    edited = save_edited_pages(
        pdf,
        [{"orig_index": 3, "rotation": 90}, {"orig_index": 0, "rotation": 0}, {"orig_index": 0, "rotation": 180}],
        tmp / "out",
        output_name="Reordered",
    )
    assert edited["pages"] == 3
    with fitz.open(edited["path"]) as d:
        assert "Vier" in d[0].get_text() and d[0].rotation == 90
        assert "Eins" in d[1].get_text() and d[2].rotation == 180

    # Split: each, every_n, ranges
    sp_each = split_pdf(pdf, "each", "", tmp / "out")
    assert sp_each["count"] == 4
    sp_n = split_pdf(pdf, "every_n", 2, tmp / "out")
    assert sp_n["count"] == 2
    sp_rng = split_pdf(pdf, "ranges", "1-2; 4", tmp / "out")
    assert sp_rng["count"] == 2

    # Multi-source workflow: Delete page 2, insert another PDF + PNG image + blank A4 right in the middle!
    extra_pdf = _make_sample_pdf(tmp / "extra.pdf", ["Neue Eingefügte PDF-Seite"])
    extra_img = tmp / "neues_bild.png"
    Image.new("RGB", (600, 400), (16, 185, 129)).save(extra_img)

    inserted = inspect_files_as_pages([extra_pdf, extra_img])
    assert inserted["count"] == 2 and inserted["skipped"] == 0

    composed_specs = [
        {"source_path": str(pdf), "orig_index": 0, "rotation": 0},                # Original S.1 (Eins)
        # Original S.2 ("Zwei") deleted!
        {"source_path": inserted["pages"][0]["source_path"], "orig_index": 0},    # Inserted PDF page
        {"source_path": inserted["pages"][1]["source_path"], "orig_index": 0},    # Inserted PNG page
        {"is_blank": True, "width_pt": 595.28, "height_pt": 841.89},              # Blank A4 page
        {"source_path": str(pdf), "orig_index": 2, "rotation": 0},                # Original S.3 (Drei)
        {"source_path": str(pdf), "orig_index": 3, "rotation": 0},                # Original S.4 (Vier)
    ]
    composed = save_edited_pages(pdf, composed_specs, tmp / "out", output_name="Komponiert")
    assert composed["pages"] == 6
    with fitz.open(composed["path"]) as d:
        assert "Eins" in d[0].get_text()
        assert "Neue Eingefügte PDF-Seite" in d[1].get_text()
        assert len(d[2].get_images()) >= 1
        assert d[3].get_text().strip() == ""  # Blank page
        assert "Drei" in d[4].get_text()
        assert "Vier" in d[5].get_text()
        all_txt = "\n".join(p.get_text() for p in d)
        assert "Zwei" not in all_txt  # Deleted page truly gone!

    print("[OK] #1 Seiten-Studio (Delete + Insert PDF/Image/Blank in middle + Reorder/Rotate/Split)")


def test_2_exporter(tmp: Path) -> None:
    pdf = _make_sample_pdf(tmp / "exp.pdf", ["Hallo Export Welt", "Zweite Seite"], embed_img=True)
    out = tmp / "exp_out"

    imgs = export_pdf_to_images(pdf, out, fmt="png", dpi=150)
    assert imgs["count"] == 2 and all(Path(f["path"]).exists() for f in imgs["files"])

    imgs_webp = export_pdf_to_images(pdf, out, fmt="webp", dpi=120, page_range="1")
    assert imgs_webp["count"] == 1

    emb = extract_embedded_images(pdf, out)
    assert emb["count"] == 1 and Path(emb["files"][0]["path"]).exists()

    txt = extract_pdf_text(pdf, output_dir=out, save_file=True)
    assert "Hallo Export Welt" in txt["text"] and Path(txt["saved_path"]).exists()
    print("[OK] #2 PDF -> Bilder (PNG/WebP), Originalbilder & Text-Export")


def test_3_annotate(tmp: Path) -> None:
    pdf = _make_sample_pdf(tmp / "vertrag.pdf", ["Deckblatt", "Seite Zwei Inhalt", "Seite Drei Inhalt"])
    out = tmp / "ann_out"

    # Create transparent PNG signature
    sig_im = Image.new("RGBA", (240, 80), (0, 0, 0, 0))
    d = ImageDraw.Draw(sig_im)
    d.line([(10, 60), (80, 20), (140, 55), (220, 25)], fill=(15, 23, 42, 255), width=5)
    buf = io.BytesIO()
    sig_im.save(buf, format="PNG")
    sig_url = f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"

    signed = apply_signatures(
        pdf,
        [{"page": 2, "x_pct": 0.5, "y_pct": 0.7, "w_pct": 0.3, "h_pct": 0.1, "image_data_url": sig_url, "caption": "München, 24.11.2026"}],
        out,
    )
    with fitz.open(signed["path"]) as doc:
        assert len(doc[2].get_images()) >= 1
        assert "München" in doc[2].get_text()

    wm = apply_watermark(pdf, {"text": "VERTRAULICH", "layout": "tile", "opacity": 0.25, "angle": 30}, out)
    assert wm["pages"] == 3

    num = apply_page_numbers(
        pdf,
        {"template": "Seite {n} von {total}", "position": "bottom-center", "header_text": "Vertrag 2026", "skip_first": True},
        out,
    )
    with fitz.open(num["path"]) as doc:
        p0_txt = doc[0].get_text().replace("\xa0", " ")
        p1_txt = doc[1].get_text().replace("\xa0", " ")
        assert "Seite 1 von 3" not in p0_txt  # Cover skipped!
        assert "Seite 2 von 3" in p1_txt
        assert "Vertrag 2026" in p1_txt
    print("[OK] #3 Signieren, Wasserzeichen & Seitenzahlen (inkl. Deckblatt-Skip)")


def test_4_security_and_redaction(tmp: Path) -> None:
    secret_iban = "DE89370400440532013000"
    pdf = _make_sample_pdf(tmp / "geheim.pdf", [f"Kunde: Max Mustermann\nIBAN: {secret_iban}\nBetrag: 420 EUR"])
    out = tmp / "sec_out"

    # True irreversible redaction (by search term + manual box)
    red = redact_pdf(
        pdf,
        out,
        boxes=[{"page": 0, "x_pct": 0.05, "y_pct": 0.05, "w_pct": 0.25, "h_pct": 0.06}],
        search_terms=[secret_iban, "Max Mustermann"],
    )
    assert red["redactions_applied"] >= 3
    with fitz.open(red["path"]) as doc:
        remaining = doc[0].get_text()
        assert secret_iban not in remaining, f"IBAN still present after redaction: {remaining!r}"
        assert "Max Mustermann" not in remaining
        assert "420 EUR" in remaining  # Unredacted text stays intact!

    # AES-256 Encryption & Decryption
    enc = encrypt_pdf(pdf, out, user_password="Geheim123!", allow_print=True, allow_copy=False, allow_edit=False)
    with fitz.open(enc["path"]) as locked:
        assert locked.is_encrypted and locked.authenticate("") == 0
        assert locked.authenticate("Geheim123!") > 0

    dec = decrypt_pdf(enc["path"], "Geheim123!", out)
    with fitz.open(dec["path"]) as unlocked:
        assert not unlocked.is_encrypted
        assert secret_iban in unlocked[0].get_text()
    print("[OK] #4 AES-256 Verschlüsseln, Entsperren & Echtes irreversibles Schwärzen")


def test_5_offline_ocr(tmp: Path) -> None:
    langs = get_ocr_languages()
    assert len(langs) >= 1, "No Windows OCR languages found"

    # Render a pure raster scan image (ZERO text layer!)
    scan_img = Image.new("RGB", (1200, 420), (255, 255, 255))
    d = ImageDraw.Draw(scan_img)
    font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 52)
    d.text((60, 80), "Rechnung 2026 — Gesamtbetrag", fill=(0, 0, 0), font=font)
    d.text((60, 200), "Prüfung erfolgreich Größe", fill=(0, 0, 0), font=font)
    scan_png = tmp / "scan_foto.png"
    scan_img.save(scan_png)

    # Convert to pure image-only PDF first
    scan_pdf = tmp / "scan_only.pdf"
    doc = fitz.open()
    pg = doc.new_page(width=595, height=260)
    pg.insert_image(pg.rect, filename=str(scan_png))
    doc.save(str(scan_pdf))
    doc.close()

    with fitz.open(str(scan_pdf)) as check:
        assert check[0].get_text().strip() == "", "Scan PDF should start with 0 text!"

    ocr_res = ocr_document(scan_pdf, tmp / "ocr_out", language_tag=langs[0]["tag"], dpi=240)
    assert ocr_res["word_count"] >= 4
    with fitz.open(ocr_res["path"]) as searchable:
        extracted = searchable[0].get_text()
        assert "Rechnung" in extracted and "Größe" in extracted, f"OCR text layer missing words: {extracted!r}"
    print(f"[OK] #5 Offline Windows-11 OCR ({langs[0]['tag']}, {ocr_res['word_count']} Wörter im unsichtbaren Layer)")


def test_6_compare(tmp: Path) -> None:
    pdf_a = _make_sample_pdf(tmp / "ver_a.pdf", ["Vertrag Version 1\nPreis: 100 EUR", "Unveränderte Seite"])
    pdf_b = _make_sample_pdf(tmp / "ver_b.pdf", ["Vertrag Version 2\nPreis: 125 EUR", "Unveränderte Seite"])

    cmp = compare_pdfs(pdf_a, pdf_b)
    assert cmp["changed_pages"] == 1 and cmp["identical_pages"] == 1
    assert cmp["pages"][0]["diff_percent"] > 0
    assert len(cmp["pages"][0]["text_changes"]) >= 2

    rep = export_compare_report(pdf_a, pdf_b, tmp / "cmp_out")
    assert rep["pages"] == 2
    print(f"[OK] #6 PDF-Vergleich ({cmp['changed_pages']} geändert, {cmp['identical_pages']} identisch + PDF-Bericht)")


def test_7_metadata(tmp: Path) -> None:
    pdf = _make_sample_pdf(tmp / "meta.pdf", ["Inhalt"])
    info = inspect_metadata(pdf)
    assert info["fields"]["author"] == "Max Mustermann"

    upd = update_metadata(pdf, {"title": "Neuer Titel", "author": "OfficialMelock", "subject": "Test", "keywords": "pdf", "creator": "Studio", "producer": "Studio"}, tmp / "m_out", anonymize=False)
    info2 = inspect_metadata(upd["path"])
    assert info2["fields"]["author"] == "OfficialMelock" and info2["fields"]["title"] == "Neuer Titel"

    anon = update_metadata(upd["path"], {}, tmp / "m_out", anonymize=True)
    info3 = inspect_metadata(anon["path"])
    assert info3["fields"]["author"] == "" and info3["fields"]["title"] == "" and not info3["has_xmp"]
    print("[OK] #7 Metadaten-Inspektor, Editor & Voll-Anonymisierung")


def test_8_heic_support(tmp: Path) -> None:
    import pillow_heif
    pillow_heif.register_heif_opener()
    heic_path = tmp / "handyfoto.heic"
    im = Image.new("RGB", (640, 480), (59, 130, 246))
    ImageDraw.Draw(im).rectangle([100, 100, 540, 380], fill=(255, 255, 255))
    im.save(heic_path, format="HEIF")

    res = convert_file_to_pdf(heic_path, tmp / "heic_out")
    assert Path(res["path"]).exists() and res["pages"] == 1
    print("[OK] #8 HEIC/HEIF-Konvertierung (Handyfoto -> PDF)")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pdf_mgr_pro_test_") as td:
        tmp = Path(td)
        test_1_seiten_studio(tmp)
        test_2_exporter(tmp)
        test_3_annotate(tmp)
        test_4_security_and_redaction(tmp)
        test_5_offline_ocr(tmp)
        test_6_compare(tmp)
        test_7_metadata(tmp)
        test_8_heic_support(tmp)
    print("\n=== ALL 8 PRO TOOL TESTS PASSED ===")


if __name__ == "__main__":
    main()
