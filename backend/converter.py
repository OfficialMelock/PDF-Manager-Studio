"""Universal multi-format file-to-PDF converter."""

from __future__ import annotations

import csv
import gc
import html
import io
import json
import shutil
import threading
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageOps, ImageSequence

_HEIF_INIT_DONE = False
_HEIF_LOCK = threading.Lock()
HEIF_SUPPORTED = True


def _ensure_heif_registered() -> None:
    global _HEIF_INIT_DONE, HEIF_SUPPORTED
    if _HEIF_INIT_DONE:
        return
    with _HEIF_LOCK:
        if _HEIF_INIT_DONE:
            return
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
            HEIF_SUPPORTED = True
        except Exception:
            HEIF_SUPPORTED = False
        _HEIF_INIT_DONE = True

from .utils import format_bytes, get_pdf_info, unique_output_path

IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".ico",
    ".jfif", ".ppm", ".heic", ".heif", ".avif",
}
SVG_EXTS = {".svg"}
WORD_EXTS = {".docx", ".doc", ".rtf", ".odt"}
EXCEL_EXTS = {".xlsx", ".xls", ".ods"}
POWERPOINT_EXTS = {".pptx", ".ppt", ".odp"}
MARKDOWN_EXTS = {".md", ".markdown"}
HTML_EXTS = {".html", ".htm"}
CSV_EXTS = {".csv", ".tsv"}
TEXT_CODE_EXTS = {
    ".txt", ".log", ".json", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".toml",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".scss", ".sql", ".cs", ".java",
    ".c", ".cpp", ".h", ".hpp", ".go", ".rs", ".php", ".rb", ".ps1", ".sh", ".bat", ".env",
}
MUPDF_NATIVE_EXTS = {".epub", ".xps", ".oxps", ".fb2", ".cbz"}
PDF_EXTS = {".pdf"}

ALL_SUPPORTED_EXTS = (
    IMAGE_EXTS
    | SVG_EXTS
    | WORD_EXTS
    | EXCEL_EXTS
    | POWERPOINT_EXTS
    | MARKDOWN_EXTS
    | HTML_EXTS
    | CSV_EXTS
    | TEXT_CODE_EXTS
    | MUPDF_NATIVE_EXTS
    | PDF_EXTS
)

PAGE_SIZES_PT = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
    "a3": (841.89, 1190.55),
}

BASE_DOC_CSS = """
body {
    font-family: sans-serif;
    font-size: 10.5pt;
    line-height: 1.5;
    color: #181c24;
    margin: 0;
}
h1 { font-size: 20pt; color: #0f172a; margin: 0 0 10pt 0; border-bottom: 1.5pt solid #e2e8f0; padding-bottom: 6pt; }
h2 { font-size: 15pt; color: #1e293b; margin: 16pt 0 7pt 0; }
h3 { font-size: 12.5pt; color: #334155; margin: 12pt 0 5pt 0; }
p { margin: 0 0 8pt 0; }
a { color: #2563eb; text-decoration: underline; }
blockquote {
    margin: 10pt 0;
    padding: 8pt 12pt;
    border-left: 3pt solid #6366f1;
    background-color: #f8fafc;
    color: #334155;
}
code {
    font-family: monospace;
    font-size: 9pt;
    background-color: #f1f5f9;
    padding: 1pt 3pt;
    border-radius: 3pt;
}
pre {
    font-family: monospace;
    font-size: 8.5pt;
    line-height: 1.42;
    background-color: #f8fafc;
    border: 0.75pt solid #e2e8f0;
    padding: 9pt;
    white-space: pre-wrap;
    word-wrap: break-word;
    margin: 8pt 0;
}
table {
    width: 100%;
    border-collapse: collapse;
    margin: 10pt 0;
    font-size: 9pt;
}
th {
    background-color: #1e293b;
    color: #ffffff;
    text-align: left;
    padding: 6pt 7pt;
    border: 0.5pt solid #cbd5e1;
    font-weight: bold;
}
td {
    padding: 5pt 7pt;
    border: 0.5pt solid #cbd5e1;
    vertical-align: top;
}
tr:nth-child(even) td {
    background-color: #f8fafc;
}
.meta-bar {
    font-size: 8.5pt;
    color: #64748b;
    margin-bottom: 12pt;
    padding-bottom: 6pt;
    border-bottom: 0.75pt solid #e2e8f0;
}
.slide-box {
    border: 1pt solid #cbd5e1;
    padding: 16pt;
    margin-bottom: 14pt;
    background-color: #ffffff;
    page-break-inside: avoid;
}
.slide-num {
    font-size: 8.5pt;
    color: #6366f1;
    font-weight: bold;
    margin-bottom: 6pt;
}
"""


