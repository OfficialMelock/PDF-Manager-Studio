"""
PDF Manager Studio 2.0 — Standalone Windows Setup Wizard
© 2026 OfficialMelock · Alle Rechte vorbehalten

Installs the fast unpacked (--onedir) PDF Manager Studio application per-user
(no administrator privileges required), creates Desktop & Start Menu shortcuts,
registers Windows Add/Remove Programs uninstaller and optional .pdf association.

Supports silent automation for testing / enterprise deployment:
  PDF_Manager_Studio_2.0_Setup.exe --silent [--dir "C:\\Path"] [--no-shortcuts] [--no-assoc] [--no-launch]
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import threading
import winreg
import zipfile
from pathlib import Path
from typing import Callable

APP_NAME = "PDF Manager Studio"
APP_VERSION = "2.0.0"
APP_PUBLISHER = "OfficialMelock"
APP_COPYRIGHT = "© 2026 OfficialMelock · Alle Rechte vorbehalten"
UNINSTALL_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\PDFManagerStudio"
PROG_ID = "PDFManagerStudio.PDF"
APP_KEY_NAME = "PDFManagerStudio"
PAYLOAD_NAME = "app_payload.zip"

CREATE_NO_WINDOW = 0x08000000


def _resource_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _default_install_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "Programs" / APP_NAME
    return Path.home() / "AppData" / "Local" / "Programs" / APP_NAME


def _desktop_dir() -> Path:
    """Resolve the real Windows Desktop path (even if redirected to OneDrive)."""
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return Path.home() / "Desktop"


def _start_menu_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / APP_NAME


def _ps_escape(val: str) -> str:
    return val.replace("'", "''")


def _create_shortcut(lnk_path: Path, target_exe: Path, icon_path: Path, description: str) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{_ps_escape(str(lnk_path))}'); "
        f"$sc.TargetPath = '{_ps_escape(str(target_exe))}'; "
        f"$sc.WorkingDirectory = '{_ps_escape(str(target_exe.parent))}'; "
        f"$sc.IconLocation = '{_ps_escape(str(icon_path))},0'; "
        f"$sc.Description = '{_ps_escape(description)}'; "
        "$sc.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        check=True,
        creationflags=CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _notify_shell_assoc_changed() -> None:
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _register_pdf_association(exe_path: Path) -> None:
    """Register HKCU ProgID, OpenWithProgids & Default Apps entry pointing to installed EXE."""
    exe_str = str(exe_path)
    icon_str = f'"{exe_str}",0'
    open_cmd = f'"{exe_str}" "%1"'

    def _set(path: str, name: str, value: str) -> None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)

    _set(rf"Software\Classes\{PROG_ID}", "", "PDF-Dokument (PDF Manager Studio)")
    _set(rf"Software\Classes\{PROG_ID}", "FriendlyTypeName", "PDF-Dokument (PDF Manager Studio)")
    _set(rf"Software\Classes\{PROG_ID}\DefaultIcon", "", icon_str)
    _set(rf"Software\Classes\{PROG_ID}\shell\open", "", "Mit PDF Manager Studio öffnen")
    _set(rf"Software\Classes\{PROG_ID}\shell\open\command", "", open_cmd)

    _set(r"Software\Classes\.pdf\OpenWithProgids", PROG_ID, "")

    exe_name = exe_path.name
    _set(rf"Software\Classes\Applications\{exe_name}", "FriendlyAppName", APP_NAME)
    _set(rf"Software\Classes\Applications\{exe_name}\DefaultIcon", "", icon_str)
    _set(rf"Software\Classes\Applications\{exe_name}\SupportedTypes", ".pdf", "")
    _set(rf"Software\Classes\Applications\{exe_name}\shell\open\command", "", open_cmd)

    cap_path = rf"Software\Clients\{APP_KEY_NAME}\Capabilities"
    _set(cap_path, "ApplicationName", APP_NAME)
    _set(
        cap_path,
        "ApplicationDescription",
        f"Schneller PDF-Viewer, interaktiver Editor, OCR & Konverter ({APP_COPYRIGHT})",
    )
    _set(rf"{cap_path}\FileAssociations", ".pdf", PROG_ID)
    _set(r"Software\RegisteredApplications", APP_KEY_NAME, cap_path)

    _notify_shell_assoc_changed()


def _write_uninstaller(install_dir: Path, desktop_lnk: Path, start_menu_dir: Path) -> Path:
    """Write a clean PowerShell uninstaller script inside the installation folder."""
    ps_path = install_dir / "Uninstall.ps1"
    script = f"""param([switch]$Silent)
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms

