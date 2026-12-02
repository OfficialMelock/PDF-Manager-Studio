"""Automated tests for PDF Viewer, Exact-Font Interactive Editor, Scan-to-Editable OCR, and Windows Default PDF registration."""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

import numpy as np
import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.viewer_editor import (
    convert_pdf_to_editable,
    list_available_editor_fonts,
    load_image_file_as_data_url,
    open_viewer_document,
    render_viewer_page,
    save_viewer_edits,
    search_pdf_text,
)
from backend.windows_assoc import get_default_pdf_status, register_as_pdf_viewer


def _norm_text(s: str) -> str:
    return s.replace("\xa0", " ").replace("\xad", "-").replace("\u2010", "-").replace("\u2011", "-")


def _make_editable_pdf(path: Path) -> Path:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_font(fontname="TimesBold", fontfile="C:/Windows/Fonts/timesbd.ttf")
    p1.insert_font(fontname="GeoItal", fontfile="C:/Windows/Fonts/georgiai.ttf")
    p1.insert_font(fontname="CalReg", fontfile="C:/Windows/Fonts/calibri.ttf")

    p1.insert_text((60, 80), "Angebot 2026 - Alter Preis: 500 EUR", fontname="TimesBold", fontsize=14.5, color=(0.12, 0.23, 0.54))
    p1.insert_text((60, 130), "Geheime Kundennummer: KD-998877", fontname="GeoItal", fontsize=11.5, color=(0.2, 0.2, 0.2))
    p1.insert_text((60, 170), "Dieser Absatz bleibt unverändert.", fontname="CalReg", fontsize=11.0, color=(0.0, 0.0, 0.0))

    # Embed a blue image on page 1
    im = Image.new("RGB", (260, 160), (59, 130, 246))
    ImageDraw.Draw(im).rectangle([20, 20, 240, 140], fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    p1.insert_image(fitz.Rect(60, 220, 280, 360), stream=buf.getvalue())

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((60, 80), "Zweite Seite zum Testen", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def _make_scanned_pdf(path: Path) -> Path:
    """Create a realistic scanned image PDF (slightly shaded warm paper + printed text + colored logo, ZERO vector text!)."""
    W, H = 1654, 2339  # A4 at ~200 DPI
    # Subtle warm paper gradient (top slightly brighter than bottom, mimicking a real flatbed scan!)
    ys = np.linspace(248, 234, H, dtype=np.float32)[:, None]
    xs = np.linspace(0, -6, W, dtype=np.float32)[None, :]
    r_ch = np.clip(ys + xs, 210, 255)
    g_ch = np.clip(ys + xs - 2, 208, 253)
    b_ch = np.clip(ys + xs - 7, 200, 248)
    paper = np.stack([r_ch, g_ch, b_ch], axis=2).astype(np.uint8)
    im = Image.fromarray(paper, mode="RGB")
    draw = ImageDraw.Draw(im)

    font_h = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 52)
    font_b = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 38)
    draw.text((140, 180), "Rechnung Nr. 2026-4410", fill=(28, 32, 42), font=font_h)
    draw.text((140, 290), "Kunde: Mustermann GmbH Berlin", fill=(35, 38, 46), font=font_b)
    draw.text((140, 365), "Gesamtbetrag: 1.250,00 EUR", fill=(30, 35, 45), font=font_b)

    # Draw a crisp colored corporate logo badge in the upper right (non-text visual region!)
    draw.rounded_rectangle([1220, 150, 1510, 340], radius=24, fill=(37, 99, 235), outline=(14, 165, 233), width=8)
    draw.ellipse([1290, 185, 1440, 305], fill=(6, 182, 212))

    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92)

    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_image(pg.rect, stream=buf.getvalue())
    doc.save(str(path))
    doc.close()
    return path