def classify_extension(ext: str) -> dict[str, Any]:
    e = ext.lower()
    if e in IMAGE_EXTS or e in SVG_EXTS:
        return {"category": "Bild", "badge": "IMG", "supported": True}
    if e in WORD_EXTS:
        return {"category": "Word-Dokument", "badge": "DOC", "supported": True}
    if e in EXCEL_EXTS:
        return {"category": "Excel-Tabelle", "badge": "XLS", "supported": True}
    if e in POWERPOINT_EXTS:
        return {"category": "Präsentation", "badge": "PPT", "supported": True}
    if e in MARKDOWN_EXTS:
        return {"category": "Markdown", "badge": "MD", "supported": True}
    if e in HTML_EXTS:
        return {"category": "Webseite (HTML)", "badge": "HTML", "supported": True}
    if e in CSV_EXTS:
        return {"category": "Tabelle (CSV)", "badge": "CSV", "supported": True}
    if e in TEXT_CODE_EXTS:
        return {"category": "Text / Code", "badge": "TXT", "supported": True}
    if e in MUPDF_NATIVE_EXTS:
        return {"category": "Dokument / E-Book", "badge": "DOC", "supported": True}
    if e in PDF_EXTS:
        return {"category": "PDF", "badge": "PDF", "supported": True}
    return {"category": "Unbekannt", "badge": "FILE", "supported": False}


def inspect_input_file(file_path: str | Path) -> dict[str, Any]:
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Datei nicht gefunden: {p}")
    info = classify_extension(p.suffix)
    size = p.stat().st_size
    return {
        "path": str(p),
        "name": p.name,
        "stem": p.stem,
        "ext": p.suffix.lower(),
        "size": size,
        "size_formatted": format_bytes(size),
        "category": info["category"],
        "badge": info["badge"],
        "supported": info["supported"],
    }


def _resolve_page_rect(page_size: str, orientation: str, content_aspect: float | None = None) -> fitz.Rect:
    w, h = PAGE_SIZES_PT.get(page_size.lower(), PAGE_SIZES_PT["a4"])
    ori = orientation.lower()
    if ori == "landscape":
        return fitz.Rect(0, 0, h, w)
    if ori == "portrait":
        return fitz.Rect(0, 0, w, h)
    # Auto orientation
    if content_aspect is not None and content_aspect > 1.15:
        return fitz.Rect(0, 0, h, w)
    return fitz.Rect(0, 0, w, h)


def _read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _html_to_pdf(
    html_body: str,
    out_pdf: Path,
    page_size: str = "a4",
    orientation: str = "portrait",
    margin_mm: float = 15.0,
    extra_css: str = "",
) -> None:
    rect = _resolve_page_rect(page_size, orientation)
    margin_pt = max(0.0, float(margin_mm)) * 72.0 / 25.4
    where = fitz.Rect(
        margin_pt,
        margin_pt,
        max(rect.width - margin_pt, margin_pt + 72.0),
        max(rect.height - margin_pt, margin_pt + 72.0),
    )
    full_html = f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>{html_body}</body></html>"
    story = fitz.Story(html=full_html, user_css=BASE_DOC_CSS + "\n" + extra_css)
    writer = fitz.DocumentWriter(str(out_pdf))
    try:
        more = True
        pages_written = 0
        while more and pages_written < 1000:
            dev = writer.begin_page(rect)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            pages_written += 1
    finally:
        writer.close()


