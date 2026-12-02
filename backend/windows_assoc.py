"""Official, sanctioned Windows 10/11 PDF file-type registration (HKCU — zero admin required).

Registers PDF Manager Studio cleanly under HKCU\\Software\\Classes and
HKCU\\Software\\RegisteredApplications, checks current default PDF handler,
and opens the official Windows Default Apps Settings screen so the user can
confirm PDF Manager Studio as their default PDF viewer with one click.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import winreg
from pathlib import Path
from typing import Any


PROG_ID = "PDFManagerStudio.PDF"
APP_REG_NAME = "PDFManagerStudio"
CAPABILITIES_SUBKEY = r"Software\OfficialMelock\PDFManagerStudio\Capabilities"


def get_launch_command_and_icon() -> tuple[str, str]:
    """Return the shell open command and icon path for the currently running app."""
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        return f'"{exe}" "%1"', f'"{exe}",0'
    # Development mode fallback: point to built PDF_Manager.exe if it exists, else pythonw + app.py
    root = Path(__file__).resolve().parent.parent
    built_exe = root / "PDF_Manager.exe"
    if built_exe.exists():
        exe = str(built_exe.resolve())
        return f'"{exe}" "%1"', f'"{exe}",0'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    runner = str(pyw if pyw.exists() else sys.executable)
    app_py = str((root / "app.py").resolve())
    icon = str((root / "assets" / "icon.ico").resolve())
    return f'"{runner}" "{app_py}" "%1"', f'"{icon}"'


def _notify_shell_assoc_changed() -> None:
    try:
        # SHCNE_ASSOCCHANGED = 0x08000000, SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def get_default_pdf_status() -> dict[str, Any]:
    """Check whether PDF Manager Studio is registered and currently Windows' default .pdf viewer."""
    current_prog_id = ""
    # Windows 11 24H2+ uses UserChoiceLatest\ProgId; fall back to legacy UserChoice
    for subkey in (
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoiceLatest\ProgId",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice",
    ):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as k:
                val, _ = winreg.QueryValueEx(k, "ProgId")
                if val:
                    current_prog_id = str(val)
                    break
        except Exception:
            continue

    registered = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}"):
            registered = True
    except Exception:
        registered = False

    friendly_current = current_prog_id or "Nicht festgelegt"
    low = current_prog_id.lower()
    if current_prog_id == PROG_ID:
        friendly_current = "PDF Manager Studio"
    elif "msedge" in low:
        friendly_current = "Microsoft Edge"
    elif "chrome" in low:
        friendly_current = "Google Chrome"
    elif "acrobat" in low or "acroexch" in low:
        friendly_current = "Adobe Acrobat"
    elif "firefox" in low:
        friendly_current = "Mozilla Firefox"
    elif "foxit" in low:
        friendly_current = "Foxit PDF"
    elif "sumatra" in low:
        friendly_current = "SumatraPDF"

    return {
        "is_default": current_prog_id == PROG_ID,
        "is_registered": registered,
        "current_prog_id": current_prog_id,
        "current_name": friendly_current,
    }


def register_as_pdf_viewer(open_windows_settings: bool = True) -> dict[str, Any]:
    """
    Register PDF Manager Studio under HKCU as an official Windows PDF application
    and open Windows Default Apps settings directly to PDF Manager Studio.
    """
    open_cmd, icon_ref = get_launch_command_and_icon()

    # 1. ProgID definition
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "PDF-Dokument (PDF Manager Studio)")
        winreg.SetValueEx(k, "FriendlyTypeName", 0, winreg.REG_SZ, "PDF-Dokument (PDF Manager Studio)")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\DefaultIcon") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, icon_ref)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\shell\open") as k:
        winreg.SetValueEx(k, "FriendlyAppName", 0, winreg.REG_SZ, "PDF Manager Studio")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROG_ID}\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, open_cmd)

    # 2. Associate .pdf OpenWithProgids so Windows lists PDF Manager Studio in "Öffnen mit" & Standard-Apps
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.pdf\OpenWithProgids") as k:
        winreg.SetValueEx(k, PROG_ID, 0, winreg.REG_NONE, b"")

    # 3. Applications\PDF_Manager.exe registration
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\PDF_Manager.exe") as k:
        winreg.SetValueEx(k, "FriendlyAppName", 0, winreg.REG_SZ, "PDF Manager Studio")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\PDF_Manager.exe\DefaultIcon") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, icon_ref)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\PDF_Manager.exe\SupportedTypes") as k:
        winreg.SetValueEx(k, ".pdf", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\PDF_Manager.exe\shell\open\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, open_cmd)

    # 4. RegisteredApplications + Capabilities (required for Windows 11 Default Apps direct page!)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CAPABILITIES_SUBKEY) as k:
        winreg.SetValueEx(k, "ApplicationName", 0, winreg.REG_SZ, "PDF Manager Studio")
        winreg.SetValueEx(k, "ApplicationDescription", 0, winreg.REG_SZ, "Moderner PDF-Viewer, Editor & Manager von OfficialMelock")
        winreg.SetValueEx(k, "ApplicationIcon", 0, winreg.REG_SZ, icon_ref)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{CAPABILITIES_SUBKEY}\FileAssociations") as k:
        winreg.SetValueEx(k, ".pdf", 0, winreg.REG_SZ, PROG_ID)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\RegisteredApplications") as k:
        winreg.SetValueEx(k, APP_REG_NAME, 0, winreg.REG_SZ, CAPABILITIES_SUBKEY)

    _notify_shell_assoc_changed()

    opened_settings = False
    if open_windows_settings:
        try:
            # Windows 11 opens straight to the PDF Manager Studio Default Apps page!
            os.startfile(f"ms-settings:defaultapps?registeredAppUser={APP_REG_NAME}")  # type: ignore[attr-defined]
            opened_settings = True
        except Exception:
            try:
                subprocess.Popen(
                    ["cmd", "/c", "start", "", "ms-settings:defaultapps"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                opened_settings = True
            except Exception:
                pass

    status = get_default_pdf_status()
    status["registered_now"] = True
    status["opened_settings"] = opened_settings
    return status