if (-not $Silent) {{
    $ans = [System.Windows.Forms.MessageBox]::Show(
        "Möchtest du {APP_NAME} wirklich von diesem Computer deinstallieren?",
        "{APP_NAME} — Deinstallation",
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Question
    )
    if ($ans -ne [System.Windows.Forms.DialogResult]::Yes) {{
        exit 0
    }}
}}

# Stop running app if open from this install directory
$targetExe = '{_ps_escape(str(install_dir / "PDF_Manager.exe"))}'
Get-Process -Name 'PDF_Manager' -ErrorAction SilentlyContinue | Where-Object {{
    $_.Path -eq $targetExe
}} | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 350

# Remove Desktop & Start Menu shortcuts
Remove-Item -LiteralPath '{_ps_escape(str(desktop_lnk))}' -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath '{_ps_escape(str(start_menu_dir))}' -Recurse -Force -ErrorAction SilentlyContinue

# Remove HKCU Windows Uninstall & PDF Association registry keys
Remove-Item -Path 'HKCU:\\{UNINSTALL_REG_KEY}' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path 'HKCU:\\Software\\Classes\\{PROG_ID}' -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path 'HKCU:\\Software\\Clients\\{APP_KEY_NAME}' -Recurse -Force -ErrorAction SilentlyContinue
Remove-ItemProperty -Path 'HKCU:\\Software\\RegisteredApplications' -Name '{APP_KEY_NAME}' -ErrorAction SilentlyContinue
Remove-ItemProperty -Path 'HKCU:\\Software\\Classes\\.pdf\\OpenWithProgids' -Name '{PROG_ID}' -ErrorAction SilentlyContinue

