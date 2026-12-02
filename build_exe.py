"""Build PDF Manager Studio 2.0:
  1. Fast unpacked (--onedir) bundle
  2. Release/PDF_Manager_Studio_2.0_Portable.zip (USB-ready with portable.flag)
  3. Release/PDF_Manager_Studio_2.0_Setup.exe (Windows Setup Wizard installing --onedir)
  4. Release/PDF_Manager_Portable_Einzeldatei.exe + root PDF_Manager.exe (--onefile)

© 2026 OfficialMelock · Alle Rechte vorbehalten
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "icon.ico"
PNG_ICON_PATH = ASSETS_DIR / "icon.png"
RELEASE_DIR = ROOT / "Release"
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"


def write_version_file(
    out_path: Path,
    description: str = "PDF Manager Studio",
    internal_name: str = "PDF_Manager",
    original_filename: str = "PDF_Manager.exe",
) -> Path:
    """Write Windows PE VersionInfo metadata (visible in Explorer -> Properties -> Details)."""
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=(2, 1, 0, 0),
    prodvers=(2, 1, 0, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904b0',
          [
            StringStruct('CompanyName', 'OfficialMelock'),
            StringStruct('FileDescription', '{description}'),
            StringStruct('FileVersion', '2.1.0.0'),
            StringStruct('InternalName', '{internal_name}'),
            StringStruct('LegalCopyright', '© 2026 OfficialMelock. All rights reserved.'),
            StringStruct('OriginalFilename', '{original_filename}'),
            StringStruct('ProductName', 'PDF Manager Studio'),
            StringStruct('ProductVersion', '2.1.0.0')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [0x0409, 1200])])
  ]
)
"""
    out_path.write_text(content, encoding="utf-8")
    return out_path


def _common_app_pyinstaller_args(ver_file: Path, mode_flag: str) -> list[str]:
    return [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        mode_flag,
        "--windowed",
        "--name",
        "PDF_Manager",
        "--icon",
        str(ICON_PATH),
        "--version-file",
        str(ver_file),
        "--add-data",
        f"{ROOT / 'ui'};ui",
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--collect-submodules",
        "backend",
        "--collect-all",
        "webview",
        "--collect-all",
        "pillow_heif",
        "--collect-all",
        "winrt",
        "--collect-all",
        "zeroconf",
        "--collect-submodules",
        "pythonnet",
        "--collect-submodules",
        "clr_loader",
        "--hidden-import",
        "pymupdf",
        "--hidden-import",
        "fitz",
        "--hidden-import",
        "PIL",
        "--hidden-import",
        "PIL.Image",
        "--hidden-import",
        "PIL.ImageOps",
        "--hidden-import",
        "PIL.ImageDraw",
        "--hidden-import",
        "PIL.ImageEnhance",
        "--hidden-import",
        "numpy",
        "--hidden-import",
        "docx",
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "pptx",
        "--hidden-import",
        "markdown_it",
        "--hidden-import",
        "win32com.client",
        "--hidden-import",
        "win32print",
        "--hidden-import",
        "win32ui",
        "--hidden-import",
        "win32con",
        "--hidden-import",
        "pythoncom",
        "--hidden-import",
        "pywintypes",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "unittest",
        "--exclude-module",
        "pydoc",
        "--exclude-module",
        "test",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "scipy",
        str(ROOT / "app.py"),
    ]


def build_onedir() -> Path:
    """Build the fast unpacked (--onedir) application bundle."""
    ver_file = write_version_file(BUILD_DIR / "app_version_info.txt")
    cmd = _common_app_pyinstaller_args(ver_file, "--onedir")
    print("=== [1/4] Baue schnelles --onedir Paket ===")
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    out_dir = DIST_DIR / "PDF_Manager"
    if not (out_dir / "PDF_Manager.exe").exists():
        raise FileNotFoundError(f"onedir Build fehlgeschlagen: {out_dir}")
    return out_dir