def _safe_dpi_pair(dpi_info: Any) -> tuple[float, float]:
    try:
        if isinstance(dpi_info, (tuple, list)) and len(dpi_info) >= 2:
            dx, dy = float(dpi_info[0]), float(dpi_info[1])
            return (dx if 50.0 <= dx <= 1200.0 else 150.0, dy if 50.0 <= dy <= 1200.0 else 150.0)
        if isinstance(dpi_info, (tuple, list)) and len(dpi_info) == 1:
            d = float(dpi_info[0])
            val = d if 50.0 <= d <= 1200.0 else 150.0
            return (val, val)
    except Exception:
        pass
    return (150.0, 150.0)


def _convert_image_to_pdf(
    src: Path,
    out_pdf: Path,
    page_size: str = "a4",
    orientation: str = "auto",
    margin_mm: float = 10.0,
) -> str:
    if src.suffix.lower() in {".heic", ".heif", ".avif"}:
        _ensure_heif_registered()
    doc = fitz.open()
    try:
        with Image.open(src) as im:
            is_multi = getattr(im, "n_frames", 1) > 1 and src.suffix.lower() in {".tif", ".tiff", ".gif"}
            frame_iter = ImageSequence.Iterator(im) if is_multi else [im]

            for raw_frame in frame_iter:
                frame = ImageOps.exif_transpose(raw_frame.copy())
                try:
                    if frame.mode in ("RGBA", "LA") or (frame.mode == "P" and "transparency" in frame.info):
                        bg = Image.new("RGB", frame.size, (255, 255, 255))
                        rgba = frame.convert("RGBA")
                        bg.paste(rgba, mask=rgba.split()[3])
                        rgb = bg
                    elif frame.mode != "RGB":
                        rgb = frame.convert("RGB")
                    else:
                        rgb = frame

                    buf = io.BytesIO()
                    if src.suffix.lower() in {".png", ".bmp", ".ico", ".gif"} and rgb.width * rgb.height <= 4_000_000:
                        rgb.save(buf, format="PNG", optimize=True)
                    else:
                        rgb.save(buf, format="JPEG", quality=92, optimize=True)
                    img_bytes = buf.getvalue()

                    img_w, img_h = rgb.size
                    aspect = img_w / max(img_h, 1)

                    if page_size.lower() == "fit":
                        dpi_x, dpi_y = _safe_dpi_pair(raw_frame.info.get("dpi"))
                        pw = img_w * 72.0 / dpi_x
                        ph = img_h * 72.0 / dpi_y
                        page = doc.new_page(width=pw, height=ph)
                        page.insert_image(fitz.Rect(0, 0, pw, ph), stream=img_bytes)
                    else:
                        rect = _resolve_page_rect(page_size, orientation, content_aspect=aspect)
                        page = doc.new_page(width=rect.width, height=rect.height)
                        margin_pt = max(0.0, float(margin_mm)) * 72.0 / 25.4
                        avail_w = max(rect.width - 2 * margin_pt, 36.0)
                        avail_h = max(rect.height - 2 * margin_pt, 36.0)
                        scale = min(avail_w / img_w, avail_h / img_h)
                        draw_w = img_w * scale
                        draw_h = img_h * scale
                        x0 = (rect.width - draw_w) / 2.0
                        y0 = (rect.height - draw_h) / 2.0
                        page.insert_image(fitz.Rect(x0, y0, x0 + draw_w, y0 + draw_h), stream=img_bytes)
                finally:
                    try:
                        frame.close()
                    except Exception:
                        pass

        doc.save(str(out_pdf), garbage=3, deflate=True)
    finally:
        doc.close()
    return "Bild-Engine (Pillow + PyMuPDF)"


