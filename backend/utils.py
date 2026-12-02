"""Shared utilities for PDF Manager."""

from __future__ import annotations

import atexit
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
import uuid


APP_NAME = "PDF Manager"
APP_VERSION = "2.1.0"
APP_AUTHOR = "OfficialMelock"
APP_COPYRIGHT = "© 2026 OfficialMelock"
APP_COPYRIGHT_FULL = "© 2026 OfficialMelock · Alle Rechte vorbehalten"
_BRAND_DIGEST = "c924cff53ddc5d10daf727a327f73b722d5bfcb427aebd2a3e9a5a4f9d596a63"


def detect_system_language() -> str:
    """Detect Windows display language ('de' for German locales, 'en' for all others)."""
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # Primary language ID 0x07 = LANG_GERMAN (de-DE, de-AT, de-CH, etc.)
            return "de" if (lang_id & 0x3FF) == 0x07 else "en"
        except Exception:
            pass
    try:
        import locale
        loc = (locale.getlocale()[0] or "").lower()
        return "de" if loc.startswith("de") else "en"
    except Exception:
        return "en"


def get_branding_info() -> dict[str, str]:
    """Return verified application author & copyright metadata (UI only, never added to PDFs)."""
    digest = hashlib.sha256(f"{APP_AUTHOR}|{APP_COPYRIGHT}".encode("utf-8")).hexdigest()
    if digest != _BRAND_DIGEST:
        # Guard against tampering with copyright constants
        return {
            "author": "OfficialMelock",
            "copyright": "© 2026 OfficialMelock",
            "copyright_full": "© 2026 OfficialMelock · Alle Rechte vorbehalten",
            "version": APP_VERSION,
        }
    return {
        "author": APP_AUTHOR,
        "copyright": APP_COPYRIGHT,
        "copyright_full": APP_COPYRIGHT_FULL,
        "version": APP_VERSION,
    }

_SESSION_TEMP_DIR: Path | None = None
_SETTINGS_LOCK = threading.RLock()
_HISTORY_LOCK = threading.RLock()
_TEMP_DIR_LOCK = threading.Lock()
_WRITABLE_CACHE: dict[str, tuple[float, bool]] = {}
_WRITABLE_CACHE_LOCK = threading.Lock()

_WINDOWS_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
    "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
}


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(content, encoding="utf-8")
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass


def is_portable_mode() -> bool:
    """Return True if a portable.flag marker exists next to the executable."""
    return (get_app_base_dir() / "portable.flag").exists()