# Remove install directory cleanly after PowerShell exits
$dirEsc = '{_ps_escape(str(install_dir))}'
Start-Process -FilePath 'cmd.exe' -WindowStyle Hidden -ArgumentList "/c ping 127.0.0.1 -n 2 >nul & rmdir /s /q `"$dirEsc`""

if (-not $Silent) {{
    [System.Windows.Forms.MessageBox]::Show(
        "{APP_NAME} wurde erfolgreich deinstalliert.",
        "{APP_NAME}",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Information
    ) | Out-Null
}}
"""
    ps_path.write_text(script, encoding="utf-8-sig")
    return ps_path


def _register_uninstall_entry(install_dir: Path, exe_path: Path, uninstaller_ps: Path, total_bytes: int) -> None:
    uninstall_cmd = (
        f'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden '
        f'-File "{uninstaller_ps}"'
    )
    quiet_cmd = f"{uninstall_cmd} -Silent"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, APP_PUBLISHER)
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, f'"{exe_path}",0')
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, uninstall_cmd)
        winreg.SetValueEx(k, "QuietUninstallString", 0, winreg.REG_SZ, quiet_cmd)
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, max(1, int(total_bytes // 1024)))
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def _stop_running_target(target_exe: Path) -> None:
    if not target_exe.exists():
        return
    ps = (
        f"$p = '{_ps_escape(str(target_exe))}'; "
        "Get-Process -Name 'PDF_Manager' -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Path -eq $p } | Stop-Process -Force -ErrorAction SilentlyContinue"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
        )
    except Exception:
        pass


def perform_install(
    install_dir: Path,
    create_desktop_shortcut: bool = True,
    create_start_menu: bool = True,
    register_pdf_assoc: bool = True,
    register_uninstaller: bool = True,
    progress_cb: Callable[[float, str], None] | None = None,
) -> Path:
    """Extract the embedded fast --onedir bundle and configure Windows integration."""
    def _emit(pct: float, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    payload_zip = _resource_root() / PAYLOAD_NAME
    if not payload_zip.exists():
        raise FileNotFoundError(f"Installationspaket unvollständig ({PAYLOAD_NAME} fehlt).")

    install_dir = Path(install_dir).resolve()
    exe_path = install_dir / "PDF_Manager.exe"

    _emit(0.04, "Prüfe Zielordner & laufende Instanzen…")
    _stop_running_target(exe_path)
    install_dir.mkdir(parents=True, exist_ok=True)

    # Remove stale _internal folder on upgrade so no orphaned DLLs remain
    old_internal = install_dir / "_internal"
    if old_internal.exists():
        _emit(0.08, "Aktualisiere bestehende Installation…")
        shutil.rmtree(old_internal, ignore_errors=True)

    total_bytes = 0
    with zipfile.ZipFile(payload_zip, "r") as zf:
        members = zf.infolist()
        total_files = max(len(members), 1)
        for idx, info in enumerate(members, start=1):
            # Guard against zip-slip path traversal
            rel = Path(info.filename)
            if rel.is_absolute() or ".." in rel.parts:
                continue
            dest = (install_dir / rel).resolve()
            if not str(dest).lower().startswith(str(install_dir).lower()):
                continue
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(dest, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, length=262144)
                total_bytes += info.file_size
            if idx == total_files or idx % 10 == 0:
                pct = 0.10 + 0.72 * (idx / total_files)
                _emit(pct, f"Entpacke Programmdateien ({idx}/{total_files})…")

    if not exe_path.exists():
        raise FileNotFoundError(f"Entpacken fehlgeschlagen: {exe_path} nicht gefunden.")

    desktop_lnk = _desktop_dir() / f"{APP_NAME}.lnk"
    start_dir = _start_menu_dir()

    if create_desktop_shortcut:
        _emit(0.86, "Erstelle Desktop-Verknüpfung…")
        _create_shortcut(desktop_lnk, exe_path, exe_path, f"{APP_NAME} — {APP_COPYRIGHT}")

    if create_start_menu:
        _emit(0.90, "Erstelle Startmenü-Einträge…")
        _create_shortcut(start_dir / f"{APP_NAME}.lnk", exe_path, exe_path, f"{APP_NAME} — {APP_COPYRIGHT}")

    if register_uninstaller:
        _emit(0.94, "Registriere Windows-Deinstallation…")
        uninstaller_ps = _write_uninstaller(install_dir, desktop_lnk, start_dir)
        _register_uninstall_entry(install_dir, exe_path, uninstaller_ps, total_bytes)

    if register_pdf_assoc:
        _emit(0.97, "Registriere als Windows-PDF-Viewer…")
        _register_pdf_association(exe_path)

    _emit(1.0, "Installation erfolgreich abgeschlossen!")
    return exe_path


def run_gui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    # Enable crisp HiDPI scaling on Windows 10/11
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    root.title(f"{APP_NAME} {APP_VERSION} — Installation")
    root.geometry("580x470")
    root.resizable(False, False)

    BG = "#0b1020"
    CARD = "#131b2e"
    BORDER = "#24304a"
    TEXT = "#f1f5f9"
    MUTED = "#94a3b8"
    ACCENT = "#3b82f6"
    ACCENT_HOVER = "#2563eb"
    EMERALD = "#10b981"

    root.configure(bg=BG)

    # Window icon + dark titlebar
    res_root = _resource_root()
    ico_path = res_root / "assets" / "icon.ico"
    if ico_path.exists():
        try:
            root.iconbitmap(default=str(ico_path))
        except Exception:
            pass

    root.update_idletasks()
    # Center on screen
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"580x470+{(sw - 580) // 2}+{(sh - 470) // 2}")

    # Apply Windows 11 dark titlebar
    try:
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "Blue.Horizontal.TProgressbar",
        troughcolor="#1e293b",
        background=ACCENT,
        bordercolor="#1e293b",
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        thickness=12,
    )

    # Header
    header = tk.Frame(root, bg=BG, padx=26, pady=20)
    header.pack(fill="x")

    logo_img = None
    png_path = res_root / "assets" / "icon.png"
    if png_path.exists():
        try:
            raw_img = tk.PhotoImage(file=str(png_path))
            factor = max(1, raw_img.width() // 56)
            logo_img = raw_img.subsample(factor, factor)
            lbl_logo = tk.Label(header, image=logo_img, bg=BG, bd=0)
            lbl_logo.image = logo_img
            lbl_logo.pack(side="left", padx=(0, 14))
        except Exception:
            pass

    title_box = tk.Frame(header, bg=BG)
    title_box.pack(side="left", fill="x", expand=True)
    tk.Label(
        title_box,
        text=f"{APP_NAME} {APP_VERSION}",
        font=("Segoe UI", 16, "bold"),
        fg=TEXT,
        bg=BG,
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        title_box,
        text="Blitzschneller PDF-Viewer, Editor, OCR-Scanner & Konverter",
        font=("Segoe UI", 9.5),
        fg=MUTED,
        bg=BG,
        anchor="w",
    ).pack(fill="x", pady=(2, 0))

    # Main content card
    card = tk.Frame(root, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=22, pady=18)
    card.pack(fill="both", expand=True, padx=26, pady=(0, 14))

    dir_var = tk.StringVar(value=str(_default_install_dir()))
    var_desktop = tk.BooleanVar(value=True)
    var_startmenu = tk.BooleanVar(value=True)
    var_assoc = tk.BooleanVar(value=True)
    var_launch = tk.BooleanVar(value=True)
    installed_exe: list[Path | None] = [None]

    # --- Setup Options View ---
    setup_frame = tk.Frame(card, bg=CARD)
    setup_frame.pack(fill="both", expand=True)

    tk.Label(
        setup_frame,
        text="Installationsordner (keine Admin-Rechte erforderlich):",
        font=("Segoe UI", 9.5, "bold"),
        fg=TEXT,
        bg=CARD,
        anchor="w",
    ).pack(fill="x", pady=(0, 6))

    dir_row = tk.Frame(setup_frame, bg=CARD)
    dir_row.pack(fill="x", pady=(0, 14))

    entry = tk.Entry(
        dir_row,
        textvariable=dir_var,
        font=("Segoe UI", 9.5),
        bg="#0b1020",
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        highlightbackground=BORDER,
        highlightthickness=1,
    )
    entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

    def _browse() -> None:
        chosen = filedialog.askdirectory(initialdir=dir_var.get(), title="Installationsordner wählen")
        if chosen:
            p = Path(chosen)
            if p.name.lower() != APP_NAME.lower():
                p = p / APP_NAME
            dir_var.set(str(p))

    tk.Button(
        dir_row,
        text="Ändern…",
        command=_browse,
        font=("Segoe UI", 9),
        bg="#1e293b",
        fg=TEXT,
        activebackground="#334155",
        activeforeground=TEXT,
        relief="flat",
        padx=12,
        pady=5,
        cursor="hand2",
    ).pack(side="right")

    tk.Label(
        setup_frame,
        text="Optionen:",
        font=("Segoe UI", 9.5, "bold"),
        fg=TEXT,
        bg=CARD,
        anchor="w",
    ).pack(fill="x", pady=(2, 6))

    def _chk(text: str, var: tk.BooleanVar) -> None:
        cb = tk.Checkbutton(
            setup_frame,
            text=text,
            variable=var,
            font=("Segoe UI", 9.5),
            fg=TEXT,
            bg=CARD,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor="#0b1020",
            anchor="w",
            cursor="hand2",
        )
        cb.pack(fill="x", pady=3)

    _chk("Desktop-Verknüpfung erstellen", var_desktop)
    _chk("Startmenü-Verknüpfung erstellen", var_startmenu)
    _chk("Als Windows-PDF-Viewer registrieren („Öffnen mit“ & Standard-App)", var_assoc)
    _chk("PDF Manager Studio nach der Installation starten", var_launch)

    tk.Label(
        setup_frame,
        text="Hinweis: Entpackte Installation startet deutlich schneller als eine Einzeldatei-EXE.",
        font=("Segoe UI", 8.5),
        fg=MUTED,
        bg=CARD,
        anchor="w",
    ).pack(fill="x", pady=(12, 0))

    # --- Progress View ---
    prog_frame = tk.Frame(card, bg=CARD)
    prog_title = tk.Label(
        prog_frame,
        text="Installiere PDF Manager Studio…",
        font=("Segoe UI", 12, "bold"),
        fg=TEXT,
        bg=CARD,
        anchor="w",
    )
    prog_title.pack(fill="x", pady=(26, 8))

    prog_status = tk.Label(
        prog_frame,
        text="Vorbereitung…",
        font=("Segoe UI", 9.5),
        fg=MUTED,
        bg=CARD,
        anchor="w",
    )
    prog_status.pack(fill="x", pady=(0, 14))

    prog_bar = ttk.Progressbar(prog_frame, style="Blue.Horizontal.TProgressbar", mode="determinate", maximum=100)
    prog_bar.pack(fill="x", pady=(0, 14))

    prog_detail = tk.Label(
        prog_frame,
        text="",
        font=("Segoe UI", 9),
        fg=MUTED,
        bg=CARD,
        anchor="w",
        wraplength=480,
        justify="left",
    )
    prog_detail.pack(fill="x")

    # Footer
    footer = tk.Frame(root, bg=BG, padx=26, pady=(0, 18))
    footer.pack(fill="x")

    tk.Label(footer, text=APP_COPYRIGHT, font=("Segoe UI", 8.5), fg=MUTED, bg=BG).pack(side="left")

    btn_primary = tk.Button(
        footer,
        text="Jetzt installieren",
        font=("Segoe UI", 10, "bold"),
        bg=ACCENT,
        fg="#ffffff",
        activebackground=ACCENT_HOVER,
        activeforeground="#ffffff",
        relief="flat",
        padx=20,
        pady=7,
        cursor="hand2",
    )
    btn_primary.pack(side="right")

    btn_cancel = tk.Button(
        footer,
        text="Abbrechen",
        command=root.destroy,
        font=("Segoe UI", 9.5),
        bg="#1e293b",
        fg=TEXT,
        activebackground="#334155",
        activeforeground=TEXT,
        relief="flat",
        padx=14,
        pady=7,
        cursor="hand2",
    )
    btn_cancel.pack(side="right", padx=(0, 10))

    def _finish_and_close() -> None:
        exe = installed_exe[0]
        if exe and exe.exists() and var_launch.get():
            try:
                subprocess.Popen([str(exe)], cwd=str(exe.parent))
            except Exception:
                pass
        root.destroy()

    def _start_install() -> None:
        target = Path(dir_var.get().strip())
        if not str(target):
            messagebox.showerror(APP_NAME, "Bitte wähle einen gültigen Installationsordner.")
            return

        setup_frame.pack_forget()
        prog_frame.pack(fill="both", expand=True)
        btn_primary.config(state="disabled", text="Installiere…")
        btn_cancel.config(state="disabled")

        def _on_progress(pct: float, msg: str) -> None:
            def _ui() -> None:
                prog_bar["value"] = max(0.0, min(100.0, pct * 100.0))
                prog_status.config(text=msg)
            root.after(0, _ui)

        def _worker() -> None:
            try:
                exe = perform_install(
                    install_dir=target,
                    create_desktop_shortcut=var_desktop.get(),
                    create_start_menu=var_startmenu.get(),
                    register_pdf_assoc=var_assoc.get(),
                    register_uninstaller=True,
                    progress_cb=_on_progress,
                )
                installed_exe[0] = exe

                def _done() -> None:
                    prog_bar["value"] = 100
                    prog_title.config(text="✓ Installation erfolgreich abgeschlossen!", fg=EMERALD)
                    prog_status.config(text=f"Installiert in: {target}")
                    prog_detail.config(
                        text=(
                            "PDF Manager Studio startet ab sofort blitzschnell ohne Entpack-Verzögerung.\n"
                            "Über Windows „Apps & Features“ kannst du das Programm jederzeit sauber deinstallieren."
                        )
                    )
                    btn_cancel.pack_forget()
                    btn_primary.config(
                        state="normal",
                        text="Fertigstellen",
                        bg=EMERALD,
                        activebackground="#059669",
                        command=_finish_and_close,
                    )
                root.after(0, _done)
            except Exception as exc:
                def _fail() -> None:
                    prog_title.config(text="Installation fehlgeschlagen", fg="#f43f5e")
                    prog_status.config(text=str(exc))
                    btn_cancel.config(state="normal", text="Schließen")
                    btn_primary.config(state="normal", text="Erneut versuchen", command=_start_install)
                root.after(0, _fail)

        threading.Thread(target=_worker, daemon=True).start()

    btn_primary.config(command=_start_install)
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} {APP_VERSION} Setup")
    parser.add_argument("--silent", action="store_true", help="Install without GUI")
    parser.add_argument("--dir", type=str, default="", help="Custom installation directory")
    parser.add_argument("--no-shortcuts", action="store_true", help="Skip Desktop & Start Menu shortcuts")
    parser.add_argument("--no-assoc", action="store_true", help="Skip Windows PDF Viewer registration")
    parser.add_argument("--no-uninstaller", action="store_true", help="Skip Add/Remove Programs registry entry")
    parser.add_argument("--no-launch", action="store_true", help="Do not launch app after silent install")
    args = parser.parse_args()

    if args.silent:
        target = Path(args.dir) if args.dir else _default_install_dir()
        exe = perform_install(
            install_dir=target,
            create_desktop_shortcut=not args.no_shortcuts,
            create_start_menu=not args.no_shortcuts,
            register_pdf_assoc=not args.no_assoc,
            register_uninstaller=not args.no_uninstaller,
            progress_cb=lambda pct, msg: print(f"[{int(pct * 100):3d}%] {msg}"),
        )
        if not args.no_launch:
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        return 0

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