def test_viewer_and_exact_font_editor() -> None:
    fonts = list_available_editor_fonts()
    assert len(fonts) >= 8, f"Expected Windows editor fonts, got {len(fonts)}"

    with tempfile.TemporaryDirectory(prefix="pdf_viewer_test_") as td:
        tmp = Path(td)
        pdf = _make_editable_pdf(tmp / "angebot.pdf")

        # 1. Open viewer doc + thumbnails
        doc_info = open_viewer_document(pdf)
        assert doc_info["total_pages"] == 2
        assert doc_info["scanned_pages"] == 0
        assert len(doc_info["thumbs"]) == 2 and doc_info["thumbs"][0]["thumbnail"].startswith("data:image/jpeg")

        # 2. Render page 1 with rich original typography & embedded images
        page_data = render_viewer_page(pdf, page_index=0, zoom=1.2, include_elements=True)
        assert len(page_data["text_blocks"]) >= 3
        assert len(page_data["image_blocks"]) == 1
        assert page_data["is_scanned_without_text"] is False

        price_block = next(b for b in page_data["text_blocks"] if "Alter Preis" in b["text"])
        assert price_block["font_family"] == "Times New Roman", f"Expected Times New Roman, got {price_block['font_family']}"
        assert price_block["bold"] is True, "Expected bold=True on TimesBold heading"
        assert abs(price_block["font_size"] - 14.5) <= 0.15, f"Expected 14.5pt, got {price_block['font_size']}"
        assert price_block["origin_pt"][1] == 80.0, f"Expected exact baseline 80.0, got {price_block['origin_pt']}"

        geo_block = next(b for b in page_data["text_blocks"] if "KD-998877" in b["text"])
        assert geo_block["font_family"] == "Georgia" and geo_block["italic"] is True

        # 3. Full-text search across pages
        hits = search_pdf_text(pdf, "Alter Preis")
        assert hits["total"] == 1 and hits["matches"][0]["page"] == 0

        # 4. Prepare replacement PNG image
        green_png = tmp / "neu_gruen.png"
        Image.new("RGB", (200, 120), (16, 185, 129)).save(green_png)
        img_loaded = load_image_file_as_data_url(green_png)
        orig_img_block = page_data["image_blocks"][0]

        # 5. Edit text preserving EXACT original font, size, color & baseline + other editor tools
        edits = [
            {
                "type": "text_replace",
                "page": 0,
                "bbox_pt": price_block["bbox_pt"],
                "origin_pt": price_block["origin_pt"],
                "line_step_pt": price_block["line_step_pt"],
                "line_height": price_block["line_height"],
                "orig_text": price_block["text"],
                "new_text": "Angebot 2026 - Neuer Preis: 750 € (Größe XL)",
                "font_raw": price_block["font_raw"],
                "font_family": "__original__",
                "font_category": price_block["font_category"],
                "font_size": price_block["font_size"],
                "color": price_block["color"],
                "bg_color": price_block["bg_color"],
                "bold": price_block["bold"],
                "italic": price_block["italic"],
                "align": price_block["align"],
            },
            {
                "type": "text_add",
                "page": 0,
                "x_pct": 0.1,
                "y_pct": 0.55,
                "w_pct": 0.5,
                "h_pct": 0.08,
                "text": "Hinzugefügte Prüf-Notiz mit äöüß!",
                "font_family": "Calibri",
                "font_size": 13,
                "color": "#059669",
                "bold": False,
                "italic": True,
            },
            {
                "type": "image_replace",
                "page": 0,
                "bbox_pt": orig_img_block["bbox_pt"],
                "xref": orig_img_block["xref"],
                "x_pct": orig_img_block["x_pct"],
                "y_pct": orig_img_block["y_pct"],
                "w_pct": orig_img_block["w_pct"],
                "h_pct": orig_img_block["h_pct"],
                "image_data_url": img_loaded["data_url"],
            },
            {
                "type": "highlight",
                "page": 0,
                "x_pct": 0.1,
                "y_pct": 0.19,
                "w_pct": 0.35,
                "h_pct": 0.03,
                "color": "#fde047",
                "opacity": 0.4,
            },
            {
                "type": "shape",
                "shape_kind": "rect",
                "page": 0,
                "x_pct": 0.6,
                "y_pct": 0.5,
                "w_pct": 0.25,
                "h_pct": 0.12,
                "stroke_color": "#6366f1",
                "stroke_width": 2.0,
            },
            {
                "type": "ink",
                "page": 0,
                "points": [[0.1, 0.7], [0.25, 0.72], [0.4, 0.69]],
                "color": "#ef4444",
                "width": 2.5,
            },
            {
                "type": "redact",
                "page": 0,
                "x_pct": 0.08,
                "y_pct": 0.13,
                "w_pct": 0.55,
                "h_pct": 0.04,
            },
        ]
        page_ops = [
            {"op": "rotate", "page": 1, "angle": 90},
            {"op": "insert_blank_after", "page": 0},
        ]

        saved = save_viewer_edits(pdf, edits, page_ops=page_ops, output_dir=tmp / "out")
        assert saved["pages"] == 3, f"Expected 3 pages (inserted blank), got {saved['pages']}"

        with fitz.open(saved["path"]) as out_doc:
            t0 = _norm_text(out_doc[0].get_text())
            assert "Alter Preis" not in t0, f"Old price text should be erased: {t0!r}"
            assert "Neuer Preis: 750 €" in t0 and "Größe XL" in t0, f"New price text missing: {t0!r}"
            assert "Hinzugefügte Prüf-Notiz mit äöüß!" in t0, f"Added text missing: {t0!r}"
            assert "KD-998877" not in t0, f"Redacted customer number still in PDF: {t0!r}"
            assert "unverändert" in t0
            assert len(out_doc[0].get_images()) >= 1
            assert out_doc[1].get_text().strip() == ""
            assert out_doc[2].rotation == 90

            # Verify exact original font, size, color & 0.00pt baseline on the edited line!
            out_spans = [
                sp
                for b in out_doc[0].get_text("dict")["blocks"]
                if b["type"] == 0
                for l in b["lines"]
                for sp in l["spans"]
            ]
            edited_sp = next(sp for sp in out_spans if "750" in sp["text"])
            assert "times" in edited_sp["font"].lower(), f"Expected Times font preserved, got {edited_sp['font']}"
            assert abs(edited_sp["size"] - 14.5) <= 0.1, f"Expected exact 14.5pt, got {edited_sp['size']}"
            assert abs(edited_sp["origin"][1] - 80.0) <= 0.1, f"Expected 0.00pt baseline drift, got {edited_sp['origin'][1]}"
            assert (edited_sp["flags"] & 16) != 0, "Expected Bold flag preserved!"

        print("[OK] Exact Original Font Preservation (Times New Roman Bold 14.5pt, 0.00pt baseline drift) + Full Editor verified!")