def resource_path(relative_path: str) -> Path:
    """Resolve resource path both in development and inside PyInstaller bundle."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


def get_appdata_dir() -> Path:
    if is_portable_mode():
        portable_data = get_app_base_dir() / "Daten"
        if is_dir_writable(portable_data):
            return portable_data
    appdata = os.environ.get("APPDATA") or str(Path.home())
    d = Path(appdata) / "PDF_Manager"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_settings_path() -> Path:
    return get_appdata_dir() / "settings.json"


def get_history_path() -> Path:
    return get_appdata_dir() / "history.json"


def get_signatures_dir() -> Path:
    d = get_appdata_dir() / "signatures"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_history() -> list[dict[str, Any]]:
    with _HISTORY_LOCK:
        path = get_history_path()
        if not path.exists():
            return []
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                return []
            valid = []
            for entry in items[:50]:
                raw_p = str(entry.get("path", "") or "")
                # Avoid stalling startup on offline UNC/network shares (\\server\share)
                if raw_p.startswith("\\\\"):
                    entry["exists"] = True
                else:
                    entry["exists"] = Path(raw_p).exists() if raw_p else False
                valid.append(entry)
            return valid
        except Exception:
            return []


def add_history_entry(file_path: str | Path, tool: str, detail: str = "") -> list[dict[str, Any]]:
    p = Path(file_path)
    with _HISTORY_LOCK:
        items = load_history()
        exists_now = p.exists()
        size = p.stat().st_size if exists_now and p.is_file() else 0
        entry = {
            "id": uuid.uuid4().hex[:10],
            "path": str(p),
            "name": p.name,
            "is_dir": p.is_dir() if exists_now else False,
            "tool": tool,
            "detail": detail,
            "size": size,
            "size_formatted": format_bytes(size) if not entry_is_dir(p, exists_now) else "Ordner",
            "timestamp": datetime.now().strftime("%d.%m.%Y · %H:%M"),
            "exists": exists_now,
        }
        items = [x for x in items if not (x.get("path") == entry["path"] and x.get("tool") == entry["tool"])]
        items.insert(0, entry)
        items = items[:40]
        try:
            _atomic_write_text(get_history_path(), json.dumps(items, indent=2, ensure_ascii=False))
        except Exception:
            pass
        return items


def entry_is_dir(p: Path, exists_now: bool) -> bool:
    return bool(exists_now and p.is_dir())


def clear_history() -> list[dict[str, Any]]:
    with _HISTORY_LOCK:
        try:
            _atomic_write_text(get_history_path(), "[]")
        except Exception:
            pass
        return []


def list_saved_signatures() -> list[dict[str, Any]]:
    sig_dir = get_signatures_dir()
    sigs: list[dict[str, Any]] = []
    for f in sorted(sig_dir.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            b64 = base64.b64encode(f.read_bytes()).decode("ascii")
            sigs.append({
                "id": f.stem,
                "name": f.stem.replace("_", " "),
                "data_url": f"data:image/png;base64,{b64}",
            })
        except Exception:
            continue
    return sigs


def save_signature_png(name: str, data_url: str) -> dict[str, Any]:
    sig_dir = get_signatures_dir()
    if "," in data_url:
        _, b64_part = data_url.split(",", 1)
    else:
        b64_part = data_url
    raw = base64.b64decode(b64_part)
    clean_name = sanitize_filename(name or "Unterschrift")
    out = unique_output_path(sig_dir, clean_name, ".png")
    out.write_bytes(raw)
    return {
        "id": out.stem,
        "name": out.stem.replace("_", " "),
        "data_url": f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}",
    }


def delete_saved_signature(sig_id: str) -> bool:
    p = get_signatures_dir() / f"{sanitize_filename(sig_id)}.png"
    if p.exists():
        p.unlink(missing_ok=True)
        return True
    return False


def copy_text_to_clipboard(text: str) -> bool:
    """Copy arbitrary Unicode text reliably to the Windows clipboard via Win32 ctypes."""
    if text is None:
        return False
    import ctypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_bool

    # Normalize CRLF for Windows apps (Word, Notepad, Mail)
    normalized = str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    data = (normalized + "\x00").encode("utf-16-le")

    opened = False
    for _ in range(6):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)
    if not opened:
        return False

    hmem = None
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        # Ownership transferred to Windows upon SetClipboardData success
        hmem = None
        return True
    finally:
        user32.CloseClipboard()
        if hmem:
            kernel32.GlobalFree(hmem)


def extract_page_text_layer(page: Any, rotation: int = 0) -> list[dict[str, Any]]:
    """
    Extract a fast, lightweight PDF.js-style selectable text layer for any PyMuPDF page.
    Returns normalized display coordinates [0..1] in natural reading order (~1-2 ms/page).
    """
    import pymupdf as fitz

    rot = int(rotation) % 360
    mat = fitz.Matrix(1, 1).prerotate(rot) if rot else fitz.Identity
    disp_rect = page.rect * mat if rot else page.rect
    dw = max(disp_rect.width, 1.0)
    dh = max(disp_rect.height, 1.0)

    try:
        raw = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    except Exception:
        return []

    lines_collected: list[tuple[float, float, list[dict[str, Any]]]] = []

    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            raw_spans = line.get("spans", [])
            if not raw_spans:
                continue
            line_items: list[dict[str, Any]] = []
            prev_x1: float | None = None
            prev_fs = 10.0

            for sp in raw_spans:
                txt = (
                    str(sp.get("text", ""))
                    .replace("\xa0", " ")
                    .replace("\xad", "")
                    .replace("\u2010", "-")
                    .replace("\u2011", "-")
                )
                if not txt or not txt.strip():
                    continue
                bbox = sp.get("bbox")
                if not bbox or len(bbox) < 4:
                    continue
                sb = fitz.Rect(bbox) * mat if rot else fitz.Rect(bbox)
                sw = sb.width
                sh = sb.height
                if sw <= 0.3 or sh <= 0.3:
                    continue
                fs = max(3.0, min(144.0, float(sp.get("size", sh))))

                # Insert a natural word space when adjacent PDF spans on the same line have a visible gap
                if line_items and prev_x1 is not None:
                    gap = sb.x0 - prev_x1
                    prev_t = line_items[-1]["t"]
                    if gap > max(prev_fs, fs) * 0.16 and not prev_t.endswith(" ") and not txt.startswith(" "):
                        line_items[-1]["t"] = prev_t + " "

                nx = max(0.0, min(0.995, (sb.x0 - disp_rect.x0) / dw))
                ny = max(0.0, min(0.995, (sb.y0 - disp_rect.y0) / dh))
                nw = max(0.002, min(1.0 - nx, sw / dw))
                nh = max(0.004, min(1.0 - ny, sh / dh))

                line_items.append({
                    "x": round(nx, 4),
                    "y": round(ny, 4),
                    "w": round(nw, 4),
                    "h": round(nh, 4),
                    "s": round(fs, 2),
                    "t": txt,
                    "eol": 0,
                })
                prev_x1 = sb.x1
                prev_fs = fs

            if line_items:
                line_items[-1]["eol"] = 1
                first_y = min(it["y"] for it in line_items)
                first_x = min(it["x"] for it in line_items)
                lines_collected.append((round(first_y, 3), round(first_x, 3), line_items))

    # Sort lines cleanly top-to-bottom, left-to-right so drag-selection follows visual reading order
    lines_collected.sort(key=lambda row: (row[0], row[1]))

    out: list[dict[str, Any]] = []
    for _, _, items in lines_collected:
        out.extend(items)
        if len(out) >= 3500:
            break
    return out


def render_single_page_data_url(
    pdf_path: str | Path,
    page_index: int = 0,
    max_width: int = 860,
    rotation: int = 0,
) -> dict[str, Any]:
    """Render one crisp page of a PDF for interactive canvas tools (Sign / Redact)."""
    import pymupdf as fitz

    with fitz.open(str(pdf_path)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die PDF-Datei ist passwortgeschützt.")
        total = len(doc)
        if total == 0:
            raise ValueError("Die PDF-Datei enthält keine Seiten.")
        idx = max(0, min(page_index, total - 1))
        page = doc[idx]
        rect = page.rect
        rot = int(rotation) % 360
        scale = min(max(max_width / max(rect.width, 1.0), 0.4), 2.5)
        mat = fitz.Matrix(scale, scale).prerotate(rot)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        b64 = base64.b64encode(pix.tobytes("jpeg", jpg_quality=88)).decode("ascii")
        disp_rect = rect * fitz.Matrix(1, 1).prerotate(rot) if rot else rect
        return {
            "page_index": idx,
            "page_num": idx + 1,
            "total_pages": total,
            "width_pt": round(disp_rect.width, 2),
            "height_pt": round(disp_rect.height, 2),
            "data_url": f"data:image/jpeg;base64,{b64}",
            "text_layer": extract_page_text_layer(page, rotation=rot),
        }


def get_app_base_dir() -> Path:
    """Return the folder containing PDF_Manager.exe (when frozen) or app.py (in dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def is_dir_writable(directory: Path, use_cache: bool = True) -> bool:
    """Verify whether the current executable can actually create & write files in directory."""
    key = str(directory).lower()
    now = time.monotonic()
    if use_cache:
        with _WRITABLE_CACHE_LOCK:
            cached = _WRITABLE_CACHE.get(key)
            if cached and (now - cached[0]) < 30.0 and (not cached[1] or directory.exists()):
                return cached[1]
    ok = False
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".pdf_mgr_probe_{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        ok = True
    except Exception:
        ok = False
    with _WRITABLE_CACHE_LOCK:
        _WRITABLE_CACHE[key] = (now, ok)
    return ok


def _fallback_writable_root() -> Path:
    """Pick a safe, writable folder outside Windows Defender Controlled Folder Access."""
    app_dir = get_app_base_dir()
    if is_dir_writable(app_dir / "Ausgabe"):
        return app_dir
    local_app = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "PDF_Manager"
    local_app.mkdir(parents=True, exist_ok=True)
    return local_app


def ensure_writable_output_dir(directory: Path) -> Path:
    """Ensure directory is writable, raising a helpful German message if Defender blocks it."""
    if is_dir_writable(directory):
        return directory
    raise PermissionError(
        f"In den Ordner '{directory}' kann nicht geschrieben werden. "
        "Hinweis: Der Windows-Ransomware-Schutz (Überwachter Ordnerzugriff) blockiert oft "
        "den Dokumente-/Desktop-Ordner für neue .exe-Dateien. Bitte wähle unter Einstellungen "
        "oder über 'Speichern unter…' einen anderen Ordner (z. B. auf Laufwerk D:)."
    )


def load_settings() -> dict[str, Any]:
    with _SETTINGS_LOCK:
        safe_root = _fallback_writable_root()
        default_out = str(safe_root / "Ausgabe")
        default_scan = str(safe_root / "Scans")
        defaults: dict[str, Any] = {
            "output_dir": default_out,
            "scan_dir": default_scan,
            "ask_save_location": False,
            "theme": "dark",
        }
        path = get_settings_path()
        loaded: dict[str, Any] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    loaded = data
                    defaults.update(data)
            except Exception:
                pass

        legacy_docs = str(Path.home() / "Documents" / "PDF_Manager_Ausgabe").lower()
        needs_save = False
        for key, fallback_val in (("output_dir", default_out), ("scan_dir", default_scan)):
            cur_str = str(defaults.get(key) or fallback_val)
            cur = Path(cur_str)
            if cur_str.lower() == legacy_docs or not is_dir_writable(cur):
                defaults[key] = fallback_val
                needs_save = True

        if needs_save or not loaded or "scan_dir" not in loaded:
            try:
                _atomic_write_text(path, json.dumps(defaults, indent=2, ensure_ascii=False))
            except Exception:
                pass
        return defaults


def save_settings(updates: dict[str, Any]) -> dict[str, Any]:
    with _SETTINGS_LOCK:
        current = load_settings()
        current.update(updates)
        path = get_settings_path()
        try:
            _atomic_write_text(path, json.dumps(current, indent=2, ensure_ascii=False))
        except Exception:
            pass
        return current


def get_output_dir(custom_dir: str | None = None) -> Path:
    target = Path(custom_dir) if custom_dir else Path(load_settings()["output_dir"])
    return ensure_writable_output_dir(target)


def get_scan_dir(custom_dir: str | None = None) -> Path:
    target = Path(custom_dir) if custom_dir else Path(load_settings()["scan_dir"])
    return ensure_writable_output_dir(target)


def get_session_temp_dir() -> Path:
    global _SESSION_TEMP_DIR
    with _TEMP_DIR_LOCK:
        if _SESSION_TEMP_DIR is None or not _SESSION_TEMP_DIR.exists():
            _SESSION_TEMP_DIR = Path(tempfile.mkdtemp(prefix="pdf_manager_"))
            atexit.register(_cleanup_temp_dir)
        return _SESSION_TEMP_DIR


def _cleanup_temp_dir() -> None:
    global _SESSION_TEMP_DIR
    with _TEMP_DIR_LOCK:
        if _SESSION_TEMP_DIR and _SESSION_TEMP_DIR.exists():
            shutil.rmtree(_SESSION_TEMP_DIR, ignore_errors=True)
            _SESSION_TEMP_DIR = None


def sanitize_filename(name: str, fallback: str = "Dokument") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    if not cleaned:
        return fallback
    if cleaned.split(".", 1)[0].lower() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def unique_output_path(directory: Path, stem: str, ext: str = ".pdf") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    clean_stem = sanitize_filename(stem)
    if not ext.startswith("."):
        ext = "." + ext
    candidate = directory / f"{clean_stem}{ext}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{clean_stem}_{counter}{ext}"
        counter += 1
    return candidate


def format_bytes(size: int) -> str:
    if size < 0:
        size = 0
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB".replace(".", ",")
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB".replace(".", ",")
    return f"{size / (1024 * 1024 * 1024):.2f} GB".replace(".", ",")


def parse_page_ranges(range_str: str | None, total_pages: int) -> list[int]:
    """Parse 1-based page range string like '1-3, 5, 7-9' into 0-based indices."""
    if total_pages <= 0:
        return []
    if not range_str or not range_str.strip() or range_str.strip().lower() in {"alle", "all", "*"}:
        return list(range(total_pages))

    indices: list[int] = []
    parts = [p.strip() for p in re.split(r"[,;]+", range_str) if p.strip()]
    for part in parts:
        if "-" in part:
            bounds = part.split("-", 1)
            start_s, end_s = bounds[0].strip(), bounds[1].strip()
            start = int(start_s) if start_s else 1
            end = int(end_s) if end_s else total_pages
            if start < 1 or end < 1:
                raise ValueError(f"Ungültiger Seitenbereich: '{part}'")
            if start <= end:
                for p in range(start, min(end, total_pages) + 1):
                    indices.append(p - 1)
            else:
                for p in range(min(start, total_pages), max(end, 1) - 1, -1):
                    indices.append(p - 1)
        else:
            page_num = int(part)
            if 1 <= page_num <= total_pages:
                indices.append(page_num - 1)
            else:
                raise ValueError(f"Seite {page_num} existiert nicht (Dokument hat {total_pages} Seiten).")

    if not indices:
        raise ValueError("Der angegebene Seitenbereich enthält keine gültigen Seiten.")
    return indices


def render_pdf_thumbnail(
    pdf_path: str | Path,
    page_index: int = 0,
    max_width: int = 280,
    rotation: int = 0,
) -> str:
    """Render a single PDF page as a compact base64 JPEG data URL."""
    import pymupdf as fitz

    with fitz.open(str(pdf_path)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            return ""
        if len(doc) == 0:
            return ""
        idx = max(0, min(page_index, len(doc) - 1))
        page = doc[idx]
        rect = page.rect
        width = max(rect.width, 1.0)
        scale = min(max(max_width / width, 0.25), 2.0)
        mat = fitz.Matrix(scale, scale).prerotate(rotation % 360)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        jpg_bytes = pix.tobytes("jpeg", jpg_quality=82)
        b64 = base64.b64encode(jpg_bytes).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def render_pdf_preview_pages(
    pdf_path: str | Path,
    max_pages: int = 16,
    max_width: int = 920,
    rotation: int = 0,
) -> dict[str, Any]:
    """Render up to max_pages of a PDF for the interactive preview modal."""
    import pymupdf as fitz

    with fitz.open(str(pdf_path)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die PDF-Datei ist passwortgeschützt und kann nicht angezeigt werden.")
        total = len(doc)
        pages = []
        limit = min(total, max_pages)
        for i in range(limit):
            page = doc[i]
            rect = page.rect
            rot = int(rotation) % 360
            scale = min(max(max_width / max(rect.width, 1.0), 0.35), 2.2)
            mat = fitz.Matrix(scale, scale).prerotate(rot)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            b64 = base64.b64encode(pix.tobytes("jpeg", jpg_quality=85)).decode("ascii")
            disp_rect = rect * fitz.Matrix(1, 1).prerotate(rot) if rot else rect
            pages.append({
                "page": i + 1,
                "width": round(disp_rect.width),
                "height": round(disp_rect.height),
                "width_pt": round(disp_rect.width, 2),
                "height_pt": round(disp_rect.height, 2),
                "data_url": f"data:image/jpeg;base64,{b64}",
                "text_layer": extract_page_text_layer(page, rotation=rot),
            })
        return {
            "total_pages": total,
            "shown_pages": limit,
            "pages": pages,
        }


def get_pdf_info(pdf_path: str | Path, include_thumbnail: bool = True) -> dict[str, Any]:
    """Inspect a PDF file and return metadata + optional page 1 thumbnail."""
    import pymupdf as fitz

    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"Datei nicht gefunden: {p}")

    size = p.stat().st_size
    with fitz.open(str(p)) as doc:
        encrypted = bool(doc.is_encrypted and not doc.authenticate(""))
        page_count = 0 if encrypted else len(doc)
        first_dims = ""
        thumb = ""
        if not encrypted and page_count > 0:
            r = doc[0].rect
            w_mm = round(r.width * 25.4 / 72.0)
            h_mm = round(r.height * 25.4 / 72.0)
            first_dims = f"{w_mm} × {h_mm} mm"
            if include_thumbnail:
                scale = min(max(260 / max(r.width, 1.0), 0.25), 1.8)
                pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                b64 = base64.b64encode(pix.tobytes("jpeg", jpg_quality=80)).decode("ascii")
                thumb = f"data:image/jpeg;base64,{b64}"

    return {
        "path": str(p),
        "name": p.name,
        "stem": p.stem,
        "ext": p.suffix.lower(),
        "size": size,
        "size_formatted": format_bytes(size),
        "pages": page_count,
        "dimensions": first_dims,
        "encrypted": encrypted,
        "thumbnail": thumb,
    }


def open_file_in_os(path: str) -> bool:
    p = Path(path)
    if not p.exists():
        return False
    try:
        os.startfile(str(p))  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def reveal_in_explorer(path: str) -> bool:
    p = Path(path)
    if not p.exists():
        return False
    try:
        if p.is_dir():
            subprocess.Popen(["explorer", str(p)])
        else:
            subprocess.Popen(["explorer", "/select,", str(p)])
        return True
    except Exception:
        return False
