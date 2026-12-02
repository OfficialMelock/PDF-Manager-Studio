/* ==========================================================================
   PDF Manager Studio 2.1 — Complete Bilingual i18n Engine (DE <-> EN)
   - Auto-detects Windows / browser locale on first launch (DE for de-*, EN else)
   - Instant lossless live switching (DE <-> EN) across static & dynamic UI
   - Translates text nodes, tooltips, placeholders, aria-labels & confirm dialogs
   ========================================================================== */

(() => {
  "use strict";

  const STORAGE_KEY = "pdf_manager_studio_lang";

  // Exact normalized German -> English dictionary (covers 100% of HTML & JS UI)
  const DE_TO_EN = {
    // Drop overlay & brand
    "Dateien hier ablegen": "Drop files here",
    "Dateien ablegen": "Drop files",
    "Loslassen, um sie direkt zu importieren": "Release to import directly",
    "Loslassen, um die Datei(en) direkt in dieses Tool zu laden": "Release to load file(s) directly into this tool",
    "PDF-Werkzeuge": "PDF Tools",

    // Sidebar nav groups & tabs
    "Lesen & Bearbeiten": "Read & Edit",
    "PDF-Viewer & Editor": "PDF Viewer & Editor",
    "Erstellen & Ordnen": "Create & Organize",
    "Konvertieren": "Convert",
    "Zusammenführen": "Merge",
    "Seiten-Studio": "Page Studio",
    "Scanner & Drucker": "Scanner & Printer",
    "Optimieren & Export": "Optimize & Export",
    "Komprimieren": "Compress",
    "PDF → Bilder & Text": "PDF → Images & Text",
    "OCR-Texterkennung": "OCR Text Recognition",
    "Bearbeiten & Schützen": "Sign & Protect",
    "Signieren & Stempel": "Sign & Watermark",
    "Schutz & Schwärzen": "Protect & Redact",
    "Analysieren": "Analyze",
    "PDF-Vergleich": "Compare PDFs",
    "Metadaten": "Metadata",

    // Sidebar footer & topbar
    "Ausgabeordner": "Output Folder",
    "Ausgabeordner ändern": "Change output folder",
    "Ausgabeordner im Explorer öffnen": "Open output folder in Explorer",
    "☕ Unterstützen (Ko-fi)": "☕ Support (Ko-fi)",
    "Freiwillig auf Ko-fi unterstützen": "Voluntarily support on Ko-fi",
    "Über PDF Manager Studio": "About PDF Manager Studio",
    "Werkzeugleiste ein-/ausblenden (Fokus-Modus)": "Toggle sidebar (Focus Mode)",
    "Verlauf": "History",
    "Zuletzt erstellte Dateien anzeigen": "Show recently created files",
    "Einstellungen (Speicherorte & Scan-Ordner)": "Settings (Folders & Scan Directory)",
    "Design wechseln (Hell / Dunkel)": "Toggle theme (Light / Dark)",
    "Sprache wechseln (Deutsch / Englisch)": "Switch language (German / English)",

    // Tab headings & subtitles (TAB_META)
    "PDFs ablenkungsfrei lesen, durchsuchen & per Klick auf „Bearbeiten“ Text, Bilder und Seiten direkt ändern":
      "Read and search PDFs distraction-free — click \"Edit\" anytime to modify text, images, and pages directly",
    "Dateien in PDF umwandeln": "Convert Files to PDF",
    "Bilder (inkl. HEIC), Office, Markdown, HTML, CSV & Code": "Images (incl. HEIC), Office, Markdown, HTML, CSV & Code",
    "Bilder (inkl. HEIC), Office, Markdown, HTML, CSV, JSON & Code": "Images (incl. HEIC), Office, Markdown, HTML, CSV, JSON & Code",
    "PDFs sortieren & kombinieren": "Sort & Merge PDFs",
    "Per Drag & Drop anordnen, drehen, Seiten wählen & mit Lesezeichen verbinden":
      "Drag & drop to reorder, rotate, pick page ranges, and combine with bookmarks",
    "Einzelseiten visuell umsortieren, drehen, löschen, neue Seiten einfügen & PDF aufteilen":
      "Visually reorder, rotate, delete, insert new pages & split PDFs",
    "Scanner & Drucker im Netzwerk": "Network Scanner & Printer",
    "WLAN- & USB-Scanner erkennen, Dokumente scannen & gleichzeitig als PDF, OCR-PDF, Word (.docx) oder PNG speichern":
      "Discover Wi-Fi & USB scanners, scan documents, and save simultaneously as PDF, OCR-PDF, Word (.docx), or PNG",
    "PDFs intelligent komprimieren": "Smart PDF Compression",
    "Dateigröße drastisch reduzieren — Vektortext bleibt gestochen scharf":
      "Drastically reduce file size — vector text stays razor-sharp",
    "PDF → Bilder & Inhalts-Extraktor": "PDF → Images & Content Extractor",
    "Seiten als PNG/JPG/WebP rendern, Originalfotos oder Text extrahieren":
      "Render pages to PNG/JPG/WebP, extract embedded photos, or extract text",
    "Offline OCR-Texterkennung": "Offline OCR Text Recognition",
    "Macht gescannte PDFs & Fotos mit Windows 11 OCR komplett durchsuchbar":
      "Make scanned PDFs & photos fully searchable using Windows 11 OCR offline",
    "Signieren, Wasserzeichen & Seitenzahlen": "Sign, Watermark & Page Numbers",
    "Unterschrift punktgenau platzieren, Stempel & automatische Nummerierung":
      "Place signatures precisely, stamp watermarks & add automatic page numbering",
    "Schutz & Echtes Schwärzen": "Protect & True Redaction",
    "Sensible Inhalte unwiderruflich löschen oder per AES-256 schützen":
      "Permanently scrub sensitive content or encrypt documents with AES-256",
    "Visueller & Text-PDF-Vergleich": "Visual & Text PDF Diff",
    "Zwei Dokumentversionen Seite für Seite auf Unterschiede prüfen":
      "Compare two document versions page by page for visual and text changes",
    "Metadaten-Inspektor & Anonymisierung": "Metadata Inspector & Anonymizer",
    "Versteckte PDF-Eigenschaften prüfen, bearbeiten oder komplett entfernen":
      "Inspect, edit, or completely strip hidden PDF metadata & XMP properties",

    // Tool 0: Viewer & Interactive Editor
    "PDF-Datei öffnen oder hier ablegen": "Open or drop a PDF file here",
    "Lies deine PDFs im ablenkungsfreien Studio-Viewer – und wechsle jederzeit per Klick auf":
      "Read your PDFs in the distraction-free Studio Viewer — and click",
    "„Bearbeiten“": "\"Edit\"",
    ", um Text, Bilder, Markierungen, Formen, Freihand-Notizen & Seiten direkt zu ändern.":
      "anytime to edit text, images, highlights, shapes, freehand notes & pages directly.",
    "PDF öffnen": "Open PDF",
    "Als Standard-PDF-Viewer festlegen": "Set as Default PDF Viewer",
    "Öffnen": "Open",
    "Andere PDF öffnen": "Open another PDF",
    "Seiten-Miniaturen ein-/ausblenden": "Toggle page thumbnails",
    "Vorherige Seite": "Previous page",
    "Nächste Seite": "Next page",
    "Verkleinern": "Zoom out",
    "Vergrößern": "Zoom in",
    "Auf 100 % zurücksetzen": "Reset to 100%",
    "Suchen (Strg+F)…": "Search (Ctrl+F)…",
    "Vorheriger Treffer": "Previous match",
    "Nächster Treffer": "Next match",
    "Aktuelle PDF drucken": "Print current PDF",
    "Drucken": "Print",
    "Bearbeiten": "Edit",
    "Bearbeitung beenden": "Exit Edit Mode",
    "I Text kopieren": "I Select Text",
    "✎ Text ändern": "✎ Edit Text",
    "T+ Neuer Text": "T+ Add Text",
    "🖼 Bilder": "🖼 Images",
    "🖍 Marker": "🖍 Highlight",
    "▭ Form / Tipp-Ex": "▭ Shape / Whiteout",
    "✒ Stift": "✒ Pen",
    "✍ Signatur": "✍ Signature",
    "⬛ Schwärzen": "⬛ Redact",
    "Text auf der PDF markieren & kopieren (Strg+C)": "Select & copy text on the PDF (Ctrl+C)",
    "Vorhandenen Text direkt auf der PDF anklicken & ändern": "Click existing text directly on the PDF to edit it",
    "Auf die Seite klicken, um neues Textfeld einzufügen": "Click on the page to insert a new text box",
    "Vorhandene Bilder ersetzen/löschen oder neues Bild einfügen": "Replace/delete existing images or insert a new image",
    "Text farbig markieren (Textmarker)": "Highlight text in color",
    "Rechteck, Kreis, Linie oder Tipp-Ex (Weiß abdecken)": "Rectangle, circle, line, or whiteout cover",
    "Freihand zeichnen & unterstreichen": "Draw or underline freehand",
    "Gespeicherte Unterschrift auf Seite setzen": "Place saved signature on page",
    "Sensible Stelle unwiderruflich schwärzen": "Permanently redact sensitive area",
    "0 Änderungen": "0 changes",
    "↶ Zurück": "↶ Undo",
    "Letzte Änderung rückgängig (Strg+Z)": "Undo last change (Ctrl+Z)",
    "Speichern": "Save",
    "Als neue PDF im Ausgabeordner speichern": "Save as new PDF in output folder",
    "Speichern unter…": "Save As…",
    "Dateiname & Ordner frei wählen": "Choose filename & folder freely",
    "Überschreiben": "Overwrite",
    "Änderungen direkt in die geöffnete Datei speichern": "Save changes directly into the open file",
    "Farbe": "Color",
    "Größe": "Size",
    "Fett": "Bold",
    "Kursiv": "Italic",
    "Rechteck (Rahmen)": "Rectangle (Outline)",
    "Tipp-Ex (Weiß abdecken)": "Whiteout (Cover White)",
    "Kreis / Oval": "Circle / Oval",
    "Linie": "Line",
    "+ Bild einfügen…": "+ Insert Image…",
    "+ Signatur platzieren": "+ Place Signature",
    "Klicke auf einen beliebigen Text auf der PDF, um ihn direkt zu ändern.":
      "Click any text on the PDF to edit it directly.",
    "✨ Scan erkennen (OCR)": "✨ Recognize Scan (OCR)",
    "Gescannte PDF analysieren: erkennt Text, Schriftstil & Bilder per Offline-OCR und macht alles direkt bearbeitbar":
      "Analyze scanned PDF: detects text, font style & images via offline OCR and makes everything directly editable",
    "↻ Seite 90°": "↻ Rotate 90°",
    "Aktuelle Seite um 90° drehen": "Rotate current page by 90°",
    "+ Leerseite": "+ Blank Page",
    "Leerseite nach dieser Seite einfügen": "Insert blank page after this page",
    "🗑 Seite": "🗑 Page",
    "Aktuelle Seite zum Löschen vormerken": "Mark current page for deletion",
    "Gescannte PDF erkannt:": "Scanned PDF detected:",
    "Diese Seite enthält noch keinen bearbeitbaren Text. Per Offline-OCR werden Text, Schriftstil & Bildbereiche sofort klickbar gemacht.":
      "This page has no editable text layer yet. Offline OCR makes text, font styles & image regions instantly clickable.",
    "Jetzt erkennen & bearbeitbar machen": "Recognize & Make Editable Now",
    "Analysiere PDF…": "Analyzing PDF…",

    // Tool 1: Convert
    "Dateien wählen": "Choose Files",
    "Leeren": "Clear",
    "Dateien oder Ordner per Drag & Drop hier ablegen": "Drag & drop files or folders here",
    "oder klicken, um beliebige Bilder, Office-Dokumente, Text oder Web-Dateien zu importieren":
      "or click to import images, Office documents, text, or web files",
    "Konvertiere…": "Converting…",
    "Export-Einstellungen": "Export Settings",
    "Seitenformat": "Page Size",
    "Ausrichtung": "Orientation",
    "Hoch": "Portrait",
    "Quer": "Landscape",
    "Seitenrand": "Margins",
    "Dateien bereit": "Files Ready",
    "Erzeugte PDFs": "PDFs Created",
    "In PDF umwandeln": "Convert to PDF",
    "Zum Zusammenführen senden →": "Send to Merge →",
    "Ergebnisse komprimieren →": "Compress Results →",

    // Tool 2: Merge
    "PDFs / Bilder hinzufügen": "Add PDFs / Images",
    "Umkehren": "Reverse",
    "Liste": "List",
    "Kacheln": "Grid",
    "PDF-Dateien oder Bilder hier ablegen": "Drop PDF files or images here",
    "Ziehe Karten per Drag & Drop in deine Wunschreihenfolge und verbinde sie zu einer PDF":
      "Drag & drop cards into your preferred order and combine them into one PDF",
    "Drag & Drop Sortierung": "Drag & Drop Sorting",
    "Fotos direkt kombinierbar": "Combine Photos Directly",
    "Drehen & Seitenbereiche": "Rotate & Page Ranges",
    "Auto-Lesezeichen": "Auto Bookmarks",
    "Fertig": "Done",
    "Ordner": "Folder",
    "Komprimieren →": "Compress →",
    "Dateien": "Files",
    "Seiten": "Pages",
    "Lesezeichen": "Bookmarks",
    "Kombinierte PDF erstellen": "Create Combined PDF",
    "Kombiniere…": "Merging…",

    // Tool 3: Page Studio
    "PDF laden": "Load PDF",
    "+ Seiten einfügen": "+ Insert Pages",
    "Weitere PDFs, Bilder oder Dokumente als neue Seiten einfügen":
      "Insert additional PDFs, images, or documents as new pages",
    "Leere A4-Seite einfügen": "Insert blank A4 page",
    "Alle": "All",
    "Keine": "None",
    "Ungerade": "Odd",
    "Gerade": "Even",
    "Markierte entfernen": "Remove Selected",
    "Tipp:": "Tip:",
    "Klicke auf eine Seite, um neue Seiten direkt dahinter einzufügen – oder ziehe jede Seite frei per Drag & Drop an deine Wunschposition. Du kannst weitere PDFs oder Bilder auch einfach direkt hier reinziehen!":
      "Click a page to insert new pages right after it — or drag & drop any page to reorder. You can also drop additional PDFs or images straight into this grid!",
    "PDF ins Seiten-Studio ziehen": "Drop a PDF into Page Studio",
    "Einzelne Seiten rauslöschen, neue Seiten aus anderen PDFs, Bildern oder Word-Dateien an jeder beliebigen Stelle einfügen, drehen & aufteilen":
      "Delete individual pages, insert pages from other PDFs, images or Word docs anywhere, rotate & split",
    "Seiten speichern": "Save Pages",
    "Aktuelle Seiten": "Current Pages",
    "Markiert": "Selected",
    "Dateiname": "Filename",
    "Dokument_bearbeitet": "Document_edited",
    "Geänderte PDF speichern": "Save Modified PDF",
    "Nur markierte Seiten extrahieren": "Extract Selected Pages Only",
    "PDF aufteilen (Split)": "Split PDF",
    "Aufteil-Modus": "Split Mode",
    "Einzeln": "Single",
    "Alle N": "Every N",
    "Bereiche": "Ranges",
    "Seiten pro Teil-PDF": "Pages per Part",
    "Bereiche (mit ; trennen)": "Ranges (separate with ;)",
    "z. B. 1-3; 4-7; 8-12": "e.g. 1-3; 4-7; 8-12",
    "PDF jetzt aufteilen": "Split PDF Now",
    "Klicken zum Markieren (neue Seiten werden dahinter eingefügt)": "Click to select (new pages insert right after)",
    "Seite duplizieren": "Duplicate page",
    "Seite entfernen": "Remove page",

    // Tool 4: Scanner & Printer
    "Netzwerk neu scannen": "Rescan Network",
    "Bereit zur Gerätesuche…": "Ready to scan for devices…",
    "📁 Scan-Ordner:": "📁 Scan Folder:",
    "Zwischenablage-Ordner für Roh-Scans ändern": "Change staging folder for raw scans",
    "Virtuelle Drucker": "Virtual Printers",
    "Alle Scans löschen": "Delete All Scans",
    "Löscht alle zwischengespeicherten Scan-Dateien endgültig von der Festplatte":
      "Permanently deletes all staged scan files from disk",
    "Erkannte Scanner (zum Auswählen klicken)": "Detected Scanners (click to select)",
    "Suche nach WLAN-AirScan & Windows-Scannern…": "Searching for Wi-Fi AirScan & Windows scanners…",
    "Erkannte Drucker (Netzwerk & Lokal)": "Detected Printers (Network & Local)",
    "Suche Drucker…": "Searching for printers…",
    "Scanne…": "Scanning…",
    "Dokument auf den Scanner legen & loslegen": "Place document on scanner & start",
    "Scanne eine oder beliebig viele Seiten nacheinander, drehe oder sortiere sie und speichere gleichzeitig als PDF, durchsuchbare OCR-PDF, echtes Word-Dokument (.docx) oder PNG/JPG.":
      "Scan one or multiple pages sequentially, rotate or reorder them, and save simultaneously as PDF, searchable OCR-PDF, editable Word (.docx), or PNG/JPG.",
    "Erste Seite scannen": "Scan First Page",
    "Scan-Einstellungen": "Scan Settings",
    "Auflösung (DPI)": "Resolution (DPI)",
    "Farbmodus": "Color Mode",
    "Grau": "Grayscale",
    "S/W Dok.": "B/W Doc",
    "Papierquelle": "Paper Source",
    "Flachbett": "Flatbed",
    "ADF-Einzug": "ADF Feeder",
    "Dokument-Optimierung (Kontrast/Schärfe)": "Document Enhancement (Contrast/Sharpness)",
    "Seite jetzt scannen": "Scan Page Now",
    "+ Weitere Seite scannen": "+ Scan Another Page",
    "Ausgabeformate (Mehrfachauswahl)": "Output Formats (Multi-select)",
    "Standard-PDF": "Standard PDF",
    "Durchsuchbar": "Searchable",
    "Echter Text!": "Real Text!",
    "Verlustfrei": "Lossless",
    "Kompakt": "Compact",
    "OCR-Klartext": "OCR Plain Text",
    "Original-Scan zusätzlich ins Word-Dok. einfügen": "Also embed original scan image in Word doc",
    "Zielordner beim Speichern frei auswählen": "Freely pick target folder when saving",

    // Tool 5: Compress
    "PDFs wählen": "Choose PDFs",
    "Vorher": "Before",
    "Nachher": "After",
    "0 MB gespart": "0 MB saved",
    "PDF-Dateien zum Verkleinern hier ablegen": "Drop PDF files to compress here",
    "Smarte Bild-Komprimierung & Stream-Bereinigung – Vektortext bleibt scharf, garantiert nie größer":
      "Smart image compression & stream optimization — vector text stays crisp, guaranteed never larger",
    "Komprimiere…": "Compressing…",
    "Kompressions-Stufe": "Compression Level",
    "Leicht": "Light",
    "Maximale Qualität": "Maximum Quality",
    "Ausgewogen": "Balanced",
    "Empfohlen": "Recommended",
    "Scharf & kompakt": "Crisp & Compact",
    "Stark": "Strong",
    "E-Mail & Upload": "Email & Upload",
    "Extrem": "Extreme",
    "Minimalgröße": "Smallest Size",
    "Feineinstellungen": "Fine-Tuning",
    "Bild-Auflösung": "Image Resolution",
    "JPEG-Qualität": "JPEG Quality",
    "Metadaten entfernen": "Strip Metadata",
    "Graustufen": "Grayscale",
    "Seiten rasterisieren": "Rasterize Pages",
    "PDFs komprimieren": "Compress PDFs",
    "Bereits optimal": "Already optimal",

    // Tool 6: Export
    "PDF wählen": "Choose PDF",
    "Seiten als Bilder": "Pages as Images",
    "Originalbilder": "Embedded Images",
    "Text extrahieren": "Extract Text",
    "PDF zum Exportieren hier ablegen": "Drop a PDF to export here",
    "Wandle jede Seite in hochauflösende PNG/JPG/WebP-Bilder um, hol eingebettete Originalfotos heraus oder extrahiere den Text":
      "Convert every page to high-res PNG/JPG/WebP images, extract embedded original photos, or extract text",
    "Exportiert": "Exported",
    "Ordner öffnen": "Open Folder",
    "0 Wörter": "0 words",
    "Text kopieren": "Copy Text",
    "Als .txt speichern": "Save as .txt",
    "Export-Optionen": "Export Options",
    "Bildformat": "Image Format",
    "Seitenbereich (optional)": "Page Range (optional)",
    "Alle (z. B. 1-3, 5)": "All (e.g. 1-3, 5)",
    "Alle (z. B. 1-5)": "All (e.g. 1-5)",
    "Klicke rechts auf 'Text auslesen'…": "Click 'Extract Text' on the right…",
    "Extrahiert alle in der PDF eingebetteten Fotos & Grafiken in ihrer unveränderten Originalqualität in einen eigenen Unterordner.":
      "Extracts all embedded photos & graphics in unaltered original quality into a dedicated subfolder.",
    "Export starten": "Start Export",
    "Seiten als Bilder exportieren": "Export Pages as Images",
    "Originalbilder extrahieren": "Extract Embedded Images",
    "Text auslesen": "Extract Text",

    // Tool 7: OCR
    "Scan-PDF / Foto wählen": "Choose Scan PDF / Photo",
    "Gescannte PDF oder Foto hier ablegen": "Drop scanned PDF or photo here",
    "Nutzt die Windows-11-OCR-Engine komplett offline: legt eine unsichtbare, durchsuchbare Textschicht exakt über deine Scans":
      "Uses the Windows 11 OCR engine 100% offline: places an invisible, searchable text layer right over your scans",
    "100 % Offline": "100% Offline",
    "Strg+F durchsuchbar": "Ctrl+F Searchable",
    "Auch direkt für Fotos & HEIC": "Also works directly on Photos & HEIC",
    "Erkenne Text…": "Recognizing text…",
    "Durchsuchbare PDF erstellt": "Searchable PDF Created",
    "Erkannter Text erscheint hier nach dem OCR-Durchlauf": "Recognized text will appear here after OCR completes",
    "Wähle rechts deine OCR-Sprache und klicke auf 'Texterkennung starten'…":
      "Select your OCR language on the right and click 'Start OCR'…",
    "OCR-Einstellungen": "OCR Settings",
    "Erkennungs-Sprache": "Recognition Language",
    "Systemsprache (Standard)": "System Language (Default)",
    "Scan-Qualität (DPI)": "Scan Quality (DPI)",
    "Schnell": "Fast",
    "Präzise": "Accurate",
    "Seiten mit vorhandenem Text überspringen": "Skip pages that already contain text",
    "Texterkennung starten": "Start OCR",

    // Tool 8: Annotate (Sign, Watermark, Page Numbers)
    "Unterschreiben": "Sign",
    "Wasserzeichen": "Watermark",
    "Seitenzahlen": "Page Numbers",
    "PDF zum Unterschreiben, Stempeln oder Nummerieren ablegen": "Drop a PDF to sign, watermark, or number",
    "Zeichne deine Unterschrift, ziehe sie punktgenau auf jede Seite oder füge Wasserzeichen & Seitenzahlen ein":
      "Draw your signature, position it accurately on any page, or add watermarks & page numbers",
    "Tipp: Unterschrift verschieben & unten rechts skalieren": "Tip: Drag signature to move & bottom-right handle to resize",
    "Unterschrift zeichnen": "Draw Signature",
    "Schwarz": "Black",
    "Kugelschreiber-Blau": "Ballpoint Blue",
    "Tinten-Indigo": "Ink Indigo",
    "Für später speichern": "Save for later",
    "Optional: Ort & Datum darunter": "Optional: Place & date below",
    "z. B. München, 24.11.2026": "e.g. New York, 2026-12-02",
    "+ Auf aktueller Seite platzieren": "+ Place on Current Page",
    "Rechtlicher Hinweis (eIDAS):": "Legal Notice (eIDAS):",
    "Gilt als einfache elektronische Signatur (EES) – gültig für fast alle Verträge ohne gesetzliche Schriftform (nicht für Kündigungen nach § 623 BGB oder notarielle Verträge).":
      "Counts as a Simple Electronic Signature (SES) — valid for most informal documents, not a substitute for notarized or legally qualified signatures.",
    "Platzierte Unterschriften": "Placed Signatures",
    "Signierte PDF speichern": "Save Signed PDF",
    "Text": "Text",
    "z. B. ENTWURF": "e.g. DRAFT",
    "Anordnung": "Layout",
    "Mitte": "Center",
    "Gekachelt": "Tiled",
    "Oben": "Top",
    "Deckkraft": "Opacity",
    "Drehwinkel": "Rotation",
    "Schriftgröße": "Font Size",
    "Farbe & Seitenbereich": "Color & Page Range",
    "Alle Seiten (z. B. 1-5)": "All pages (e.g. 1-5)",
    "Wasserzeichen anwenden": "Apply Watermark",
    "Seitenzahlen & Kopfzeile": "Page Numbers & Header",
    "Format": "Format",
    "Seite 1 von 12": "Page 1 of 12",
    "Position": "Position",
    "Oben L": "Top L",
    "Oben M": "Top C",
    "Oben R": "Top R",
    "Unten L": "Bottom L",
    "Unten M": "Bottom C",
    "Unten R": "Bottom R",
    "Optionale Kopfzeile": "Optional Header",
    "z. B. Projektbericht 2026": "e.g. Project Report 2026",
    "Startnummer": "Start Number",
    "Größe (pt)": "Size (pt)",
    "Seite 1 (Deckblatt) überspringen": "Skip page 1 (cover page)",
    "Seitenzahlen einfügen": "Add Page Numbers",

    // Tool 9: Security & Redaction
    "Echtes Schwärzen": "True Redaction",
    "AES-256 Passwort": "AES-256 Password",
    "Entsperren": "Unlock",
    "PDF zum Schwärzen, Verschlüsseln oder Entsperren ablegen": "Drop a PDF to redact, encrypt, or unlock",
    "Löscht geschwärzte Daten unwiderruflich aus der PDF-Struktur oder schützt Dokumente mit starker AES-256-Verschlüsselung":
      "Permanently removes redacted data from the PDF structure or protects documents with strong AES-256 encryption",
    "Mit der Maus Rechtecke über sensible Stellen ziehen": "Drag rectangles over sensitive areas with your mouse",
    "PDF geladen": "PDF Loaded",
    "Nutze die Einstellungen rechts zum Verschlüsseln oder Entsperren.":
      "Use the controls on the right to encrypt or unlock.",
    "Entfernt Text & Bildpixel": "Removes text & image pixels",
    "physisch und unwiderruflich": "physically and permanently",
    "aus der PDF – nicht kopierbar!": "from the PDF — cannot be copied or recovered!",
    "Auto-Schwärzen per Suchbegriff (alle Seiten)": "Auto-redact by search term (all pages)",
    "Ein Begriff pro Zeile, z. B.: DE89 3704 0044 0532 Max Mustermann": "One term per line, e.g.: Account #12345 John Doe",
    "Gezeichnete Balken": "Drawn Boxes",
    "Alle Balken zurücksetzen": "Reset All Boxes",
    "Unwiderruflich schwärzen": "Permanently Redact",
    "AES-256 Verschlüsselung": "AES-256 Encryption",
    "Öffnungs-Passwort": "Open Password",
    "Passwort zum Öffnen": "Password to open",
    "Besitzer-Passwort (optional)": "Owner Password (optional)",
    "Optional für Rechte-Sperre": "Optional for permission lock",
    "Drucken erlauben": "Allow Printing",
    "Text kopieren erlauben": "Allow Copying Text",
    "Bearbeiten erlauben": "Allow Editing",
    "Mit AES-256 schützen": "Encrypt with AES-256",
    "Passwortschutz entfernen": "Remove Password Protection",
    "Gib das bekannte Passwort ein, um dauerhaft eine entsperrte Kopie der PDF zu speichern.":
      "Enter the current password to permanently save an unlocked copy of the PDF.",
    "Aktuelles Passwort": "Current Password",
    "Passwort eingeben": "Enter password",
    "PDF entsperren & speichern": "Unlock & Save PDF",

    // Tool 10: Compare
    "VERSION A (ALT)": "VERSION A (OLD)",
    "Klicken oder PDF A ablegen": "Click or drop PDF A",
    "Erste PDF-Datei wählen": "Select first PDF file",
    "VERSION B (NEU)": "VERSION B (NEW)",
    "Klicken oder PDF B ablegen": "Click or drop PDF B",
    "Zweite PDF-Datei wählen": "Select second PDF file",
    "Vergleichen": "Compare",
    "Vergleiche…": "Comparing…",
    "Bericht als PDF": "Export Report PDF",
    "Visuelle Unterschiede (": "Visual Differences (",
    "Text-Änderungen auf dieser Seite": "Text Changes on This Page",

    // Tool 11: Metadata
    "PDF analysieren": "Analyze PDF",
    "PDF zur Metadaten-Analyse hier ablegen": "Drop a PDF for metadata analysis here",
    "Prüfe versteckte Infos (Autor, Software, Erstellungsdatum, XMP), bearbeite sie oder anonymisiere die Datei mit einem Klick":
      "Inspect hidden metadata (author, software, timestamps, XMP), edit fields, or anonymize with one click",
    "Titel": "Title",
    "Autor": "Author",
    "Betreff / Thema": "Subject / Topic",
    "Stichwörter (Keywords)": "Keywords",
    "Erstellt mit (Creator)": "Created With (Creator)",
    "PDF-Erzeuger (Producer)": "PDF Producer",
    "Aktionen": "Actions",
    "Beim Anonymisieren werden alle Dokumenteigenschaften, versteckte XMP-XML-Daten und eingebettete Vorschaubilder rückstandslos gelöscht.":
      "Anonymizing permanently strips all document properties, hidden XMP XML streams, and embedded thumbnails.",
    "Metadaten speichern": "Save Metadata",
    "Komplett anonymisieren": "Completely Anonymize",

    // Modals, Settings, About & Inline Editor Modals
    "Zuletzt erstellt": "Recently Created",
    "Direkt öffnen oder ans nächste Tool senden": "Open directly or forward to another tool",
    "Vorschau": "Preview",
    "Lade Seiten…": "Loading pages…",
    "Extern öffnen": "Open Externally",
    "Schließen (Esc)": "Close (Esc)",
    "Schließen": "Close",
    "Einstellungen": "Settings",
    "Speicherorte, Scan-Zwischenablage & Verhalten konfigurieren": "Configure folders, scan staging & app behavior",
    "Standard-PDF-Viewer unter Windows": "Default PDF Viewer on Windows",
    "Prüfe Windows-Standardprogramm…": "Checking Windows default app…",
    "Status neu prüfen": "Refresh status",
    "Als Standard festlegen": "Set as Default",
    "Windows-Apps öffnen": "Open Windows Apps",
    "Standard-Ausgabeordner (fertige PDFs & Exporte)": "Default Output Folder (finished PDFs & exports)",
    "Ändern…": "Change…",
    "Scan-Zwischenablage-Ordner (für Roh-Scans)": "Scan Staging Folder (for raw scans)",
    "Alle frisch gescannten Seiten landen hier. Wenn du eine Seite im Programm per":
      "All newly scanned pages are saved here. When you remove a page via",
    "oder": "or",
    "„Alle Scans löschen“": "\"Delete All Scans\"",
    "entfernst, wird die zugehörige Scan-Datei sofort dauerhaft von der Festplatte gelöscht.":
      ", the corresponding scan file is immediately deleted from disk.",
    "Beim Speichern immer nach Zielordner fragen": "Always ask for destination folder when saving",
    "Öffnet bei jedem Speichern/Export automatisch die Ordnerauswahl":
      "Automatically opens a folder picker on every save/export",
    "Windows-Schutz Hinweis:": "Windows Security Note:",
    "Falls dein PC den": "If your PC has",
    "Windows-Ransomware-Schutz (Überwachter Ordnerzugriff)": "Windows Ransomware Protection (Controlled Folder Access)",
    "aktiv hat, blockiert Windows neue": "enabled, Windows may block new",
    "-Programme im Ordner": " apps from writing to",
    "Dokumente": "Documents",
    ". Ordner außerhalb von": ". Folders outside",
    "(z. B. im Programmordner auf": "(e.g. inside the app folder on",
    ") funktionieren immer direkt.": ") always work right away.",
    "© 2026 OfficialMelock · Alle Rechte vorbehalten": "© 2026 OfficialMelock · All rights reserved",
    "All-in-One Windows PDF-Werkzeug zum Konvertieren, Zusammenführen, Bearbeiten, Komprimieren, Signieren, Schwärzen, Vergleichen und für Offline-OCR.":
      "All-in-One Windows PDF Studio for converting, merging, editing, compressing, signing, redacting, comparing, and offline OCR.",
    "☕ Auf Ko-fi unterstützen": "☕ Support on Ko-fi",
    "Text auf PDF bearbeiten": "Edit Text on PDF",
    "Bearbeite den Originaltext, ändere Größe/Farbe oder leere das Feld zum Entfernen":
      "Edit original text, adjust size/color, or clear the field to delete it",
    "Neuer Text (leer lassen zum Löschen)…": "New text (leave empty to delete)…",
    "Schriftart": "Font",
    "Links": "Left",
    "Zentriert": "Center",
    "Rechts": "Right",
    "Text entfernen": "Delete Text",
    "Übernehmen": "Apply",
    "Bild in PDF bearbeiten": "Edit Image in PDF",
    "Eingebettetes Bild": "Embedded Image",
    "Durch neues Bild ersetzen…": "Replace with New Image…",
    "Bild aus PDF entfernen": "Remove Image from PDF",
    "Kopieren": "Copy",
    "Strg+C": "Ctrl+C",

    // Dynamic hints, empty states & toasts
    "Noch keine Dateien erstellt.": "No files created yet.",
    "Alle erzeugten PDFs erscheinen automatisch hier.": "All generated PDFs will appear here automatically.",
    "Noch keine Signatur gespeichert": "No saved signature yet",
    "Keine Hardware-Drucker sichtbar (aktiviere ggf. „Virtuelle Drucker“).":
      "No hardware printers visible (try enabling \"Virtual Printers\").",
    "Keine Text-Unterschiede auf dieser Seite erkannt.": "No text differences detected on this page.",
    "✓ PDF Manager Studio ist dein Standard-PDF-Viewer!": "✓ PDF Manager Studio is your default PDF viewer!",
    "✓ PDF Manager Studio registriert! Klicke in den geöffneten Windows-Einstellungen bei .pdf auf „Als Standard festlegen“.":
      "✓ PDF Manager Studio registered! Click \"Set default\" for .pdf in the Windows Settings window.",
    "Standard-App-Status aktualisiert.": "Default app status updated.",
    "Klicke auf einen beliebigen Text auf einer beliebigen Seite, um ihn direkt zu ändern oder zu entfernen.":
      "Click any text on any page to edit or remove it directly.",
    "Klicke irgendwo auf eine Seite, um ein neues frei verschiebbares Textfeld hinzuzufügen.":
      "Click anywhere on a page to add a new draggable text box.",
    "Klicke auf ein vorhandenes Bild zum Ersetzen/Löschen – oder oben auf „+ Bild einfügen…“.":
      "Click an existing image to replace/delete it — or click \"+ Insert Image…\" above.",
    "Ziehe mit der Maus über eine Textstelle, um sie farbig zu markieren.":
      "Drag over text to highlight it in color.",
    "Ziehe mit der Maus auf einer Seite, um eine Form, Linie oder ein weißes Tipp-Ex-Feld aufzuziehen.":
      "Drag on a page to draw a shape, line, or whiteout cover box.",
    "Halte die Maustaste gedrückt und zeichne oder unterstreiche direkt auf der PDF-Seite.":
      "Hold mouse button to draw or underline directly on the PDF page.",
    "Wähle oben eine gespeicherte Unterschrift und klicke auf „+ Signatur platzieren“.":
      "Pick a saved signature above and click \"+ Place Signature\".",
    "Ziehe mit der Maus über sensible Bereiche – beim Speichern wird der Inhalt unwiderruflich gelöscht.":
      "Drag over sensitive areas — content is permanently scrubbed when saving.",
    "Speicherort wird ab jetzt immer abgefragt.": "You will now be asked for the save folder every time.",
    "Dateien werden direkt im Ausgabeordner gespeichert.": "Files will be saved directly to the output folder.",
    "✓ Leere A4-Seite eingefügt!": "✓ Blank A4 page inserted!",
    "Split fehlgeschlagen": "Split failed",
    "Datei konnte nicht geladen werden": "Could not load file",
    "Bereite neue Seiten vor…": "Preparing new pages…",
    "Keine unterstützten Seiten gefunden": "No supported pages found",
    "Lade Einzelseiten…": "Loading pages…",
    "✓ Text in Zwischenablage kopiert!": "✓ Text copied to clipboard!",
    "Kopieren in Zwischenablage fehlgeschlagen.": "Failed to copy to clipboard.",
    "Rendere Vorschau…": "Rendering preview…",
    "In dieser PDF wurden keine eingebetteten Bilder gefunden.": "No embedded images were found in this PDF.",
    "(Kein Text gefunden — falls es ein Scan ist, nutze das OCR-Tool!)":
      "(No text found — if this is a scan, use the OCR tool!)",
    "✓ Text erfolgreich extrahiert!": "✓ Text extracted successfully!",
    "Starte Windows-11-OCR…": "Starting Windows 11 OCR…",
    "Seite konnte nicht gerendert werden": "Could not render page",
    "Zeichne zuerst eine Unterschrift.": "Draw a signature first.",
    "✓ Unterschrift gespeichert!": "✓ Signature saved!",
    "Bitte zeichne zuerst eine Unterschrift oder wähle eine gespeicherte aus.":
      "Please draw a signature or select a saved one first.",
    "Klicken, um auf Seite zu platzieren": "Click to place on page",
    "Wähle rechts AES-256-Verschlüsselung, Passwort entfernen oder wechsle oben auf „Schwärzen“.":
      "Choose AES-256 encryption, Unlock on the right, or switch to \"True Redaction\" above.",
    "Passwortgeschützte PDF erkannt": "Password-protected PDF detected",
    "Wechsle rechts auf 'Entsperren', gib das Passwort ein und speichere eine entsperrte Kopie.":
      "Switch to 'Unlock' on the right, enter the password, and save an unlocked copy.",
    "Fehler beim Lesen der Metadaten": "Failed to read metadata",
    "Suche Scanner & Drucker im lokalen Netzwerk (AirScan/eSCL + WIA)…":
      "Searching for scanners & printers on the local network (AirScan/eSCL + WIA)…",
    "Bitte wähle mindestens ein Ausgabeformat aus!": "Please select at least one output format!",
    "Wähle Zielordner…": "Choose target folder…",
    "Bereite gewählte Ausgabeformate vor…": "Preparing selected output formats…",
    "✓ Als .txt gespeichert!": "✓ Saved as .txt!",
    "Speichern fehlgeschlagen": "Save failed",
    "✓ OCR-Text in Zwischenablage kopiert!": "✓ OCR text copied to clipboard!",
    "Fehler beim Schwärzen": "Redaction failed",
    "Passwort falsch": "Incorrect password",
    "Vergleich fehlgeschlagen": "Comparison failed",
    "✓ Vergleich abgeschlossen!": "✓ Comparison complete!",
    "✓ Vergleichsbericht erstellt!": "✓ Comparison report created!",
    "Bericht fehlgeschlagen": "Report generation failed",
    "Scan-Datei dauerhaft gelöscht.": "Scan file permanently deleted.",
    "Dieser Bereich unterstützt nur PDF-Dateien.": "This tool only supports PDF files.",
    "Arbeite…": "Working…",
    "Kein Drucker gefunden.": "No printer found.",
    "Speichere zuerst eine Unterschrift im Tab „Signieren & Stempel“!":
      "Please save a signature in the \"Sign & Watermark\" tab first!",
    "Du hast noch ungespeicherte Änderungen im Editor. Verwerfen und neue PDF öffnen?":
      "You have unsaved changes in the editor. Discard them and open a new PDF?",
    "PDF konnte nicht geöffnet werden": "Could not open PDF",
    "Du hast noch ungespeicherte Änderungen. Scan-Erkennung jetzt starten und die neue bearbeitbare PDF laden?":
      "You have unsaved changes. Start scan recognition now and load the newly editable PDF?",
    "Diese PDF enthält bereits Text. Möchtest du trotzdem alle Seiten per Offline-OCR neu scannen und Bildbereiche erkennen?":
      "This PDF already contains text. Re-scan all pages via offline OCR and detect image regions anyway?",
    "Starte Offline-OCR & Bilderkennung…": "Starting offline OCR & image detection…",
    "Erkenne Text & Bilder…": "Detecting text & images…",
    "✨ Scan-Stil erkannt:": "✨ Scan style detected:",
    "✓ Original-Schrift übernommen:": "✓ Original font matched:",
    "Bild entfernt": "Image removed",
  };

  // Parameterized regex patterns for dynamic German strings -> English
  const PATTERNS = [
    [/^Seite (\d+) \/ (\d+)$/, "Page $1 / $2"],
    [/^(\d+) Änderung(?:en)?$/, (_, n) => `${n} ${n === "1" ? "change" : "changes"}`],
    [/^(\d+) Wörter$/, (_, n) => `${n} ${n === "1" ? "word" : "words"}`],
    [/^(\d+) Wörter erkannt$/, "$1 words recognized"],
    [/^(\d+) Wörter erkannt · (\d+) Seiten · (.+)$/, "$1 words recognized · $2 pages · $3"],
    [/^✓ OCR fertig! (\d+) Wörter durchsuchbar gemacht\.$/, "✓ OCR complete! $1 words made searchable."],
    [/^(\d+) Wörter · (\d+) Zeichen · (\d+) Seiten$/, "$1 words · $2 chars · $3 pages"],
    [/^(\d+) Seiten? · (.+)$/, (_, n, rest) => `${n} ${n === "1" ? "page" : "pages"} · ${rest.replace("Text direkt markierbar", "Text directly selectable")}`],
    [/^(\d+) Datei(?:en)? hinzugefügt\.$/, (_, n) => `${n} ${n === "1" ? "file" : "files"} added.`],
    [/^(\d+) PDFs? zum Zusammenführen geladen\.$/, (_, n) => `${n} ${n === "1" ? "PDF" : "PDFs"} loaded for merging.`],
    [/^(\d+) PDFs? zum Komprimieren geladen\.$/, (_, n) => `${n} ${n === "1" ? "PDF" : "PDFs"} loaded for compression.`],
    [/^✓ (\d+) PDF\(s\) erfolgreich erstellt!$/, "✓ $1 PDF(s) created successfully!"],
    [/^✓ (.+) \((\d+) Seiten\) erstellt!$/, "✓ Created $1 ($2 pages)!"],
    [/^✓ Komprimierung abgeschlossen \((.+) gespart\)!$/, "✓ Compression complete ($1 saved)!"],
    [/^(.+) gespart$/, "$1 saved"],
    [/^Aktueller Standard: (.+)$/, (_, name) => `Current default: ${name === "Nicht festgelegt" ? "Not set" : name}`],
    [/^Keine Treffer für „(.+)“$/, 'No matches for "$1"'],
    [/^Klicken zum Bearbeiten \((.+)\)$/, "Click to edit ($1)"],
    [/^Erkannter Bild-\/Logobereich \((.+)\) – Klicken zum Ersetzen oder Löschen$/, "Detected image/logo ($1) — click to replace or delete"],
    [/^Originalbild \((.+)\) – Klicken zum Ersetzen oder Löschen$/, "Original image ($1) — click to replace or delete"],
    [/^Änderungen direkt in „(.+)“ überschreiben\?$/, 'Overwrite changes directly in "$1"?'],
    [/^✓ Gespeichert: (.+) \((\d+) Änderungen\)$/, "✓ Saved: $1 ($2 changes)"],
    [/^✓ PDF erkannt & umgewandelt: (\d+) Textbereiche und (\d+) Bildbereiche sind jetzt direkt bearbeitbar!$/,
      "✓ PDF recognized & converted: $1 text regions and $2 image regions are now directly editable!"],
    [/^„(.+)“ jetzt auf „(.+)“ drucken\?$/, 'Print "$1" on "$2" now?'],
    [/^✓ Gedruckt auf (.+) \((\d+) S\.\)!$/, "✓ Printed to $1 ($2 p.)!"],
    [/^Bild auf Seite (\d+) eingefügt – ziehe es frei an deine Wunschstelle!$/, "Image inserted on page $1 — drag it anywhere you like!"],
    [/^Seite (\d+) wird beim Speichern um 90° gedreht\.$/, "Page $1 will be rotated 90° on save."],
    [/^Leerseite nach Seite (\d+) vorgemerkt\.$/, "Blank page queued after page $1."],
    [/^Seite (\d+) ist bereits zum Löschen vorgemerkt\.$/, "Page $1 is already marked for deletion."],
    [/^Seite (\d+) zum Löschen vorgemerkt\.$/, "Page $1 marked for deletion."],
    [/^✓ (.+) signiert & gespeichert!$/, "✓ Signed & saved $1!"],
    [/^✓ Wasserzeichen auf (.+) angewendet!$/, "✓ Watermark applied to $1!"],
    [/^✓ Seitenzahlen in (.+) eingefügt!$/, "✓ Page numbers added to $1!"],
    [/^✓ (\d+) Stellen unwiderruflich geschwärzt!$/, "✓ Permanently redacted $1 area(s)!"],
    [/^✓ Mit AES-256 geschützt: (.+)$/, "✓ Encrypted with AES-256: $1"],
    [/^✓ Metadaten gespeichert: (.+)$/, "✓ Metadata saved: $1"],
    [/^✓ (\d+) Bilder erstellt!$/, "✓ Created $1 images!"],
    [/^(\d+) (.+)-Bilder exportiert$/, "Exported $1 $2 images"],
    [/^(\d+) Originalbilder extrahiert$/, "Extracted $1 original images"],
    [/^✓ (\d+) Originalbilder gespeichert!$/, "✓ Saved $1 original images!"],
    [/^(\d+) Scanner · (\d+) Hardware-Drucker erkannt \((.+)\)$/, "$1 scanner(s) · $2 hardware printer(s) found ($3)"],
    [/^Verbinde mit (.+)…$/, "Connecting to $1…"],
    [/^✓ (\d+) Seiten? erfolgreich gescannt!$/, (_, n) => `✓ Scanned ${n} ${n === "1" ? "page" : "pages"} successfully!`],
    [/^✓ (\d+) Ausgabeformat\(e\) erfolgreich gespeichert!$/, "✓ Saved $1 output format(s) successfully!"],
    [/^Alle (\d+) gescannten Seite\(n\) dauerhaft aus dem Scan-Ordner löschen\?$/, "Permanently delete all $1 scanned page(s) from the scan folder?"],
    [/^✓ (\d+) Scan-Datei\(en\) dauerhaft von der Festplatte gelöscht\.$/, "✓ Permanently deleted $1 scan file(s) from disk."],
    [/^✓ (.+) \((\d+) S\.\) an „(.+)“ gesendet!$/, '✓ Sent $1 ($2 p.) to "$3"!'],
    [/^✓ (.+) \((\d+) Seiten\) gespeichert!$/, "✓ Saved $1 ($2 pages)!"],
    [/^✓ (\d+) markierte Seiten als (.+) gespeichert!$/, "✓ Saved $1 selected pages as $2!"],
    [/^✓ In (\d+) PDF-Dateien aufgeteilt!$/, "✓ Split into $1 PDF files!"],
    [/^(\d+) geänderte Seiten · (\d+) identisch \((\d+) vs\. (\d+) Seiten\)(.*)$/, (_, a, b, c, d, tail) =>
      `${a} changed page(s) · ${b} identical (${c} vs. ${d} pages)${tail.replace("Vorschau auf erste 25 Seiten begrenzt", "Preview limited to first 25 pages")}`],
    [/^(Konvertierung|Zusammenführen|Komprimierungs-|OCR-|Scan-|Export-|Vergleich|Scan-Erkennung|Registrierung|Gerätesuche|Dateiauswahl-|Speicher|Druck)(?:fehlgeschlagen|Fehler|-Fehler|fehler): (.+)$/i,
      (_, _k, msg) => `Error: ${msg}`],
  ];

  function detectDefaultLang() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "de" || saved === "en") return saved;
    } catch (_) {}
    const nav = (navigator.language || "en").toLowerCase();
    return nav.startsWith("de") ? "de" : "en";
  }

  let currentLang = detectDefaultLang();
  const origTextMap = new WeakMap();
  const origAttrMap = new WeakMap();
  const ATTRS = ["title", "placeholder", "aria-label"];

  function translateText(deRaw) {
    if (currentLang === "de" || !deRaw) return deRaw;
    const trimmed = deRaw.replace(/\s+/g, " ").trim();
    if (!trimmed) return deRaw;
    if (Object.prototype.hasOwnProperty.call(DE_TO_EN, trimmed)) {
      const en = DE_TO_EN[trimmed];
      // Preserve leading/trailing single space for inline flow around <strong>
      const lead = /^\s/.test(deRaw) ? " " : "";
      const trail = /\s$/.test(deRaw) ? " " : "";
      return `${lead}${en}${trail}`;
    }
    for (const [rx, rep] of PATTERNS) {
      if (rx.test(trimmed)) {
        const en = trimmed.replace(rx, rep);
        const lead = /^\s/.test(deRaw) ? " " : "";
        const trail = /\s$/.test(deRaw) ? " " : "";
        return `${lead}${en}${trail}`;
      }
    }
    return deRaw;
  }

  function processTextNode(node, isLangSwitch = false) {
    if (!node || node.nodeType !== 3) return;
    const parent = node.parentElement;
    if (!parent) return;
    const tag = parent.tagName;
    if (tag === "SCRIPT" || tag === "STYLE" || tag === "TEXTAREA" || parent.closest("[data-i18n-skip]")) return;

    const current = node.nodeValue || "";
    if (!origTextMap.has(node)) {
      origTextMap.set(node, current);
    } else if (!isLangSwitch) {
      // Only update stored German source on real app mutations (not during a DE<->EN switch!)
      const storedDe = origTextMap.get(node);
      const expectedEn = translateText(storedDe);
      if (current !== expectedEn && current !== storedDe) {
        origTextMap.set(node, current);
      }
    }

    const srcDe = origTextMap.get(node);
    const nextVal = currentLang === "en" ? translateText(srcDe) : srcDe;
    if (node.nodeValue !== nextVal) {
      node.nodeValue = nextVal;
    }
  }

  function processElementAttrs(el, isLangSwitch = false) {
    if (!el || el.nodeType !== 1) return;
    let store = origAttrMap.get(el);
    if (!store) {
      store = {};
      origAttrMap.set(el, store);
    }
    for (const attr of ATTRS) {
      if (!el.hasAttribute(attr)) continue;
      const cur = el.getAttribute(attr) || "";
      if (!(attr in store)) {
        store[attr] = cur;
      } else if (!isLangSwitch) {
        const expected = translateText(store[attr]);
        if (cur !== expected && cur !== store[attr]) {
          store[attr] = cur;
        }
      }
      const next = currentLang === "en" ? translateText(store[attr]) : store[attr];
      if (cur !== next) {
        el.setAttribute(attr, next);
      }
    }
  }

  let observing = false;
  function translateSubtree(root, isLangSwitch = false) {
    if (!root) return;
    const wasObserving = observing;
    observing = false;
    try {
      if (root.nodeType === 3) {
        processTextNode(root, isLangSwitch);
        return;
      }
      if (root.nodeType === 1) {
        processElementAttrs(root, isLangSwitch);
      }
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
      let cur;
      while ((cur = walker.nextNode())) {
        if (cur.nodeType === 3) processTextNode(cur, isLangSwitch);
        else if (cur.nodeType === 1) processElementAttrs(cur, isLangSwitch);
      }
    } finally {
      observing = wasObserving;
    }
  }

  function updateToggleUI() {
    document.documentElement.lang = currentLang;
    const btnDe = document.getElementById("btn-lang-de");
    const btnEn = document.getElementById("btn-lang-en");
    if (btnDe) btnDe.classList.toggle("active", currentLang === "de");
    if (btnEn) btnEn.classList.toggle("active", currentLang === "en");
  }

  function setLang(lang, persist = true) {
    const clean = lang === "de" ? "de" : "en";
    currentLang = clean;
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, clean);
      } catch (_) {}
      try {
        if (window.pywebview && window.pywebview.api && window.pywebview.api.set_language) {
          window.pywebview.api.set_language(clean);
        }
      } catch (_) {}
    }
    updateToggleUI();
    translateSubtree(document.body, true);
  }

  // Wrap native confirm/alert so dynamic confirmations translate cleanly in EN
  const _origConfirm = window.confirm.bind(window);
  window.confirm = (msg) => _origConfirm(translateText(String(msg || "")));
  const _origAlert = window.alert.bind(window);
  window.alert = (msg) => _origAlert(translateText(String(msg || "")));

  const observer = new MutationObserver((mutations) => {
    if (!observing || currentLang === "de") return;
    observing = false;
    try {
      for (const m of mutations) {
        if (m.type === "characterData") {
          processTextNode(m.target);
        } else if (m.type === "attributes" && m.target.nodeType === 1) {
          processElementAttrs(m.target);
        } else if (m.type === "childList") {
          for (const node of m.addedNodes) {
            translateSubtree(node);
          }
        }
      }
    } finally {
      observing = true;
    }
  });

  function init() {
    const btnDe = document.getElementById("btn-lang-de");
    const btnEn = document.getElementById("btn-lang-en");
    if (btnDe) btnDe.addEventListener("click", () => setLang("de", true));
    if (btnEn) btnEn.addEventListener("click", () => setLang("en", true));

    updateToggleUI();
    translateSubtree(document.body);
    observing = true;
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRS,
    });
  }

  window.PM_I18N = {
    getLang: () => currentLang,
    setLang,
    t: translateText,
    applyInitialFromBackend: (savedLang, systemLang) => {
      // Respect explicit user choice in backend settings or localStorage; otherwise auto-detect OS language
      let localSaved = null;
      try {
        localSaved = localStorage.getItem(STORAGE_KEY);
      } catch (_) {}
      const effective =
        savedLang === "de" || savedLang === "en"
          ? savedLang
          : localSaved === "de" || localSaved === "en"
          ? localSaved
          : systemLang === "de" || systemLang === "en"
          ? systemLang
          : currentLang;
      setLang(effective, false);
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
