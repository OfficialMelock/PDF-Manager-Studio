"""Automated tests for Network Scanner/Printer discovery & Multi-Format Export (PDF, OCR-PDF, Word DOCX, PNG, JPG, TXT)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import docx
import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.scanner_tool import delete_scan_files, discover_devices, export_scanned_pages, list_staged_scans


def _make_fake_scan_page(path: Path, heading: str, body_lines: list[str]) -> Path:
    im = Image.new("RGB", (1400, 1980), (255, 255, 255))
    d = ImageDraw.Draw(im)
    f_head = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 58)
    f_body = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 34)
    d.text((100, 120), heading, fill=(15, 23, 42), font=f_head)
    y = 260
    for line in body_lines:
        if line == "":
            y += 55
        else:
            d.text((100, y), line, fill=(20, 20, 20), font=f_body)
            y += 50
    im.save(path, format="PNG")
    return path


def test_live_discovery() -> None:
    res = discover_devices(timeout=2.2)
    print(f"[OK] Discovery completed in {res['duration_ms']} ms: {len(res['scanners'])} scanners, {len(res['printers'])} printers")
    for s in res["scanners"]:
        print(f"  Scanner: {s['name']} | {s['protocol']} | IP={s.get('ip') or '-'} | eSCL={bool(s.get('escl_url'))} | WIA={bool(s.get('wia_id'))}")
    for p in res["printers"]:
        if not p["is_virtual"]:
            print(f"  Printer: {p['name']} | {p['status']} | IP={p.get('ip') or '-'} | Default={p['is_default']}")
    assert len(res["scanners"]) >= 1, "Expected at least 1 scanner on this system/network"
    assert len(res["printers"]) >= 1, "Expected at least 1 Windows printer"


def test_multiformat_export() -> None:
    with tempfile.TemporaryDirectory(prefix="pdf_scan_test_") as td:
        tmp = Path(td)
        p1 = _make_fake_scan_page(
            tmp / "scan_1.png",
            "Vertragsbestätigung 2026",
            [
                "Sehr geehrte Damen und Herren,",
                "dies ist ein automatisch gescanntes Testdokument mit",
                "deutschen Umlauten und Sonderzeichen: Größe und Prüfung.",
                "",
                "Der zweite Absatz prüft die automatische Absatzbildung im",
                "erzeugten Microsoft Word Dokument.",
            ],
        )
        p2 = _make_fake_scan_page(
            tmp / "scan_2.png",
            "Anhang und Übersicht",
            [
                "Auf Seite zwei stehen weitere wichtige Hinweise für die",
                "Archivierung als durchsuchbare PDF Datei.",
            ],
        )

        out_dir = tmp / "export"
        res = export_scanned_pages(
            page_specs=[{"path": str(p1), "rotation": 0}, {"path": str(p2), "rotation": 0}],
            output_dir=out_dir,
            base_name="Mein_Scan",
            formats={"pdf": True, "pdf_ocr": True, "docx": True, "png": True, "jpg": True, "txt": True},
            embed_scan_in_docx=False,
        )

        by_kind = {o["kind"]: o for o in res["outputs"]}
        assert set(by_kind.keys()) == {"pdf", "pdf_ocr", "docx", "png", "jpg", "txt"}, f"Missing formats: {by_kind.keys()}"
        assert res["total_words"] >= 20, f"Too few OCR words recognized: {res['total_words']}"

        # 1. Verify OCR-PDF has real searchable German text layer
        with fitz.open(by_kind["pdf_ocr"]["path"]) as doc:
            assert len(doc) == 2
            t1 = doc[0].get_text()
            t2 = doc[1].get_text()
            assert "Vertragsbestätigung" in t1 and "Größe" in t1, f"Missing OCR text in PDF p1: {t1!r}"
            assert "Übersicht" in t2, f"Missing OCR text in PDF p2: {t2!r}"

        # 2. Verify real editable Microsoft Word (.docx) with headings & paragraphs
        wdoc = docx.Document(by_kind["docx"]["path"])
        all_docx_text = "\n".join(p.text for p in wdoc.paragraphs if p.text.strip())
        assert "Vertragsbestätigung" in all_docx_text and "Größe" in all_docx_text, f"Word text missing: {all_docx_text!r}"
        assert "Übersicht" in all_docx_text
        headings = [p.text for p in wdoc.paragraphs if p.style and "Heading" in p.style.name]
        assert len(headings) >= 1, f"Expected reconstructed Word heading(s), got paragraphs: {[p.text for p in wdoc.paragraphs]}"

        # 3. Verify PNG folder, JPG folder, TXT file
        assert len(list(Path(by_kind["png"]["path"]).glob("*.png"))) == 2
        assert len(list(Path(by_kind["jpg"]["path"]).glob("*.jpg"))) == 2
        assert "Vertragsbestätigung" in Path(by_kind["txt"]["path"]).read_text(encoding="utf-8")

        print(f"[OK] Multi-Format Export verified (ALL 6 formats at once, {res['total_words']} OCR words, {len(headings)} Word headings)!")

        # 4. Verify scan folder listing & real physical deletion from disk
        scan_dir = tmp / "my_scans"
        scan_dir.mkdir()
        s1 = _make_fake_scan_page(scan_dir / "Scan_01.png", "Scan Eins", ["Test"])
        s2 = _make_fake_scan_page(scan_dir / "Scan_02.png", "Scan Zwei", ["Test"])
        staged = list_staged_scans(scan_dir)
        assert len(staged) == 2
        # Path-traversal guard: refuse deletion outside allowed_dir!
        blocked = delete_scan_files([s1])
        assert blocked["deleted"] == 0 and s1.exists(), "Expected delete_scan_files to refuse paths outside get_scan_dir()"
        # Authorized deletion inside the active scan_dir works cleanly
        del_res = delete_scan_files([s1], allowed_dir=scan_dir)
        assert del_res["deleted"] == 1 and not s1.exists() and s2.exists()
        assert len(list_staged_scans(scan_dir)) == 1
        print("[OK] Scan folder staging, path-traversal guard & permanent physical file deletion verified!")


if __name__ == "__main__":
    test_live_discovery()
    test_multiformat_export()
    print("\n=== ALL SCANNER & PRINTER TESTS PASSED ===")