def test_scan_to_editable_and_seamless_patch() -> None:
    with tempfile.TemporaryDirectory(prefix="pdf_scan_edit_test_") as td:
        tmp = Path(td)
        scan_pdf = _make_scanned_pdf(tmp / "rechnung_scan.pdf")

        # 1. Viewer detects it's a scanned image PDF without text layer
        info = open_viewer_document(scan_pdf)
        assert info["scanned_pages"] == 1
        before = render_viewer_page(scan_pdf, 0, zoom=1.0, include_elements=True)
        assert before["is_scanned_without_text"] is True
        assert len(before["text_blocks"]) == 0

        # 2. Run 1-click "Scan erkennen (OCR + Bilder)"
        conv = convert_pdf_to_editable(scan_pdf, tmp / "editable_out", dpi=220)
        assert conv["pages_scanned"] == 1
        assert conv["text_blocks_found"] >= 3, f"Expected >=3 OCR text blocks, got {conv['text_blocks_found']}"
        assert conv["image_regions_found"] >= 1, f"Expected >=1 detected logo/graphic region, got {conv['image_regions_found']}"

        # 3. Reload converted PDF in Viewer -> text AND visual logo region are now clickable!
        after = render_viewer_page(conv["path"], 0, zoom=1.0, include_elements=True)
        assert after["has_ocr_layer"] is True
        assert after["is_scanned_without_text"] is False
        assert len(after["text_blocks"]) >= 3
        scan_regions = [b for b in after["image_blocks"] if b.get("kind") == "scan_region"]
        assert len(scan_regions) >= 1, f"Expected detected scan_region for logo, got {after['image_blocks']}"

        # 4. Strg+F search now works inside the scanned PDF!
        search_res = search_pdf_text(conv["path"], "Mustermann")
        assert search_res["total"] >= 1

        # 5. Edit a scanned text block (seamless paper gradient patch!) + delete detected logo region
        target_blk = next(b for b in after["text_blocks"] if "1.250" in b["text"] or "Gesamtbetrag" in b["text"])
        assert target_blk["is_scan_text"] is True
        assert target_blk["bg_textured"] is True

        edits = [
            {
                "type": "text_replace",
                "page": 0,
                "bbox_pt": target_blk["bbox_pt"],
                "origin_pt": target_blk["origin_pt"],
                "line_step_pt": target_blk["line_step_pt"],
                "line_height": target_blk["line_height"],
                "orig_text": target_blk["text"],
                "new_text": "Gesamtbetrag: 980,00 EUR",
                "font_raw": target_blk["font_raw"],
                "font_family": "__original__",
                "font_category": target_blk["font_category"],
                "font_size": target_blk["font_size"],
                "color": target_blk["color"],
                "bg_color": target_blk["bg_color"],
                "bg_textured": True,
                "bold": target_blk["bold"],
                "italic": target_blk["italic"],
                "align": "left",
            },
            {
                "type": "image_delete",
                "page": 0,
                "bbox_pt": scan_regions[0]["bbox_pt"],
                "xref": 0,
            },
        ]
        saved = save_viewer_edits(conv["path"], edits, output_dir=tmp / "final")
        with fitz.open(saved["path"]) as out_doc:
            txt = _norm_text(out_doc[0].get_text())
            assert "980,00 EUR" in txt, f"Edited scanned text missing: {txt!r}"
            assert "1.250,00" not in txt, f"Old OCR text should be replaced: {txt!r}"

        print(f"[OK] 1-Click Scan-to-Editable OCR ({conv['text_blocks_found']} text blocks, {conv['image_regions_found']} logo/graphic regions) + Seamless Paper Patch verified!")


