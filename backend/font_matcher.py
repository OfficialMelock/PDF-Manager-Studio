"""Smart PDF-to-Windows Font Matcher for seamless, indistinguishable PDF text editing.

Inspects PDF font names & style flags, matches them to the exact installed TrueType/OpenType
fonts in C:\\Windows\\Fonts (or extracts non-subset embedded PDF fonts), and provides matching
CSS font stacks for pixel-accurate browser preview overlays.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import pymupdf as fitz


# Curated mapping: canonical family -> (regular, bold, italic, bold_italic) filenames in Windows Fonts
_FAMILY_FILES: dict[str, tuple[str, str, str, str]] = {
    "Arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Arial Narrow": ("ARIALN.TTF", "ARIALNB.TTF", "ARIALNI.TTF", "ARIALNBI.TTF"),
    "Calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "Tahoma": ("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "Trebuchet MS": ("trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "Consolas": ("consola.ttf", "consolab.ttf", "consolai.ttf", "consolaz.ttf"),
    "Candara": ("Candara.ttf", "Candarab.ttf", "Candarai.ttf", "Candaraz.ttf"),
    "Corbel": ("corbel.ttf", "corbelb.ttf", "corbeli.ttf", "corbelz.ttf"),
    "Constantia": ("constan.ttf", "constanb.ttf", "constani.ttf", "constanz.ttf"),
    "Century Gothic": ("GOTHIC.TTF", "GOTHICB.TTF", "GOTHICI.TTF", "GOTHICBI.TTF"),
    "Garamond": ("GARA.TTF", "GARABD.TTF", "GARAIT.TTF", "GARABD.TTF"),
    "Palatino Linotype": ("pala.ttf", "palab.ttf", "palai.ttf", "palabi.ttf"),
    "Book Antiqua": ("BKANT.TTF", "ANTQUAB.TTF", "ANTQUAI.TTF", "ANTQUABI.TTF"),
    "Franklin Gothic": ("framd.ttf", "fradm.ttf", "framdit.ttf", "fradmit.ttf"),
    "Bahnschrift": ("bahnschrift.ttf", "bahnschrift.ttf", "bahnschrift.ttf", "bahnschrift.ttf"),
    "Comic Sans MS": ("comic.ttf", "comicbd.ttf", "comici.ttf", "comicz.ttf"),
    "Impact": ("impact.ttf", "impact.ttf", "impact.ttf", "impact.ttf"),
    "Lucida Console": ("lucon.ttf", "lucon.ttf", "lucon.ttf", "lucon.ttf"),
}

# Aliases commonly seen in PDFs created by Word, LibreOffice, LaTeX, Chrome, macOS, Adobe, etc.
_FAMILY_ALIASES: list[tuple[tuple[str, ...], str, str]] = [
    # (substrings in lower-case normalized name, canonical Windows family, category)
    (("arialnarrow", "arial narrow"), "Arial Narrow", "sans"),
    (("arial", "helvetica", "helv", "liberationsans", "nimbussans", "arimo", "texgyreheros"), "Arial", "sans"),
    (("calibri", "carlito", "aptos"), "Calibri", "sans"),
    (("timesnewroman", "times new roman", "timesroman", "times", "liberationserif", "nimbusroman", "tinos", "texgyretermes"), "Times New Roman", "serif"),
    (("cambria", "caladea"), "Cambria", "serif"),
    (("georgia",), "Georgia", "serif"),
    (("verdana",), "Verdana", "sans"),
    (("tahoma",), "Tahoma", "sans"),
    (("segoeui", "segoe ui"), "Segoe UI", "sans"),
    (("trebuchet",), "Trebuchet MS", "sans"),
    (("courier", "liberationmono", "nimbusmono", "cousine"), "Courier New", "mono"),
    (("consolas", "dejavusansmono", "menlo", "monaco", "firacode", "jetbrainsmono", "cascadia"), "Consolas", "mono"),
    (("candara",), "Candara", "sans"),
    (("corbel",), "Corbel", "sans"),
    (("constantia",), "Constantia", "serif"),
    (("centurygothic", "century gothic", "avantgarde", "futura"), "Century Gothic", "sans"),
    (("garamond", "ebgaramond"), "Garamond", "serif"),
    (("palatino", "texgyrepagella"), "Palatino Linotype", "serif"),
    (("bookantiqua", "book antiqua"), "Book Antiqua", "serif"),
    (("franklingothic", "franklin gothic"), "Franklin Gothic", "sans"),
    (("bahnschrift", "din"), "Bahnschrift", "sans"),
    (("comicsans", "comic sans"), "Comic Sans MS", "sans"),
    (("impact",), "Impact", "sans"),
    (("lucidaconsole", "lucida console"), "Lucida Console", "mono"),
    (("cmr", "lmroman", "computer modern", "latinmodern"), "Times New Roman", "serif"),
    (("cmss", "lmsans", "roboto", "opensans", "open sans", "lato", "inter", "montserrat", "sourcesans", "notosans", "dejavusans", "ubuntu"), "Arial", "sans"),
]

_CSS_STACKS: dict[str, str] = {
    "Arial": "'Arial', 'Helvetica Neue', Helvetica, sans-serif",
    "Arial Narrow": "'Arial Narrow', 'Arial', sans-serif",
    "Calibri": "'Calibri', 'Segoe UI', Arial, sans-serif",
    "Times New Roman": "'Times New Roman', Times, Georgia, serif",
    "Cambria": "'Cambria', Georgia, 'Times New Roman', serif",
    "Georgia": "'Georgia', 'Times New Roman', serif",
    "Verdana": "'Verdana', Geneva, sans-serif",
    "Tahoma": "'Tahoma', Geneva, sans-serif",
    "Segoe UI": "'Segoe UI', Arial, sans-serif",
    "Trebuchet MS": "'Trebuchet MS', Arial, sans-serif",
    "Courier New": "'Courier New', Courier, monospace",
    "Consolas": "'Consolas', 'Courier New', monospace",
    "Candara": "'Candara', Calibri, sans-serif",
    "Corbel": "'Corbel', Calibri, sans-serif",
    "Constantia": "'Constantia', Georgia, serif",
    "Century Gothic": "'Century Gothic', Arial, sans-serif",
    "Garamond": "'Garamond', Georgia, serif",
    "Palatino Linotype": "'Palatino Linotype', 'Book Antiqua', Georgia, serif",
    "Book Antiqua": "'Book Antiqua', Georgia, serif",
    "Franklin Gothic": "'Franklin Gothic Medium', Arial, sans-serif",
    "Bahnschrift": "'Bahnschrift', 'Segoe UI', Arial, sans-serif",
    "Comic Sans MS": "'Comic Sans MS', cursive, sans-serif",
    "Impact": "'Impact', 'Arial Black', sans-serif",
    "Lucida Console": "'Lucida Console', Consolas, monospace",
}

_FONT_INDEX_CACHE: dict[str, Path] | None = None
_FITZ_FONT_CACHE: dict[str, fitz.Font] = {}
_FONT_CACHE_LOCK = threading.Lock()


def _get_font_dirs() -> list[Path]:
    dirs: list[Path] = []
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if win_fonts.exists():
        dirs.append(win_fonts)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        user_fonts = Path(local_app) / "Microsoft" / "Windows" / "Fonts"
        if user_fonts.exists():
            dirs.append(user_fonts)
    return dirs


def _get_font_index() -> dict[str, Path]:
    """Build a case-insensitive filename -> Path map of all installed Windows fonts."""
    global _FONT_INDEX_CACHE
    with _FONT_CACHE_LOCK:
        if _FONT_INDEX_CACHE is not None:
            return _FONT_INDEX_CACHE
        idx: dict[str, Path] = {}
        for d in _get_font_dirs():
            try:
                for p in d.iterdir():
                    if p.is_file() and p.suffix.lower() in (".ttf", ".otf", ".ttc"):
                        idx.setdefault(p.name.lower(), p)
            except OSError:
                continue
        _FONT_INDEX_CACHE = idx
        return idx


def _strip_subset_prefix(font_raw: str) -> str:
    """Remove 6-letter PDF subset prefix like 'BCDFEE+Calibri-Bold' -> 'Calibri-Bold'."""
    name = (font_raw or "").strip()
    if "+" in name:
        prefix, rest = name.split("+", 1)
        if len(prefix) == 6 and prefix.isalpha():
            return rest.strip()
    return name


def parse_pdf_font_info(font_raw: str, flags: int = 0) -> dict[str, Any]:
    """
    Parse a PDF span's raw font name and PyMuPDF flags into clean style metadata:
      - font_raw: original raw font name
      - font_family: human-friendly matched family (e.g. 'Times New Roman', 'Calibri', 'Arial')
      - font_display: display label for UI badge (preserves original clean name if recognizable)
      - font_category: 'serif' | 'sans' | 'mono'
      - bold: bool
      - italic: bool
      - css_family: exact CSS font-family stack for browser preview
    """
    cleaned = _strip_subset_prefix(font_raw)
    low = cleaned.lower()
    compact = re.sub(r"[^a-z0-9]", "", low)

    bold = bool(flags & 16) or any(k in low for k in ("bold", "black", "heavy", "demi", "semibold", "extrabold", "medi"))
    italic = bool(flags & 2) or any(k in low for k in ("italic", "oblique", "slant", "kursiv"))
    # Short suffix patterns like 'Times-BoldItalic', 'ArialMT-Bold', 'Calibri-Italic', 'helvB'
    if re.search(r"[-,](b|bd|bi)$", low):
        bold = True
    if re.search(r"[-,](i|it|bi|ob)$", low):
        italic = True

    is_mono_flag = bool(flags & 8)
    is_serif_flag = bool(flags & 4)

    matched_family = ""
    category = "mono" if is_mono_flag else ("serif" if is_serif_flag else "sans")

    # 1. Exact check against curated Windows font aliases
    for patterns, canonical, cat in _FAMILY_ALIASES:
        if any(pat in compact or pat in low for pat in patterns):
            matched_family = canonical
            category = cat
            break

    # 2. Check if an installed font directly matches the base name (e.g. Roboto, OpenSans, Lato)
    base_display = re.sub(
        r"[-,\s]*(BoldItalic|BoldOblique|Bold|Italic|Oblique|Regular|Roman|Normal|Medium|SemiBold|Light|Thin|Black|PSMT|MT|PS)$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip() or cleaned

    if not matched_family:
        base_compact = re.sub(r"[^a-z0-9]", "", base_display.lower())
        if len(base_compact) >= 3:
            idx = _get_font_index()
            for fname in idx:
                stem = Path(fname).stem.lower()
                if stem == base_compact or stem.startswith(base_compact):
                    matched_family = base_display
                    break

    if not matched_family:
        if category == "mono":
            matched_family = "Courier New"
        elif category == "serif":
            matched_family = "Times New Roman"
        else:
            matched_family = "Arial"

    css_family = _CSS_STACKS.get(matched_family)
    if not css_family:
        fallback_css = "monospace" if category == "mono" else ("Georgia, serif" if category == "serif" else "Arial, sans-serif")
        css_family = f"'{matched_family}', {fallback_css}"

    is_generic_internal = bool(re.match(r"^(f\d+|cid|tt\d+|c0)", base_display.lower()))
    display = base_display if (base_display and not is_generic_internal) else matched_family
    if display.lower() in ("helv", "helvetica"):
        display = "Helvetica / Arial"
    elif display.lower() in ("tiro", "times"):
        display = "Times New Roman"
    elif display.lower() in ("cour", "courier"):
        display = "Courier New"

    return {
        "font_raw": font_raw or "",
        "font_family": matched_family,
        "font_display": display,
        "font_category": category,
        "bold": bold,
        "italic": italic,
        "css_family": css_family,
    }


def _find_dynamic_font_file(family_name: str, bold: bool, italic: bool) -> Path | None:
    """Try to find an installed TTF/OTF file matching an arbitrary user-installed family name."""
    base = re.sub(r"[^a-z0-9]", "", (family_name or "").lower())
    if len(base) < 3:
        return None
    idx = _get_font_index()
    candidates: list[tuple[int, Path]] = []
    for fname, path in idx.items():
        stem = Path(fname).stem.lower()
        stem_clean = re.sub(r"[^a-z0-9]", "", stem)
        if not stem_clean.startswith(base):
            continue
        has_b = any(k in stem for k in ("bold", "bd", "black", "demi"))
        has_i = any(k in stem for k in ("italic", "oblique", "it"))
        score = 0
        if has_b == bold:
            score += 4
        if has_i == italic:
            score += 4
        if stem_clean == base and not bold and not italic:
            score += 3
        candidates.append((score, path))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def find_windows_font_file(
    font_family: str = "Arial",
    font_category: str = "sans",
    bold: bool = False,
    italic: bool = False,
) -> Path | None:
    """Resolve the best matching installed Windows .ttf/.otf/.ttc file for the requested family & style."""
    idx = _get_font_index()

    def _lookup_family(fam: str) -> Path | None:
        files = _FAMILY_FILES.get(fam)
        if files:
            # Select exact variant, gracefully falling back to bold/italic/regular of the same family
            if bold and italic:
                order = (files[3], files[1], files[2], files[0])
            elif bold:
                order = (files[1], files[0])
            elif italic:
                order = (files[2], files[0])
            else:
                order = (files[0],)
            for fn in order:
                p = idx.get(fn.lower())
                if p and p.exists():
                    return p
        return _find_dynamic_font_file(fam, bold, italic)

    # 1. Exact family lookup (or alias re-parse)
    if font_family:
        p = _lookup_family(font_family)
        if p:
            return p
        parsed = parse_pdf_font_info(font_family)
        p = _lookup_family(parsed["font_family"])
        if p:
            return p

    # 2. Category fallback (never falls back to wrong serif/sans/mono class!)
    fallbacks = {
        "serif": ("Times New Roman", "Georgia", "Cambria"),
        "mono": ("Courier New", "Consolas", "Lucida Console"),
        "sans": ("Arial", "Calibri", "Segoe UI", "Verdana"),
    }.get(font_category, ("Arial", "Calibri", "Segoe UI"))

    for fb in fallbacks:
        p = _lookup_family(fb)
        if p:
            return p
    return None


def _try_extract_embedded_full_font(
    doc: fitz.Document,
    page: fitz.Page,
    font_raw: str,
    text: str,
) -> fitz.Font | None:
    """
    If the PDF embeds a COMPLETE (non-subset) TrueType/OpenType font matching `font_raw`
    and it contains every glyph needed for `text`, load it directly for 100% native fidelity!
    Subset fonts (prefixed with 'ABCDEF+') are skipped because newly typed characters might be missing.
    """
    if not font_raw or "+" in font_raw:
        return None
    target_low = font_raw.strip().lower()
    try:
        for f_info in page.get_fonts(full=True):
            xref = int(f_info[0])
            f_ext_name = str(f_info[3] or "").strip()
            if not f_ext_name or "+" in f_ext_name:
                continue
            if f_ext_name.lower() == target_low or target_low in f_ext_name.lower():
                _base, ext, _subtype, buf = doc.extract_font(xref)
                if buf and len(buf) > 12000 and ext.lower() in ("ttf", "otf", "cff"):
                    candidate = fitz.Font(fontbuffer=buf)
                    # Verify every non-whitespace char in new text exists in this embedded font!
                    if all(ch.isspace() or candidate.has_glyph(ord(ch)) for ch in text):
                        return candidate
    except Exception:
        return None
    return None


def resolve_fitz_font(
    doc: fitz.Document | None = None,
    page: fitz.Page | None = None,
    font_raw: str = "",
    font_family: str = "",
    font_category: str = "sans",
    bold: bool = False,
    italic: bool = False,
    text: str = "",
) -> fitz.Font:
    """
    Return the closest possible `fitz.Font` to the original PDF typography.
    Priority:
      1. Complete embedded font inside the PDF (if non-subset and covers all characters)
      2. Exact matching Windows TTF/OTF/TTC font file (Arial, Calibri, Times New Roman, Georgia, etc.)
      3. Built-in MuPDF Unicode fallback font matching category
    """
    # 1. Try complete embedded font when editing with Original font preserved
    if doc is not None and page is not None and font_raw and (not font_family or font_family == "__original__"):
        emb = _try_extract_embedded_full_font(doc, page, font_raw, text)
        if emb is not None:
            return emb

    # 2. Match exact installed Windows font file
    effective_family = font_family
    effective_cat = font_category
    if not effective_family or effective_family == "__original__":
        parsed = parse_pdf_font_info(font_raw)
        effective_family = parsed["font_family"]
        if not effective_cat:
            effective_cat = parsed["font_category"]

    ttf_path = find_windows_font_file(effective_family, effective_cat, bold=bold, italic=italic)
    if ttf_path is not None:
        key = str(ttf_path)
        with _FONT_CACHE_LOCK:
            cached = _FITZ_FONT_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            f = fitz.Font(fontfile=key)
            with _FONT_CACHE_LOCK:
                _FITZ_FONT_CACHE[key] = f
            return f
        except Exception:
            pass

    # 3. Clean MuPDF built-in fallback
    if effective_cat == "serif":
        name = "tibi" if (bold and italic) else ("tibo" if bold else ("tiit" if italic else "tiro"))
    elif effective_cat == "mono":
        name = "cobi" if (bold and italic) else ("cobo" if bold else ("coit" if italic else "cour"))
    else:
        name = "hebi" if (bold and italic) else ("hebo" if bold else ("heit" if italic else "helv"))
    return fitz.Font(name)


def list_available_editor_fonts() -> list[dict[str, str]]:
    """Return available installed font families for the Editor font dropdown."""
    idx = _get_font_index()
    available: list[dict[str, str]] = []
    for family, files in _FAMILY_FILES.items():
        if any(fn.lower() in idx for fn in files):
            available.append({
                "family": family,
                "css": _CSS_STACKS.get(family, f"'{family}', sans-serif"),
            })
    return available
