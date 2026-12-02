"""Comprehensive automated tests for PDF Manager backend engines."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.compressor import compress_pdf
from backend.converter import convert_file_to_pdf
from backend.merger import merge_pdfs
from backend.utils import parse_page_ranges, render_pdf_preview_pages


def _make_rich_image(path: Path, size: tuple[int, int] = (2000, 1500), rgba: bool = False) -> None:
    mode = "RGBA" if rgba else "RGB"
    img = Image.new(mode, size, (240, 244, 255, 0) if rgba else (30, 41, 59))
    draw = ImageDraw.Draw(img)
    for i in range(0, size[0], 40):
        c = ((i * 7) % 255, (i * 13) % 255, (i * 23) % 255, 220 if rgba else 255)
        draw.rectangle([i, 0, i + 30, size[1]], fill=c[:4] if rgba else c[:3])
    draw.ellipse([200, 200, size[0] - 200, size[1] - 200], fill=(99, 102, 241, 180) if rgba else (99, 102, 241))
    img.save(path)


def test_page_range_parser() -> None:
    assert parse_page_ranges("", 5) == [0, 1, 2, 3, 4]
    assert parse_page_ranges("Alle", 4) == [0, 1, 2, 3]
    assert parse_page_ranges("1-3, 5", 6) == [0, 1, 2, 4]
    assert parse_page_ranges("4-2, 1", 5) == [3, 2, 1, 0]
    print("[OK] parse_page_ranges")


def test_conversions(tmp: Path) -> list[Path]:
    src_dir = tmp / "sources"
    out_dir = tmp / "converted"
    src_dir.mkdir()
    out_dir.mkdir()

    # 1. PNG (high-res)
    png_path = src_dir / "foto_urlaub.png"
    _make_rich_image(png_path, size=(1800, 1200))

    # 2. Transparent PNG
    rgba_path = src_dir / "logo_transparent.png"
    _make_rich_image(rgba_path, size=(800, 800), rgba=True)

    # 3. Multi-page TIFF
    tiff_path = src_dir / "scan_multi.tiff"
    f1 = Image.new("RGB", (600, 800), (220, 230, 250))
    f2 = Image.new("RGB", (600, 800), (250, 230, 220))
    f1.save(tiff_path, save_all=True, append_images=[f2])

    # 4. SVG
    svg_path = src_dir / "grafik.svg"
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200">'
        '<rect width="300" height="200" fill="#6366f1"/>'
        '<circle cx="150" cy="100" r="60" fill="#06b6d4"/>'
        '</svg>',
        encoding="utf-8",
    )

    # 5. Markdown with German umlauts
    md_path = src_dir / "notizen.md"
    md_path.write_text(
        "# Projektübersicht — ÄÖÜäöüß €\n\n"
        "Dies ist ein **moderner** Test mit *Formatierung* und Tabelle:\n\n"
        "| Punkt | Status |\n|---|---|\n| Konvertieren | Läuft |\n| Zusammenführen | Läuft |\n",
        encoding="utf-8",
    )

    # 6. CSV with German semicolons
    csv_path = src_dir / "umsatz.csv"
    csv_path.write_text("Monat;Umsatz (€);Größe\nJanuar;12500;Groß\nFebruar;14900;Sehr groß\n", encoding="utf-8")

    # 7. JSON
    json_path = src_dir / "config.json"
    json_path.write_text(json.dumps({"app": "PDF Manager", "sprache": "Deutsch (äöüß)"}, ensure_ascii=False), encoding="utf-8")

    # 8. HTML
    html_path = src_dir / "seite.html"
    html_path.write_text("<h1>Hallo Welt</h1><p>Schöne Grüße aus dem PDF Manager!</p>", encoding="utf-8")

    # 9. TXT
    txt_path = src_dir / "textdatei.txt"
    txt_path.write_text("Erste Zeile mit Umlauten: äöüß €\nZweite Zeile.\n", encoding="utf-8")

    # 10. DOCX
    import docx
    docx_path = src_dir / "bericht.docx"
    d = docx.Document()
    d.add_heading("Quartalsbericht", level=1)
    d.add_paragraph("Inhalt mit deutschen Umlauten: Prüfung, Größe, Übersicht.")
    d.save(str(docx_path))

    # 11. XLSX
    import openpyxl
    xlsx_path = src_dir / "tabelle.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Daten"
    ws.append(["Artikel", "Menge", "Preis"])
    ws.append(["Büroklammern", 42, "4,99 €"])
    wb.save(str(xlsx_path))

    # 12. PPTX
    from pptx import Presentation
    pptx_path = src_dir / "praesentation.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "PDF Manager Studio"
    slide.placeholders[1].text = "Automatische Präsentations-Konvertierung"
    prs.save(str(pptx_path))

    inputs = [
        png_path, rgba_path, tiff_path, svg_path, md_path,
        csv_path, json_path, html_path, txt_path, docx_path, xlsx_path, pptx_path,
    ]
    created_pdfs: list[Path] = []
    for src in inputs:
        res = convert_file_to_pdf(src, out_dir, options={"page_size": "a4", "orientation": "auto", "margin_mm": 12})
        out_p = Path(res["path"])
        assert out_p.exists() and out_p.stat().st_size > 200, f"Ungültiges PDF für {src.name}"
        assert res["pages"] >= 1, f"0 Seiten für {src.name}"
        assert res["thumbnail"].startswith("data:image/jpeg;base64,"), f"Kein Thumbnail für {src.name}"
        if src.suffix == ".tiff":
            assert res["pages"] == 2, f"Multi-Page TIFF sollte 2 Seiten haben, hat {res['pages']}"
        print(f"  [OK] {src.name:22s} -> {out_p.name} ({res['pages']} S., {res['size_formatted']}, {res['engine']})")
        created_pdfs.append(out_p)

    # Verify German umlauts survive in Markdown PDF text layer
    md_pdf = out_dir / "notizen.pdf"
    with fitz.open(str(md_pdf)) as doc:
        txt = doc[0].get_text()
        assert "Projektübersicht" in txt and "Läuft" in txt, f"Umlaute fehlen in Markdown PDF: {txt!r}"

    print("[OK] All 12 file format conversions verified!")
    return created_pdfs


def test_merge(pdfs: list[Path], tmp: Path) -> Path:
    out_dir = tmp / "merged"
    out_dir.mkdir()

    # Merge in reversed custom order, rotating item 0 by 90 deg and slicing multi-page TIFF
    tiff_pdf = next(p for p in pdfs if "scan_multi" in p.name)
    md_pdf = next(p for p in pdfs if "notizen" in p.name)
    png_pdf = next(p for p in pdfs if "foto_urlaub" in p.name)

    items = [
        {"path": str(md_pdf), "rotation": 0, "page_range": "", "label": "Notizen"},
        {"path": str(tiff_pdf), "rotation": 90, "page_range": "2, 1", "label": "Scan Umgekehrt"},
        {"path": str(png_pdf), "rotation": 0, "page_range": "1", "label": "Foto"},
    ]
    res = merge_pdfs(items, out_dir, output_name="Mein_Kombiniertes_PDF", add_bookmarks=True)
    merged_path = Path(res["path"])
    assert merged_path.exists()
    assert res["pages"] == 4, f"Expected 4 merged pages, got {res['pages']}"

    with fitz.open(str(merged_path)) as doc:
        assert doc[1].rotation == 90, f"Expected rotation 90 on page 2, got {doc[1].rotation}"
        toc = doc.get_toc()
        assert len(toc) == 3, f"Expected 3 bookmarks, got {toc}"
        assert toc[0][1] == "Notizen" and toc[1][1] == "Scan Umgekehrt"

    preview = render_pdf_preview_pages(merged_path, max_pages=10)
    assert len(preview["pages"]) == 4

    print(f"[OK] Merge verified: {merged_path.name} ({res['pages']} Seiten, {res['size_formatted']}, TOC={len(toc)})")
    return merged_path


def test_compress(tmp: Path) -> None:
    out_dir = tmp / "compressed"
    out_dir.mkdir()

    # Build a genuinely large multi-image PDF (simulating phone scans / big PNGs)
    fat_pdf = tmp / "grosses_dokument.pdf"
    doc = fitz.open()
    for i in range(3):
        img_p = tmp / f"big_{i}.png"
        # Noisy photographic-like high-res image saved lossless as PNG
        im = Image.new("RGB", (2400, 1800))
        px = im.load()
        for y in range(0, 1800, 3):
            for x in range(0, 2400, 3):
                val = ((x * 17 + y * 31 + i * 97) % 256)
                r = (val + x // 10) % 256
                g = (val * 2 + y // 8) % 256
                b = (255 - val) % 256
                for dy in range(3):
                    for dx in range(3):
                        px[x + dx, y + dy] = (r, g, b)
        im.save(img_p, format="PNG")
        page = doc.new_page(width=595, height=842)
        page.insert_text((50, 50), f"Scharfer Vektortext Seite {i + 1} — Prüfung!", fontsize=14)
        page.insert_image(fitz.Rect(40, 80, 555, 480), filename=str(img_p))
    doc.save(str(fat_pdf))
    doc.close()

    orig_size = fat_pdf.stat().st_size
    assert orig_size > 200_000, f"Test PDF too small: {orig_size}"

    # 1. Balanced preset (preserves vector text!)
    r_bal = compress_pdf(fat_pdf, out_dir, preset="balanced")
    assert r_bal["compressed_size"] < orig_size * 0.65, f"Balanced did not shrink enough: {r_bal}"
    with fitz.open(r_bal["path"]) as cdoc:
        assert "Scharfer Vektortext" in cdoc[0].get_text(), "Vector text should remain selectable!"
    print(f"  [OK] Balanced: {r_bal['original_size_formatted']} -> {r_bal['compressed_size_formatted']} (-{r_bal['saved_percent']}%, imgs={r_bal['images_optimized']})")

    # 2. Extreme + Grayscale
    r_ext = compress_pdf(fat_pdf, out_dir, preset="extreme", custom_options={"grayscale": True})
    assert r_ext["compressed_size"] < r_bal["compressed_size"], "Extreme grayscale should be even smaller"
    print(f"  [OK] Extreme Gray: {r_ext['original_size_formatted']} -> {r_ext['compressed_size_formatted']} (-{r_ext['saved_percent']}%)")

    # 3. Rasterize mode
    r_ras = compress_pdf(fat_pdf, out_dir, preset="strong", custom_options={"rasterize": True})
    assert r_ras["compressed_size"] < orig_size
    print(f"  [OK] Rasterize: {r_ras['original_size_formatted']} -> {r_ras['compressed_size_formatted']} (-{r_ras['saved_percent']}%)")

    # 4. Never-bigger safeguard on tiny pure-text PDF
    tiny_pdf = tmp / "winzig.pdf"
    tdoc = fitz.open()
    tp = tdoc.new_page()
    tp.insert_text((72, 72), "Hallo")
    tdoc.save(str(tiny_pdf), garbage=4, deflate=True, use_objstms=True)
    tdoc.close()
    r_tiny = compress_pdf(tiny_pdf, out_dir, preset="balanced")
    assert r_tiny["compressed_size"] <= tiny_pdf.stat().st_size, "Safeguard failed: output grew bigger!"
    print(f"  [OK] Safeguard on tiny PDF: {r_tiny['original_size_formatted']} -> {r_tiny['compressed_size_formatted']} (already_optimal={r_tiny['already_optimal']})")

    print("[OK] Compression engine fully verified!")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pdf_mgr_test_") as td:
        tmp = Path(td)
        test_page_range_parser()
        pdfs = test_conversions(tmp)
        test_merge(pdfs, tmp)
        test_compress(tmp)
    print("\n=== ALL BACKEND ENGINE TESTS PASSED ===")


if __name__ == "__main__":
    main()
