"""
PDF Manager Studio 2.0 — Complete All-in-One Windows PDF Application.
Powered by Edge WebView2 (pywebview) + PyMuPDF + Pillow + HEIF + MS Office + Windows 11 OCR.

Performance architecture:
- All heavy backend engines (PyMuPDF, NumPy, Pillow, pillow-heif, Zeroconf, Office COM,
  WinRT OCR, python-docx/openpyxl/pptx) are lazy-imported strictly on demand so the
  native window & Page 1 open as fast as possible.
"""

from __future__ import annotations

import ctypes
import json
import sys
import threading
from pathlib import Path
from typing import Any

import webview
from webview.dom import DOMEventHandler

from backend.utils import (
    APP_NAME,
    APP_VERSION,
    add_history_entry,
    clear_history,
    delete_saved_signature,
    detect_system_language,
    ensure_writable_output_dir,
    format_bytes,
    get_branding_info,
    get_output_dir,
    get_pdf_info,
    get_scan_dir,
    get_session_temp_dir,
    is_dir_writable,
    is_portable_mode,
    list_saved_signatures,
    load_history,
    load_settings,
    open_file_in_os,
    render_pdf_preview_pages,
    render_single_page_data_url,
    resource_path,
    reveal_in_explorer,
    save_settings,
    save_signature_png,
    unique_output_path,
)