def _convert_mupdf_native(
    src: Path,
    out_pdf: Path,
    page_size: str = "a4",
    orientation: str = "auto",
    margin_mm: float = 10.0,
) -> str:
    with fitz.open(str(src)) as src_doc:
        if len(src_doc) == 0:
            raise ValueError(f"Die Datei '{src.name}' enthält keine darstellbaren Seiten.")
        pdf_bytes = src_doc.convert_to_pdf()
    if src.suffix.lower() in SVG_EXTS and page_size.lower() != "fit":
        with fitz.open("pdf", pdf_bytes) as svg_pdf:
            if len(svg_pdf) == 0:
                raise ValueError(f"SVG '{src.name}' konnte nicht gerendert werden.")
            r = svg_pdf[0].rect
            aspect = r.width / max(r.height, 1.0)
            target_rect = _resolve_page_rect(page_size, orientation, content_aspect=aspect)
            margin_pt = max(0.0, float(margin_mm)) * 72.0 / 25.4
            avail = fitz.Rect(
                margin_pt,
                margin_pt,
                max(target_rect.width - margin_pt, margin_pt + 72.0),
                max(target_rect.height - margin_pt, margin_pt + 72.0),
            )
            out_doc = fitz.open()
            try:
                page = out_doc.new_page(width=target_rect.width, height=target_rect.height)
                page.show_pdf_page(avail, svg_pdf, 0, keep_proportion=True)
                out_doc.save(str(out_pdf), garbage=3, deflate=True)
            finally:
                out_doc.close()
    else:
        with fitz.open("pdf", pdf_bytes) as converted:
            converted.save(str(out_pdf), garbage=3, deflate=True)
    return "Vektor/Dokument-Engine (PyMuPDF)"


def _convert_office_com_sta(src: Path, out_pdf: Path) -> str:
    """Execute Office COM conversion inside a clean STA apartment with safe teardown."""
    import pythoncom
    import win32com.client

    ext = src.suffix.lower()
    abs_src = str(src.resolve())
    abs_out = str(out_pdf.resolve())

    co_init = False
    try:
        pythoncom.CoInitialize()
        co_init = True
    except Exception:
        co_init = False

    app = None
    doc = None
    quit_app = True
    try:
        if ext in WORD_EXTS:
            app = win32com.client.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(
                abs_src,
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
                PasswordDocument="",
                WritePasswordDocument="",
            )
            doc.ExportAsFixedFormat(
                OutputFileName=abs_out,
                ExportFormat=17,
                OpenAfterExport=False,
                OptimizeFor=0,
                CreateBookmarks=1,
            )
            return "Microsoft Word (Originalgetreu)"

        if ext in EXCEL_EXTS:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            doc = app.Workbooks.Open(
                abs_src,
                UpdateLinks=0,
                ReadOnly=True,
                Password="",
                WriteResPassword="",
                IgnoreReadOnlyRecommended=True,
            )
            for sheet in doc.Worksheets:
                try:
                    sheet.PageSetup.Zoom = False
                    sheet.PageSetup.FitToPagesWide = 1
                    sheet.PageSetup.FitToPagesTall = False
                except Exception:
                    pass
            doc.ExportAsFixedFormat(0, abs_out)
            return "Microsoft Excel (Originalgetreu)"

        if ext in POWERPOINT_EXTS:
            # PowerPoint is single-instance on Windows: NEVER kill user's already-open PowerPoint!
            had_existing_ppt = False
            try:
                existing_app = win32com.client.GetActiveObject("PowerPoint.Application")
                had_existing_ppt = existing_app is not None
                existing_app = None
            except Exception:
                had_existing_ppt = False

            app = win32com.client.DispatchEx("PowerPoint.Application")
            try:
                app.DisplayAlerts = 1  # ppAlertsNone
            except Exception:
                pass
            if had_existing_ppt or int(getattr(app.Presentations, "Count", 0)) > 0:
                quit_app = False
            doc = app.Presentations.Open(abs_src, ReadOnly=True, Untitled=False, WithWindow=False)
            doc.SaveAs(abs_out, 32)
            return "Microsoft PowerPoint (Originalgetreu)"

        raise RuntimeError(f"Kein Office-Handler für {ext}")
    finally:
        try:
            if doc is not None:
                if ext in WORD_EXTS:
                    doc.Close(SaveChanges=0)
                elif ext in EXCEL_EXTS:
                    doc.Close(SaveChanges=False)
                elif ext in POWERPOINT_EXTS:
                    doc.Close()
        except Exception:
            pass
        try:
            if app is not None and quit_app:
                app.Quit()
        except Exception:
            pass
        doc = None
        app = None
        gc.collect()
        if co_init:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _convert_office_com(src: Path, out_pdf: Path) -> str:
    """Run Office COM conversion in a dedicated STA thread so MTA caller threads never hit RPC_E_CHANGED_MODE."""
    result: list[str] = []
    err: list[BaseException] = []

    def _runner() -> None:
        try:
            result.append(_convert_office_com_sta(src, out_pdf))
        except BaseException as exc:
            err.append(exc)

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=90.0)
    if t.is_alive():
        raise TimeoutError(f"Microsoft Office antwortete nicht rechtzeitig für '{src.name}'.")
    if err:
        raise err[0]
    if not result:
        raise RuntimeError("Office-Konvertierung fehlgeschlagen.")
    return result[0]


