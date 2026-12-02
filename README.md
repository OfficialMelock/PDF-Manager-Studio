# PDF Manager Studio

**Publisher:** OfficialMelock · **Version:** `2.1.0` · **License:** GNU AGPL-3.0  
**Website:** [officialmelock.github.io](https://officialmelock.github.io) · **Support:** [ko-fi.com/officialmelock](https://ko-fi.com/officialmelock)

All-in-one, 100% offline Windows 11 PDF Studio (**English & German UI** with automatic OS language detection) — zero subscriptions, zero cloud uploads, zero telemetry.


## Demo & Screenshots

![PDF Manager Studio Walkthrough](docs/media/demo.gif)

| PDF Viewer & Inline Editor | Security & Permanent Redaction |
| :---: | :---: |
| ![Viewer & Editor](docs/media/01-viewer-editor.png) | ![Security & Redaction](docs/media/02-security-tools.png) |

## Features
- **Viewer & Editor:** Fast rendering, inline editing, annotations, and saved signatures
- **Merge, Split & Pages:** Reorder, rotate, extract, and combine PDFs
- **Convert & Export:** Convert Office documents & images (including HEIF) to/from PDF
- **Smart Compression:** Shrink large PDFs locally
- **Windows 11 Native OCR & Scanner:** Offline OCR text recognition and direct scanner capture
- **Security, Redaction, Compare & Metadata:** Encrypt/decrypt PDFs, redact sensitive text, compare versions, and clean metadata
- **Portable & Setup Editions:** Run directly from USB or install via the Windows Setup Wizard

## Build from Source (Windows)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install pywebview pymupdf pillow pillow-heif numpy python-docx openpyxl python-pptx pyinstaller
python build_exe.py
```

## License & Third-Party Notices
Licensed under **GNU AGPL-3.0** — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Support
If this tool saves you time or an expensive PDF subscription, voluntary support is always appreciated: [ko-fi.com/officialmelock](https://ko-fi.com/officialmelock)