def _apply_win11_titlebar(window_title: str, dark: bool = True) -> None:
    """Style the native Windows 11 titlebar to seamlessly match the app theme."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        hwnd = user32.FindWindowW(None, window_title)
        if not hwnd:
            return
        use_dark = ctypes.c_int(1 if dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark))
        caption_color = ctypes.c_int(0x00160E0B if dark else 0x00FFFFFF)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))
        text_color = ctypes.c_int(0x00F9F5F1 if dark else 0x002A170F)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color))
    except Exception:
        pass


def _expand_paths(raw_paths: list[str]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for raw in raw_paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file():
                    key = str(child.resolve()).lower()
                    if key not in seen:
                        seen.add(key)
                        result.append(child)
        elif p.is_file():
            key = str(p.resolve()).lower()
            if key not in seen:
                seen.add(key)
                result.append(p)
    return result


class PdfManagerApi:
    """Bridge exposed to the WebView2 UI as window.pywebview.api."""

    VALID_TABS = {
        "viewer", "convert", "merge", "pages", "scanner", "compress", "export",
        "ocr", "annotate", "security", "compare", "metadata",
    }

    def __init__(self, startup_pdf: str = "") -> None:
        self._window: webview.Window | None = None
        self._startup_pdf: str = startup_pdf
        self._active_tab: str = "viewer" if startup_pdf else "convert"
        self._window_title: str = f"{APP_NAME} Studio"
        self._drop_bound: bool = False

    def attach_window(self, window: webview.Window) -> None:
        self._window = window

    def _emit(self, payload: dict[str, Any]) -> None:
        if not self._window:
            return
        try:
            encoded = json.dumps(payload, ensure_ascii=False)
            self._window.evaluate_js(f"window.__onBackendEvent && window.__onBackendEvent({encoded});")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Fast Core Bootstrap & Deferred State Loading
    # ------------------------------------------------------------------
    def get_initial_state(self) -> dict[str, Any]:
        """Ultra-fast startup payload (<10 ms) so Page 1 renders immediately."""
        from backend.windows_assoc import get_default_pdf_status

        settings = load_settings()
        _apply_win11_titlebar(self._window_title, dark=(settings.get("theme", "dark") == "dark"))
        return {
            "ok": True,
            "app_name": APP_NAME,
            "app_version": APP_VERSION,
            "branding": get_branding_info(),
            "settings": settings,
            "system_language": detect_system_language(),
            "startup_pdf": self._startup_pdf,
            "default_pdf_status": get_default_pdf_status(),
            "portable_mode": is_portable_mode(),
        }

    def get_deferred_init_state(self) -> dict[str, Any]:
        """Background secondary init (history, OCR langs, fonts, signatures, staged scans)."""
        from backend.font_matcher import list_available_editor_fonts
        from backend.ocr_engine import get_ocr_languages
        from backend.scanner_tool import list_staged_scans

        try:
            staged = list_staged_scans()
        except Exception:
            staged = []
        return {
            "ok": True,
            "history": load_history(),
            "ocr_languages": get_ocr_languages(),
            "signatures": list_saved_signatures(),
            "staged_scans": staged,
            "editor_fonts": list_available_editor_fonts(),
        }

    def set_active_tab(self, tab: str) -> dict[str, Any]:
        if tab in self.VALID_TABS:
            self._active_tab = tab
        return {"ok": True}

    def set_theme(self, theme: str) -> dict[str, Any]:
        clean = "light" if theme == "light" else "dark"
        save_settings({"theme": clean})
        _apply_win11_titlebar(self._window_title, dark=(clean == "dark"))
        return {"ok": True, "theme": clean}

    def set_language(self, language: str) -> dict[str, Any]:
        clean = "de" if str(language).lower().startswith("de") else "en"
        save_settings({"language": clean})
        return {"ok": True, "language": clean}

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = {}
        if "ask_save_location" in updates:
            allowed["ask_save_location"] = bool(updates["ask_save_location"])
        if "output_dir" in updates and updates["output_dir"]:
            p = Path(str(updates["output_dir"]))
            if not is_dir_writable(p, use_cache=False):
                return {
                    "ok": False,
                    "error": (
                        f"In '{p}' kann nicht geschrieben werden (oft blockiert der Windows-Ransomware-Schutz "
                        "den Dokumente-/Desktop-Ordner). Bitte wähle einen anderen Ordner."
                    ),
                }
            allowed["output_dir"] = str(p)
        if "scan_dir" in updates and updates["scan_dir"]:
            p = Path(str(updates["scan_dir"]))
            if not is_dir_writable(p, use_cache=False):
                return {
                    "ok": False,
                    "error": f"In den Scan-Ordner '{p}' kann nicht geschrieben werden. Bitte wähle einen anderen Ordner.",
                }
            allowed["scan_dir"] = str(p)
        saved = save_settings(allowed)
        return {"ok": True, "settings": saved}

    def _resolve_target_dir(self, custom_dir: str | None = None, force_ask: bool = False) -> Path | None:
        if custom_dir:
            return ensure_writable_output_dir(Path(custom_dir))
        settings = load_settings()
        if force_ask or settings.get("ask_save_location", False):
            if not self._window:
                return get_output_dir()
            selection = self._window.create_file_dialog(
                webview.FileDialog.FOLDER,
                directory=str(get_output_dir()),
            )
            if not selection:
                return None
            return ensure_writable_output_dir(Path(selection[0]))
        return get_output_dir()

    def choose_output_dir(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False}
        selection = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(get_output_dir()))
        if selection:
            chosen = Path(selection[0])
            if not is_dir_writable(chosen, use_cache=False):
                return {
                    "ok": False,
                    "error": (
                        f"Windows blockiert Schreibzugriff in '{chosen}' (Überwachter Ordnerzugriff). "
                        "Bitte wähle einen anderen Ordner, z. B. auf Laufwerk D:."
                    ),
                }
            save_settings({"output_dir": str(chosen)})
            return {"ok": True, "output_dir": str(chosen)}
        return {"ok": False}

    def choose_scan_dir(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False}
        selection = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(get_scan_dir()))
        if selection:
            chosen = Path(selection[0])
            if not is_dir_writable(chosen, use_cache=False):
                return {
                    "ok": False,
                    "error": f"Windows blockiert Schreibzugriff in '{chosen}'. Bitte wähle einen anderen Ordner.",
                }
            save_settings({"scan_dir": str(chosen)})
            from backend.scanner_tool import list_staged_scans
            return {"ok": True, "scan_dir": str(chosen), "staged_scans": list_staged_scans(chosen)}
        return {"ok": False}

    def choose_folder_once(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False, "cancelled": True}
        selection = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(get_output_dir()))
        if not selection:
            return {"ok": False, "cancelled": True}
        chosen = Path(selection[0])
        if not is_dir_writable(chosen, use_cache=False):
            return {
                "ok": False,
                "error": (
                    f"Windows blockiert Schreibzugriff in '{chosen}' (Überwachter Ordnerzugriff). "
                    "Bitte wähle einen anderen Ordner oder erlaube PDF_Manager.exe in Windows-Sicherheit."
                ),
            }
        return {"ok": True, "dir": str(chosen)}

    def open_output_dir(self) -> dict[str, Any]:
        return {"ok": reveal_in_explorer(str(get_output_dir()))}

    def open_scan_dir(self) -> dict[str, Any]:
        return {"ok": reveal_in_explorer(str(get_scan_dir()))}

    def open_file(self, path: str) -> dict[str, Any]:
        return {"ok": open_file_in_os(path)}

    def reveal_file(self, path: str) -> dict[str, Any]:
        return {"ok": reveal_in_explorer(path)}

    def copy_to_clipboard(self, text: str) -> dict[str, Any]:
        from backend.utils import copy_text_to_clipboard
        try:
            ok = copy_text_to_clipboard(str(text or ""))
            return {"ok": bool(ok)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_history(self) -> dict[str, Any]:
        return {"ok": True, "items": load_history()}

    def clear_history(self) -> dict[str, Any]:
        return {"ok": True, "items": clear_history()}

    def inspect_single_pdf(self, path: str) -> dict[str, Any]:
        try:
            return {"ok": True, "data": get_pdf_info(path, include_thumbnail=True)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_pdf_preview(self, path: str, rotation: int = 0) -> dict[str, Any]:
        try:
            return {"ok": True, "data": render_pdf_preview_pages(path, max_pages=16, max_width=920, rotation=int(rotation))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def render_single_page(self, path: str, page_index: int = 0) -> dict[str, Any]:
        try:
            return {"ok": True, "data": render_single_page_data_url(path, page_index=int(page_index), max_width=860)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # File Picking & Native Drag-and-Drop
    # ------------------------------------------------------------------
    def _prepare_items_for_mode(self, raw_paths: list[str], mode: str) -> tuple[list[dict[str, Any]], int]:
        files = _expand_paths(raw_paths)
        items: list[dict[str, Any]] = []
        skipped = 0

        if mode == "convert":
            from backend.converter import inspect_input_file
            for p in files:
                try:
                    items.append(inspect_input_file(p))
                except Exception:
                    skipped += 1
        elif mode == "merge":
            from backend.converter import convert_file_to_pdf
            temp_dir = get_session_temp_dir()
            for p in files:
                try:
                    if p.suffix.lower() == ".pdf":
                        info = get_pdf_info(p, include_thumbnail=True)
                        if info.get("encrypted"):
                            skipped += 1
                            continue
                        items.append(info)
                    else:
                        tmp_pdf = unique_output_path(temp_dir, p.stem, ".pdf")
                        items.append(convert_file_to_pdf(p, temp_dir, custom_output_path=tmp_pdf))
                except Exception:
                    skipped += 1
        elif mode == "compress":
            for p in files:
                if p.suffix.lower() != ".pdf":
                    skipped += 1
                    continue
                try:
                    info = get_pdf_info(p, include_thumbnail=True)
                    if info.get("encrypted"):
                        skipped += 1
                        continue
                    items.append(info)
                except Exception:
                    skipped += 1
        return items, skipped

    def pick_files(self, mode: str) -> dict[str, Any]:
        if not self._window:
            return {"ok": False, "items": []}
        # Note: pywebview's parse_file_type only permits [\w ] in filter descriptions (no '-', '&', ',')
        if mode == "compress":
            file_types = ("PDF Dateien (*.pdf)", "Alle Dateien (*.*)")
        elif mode == "merge":
            file_types = (
                "PDF und Dokumente (*.pdf;*.png;*.jpg;*.jpeg;*.heic;*.webp;*.docx;*.xlsx;*.pptx;*.txt;*.md)",
                "PDF Dateien (*.pdf)",
                "Alle Dateien (*.*)",
            )
        else:
            file_types = (
                "Alle unterstützten Dateien (*.png;*.jpg;*.jpeg;*.heic;*.heif;*.webp;*.bmp;*.tif;*.tiff;*.gif;*.svg;*.docx;*.doc;*.rtf;*.odt;*.xlsx;*.xls;*.ods;*.pptx;*.ppt;*.odp;*.txt;*.md;*.html;*.htm;*.csv;*.tsv;*.json;*.xml;*.epub;*.xps;*.pdf)",
                "Bilder (*.png;*.jpg;*.jpeg;*.heic;*.heif;*.webp;*.bmp;*.tif;*.tiff;*.gif;*.svg)",
                "Office Dokumente (*.docx;*.doc;*.xlsx;*.xls;*.pptx;*.ppt;*.rtf;*.odt;*.ods;*.odp)",
                "Alle Dateien (*.*)",
            )

        try:
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=file_types)
        except Exception as exc:
            return {"ok": False, "items": [], "error": f"Dateiauswahl fehlgeschlagen: {exc}"}
        if not selected:
            return {"ok": True, "items": []}
        items, skipped = self._prepare_items_for_mode(list(selected), mode)
        return {"ok": True, "items": items, "skipped": skipped}

    def pick_single_file(self, kind: str = "pdf") -> dict[str, Any]:
        if not self._window:
            return {"ok": False}
        if kind == "ocr":
            ft = ("PDF und Scans (*.pdf;*.png;*.jpg;*.jpeg;*.heic;*.heif;*.webp;*.tif;*.tiff;*.bmp)", "Alle Dateien (*.*)")
        else:
            ft = ("PDF Dateien (*.pdf)", "Alle Dateien (*.*)")
        try:
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False, file_types=ft)
        except Exception as exc:
            return {"ok": False, "error": f"Dateiauswahl fehlgeschlagen: {exc}"}
        if not selected:
            return {"ok": False, "cancelled": True}
        chosen = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        return {"ok": True, "path": str(Path(chosen))}

    def handle_native_drop(self, event: dict[str, Any]) -> None:
        dt = event.get("dataTransfer") or {}
        files = dt.get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if isinstance(f, dict) and f.get("pywebviewFullPath")]
        if not paths:
            return
        tab = self._active_tab

        def _worker() -> None:
            try:
                if tab in {"convert", "merge", "compress"}:
                    items, skipped = self._prepare_items_for_mode(paths, tab)
                    self._emit({"type": "files_dropped", "tab": tab, "items": items, "skipped": skipped, "raw_paths": paths})
                else:
                    expanded = [str(p) for p in _expand_paths(paths)]
                    self._emit({"type": "files_dropped", "tab": tab, "items": [], "raw_paths": expanded})
            except Exception as exc:
                self._emit({"type": "files_dropped", "tab": tab, "error": f"Import-Fehler: {exc}"})

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Tool 1: Convert | Tool 2: Merge | Tool 4: Compress
    # ------------------------------------------------------------------
    def start_convert(self, items: list[dict[str, Any]], options: dict[str, Any]) -> dict[str, Any]:
        try:
            out_dir = self._resolve_target_dir()
        except Exception as exc:
            self._emit({"type": "convert_all_done", "succeeded": 0, "failed": len(items), "error": str(exc)})
            return {"ok": False, "error": str(exc)}
        if out_dir is None:
            self._emit({"type": "convert_all_done", "succeeded": 0, "failed": 0, "cancelled": True})
            return {"ok": False, "cancelled": True}

        def _worker() -> None:
            from backend.converter import convert_file_to_pdf
            total, succeeded, failed = len(items), 0, 0
            for idx, entry in enumerate(items, start=1):
                item_id, src_path = entry["id"], entry["path"]
                fname = Path(src_path).name
                try:
                    result = convert_file_to_pdf(src_path, out_dir, options=options)
                    add_history_entry(result["path"], "Konvertiert", f"{result['pages']} S.")
                    succeeded += 1
                    self._emit({"type": "convert_item_done", "id": item_id, "ok": True, "result": result, "done": idx, "total": total, "message": f"Konvertiert ({idx}/{total}): {fname}"})
                except Exception as exc:
                    failed += 1
                    self._emit({"type": "convert_item_done", "id": item_id, "ok": False, "error": str(exc), "done": idx, "total": total, "message": f"Fehler bei {fname}"})
            self._emit({"type": "convert_all_done", "succeeded": succeeded, "failed": failed})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def start_merge(self, items: list[dict[str, Any]], output_name: str, add_bookmarks: bool = True) -> dict[str, Any]:
        try:
            out_dir = self._resolve_target_dir()
        except Exception as exc:
            self._emit({"type": "merge_done", "ok": False, "error": str(exc)})
            return {"ok": False, "error": str(exc)}
        if out_dir is None:
            self._emit({"type": "merge_done", "ok": False, "cancelled": True})
            return {"ok": False, "cancelled": True}

        def _worker() -> None:
            from backend.merger import merge_pdfs
            try:
                result = merge_pdfs(items=items, output_dir=out_dir, output_name=output_name, add_bookmarks=bool(add_bookmarks))
                add_history_entry(result["path"], "Kombiniert", f"{result['pages']} S.")
                self._emit({"type": "merge_done", "ok": True, "result": result})
            except Exception as exc:
                self._emit({"type": "merge_done", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def start_compress(self, items: list[dict[str, Any]], preset: str, custom_options: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            out_dir = self._resolve_target_dir()
        except Exception as exc:
            self._emit({"type": "compress_all_done", "succeeded": 0, "failed": len(items), "total_saved_formatted": "0 B", "error": str(exc)})
            return {"ok": False, "error": str(exc)}
        if out_dir is None:
            self._emit({"type": "compress_all_done", "succeeded": 0, "failed": 0, "total_saved_formatted": "0 B", "cancelled": True})
            return {"ok": False, "cancelled": True}

        def _worker() -> None:
            from backend.compressor import compress_pdf
            total, succeeded, failed, total_saved = len(items), 0, 0, 0
            for idx, entry in enumerate(items):
                item_id, src_path = entry["id"], entry["path"]
                fname = Path(src_path).name

                def _cb(sub_prog: float, msg: str, _i: int = idx, _n: str = fname) -> None:
                    self._emit({"type": "compress_progress", "progress": (_i + sub_prog) / max(total, 1), "message": f"({_i + 1}/{total}) {_n} — {msg}"})

                try:
                    result = compress_pdf(src_path, out_dir, preset=preset, custom_options=custom_options, progress_cb=_cb)
                    add_history_entry(result["path"], "Komprimiert", f"-{result['saved_percent']} %")
                    succeeded += 1
                    total_saved += int(result.get("saved_bytes", 0))
                    self._emit({"type": "compress_item_done", "id": item_id, "ok": True, "result": result})
                except Exception as exc:
                    failed += 1
                    self._emit({"type": "compress_item_done", "id": item_id, "ok": False, "error": str(exc)})
            self._emit({"type": "compress_all_done", "succeeded": succeeded, "failed": failed, "total_saved_bytes": total_saved, "total_saved_formatted": format_bytes(total_saved)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------------------
    # Tool 3: Seiten-Studio (Pages)
    # ------------------------------------------------------------------
    def inspect_pdf_pages(self, path: str) -> dict[str, Any]:
        from backend.pages_tool import inspect_pdf_pages
        try:
            return {"ok": True, "data": inspect_pdf_pages(path)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def pick_pages_to_insert(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False}
        file_types = (
            "PDF Bilder und Dokumente (*.pdf;*.png;*.jpg;*.jpeg;*.heic;*.heif;*.webp;*.bmp;*.tif;*.tiff;*.svg;*.docx;*.doc;*.xlsx;*.pptx;*.txt;*.md;*.html)",
            "PDF Dateien (*.pdf)",
            "Bilder (*.png;*.jpg;*.jpeg;*.heic;*.heif;*.webp;*.bmp;*.tif;*.tiff;*.svg)",
            "Alle Dateien (*.*)",
        )
        try:
            selected = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=True,
                file_types=file_types,
            )
        except Exception as exc:
            return {"ok": False, "error": f"Dateiauswahl fehlgeschlagen: {exc}"}
        if not selected:
            return {"ok": True, "pages": [], "count": 0}
        from backend.pages_tool import inspect_files_as_pages
        try:
            res = inspect_files_as_pages(list(selected))
            return {"ok": True, **res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def inspect_pages_from_paths(self, paths: list[str]) -> dict[str, Any]:
        from backend.pages_tool import inspect_files_as_pages
        try:
            res = inspect_files_as_pages(paths)
            return {"ok": True, **res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_edited_pages(self, path: str, page_specs: list[dict[str, Any]], output_name: str = "") -> dict[str, Any]:
        from backend.pages_tool import save_edited_pages
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = save_edited_pages(path, page_specs, out_dir, output_name=output_name or None)
            add_history_entry(res["path"], "Seiten-Studio", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def split_pdf(self, path: str, mode: str, param: str | int) -> dict[str, Any]:
        from backend.pages_tool import split_pdf
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = split_pdf(path, mode, param, out_dir)
            add_history_entry(res["folder"], "Aufgeteilt", f"{res['count']} PDFs")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 5: PDF -> Images & Text Export
    # ------------------------------------------------------------------
    def export_pdf_to_images(self, path: str, fmt: str = "png", dpi: int = 200, page_range: str = "") -> dict[str, Any]:
        from backend.exporter import export_pdf_to_images
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = export_pdf_to_images(path, out_dir, fmt=fmt, dpi=int(dpi), page_range=page_range)
            add_history_entry(res["folder"], "Bilder-Export", f"{res['count']} {res['format']}")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def extract_embedded_images(self, path: str) -> dict[str, Any]:
        from backend.exporter import extract_embedded_images
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = extract_embedded_images(path, out_dir)
            if res["count"] > 0:
                add_history_entry(res["folder"], "Originalbilder", f"{res['count']} Bilder")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def extract_pdf_text(self, path: str, page_range: str = "", save_file: bool = False) -> dict[str, Any]:
        from backend.exporter import extract_pdf_text
        try:
            out_dir = self._resolve_target_dir() if save_file else get_output_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = extract_pdf_text(path, page_range=page_range, output_dir=out_dir, save_file=bool(save_file))
            if res.get("saved_path"):
                add_history_entry(res["saved_path"], "Text-Export", f"{res['words']} Wörter")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 6: Offline Windows 11 OCR
    # ------------------------------------------------------------------
    def start_ocr(self, path: str, language_tag: str = "", dpi: int = 240, skip_existing: bool = False) -> dict[str, Any]:
        try:
            out_dir = self._resolve_target_dir()
        except Exception as exc:
            self._emit({"type": "ocr_done", "ok": False, "error": str(exc)})
            return {"ok": False, "error": str(exc)}
        if out_dir is None:
            self._emit({"type": "ocr_done", "ok": False, "cancelled": True})
            return {"ok": False, "cancelled": True}

        def _worker() -> None:
            from backend.ocr_engine import ocr_document
            def _cb(prog: float, msg: str) -> None:
                self._emit({"type": "ocr_progress", "progress": prog, "message": msg})
            try:
                res = ocr_document(path, out_dir, language_tag=language_tag, dpi=int(dpi), skip_existing_text=bool(skip_existing), progress_cb=_cb)
                add_history_entry(res["path"], "OCR", f"{res['word_count']} Wörter")
                self._emit({"type": "ocr_done", "ok": True, "result": res})
            except Exception as exc:
                self._emit({"type": "ocr_done", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------------------
    # Tool 7: Signatures, Watermarks & Page Numbers
    # ------------------------------------------------------------------
    def save_signature(self, name: str, data_url: str) -> dict[str, Any]:
        try:
            save_signature_png(name, data_url)
            return {"ok": True, "signatures": list_saved_signatures()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_signature(self, sig_id: str) -> dict[str, Any]:
        delete_saved_signature(sig_id)
        return {"ok": True, "signatures": list_saved_signatures()}

    def apply_signatures(self, path: str, placements: list[dict[str, Any]]) -> dict[str, Any]:
        from backend.annotate import apply_signatures
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = apply_signatures(path, placements, out_dir)
            add_history_entry(res["path"], "Signiert", f"{len(placements)} Signatur(en)")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def apply_watermark(self, path: str, options: dict[str, Any]) -> dict[str, Any]:
        from backend.annotate import apply_watermark
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = apply_watermark(path, options, out_dir)
            add_history_entry(res["path"], "Wasserzeichen", str(options.get("text", ""))[:20])
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def apply_page_numbers(self, path: str, options: dict[str, Any]) -> dict[str, Any]:
        from backend.annotate import apply_page_numbers
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = apply_page_numbers(path, options, out_dir)
            add_history_entry(res["path"], "Nummeriert", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 8: Security & Irreversible Redaction
    # ------------------------------------------------------------------
    def encrypt_pdf(
        self, path: str, user_pw: str, owner_pw: str, allow_print: bool, allow_copy: bool, allow_edit: bool
    ) -> dict[str, Any]:
        from backend.security import encrypt_pdf
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = encrypt_pdf(path, out_dir, user_pw, owner_pw, bool(allow_print), bool(allow_copy), bool(allow_edit))
            add_history_entry(res["path"], "AES-256", "Verschlüsselt")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def decrypt_pdf(self, path: str, password: str) -> dict[str, Any]:
        from backend.security import decrypt_pdf
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = decrypt_pdf(path, password, out_dir)
            add_history_entry(res["path"], "Entsperrt", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def redact_pdf(self, path: str, boxes: list[dict[str, Any]], search_terms: list[str]) -> dict[str, Any]:
        from backend.security import redact_pdf
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = redact_pdf(path, out_dir, boxes=boxes, search_terms=search_terms)
            add_history_entry(res["path"], "Geschwärzt", f"{res['redactions_applied']} Stellen")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 9: Visual & Text PDF Compare
    # ------------------------------------------------------------------
    def compare_pdfs(self, path_a: str, path_b: str) -> dict[str, Any]:
        from backend.compare import compare_pdfs
        try:
            return {"ok": True, "result": compare_pdfs(path_a, path_b)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def export_compare_report(self, path_a: str, path_b: str) -> dict[str, Any]:
        from backend.compare import export_compare_report
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = export_compare_report(path_a, path_b, out_dir)
            add_history_entry(res["path"], "Vergleich", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 11: Network Scanner & Printer Hub
    # ------------------------------------------------------------------
    def discover_devices(self) -> dict[str, Any]:
        def _worker() -> None:
            from backend.scanner_tool import discover_devices
            try:
                res = discover_devices(timeout=2.4)
                self._emit({"type": "devices_discovered", "ok": True, "data": res})
            except Exception as exc:
                self._emit({"type": "devices_discovered", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def list_staged_scans(self) -> dict[str, Any]:
        from backend.scanner_tool import list_staged_scans
        try:
            return {"ok": True, "pages": list_staged_scans(), "scan_dir": str(get_scan_dir())}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_scan_files(self, paths: list[str]) -> dict[str, Any]:
        from backend.scanner_tool import delete_scan_files
        try:
            res = delete_scan_files(paths)
            return {"ok": True, **res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def start_scan(self, device: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        try:
            target_scan_dir = get_scan_dir()
        except Exception as exc:
            self._emit({"type": "scan_done", "ok": False, "error": str(exc)})
            return {"ok": False, "error": str(exc)}

        def _worker() -> None:
            from backend.scanner_tool import scan_document_pages
            def _cb(prog: float, msg: str) -> None:
                self._emit({"type": "scan_progress", "progress": prog, "message": msg})
            try:
                pages = scan_document_pages(
                    device=device,
                    dpi=int(options.get("dpi", 200)),
                    color_mode=str(options.get("color_mode", "color")),
                    source=str(options.get("source", "platen")),
                    enhance=bool(options.get("enhance", True)),
                    scan_dir=target_scan_dir,
                    progress_cb=_cb,
                )
                self._emit({"type": "scan_done", "ok": True, "pages": pages})
            except Exception as exc:
                self._emit({"type": "scan_done", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def start_scan_export(
        self,
        page_specs: list[dict[str, Any]],
        base_name: str,
        formats: dict[str, bool],
        ocr_language: str = "",
        embed_scan_in_docx: bool = False,
        target_dir: str = "",
        ask_folder: bool = False,
    ) -> dict[str, Any]:
        try:
            out_dir = self._resolve_target_dir(custom_dir=target_dir or None, force_ask=bool(ask_folder))
        except Exception as exc:
            self._emit({"type": "scan_export_done", "ok": False, "error": str(exc)})
            return {"ok": False, "error": str(exc)}
        if out_dir is None:
            self._emit({"type": "scan_export_done", "ok": False, "cancelled": True})
            return {"ok": False, "cancelled": True}

        def _worker() -> None:
            from backend.scanner_tool import export_scanned_pages
            def _cb(prog: float, msg: str) -> None:
                self._emit({"type": "scan_export_progress", "progress": prog, "message": msg})
            try:
                res = export_scanned_pages(
                    page_specs=page_specs,
                    output_dir=out_dir,
                    base_name=base_name,
                    formats=formats,
                    ocr_language=ocr_language,
                    embed_scan_in_docx=bool(embed_scan_in_docx),
                    progress_cb=_cb,
                )
                for out_item in res.get("outputs", []):
                    add_history_entry(out_item["path"], f"Scan → {out_item['label']}", out_item.get("detail", ""))
                self._emit({"type": "scan_export_done", "ok": True, "result": res})
            except Exception as exc:
                self._emit({"type": "scan_export_done", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def print_pdf(self, printer_name: str, pdf_path: str = "") -> dict[str, Any]:
        target_pdf = pdf_path
        if not target_pdf:
            picked = self.pick_single_file("pdf")
            if not picked.get("ok") or not picked.get("path"):
                return {"ok": False, "cancelled": True}
            target_pdf = picked["path"]
        from backend.scanner_tool import print_pdf_to_printer
        try:
            res = print_pdf_to_printer(target_pdf, printer_name)
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_url(self, url: str) -> dict[str, Any]:
        import webbrowser
        if url and (url.startswith("http://") or url.startswith("https://")):
            webbrowser.open(url)
            return {"ok": True}
        return {"ok": False}

    # ------------------------------------------------------------------
    # Tool 0: PDF Viewer & Interactive Editor + Windows Default App
    # ------------------------------------------------------------------
    def get_default_pdf_status(self) -> dict[str, Any]:
        from backend.windows_assoc import get_default_pdf_status
        try:
            return {"ok": True, "status": get_default_pdf_status()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def register_as_default_pdf_viewer(self, open_settings: bool = True) -> dict[str, Any]:
        from backend.windows_assoc import register_as_pdf_viewer
        try:
            st = register_as_pdf_viewer(open_windows_settings=bool(open_settings))
            return {"ok": True, "status": st}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def open_viewer_pdf(self, path: str) -> dict[str, Any]:
        from backend.viewer_editor import open_viewer_document
        try:
            data = open_viewer_document(path, max_thumbs=1, include_first_page=True)
            new_title = f"{data['name']} — {APP_NAME} Studio"
            self._window_title = new_title
            if self._window:
                try:
                    self._window.set_title(new_title)
                except Exception:
                    pass
            return {"ok": True, "data": data}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def render_viewer_thumbnails(self, path: str, start_index: int = 0, count: int = 16) -> dict[str, Any]:
        from backend.viewer_editor import render_viewer_thumbnails
        try:
            return {"ok": True, "data": render_viewer_thumbnails(path, start_index=int(start_index), count=int(count))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def render_viewer_page(self, path: str, page_index: int = 0, zoom: float = 1.0, include_elements: bool = False) -> dict[str, Any]:
        from backend.viewer_editor import render_viewer_page
        try:
            data = render_viewer_page(path, page_index=int(page_index), zoom=float(zoom), include_elements=bool(include_elements))
            return {"ok": True, "data": data}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def search_viewer_pdf(self, path: str, query: str) -> dict[str, Any]:
        from backend.viewer_editor import search_pdf_text
        try:
            data = search_pdf_text(path, query)
            return {"ok": True, "data": data}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def pick_editor_image(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False}
        ft = ("Bilder (*.png;*.jpg;*.jpeg;*.webp;*.heic;*.heif;*.bmp;*.gif;*.tif;*.tiff)", "Alle Dateien (*.*)")
        try:
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False, file_types=ft)
        except Exception as exc:
            return {"ok": False, "error": f"Dateiauswahl fehlgeschlagen: {exc}"}
        if not selected:
            return {"ok": False, "cancelled": True}
        from backend.viewer_editor import load_image_file_as_data_url
        try:
            chosen = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
            img_info = load_image_file_as_data_url(chosen)
            return {"ok": True, "image": img_info}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_viewer_edits(
        self,
        path: str,
        edits: list[dict[str, Any]],
        page_ops: list[dict[str, Any]] | None = None,
        mode: str = "copy",
    ) -> dict[str, Any]:
        from backend.viewer_editor import save_viewer_edits
        try:
            src = Path(path)
            if mode == "save_as":
                if not self._window:
                    return {"ok": False, "cancelled": True}
                selected = self._window.create_file_dialog(
                    webview.FileDialog.SAVE,
                    directory=str(get_output_dir()),
                    save_filename=f"{src.stem}_bearbeitet.pdf",
                    file_types=("PDF Dokument (*.pdf)", "Alle Dateien (*.*)"),
                )
                if not selected:
                    return {"ok": False, "cancelled": True}
                chosen_path = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
                if not chosen_path.lower().endswith(".pdf"):
                    chosen_path += ".pdf"
                res = save_viewer_edits(src, edits, page_ops=page_ops, output_path=chosen_path)
            elif mode == "overwrite":
                res = save_viewer_edits(src, edits, page_ops=page_ops, overwrite_original=True)
            else:
                out_dir = self._resolve_target_dir()
                if out_dir is None:
                    return {"ok": False, "cancelled": True}
                res = save_viewer_edits(src, edits, page_ops=page_ops, output_dir=out_dir)

            add_history_entry(res["path"], "Bearbeitet", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_installed_printers(self) -> dict[str, Any]:
        from backend.scanner_tool import _discover_windows_printers
        try:
            printers = _discover_windows_printers()
            return {"ok": True, "printers": printers}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_editor_fonts(self) -> dict[str, Any]:
        from backend.font_matcher import list_available_editor_fonts
        try:
            return {"ok": True, "fonts": list_available_editor_fonts()}
        except Exception as exc:
            return {"ok": False, "fonts": [], "error": str(exc)}

    def start_viewer_scan_to_editable(
        self,
        path: str,
        language_tag: str = "",
        force_ocr: bool = False,
    ) -> dict[str, Any]:
        if not path:
            return {"ok": False, "error": "Keine PDF geladen."}

        def _worker() -> None:
            from backend.viewer_editor import convert_pdf_to_editable
            def _cb(prog: float, msg: str) -> None:
                self._emit({"type": "viewer_ocr_progress", "progress": prog, "message": msg})
            try:
                out_dir = ensure_writable_output_dir(get_output_dir())
                res = convert_pdf_to_editable(
                    path,
                    out_dir,
                    language_tag=language_tag,
                    dpi=240,
                    force_ocr=bool(force_ocr),
                    progress_cb=_cb,
                )
                add_history_entry(
                    res["path"],
                    "Bearbeitbare PDF (OCR)",
                    f"{res['text_blocks_found']} Textfelder · {res['image_regions_found']} Bilder",
                )
                self._emit({"type": "viewer_ocr_done", "ok": True, "result": res})
            except Exception as exc:
                self._emit({"type": "viewer_ocr_done", "ok": False, "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    # ------------------------------------------------------------------
    # Tool 10: Metadata Inspector & Anonymizer
    # ------------------------------------------------------------------
    def inspect_metadata(self, path: str) -> dict[str, Any]:
        from backend.metadata_tool import inspect_metadata
        try:
            return {"ok": True, "data": inspect_metadata(path)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def update_metadata(self, path: str, fields: dict[str, str], anonymize: bool = False) -> dict[str, Any]:
        from backend.metadata_tool import update_metadata
        try:
            out_dir = self._resolve_target_dir()
            if out_dir is None:
                return {"ok": False, "cancelled": True}
            res = update_metadata(path, fields, out_dir, anonymize=bool(anonymize))
            add_history_entry(res["path"], "Anonymisiert" if anonymize else "Metadaten", f"{res['pages']} S.")
            return {"ok": True, "result": res}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def _on_window_loaded(window: webview.Window, api: PdfManagerApi) -> None:
    settings = load_settings()
    _apply_win11_titlebar(api._window_title, dark=(settings.get("theme", "dark") == "dark"))
    if not api._drop_bound:
        api._drop_bound = True
        try:
            window.dom.document.events.drop += DOMEventHandler(
                api.handle_native_drop,
                prevent_default=False,
                stop_propagation=False,
            )
        except Exception:
            pass


def _extract_startup_pdf(argv: list[str]) -> str:
    """Detect if PDF_Manager.exe was launched by double-clicking a .pdf file in Windows."""
    for arg in argv[1:]:
        cleaned = arg.strip().strip('"')
        if not cleaned or cleaned.startswith("-"):
            continue
        try:
            p = Path(cleaned)
            if p.exists() and p.is_file() and p.suffix.lower() == ".pdf":
                return str(p.resolve())
        except Exception:
            continue
    return ""


def main() -> None:
    ui_index = resource_path("ui/index.html")
    icon_file = resource_path("assets/icon.ico")
    startup_pdf = _extract_startup_pdf(sys.argv)
    api = PdfManagerApi(startup_pdf=startup_pdf)

    settings = load_settings()
    bg_color = "#090B11" if settings.get("theme", "dark") == "dark" else "#F2F5FB"
    win_title = f"{Path(startup_pdf).name} — {APP_NAME} Studio" if startup_pdf else f"{APP_NAME} Studio"
    api._window_title = win_title

    window = webview.create_window(
        title=win_title,
        url=str(ui_index),
        js_api=api,
        width=1380,
        height=880,
        min_size=(1060, 680),
        resizable=True,
        background_color=bg_color,
        text_select=True,
    )
    assert window is not None
    api.attach_window(window)
    window.events.loaded += lambda: _on_window_loaded(window, api)

    webview.start(
        gui="edgechromium",
        debug=False,
        icon=str(icon_file) if icon_file.exists() else None,
    )


if __name__ == "__main__":
    main()