def _convert_docx_fallback(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    import docx

    d = docx.Document(str(src))
    parts: list[str] = []
    for p in d.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        style = (p.style.name or "").lower() if p.style else ""
        escaped = html.escape(txt)
        if "heading 1" in style or "überschrift 1" in style or "title" in style:
            parts.append(f"<h1>{escaped}</h1>")
        elif "heading 2" in style or "überschrift 2" in style:
            parts.append(f"<h2>{escaped}</h2>")
        elif "heading 3" in style or "überschrift 3" in style:
            parts.append(f"<h3>{escaped}</h3>")
        else:
            parts.append(f"<p>{escaped}</p>")

    for table in d.tables:
        rows_html = []
        for idx, row in enumerate(table.rows):
            tag = "th" if idx == 0 else "td"
            cells = "".join(f"<{tag}>{html.escape(c.text.strip())}</{tag}>" for c in row.cells)
            rows_html.append(f"<tr>{cells}</tr>")
        if rows_html:
            parts.append(f"<table>{''.join(rows_html)}</table>")

    body = "\n".join(parts) or f"<p><em>Leeres Dokument: {html.escape(src.name)}</em></p>"
    _html_to_pdf(body, out_pdf, page_size=page_size, orientation=orientation, margin_mm=margin_mm)
    return "DOCX Offline-Engine"


def _convert_xlsx_fallback(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(str(src), data_only=True, read_only=True)
    parts: list[str] = []
    max_cols = 1
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if all(v is None or str(v).strip() == "" for v in row):
                    continue
                vals = ["" if v is None else str(v) for v in row]
                max_cols = max(max_cols, len(vals))
                tag = "th" if r_idx == 0 else "td"
                cells = "".join(f"<{tag}>{html.escape(v)}</{tag}>" for v in vals)
                rows.append(f"<tr>{cells}</tr>")
                if len(rows) >= 500:
                    break
            parts.append(f"<h2>{html.escape(sheet_name)}</h2>")
            if rows:
                parts.append(f"<table>{''.join(rows)}</table>")
            else:
                parts.append("<p><em>Leeres Arbeitsblatt</em></p>")
    finally:
        wb.close()

    eff_orientation = "landscape" if (orientation == "auto" and max_cols > 5) else orientation
    _html_to_pdf("\n".join(parts), out_pdf, page_size=page_size, orientation=eff_orientation, margin_mm=margin_mm)
    return "XLSX Offline-Engine"


def _convert_pptx_fallback(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    from pptx import Presentation

    prs = Presentation(str(src))
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        slide_lines = [f"<div class='slide-num'>Folie {idx}</div>"]
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    txt = p.text.strip()
                    if txt:
                        slide_lines.append(f"<p>{html.escape(txt)}</p>")
        parts.append(f"<div class='slide-box'>{''.join(slide_lines)}</div>")

    eff_orientation = "landscape" if orientation == "auto" else orientation
    body = "\n".join(parts) or "<p><em>Leere Präsentation</em></p>"
    _html_to_pdf(body, out_pdf, page_size=page_size, orientation=eff_orientation, margin_mm=margin_mm)
    return "PPTX Offline-Engine"


def _convert_csv_to_pdf(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    text = _read_text_auto(src)
    sample = text[:4096]
    delimiter = "\t" if src.suffix.lower() == ".tsv" else ","
    if src.suffix.lower() == ".csv":
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except Exception:
            if sample.count(";") > sample.count(","):
                delimiter = ";"

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows_html: list[str] = []
    max_cols = 1
    truncated = False
    for idx, row in enumerate(reader):
        if not any(cell.strip() for cell in row):
            continue
        if len(rows_html) >= 1500:
            truncated = True
            break
        max_cols = max(max_cols, len(row))
        tag = "th" if idx == 0 else "td"
        cells = "".join(f"<{tag}>{html.escape(c)}</{tag}>" for c in row)
        rows_html.append(f"<tr>{cells}</tr>")

    header = f"<h1>{html.escape(src.stem)}</h1><div class='meta-bar'>Quelldatei: {html.escape(src.name)}</div>"
    note = "<p><em>Hinweis: Nach 1.500 Zeilen gekürzt.</em></p>" if truncated else ""
    table_html = f"<table>{''.join(rows_html)}</table>{note}" if rows_html else "<p><em>Leere CSV-Datei</em></p>"
    eff_orientation = "landscape" if (orientation == "auto" and max_cols > 5) else orientation
    _html_to_pdf(header + table_html, out_pdf, page_size=page_size, orientation=eff_orientation, margin_mm=margin_mm)
    return "Tabellen-Engine (CSV → PDF)"


def _convert_markdown_to_pdf(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    from markdown_it import MarkdownIt

    text = _read_text_auto(src)
    md = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    rendered = md.render(text)
    _html_to_pdf(rendered, out_pdf, page_size=page_size, orientation=orientation, margin_mm=margin_mm)
    return "Markdown-Engine"


def _convert_html_to_pdf(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    raw = _read_text_auto(src)
    rect = _resolve_page_rect(page_size, orientation)
    margin_pt = max(0.0, float(margin_mm)) * 72.0 / 25.4
    where = fitz.Rect(
        margin_pt,
        margin_pt,
        max(rect.width - margin_pt, margin_pt + 72.0),
        max(rect.height - margin_pt, margin_pt + 72.0),
    )
    story = fitz.Story(html=raw, user_css="body { font-family: sans-serif; color: #181c24; }")
    writer = fitz.DocumentWriter(str(out_pdf))
    try:
        more = True
        pages_written = 0
        while more and pages_written < 1000:
            dev = writer.begin_page(rect)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            pages_written += 1
    finally:
        writer.close()
    return "HTML-Engine (PyMuPDF Story)"


def _convert_text_to_pdf(src: Path, out_pdf: Path, page_size: str, orientation: str, margin_mm: float) -> str:
    text = _read_text_auto(src)
    ext = src.suffix.lower()
    if ext == ".json":
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception:
            pass

    title = html.escape(src.name)
    escaped = html.escape(text)
    if ext in {".txt", ".log"}:
        # Clean readable paragraphs / preserved line breaks
        body = (
            f"<div class='meta-bar'><strong>{title}</strong></div>"
            f"<pre style='background:transparent;border:none;padding:0;font-size:9.5pt;'>{escaped}</pre>"
        )
    else:
        body = (
            f"<div class='meta-bar'><strong>{title}</strong> · Quellcode / Daten</div>"
            f"<pre>{escaped}</pre>"
        )

    eff_orientation = "portrait" if orientation == "auto" else orientation
    _html_to_pdf(body, out_pdf, page_size=page_size, orientation=eff_orientation, margin_mm=margin_mm)
    return "Text-/Code-Engine"


def convert_file_to_pdf(
    input_path: str | Path,
    output_dir: Path,
    options: dict[str, Any] | None = None,
    custom_output_path: Path | None = None,
) -> dict[str, Any]:
    """Convert any supported file into a PDF and return rich metadata."""
    opts = options or {}
    page_size = str(opts.get("page_size", "a4"))
    orientation = str(opts.get("orientation", "auto"))
    margin_mm = float(opts.get("margin_mm", 12.0))

    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Datei existiert nicht: {src}")

    ext = src.suffix.lower()
    out_pdf = custom_output_path or unique_output_path(output_dir, src.stem, ".pdf")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    engine = ""
    if ext in PDF_EXTS:
        # Validate PDF integrity BEFORE copying into output folder
        with fitz.open(str(src)) as check_doc:
            if check_doc.is_encrypted and not check_doc.authenticate(""):
                raise ValueError(f"'{src.name}' ist passwortgeschützt und kann nicht direkt übernommen werden.")
        shutil.copy2(src, out_pdf)
        engine = "PDF (Direktübernahme)"
    elif ext in IMAGE_EXTS:
        engine = _convert_image_to_pdf(src, out_pdf, page_size=page_size, orientation=orientation, margin_mm=margin_mm)
    elif ext in SVG_EXTS or ext in MUPDF_NATIVE_EXTS:
        engine = _convert_mupdf_native(src, out_pdf, page_size=page_size, orientation=orientation, margin_mm=margin_mm)
    elif ext in WORD_EXTS | EXCEL_EXTS | POWERPOINT_EXTS:
        try:
            engine = _convert_office_com(src, out_pdf)
        except Exception:
            if ext == ".docx":
                engine = _convert_docx_fallback(src, out_pdf, page_size, orientation, margin_mm)
            elif ext == ".xlsx":
                engine = _convert_xlsx_fallback(src, out_pdf, page_size, orientation, margin_mm)
            elif ext == ".pptx":
                engine = _convert_pptx_fallback(src, out_pdf, page_size, orientation, margin_mm)
            else:
                raise RuntimeError(
                    f"Für '{src.name}' wird Microsoft Office benötigt oder das Format muss als .docx/.xlsx/.pptx vorliegen."
                )
    elif ext in MARKDOWN_EXTS:
        engine = _convert_markdown_to_pdf(src, out_pdf, page_size, orientation, margin_mm)
    elif ext in HTML_EXTS:
        engine = _convert_html_to_pdf(src, out_pdf, page_size, orientation, margin_mm)
    elif ext in CSV_EXTS:
        engine = _convert_csv_to_pdf(src, out_pdf, page_size, orientation, margin_mm)
    elif ext in TEXT_CODE_EXTS:
        engine = _convert_text_to_pdf(src, out_pdf, page_size, orientation, margin_mm)
    else:
        # Attempt safe UTF-8 text fallback reading ONLY the first 4 KB (never whole multi-GB files!)
        with src.open("rb") as fh:
            raw_head = fh.read(4096)
        if b"\x00" not in raw_head:
            engine = _convert_text_to_pdf(src, out_pdf, page_size, orientation, margin_mm)
        else:
            raise ValueError(f"Dateiformat '{ext or 'ohne Endung'}' wird nicht unterstützt.")

    pdf_meta = get_pdf_info(out_pdf, include_thumbnail=True)
    pdf_meta["source_path"] = str(src)
    pdf_meta["source_name"] = src.name
    pdf_meta["engine"] = engine
    return pdf_meta
