/* ==========================================================================
   PDF Manager Studio 2.0 — Core Shell, History, Convert, Merge, Pages & Compress
   ========================================================================== */

(() => {
  "use strict";

  const TAB_META = {
    viewer: ["PDF-Viewer & Editor", "PDFs ablenkungsfrei lesen, durchsuchen & per Klick auf „Bearbeiten“ Text, Bilder und Seiten direkt ändern"],
    convert: ["Dateien in PDF umwandeln", "Bilder (inkl. HEIC), Office, Markdown, HTML, CSV, JSON & Code"],
    merge: ["PDFs sortieren & kombinieren", "Per Drag & Drop anordnen, drehen, Seiten wählen & mit Lesezeichen verbinden"],
    pages: ["Seiten-Studio", "Einzelseiten visuell umsortieren, drehen, löschen, neue Seiten einfügen & PDF aufteilen"],
    scanner: ["Scanner & Drucker im Netzwerk", "WLAN- & USB-Scanner erkennen, Dokumente scannen & gleichzeitig als PDF, OCR-PDF, Word (.docx) oder PNG speichern"],
    compress: ["PDFs intelligent komprimieren", "Dateigröße drastisch reduzieren — Vektortext bleibt gestochen scharf"],
    export: ["PDF → Bilder & Inhalts-Extraktor", "Seiten als PNG/JPG/WebP rendern, Originalfotos oder Text extrahieren"],
    ocr: ["Offline OCR-Texterkennung", "Macht gescannte PDFs & Fotos mit Windows 11 OCR komplett durchsuchbar"],
    annotate: ["Signieren, Wasserzeichen & Seitenzahlen", "Unterschrift punktgenau platzieren, Stempel & automatische Nummerierung"],
    security: ["Schutz & Echtes Schwärzen", "Sensible Inhalte unwiderruflich löschen oder per AES-256 schützen"],
    compare: ["Visueller & Text-PDF-Vergleich", "Zwei Dokumentversionen Seite für Seite auf Unterschiede prüfen"],
    metadata: ["Metadaten-Inspektor & Anonymisierung", "Versteckte PDF-Eigenschaften prüfen, bearbeiten oder komplett entfernen"],
  };

  const state = {
    activeTab: "convert",
    theme: "dark",
    outputDir: "",
    scanDir: "",
    askSaveLocation: false,
    busy: false,
    history: [],

    // Convert
    convertItems: [],
    convertOptions: { page_size: "a4", orientation: "auto", margin_mm: 12 },

    // Merge
    mergeItems: [],
    mergeListView: false,
    mergeLastResult: null,
    dragCardId: null,

    // Seiten-Studio
    pagesDoc: null, // { path, name, stem, pages: [{ uid, orig_index, page_num, rotation, thumbnail, selected }] }
    splitMode: "each",
    dragPageUid: null,

    // Compress
    compressItems: [],
    compressPreset: "balanced",
    compressPresetsMeta: {
      low: { target_dpi: 220, jpeg_quality: 88, grayscale: false, scrub_metadata: false, rasterize: false },
      balanced: { target_dpi: 150, jpeg_quality: 74, grayscale: false, scrub_metadata: true, rasterize: false },
      strong: { target_dpi: 110, jpeg_quality: 56, grayscale: false, scrub_metadata: true, rasterize: false },
      extreme: { target_dpi: 80, jpeg_quality: 40, grayscale: false, scrub_metadata: true, rasterize: false },
    },

    modalFilePath: null,
  };

  let uidCounter = 1;
  const nextId = (prefix = "id") => `${prefix}_${uidCounter++}`;
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    if (!bytes || bytes < 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1).replace(".", ",")} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2).replace(".", ",")} MB`;
  }

  function toast(message, type = "info", duration = 3600) {
    const stack = $("#toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = "all 0.22s ease";
      setTimeout(() => el.remove(), 240);
    }, duration);
  }

  // =========================================================================
  // Theme, Navigation & History Drawer
  // =========================================================================
  function applyTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", state.theme);
    $("#theme-icon-sun").classList.toggle("hidden", state.theme === "dark");
    $("#theme-icon-moon").classList.toggle("hidden", state.theme === "light");
  }

  function updateOutputDirLabel(dirPath) {
    state.outputDir = dirPath || "";
    const parts = state.outputDir.replace(/[/\\]+$/, "").split(/[/\\]/);
    $("#output-dir-label").textContent = parts[parts.length - 1] || "Ausgabeordner";
    $("#btn-output-dir").title = `Ausgabeordner ändern:\n${state.outputDir}`;
    if ($("#set-output-dir")) $("#set-output-dir").value = state.outputDir;
  }

  function updateScanDirLabel(dirPath) {
    state.scanDir = dirPath || "";
    const parts = state.scanDir.replace(/[/\\]+$/, "").split(/[/\\]/);
    const shortName = parts[parts.length - 1] || "Scans";
    if ($("#scan-dir-inline-label")) $("#scan-dir-inline-label").textContent = shortName;
    if ($("#btn-scan-dir-inline")) $("#btn-scan-dir-inline").title = `Scan-Zwischenablage ändern:\n${state.scanDir}`;
    if ($("#set-scan-dir")) $("#set-scan-dir").value = state.scanDir;
  }

  function switchTab(tab) {
    if (!TAB_META[tab]) return;
    state.activeTab = tab;
    $$(".nav-btn").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${tab}`));
    const [h, sub] = TAB_META[tab];
    $("#topbar-heading").textContent = h;
    $("#topbar-sub").textContent = sub;
    if (api()) api().set_active_tab(tab).catch(() => {});
    if (window.PDFStudio && window.PDFStudio.onTabActivated) {
      window.PDFStudio.onTabActivated(tab);
    }
  }

  function updateTabBadges() {
    const setB = (id, n) => {
      const el = $(id);
      if (!el) return;
      el.textContent = String(n);
      el.classList.toggle("hidden", n === 0);
    };
    setB("#badge-convert", state.convertItems.length);
    setB("#badge-merge", state.mergeItems.length);
    setB("#badge-compress", state.compressItems.length);
  }

  function renderHistory(items) {
    if (Array.isArray(items)) state.history = items;
    const badge = $("#history-badge");
    badge.textContent = String(state.history.length);
    badge.classList.toggle("hidden", state.history.length === 0);

    const list = $("#history-list");
    if (!state.history.length) {
      list.innerHTML = `<div class="muted" style="text-align:center; padding:48px 16px;">Noch keine Dateien erstellt.<br>Alle erzeugten PDFs erscheinen automatisch hier.</div>`;
      return;
    }

    list.innerHTML = state.history
      .map((it) => {
        const isPdf = !it.is_dir && it.name.toLowerCase().endsWith(".pdf");
        const forwardBtns = isPdf && it.exists
          ? `
            <button class="btn btn-ghost btn-sm" data-hist-send="viewer" data-hist-path="${escapeHtml(it.path)}">Viewer</button>
            <button class="btn btn-ghost btn-sm" data-hist-send="compress" data-hist-path="${escapeHtml(it.path)}">Komprimieren</button>
            <button class="btn btn-ghost btn-sm" data-hist-send="pages" data-hist-path="${escapeHtml(it.path)}">Seiten</button>
          `
          : "";
        return `
          <div class="history-item">
            <div class="history-item-top">
              <span class="history-item-name" title="${escapeHtml(it.path)}">${escapeHtml(it.name)}</span>
              <span class="chip chip-doc">${escapeHtml(it.tool)}</span>
            </div>
            <div class="history-item-meta">
              <span>${escapeHtml(it.timestamp)}</span>
              <span>·</span>
              <span>${escapeHtml(it.size_formatted)}</span>
              ${it.detail ? `<span>· ${escapeHtml(it.detail)}</span>` : ""}
            </div>
            <div class="history-item-btns">
              <button class="btn btn-secondary btn-sm" data-open-path="${escapeHtml(it.path)}" ${it.exists ? "" : "disabled"}>Öffnen</button>
              <button class="btn btn-ghost btn-sm" data-reveal-path="${escapeHtml(it.path)}" ${it.exists ? "" : "disabled"}>Ordner</button>
              ${forwardBtns}
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshHistory() {
    if (!api()) return;
    try {
      const res = await api().get_history();
      if (res && res.ok) renderHistory(res.items);
    } catch (_) {}
  }

  // =========================================================================
  // TOOL 1: CONVERT
  // =========================================================================
  function addConvertFiles(inspectedList) {
    if (!inspectedList || !inspectedList.length) return;
    let added = 0;
    const existing = new Set(state.convertItems.map((x) => x.path.toLowerCase()));
    for (const f of inspectedList) {
      if (existing.has(f.path.toLowerCase())) continue;
      state.convertItems.push({ id: nextId("conv"), ...f, status: "ready", result: null, error: null });
      existing.add(f.path.toLowerCase());
      added++;
    }
    renderConvert();
    if (added > 0) toast(`${added} ${added === 1 ? "Datei" : "Dateien"} hinzugefügt.`, "info");
  }

  function renderConvert() {
    updateTabBadges();
    const has = state.convertItems.length > 0;
    $("#convert-empty").classList.toggle("hidden", has);
    $("#convert-list-wrap").classList.toggle("hidden", !has);
    $("#btn-convert-clear").classList.toggle("hidden", !has);

    const doneItems = state.convertItems.filter((i) => i.status === "done" && i.result);
    $("#convert-ready-count").textContent = String(state.convertItems.length);
    $("#convert-done-count").textContent = String(doneItems.length);
    $("#btn-run-convert").disabled = !has || state.busy;
    $("#btn-send-to-merge").classList.toggle("hidden", doneItems.length === 0);
    $("#btn-send-convert-to-compress").classList.toggle("hidden", doneItems.length === 0);

    $("#convert-list").innerHTML = state.convertItems
      .map((item) => {
        const isDone = item.status === "done" && item.result;
        const isErr = item.status === "error";
        const isWork = item.status === "working";
        const pill = isWork
          ? `<span class="status-pill status-working">Konvertiere…</span>`
          : isDone
          ? `<span class="status-pill status-done">✓ PDF erstellt</span>`
          : isErr
          ? `<span class="status-pill status-error">Fehler</span>`
          : `<span class="status-pill status-ready">Bereit</span>`;

        const thumb = isDone && item.result.thumbnail
          ? `<div class="file-thumb-box clickable" data-preview-path="${escapeHtml(item.result.path)}"><img src="${item.result.thumbnail}" alt="" /></div>`
          : `<div class="file-thumb-box"><span class="ext-badge ${escapeHtml(item.badge)}">${escapeHtml(item.badge)}</span></div>`;

        const sub = isDone
          ? `${item.result.pages} S. · ${item.result.size_formatted} · ${escapeHtml(item.result.engine || "PDF")}`
          : isErr
          ? `<span style="color:var(--rose)">${escapeHtml(item.error)}</span>`
          : `${escapeHtml(item.category)} · ${item.size_formatted}`;

        const acts = isDone
          ? `<button class="btn btn-secondary btn-sm" data-open-path="${escapeHtml(item.result.path)}">Öffnen</button>
             <button class="btn btn-ghost btn-sm" data-reveal-path="${escapeHtml(item.result.path)}">Ordner</button>
             <button class="mini-btn danger-hover" data-remove-convert="${item.id}">×</button>`
          : `<button class="mini-btn danger-hover" data-remove-convert="${item.id}">×</button>`;

        return `<div class="file-row ${isDone ? "done" : ""} ${isErr ? "error" : ""}">
          ${thumb}
          <div class="file-meta">
            <div class="file-name" title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</div>
            <div class="file-sub">${pill}<span>${sub}</span></div>
          </div>
          <div class="file-actions">${acts}</div>
        </div>`;
      })
      .join("");
  }

  async function runConvert() {
    if (!api() || state.busy || !state.convertItems.length) return;
    state.busy = true;
    state.convertItems.forEach((it) => { it.status = "working"; it.error = null; });
    $("#convert-progress-card").classList.remove("hidden");
    $("#convert-progress-bar").style.width = "6%";
    $("#convert-progress-pct").textContent = "0 %";
    renderConvert();
    try {
      await api().start_convert(state.convertItems.map((it) => ({ id: it.id, path: it.path })), state.convertOptions);
    } catch (err) {
      state.busy = false;
      state.convertItems.forEach((it) => { if (it.status === "working") it.status = "ready"; });
      $("#convert-progress-card").classList.add("hidden");
      renderConvert();
      toast(`Konvertierung fehlgeschlagen: ${err?.message || err}`, "error");
    }
  }

  // =========================================================================
  // TOOL 2: MERGE
  // =========================================================================
  function addMergeItems(pdfInfos) {
    if (!pdfInfos || !pdfInfos.length) return;
    for (const info of pdfInfos) {
      state.mergeItems.push({
        id: nextId("mrg"),
        path: info.path,
        name: info.name,
        size: info.size,
        size_formatted: info.size_formatted,
        pages: info.pages || 1,
        thumbnail: info.thumbnail || "",
        rotation: 0,
        page_range: "",
      });
    }
    state.mergeLastResult = null;
    renderMerge();
    toast(`${pdfInfos.length} ${pdfInfos.length === 1 ? "PDF" : "PDFs"} zum Zusammenführen geladen.`, "info");
  }

  function renderMerge() {
    updateTabBadges();
    const has = state.mergeItems.length > 0;
    $("#merge-empty").classList.toggle("hidden", has);
    $("#merge-content").classList.toggle("hidden", !has);
    $("#merge-bar").classList.toggle("hidden", !has);
    $("#merge-tools").classList.toggle("hidden", !has);

    const grid = $("#merge-grid");
    grid.classList.toggle("list-mode", state.mergeListView);
    $("#btn-merge-view").textContent = state.mergeListView ? "Karten" : "Liste";

    const totalPages = state.mergeItems.reduce((s, x) => s + (x.pages || 0), 0);
    $("#merge-file-count").textContent = String(state.mergeItems.length);
    $("#merge-page-count").textContent = String(totalPages);
    $("#btn-run-merge").disabled = !has || state.busy;

    const banner = $("#merge-result-banner");
    if (state.mergeLastResult) {
      banner.classList.remove("hidden");
      $("#merge-result-title").textContent = `${state.mergeLastResult.name} erstellt`;
      $("#merge-result-meta").textContent = `${state.mergeLastResult.pages} Seiten · ${state.mergeLastResult.size_formatted}`;
    } else {
      banner.classList.add("hidden");
    }

    grid.innerHTML = state.mergeItems
      .map((item, idx) => `
        <div class="merge-card" draggable="true" data-card-id="${item.id}">
          <div class="merge-card-top">
            <span class="order-badge">#${idx + 1}</span>
            <button class="mini-btn danger-hover" data-remove-merge="${item.id}">×</button>
          </div>
          <div class="merge-card-thumb">
            ${item.thumbnail ? `<img src="${item.thumbnail}" alt="" style="transform:rotate(${item.rotation}deg);" draggable="false" />` : `<span class="ext-badge PDF">PDF</span>`}
            <button class="thumb-zoom-btn" data-preview-path="${escapeHtml(item.path)}" data-preview-rot="${item.rotation}" title="Vorschau">
              <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
            </button>
          </div>
          <div class="merge-card-info">
            <div class="merge-card-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</div>
            <div class="merge-card-sub">${item.pages} S. · ${item.size_formatted}${item.rotation ? `<span class="rot-badge">${item.rotation}°</span>` : ""}</div>
          </div>
          <input type="text" class="merge-range-input" data-range-id="${item.id}" value="${escapeHtml(item.page_range)}" placeholder="Seiten: Alle (z. B. 1-3, 5)" />
          <div class="merge-card-controls">
            <div style="display:flex; gap:4px;">
              <button class="mini-btn" data-move-merge="${item.id}" data-dir="-1" ${idx === 0 ? "disabled" : ""}>←</button>
              <button class="mini-btn" data-move-merge="${item.id}" data-dir="1" ${idx === state.mergeItems.length - 1 ? "disabled" : ""}>→</button>
            </div>
            <button class="mini-btn" data-rotate-merge="${item.id}" title="90° drehen">↻</button>
          </div>
        </div>
      `)
      .join("");

    $$(".merge-card").forEach((card) => {
      card.addEventListener("dragstart", (e) => {
        if (e.target && e.target.tagName === "INPUT") { e.preventDefault(); return; }
        state.dragCardId = card.dataset.cardId;
        card.classList.add("dragging");
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/x-pdf-card-id", state.dragCardId);
      });
      card.addEventListener("dragend", () => {
        state.dragCardId = null;
        $$(".merge-card").forEach((c) => c.classList.remove("dragging", "drag-over"));
      });
      card.addEventListener("dragover", (e) => {
        if (!state.dragCardId || state.dragCardId === card.dataset.cardId) return;
        e.preventDefault();
        card.classList.add("drag-over");
      });
      card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
      card.addEventListener("drop", (e) => {
        if (!state.dragCardId) return;
        e.preventDefault();
        e.stopPropagation();
        const f = state.mergeItems.findIndex((x) => x.id === state.dragCardId);
        const t = state.mergeItems.findIndex((x) => x.id === card.dataset.cardId);
        if (f !== -1 && t !== -1 && f !== t) {
          const [m] = state.mergeItems.splice(f, 1);
          state.mergeItems.splice(t, 0, m);
          state.dragCardId = null;
          renderMerge();
        }
      });
    });
  }

  async function runMerge() {
    if (!api() || state.busy || !state.mergeItems.length) return;
    state.busy = true;
    $("#btn-run-merge").disabled = true;
    $("#btn-run-merge").textContent = "Kombiniere…";
    try {
      await api().start_merge(
        state.mergeItems.map((it) => ({ path: it.path, rotation: it.rotation, page_range: it.page_range, label: it.name.replace(/\.pdf$/i, "") })),
        $("#merge-output-name").value.trim() || "Kombiniertes_Dokument",
        $("#merge-bookmarks").checked
      );
    } catch (err) {
      state.busy = false;
      renderMerge();
      toast(`Zusammenführen fehlgeschlagen: ${err?.message || err}`, "error");
    }
  }

  // =========================================================================
  // TOOL 3: SEITEN-STUDIO (Page-Level Visual Reorder, Delete, Insert & Split)
  // =========================================================================
  async function loadPagesTool(pdfPath) {
    if (!api() || !pdfPath) return;
    toast("Lade Einzelseiten…", "info", 1800);
    const res = await api().inspect_pdf_pages(pdfPath);
    if (!res || !res.ok) {
      toast(res?.error || "Konnte PDF nicht laden", "error");
      return;
    }
    state.pagesDoc = {
      ...res.data,
      pages: res.data.pages.map((p) => ({ ...p, uid: nextId("pg"), selected: false, is_inserted: false })),
    };
    $("#pages-output-name").value = `${res.data.stem}_bearbeitet`;
    renderPagesTool();
  }

  function insertPagesIntoStudio(newPages, toastLabel = "") {
    if (!state.pagesDoc || !newPages || !newPages.length) return;
    const arr = state.pagesDoc.pages;
    // Insert right after the last selected page; if none selected, append at end
    let insertAt = arr.length;
    for (let i = arr.length - 1; i >= 0; i--) {
      if (arr[i].selected) {
        insertAt = i + 1;
        break;
      }
    }
    // Clear previous selection and highlight newly inserted pages so they're easy to spot & drag
    arr.forEach((p) => (p.selected = false));
    const prepared = newPages.map((p) => ({
      ...p,
      uid: nextId("pg"),
      selected: false,
      is_inserted: true,
    }));
    arr.splice(insertAt, 0, ...prepared);
    renderPagesTool();
    const posText = insertAt < arr.length - prepared.length ? `nach Position #${insertAt}` : "am Ende";
    toast(
      toastLabel || `✓ ${prepared.length} ${prepared.length === 1 ? "Seite" : "Seiten"} ${posText} eingefügt!`,
      "success"
    );
  }

  async function insertPagesFromPaths(paths) {
    if (!api() || !paths || !paths.length) return;
    if (!state.pagesDoc) {
      // If studio is still empty, load the first PDF (or convert first file)
      const res = await api().inspect_pages_from_paths(paths);
      if (!res || !res.ok || !res.pages.length) {
        toast(res?.error || "Datei konnte nicht geladen werden", "error");
        return;
      }
      const first = res.pages[0];
      state.pagesDoc = {
        path: first.source_path,
        name: first.source_name,
        stem: first.source_name.replace(/\.[^.]+$/, ""),
        size_formatted: `${res.pages.length} Seiten`,
        pages: res.pages.map((p) => ({ ...p, uid: nextId("pg"), selected: false, is_inserted: false })),
      };
      $("#pages-output-name").value = `${state.pagesDoc.stem}_bearbeitet`;
      renderPagesTool();
      return;
    }
    toast("Bereite neue Seiten vor…", "info", 1600);
    const res = await api().inspect_pages_from_paths(paths);
    if (!res || !res.ok || !res.pages.length) {
      toast(res?.error || "Keine unterstützten Seiten gefunden", "error");
      return;
    }
    insertPagesIntoStudio(res.pages);
  }

  function renderPagesTool() {
    const doc = state.pagesDoc;
    const has = Boolean(doc && doc.pages.length > 0);
    $("#pages-empty").classList.toggle("hidden", has);
    $("#pages-grid").classList.toggle("hidden", !has);
    $("#pages-select-tools").classList.toggle("hidden", !has);
    $("#btn-pages-insert").classList.toggle("hidden", !has);
    $("#btn-pages-add-blank").classList.toggle("hidden", !has);
    $("#pages-tip-bar").classList.toggle("hidden", !has);
    $("#pages-file-label").textContent = doc ? `${doc.name} (${doc.size_formatted})` : "";

    const selCount = has ? doc.pages.filter((p) => p.selected).length : 0;
    $("#pages-total-count").textContent = has ? String(doc.pages.length) : "0";
    $("#pages-selected-count").textContent = String(selCount);
    $("#btn-pages-save-all").disabled = !has || state.busy;
    $("#btn-pages-extract-sel").disabled = selCount === 0 || state.busy;
    $("#btn-pages-split").disabled = !has || state.busy;
    if (!has) return;

    $("#pages-grid").innerHTML = doc.pages
      .map((pg, idx) => {
        const isFirst = idx === 0;
        const isLast = idx === doc.pages.length - 1;
        const badgeRight = pg.is_blank
          ? `<span class="inserted-badge">Leerseite</span>`
          : pg.is_inserted
          ? `<span class="inserted-badge" title="${escapeHtml(pg.source_name || "")}">Neu · S.${pg.page_num}</span>`
          : `<span class="muted" style="font-size:10.5px;">Orig. S.${pg.page_num}</span>`;

        const thumbInner = pg.is_blank
          ? `<div class="blank-page-preview"><span>A4</span><span style="font-weight:500;font-size:10px;">Leerseite</span></div>`
          : `<img src="${pg.thumbnail}" alt="Seite ${pg.page_num}" style="transform:rotate(${pg.rotation}deg);" draggable="false" />`;

        return `
          <div class="page-tile ${pg.selected ? "selected" : ""} ${pg.is_inserted ? "inserted" : ""}" draggable="true" data-page-uid="${pg.uid}" title="${escapeHtml(pg.source_name || "")}">
            <div class="merge-card-top">
              <span class="order-badge">#${idx + 1}</span>
              ${badgeRight}
            </div>
            <div class="merge-card-thumb" data-toggle-page="${pg.uid}" title="Klicken zum Markieren (neue Seiten werden dahinter eingefügt)">
              ${thumbInner}
            </div>
            <div class="merge-card-controls">
              <div style="display:flex; gap:3px;">
                <button class="mini-btn" data-move-page="${pg.uid}" data-dir="-1" ${isFirst ? "disabled" : ""} title="Nach vorne">←</button>
                <button class="mini-btn" data-move-page="${pg.uid}" data-dir="1" ${isLast ? "disabled" : ""} title="Nach hinten">→</button>
              </div>
              <div style="display:flex; gap:3px;">
                <button class="mini-btn" data-rot-page="${pg.uid}" title="90° drehen">↻</button>
                <button class="mini-btn" data-dup-page="${pg.uid}" title="Seite duplizieren">⧉</button>
                <button class="mini-btn danger-hover" data-del-page="${pg.uid}" title="Seite entfernen">×</button>
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    $$(".page-tile").forEach((tile) => {
      tile.addEventListener("dragstart", (e) => {
        state.dragPageUid = tile.dataset.pageUid;
        tile.classList.add("dragging");
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/x-pdf-page-uid", state.dragPageUid);
      });
      tile.addEventListener("dragend", () => {
        state.dragPageUid = null;
        $$(".page-tile").forEach((t) => t.classList.remove("dragging", "drag-over"));
      });
      tile.addEventListener("dragover", (e) => {
        if (!state.dragPageUid || state.dragPageUid === tile.dataset.pageUid) return;
        e.preventDefault();
        tile.classList.add("drag-over");
      });
      tile.addEventListener("dragleave", () => tile.classList.remove("drag-over"));
      tile.addEventListener("drop", (e) => {
        if (!state.dragPageUid || !state.pagesDoc) return;
        e.preventDefault();
        e.stopPropagation();
        const arr = state.pagesDoc.pages;
        const f = arr.findIndex((p) => p.uid === state.dragPageUid);
        const t = arr.findIndex((p) => p.uid === tile.dataset.pageUid);
        if (f !== -1 && t !== -1 && f !== t) {
          const [moved] = arr.splice(f, 1);
          arr.splice(t, 0, moved);
          state.dragPageUid = null;
          renderPagesTool();
        }
      });
    });
  }

  // =========================================================================
  // TOOL 4: COMPRESS
  // =========================================================================
  function addCompressItems(pdfInfos) {
    if (!pdfInfos || !pdfInfos.length) return;
    let added = 0;
    const existing = new Set(state.compressItems.map((x) => x.path.toLowerCase()));
    for (const info of pdfInfos) {
      if (existing.has(info.path.toLowerCase())) continue;
      state.compressItems.push({ id: nextId("cmp"), ...info, status: "ready", result: null, error: null });
      existing.add(info.path.toLowerCase());
      added++;
    }
    renderCompress();
    if (added > 0) toast(`${added} ${added === 1 ? "PDF" : "PDFs"} zum Komprimieren geladen.`, "info");
  }

  function applyPresetToSliders(presetKey) {
    state.compressPreset = presetKey;
    $$(".preset-card").forEach((c) => c.classList.toggle("active", c.dataset.preset === presetKey));
    const p = state.compressPresetsMeta[presetKey];
    if (!p) return;
    $("#rng-dpi").value = String(p.target_dpi);
    $("#lbl-dpi").textContent = `${p.target_dpi} DPI`;
    $("#rng-quality").value = String(p.jpeg_quality);
    $("#lbl-quality").textContent = `${p.jpeg_quality} %`;
    $("#chk-scrub").checked = !!p.scrub_metadata;
    $("#chk-grayscale").checked = !!p.grayscale;
    $("#chk-rasterize").checked = !!p.rasterize;
  }

  function renderCompress() {
    updateTabBadges();
    const has = state.compressItems.length > 0;
    $("#compress-empty").classList.toggle("hidden", has);
    $("#compress-list-wrap").classList.toggle("hidden", !has);
    $("#btn-compress-clear").classList.toggle("hidden", !has);
    $("#btn-run-compress").disabled = !has || state.busy;

    const doneItems = state.compressItems.filter((x) => x.status === "done" && x.result);
    const banner = $("#compress-summary-banner");
    if (doneItems.length > 0) {
      const o = doneItems.reduce((s, x) => s + x.result.original_size, 0);
      const n = doneItems.reduce((s, x) => s + x.result.compressed_size, 0);
      const sv = Math.max(0, o - n);
      const pct = o > 0 ? ((sv / o) * 100).toFixed(1).replace(".", ",") : "0";
      banner.classList.remove("hidden");
      $("#savings-before").textContent = formatBytes(o);
      $("#savings-after").textContent = formatBytes(n);
      $("#savings-pct-pill").textContent = `-${pct} %`;
      $("#savings-delta-text").textContent = `${formatBytes(sv)} gespart`;
    } else {
      banner.classList.add("hidden");
    }

    $("#compress-list").innerHTML = state.compressItems
      .map((item) => {
        const isDone = item.status === "done" && item.result;
        const isErr = item.status === "error";
        const isWork = item.status === "working";
        const thumbSrc = (isDone && item.result.thumbnail) || item.thumbnail;
        const thumbPath = isDone ? item.result.path : item.path;
        const thumb = thumbSrc
          ? `<div class="file-thumb-box clickable" data-preview-path="${escapeHtml(thumbPath)}"><img src="${thumbSrc}" alt="" /></div>`
          : `<div class="file-thumb-box"><span class="ext-badge PDF">PDF</span></div>`;

        let sub = `<span class="status-pill status-ready">Bereit</span><span>${item.size_formatted} · ${item.pages} S.</span>`;
        if (isWork) sub = `<span class="status-pill status-working">Komprimiere…</span>`;
        else if (isErr) sub = `<span class="status-pill status-error">Fehler</span><span style="color:var(--rose)">${escapeHtml(item.error)}</span>`;
        else if (isDone) {
          const r = item.result;
          const pctStr = r.saved_percent > 0 ? `-${String(r.saved_percent).replace(".", ",")} %` : "Bereits optimal";
          sub = `<span class="size-delta"><span>${r.original_size_formatted}</span>→<span class="emerald-text">${r.compressed_size_formatted}</span></span>
                 <span class="delta-badge ${r.saved_percent > 0 ? "" : "neutral"}">${pctStr}</span>`;
        }

        const acts = isDone
          ? `<button class="btn btn-secondary btn-sm" data-open-path="${escapeHtml(item.result.path)}">Öffnen</button>
             <button class="btn btn-ghost btn-sm" data-reveal-path="${escapeHtml(item.result.path)}">Ordner</button>
             <button class="mini-btn danger-hover" data-remove-compress="${item.id}">×</button>`
          : `<button class="mini-btn danger-hover" data-remove-compress="${item.id}">×</button>`;

        return `<div class="file-row ${isDone ? "done" : ""} ${isErr ? "error" : ""}">
          ${thumb}
          <div class="file-meta"><div class="file-name">${escapeHtml(item.name)}</div><div class="file-sub">${sub}</div></div>
          <div class="file-actions">${acts}</div>
        </div>`;
      })
      .join("");
  }

  async function runCompress() {
    if (!api() || state.busy || !state.compressItems.length) return;
    state.busy = true;
    state.compressItems.forEach((it) => { it.status = "working"; it.error = null; });
    $("#compress-progress-card").classList.remove("hidden");
    $("#compress-progress-bar").style.width = "6%";
    renderCompress();
    try {
      const res = await api().start_compress(
        state.compressItems.map((it) => ({ id: it.id, path: it.path })),
        state.compressPreset,
        {
          target_dpi: parseInt($("#rng-dpi").value, 10),
          jpeg_quality: parseInt($("#rng-quality").value, 10),
          scrub_metadata: $("#chk-scrub").checked,
          grayscale: $("#chk-grayscale").checked,
          rasterize: $("#chk-rasterize").checked,
        }
      );
      if (!res || !res.ok) {
        state.busy = false;
        state.compressItems.forEach((it) => { if (it.status === "working") it.status = "ready"; });
        $("#compress-progress-card").classList.add("hidden");
        renderCompress();
      }
    } catch (err) {
      state.busy = false;
      state.compressItems.forEach((it) => { if (it.status === "working") it.status = "ready"; });
      $("#compress-progress-card").classList.add("hidden");
      renderCompress();
      toast(`Komprimierungs-Fehler: ${err?.message || err}`, "error");
    }
  }

  // =========================================================================
  // Shared Selectable PDF Text Layer & Reliable Copy (Strg+C / Floating Pill)
  // =========================================================================
  let _measureCtx = null;
  function getMeasureCtx() {
    if (!_measureCtx) {
      const c = document.createElement("canvas");
      _measureCtx = c.getContext("2d");
    }
    return _measureCtx;
  }

  function renderPdfTextLayer(layerEl, textLayer, pageWidthPt = 595, pageHeightPt = 842) {
    if (!layerEl) return;
    if (!Array.isArray(textLayer) || !textLayer.length) {
      layerEl.textContent = "";
      return;
    }
    const wPx = layerEl.clientWidth || layerEl.parentElement?.clientWidth || 0;
    const hPx = layerEl.clientHeight || layerEl.parentElement?.clientHeight || 0;
    if (wPx < 20 || hPx < 20) return;

    const ctx = getMeasureCtx();
    const pxScale = wPx / Math.max(pageWidthPt || 595, 1);
    const frag = document.createDocumentFragment();

    for (let i = 0; i < textLayer.length; i++) {
      const item = textLayer[i];
      if (!item || !item.t) continue;
      const boxH = item.h * hPx;
      const boxW = item.w * wPx;
      const rawFs = (item.s || 11) * pxScale;
      const fsPx = Math.max(4.5, Math.min(Math.max(boxH * 1.05, 5), rawFs));

      const sp = document.createElement("span");
      sp.className = "pdf-tl-span";
      sp.textContent = item.t;
      sp.style.left = `${(item.x * 100).toFixed(3)}%`;
      sp.style.top = `${(item.y * 100).toFixed(3)}%`;
      sp.style.height = `${(item.h * 100).toFixed(3)}%`;
      sp.style.fontSize = `${fsPx.toFixed(2)}px`;

      if (ctx && boxW > 1) {
        ctx.font = `${fsPx.toFixed(2)}px Arial, Helvetica, sans-serif`;
        const natW = ctx.measureText(item.t).width;
        if (natW > 0.5) {
          const sx = Math.max(0.35, Math.min(2.8, boxW / natW));
          sp.style.transform = `scaleX(${sx.toFixed(4)})`;
        }
      }
      frag.appendChild(sp);
      if (item.eol) {
        const br = document.createElement("br");
        br.className = "pdf-tl-br";
        frag.appendChild(br);
      }
    }
    layerEl.textContent = "";
    layerEl.appendChild(frag);
  }

  async function copyTextReliable(text, successMsg = "✓ Text in Zwischenablage kopiert!") {
    const clean = String(text ?? "");
    if (!clean) return false;
    let ok = false;
    if (api() && typeof api().copy_to_clipboard === "function") {
      try {
        const res = await api().copy_to_clipboard(clean);
        ok = Boolean(res && res.ok);
      } catch (_) {}
    }
    if (!ok && navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(clean);
        ok = true;
      } catch (_) {}
    }
    if (!ok) {
      try {
        ok = document.execCommand("copy");
      } catch (_) {}
    }
    if (ok) {
      if (successMsg) toast(successMsg, "success", 1800);
    } else {
      toast("Kopieren in Zwischenablage fehlgeschlagen.", "error", 2800);
    }
    return ok;
  }

  function hideCopyPill() {
    $("#pdf-copy-pill")?.classList.add("hidden");
  }

  function showCopyPillAt(clientX, clientY) {
    const pill = $("#pdf-copy-pill");
    if (!pill) return;
    const x = Math.max(84, Math.min(window.innerWidth - 84, clientX));
    const y = Math.max(48, Math.min(window.innerHeight - 16, clientY));
    pill.style.left = `${Math.round(x)}px`;
    pill.style.top = `${Math.round(y)}px`;
    pill.classList.remove("hidden");
  }

  function getActiveNonInputSelection() {
    const active = document.activeElement;
    if (active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA")) return null;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
    const text = sel.toString();
    if (!text || !text.trim()) return null;
    return { sel, text };
  }

  function isSelectionInSelectableArea(sel) {
    if (!sel || sel.rangeCount === 0) return false;
    const matchNode = (node) => {
      const el = node && (node.nodeType === 1 ? node : node.parentElement);
      return Boolean(el && el.closest && el.closest(".pdf-text-layer, .diff-lines"));
    };
    if (matchNode(sel.anchorNode) || matchNode(sel.focusNode)) return true;
    const common = sel.getRangeAt(0).commonAncestorContainer;
    if (matchNode(common)) return true;
    const el = common && (common.nodeType === 1 ? common : common.parentElement);
    return Boolean(el && el.querySelector && el.querySelector(".pdf-text-layer, .diff-lines"));
  }

  function positionCopyPillForSelection(fallbackX = null, fallbackY = null) {
    const info = getActiveNonInputSelection();
    if (!info || !isSelectionInSelectableArea(info.sel)) {
      hideCopyPill();
      return;
    }
    const rect = info.sel.getRangeAt(0).getBoundingClientRect();
    if (rect.width > 1 || rect.height > 1) {
      showCopyPillAt(rect.left + rect.width * 0.5, rect.top - 8);
    } else if (fallbackX !== null && fallbackY !== null) {
      showCopyPillAt(fallbackX, fallbackY - 10);
    }
  }

  function initGlobalTextCopy() {
    let mouseIsDown = false;
    let selTimer = null;

    const copyBtn = $("#btn-pdf-copy-pill");
    if (copyBtn) {
      copyBtn.addEventListener("mousedown", (e) => {
        // Keep current text selection intact when clicking the floating Copy button
        e.preventDefault();
      });
      copyBtn.addEventListener("click", async () => {
        const info = getActiveNonInputSelection();
        if (info) {
          await copyTextReliable(info.text);
        }
        hideCopyPill();
      });
    }

    document.addEventListener("mousedown", (e) => {
      if (e.target && e.target.closest && e.target.closest("#pdf-copy-pill")) return;
      mouseIsDown = true;
      hideCopyPill();
    });

    document.addEventListener("mouseup", (e) => {
      mouseIsDown = false;
      if (e.target && e.target.closest && e.target.closest("#pdf-copy-pill")) return;
      queueMicrotask(() => positionCopyPillForSelection(e.clientX, e.clientY));
    });

    document.addEventListener("selectionchange", () => {
      if (mouseIsDown) return;
      clearTimeout(selTimer);
      selTimer = setTimeout(() => positionCopyPillForSelection(), 120);
    });

    document.addEventListener("scroll", hideCopyPill, true);

    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "c" || e.key === "C")) {
        const info = getActiveNonInputSelection();
        if (info) {
          e.preventDefault();
          copyTextReliable(info.text);
          hideCopyPill();
        }
      }
    });
  }

  // =========================================================================
  // Preview Modal
  // =========================================================================
  async function openPreview(filePath, rotation = 0) {
    if (!api() || !filePath) return;
    state.modalFilePath = filePath;
    $("#modal-title").textContent = filePath.split(/[/\\]/).pop();
    $("#modal-subtitle").textContent = "Rendere Vorschau…";
    $("#modal-body").innerHTML = `<div class="muted" style="padding:48px;">Lade Seiten…</div>`;
    $("#preview-modal").classList.remove("hidden");

    const res = await api().get_pdf_preview(filePath, rotation);
    if (!res || !res.ok) {
      $("#modal-body").innerHTML = `<div style="padding:48px; color:var(--rose);">${escapeHtml(res?.error || "Fehler")}</div>`;
      return;
    }
    const d = res.data;
    $("#modal-subtitle").textContent = `${d.total_pages} ${d.total_pages === 1 ? "Seite" : "Seiten"} · Text direkt markierbar`;
    const body = $("#modal-body");
    body.innerHTML = d.pages
      .map(
        (pg, i) => `
          <div class="preview-page-wrap">
            <div class="pdf-selectable-stage">
              <img src="${pg.data_url}" alt="Seite ${pg.page}" draggable="false" data-preview-img-idx="${i}" />
              <div class="pdf-text-layer" data-preview-tl-idx="${i}"></div>
            </div>
            <span class="preview-page-num">Seite ${pg.page}</span>
          </div>
        `
      )
      .join("");

    d.pages.forEach((pg, i) => {
      const img = body.querySelector(`[data-preview-img-idx="${i}"]`);
      const tl = body.querySelector(`[data-preview-tl-idx="${i}"]`);
      if (!img || !tl || !pg.text_layer || !pg.text_layer.length) return;
      const syncLayer = () => renderPdfTextLayer(tl, pg.text_layer, pg.width_pt || pg.width || 595, pg.height_pt || pg.height || 842);
      if (img.complete && img.naturalWidth > 0) syncLayer();
      else img.addEventListener("load", syncLayer, { once: true });
      if (typeof ResizeObserver !== "undefined") {
        const ro = new ResizeObserver(() => {
          if (tl.clientWidth > 20) syncLayer();
        });
        ro.observe(img);
      }
    });
  }

  function closePreview() {
    hideCopyPill();
    $("#preview-modal").classList.add("hidden");
    state.modalFilePath = null;
  }

  // =========================================================================
  // Backend Async Event Receiver
  // =========================================================================
  window.__onBackendEvent = function (evt) {
    if (!evt || !evt.type) return;

    if (evt.history) renderHistory(evt.history);

    switch (evt.type) {
      case "files_dropped": {
        const tab = evt.tab || state.activeTab;
        if (evt.error) { toast(evt.error, "error"); return; }
        if (tab === "convert") addConvertFiles(evt.items);
        else if (tab === "merge") addMergeItems(evt.items);
        else if (tab === "compress") addCompressItems(evt.items);
        else if (tab === "viewer" && evt.raw_paths && evt.raw_paths[0] && window.PDFStudio.openInViewer) {
          window.PDFStudio.openInViewer(evt.raw_paths[0]);
        }
        else if (tab === "pages" && evt.raw_paths && evt.raw_paths.length) insertPagesFromPaths(evt.raw_paths);
        else if (window.PDFStudio && window.PDFStudio.handleProDrop) {
          window.PDFStudio.handleProDrop(tab, evt.raw_paths || []);
        }
        if (evt.skipped && evt.skipped > 0) {
          toast(`${evt.skipped} nicht unterstützte oder passwortgeschützte Datei(en) übersprungen.`, "info", 3800);
        }
        break;
      }

      case "convert_item_done": {
        const it = state.convertItems.find((x) => x.id === evt.id);
        if (it) {
          it.status = evt.ok ? "done" : "error";
          if (evt.ok) it.result = evt.result; else it.error = evt.error;
        }
        const pct = Math.round((evt.done / Math.max(evt.total, 1)) * 100);
        $("#convert-progress-bar").style.width = `${pct}%`;
        $("#convert-progress-pct").textContent = `${pct} %`;
        $("#convert-progress-text").textContent = evt.message || "";
        renderConvert();
        break;
      }

      case "convert_all_done": {
        state.busy = false;
        setTimeout(() => $("#convert-progress-card").classList.add("hidden"), 650);
        if (evt.cancelled) {
          state.convertItems.forEach((it) => { if (it.status === "working") it.status = "ready"; });
          renderConvert();
          return;
        }
        renderConvert();
        refreshHistory();
        if (evt.error) toast(evt.error, "error", 6500);
        else toast(evt.failed ? `${evt.succeeded} erstellt, ${evt.failed} Fehler.` : `✓ ${evt.succeeded} PDF(s) erfolgreich erstellt!`, evt.failed ? "error" : "success");
        break;
      }

      case "merge_done": {
        state.busy = false;
        $("#btn-run-merge").textContent = "Kombinierte PDF erstellen";
        $("#btn-run-merge").disabled = false;
        if (evt.cancelled) { renderMerge(); return; }
        if (evt.ok) {
          state.mergeLastResult = evt.result;
          toast(`✓ ${evt.result.name} (${evt.result.pages} Seiten) erstellt!`, "success");
          refreshHistory();
        } else {
          toast(`Fehler: ${evt.error}`, "error", 6500);
        }
        renderMerge();
        break;
      }

      case "compress_progress": {
        const pct = Math.round((evt.progress || 0) * 100);
        $("#compress-progress-bar").style.width = `${Math.max(5, pct)}%`;
        $("#compress-progress-pct").textContent = `${pct} %`;
        $("#compress-progress-text").textContent = evt.message || "Komprimiere…";
        break;
      }

      case "compress_item_done": {
        const it = state.compressItems.find((x) => x.id === evt.id);
        if (it) {
          it.status = evt.ok ? "done" : "error";
          if (evt.ok) it.result = evt.result; else it.error = evt.error;
        }
        renderCompress();
        break;
      }

      case "compress_all_done": {
        state.busy = false;
        setTimeout(() => $("#compress-progress-card").classList.add("hidden"), 650);
        if (evt.cancelled) {
          state.compressItems.forEach((it) => { if (it.status === "working") it.status = "ready"; });
          renderCompress();
          return;
        }
        renderCompress();
        refreshHistory();
        if (evt.error) toast(evt.error, "error", 6500);
        else toast(`✓ Komprimierung abgeschlossen (${evt.total_saved_formatted} gespart)!`, evt.failed ? "error" : "success");
        break;
      }

      default:
        if (window.PDFStudio && window.PDFStudio.handleProEvent) {
          window.PDFStudio.handleProEvent(evt);
        }
        if (window.PDFStudio && window.PDFStudio.handleViewerEvent) {
          window.PDFStudio.handleViewerEvent(evt);
        }
    }
  };

  // =========================================================================
  // External OS File Drag & Drop Curtain
  // =========================================================================
  let dragDepth = 0;
  function isExternalFileDrag(e) {
    if (state.dragCardId || state.dragPageUid) return false;
    const types = e.dataTransfer ? Array.from(e.dataTransfer.types || []) : [];
    return types.includes("Files");
  }

  document.addEventListener("dragenter", (e) => {
    if (!isExternalFileDrag(e)) return;
    e.preventDefault();
    dragDepth++;
    const [h] = TAB_META[state.activeTab] || ["Dateien ablegen"];
    $("#drop-overlay-title").textContent = h;
    $("#drop-overlay-sub").textContent = "Loslassen, um die Datei(en) direkt in dieses Tool zu laden";
    $("#global-drop-overlay").classList.remove("hidden");
  });
  document.addEventListener("dragover", (e) => {
    if (!isExternalFileDrag(e)) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
  });
  document.addEventListener("dragleave", (e) => {
    if (!isExternalFileDrag(e)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) $("#global-drop-overlay").classList.add("hidden");
  });
  document.addEventListener("drop", (e) => {
    if (!isExternalFileDrag(e)) return;
    e.preventDefault();
    dragDepth = 0;
    $("#global-drop-overlay").classList.add("hidden");
  });

  // =========================================================================
  // Event Wiring
  // =========================================================================
  async function pickForMode(mode) {
    if (!api()) return;
    try {
      const res = await api().pick_files(mode);
      if (!res) return;
      if (!res.ok) {
        if (res.error) toast(res.error, "error", 5500);
        return;
      }
      if (!res.items || !res.items.length) return;
      if (mode === "convert") addConvertFiles(res.items);
      else if (mode === "merge") addMergeItems(res.items);
      else if (mode === "compress") addCompressItems(res.items);
    } catch (err) {
      toast(`Dateiauswahl-Fehler: ${err?.message || err}`, "error", 5500);
    }
  }

  async function pickSinglePdf() {
    if (!api()) return null;
    try {
      const res = await api().pick_single_file("pdf");
      if (res && res.error) toast(res.error, "error", 5500);
      return res && res.ok ? res.path : null;
    } catch (err) {
      toast(`Dateiauswahl-Fehler: ${err?.message || err}`, "error", 5500);
      return null;
    }
  }

  function bindCoreEvents() {
    $$(".nav-btn").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

    $("#btn-toggle-sidebar")?.addEventListener("click", () => {
      document.body.classList.toggle("sidebar-collapsed");
    });

    $("#btn-theme").addEventListener("click", async () => {
      const next = state.theme === "dark" ? "light" : "dark";
      applyTheme(next);
      if (api()) await api().set_theme(next).catch(() => {});
    });

    const pickOutputDir = async () => {
      if (!api()) return;
      const res = await api().choose_output_dir();
      if (res && res.ok && res.output_dir) {
        updateOutputDirLabel(res.output_dir);
        toast(`Ausgabeordner: ${res.output_dir}`, "success");
      } else if (res && res.error) {
        toast(res.error, "error", 6500);
      }
    };
    const pickScanDir = async () => {
      if (!api()) return;
      const res = await api().choose_scan_dir();
      if (res && res.ok && res.scan_dir) {
        updateScanDirLabel(res.scan_dir);
        if (window.PDFStudio.setStagedScans) window.PDFStudio.setStagedScans(res.staged_scans || []);
        toast(`Scan-Ordner: ${res.scan_dir}`, "success");
      } else if (res && res.error) {
        toast(res.error, "error", 6500);
      }
    };

    $("#btn-output-dir").addEventListener("click", pickOutputDir);
    $("#btn-open-output").addEventListener("click", () => api() && api().open_output_dir());

    // Settings Modal
    $("#btn-settings").addEventListener("click", () => $("#settings-modal").classList.remove("hidden"));
    $("#btn-settings-close").addEventListener("click", () => $("#settings-modal").classList.add("hidden"));
    $("#settings-modal").addEventListener("click", (e) => { if (e.target.id === "settings-modal") $("#settings-modal").classList.add("hidden"); });
    $("#btn-set-output-choose").addEventListener("click", pickOutputDir);
    $("#btn-set-output-open").addEventListener("click", () => api() && api().open_output_dir());
    $("#btn-set-scan-choose").addEventListener("click", pickScanDir);
    $("#btn-set-scan-open").addEventListener("click", () => api() && api().open_scan_dir());
    $("#btn-scan-dir-inline")?.addEventListener("click", pickScanDir);
    $("#set-ask-save").addEventListener("change", async (e) => {
      state.askSaveLocation = e.target.checked;
      if (api()) {
        await api().update_settings({ ask_save_location: state.askSaveLocation });
        toast(state.askSaveLocation ? "Speicherort wird ab jetzt immer abgefragt." : "Dateien werden direkt im Ausgabeordner gespeichert.", "info");
      }
    });

    // History drawer
    $("#btn-history").addEventListener("click", () => {
      refreshHistory();
      $("#history-backdrop").classList.remove("hidden");
    });
    $("#btn-history-close").addEventListener("click", () => $("#history-backdrop").classList.add("hidden"));
    $("#history-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "history-backdrop") $("#history-backdrop").classList.add("hidden");
    });
    $("#btn-history-clear").addEventListener("click", async () => {
      if (!api()) return;
      const res = await api().clear_history();
      if (res && res.ok) renderHistory([]);
    });

    // Convert
    $("#btn-convert-add").addEventListener("click", () => pickForMode("convert"));
    $("#convert-empty").addEventListener("click", () => pickForMode("convert"));
    $("#btn-convert-clear").addEventListener("click", () => { if (!state.busy) { state.convertItems = []; renderConvert(); } });
    $("#btn-run-convert").addEventListener("click", runConvert);
    $$(".segmented[data-setting]").forEach((group) => {
      const key = group.dataset.setting;
      group.querySelectorAll(".seg-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          group.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          state.convertOptions[key] = key === "margin_mm" ? parseFloat(btn.dataset.val) : btn.dataset.val;
        });
      });
    });
    $("#btn-send-to-merge").addEventListener("click", () => {
      const pdfs = state.convertItems.filter((x) => x.status === "done" && x.result).map((x) => x.result);
      if (pdfs.length) { addMergeItems(pdfs); switchTab("merge"); }
    });
    $("#btn-send-convert-to-compress").addEventListener("click", () => {
      const pdfs = state.convertItems.filter((x) => x.status === "done" && x.result).map((x) => x.result);
      if (pdfs.length) { addCompressItems(pdfs); switchTab("compress"); }
    });

    // Merge
    $("#btn-merge-add").addEventListener("click", () => pickForMode("merge"));
    $("#merge-empty").addEventListener("click", () => pickForMode("merge"));
    $("#btn-merge-clear").addEventListener("click", () => { if (!state.busy) { state.mergeItems = []; state.mergeLastResult = null; renderMerge(); } });
    $("#btn-sort-az").addEventListener("click", () => { state.mergeItems.sort((a, b) => a.name.localeCompare(b.name, "de", { numeric: true })); renderMerge(); });
    $("#btn-sort-za").addEventListener("click", () => { state.mergeItems.sort((a, b) => b.name.localeCompare(a.name, "de", { numeric: true })); renderMerge(); });
    $("#btn-sort-rev").addEventListener("click", () => { state.mergeItems.reverse(); renderMerge(); });
    $("#btn-merge-view").addEventListener("click", () => { state.mergeListView = !state.mergeListView; renderMerge(); });
    $("#btn-run-merge").addEventListener("click", runMerge);
    $("#btn-merge-open").addEventListener("click", () => state.mergeLastResult && api().open_file(state.mergeLastResult.path));
    $("#btn-merge-reveal").addEventListener("click", () => state.mergeLastResult && api().reveal_file(state.mergeLastResult.path));
    $("#btn-merge-to-compress").addEventListener("click", () => {
      if (state.mergeLastResult) { addCompressItems([state.mergeLastResult]); switchTab("compress"); }
    });

    // Seiten-Studio
    const pickPages = async () => { const p = await pickSinglePdf(); if (p) loadPagesTool(p); };
    $("#btn-pages-pick").addEventListener("click", pickPages);
    $("#pages-empty").addEventListener("click", pickPages);
    $("#btn-pages-insert").addEventListener("click", async () => {
      if (!api() || !state.pagesDoc) return;
      const res = await api().pick_pages_to_insert();
      if (res && res.ok && res.pages && res.pages.length) {
        insertPagesIntoStudio(res.pages);
      } else if (res && res.error) {
        toast(res.error, "error");
      }
    });
    $("#btn-pages-add-blank").addEventListener("click", () => {
      if (!state.pagesDoc) return;
      insertPagesIntoStudio(
        [{ is_blank: true, source_name: "Leerseite (A4)", page_num: 1, orig_index: 0, rotation: 0, width_pt: 595.28, height_pt: 841.89 }],
        "✓ Leere A4-Seite eingefügt!"
      );
    });
    $("#btn-pages-sel-all").addEventListener("click", () => { state.pagesDoc?.pages.forEach((p) => (p.selected = true)); renderPagesTool(); });
    $("#btn-pages-sel-none").addEventListener("click", () => { state.pagesDoc?.pages.forEach((p) => (p.selected = false)); renderPagesTool(); });
    $("#btn-pages-sel-odd").addEventListener("click", () => { state.pagesDoc?.pages.forEach((p, i) => (p.selected = i % 2 === 0)); renderPagesTool(); });
    $("#btn-pages-sel-even").addEventListener("click", () => { state.pagesDoc?.pages.forEach((p, i) => (p.selected = i % 2 === 1)); renderPagesTool(); });
    $("#btn-pages-del-sel").addEventListener("click", () => {
      if (!state.pagesDoc) return;
      state.pagesDoc.pages = state.pagesDoc.pages.filter((p) => !p.selected);
      if (!state.pagesDoc.pages.length) state.pagesDoc = null;
      renderPagesTool();
    });
    $$("#split-mode-seg .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#split-mode-seg .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.splitMode = btn.dataset.split;
        $("#split-param-n").classList.toggle("hidden", state.splitMode !== "every_n");
        $("#split-param-ranges").classList.toggle("hidden", state.splitMode !== "ranges");
      });
    });
    const toPageSpec = (p) => ({
      source_path: p.source_path || state.pagesDoc.path,
      orig_index: p.orig_index,
      rotation: p.rotation || 0,
      is_blank: Boolean(p.is_blank),
      width_pt: p.width_pt || 595.28,
      height_pt: p.height_pt || 841.89,
    });
    $("#btn-pages-save-all").addEventListener("click", async () => {
      if (!state.pagesDoc || !api()) return;
      const btn = $("#btn-pages-save-all");
      btn.disabled = true;
      try {
        const specs = state.pagesDoc.pages.map(toPageSpec);
        const res = await api().save_edited_pages(state.pagesDoc.path, specs, $("#pages-output-name").value.trim());
        if (res && res.cancelled) return;
        if (res && res.ok) {
          toast(`✓ ${res.result.name} (${res.result.pages} Seiten) gespeichert!`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res?.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });
    $("#btn-pages-extract-sel").addEventListener("click", async () => {
      if (!state.pagesDoc || !api()) return;
      const btn = $("#btn-pages-extract-sel");
      btn.disabled = true;
      try {
        const specs = state.pagesDoc.pages.filter((p) => p.selected).map(toPageSpec);
        const res = await api().save_edited_pages(state.pagesDoc.path, specs, `${state.pagesDoc.stem}_Auszug`);
        if (res && res.cancelled) return;
        if (res && res.ok) {
          toast(`✓ ${res.result.pages} markierte Seiten als ${res.result.name} gespeichert!`, "success");
          refreshHistory();
        } else toast(res?.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });
    $("#btn-pages-split").addEventListener("click", async () => {
      if (!state.pagesDoc || !api()) return;
      const btn = $("#btn-pages-split");
      btn.disabled = true;
      try {
        const param = state.splitMode === "every_n" ? $("#split-every-n").value : $("#split-ranges-input").value;
        const res = await api().split_pdf(state.pagesDoc.path, state.splitMode, param);
        if (res && res.cancelled) return;
        if (res && res.ok) {
          toast(`✓ In ${res.result.count} PDF-Dateien aufgeteilt!`, "success");
          refreshHistory();
          api().reveal_file(res.result.folder);
        } else toast(res?.error || "Split fehlgeschlagen", "error");
      } finally { btn.disabled = false; }
    });

    // Compress
    $("#btn-compress-add").addEventListener("click", () => pickForMode("compress"));
    $("#compress-empty").addEventListener("click", () => pickForMode("compress"));
    $("#btn-compress-clear").addEventListener("click", () => { if (!state.busy) { state.compressItems = []; renderCompress(); } });
    $("#btn-run-compress").addEventListener("click", runCompress);
    $$(".preset-card").forEach((c) => c.addEventListener("click", () => applyPresetToSliders(c.dataset.preset)));
    $("#rng-dpi").addEventListener("input", (e) => ($("#lbl-dpi").textContent = `${e.target.value} DPI`));
    $("#rng-quality").addEventListener("input", (e) => ($("#lbl-quality").textContent = `${e.target.value} %`));

    // Delegated clicks
    document.addEventListener("click", async (e) => {
      const t = e.target.closest("[data-open-path],[data-reveal-path],[data-preview-path],[data-remove-convert],[data-remove-merge],[data-move-merge],[data-rotate-merge],[data-remove-compress],[data-toggle-page],[data-move-page],[data-rot-page],[data-dup-page],[data-del-page],[data-hist-send]");
      if (!t) return;

      if (t.dataset.openPath && api()) { api().open_file(t.dataset.openPath); return; }
      if (t.dataset.revealPath && api()) { api().reveal_file(t.dataset.revealPath); return; }
      if (t.dataset.previewPath) { openPreview(t.dataset.previewPath, parseInt(t.dataset.previewRot || "0", 10)); return; }
      if (t.dataset.removeConvert && !state.busy) { state.convertItems = state.convertItems.filter((x) => x.id !== t.dataset.removeConvert); renderConvert(); return; }
      if (t.dataset.removeMerge && !state.busy) { state.mergeItems = state.mergeItems.filter((x) => x.id !== t.dataset.removeMerge); renderMerge(); return; }
      if (t.dataset.moveMerge && !state.busy) {
        const i = state.mergeItems.findIndex((x) => x.id === t.dataset.moveMerge);
        const j = i + parseInt(t.dataset.dir, 10);
        if (i >= 0 && j >= 0 && j < state.mergeItems.length) {
          [state.mergeItems[i], state.mergeItems[j]] = [state.mergeItems[j], state.mergeItems[i]];
          renderMerge();
        }
        return;
      }
      if (t.dataset.rotateMerge && !state.busy) {
        const it = state.mergeItems.find((x) => x.id === t.dataset.rotateMerge);
        if (it) { it.rotation = (it.rotation + 90) % 360; renderMerge(); }
        return;
      }
      if (t.dataset.removeCompress && !state.busy) { state.compressItems = state.compressItems.filter((x) => x.id !== t.dataset.removeCompress); renderCompress(); return; }
      if (t.dataset.togglePage && state.pagesDoc) {
        const pg = state.pagesDoc.pages.find((p) => p.uid === t.dataset.togglePage);
        if (pg) { pg.selected = !pg.selected; renderPagesTool(); }
        return;
      }
      if (t.dataset.movePage && state.pagesDoc) {
        const arr = state.pagesDoc.pages;
        const i = arr.findIndex((p) => p.uid === t.dataset.movePage);
        const j = i + parseInt(t.dataset.dir, 10);
        if (i >= 0 && j >= 0 && j < arr.length) {
          [arr[i], arr[j]] = [arr[j], arr[i]];
          renderPagesTool();
        }
        return;
      }
      if (t.dataset.rotPage && state.pagesDoc) {
        const pg = state.pagesDoc.pages.find((p) => p.uid === t.dataset.rotPage);
        if (pg) { pg.rotation = (pg.rotation + 90) % 360; renderPagesTool(); }
        return;
      }
      if (t.dataset.dupPage && state.pagesDoc) {
        const idx = state.pagesDoc.pages.findIndex((p) => p.uid === t.dataset.dupPage);
        if (idx >= 0) {
          const copy = { ...state.pagesDoc.pages[idx], uid: nextId("pg"), selected: false };
          state.pagesDoc.pages.splice(idx + 1, 0, copy);
          renderPagesTool();
        }
        return;
      }
      if (t.dataset.delPage && state.pagesDoc) {
        state.pagesDoc.pages = state.pagesDoc.pages.filter((p) => p.uid !== t.dataset.delPage);
        if (!state.pagesDoc.pages.length) state.pagesDoc = null;
        renderPagesTool();
        return;
      }
      if (t.dataset.histSend && t.dataset.histPath) {
        const target = t.dataset.histSend;
        const p = t.dataset.histPath;
        $("#history-backdrop").classList.add("hidden");
        if (target === "viewer" && window.PDFStudio.openInViewer) {
          switchTab("viewer");
          window.PDFStudio.openInViewer(p);
        } else if (target === "compress") {
          const info = await api().inspect_single_pdf(p);
          if (info && info.ok) { addCompressItems([info.data]); switchTab("compress"); }
        } else if (target === "pages") {
          switchTab("pages");
          loadPagesTool(p);
        } else if (target === "annotate" && window.PDFStudio.loadAnnotateTool) {
          switchTab("annotate");
          window.PDFStudio.loadAnnotateTool(p);
        }
      }
    });

    document.addEventListener("input", (e) => {
      if (e.target?.dataset?.rangeId) {
        const it = state.mergeItems.find((x) => x.id === e.target.dataset.rangeId);
        if (it) it.page_range = e.target.value;
      }
    });

    // Modal & About
    $("#btn-modal-close").addEventListener("click", closePreview);
    $("#btn-modal-open").addEventListener("click", () => state.modalFilePath && api().open_file(state.modalFilePath));
    $("#preview-modal").addEventListener("click", (e) => { if (e.target.id === "preview-modal") closePreview(); });

    $("#btn-about-copyright").addEventListener("click", () => $("#about-modal").classList.remove("hidden"));
    $("#btn-about-close").addEventListener("click", () => $("#about-modal").classList.add("hidden"));
    $("#about-modal").addEventListener("click", (e) => { if (e.target.id === "about-modal") $("#about-modal").classList.add("hidden"); });

    // Disable browser context menu outside editable inputs; show sleek Copy pill if text is selected!
    document.addEventListener("contextmenu", (e) => {
      const tag = e.target && e.target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      e.preventDefault();
      const info = getActiveNonInputSelection();
      if (info) {
        showCopyPillAt(e.clientX, e.clientY - 8);
      }
    });

    initGlobalTextCopy();

    // Shortcuts
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closePreview();
        hideCopyPill();
        $("#history-backdrop").classList.add("hidden");
        $("#about-modal").classList.add("hidden");
        $("#settings-modal").classList.add("hidden");
      }
    });
  }

  // Expose shared Studio API for tools_pro.js
  window.PDFStudio = {
    state,
    api,
    $,
    $$,
    escapeHtml,
    formatBytes,
    toast,
    switchTab,
    openPreview,
    refreshHistory,
    pickSinglePdf,
    nextId,
    loadPagesTool,
    renderPdfTextLayer,
    copyTextReliable,
  };

  function applyBranding(branding) {
    const cr = (branding && branding.copyright) || "© 2026 OfficialMelock";
    const crFull = (branding && branding.copyright_full) || "© 2026 OfficialMelock · Alle Rechte vorbehalten";
    const ver = (branding && branding.version) || "2.0.0";
    const el = $("#sidebar-copyright-text");
    const btn = $("#btn-about-copyright");
    if (el) el.textContent = cr;
    if ($("#about-copyright-full")) $("#about-copyright-full").textContent = crFull;
    if ($("#about-version")) $("#about-version").textContent = `Version ${ver}`;

    // Keep copyright notice intact against casual DOM hiding/tampering
    if (btn && el && !btn.dataset.guarded) {
      btn.dataset.guarded = "1";
      const restore = () => {
        if (el.textContent !== cr) el.textContent = cr;
        if (btn.style.display === "none" || btn.style.visibility === "hidden" || btn.classList.contains("hidden")) {
          btn.style.display = "";
          btn.style.visibility = "";
          btn.classList.remove("hidden");
        }
      };
      new MutationObserver(restore).observe(btn, { attributes: true, childList: true, subtree: true, characterData: true });
    }
  }

  let _appInitialized = false;

  async function initApp() {
    if (_appInitialized) return;
    if (!api()) return;
    _appInitialized = true;

    bindCoreEvents();
    applyPresetToSliders("balanced");
    if (window.PDFStudio.initProTools) window.PDFStudio.initProTools();
    if (window.PDFStudio.initViewerEditor) window.PDFStudio.initViewerEditor();

    try {
      const res = await api().get_initial_state();
      if (res && res.ok) {
        applyTheme(res.settings.theme || "dark");
        if (window.PM_I18N && window.PM_I18N.applyInitialFromBackend) {
          window.PM_I18N.applyInitialFromBackend(res.settings.language, res.system_language);
        }
        updateOutputDirLabel(res.settings.output_dir || "");
        updateScanDirLabel(res.settings.scan_dir || "");
        state.askSaveLocation = Boolean(res.settings.ask_save_location);
        if ($("#set-ask-save")) $("#set-ask-save").checked = state.askSaveLocation;
        applyBranding(res.branding || null);
        if (window.PDFStudio.onViewerInitState) window.PDFStudio.onViewerInitState(res);

        // Load heavier secondary state asynchronously AFTER window & Page 1 have rendered!
        const loadDeferred = async () => {
          try {
            const def = await api().get_deferred_init_state();
            if (def && def.ok) {
              renderHistory(def.history || []);
              if (window.PDFStudio.onInitialState) window.PDFStudio.onInitialState(def);
              if (window.PDFStudio.onViewerDeferredState) window.PDFStudio.onViewerDeferredState(def);
            }
          } catch (dErr) {
            console.error("Deferred init error:", dErr);
          }
        };
        if (res.startup_pdf) {
          setTimeout(loadDeferred, 90);
        } else {
          loadDeferred();
        }
      }
    } catch (err) {
      console.error("Init error:", err);
      applyBranding(null);
    }
  }

  function scheduleInit() {
    if (_appInitialized) return;
    // Wait until ALL <script> tags (app.js, tools_pro.js, viewer_editor.js) have executed!
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", scheduleInit, { once: true });
      return;
    }
    const bridge = api();
    if (bridge && typeof bridge.get_initial_state === "function") {
      initApp();
    } else {
      window.addEventListener("pywebviewready", scheduleInit, { once: true });
    }
  }

  scheduleInit();
})();