def build_portable_zip(onedir_path: Path) -> Path:
    """Create Release/PDF_Manager_Studio_2.1_Portable.zip with portable.flag & bilingual README."""
    print("=== [2/4] Erstelle Portable-ZIP (USB-fähig & blitzschnell) ===")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    zip_out = RELEASE_DIR / "PDF_Manager_Studio_2.1_Portable.zip"
    top_folder = "PDF_Manager_Studio_2.1_Portable"

    readme_text = (
        "PDF Manager Studio 2.1 — Portable Edition (DE / EN)\n"
        "© 2026 OfficialMelock · Open Source (GNU AGPL-3.0)\n"
        "============================================================\n\n"
        "ENGLISH:\n"
        "1. Extract this folder anywhere on your PC or USB stick.\n"
        "2. Double-click PDF_Manager.exe to launch (no installation or admin rights needed).\n"
        "3. Automatically starts in English or German based on your Windows language (switch DE | EN anytime).\n\n"
        "DEUTSCH:\n"
        "1. Entpacke diesen Ordner einmalig auf deinen PC oder USB-Stick.\n"
        "2. Starte PDF_Manager.exe per Doppelklick (keine Installation & keine Admin-Rechte nötig).\n"
        "3. Dank 'portable.flag' werden Einstellungen, Verlauf und Signaturen direkt im Unterordner 'Daten' gespeichert.\n"
    )

    with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(onedir_path.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(onedir_path)
                zf.write(file_path, arcname=f"{top_folder}/{rel.as_posix()}")
        zf.writestr(f"{top_folder}/portable.flag", "Portable mode active — settings stored in ./Daten\n")
        zf.writestr(f"{top_folder}/README.txt", readme_text)

    print(f"[OK] Portable ZIP erstellt: {zip_out} ({zip_out.stat().st_size / (1024 * 1024):.1f} MB)")
    return zip_out


def build_windows_installer(onedir_path: Path) -> Path:
    """Create Release/PDF_Manager_Studio_2.1_Setup.exe with LZMA-compressed app payload."""
    print("=== [3/4] Erstelle Windows-Installationsdatei (Setup.exe) ===")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    payload_zip = BUILD_DIR / "app_payload.zip"
    print("  -> Komprimiere App-Paket mit LZMA für kompaktes Setup...")
    with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_LZMA, compresslevel=6) as zf:
        for file_path in sorted(onedir_path.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(onedir_path)
                zf.write(file_path, arcname=rel.as_posix())
    print(f"  -> Payload gepackt: {payload_zip.stat().st_size / (1024 * 1024):.1f} MB")

    ver_file = write_version_file(
        BUILD_DIR / "installer_version_info.txt",
        description="PDF Manager Studio 2.1 Setup",
        internal_name="PDF_Manager_Setup",
        original_filename="PDF_Manager_Studio_2.1_Setup.exe",
    )

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "PDF_Manager_Studio_2.1_Setup",
        "--icon",
        str(ICON_PATH),
        "--version-file",
        str(ver_file),
        "--add-data",
        f"{payload_zip};.",
        "--add-data",
        f"{ICON_PATH};assets",
        "--add-data",
        f"{PNG_ICON_PATH};assets",
        "--exclude-module",
        "pymupdf",
        "--exclude-module",
        "fitz",
        "--exclude-module",
        "numpy",
        "--exclude-module",
        "PIL",
        "--exclude-module",
        "webview",
        "--exclude-module",
        "winrt",
        "--exclude-module",
        "zeroconf",
        "--exclude-module",
        "docx",
        "--exclude-module",
        "openpyxl",
        "--exclude-module",
        "pptx",
        str(ROOT / "installer_gui.py"),
    ]
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    built_setup = DIST_DIR / "PDF_Manager_Studio_2.1_Setup.exe"
    if not built_setup.exists():
        raise FileNotFoundError(f"Setup Build fehlgeschlagen: {built_setup}")

    final_setup = RELEASE_DIR / "PDF_Manager_Studio_2.1_Setup.exe"
    shutil.copy2(built_setup, final_setup)
    print(f"[OK] Windows Setup erstellt: {final_setup} ({final_setup.stat().st_size / (1024 * 1024):.1f} MB)")
    return final_setup


def build_onefile() -> Path:
    """Build standalone single-file PDF_Manager.exe (project root + Release folder)."""
    print("=== [4/4] Baue Einzeldatei-EXE (--onefile) ===")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    ver_file = write_version_file(BUILD_DIR / "app_version_info.txt")
    cmd = _common_app_pyinstaller_args(ver_file, "--onefile")
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    built_exe = DIST_DIR / "PDF_Manager.exe"
    if not built_exe.exists():
        raise FileNotFoundError(f"onefile Build fehlgeschlagen: {built_exe}")

    root_exe = ROOT / "PDF_Manager.exe"
    release_exe = RELEASE_DIR / "PDF_Manager_Portable_Einzeldatei.exe"
    shutil.copy2(built_exe, root_exe)
    shutil.copy2(built_exe, release_exe)
    print(f"[OK] Einzeldatei-EXE: {root_exe} & {release_exe} ({root_exe.stat().st_size / (1024 * 1024):.1f} MB)")
    return root_exe


def cleanup_temp() -> None:
    for p in (BUILD_DIR, DIST_DIR, ROOT / "PDF_Manager.spec", ROOT / "PDF_Manager_Studio_2.1_Setup.spec", ROOT / "version_info.txt"):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass


def main() -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    args = set(sys.argv[1:])

    if "--onefile-only" in args:
        build_onefile()
        if "--keep-temp" not in args:
            cleanup_temp()
        return

    onedir_path = build_onedir()
    build_portable_zip(onedir_path)
    build_windows_installer(onedir_path)
    build_onefile()

    if "--keep-temp" not in args:
        cleanup_temp()
    print("\n=== ALLE RELEASE-PAKETE ERFOLGREICH ERSTELLT ===")


if __name__ == "__main__":
    main()
