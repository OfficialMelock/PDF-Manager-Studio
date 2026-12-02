"""Network & local scanner/printer discovery (mDNS AirScan/eSCL, IPP, WIA, Win32Print),
live document scanning, direct PDF printing, and multi-format export (PDF, OCR-PDF, DOCX, PNG, JPG, TXT)."""

from __future__ import annotations

import asyncio
import base64
import gc
import io
import re
import socket
import ssl
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz
from PIL import Image, ImageEnhance, ImageOps

from .ocr_engine import _pick_unicode_font, _recognize_png_bytes
from .utils import (
    ensure_writable_output_dir,
    format_bytes,
    get_pdf_info,
    get_scan_dir,
    get_session_temp_dir,
    sanitize_filename,
    unique_output_path,
)


# ---------------------------------------------------------------------------
# Helpers: eSCL Capabilities & XML
# ---------------------------------------------------------------------------
_UNVERIFIED_SSL = ssl._create_unverified_context()


def _http_request(
    url: str,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    ctx = _UNVERIFIED_SSL if url.lower().startswith("https://") else None
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.status, resp_headers, resp.read()


def _fetch_escl_capabilities(escl_base: str, timeout: float = 2.5) -> dict[str, Any]:
    """Query /eSCL/ScannerCapabilities XML for exact supported DPIs, color modes & input sources."""
    caps: dict[str, Any] = {
        "make_model": "",
        "manufacturer": "",
        "admin_uri": "",
        "has_platen": True,
        "has_adf": False,
        "color_modes": ["RGB24", "Grayscale8"],
        "dpis": [150, 200, 300],
        "max_width": 2480,   # A4 width in 1/300" units
        "max_height": 3508,  # A4 height in 1/300" units
        "online": False,
    }
    try:
        _, _, raw = _http_request(f"{escl_base.rstrip('/')}/ScannerCapabilities", timeout=timeout)
        root = ET.fromstring(raw)
        caps["online"] = True

        def _find_text(local_name: str) -> str:
            for el in root.iter():
                if el.tag.endswith("}" + local_name) or el.tag == local_name:
                    if el.text and el.text.strip():
                        return el.text.strip()
            return ""

        caps["make_model"] = _find_text("MakeAndModel")
        caps["manufacturer"] = _find_text("Manufacturer")
        caps["admin_uri"] = _find_text("AdminURI")

        has_platen = any(el.tag.endswith("}Platen") or el.tag == "Platen" for el in root.iter())
        has_adf = any(el.tag.endswith("}Adf") or el.tag == "Adf" for el in root.iter())
        caps["has_platen"] = has_platen or not has_adf
        caps["has_adf"] = has_adf

        color_modes = []
        dpis = set()
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            if tag == "ColorMode" and el.text and el.text.strip():
                cm = el.text.strip()
                if cm not in color_modes:
                    color_modes.append(cm)
            elif tag == "XResolution" and el.text and el.text.strip().isdigit():
                dpis.add(int(el.text.strip()))
            elif tag == "MaxWidth" and el.text and el.text.strip().isdigit():
                caps["max_width"] = max(1000, int(el.text.strip()))
            elif tag == "MaxHeight" and el.text and el.text.strip().isdigit():
                caps["max_height"] = max(1000, int(el.text.strip()))

        if color_modes:
            caps["color_modes"] = color_modes
        if dpis:
            caps["dpis"] = sorted(dpis)
    except Exception:
        pass
    return caps


# ---------------------------------------------------------------------------
# Device Discovery: mDNS (eSCL + IPP) + Windows WIA + Win32Print
# ---------------------------------------------------------------------------
def _discover_mdns(timeout: float = 2.4) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Browse local network via mDNS/Bonjour for AirScan/eSCL scanners and AirPrint/IPP printers."""
    escl_map: dict[str, dict[str, Any]] = {}
    net_printers: dict[str, dict[str, Any]] = {}

    try:
        from zeroconf import ServiceBrowser, Zeroconf

        raw_services: list[tuple[str, str, list[str], int, dict[str, str]]] = []
        svc_lock = threading.Lock()

        class _Listener:
            def add_service(self, zc: Any, stype: str, name: str) -> None:
                try:
                    info = zc.get_service_info(stype, name, timeout=1200)
                    if not info:
                        return
                    addrs = [socket.inet_ntoa(a) for a in info.addresses if len(a) == 4]
                    if not addrs:
                        return
                    props = {
                        k.decode("utf-8", "ignore").lower(): (
                            v.decode("utf-8", "ignore") if isinstance(v, bytes) else str(v)
                        )
                        for k, v in (info.properties or {}).items()
                    }
                    with svc_lock:
                        raw_services.append((stype, name, addrs, int(info.port), props))
                except Exception:
                    pass

            def update_service(self, *args: Any) -> None:
                pass

            def remove_service(self, *args: Any) -> None:
                pass

        zc = Zeroconf()
        browsers: list[Any] = []
        try:
            listener = _Listener()
            stypes = [
                "_uscan._tcp.local.",
                "_uscans._tcp.local.",
                "_ipp._tcp.local.",
                "_ipps._tcp.local.",
                "_printer._tcp.local.",
            ]
            browsers = [ServiceBrowser(zc, st, listener) for st in stypes]
            time.sleep(max(1.2, min(4.0, timeout)))
        finally:
            for b in browsers:
                try:
                    b.cancel()
                except Exception:
                    pass
            try:
                zc.close()
            except Exception:
                pass

        with svc_lock:
            collected = list(raw_services)
        for stype, svc_name, addrs, port, props in collected:
            ip = addrs[0]
            display = props.get("ty") or svc_name.split("._")[0]
            admin_url = props.get("adminurl") or f"http://{ip}/"

            if stype in {"_uscan._tcp.local.", "_uscans._tcp.local."}:
                is_tls = stype == "_uscans._tcp.local."
                rs = (props.get("rs") or "eSCL").strip("/")
                scheme = "https" if is_tls else "http"
                base_url = f"{scheme}://{ip}:{port}/{rs}"
                key = f"{ip}|{display.lower()}"
                # Prefer HTTP _uscan over HTTPS _uscans when both advertised on local LAN
                if key not in escl_map or not is_tls:
                    escl_map[key] = {
                        "id": f"escl:{ip}:{port}",
                        "name": display,
                        "ip": ip,
                        "port": port,
                        "protocol": "eSCL / AirScan",
                        "escl_url": base_url,
                        "admin_uri": admin_url,
                        "wia_id": "",
                        "online": True,
                    }
            else:
                key = f"{ip}|{display.lower()}"
                if key not in net_printers:
                    net_printers[key] = {
                        "name": display,
                        "ip": ip,
                        "port": port,
                        "protocol": "IPP / AirPrint" if "ipp" in stype else "LPD / Netzwerk",
                        "admin_uri": admin_url,
                    }
    except Exception:
        pass

    # Enrich eSCL scanners with real ScannerCapabilities
    scanners: list[dict[str, Any]] = []
    for entry in escl_map.values():
        caps = _fetch_escl_capabilities(entry["escl_url"])
        if caps["make_model"]:
            entry["name"] = caps["make_model"]
        entry["manufacturer"] = caps["manufacturer"]
        if caps["admin_uri"]:
            entry["admin_uri"] = caps["admin_uri"]
        entry["has_platen"] = caps["has_platen"]
        entry["has_adf"] = caps["has_adf"]
        entry["dpis"] = caps["dpis"]
        entry["color_modes"] = caps["color_modes"]
        entry["max_width"] = caps["max_width"]
        entry["max_height"] = caps["max_height"]
        entry["online"] = caps["online"]
        scanners.append(entry)

    return scanners, list(net_printers.values())


def _discover_wia_scanners() -> list[dict[str, Any]]:
    """Enumerate Windows WIA scanners (USB + WSD/LAN) with safe COM cleanup."""
    import pythoncom
    import win32com.client

    scanners: list[dict[str, Any]] = []
    co_init = False
    try:
        pythoncom.CoInitialize()
        co_init = True
    except Exception:
        co_init = False
    mgr = None
    infos = None
    di = None
    p_coll = None
    p = None
    try:
        mgr = win32com.client.Dispatch("WIA.DeviceManager")
        infos = mgr.DeviceInfos
        count = infos.Count
        for i in range(1, count + 1):
            di = infos.Item(i)
            dev_type = int(di.Type)
            dev_id = str(di.DeviceID)
            props: dict[str, Any] = {}
            p_coll = di.Properties
            for j in range(1, p_coll.Count + 1):
                p = p_coll.Item(j)
                try:
                    props[str(p.Name)] = p.Value
                except Exception:
                    pass
                p = None
            p_coll = None
            di = None

            # Type 1 == ScannerDeviceType
            if dev_type == 1:
                name = str(props.get("Name") or "WIA Scanner")
                port = str(props.get("Port") or "")
                mfr = str(props.get("Manufacturer") or "")
                is_net = any(k in port.upper() for k in ("WSD", "HTTP", "BRNET", "URN:", "IP_", "LAN")) or "LAN" in name.upper()
                scanners.append({
                    "id": f"wia:{dev_id}",
                    "name": name,
                    "manufacturer": mfr,
                    "ip": "",
                    "port": port,
                    "protocol": "WIA (Netzwerk)" if is_net else "WIA (USB / Lokal)",
                    "escl_url": "",
                    "admin_uri": "",
                    "wia_id": dev_id,
                    "has_platen": True,
                    "has_adf": True,
                    "dpis": [150, 200, 300, 600],
                    "color_modes": ["RGB24", "Grayscale8", "BlackAndWhite1"],
                    "online": True,
                })
    except Exception:
        pass
    finally:
        p = None
        p_coll = None
        di = None
        infos = None
        mgr = None
        gc.collect()
        if co_init:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    return scanners


_PRINTER_STATUS_MAP = [
    (0x00000080, "Offline"),
    (0x00000002, "Fehler"),
    (0x00000008, "Papierstau"),
    (0x00000010, "Kein Papier"),
    (0x00020000, "Toner / Tinte niedrig"),
    (0x00040000, "Kein Toner / Tinte"),
    (0x00000400, "Druckt…"),
    (0x00000001, "Angehalten"),
    (0x00000200, "Beschäftigt"),
]

_VIRTUAL_KEYWORDS = ("microsoft print to pdf", "microsoft xps", "onenote", "fax", "anydesk")


def _discover_windows_printers() -> list[dict[str, Any]]:
    """Enumerate installed Windows printers via win32print."""
    import win32print

    printers: list[dict[str, Any]] = []
    default_name = ""
    try:
        default_name = win32print.GetDefaultPrinter()
    except Exception:
        pass

    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    try:
        raw = win32print.EnumPrinters(flags, None, 2)
        for p in raw:
            name = str(p.get("pPrinterName") or "")
            driver = str(p.get("pDriverName") or "")
            port = str(p.get("pPortName") or "")
            status_bits = int(p.get("Status") or 0)
            attrs = int(p.get("Attributes") or 0)

            status_text = "Bereit"
            if attrs & 0x00000400:  # PRINTER_ATTRIBUTE_WORK_OFFLINE
                status_text = "Offline"
            else:
                for bit, label in _PRINTER_STATUS_MAP:
                    if status_bits & bit:
                        status_text = label
                        break

            low = name.lower()
            is_virtual = any(k in low for k in _VIRTUAL_KEYWORDS)
            is_network = (
                port.upper().startswith(("WSD", "IP_", "TCP", "\\\\", "BRN", "CNBJNP", "HTTP"))
                or bool(attrs & 0x00000010)
            )
            printers.append({
                "name": name,
                "driver": driver,
                "port": port,
                "status": status_text,
                "is_default": name == default_name,
                "is_virtual": is_virtual,
                "is_network": is_network,
                "ip": "",
                "admin_uri": "",
                "installed": True,
            })
    except Exception:
        pass

    # Real hardware printers first, default printer at the very top
    printers.sort(key=lambda x: (x["is_virtual"], not x["is_default"], x["name"].lower()))
    return printers


def _normalize_device_key(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", name.lower())
    cleaned = re.sub(r"\b(series|lan|network|wsd|scanner|printer)\b", "", cleaned)
    return " ".join(cleaned.split())


def discover_devices(timeout: float = 2.4) -> dict[str, Any]:
    """Discover all local & network scanners and printers, merging duplicates cleanly."""
    t0 = time.perf_counter()

    escl_scanners, mdns_printers = _discover_mdns(timeout=timeout)
    wia_scanners = _discover_wia_scanners()
    win_printers = _discover_windows_printers()

    # Merge WIA scanners with eSCL scanners if they represent the same physical device
    merged_scanners: list[dict[str, Any]] = list(escl_scanners)
    for wia in wia_scanners:
        w_key = _normalize_device_key(wia["name"])
        matched = False
        for es in merged_scanners:
            e_key = _normalize_device_key(es["name"])
            if e_key and w_key and (e_key in w_key or w_key in e_key):
                es["wia_id"] = wia["wia_id"]
                es["protocol"] = "WLAN AirScan (eSCL) + WIA"
                matched = True
                break
        if not matched:
            merged_scanners.append(wia)

    # Enrich Windows printers with mDNS IP & Web-Admin link; add discovered network-only printers too
    merged_printers: list[dict[str, Any]] = list(win_printers)
    for mp in mdns_printers:
        m_key = _normalize_device_key(mp["name"])
        matched = False
        for wp in merged_printers:
            w_key = _normalize_device_key(wp["name"])
            if m_key and w_key and (m_key in w_key or w_key in m_key):
                wp["ip"] = mp["ip"]
                wp["admin_uri"] = mp["admin_uri"]
                wp["is_network"] = True
                matched = True
                break
        if not matched:
            merged_printers.append({
                "name": mp["name"],
                "driver": mp["protocol"],
                "port": f"{mp['ip']}:{mp['port']}",
                "status": "Im Netzwerk gefunden",
                "is_default": False,
                "is_virtual": False,
                "is_network": True,
                "ip": mp["ip"],
                "admin_uri": mp["admin_uri"],
                "installed": False,
            })

    elapsed_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "scanners": merged_scanners,
        "printers": merged_printers,
        "duration_ms": elapsed_ms,
    }


# ---------------------------------------------------------------------------
# Scanning Engines (eSCL Network Scan + Windows WIA)
# ---------------------------------------------------------------------------
def _scan_via_escl(
    device: dict[str, Any],
    dpi: int,
    color_mode: str,
    source: str,
    progress_cb: Callable[[float, str], None] | None = None,
) -> list[bytes]:
    escl_url = str(device.get("escl_url") or "").rstrip("/")
    if not escl_url:
        raise RuntimeError("Kein eSCL-Endpunkt vorhanden.")

    if progress_cb:
        progress_cb(0.12, f"Verbinde mit {device.get('name')} ({device.get('ip')})…")

    caps = _fetch_escl_capabilities(escl_url, timeout=4.0)
    supported_dpis = caps.get("dpis") or [150, 200, 300]
    chosen_dpi = min(supported_dpis, key=lambda d: abs(d - dpi))

    supported_colors = caps.get("color_modes") or ["RGB24", "Grayscale8"]
    if color_mode == "bw":
        escl_color = "BlackAndWhite1" if "BlackAndWhite1" in supported_colors else (
            "Grayscale8" if "Grayscale8" in supported_colors else supported_colors[0]
        )
    elif color_mode == "gray":
        escl_color = "Grayscale8" if "Grayscale8" in supported_colors else supported_colors[0]
    else:
        escl_color = "RGB24" if "RGB24" in supported_colors else supported_colors[0]

    escl_source = "Feeder" if (source == "feeder" and caps.get("has_adf")) else "Platen"
    width_300 = min(2480, int(caps.get("max_width", 2480)))
    height_300 = min(3508, int(caps.get("max_height", 3508)))

    xml_payload = f"""<?xml version="1.0" encoding="UTF-8"?>
<scan:ScanSettings xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
  <pwg:Version>2.6</pwg:Version>
  <pwg:ScanRegions>
    <pwg:ScanRegion>
      <pwg:Height>{height_300}</pwg:Height>
      <pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>
      <pwg:Width>{width_300}</pwg:Width>
      <pwg:XOffset>0</pwg:XOffset>
      <pwg:YOffset>0</pwg:YOffset>
    </pwg:ScanRegion>
  </pwg:ScanRegions>
  <pwg:InputSource>{escl_source}</pwg:InputSource>
  <scan:ColorMode>{escl_color}</scan:ColorMode>
  <scan:XResolution>{chosen_dpi}</scan:XResolution>
  <scan:YResolution>{chosen_dpi}</scan:YResolution>
  <pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat>
</scan:ScanSettings>""".encode("utf-8")

    if progress_cb:
        progress_cb(0.25, f"Starte Scan ({chosen_dpi} DPI, {'Einzug' if escl_source == 'Feeder' else 'Flachbett'})…")

    status, headers, _ = _http_request(
        f"{escl_url}/ScanJobs",
        method="POST",
        data=xml_payload,
        headers={"Content-Type": "text/xml; charset=utf-8"},
        timeout=20.0,
    )
    if status not in (200, 201):
        raise RuntimeError(f"Scanner hat Scan-Auftrag abgelehnt (HTTP {status}).")

    location = headers.get("location", "")
    if not location:
        raise RuntimeError("Scanner hat keine Job-URL (Location) zurückgegeben.")

    # Resolve relative Location cleanly
    if location.startswith("/"):
        parsed = urllib.parse.urlparse(escl_url)
        job_url = f"{parsed.scheme}://{parsed.netloc}{location}"
    elif location.startswith("http://") or location.startswith("https://"):
        job_url = location
    else:
        job_url = f"{escl_url}/{location.lstrip('/')}"
    job_url = job_url.rstrip("/")

    pages_bytes: list[bytes] = []
    max_pages = 50 if escl_source == "Feeder" else 1

    try:
        for page_idx in range(1, max_pages + 1):
            if progress_cb:
                progress_cb(min(0.85, 0.35 + page_idx * 0.15), f"Scanne Seite {page_idx}…")
            try:
                _, _, img_data = _http_request(f"{job_url}/NextDocument", method="GET", timeout=90.0)
                if img_data:
                    pages_bytes.append(img_data)
            except urllib.error.HTTPError as he:
                if he.code in (404, 410):
                    break  # No more pages in feeder
                if he.code == 503 and page_idx == 1:
                    # Scanner warming up — retry once after short pause
                    time.sleep(1.5)
                    _, _, img_data = _http_request(f"{job_url}/NextDocument", method="GET", timeout=90.0)
                    if img_data:
                        pages_bytes.append(img_data)
                else:
                    if pages_bytes:
                        break
                    raise RuntimeError(f"Scanner-Fehler beim Abrufen des Dokuments (HTTP {he.code}).")
    finally:
        try:
            _http_request(job_url, method="DELETE", timeout=4.0)
        except Exception:
            pass

    if not pages_bytes:
        raise RuntimeError("Der Scanner hat keine Seite geliefert. Liegt Papier auf dem Glas bzw. im Einzug?")
    return pages_bytes


def _scan_via_wia(
    device: dict[str, Any],
    dpi: int,
    color_mode: str,
    source: str,
    progress_cb: Callable[[float, str], None] | None = None,
) -> list[bytes]:
    """Scan page(s) using Windows WIA COM API."""
    import pythoncom
    import win32com.client

    wia_id = str(device.get("wia_id") or "")
    if not wia_id:
        raise RuntimeError("Keine WIA-Geräte-ID vorhanden.")

    if progress_cb:
        progress_cb(0.15, f"Verbinde über Windows WIA mit {device.get('name')}…")

    pages_bytes: list[bytes] = []
    co_init = False
    try:
        pythoncom.CoInitialize()
        co_init = True
    except Exception:
        co_init = False
    mgr = None
    infos = None
    di = None
    target_info = None
    dev = None
    item = None
    p = None
    img_file = None
    try:
        mgr = win32com.client.Dispatch("WIA.DeviceManager")
        infos = mgr.DeviceInfos
        for i in range(1, infos.Count + 1):
            di = infos.Item(i)
            if str(di.DeviceID) == wia_id:
                target_info = di
                di = None
                break
            di = None

        if target_info is None:
            raise RuntimeError("WIA-Scanner nicht gefunden. Ist er eingeschaltet und verbunden?")

        dev = target_info.Connect()
        target_info = None

        # Set Feeder (1) vs Flatbed (2) on device property 3088 if available
        try:
            for j in range(1, dev.Properties.Count + 1):
                p = dev.Properties.Item(j)
                if p.PropertyID == 3088:
                    p.Value = 1 if source == "feeder" else 2
                p = None
        except Exception:
            p = None

        item = dev.Items.Item(1)
        intent = 4 if color_mode == "bw" else (2 if color_mode == "gray" else 1)
        for prop_id, val in ((6146, intent), (6147, dpi), (6148, dpi)):
            try:
                for j in range(1, item.Properties.Count + 1):
                    p = item.Properties.Item(j)
                    if p.PropertyID == prop_id:
                        p.Value = val
                    p = None
            except Exception:
                p = None

        max_pages = 30 if source == "feeder" else 1
        for pg_num in range(1, max_pages + 1):
            if progress_cb:
                progress_cb(min(0.85, 0.3 + pg_num * 0.15), f"Scanne Seite {pg_num} über WIA…")
            try:
                img_file = item.Transfer("{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}")
                raw = bytes(img_file.FileData.BinaryData)
                img_file = None
                if raw:
                    pages_bytes.append(raw)
            except Exception as exc:
                img_file = None
                if pages_bytes:
                    break
                raise RuntimeError(f"WIA-Scan fehlgeschlagen: {exc}")
    finally:
        img_file = None
        p = None
        item = None
        dev = None
        target_info = None
        di = None
        infos = None
        mgr = None
        gc.collect()
        if co_init:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    if not pages_bytes:
        raise RuntimeError("Kein Scan empfangen.")
    return pages_bytes


def _postprocess_scanned_image(raw_bytes: bytes, color_mode: str, enhance: bool) -> Image.Image:
    with Image.open(io.BytesIO(raw_bytes)) as im:
        work = ImageOps.exif_transpose(im).copy()

    if color_mode == "bw":
        gray = work.convert("L")
        gray = ImageOps.autocontrast(gray, cutoff=2)
        gray = ImageEnhance.Contrast(gray).enhance(1.65)
        work = gray.convert("RGB")
    elif color_mode == "gray":
        gray = work.convert("L")
        if enhance:
            gray = ImageOps.autocontrast(gray, cutoff=1)
            gray = ImageEnhance.Sharpness(gray).enhance(1.25)
        work = gray.convert("RGB")
    else:
        work = work.convert("RGB")
        if enhance:
            work = ImageOps.autocontrast(work, cutoff=1)
            work = ImageEnhance.Sharpness(work).enhance(1.2)
    return work


def _make_scan_page_entry(img_path: Path, dpi: int = 200) -> dict[str, Any]:
    with Image.open(img_path) as im:
        w, h = im.size
        t_img = im.convert("RGB")
        t_img.thumbnail((320, 440), Image.Resampling.LANCZOS)
        t_buf = io.BytesIO()
        t_img.save(t_buf, format="JPEG", quality=82)
        thumb_url = f"data:image/jpeg;base64,{base64.b64encode(t_buf.getvalue()).decode('ascii')}"
    fsize = img_path.stat().st_size
    return {
        "path": str(img_path),
        "name": img_path.name,
        "width": w,
        "height": h,
        "dpi": dpi,
        "rotation": 0,
        "size": fsize,
        "size_formatted": format_bytes(fsize),
        "thumbnail": thumb_url,
    }


def list_staged_scans(scan_dir: Path | None = None) -> list[dict[str, Any]]:
    """List existing un-deleted scan image files inside the user's configured scan directory."""
    target = scan_dir or get_scan_dir()
    if not target.exists():
        return []
    entries: list[dict[str, Any]] = []
    exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
    files = sorted(
        (f for f in target.iterdir() if f.is_file() and f.suffix.lower() in exts),
        key=lambda f: f.stat().st_mtime,
    )
    for f in files:
        try:
            entries.append(_make_scan_page_entry(f, dpi=200))
        except Exception:
            continue
    return entries


def delete_scan_files(paths: list[str | Path], allowed_dir: Path | None = None) -> dict[str, Any]:
    """Permanently delete removed scan image files ONLY inside the configured scan directory."""
    scan_root = (allowed_dir or get_scan_dir()).resolve()
    allowed_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
    deleted = 0
    deleted_paths: list[str] = []
    failed: list[str] = []
    for raw in paths:
        p = Path(raw)
        try:
            rp = p.resolve()
            if not rp.is_relative_to(scan_root):
                failed.append(f"{p.name}: Datei liegt außerhalb des Scan-Ordners")
                continue
            if rp.suffix.lower() not in allowed_exts:
                failed.append(f"{p.name}: Keine Scan-Bilddatei")
                continue
            if rp.exists() and rp.is_file():
                rp.unlink()
                deleted += 1
                deleted_paths.append(str(raw))
        except Exception as exc:
            failed.append(f"{p.name}: {exc}")
    return {"deleted": deleted, "deleted_paths": deleted_paths, "failed": failed}


def scan_document_pages(
    device: dict[str, Any],
    dpi: int = 200,
    color_mode: str = "color",
    source: str = "platen",
    enhance: bool = True,
    scan_dir: Path | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> list[dict[str, Any]]:
    """Execute a live scan on eSCL or WIA scanner and store raw pages in the configured scan_dir."""
    dpi = max(100, min(600, int(dpi)))
    target_scan_dir = ensure_writable_output_dir(scan_dir or get_scan_dir())
    raw_pages: list[bytes] = []

    if device.get("escl_url"):
        try:
            raw_pages = _scan_via_escl(device, dpi, color_mode, source, progress_cb=progress_cb)
        except Exception as escl_err:
            if device.get("wia_id"):
                if progress_cb:
                    progress_cb(0.2, "Wechsle auf Windows WIA…")
                raw_pages = _scan_via_wia(device, dpi, color_mode, source, progress_cb=progress_cb)
            else:
                raise escl_err
    elif device.get("wia_id"):
        raw_pages = _scan_via_wia(device, dpi, color_mode, source, progress_cb=progress_cb)
    else:
        raise ValueError("Ungültiges Scanner-Gerät ausgewählt.")

    results: list[dict[str, Any]] = []
    stamp = time.strftime("%Y-%m-%d_%H%M%S")

    for idx, raw in enumerate(raw_pages, start=1):
        if progress_cb:
            progress_cb(0.88 + 0.1 * (idx / max(len(raw_pages), 1)), f"Verarbeite Scan {idx}/{len(raw_pages)}…")
        img = _postprocess_scanned_image(raw, color_mode=color_mode, enhance=enhance)
        out_png = unique_output_path(target_scan_dir, f"Scan_{stamp}", ".png")
        img.save(out_png, format="PNG", optimize=True)
        results.append(_make_scan_page_entry(out_png, dpi=dpi))

    if progress_cb:
        progress_cb(1.0, "Scan fertig!")
    return results


# ---------------------------------------------------------------------------
# Multi-Format Scan Export (PDF, Searchable OCR-PDF, Editable Word DOCX, PNG, JPG, TXT)
# ---------------------------------------------------------------------------
def _build_word_docx_from_ocr(
    pages_ocr: list[dict[str, Any]],
    out_docx: Path,
    embed_scan_images: bool = False,
) -> Path:
    """Reconstruct a real, cleanly formatted editable Word document (.docx) from OCR line/word geometry."""
    import docx
    from docx.shared import Cm, Pt, RGBColor

    document = docx.Document()
    for sec in document.sections:
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.2)
        sec.right_margin = Cm(2.2)

    normal_style = document.styles["Normal"]
    normal_style.font.name = "Segoe UI"
    normal_style.font.size = Pt(10.5)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    for page_idx, pg in enumerate(pages_ocr):
        if page_idx > 0:
            document.add_page_break()

        words: list[dict[str, Any]] = pg.get("words") or []
        raw_text: str = (pg.get("text") or "").strip()

        if not words and not raw_text:
            p = document.add_paragraph()
            run = p.add_run(f"(Auf Seite {page_idx + 1} wurde kein Text erkannt)")
            run.italic = True
            run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            continue

        # Reconstruct visual lines from OCR words sorted by Y then X
        lines: list[dict[str, Any]] = []
        if words:
            sorted_w = sorted(words, key=lambda w: (w["y"], w["x"]))
            for w in sorted_w:
                cy = w["y"] + w["h"] * 0.5
                placed = False
                for ln in reversed(lines[-5:]):
                    if abs(cy - ln["cy"]) <= max(ln["h"], w["h"]) * 0.58:
                        ln["words"].append(w)
                        ln["h"] = max(ln["h"], w["h"])
                        ln["y0"] = min(ln["y0"], w["y"])
                        ln["y1"] = max(ln["y1"], w["y"] + w["h"])
                        placed = True
                        break
                if not placed:
                    lines.append({
                        "cy": cy,
                        "y0": w["y"],
                        "y1": w["y"] + w["h"],
                        "h": w["h"],
                        "words": [w],
                    })
            for ln in lines:
                ln["words"].sort(key=lambda w: w["x"])
                ln["text"] = " ".join(w["text"] for w in ln["words"]).strip()
            lines.sort(key=lambda ln: ln["y0"])
        else:
            for idx_l, txt_l in enumerate(raw_text.splitlines()):
                if txt_l.strip():
                    lines.append({"y0": idx_l * 24.0, "y1": idx_l * 24.0 + 18.0, "h": 18.0, "text": txt_l.strip()})

        heights = [ln["h"] for ln in lines if ln["h"] > 4]
        med_h = statistics.median(heights) if heights else 20.0

        # Group lines into logical headings and flowing paragraphs
        para_buf: list[str] = []
        prev_y1: float | None = None

        def _flush_para() -> None:
            if not para_buf:
                return
            joined = ""
            for seg in para_buf:
                if joined.endswith("-") and len(joined) > 2 and seg and seg[0].islower():
                    joined = joined[:-1] + seg
                elif joined:
                    joined += " " + seg
                else:
                    joined = seg
            p = document.add_paragraph(joined)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.18
            para_buf.clear()

        for ln in lines:
            txt = ln["text"]
            if not txt:
                continue
            is_heading = (ln["h"] >= med_h * 1.32) and (len(txt) <= 95)
            gap = (ln["y0"] - prev_y1) if prev_y1 is not None else 0.0

            if is_heading:
                _flush_para()
                h_para = document.add_heading(txt, level=2)
                h_para.paragraph_format.space_before = Pt(10)
                h_para.paragraph_format.space_after = Pt(4)
            else:
                if prev_y1 is not None and gap > med_h * 0.92:
                    _flush_para()
                para_buf.append(txt)
            prev_y1 = ln["y1"]

        _flush_para()

        if embed_scan_images and pg.get("img_path") and Path(pg["img_path"]).exists():
            document.add_paragraph()
            cap = document.add_paragraph(f"Original-Scan (Seite {page_idx + 1}):")
            cap.runs[0].font.size = Pt(8.5)
            cap.runs[0].font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
            document.add_picture(str(pg["img_path"]), width=Cm(16.0))

    document.save(str(out_docx))
    return out_docx


def export_scanned_pages(
    page_specs: list[dict[str, Any]],
    output_dir: Path,
    base_name: str = "Gescanntes_Dokument",
    formats: dict[str, bool] | None = None,
    ocr_language: str = "",
    embed_scan_in_docx: bool = False,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """
    Export staged scanned pages simultaneously into ANY combination of:
      - pdf: Standard multi-page PDF
      - pdf_ocr: Searchable multi-page PDF with invisible Windows 11 OCR text layer
      - docx: Editable Microsoft Word document (.docx) reconstructed from OCR text
      - png: Lossless PNG image per page
      - jpg: Compact JPG image per page
      - txt: Plain UTF-8 text file from OCR
    """
    if not page_specs:
        raise ValueError("Keine gescannten Seiten zum Speichern vorhanden.")

    fmts = formats or {"pdf": True}
    if not any(bool(fmts.get(k)) for k in ("pdf", "pdf_ocr", "docx", "png", "jpg", "txt")):
        raise ValueError("Bitte wähle mindestens ein Ausgabeformat aus.")

    clean_stem = sanitize_filename(base_name or "Gescanntes_Dokument")
    output_dir = ensure_writable_output_dir(output_dir)
    needs_ocr = bool(fmts.get("pdf_ocr") or fmts.get("docx") or fmts.get("txt"))

    # 1. Load & apply any user rotations to scanned pages
    prepared_pages: list[dict[str, Any]] = []
    temp_rot_dir = get_session_temp_dir() / "export_rot"
    temp_rot_dir.mkdir(parents=True, exist_ok=True)

    need_png_bytes = bool(fmts.get("png") or needs_ocr)
    need_jpg_bytes = bool(fmts.get("pdf") or fmts.get("pdf_ocr") or fmts.get("jpg"))

    for idx, spec in enumerate(page_specs, start=1):
        p = Path(spec["path"])
        if not p.exists():
            raise FileNotFoundError(f"Gescannte Seite nicht gefunden: {p.name}")
        rot = int(spec.get("rotation", 0)) % 360
        with Image.open(p) as im:
            work = im.convert("RGB")
            if rot != 0:
                work = work.rotate(-rot, expand=True)

            png_bytes = b""
            if need_png_bytes or (rot != 0 and fmts.get("docx")):
                png_buf = io.BytesIO()
                work.save(png_buf, format="PNG", optimize=True)
                png_bytes = png_buf.getvalue()

            jpg_bytes = b""
            if need_jpg_bytes:
                jpg_buf = io.BytesIO()
                work.save(jpg_buf, format="JPEG", quality=92, optimize=True)
                jpg_bytes = jpg_buf.getvalue()

            rot_file = p
            if rot != 0 and png_bytes:
                rot_file = temp_rot_dir / f"rot_{idx}_{p.stem}.png"
                rot_file.write_bytes(png_bytes)

            prepared_pages.append({
                "index": idx,
                "width": work.width,
                "height": work.height,
                "png_bytes": png_bytes,
                "jpg_bytes": jpg_bytes,
                "img_path": str(rot_file),
                "text": "",
                "words": [],
            })

    # 2. Run Offline Windows 11 OCR once if ANY text/OCR output format was chosen
    total_words = 0
    if needs_ocr:
        async def _run_all_ocr() -> None:
            nonlocal total_words
            total = len(prepared_pages)
            for idx, pg in enumerate(prepared_pages, start=1):
                if progress_cb:
                    progress_cb(0.15 + 0.45 * (idx / max(total, 1)), f"Texterkennung (OCR) Seite {idx}/{total}…")
                txt, words = await _recognize_png_bytes(pg["png_bytes"], language_tag=ocr_language)
                pg["text"] = txt
                pg["words"] = words
                total_words += len(words)

        asyncio.run(_run_all_ocr())

    outputs: list[dict[str, Any]] = []
    primary_pdf_path = ""
    font_file = _pick_unicode_font()

    def _build_pdf(out_path: Path, with_ocr_layer: bool) -> dict[str, Any]:
        doc = fitz.open()
        try:
            for pg in prepared_pages:
                # Fit cleanly onto A4 matching orientation (portrait vs landscape)
                if pg["width"] > pg["height"] * 1.1:
                    pw, ph = 841.89, 595.28
                else:
                    pw, ph = 595.28, 841.89
                page = doc.new_page(width=pw, height=ph)
                scale = min(pw / pg["width"], ph / pg["height"])
                dw, dh = pg["width"] * scale, pg["height"] * scale
                x0, y0 = (pw - dw) / 2.0, (ph - dh) / 2.0
                page.insert_image(fitz.Rect(x0, y0, x0 + dw, y0 + dh), stream=pg["jpg_bytes"])

                if with_ocr_layer and pg["words"]:
                    fname = "helv"
                    if font_file:
                        page.insert_font(fontname="scanocr", fontfile=font_file)
                        fname = "scanocr"
                    sx = dw / max(pg["width"], 1)
                    sy = dh / max(pg["height"], 1)
                    for w in pg["words"]:
                        if not w["text"]:
                            continue
                        wx = x0 + w["x"] * sx
                        wy = y0 + (w["y"] + w["h"] * 0.86) * sy
                        wh = max(5.0, w["h"] * sy)
                        page.insert_text(
                            fitz.Point(wx, wy),
                            w["text"] + " ",
                            fontsize=wh,
                            fontname=fname,
                            render_mode=3,
                        )
            try:
                doc.subset_fonts()
            except Exception:
                pass
            doc.save(str(out_path), garbage=3, deflate=True, use_objstms=True)
        finally:
            doc.close()
        return get_pdf_info(out_path, include_thumbnail=False)

    # 3. Generate every selected output format
    if fmts.get("pdf"):
        if progress_cb:
            progress_cb(0.65, "Erstelle PDF…")
        out_pdf = unique_output_path(output_dir, clean_stem, ".pdf")
        meta = _build_pdf(out_pdf, with_ocr_layer=False)
        primary_pdf_path = str(out_pdf)
        outputs.append({
            "kind": "pdf",
            "label": "PDF",
            "name": out_pdf.name,
            "path": str(out_pdf),
            "is_dir": False,
            "detail": f"{meta['pages']} S.",
            "size_formatted": meta["size_formatted"],
        })

    if fmts.get("pdf_ocr"):
        if progress_cb:
            progress_cb(0.74, "Erstelle durchsuchbare OCR-PDF…")
        out_ocr = unique_output_path(output_dir, f"{clean_stem}_OCR", ".pdf")
        meta = _build_pdf(out_ocr, with_ocr_layer=True)
        if not primary_pdf_path:
            primary_pdf_path = str(out_ocr)
        outputs.append({
            "kind": "pdf_ocr",
            "label": "OCR-PDF",
            "name": out_ocr.name,
            "path": str(out_ocr),
            "is_dir": False,
            "detail": f"{meta['pages']} S. · {total_words} Wörter",
            "size_formatted": meta["size_formatted"],
        })

    if fmts.get("docx"):
        if progress_cb:
            progress_cb(0.82, "Erstelle bearbeitbares Word-Dokument (.docx)…")
        out_docx = unique_output_path(output_dir, clean_stem, ".docx")
        _build_word_docx_from_ocr(prepared_pages, out_docx, embed_scan_images=embed_scan_in_docx)
        outputs.append({
            "kind": "docx",
            "label": "Word (.docx)",
            "name": out_docx.name,
            "path": str(out_docx),
            "is_dir": False,
            "detail": f"{total_words} Wörter bearbeitbar",
            "size_formatted": format_bytes(out_docx.stat().st_size),
        })

    if fmts.get("png"):
        if progress_cb:
            progress_cb(0.88, "Speichere PNG-Bilder…")
        if len(prepared_pages) == 1:
            out_png = unique_output_path(output_dir, clean_stem, ".png")
            out_png.write_bytes(prepared_pages[0]["png_bytes"])
            outputs.append({
                "kind": "png",
                "label": "PNG",
                "name": out_png.name,
                "path": str(out_png),
                "is_dir": False,
                "detail": f"{prepared_pages[0]['width']}×{prepared_pages[0]['height']}",
                "size_formatted": format_bytes(out_png.stat().st_size),
            })
        else:
            folder = output_dir / sanitize_filename(f"{clean_stem}_PNG")
            c = 1
            while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                folder = output_dir / sanitize_filename(f"{clean_stem}_PNG_{c}")
                c += 1
            folder.mkdir(parents=True, exist_ok=True)
            for pg in prepared_pages:
                (folder / f"{clean_stem}_Seite_{pg['index']:03d}.png").write_bytes(pg["png_bytes"])
            outputs.append({
                "kind": "png",
                "label": "PNG-Ordner",
                "name": folder.name,
                "path": str(folder),
                "is_dir": True,
                "detail": f"{len(prepared_pages)} PNG-Bilder",
                "size_formatted": "Ordner",
            })

    if fmts.get("jpg"):
        if progress_cb:
            progress_cb(0.93, "Speichere JPG-Bilder…")
        if len(prepared_pages) == 1:
            out_jpg = unique_output_path(output_dir, clean_stem, ".jpg")
            out_jpg.write_bytes(prepared_pages[0]["jpg_bytes"])
            outputs.append({
                "kind": "jpg",
                "label": "JPG",
                "name": out_jpg.name,
                "path": str(out_jpg),
                "is_dir": False,
                "detail": f"{prepared_pages[0]['width']}×{prepared_pages[0]['height']}",
                "size_formatted": format_bytes(out_jpg.stat().st_size),
            })
        else:
            folder = output_dir / sanitize_filename(f"{clean_stem}_JPG")
            c = 1
            while folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                folder = output_dir / sanitize_filename(f"{clean_stem}_JPG_{c}")
                c += 1
            folder.mkdir(parents=True, exist_ok=True)
            for pg in prepared_pages:
                (folder / f"{clean_stem}_Seite_{pg['index']:03d}.jpg").write_bytes(pg["jpg_bytes"])
            outputs.append({
                "kind": "jpg",
                "label": "JPG-Ordner",
                "name": folder.name,
                "path": str(folder),
                "is_dir": True,
                "detail": f"{len(prepared_pages)} JPG-Bilder",
                "size_formatted": "Ordner",
            })

    full_text = "\n\n".join(
        f"=== Seite {pg['index']} ===\n{pg['text']}" for pg in prepared_pages
    ).strip()

    if fmts.get("txt"):
        out_txt = unique_output_path(output_dir, clean_stem, ".txt")
        out_txt.write_text(full_text, encoding="utf-8")
        outputs.append({
            "kind": "txt",
            "label": "Text (.txt)",
            "name": out_txt.name,
            "path": str(out_txt),
            "is_dir": False,
            "detail": f"{total_words} Wörter",
            "size_formatted": format_bytes(out_txt.stat().st_size),
        })

    if progress_cb:
        progress_cb(1.0, "Alle Formate gespeichert!")

    return {
        "outputs": outputs,
        "primary_pdf_path": primary_pdf_path,
        "recognized_text": full_text,
        "total_words": total_words,
        "page_count": len(prepared_pages),
    }


# ---------------------------------------------------------------------------
# Direct PDF Printing via Windows GDI (zero external PDF viewer dependency!)
# ---------------------------------------------------------------------------
def print_pdf_to_printer(pdf_path: str | Path, printer_name: str, dpi: int = 200) -> dict[str, Any]:
    """Print every page of a PDF directly to a Windows printer via native GDI."""
    import win32con
    import win32ui
    from PIL import ImageWin

    src = Path(pdf_path)
    if not src.exists():
        raise FileNotFoundError(f"PDF nicht gefunden: {src}")

    # Open & validate PDF BEFORE touching the Windows print spooler!
    printed_pages = 0
    with fitz.open(str(src)) as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError("Die PDF-Datei ist passwortgeschützt.")
        if len(doc) == 0:
            raise ValueError("Die PDF-Datei enthält keine druckbaren Seiten.")

        hDC = win32ui.CreateDC()
        doc_started = False
        try:
            hDC.CreatePrinterDC(printer_name)
            printable_w = hDC.GetDeviceCaps(win32con.HORZRES)
            printable_h = hDC.GetDeviceCaps(win32con.VERTRES)

            hDC.StartDoc(src.name)
            doc_started = True
            for page in doc:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                if (img.width > img.height) != (printable_w > printable_h):
                    img = img.rotate(90, expand=True)

                scale = min(printable_w / img.width, printable_h / img.height)
                draw_w = int(img.width * scale)
                draw_h = int(img.height * scale)
                x0 = (printable_w - draw_w) // 2
                y0 = (printable_h - draw_h) // 2

                hDC.StartPage()
                dib = ImageWin.Dib(img)
                dib.draw(hDC.GetHandleOutput(), (x0, y0, x0 + draw_w, y0 + draw_h))
                hDC.EndPage()
                printed_pages += 1
            hDC.EndDoc()
            doc_started = False
        except Exception:
            if doc_started:
                try:
                    hDC.AbortDoc()
                except Exception:
                    pass
            raise
        finally:
            try:
                hDC.DeleteDC()
            except Exception:
                pass

    return {"printer": printer_name, "pages": printed_pages, "file": src.name}