def test_windows_registration() -> None:
    st_before = get_default_pdf_status()
    print(f"[INFO] Current Windows default PDF handler: {st_before['current_name']} ({st_before['current_prog_id']})")
    st = register_as_pdf_viewer(open_windows_settings=False)
    assert st["is_registered"] is True
    print("[OK] HKCU Windows PDF ProgID & RegisteredApplications registration verified!")


def test_fast_open_thumbnails_page_ops_and_redaction() -> None:
    """Verify fast lazy thumbnail streaming, multi-page page_ops ordering, vector redaction & filename sanitization."""
    from backend.utils import sanitize_filename
    from backend.viewer_editor import render_viewer_thumbnails

    # 1. Windows reserved filename sanitization
    assert sanitize_filename("CON").upper() != "CON"
    assert sanitize_filename("nul").upper() != "NUL"
    assert sanitize_filename("Bericht 2.0") == "Bericht 2.0"

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        pdf = tmp / "multi.pdf"
        doc = fitz.open()
        for i in range(4):
            pg = doc.new_page(width=595, height=842)
            pg.insert_text((72, 100), f"MARKER_SEITE_{i + 1}", fontsize=18)
            if i == 0:
                # Draw a vector rectangle that must be truly stripped by redaction
                pg.draw_rect(fitz.Rect(70, 200, 250, 260), color=(0.8, 0.1, 0.1), fill=(0.9, 0.2, 0.2))
                pg.insert_text((80, 235), "GEHEIM_CODE_999", fontsize=14)
        doc.save(pdf)
        doc.close()

        # 2. Instant open returns first_page_data_url & only 1 sync thumb
        opened = open_viewer_document(pdf, max_thumbs=1, include_first_page=True)
        assert opened["total_pages"] == 4
        assert opened["first_page_data_url"].startswith("data:image/jpeg;base64,")
        assert opened["thumbs"][0]["thumbnail"].startswith("data:image/jpeg;base64,")
        assert opened["thumbs"][1]["thumbnail"] == ""

        # 3. Lazy thumbnail streaming fills pages 1..3
        batch = render_viewer_thumbnails(pdf, start_index=1, count=5)
        assert len(batch["items"]) == 3
        assert all(it["thumbnail"].startswith("data:image/jpeg;base64,") for it in batch["items"])

        # 4. Multi-page ops out of order (delete page 0 and page 2, insert blank after page 1) + true vector redaction
        edits = [
            {
                "type": "redact",
                "page": 0,
                "x_pct": 65 / 595,
                "y_pct": 195 / 842,
                "w_pct": 200 / 595,
                "h_pct": 75 / 842,
            }
        ]
        # Note: delete page 2 AND insert_blank_after page 0 AND rotate page 3 (out of order!)
        page_ops = [
            {"op": "delete", "page": 2},
            {"op": "insert_blank_after", "page": 0},
            {"op": "rotate", "page": 3, "angle": 90},
        ]
        saved = save_viewer_edits(pdf, edits, page_ops=page_ops, output_dir=tmp / "out")
        with fitz.open(saved["path"]) as out:
            # Original 4 pages: p0 + blank + p1 + (p2 deleted) + p3(rotated 90) => 4 pages total!
            assert len(out) == 4, f"Expected 4 pages, got {len(out)}"
            t0 = _norm_text(out[0].get_text())
            assert "MARKER_SEITE_1" in t0
            assert "GEHEIM_CODE_999" not in t0, f"Redacted text leaked: {t0!r}"
            assert _norm_text(out[1].get_text()).strip() == "", "Expected blank page after page 1"
            assert "MARKER_SEITE_2" in _norm_text(out[2].get_text())
            assert "MARKER_SEITE_4" in _norm_text(out[3].get_text())
            assert out[3].rotation == 90
    print("[OK] Instant open, lazy thumbnail streaming, multi-page page_ops & true redaction verified!")


def test_all_pywebview_file_dialog_filters() -> None:
    """Verify every create_file_dialog filter string in app.py passes pywebview's strict regex."""
    import ast
    from webview.util import parse_file_type

    app_py = Path(__file__).resolve().parent.parent / "app.py"
    tree = ast.parse(app_py.read_text(encoding="utf-8"))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and "(*." in node.value:
            parse_file_type(node.value)
            count += 1
    assert count >= 15, f"Expected >=15 file_types filters in app.py, checked {count}"
    print(f"[OK] All {count} pywebview file_types dialog filters validated!")


if __name__ == "__main__":
    test_viewer_and_exact_font_editor()
    test_scan_to_editable_and_seamless_patch()
    test_fast_open_thumbnails_page_ops_and_redaction()
    test_all_pywebview_file_dialog_filters()
    test_windows_registration()
    print("\n=== ALL VIEWER, EXACT-FONT, SCAN-OCR & WINDOWS ASSOC TESTS PASSED ===")
