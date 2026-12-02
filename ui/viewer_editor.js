/* ==========================================================================
   PDF Manager Studio — Continuous-Scroll PDF Viewer, Full Interactive Editor
   & Windows Default PDF Viewer Registration Controller
   ========================================================================== */

(() => {
  "use strict";

  const S = window.PDFStudio;
  const { $, $$, api, escapeHtml, toast, refreshHistory, pickSinglePdf, nextId, switchTab } = S;

  const TOOL_HINTS = {
    select_text: "Markiere beliebigen Text direkt auf der PDF und kopiere ihn mit Strg+C oder über „Kopieren“.",
    edit_text: "Klicke auf einen beliebigen Text auf einer beliebigen Seite, um ihn direkt zu ändern oder zu entfernen.",
    add_text: "Klicke irgendwo auf eine Seite, um ein neues frei verschiebbares Textfeld hinzuzufügen.",
    edit_image: "Klicke auf ein vorhandenes Bild zum Ersetzen/Löschen – oder oben auf „+ Bild einfügen…“.",
    highlight: "Ziehe mit der Maus über eine Textstelle, um sie farbig zu markieren.",
    shape: "Ziehe mit der Maus auf einer Seite, um eine Form, Linie oder ein weißes Tipp-Ex-Feld aufzuziehen.",
    ink: "Halte die Maustaste gedrückt und zeichne oder unterstreiche direkt auf der PDF-Seite.",
    signature: "Wähle oben eine gespeicherte Unterschrift und klicke auf „+ Signatur platzieren“.",
    redact: "Ziehe mit der Maus über sensible Bereiche – beim Speichern wird der Inhalt unwiderruflich gelöscht.",
  };

  const v = {
    path: "",
    name: "",
    sizeFormatted: "",
    totalPages: 0,
    pageIndex: 0, // Currently most visible page in viewport
    zoom: 1.0,
    thumbsVisible: true,
    editMode: false,
    tool: "edit_text",
    bold: false,
    italic: false,

    // Per-page metadata & lazy render cache
    pagesMeta: [],        // [{ index, page_num, width_pt, height_pt, thumbnail, needs_ocr }]
    scannedPages: 0,
    ocrBusy: false,
    ocrReturnPage: 0,
    editorFonts: [],
    ocrLanguages: [],
    renderedZoom: {},     // pageIdx -> zoom level rendered
    renderingNow: new Map(), // pageIdx -> { token, zoom, elements }
    elementsLoaded: {},   // pageIdx -> boolean
    pageElements: {},     // pageIdx -> { textBlocks, imageBlocks, isScannedWithoutText, hasOcrLayer }
    textLayers: {},       // pageIdx -> selectable text spans array
    renderToken: 0,
    observer: null,
    saving: false,

    // Search
    searchMatches: [],
    searchCursor: -1,

    // Non-destructive staged edits & page operations
    edits: [],    // [{ uid, type, page, ... }]
    pageOps: [],  // [{ uid, op, page, angle? }]
    undoStack: [], // [{ kind: "edit"|"pageOp", uid }]
    savedSigs: [],

    // Active modal context
    editingTextBlock: null,
    editingExistingUid: null,
    editingTextPage: 0,
    addingTextPos: null,
    editingImgBlock: null,
    editingImgPage: 0,
  };

  // =========================================================================
  // Windows Default PDF Viewer Settings Controls
  // =========================================================================
  function renderDefaultPdfStatus(st) {
    const el = $("#set-default-pdf-status");
    const btn = $("#btn-set-default-pdf");
    if (!el || !st) return;
    if (st.is_default) {
      el.innerHTML = `<span class="emerald-text" style="font-weight:700;">✓ PDF Manager Studio ist dein Standard-PDF-Viewer!</span>`;
      if (btn) btn.textContent = "Windows-Apps öffnen";
    } else {
      el.textContent = `Aktueller Standard: ${st.current_name || "Nicht festgelegt"}`;
      if (btn) btn.textContent = "Als Standard festlegen";
    }
  }

  async function triggerRegisterDefaultPdf() {
    if (!api()) return;
    const res = await api().register_as_default_pdf_viewer(true);
    if (res && res.ok) {
      renderDefaultPdfStatus(res.status);
      toast(
        "✓ PDF Manager Studio registriert! Klicke in den geöffneten Windows-Einstellungen bei .pdf auf „Als Standard festlegen“.",
        "success",
        6500
      );
    } else {
      toast(`Registrierung fehlgeschlagen: ${res?.error || ""}`, "error");
    }
  }

  // =========================================================================
  // Continuous Multi-Page Stack & Lazy HiDPI Rendering
  // =========================================================================
  function getPageBox(pageIdx) {
    return document.querySelector(`.viewer-page-box[data-page-idx="${pageIdx}"]`);
  }

  function updateViewerHeader() {
    if (S.state.activeTab === "viewer" && v.path) {
      $("#topbar-heading").textContent = v.name;
      $("#topbar-sub").textContent = `${v.totalPages} ${v.totalPages === 1 ? "Seite" : "Seiten"} · ${v.sizeFormatted}`;
    }
  }

  function pushEdit(ed) {
    v.edits.push(ed);
    v.undoStack.push({ kind: "edit", uid: ed.uid });
  }

  function pushPageOp(pop) {
    v.pageOps.push(pop);
    v.undoStack.push({ kind: "pageOp", uid: pop.uid });
  }

  function removeEditByUid(uid) {
    v.edits = v.edits.filter((x) => x.uid !== uid);
    v.undoStack = v.undoStack.filter((u) => !(u.kind === "edit" && u.uid === uid));
  }

  async function openInViewer(pdfPath, focusOnly = false, skipConfirm = false) {
    if (!api() || !pdfPath) return;
    if (!skipConfirm && v.path && (v.edits.length || v.pageOps.length)) {
      if (!confirm("Du hast noch ungespeicherte Änderungen im Editor. Verwerfen und neue PDF öffnen?")) {
        return;
      }
    }
    $("#ed-text-modal")?.classList.add("hidden");
    $("#ed-img-modal")?.classList.add("hidden");

    const myToken = ++v.renderToken;
    const res = await api().open_viewer_pdf(pdfPath);
    if (myToken !== v.renderToken) return;
    if (!res || !res.ok) {
      toast(res?.error || "PDF konnte nicht geöffnet werden", "error");
      return;
    }
    const d = res.data;
    v.path = d.path;
    v.name = d.name;
    v.sizeFormatted = d.size_formatted;
    v.totalPages = d.total_pages;
    v.scannedPages = d.scanned_pages || 0;
    v.pageIndex = 0;
    v.zoom = 1.0;
    v.pagesMeta = d.thumbs || [];
    v.renderedZoom = {};
    v.renderingNow.clear();
    v.elementsLoaded = {};
    v.pageElements = {};
    v.textLayers = {};
    v.edits = [];
    v.pageOps = [];
    v.undoStack = [];
    v.searchMatches = [];
    v.searchCursor = -1;

    $("#viewer-empty").classList.add("hidden");
    $("#viewer-active").classList.remove("hidden");
    $("#v-page-total").textContent = String(d.total_pages);
    $("#v-page-input").max = String(d.total_pages);
    $("#v-page-input").value = "1";
    $("#v-zoom-label").textContent = "100 %";
    $("#v-search-input").value = "";
    updateSearchUI();
    updateScanCalloutUI();

    if (focusOnly) {
      document.body.classList.add("sidebar-collapsed");
    }

    updateViewerHeader();
    renderThumbnails(v.pagesMeta);
    buildContinuousPageStack();
    updatePendingUI();

    const scroller = $("#viewer-stage-scroll");
    if (scroller) scroller.scrollTop = 0;

    // Instant Page-1 paint from open_viewer_pdf payload (zero extra IPC round-trip!)
    if (d.first_page_data_url) {
      const box0 = getPageBox(0);
      if (box0) {
        const img0 = box0.querySelector(".viewer-page-img");
        const loader0 = box0.querySelector(".viewer-page-loading");
        if (img0) img0.src = d.first_page_data_url;
        if (loader0) loader0.classList.add("hidden");
        v.renderedZoom[0] = 1.0;
        if (Array.isArray(d.first_page_text_layer)) {
          v.textLayers[0] = d.first_page_text_layer;
          renderTextLayerForPage(0);
        }
      }
      if (v.editMode) ensurePageRendered(0, true);
    } else {
      await ensurePageRendered(0, v.editMode);
    }

    if (v.totalPages > 1) {
      ensurePageRendered(1, v.editMode);
      streamRemainingThumbnails(d.path, myToken);
    }
  }

  async function streamRemainingThumbnails(pdfPath, token) {
    if (!api() || v.totalPages <= 1) return;
    const limit = Math.min(v.totalPages, 120);
    const batchSize = 14;
    for (let start = 1; start < limit; start += batchSize) {
      await new Promise((r) => setTimeout(r, start === 1 ? 60 : 25));
      if (token !== v.renderToken || v.path !== pdfPath) return;
      try {
        const res = await api().render_viewer_thumbnails(pdfPath, start, Math.min(batchSize, limit - start));
        if (token !== v.renderToken || v.path !== pdfPath) return;
        if (!res || !res.ok || !res.data || !res.data.items) continue;
        for (const item of res.data.items) {
          if (v.pagesMeta[item.index]) v.pagesMeta[item.index].thumbnail = item.thumbnail;
          const slot = document.querySelector(`.v-thumb-item[data-v-thumb="${item.index}"]`);
          if (!slot || !item.thumbnail) continue;
          const existingImg = slot.querySelector("img");
          if (existingImg) {
            existingImg.src = item.thumbnail;
          } else {
            const ph = slot.querySelector(".v-thumb-placeholder");
            const img = document.createElement("img");
            img.src = item.thumbnail;
            img.alt = `Seite ${item.index + 1}`;
            if (ph) ph.replaceWith(img);
            else slot.prepend(img);
          }
        }
      } catch (_err) {
        return;
      }
    }
  }

  function isTextSelectionActive() {
    return !v.editMode || v.tool === "select_text";
  }

  function updateTextLayerInteractivity() {
    const inactive = !isTextSelectionActive();
    $$("#viewer-pages-stack .pdf-text-layer").forEach((el) => el.classList.toggle("inactive", inactive));
  }

  function renderTextLayerForPage(pageIdx) {
    const box = getPageBox(pageIdx);
    if (!box || !S.renderPdfTextLayer) return;
    const tl = box.querySelector(".pdf-text-layer");
    if (!tl) return;
    tl.classList.toggle("inactive", !isTextSelectionActive());
    const spans = v.textLayers[pageIdx];
    const meta = v.pagesMeta[pageIdx] || { width_pt: 595, height_pt: 842 };
    S.renderPdfTextLayer(tl, spans || [], meta.width_pt, meta.height_pt);
  }

  function buildContinuousPageStack() {
    if (v.observer) {
      v.observer.disconnect();
      v.observer = null;
    }
    const stack = $("#viewer-pages-stack");
    const drawTools = new Set(["highlight", "shape", "ink", "redact", "add_text"]);
    const crossCls = v.editMode && drawTools.has(v.tool) ? "crosshair" : "";
    const tlInactiveCls = isTextSelectionActive() ? "" : "inactive";

    stack.innerHTML = v.pagesMeta
      .map((meta) => {
        const wPx = Math.round(meta.width_pt * 1.18 * v.zoom);
        const hPx = Math.round(meta.height_pt * 1.18 * v.zoom);
        return `
          <div class="viewer-page-wrap" data-wrap-idx="${meta.index}">
            <div class="viewer-page-box ${crossCls}" data-page-idx="${meta.index}" style="width:${wPx}px; height:${hPx}px;">
              <div class="viewer-page-loading">Lade Seite ${meta.page_num}…</div>
              <img class="viewer-page-img" alt="Seite ${meta.page_num}" draggable="false" />
              <div class="viewer-layer viewer-search-layer"></div>
              <div class="pdf-text-layer ${tlInactiveCls}"></div>
              <div class="viewer-layer viewer-detect-layer"></div>
              <svg class="viewer-svg-layer viewer-ink-layer" viewBox="0 0 1000 1000" preserveAspectRatio="none"></svg>
              <div class="viewer-layer viewer-edits-layer"></div>
            </div>
            <span class="viewer-page-pill">Seite ${meta.page_num} / ${v.totalPages}</span>
          </div>
        `;
      })
      .join("");

    // Observe pages entering (or near) the viewport to lazy-render smoothly
    const scroller = $("#viewer-stage-scroll");
    v.observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const idx = parseInt(entry.target.dataset.pageIdx, 10);
            if (!Number.isNaN(idx)) ensurePageRendered(idx);
          }
        }
      },
      { root: scroller, rootMargin: "900px 0px", threshold: 0.01 }
    );
    $$(".viewer-page-box").forEach((box) => v.observer.observe(box));
  }

  function applyZoomToStack() {
    $("#v-zoom-label").textContent = `${Math.round(v.zoom * 100)} %`;
    const scroller = $("#viewer-stage-scroll");
    const activePage = v.pageIndex;
    const prevScrollRatio =
      scroller && scroller.scrollHeight > scroller.clientHeight
        ? scroller.scrollTop / Math.max(1, scroller.scrollHeight - scroller.clientHeight)
        : 0;

    v.renderedZoom = {};
    v.renderingNow.clear();
    v.renderToken++;

    // Pass 1: batch all DOM size writes before reading clientWidth (prevents layout thrashing!)
    for (const meta of v.pagesMeta) {
      const box = getPageBox(meta.index);
      if (!box) continue;
      box.style.width = `${Math.round(meta.width_pt * 1.18 * v.zoom)}px`;
      box.style.height = `${Math.round(meta.height_pt * 1.18 * v.zoom)}px`;
    }
    if (scroller && scroller.scrollHeight > scroller.clientHeight) {
      scroller.scrollTop = Math.round(prevScrollRatio * (scroller.scrollHeight - scroller.clientHeight));
    }
    // Pass 2: update text selection & edit overlays with new scale
    for (const meta of v.pagesMeta) {
      if (v.textLayers[meta.index]) renderTextLayerForPage(meta.index);
      renderEditsLayerForPage(meta.index);
    }

    // Re-render current page + immediate neighbors at crisp new DPI
    const targets = [activePage, activePage - 1, activePage + 1].filter((i) => i >= 0 && i < v.totalPages);
    targets.forEach((i) => ensurePageRendered(i, v.editMode));
  }

  async function ensurePageRendered(pageIdx, forceElements = false) {
    if (!api() || !v.path || pageIdx < 0 || pageIdx >= v.totalPages) return;
    const needElements = Boolean((v.editMode || forceElements) && !v.elementsLoaded[pageIdx]);
    if (v.renderedZoom[pageIdx] === v.zoom && !needElements) return;

    const existingReq = v.renderingNow.get(pageIdx);
    if (existingReq && existingReq.token === v.renderToken && existingReq.zoom === v.zoom && (!needElements || existingReq.elements)) {
      return;
    }

    const token = v.renderToken;
    const reqZoom = v.zoom;
    v.renderingNow.set(pageIdx, { token, zoom: reqZoom, elements: needElements });
    try {
      const res = await api().render_viewer_page(v.path, pageIdx, reqZoom, needElements);
      if (token !== v.renderToken || !res || !res.ok) return;
      const d = res.data;
      v.renderedZoom[pageIdx] = reqZoom;
      if (Array.isArray(d.text_layer)) {
        v.textLayers[pageIdx] = d.text_layer;
      }
      if (needElements) {
        v.elementsLoaded[pageIdx] = true;
        v.pageElements[pageIdx] = {
          textBlocks: d.text_blocks || [],
          imageBlocks: d.image_blocks || [],
          isScannedWithoutText: Boolean(d.is_scanned_without_text),
          hasOcrLayer: Boolean(d.has_ocr_layer),
        };
      }

      const box = getPageBox(pageIdx);
      if (!box) return;
      const img = box.querySelector(".viewer-page-img");
      const loader = box.querySelector(".viewer-page-loading");
      if (img) img.src = d.data_url;
      if (loader) loader.classList.add("hidden");

      renderTextLayerForPage(pageIdx);
      renderSearchHighlightsForPage(pageIdx);
      renderDetectLayerForPage(pageIdx);
      renderEditsLayerForPage(pageIdx);
      if (pageIdx === v.pageIndex) updateScanCalloutUI();
    } finally {
      const cur = v.renderingNow.get(pageIdx);
      if (cur && cur.token === token) v.renderingNow.delete(pageIdx);
    }
  }

  function scrollToPage(pageIdx, smooth = true) {
    const clamped = Math.max(0, Math.min(v.totalPages - 1, pageIdx));
    v.pageIndex = clamped;
    $("#v-page-input").value = String(clamped + 1);
    highlightActiveThumb();
    const wrap = document.querySelector(`.viewer-page-wrap[data-wrap-idx="${clamped}"]`);
    if (wrap) {
      wrap.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
    }
    ensurePageRendered(clamped);
    if (clamped + 1 < v.totalPages) ensurePageRendered(clamped + 1);
  }

  function syncVisiblePageOnScroll() {
    const scroller = $("#viewer-stage-scroll");
    if (!scroller || !v.totalPages) return;
    const scRect = scroller.getBoundingClientRect();
    const midY = scRect.top + scRect.height * 0.35;

    let bestIdx = v.pageIndex;
    let bestDist = Infinity;
    const boxes = $$(".viewer-page-box");
    for (const box of boxes) {
      const r = box.getBoundingClientRect();
      if (r.bottom < scRect.top || r.top > scRect.bottom) continue;
      const center = (r.top + r.bottom) * 0.5;
      const dist = Math.abs(center - midY);
      if (dist < bestDist) {
        bestDist = dist;
        bestIdx = parseInt(box.dataset.pageIdx, 10);
      }
    }

    if (bestIdx !== v.pageIndex && !Number.isNaN(bestIdx)) {
      v.pageIndex = bestIdx;
      $("#v-page-input").value = String(bestIdx + 1);
      highlightActiveThumb();
      updateScanCalloutUI();
    }
  }

  function renderThumbnails(thumbs) {
    const list = $("#viewer-thumbs-list");
    list.innerHTML = thumbs
      .map((t) => `
        <div class="v-thumb-item ${t.index === v.pageIndex ? "active" : ""}" data-v-thumb="${t.index}">
          ${t.thumbnail ? `<img src="${t.thumbnail}" alt="Seite ${t.page_num}" />` : `<div class="v-thumb-placeholder muted" style="height:90px;display:flex;align-items:center;justify-content:center;">S.${t.page_num}</div>`}
          <span>Seite ${t.page_num}</span>
        </div>
      `)
      .join("");
  }

  function highlightActiveThumb() {
    $$(".v-thumb-item").forEach((el) => {
      const idx = parseInt(el.dataset.vThumb, 10);
      const isAct = idx === v.pageIndex;
      el.classList.toggle("active", isAct);
      if (isAct) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }

  // =========================================================================
  // Full-Text Search
  // =========================================================================
  async function runSearch() {
    const q = $("#v-search-input").value.trim();
    if (!q || !v.path || !api()) {
      v.searchMatches = [];
      v.searchCursor = -1;
      updateSearchUI();
      renderAllSearchHighlights();
      return;
    }
    const res = await api().search_viewer_pdf(v.path, q);
    if (!res || !res.ok) return;
    v.searchMatches = res.data.matches || [];
    v.searchCursor = v.searchMatches.length ? 0 : -1;
    updateSearchUI();
    renderAllSearchHighlights();
    if (v.searchCursor >= 0) {
      scrollToPage(v.searchMatches[v.searchCursor].page, true);
    } else {
      toast(`Keine Treffer für „${q}“`, "info", 2000);
    }
  }

  function updateSearchUI() {
    const has = v.searchMatches.length > 0;
    $("#v-search-count").classList.toggle("hidden", !has);
    $("#btn-v-search-prev").classList.toggle("hidden", !has);
    $("#btn-v-search-next").classList.toggle("hidden", !has);
    if (has) $("#v-search-count").textContent = `${v.searchCursor + 1}/${v.searchMatches.length}`;
  }

  function renderSearchHighlightsForPage(pageIdx) {
    const box = getPageBox(pageIdx);
    if (!box) return;
    const layer = box.querySelector(".viewer-search-layer");
    if (!layer) return;
    const pageHits = v.searchMatches
      .map((m, idx) => ({ ...m, idx }))
      .filter((m) => m.page === pageIdx);
    layer.innerHTML = pageHits
      .map((m) => `
        <div class="v-search-hit ${m.idx === v.searchCursor ? "current" : ""}"
             style="left:${m.x_pct * 100}%; top:${m.y_pct * 100}%; width:${m.w_pct * 100}%; height:${m.h_pct * 100}%;"></div>
      `)
      .join("");
  }

  function renderAllSearchHighlights() {
    for (let i = 0; i < v.totalPages; i++) renderSearchHighlightsForPage(i);
  }

  // =========================================================================
  // Edit Mode Layers (Per-Page across entire continuous scroll!)
  // =========================================================================
  function updateScanCalloutUI() {
    const callout = $("#ed-scan-callout");
    if (!callout) return;
    const curEls = v.pageElements[v.pageIndex];
    const pageLooksScanned = curEls ? curEls.isScannedWithoutText : Boolean(v.pagesMeta[v.pageIndex]?.needs_ocr);
    const shouldShow = v.editMode && !v.ocrBusy && (v.scannedPages > 0 || pageLooksScanned);
    callout.classList.toggle("hidden", !shouldShow);
  }

  function setEditMode(on) {
    v.editMode = Boolean(on);
    $("#editor-toolbar").classList.toggle("hidden", !v.editMode);
    $("#btn-v-edit-label").textContent = v.editMode ? "Bearbeitung beenden" : "Bearbeiten";
    $("#btn-v-edit-toggle").classList.toggle("btn-accent-outline", v.editMode);
    $("#btn-v-edit-toggle").classList.toggle("btn-primary", !v.editMode);
    updateEditorToolUI();
    updateScanCalloutUI();
    if (v.editMode && v.path) {
      const targets = [v.pageIndex, v.pageIndex + 1, v.pageIndex - 1].filter((i) => i >= 0 && i < v.totalPages);
      targets.forEach((i) => ensurePageRendered(i, true));
    }
    renderAllDetectLayers();
    renderAllEditsLayers();
  }

  function updateEditorToolUI() {
    $$(".ed-tool-btn").forEach((b) => b.classList.toggle("active", b.dataset.edTool === v.tool));
    $("#ed-tool-hint").textContent = TOOL_HINTS[v.tool] || "";
    $("#ed-shape-kind").classList.toggle("hidden", v.tool !== "shape");
    $("#btn-ed-insert-img").classList.toggle("hidden", v.tool !== "edit_image");
    $("#ed-sig-select").classList.toggle("hidden", v.tool !== "signature");
    $("#btn-ed-place-sig").classList.toggle("hidden", v.tool !== "signature");

    const drawTools = new Set(["highlight", "shape", "ink", "redact", "add_text"]);
    const isCross = v.editMode && drawTools.has(v.tool);
    $$(".viewer-page-box").forEach((box) => box.classList.toggle("crosshair", isCross));
    updateTextLayerInteractivity();

    if (v.tool === "highlight") $("#ed-color").value = "#fde047";
    else if (v.tool === "ink") $("#ed-color").value = "#ef4444";
    else if (v.tool === "shape") $("#ed-color").value = "#6366f1";

    renderAllDetectLayers();
  }

  function updatePendingUI() {
    const total = v.edits.length + v.pageOps.length;
    const badge = $("#ed-pending-badge");
    badge.textContent = `${total} ${total === 1 ? "Änderung" : "Änderungen"}`;
    badge.classList.toggle("hidden", total === 0);
    $("#btn-ed-undo").disabled = total === 0;
    $("#btn-ed-save-copy").disabled = total === 0;
    $("#btn-ed-save-as").disabled = total === 0;
    $("#btn-ed-save-overwrite").disabled = total === 0;
  }

  function renderDetectLayerForPage(pageIdx) {
    const box = getPageBox(pageIdx);
    if (!box) return;
    const layer = box.querySelector(".viewer-detect-layer");
    if (!layer) return;
    if (!v.editMode) {
      layer.innerHTML = "";
      return;
    }

    const els = v.pageElements[pageIdx];
    if (!els) {
      layer.innerHTML = "";
      return;
    }

    if (v.tool === "edit_text") {
      const replacedIds = new Set(v.edits.filter((e) => e.type === "text_replace" && e.page === pageIdx).map((e) => e.block_id));
      layer.innerHTML = els.textBlocks
        .filter((b) => !replacedIds.has(b.id))
        .map((b) => {
          const tip = `Klicken zum Bearbeiten (${b.font_display || b.font_family || "Original"} · ${b.font_size} pt)`;
          return `
            <div class="v-detect-text" data-click-textblock="${b.id}" data-block-page="${pageIdx}" title="${escapeHtml(tip)}"
                 style="left:${b.x_pct * 100}%; top:${b.y_pct * 100}%; width:${b.w_pct * 100}%; height:${b.h_pct * 100}%;"></div>
          `;
        })
        .join("");
    } else if (v.tool === "edit_image") {
      const touchedIds = new Set(v.edits.filter((e) => (e.type === "image_delete" || e.type === "image_replace") && e.page === pageIdx).map((e) => e.block_id));
      layer.innerHTML = els.imageBlocks
        .filter((b) => !touchedIds.has(b.id))
        .map((b) => {
          const isScan = b.kind === "scan_region";
          const tip = isScan
            ? `Erkannter Bild-/Logobereich (${b.pixel_w}×${b.pixel_h}) – Klicken zum Ersetzen oder Löschen`
            : `Originalbild (${b.pixel_w}×${b.pixel_h}) – Klicken zum Ersetzen oder Löschen`;
          return `
            <div class="v-detect-img ${isScan ? "scan-region" : ""}" data-click-imgblock="${b.id}" data-block-page="${pageIdx}" title="${escapeHtml(tip)}"
                 style="left:${b.x_pct * 100}%; top:${b.y_pct * 100}%; width:${b.w_pct * 100}%; height:${b.h_pct * 100}%;"></div>
          `;
        })
        .join("");
    } else {
      layer.innerHTML = "";
    }
  }

  function renderAllDetectLayers() {
    for (let i = 0; i < v.totalPages; i++) renderDetectLayerForPage(i);
  }

  function renderEditsLayerForPage(pageIdx) {
    const box = getPageBox(pageIdx);
    if (!box) return;
    const layer = box.querySelector(".viewer-edits-layer");
    const svg = box.querySelector(".viewer-ink-layer");
    if (!layer || !svg) return;

    const pageEdits = v.edits.filter((e) => e.page === pageIdx);

    const svgParts = [];
    for (const ed of pageEdits) {
      if (ed.type === "ink" && ed.points && ed.points.length >= 2) {
        const dStr = ed.points
          .map((pt, i) => `${i === 0 ? "M" : "L"} ${(pt[0] * 1000).toFixed(1)} ${(pt[1] * 1000).toFixed(1)}`)
          .join(" ");
        svgParts.push(`<path d="${dStr}" fill="none" stroke="${escapeHtml(ed.color)}" stroke-width="${(ed.width || 2.5) * 1.4}" stroke-linecap="round" stroke-linejoin="round" />`);
      } else if (ed.type === "shape" && ed.shape_kind === "line") {
        svgParts.push(`<line x1="${(ed.x_pct * 1000).toFixed(1)}" y1="${(ed.y_pct * 1000).toFixed(1)}" x2="${((ed.x_pct + ed.w_pct) * 1000).toFixed(1)}" y2="${((ed.y_pct + ed.h_pct) * 1000).toFixed(1)}" stroke="${escapeHtml(ed.stroke_color)}" stroke-width="${(ed.stroke_width || 2) * 1.6}" stroke-linecap="round" />`);
      }
    }
    svg.innerHTML = svgParts.join("");

    const meta = v.pagesMeta[pageIdx];
    const pwPt = meta ? meta.width_pt : 595;
    const pxScale = (box.clientWidth || pwPt) / Math.max(pwPt, 1);

    layer.innerHTML = pageEdits
      .map((ed) => {
        const delBtn = v.editMode ? `<button class="ed-item-del" data-del-edit="${ed.uid}" title="Entfernen">×</button>` : "";
        const stylePos = `left:${ed.x_pct * 100}%; top:${ed.y_pct * 100}%; width:${ed.w_pct * 100}%; height:${ed.h_pct * 100}%;`;

        if (ed.type === "text_replace" || ed.type === "text_add") {
          const txt = ed.type === "text_replace" ? ed.new_text : ed.text;
          const fsPx = Math.max(7, (ed.font_size || 12) * pxScale);
          const fw = ed.bold ? "700" : "400";
          const fi = ed.italic ? "italic" : "normal";
          const fam = ed.css_family || "'Arial', sans-serif";
          const lh = ed.line_height || 1.22;
          const al = ed.align || "left";
          const bg = ed.type === "text_replace" ? (ed.bg_color || "#ffffff") : (ed.bg_color || "transparent");
          const canMove = ed.type === "text_add" && v.editMode;
          const isSingleLine = ed.type === "text_replace" && !String(txt).includes("\n") && !String(ed.orig_text || "").includes("\n");
          const maxWPct = Math.max(ed.w_pct * 100, (1 - ed.x_pct - 0.02) * 100);
          const posStyle =
            ed.type === "text_replace"
              ? `left:${ed.x_pct * 100}%; top:${ed.y_pct * 100}%; min-width:${ed.w_pct * 100}%; max-width:${maxWPct.toFixed(2)}%; min-height:${ed.h_pct * 100}%;${isSingleLine ? " width:max-content;" : ""}`
              : stylePos;
          const lhCss = isSingleLine ? "1.08" : String(lh);
          const resizeHtml = canMove ? `<div class="ed-resize-handle" data-resize-edit="${ed.uid}"></div>` : "";
          // IMPORTANT: Zero whitespace/newlines inside .ed-text-content because white-space:pre-wrap preserves them!
          return `<div class="ed-item ed-text-overlay ${ed.type === "text_replace" ? "replaced" : ""}" data-ed-uid="${ed.uid}" data-movable="${canMove ? "1" : "0"}" style="${posStyle} font-family:${escapeHtml(fam)}; font-size:${fsPx.toFixed(1)}px; line-height:${lhCss}; text-align:${al}; color:${escapeHtml(ed.color)}; font-weight:${fw}; font-style:${fi}; background:${escapeHtml(bg)};"><span class="ed-text-content">${escapeHtml(txt)}</span>${delBtn}${resizeHtml}</div>`;
        }
        if (ed.type === "image_add" || ed.type === "image_replace") {
          const canMove = v.editMode;
          return `
            <div class="ed-item ed-img-overlay" data-ed-uid="${ed.uid}" data-movable="${canMove ? "1" : "0"}" style="${stylePos}">
              <img src="${ed.image_data_url}" alt="" style="transform:rotate(${ed.rotation || 0}deg);" />
              ${delBtn}
              ${canMove ? `<div class="ed-resize-handle" data-resize-edit="${ed.uid}"></div>` : ""}
            </div>
          `;
        }
        if (ed.type === "image_delete") {
          return `<div class="ed-item ed-img-deleted" style="${stylePos}">Bild entfernt ${delBtn}</div>`;
        }
        if (ed.type === "highlight") {
          return `<div class="ed-item ed-highlight-overlay" style="${stylePos} background:${escapeHtml(ed.color)}; opacity:${ed.opacity || 0.36};">${delBtn}</div>`;
        }
        if (ed.type === "redact") {
          return `<div class="ed-item ed-redact-overlay" style="${stylePos}">${delBtn}</div>`;
        }
        if (ed.type === "shape" && ed.shape_kind !== "line") {
          if (ed.shape_kind === "whiteout") {
            return `<div class="ed-item" style="${stylePos} background:#ffffff; border:1px dashed rgba(148,163,184,0.6);">${delBtn}</div>`;
          }
          const radius = ed.shape_kind === "ellipse" ? "50%" : "2px";
          return `<div class="ed-item" style="${stylePos} border:${ed.stroke_width || 2}px solid ${escapeHtml(ed.stroke_color)}; border-radius:${radius};">${delBtn}</div>`;
        }
        return "";
      })
      .join("");
  }

  function renderAllEditsLayers() {
    for (let i = 0; i < v.totalPages; i++) renderEditsLayerForPage(i);
  }

  // =========================================================================
  // Inline Text Edit & Image Edit Modals (with 1:1 Original Font Matching!)
  // =========================================================================
  function populateModalFonts(origBlock = null) {
    const sel = $("#ed-m-font");
    if (!sel) return;
    const opts = [];
    if (origBlock) {
      const label = origBlock.font_display || origBlock.font_family || "Original";
      opts.push(`<option value="__original__">Original (${escapeHtml(label)})</option>`);
    }
    const list = v.editorFonts.length
      ? v.editorFonts
      : [
          { family: "Arial", css: "'Arial', sans-serif" },
          { family: "Calibri", css: "'Calibri', sans-serif" },
          { family: "Times New Roman", css: "'Times New Roman', serif" },
          { family: "Georgia", css: "'Georgia', serif" },
          { family: "Verdana", css: "'Verdana', sans-serif" },
          { family: "Segoe UI", css: "'Segoe UI', sans-serif" },
          { family: "Courier New", css: "'Courier New', monospace" },
          { family: "Consolas", css: "'Consolas', monospace" },
        ];
    for (const f of list) {
      opts.push(`<option value="${escapeHtml(f.family)}">${escapeHtml(f.family)}</option>`);
    }
    sel.innerHTML = opts.join("");
    sel.value = origBlock ? "__original__" : "Arial";
  }

  function getCssForSelectedFont(fontVal, origBlock = null) {
    if (fontVal === "__original__" && origBlock) {
      return origBlock.css_family || "'Arial', sans-serif";
    }
    const found = v.editorFonts.find((f) => f.family === fontVal);
    return found ? found.css : `'${fontVal || "Arial"}', sans-serif`;
  }

  function openTextEditModal(block, pageIdx, existingEdit = null) {
    v.editingTextBlock = block;
    v.editingExistingUid = existingEdit ? existingEdit.uid : null;
    v.editingTextPage = pageIdx;
    v.addingTextPos = null;
    populateModalFonts(block);

    const badge = $("#ed-m-orig-badge");
    if (badge) {
      const styleBits = [
        block.font_display || block.font_family || "Standard",
        `${String(block.font_size || 11).replace(".", ",")} pt`,
      ];
      if (block.bold) styleBits.push("Fett");
      if (block.italic) styleBits.push("Kursiv");
      styleBits.push(block.color || "#111827");
      const prefix = block.is_scan_text ? "✨ Scan-Stil erkannt:" : "✓ Original-Schrift übernommen:";
      badge.textContent = `${prefix} ${styleBits.join(" · ")}`;
      badge.classList.remove("hidden");
    }

    const src = existingEdit || block;
    $("#ed-text-input").value = existingEdit ? (existingEdit.new_text || "") : (block.text || "");
    $("#ed-m-color").value = src.color || "#111827";
    $("#ed-m-size").value = String(src.font_size || block.font_size || 11);
    $("#ed-m-bold").checked = Boolean(src.bold);
    $("#ed-m-italic").checked = Boolean(src.italic);
    if ($("#ed-m-align")) $("#ed-m-align").value = src.align || "left";
    if ($("#ed-m-font") && existingEdit) {
      $("#ed-m-font").value = existingEdit.font_family || "__original__";
    }
    $("#btn-ed-text-delete").classList.remove("hidden");
    $("#ed-text-modal").classList.remove("hidden");
    setTimeout(() => $("#ed-text-input").focus(), 40);
  }

  function openNewTextModal(pageIdx, nx, ny) {
    v.editingTextBlock = null;
    v.editingExistingUid = null;
    v.addingTextPos = { page: pageIdx, x_pct: Math.min(0.75, nx), y_pct: Math.min(0.92, ny) };
    populateModalFonts(null);
    $("#ed-m-orig-badge")?.classList.add("hidden");
    $("#ed-text-input").value = "";
    $("#ed-m-color").value = $("#ed-color").value || "#111827";
    $("#ed-m-size").value = $("#ed-fontsize").value || "13";
    $("#ed-m-bold").checked = Boolean(v.bold);
    $("#ed-m-italic").checked = Boolean(v.italic);
    if ($("#ed-m-align")) $("#ed-m-align").value = "left";
    $("#btn-ed-text-delete").classList.add("hidden");
    $("#ed-text-modal").classList.remove("hidden");
    setTimeout(() => $("#ed-text-input").focus(), 40);
  }

  function applyTextEdit(forceEmpty = false) {
    const selFont = $("#ed-m-font")?.value || "Arial";
    const selAlign = $("#ed-m-align")?.value || "left";

    if (v.addingTextPos) {
      const targetPage = v.addingTextPos.page;
      const text = $("#ed-text-input").value.trim();
      if (text) {
        pushEdit({
          uid: nextId("ed"),
          type: "text_add",
          page: targetPage,
          x_pct: v.addingTextPos.x_pct,
          y_pct: v.addingTextPos.y_pct,
          w_pct: 0.30,
          h_pct: 0.07,
          text,
          font_family: selFont,
          css_family: getCssForSelectedFont(selFont, null),
          font_size: parseFloat($("#ed-m-size").value) || 13,
          color: $("#ed-m-color").value || "#111827",
          bold: $("#ed-m-bold").checked,
          italic: $("#ed-m-italic").checked,
          align: selAlign,
          line_height: 1.22,
        });
      }
      v.addingTextPos = null;
      $("#ed-text-modal").classList.add("hidden");
      updatePendingUI();
      renderEditsLayerForPage(targetPage);
      return;
    }

    const b = v.editingTextBlock;
    if (!b) return;
    const pIdx = v.editingTextPage;
    const newText = forceEmpty ? "" : $("#ed-text-input").value;
    const keepOrig = selFont === "__original__";
    const payload = {
      uid: v.editingExistingUid || nextId("ed"),
      type: "text_replace",
      page: pIdx,
      block_id: b.id,
      bbox_pt: b.bbox_pt,
      origin_pt: b.origin_pt,
      line_step_pt: b.line_step_pt,
      line_height: b.line_height || 1.22,
      orig_text: b.text || "",
      x_pct: b.x_pct,
      y_pct: b.y_pct,
      w_pct: b.w_pct,
      h_pct: b.h_pct,
      new_text: newText,
      font_raw: keepOrig ? (b.font_raw || "") : "",
      font_family: keepOrig ? "__original__" : selFont,
      font_category: b.font_category || "sans",
      css_family: getCssForSelectedFont(selFont, b),
      font_size: parseFloat($("#ed-m-size").value) || b.font_size || 11,
      color: $("#ed-m-color").value || "#111827",
      bg_color: b.bg_color || "#ffffff",
      bg_textured: Boolean(b.bg_textured),
      bold: $("#ed-m-bold").checked,
      italic: $("#ed-m-italic").checked,
      align: selAlign,
      is_scan_text: Boolean(b.is_scan_text),
    };
    if (v.editingExistingUid) {
      const idx = v.edits.findIndex((x) => x.uid === v.editingExistingUid);
      if (idx >= 0) v.edits[idx] = payload;
      else pushEdit(payload);
    } else {
      pushEdit(payload);
    }
    v.editingTextBlock = null;
    v.editingExistingUid = null;
    $("#ed-text-modal").classList.add("hidden");
    updatePendingUI();
    renderDetectLayerForPage(pIdx);
    renderEditsLayerForPage(pIdx);
  }

  function openImageEditModal(block, pageIdx) {
    v.editingImgBlock = block;
    v.editingImgPage = pageIdx;
    const label = block.kind === "scan_region" ? "Erkannter Bild-/Logobereich" : "Originalbild";
    $("#ed-img-meta").textContent = `${label} auf Seite ${pageIdx + 1} (${block.pixel_w} × ${block.pixel_h} px)`;
    $("#ed-img-modal").classList.remove("hidden");
  }

  // =========================================================================
  // Delegated Mouse Interactions Across ALL Pages in the Stack!
  // =========================================================================
  function initStageInteractions() {
    const stack = $("#viewer-pages-stack");
    const scroller = $("#viewer-stage-scroll");
    let action = null;

    // Live page sync on scroll (throttled via requestAnimationFrame)
    let scrollTick = false;
    scroller.addEventListener("scroll", () => {
      if (scrollTick) return;
      scrollTick = true;
      requestAnimationFrame(() => {
        scrollTick = false;
        syncVisiblePageOnScroll();
      });
    });

    // Smooth Ctrl + Mousewheel zoom
    scroller.addEventListener(
      "wheel",
      (e) => {
        if (!e.ctrlKey || !v.path) return;
        e.preventDefault();
        const delta = e.deltaY < 0 ? 0.12 : -0.12;
        const nextZoom = Math.max(0.55, Math.min(2.4, +(v.zoom + delta).toFixed(2)));
        if (nextZoom !== v.zoom) {
          v.zoom = nextZoom;
          applyZoomToStack();
        }
      },
      { passive: false }
    );

    stack.addEventListener("pointerdown", (e) => {
      if (!v.editMode || v.tool === "select_text") return;
      const box = e.target.closest(".viewer-page-box");
      if (!box) return;
      const pageIdx = parseInt(box.dataset.pageIdx, 10);
      if (Number.isNaN(pageIdx)) return;

      // 1. Delete an existing staged edit
      const delBtn = e.target.closest("[data-del-edit]");
      if (delBtn) {
        removeEditByUid(delBtn.dataset.delEdit);
        updatePendingUI();
        renderDetectLayerForPage(pageIdx);
        renderEditsLayerForPage(pageIdx);
        return;
      }

      // 2. Click on already-replaced text overlay -> re-open edit modal to tweak effortlessly!
      const repEl = e.target.closest(".ed-text-overlay.replaced");
      if (repEl && v.tool === "edit_text") {
        const existingEd = v.edits.find((x) => x.uid === repEl.dataset.edUid);
        const els = v.pageElements[pageIdx];
        const blk = existingEd && els && els.textBlocks.find((b) => b.id === existingEd.block_id);
        if (blk && existingEd) {
          openTextEditModal(blk, pageIdx, existingEd);
          return;
        }
      }

      // 3. Click on detected original PDF text block
      const tbEl = e.target.closest("[data-click-textblock]");
      if (tbEl && v.tool === "edit_text") {
        const els = v.pageElements[pageIdx];
        const blk = els && els.textBlocks.find((b) => b.id === tbEl.dataset.clickTextblock);
        if (blk) openTextEditModal(blk, pageIdx);
        return;
      }

      // 3. Click on detected original PDF image block
      const ibEl = e.target.closest("[data-click-imgblock]");
      if (ibEl && v.tool === "edit_image") {
        const els = v.pageElements[pageIdx];
        const blk = els && els.imageBlocks.find((b) => b.id === ibEl.dataset.clickImgblock);
        if (blk) openImageEditModal(blk, pageIdx);
        return;
      }

      // 4. Resize handle on a movable staged edit
      const rsz = e.target.closest("[data-resize-edit]");
      if (rsz) {
        const ed = v.edits.find((x) => x.uid === rsz.dataset.resizeEdit);
        if (ed) {
          action = { mode: "resize", ed, pageIdx, rect: box.getBoundingClientRect(), sx: e.clientX, sy: e.clientY, ow: ed.w_pct, oh: ed.h_pct };
          e.preventDefault();
        }
        return;
      }

      // 5. Drag movable text/image overlay
      const mov = e.target.closest(".ed-item[data-movable='1']");
      if (mov) {
        const ed = v.edits.find((x) => x.uid === mov.dataset.edUid);
        if (ed) {
          action = { mode: "move", ed, pageIdx, rect: box.getBoundingClientRect(), sx: e.clientX, sy: e.clientY, ox: ed.x_pct, oy: ed.y_pct };
          e.preventDefault();
        }
        return;
      }

      // 6. Create new overlay by clicking/dragging on that exact page
      const rect = box.getBoundingClientRect();
      const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));

      if (v.tool === "add_text") {
        openNewTextModal(pageIdx, nx, ny);
        return;
      }

      if (v.tool === "highlight" || v.tool === "redact" || v.tool === "shape") {
        const draft =
          v.tool === "highlight"
            ? { uid: nextId("ed"), type: "highlight", page: pageIdx, x_pct: nx, y_pct: ny, w_pct: 0, h_pct: 0, color: $("#ed-color").value || "#fde047", opacity: 0.36 }
            : v.tool === "redact"
            ? { uid: nextId("ed"), type: "redact", page: pageIdx, x_pct: nx, y_pct: ny, w_pct: 0, h_pct: 0 }
            : {
                uid: nextId("ed"),
                type: "shape",
                shape_kind: $("#ed-shape-kind").value || "rect",
                page: pageIdx,
                x_pct: nx,
                y_pct: ny,
                w_pct: 0,
                h_pct: 0,
                stroke_color: $("#ed-color").value || "#6366f1",
                stroke_width: 2.2,
              };
        pushEdit(draft);
        action = { mode: "draw_box", ed: draft, pageIdx, rect, sx: nx, sy: ny };
        e.preventDefault();
      } else if (v.tool === "ink") {
        const draft = {
          uid: nextId("ed"),
          type: "ink",
          page: pageIdx,
          points: [[nx, ny]],
          color: $("#ed-color").value || "#ef4444",
          width: 2.5,
        };
        pushEdit(draft);
        action = { mode: "draw_ink", ed: draft, pageIdx, rect };
        e.preventDefault();
      }
    });

    window.addEventListener("pointermove", (e) => {
      if (!action) return;
      const r = action.rect;
      if (action.mode === "move") {
        const dx = (e.clientX - action.sx) / r.width;
        const dy = (e.clientY - action.sy) / r.height;
        action.ed.x_pct = Math.max(0, Math.min(1 - action.ed.w_pct, action.ox + dx));
        action.ed.y_pct = Math.max(0, Math.min(1 - action.ed.h_pct, action.oy + dy));
        renderEditsLayerForPage(action.pageIdx);
      } else if (action.mode === "resize") {
        const dx = (e.clientX - action.sx) / r.width;
        const dy = (e.clientY - action.sy) / r.height;
        action.ed.w_pct = Math.max(0.05, Math.min(1 - action.ed.x_pct, action.ow + dx));
        action.ed.h_pct = Math.max(0.025, Math.min(1 - action.ed.y_pct, action.oh + dy));
        renderEditsLayerForPage(action.pageIdx);
      } else if (action.mode === "draw_box") {
        const cx = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
        const cy = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
        if (action.ed.shape_kind === "line") {
          action.ed.x_pct = action.sx;
          action.ed.y_pct = action.sy;
          action.ed.w_pct = cx - action.sx;
          action.ed.h_pct = cy - action.sy;
        } else {
          action.ed.x_pct = Math.min(action.sx, cx);
          action.ed.y_pct = Math.min(action.sy, cy);
          action.ed.w_pct = Math.abs(cx - action.sx);
          action.ed.h_pct = Math.abs(cy - action.sy);
        }
        renderEditsLayerForPage(action.pageIdx);
      } else if (action.mode === "draw_ink") {
        const cx = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
        const cy = Math.max(0, Math.min(1, (e.clientY - r.top) / r.height));
        action.ed.points.push([cx, cy]);
        renderEditsLayerForPage(action.pageIdx);
      }
    });

    const finishPointerAction = () => {
      if (!action) return;
      const pIdx = action.pageIdx;
      if (action.mode === "draw_box" && Math.abs(action.ed.w_pct) < 0.01 && Math.abs(action.ed.h_pct) < 0.008) {
        removeEditByUid(action.ed.uid);
      } else if (action.mode === "draw_ink" && action.ed.points.length < 2) {
        removeEditByUid(action.ed.uid);
      }
      action = null;
      updatePendingUI();
      renderEditsLayerForPage(pIdx);
    };
    window.addEventListener("pointerup", finishPointerAction);
    window.addEventListener("pointercancel", finishPointerAction);
  }

  // =========================================================================
  // 1-Click Scan -> Editable PDF (Offline OCR + Visual Region Detection)
  // =========================================================================
  async function runScanToEditable() {
    if (!api() || !v.path || v.ocrBusy) return;
    if (v.edits.length || v.pageOps.length) {
      if (!confirm("Du hast noch ungespeicherte Änderungen. Scan-Erkennung jetzt starten und die neue bearbeitbare PDF laden?")) {
        return;
      }
    }
    let forceOcr = false;
    if (v.scannedPages === 0 && !v.pageElements[v.pageIndex]?.isScannedWithoutText) {
      if (!confirm("Diese PDF enthält bereits Text. Möchtest du trotzdem alle Seiten per Offline-OCR neu scannen und Bildbereiche erkennen?")) {
        return;
      }
      forceOcr = true;
    }

    v.ocrBusy = true;
    v.ocrReturnPage = v.pageIndex;
    $("#ed-scan-callout")?.classList.add("hidden");
    const progWrap = $("#ed-ocr-progress-banner");
    if (progWrap) {
      progWrap.classList.remove("hidden");
      $("#ed-ocr-progress-bar").style.width = "6%";
      $("#ed-ocr-progress-pct").textContent = "6 %";
      $("#ed-ocr-progress-text").textContent = "Starte Offline-OCR & Bilderkennung…";
    }
    const scanBtn = $("#btn-ed-scan-ocr");
    if (scanBtn) scanBtn.disabled = true;

    const lang = v.ocrLanguages.find((l) => l.tag.toLowerCase().startsWith("de"))?.tag || v.ocrLanguages[0]?.tag || "";
    const res = await api().start_viewer_scan_to_editable(v.path, lang, forceOcr);
    if (!res || !res.ok) {
      v.ocrBusy = false;
      progWrap?.classList.add("hidden");
      if (scanBtn) scanBtn.disabled = false;
      toast(`Scan-Erkennung fehlgeschlagen: ${res?.error || ""}`, "error", 6000);
    }
  }

  async function handleViewerEvent(evt) {
    if (!evt || !evt.type) return;
    if (evt.type === "viewer_ocr_progress") {
      const pct = Math.max(5, Math.round((evt.progress || 0) * 100));
      $("#ed-ocr-progress-bar").style.width = `${pct}%`;
      $("#ed-ocr-progress-pct").textContent = `${pct} %`;
      $("#ed-ocr-progress-text").textContent = evt.message || "Erkenne Text & Bilder…";
    } else if (evt.type === "viewer_ocr_done") {
      v.ocrBusy = false;
      const scanBtn = $("#btn-ed-scan-ocr");
      if (scanBtn) scanBtn.disabled = false;
      setTimeout(() => $("#ed-ocr-progress-banner")?.classList.add("hidden"), 550);

      if (!evt.ok) {
        toast(`Scan-Erkennung fehlgeschlagen: ${evt.error || ""}`, "error", 6500);
        updateScanCalloutUI();
        return;
      }
      const r = evt.result;
      refreshHistory();
      const targetPage = v.ocrReturnPage || 0;
      await openInViewer(r.path, false, true);
      if (targetPage > 0 && targetPage < v.totalPages) scrollToPage(targetPage, false);
      v.tool = "edit_text";
      setEditMode(true);
      toast(
        `✓ PDF erkannt & umgewandelt: ${r.text_blocks_found} Textbereiche und ${r.image_regions_found} Bildbereiche sind jetzt direkt bearbeitbar!`,
        "success",
        6500
      );
    }
  }

  // =========================================================================
  // Save Edits (Copy / Save As / Overwrite)
  // =========================================================================
  async function saveEdits(mode) {
    if (!api() || !v.path || v.saving) return;
    if (!v.edits.length && !v.pageOps.length) return;
    if (mode === "overwrite") {
      if (!confirm(`Änderungen direkt in „${v.name}“ überschreiben?`)) return;
    }

    v.saving = true;
    const saveBtns = ["#btn-ed-save-copy", "#btn-ed-save-as", "#btn-ed-save-overwrite"].map((s) => $(s)).filter(Boolean);
    saveBtns.forEach((b) => (b.disabled = true));
    try {
      const prevPage = v.pageIndex;
      const res = await api().save_viewer_edits(v.path, v.edits, v.pageOps, mode);
      if (!res || res.cancelled) return;
      if (!res.ok) {
        toast(`Speicherfehler: ${res.error}`, "error", 6500);
        return;
      }
      toast(`✓ Gespeichert: ${res.result.name} (${res.result.edits_applied} Änderungen)`, "success");
      refreshHistory();
      const keepEditMode = v.editMode;
      await openInViewer(res.result.path, false, true);
      if (prevPage > 0 && prevPage < v.totalPages) scrollToPage(prevPage, false);
      if (keepEditMode) setEditMode(true);
    } catch (err) {
      toast(`Speicherfehler: ${err?.message || err}`, "error", 6500);
    } finally {
      v.saving = false;
      updatePendingUI();
    }
  }

  // =========================================================================
  // Event Wiring & Init
  // =========================================================================
  function populateEditorSignatures(sigs) {
    v.savedSigs = sigs || [];
    const sel = $("#ed-sig-select");
    if (!sel) return;
    if (!v.savedSigs.length) {
      sel.innerHTML = `<option value="">Noch keine Signatur gespeichert</option>`;
    } else {
      sel.innerHTML = v.savedSigs.map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`).join("");
    }
  }

  function initViewerEditor() {
    initStageInteractions();

    $("#btn-set-default-pdf")?.addEventListener("click", triggerRegisterDefaultPdf);
    $("#btn-viewer-set-default-shortcut")?.addEventListener("click", triggerRegisterDefaultPdf);
    $("#btn-refresh-default-pdf")?.addEventListener("click", async () => {
      const res = await api()?.get_default_pdf_status();
      if (res && res.ok) {
        renderDefaultPdfStatus(res.status);
        toast("Standard-App-Status aktualisiert.", "info", 1800);
      }
    });

    const pickAndOpen = async () => {
      const p = await pickSinglePdf();
      if (p) openInViewer(p, false);
    };
    $("#btn-viewer-open-empty").addEventListener("click", (e) => { e.stopPropagation(); pickAndOpen(); });
    $("#viewer-empty").addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      pickAndOpen();
    });
    $("#btn-viewer-open").addEventListener("click", pickAndOpen);

    // Thumbnails toggle & click-scroll
    $("#btn-viewer-thumbs").addEventListener("click", () => {
      v.thumbsVisible = !v.thumbsVisible;
      $("#viewer-thumbs-pane").classList.toggle("hidden", !v.thumbsVisible);
    });
    $("#viewer-thumbs-list").addEventListener("click", (e) => {
      const item = e.target.closest("[data-v-thumb]");
      if (!item) return;
      scrollToPage(parseInt(item.dataset.vThumb, 10), true);
    });

    // Paging arrows & page input -> smooth scroll!
    $("#btn-v-prev").addEventListener("click", () => scrollToPage(v.pageIndex - 1, true));
    $("#btn-v-next").addEventListener("click", () => scrollToPage(v.pageIndex + 1, true));
    $("#v-page-input").addEventListener("change", (e) => {
      const n = Math.max(1, Math.min(v.totalPages, parseInt(e.target.value, 10) || 1));
      scrollToPage(n - 1, true);
    });

    // Zoom
    $("#btn-v-zoom-out").addEventListener("click", () => { v.zoom = Math.max(0.55, +(v.zoom - 0.15).toFixed(2)); applyZoomToStack(); });
    $("#btn-v-zoom-in").addEventListener("click", () => { v.zoom = Math.min(2.4, +(v.zoom + 0.15).toFixed(2)); applyZoomToStack(); });
    $("#btn-v-zoom-fit").addEventListener("click", () => { v.zoom = 1.0; applyZoomToStack(); });

    // Search
    $("#v-search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
    $("#btn-v-search-next").addEventListener("click", () => {
      if (!v.searchMatches.length) return;
      v.searchCursor = (v.searchCursor + 1) % v.searchMatches.length;
      updateSearchUI();
      renderAllSearchHighlights();
      scrollToPage(v.searchMatches[v.searchCursor].page, true);
    });
    $("#btn-v-search-prev").addEventListener("click", () => {
      if (!v.searchMatches.length) return;
      v.searchCursor = (v.searchCursor - 1 + v.searchMatches.length) % v.searchMatches.length;
      updateSearchUI();
      renderAllSearchHighlights();
      scrollToPage(v.searchMatches[v.searchCursor].page, true);
    });

    // Direct print from Viewer
    $("#btn-v-print").addEventListener("click", async () => {
      if (!v.path || !api()) return;
      const prRes = await api().get_installed_printers();
      if (!prRes || !prRes.ok || !prRes.printers.length) {
        toast("Kein Drucker gefunden.", "error");
        return;
      }
      const def = prRes.printers.find((p) => p.is_default) || prRes.printers[0];
      if (!confirm(`„${v.name}“ jetzt auf „${def.name}“ drucken?`)) return;
      const res = await api().print_pdf(def.name, v.path);
      if (res && res.ok) toast(`✓ Gedruckt auf ${def.name} (${res.result.pages} S.)!`, "success");
      else toast(`Druckfehler: ${res?.error || ""}`, "error");
    });

    // Edit Mode & Tools
    $("#btn-v-edit-toggle").addEventListener("click", () => setEditMode(!v.editMode));
    $$(".ed-tool-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        v.tool = btn.dataset.edTool;
        updateEditorToolUI();
      });
    });

    $("#btn-ed-bold").addEventListener("click", () => {
      v.bold = !v.bold;
      $("#btn-ed-bold").classList.toggle("active-toggle", v.bold);
    });
    $("#btn-ed-italic").addEventListener("click", () => {
      v.italic = !v.italic;
      $("#btn-ed-italic").classList.toggle("active-toggle", v.italic);
    });

    // Insert Brand-New Image onto currently visible page
    $("#btn-ed-insert-img").addEventListener("click", async () => {
      if (!api() || !v.path) return;
      const res = await api().pick_editor_image();
      if (!res || res.cancelled || !res.ok) return;
      const img = res.image;
      const meta = v.pagesMeta[v.pageIndex] || { width_pt: 595, height_pt: 842 };
      const wPct = 0.34;
      const pageAspect = meta.width_pt / Math.max(meta.height_pt, 1);
      const hPct = Math.min(0.45, Math.max(0.06, (wPct * pageAspect) / Math.max(img.aspect, 0.2)));
      pushEdit({
        uid: nextId("ed"),
        type: "image_add",
        page: v.pageIndex,
        x_pct: 0.32,
        y_pct: 0.30,
        w_pct: wPct,
        h_pct: hPct,
        image_data_url: img.data_url,
        rotation: 0,
      });
      updatePendingUI();
      renderEditsLayerForPage(v.pageIndex);
      toast(`Bild auf Seite ${v.pageIndex + 1} eingefügt – ziehe es frei an deine Wunschstelle!`, "info");
    });

    // Place Saved Signature on currently visible page
    $("#btn-ed-place-sig").addEventListener("click", () => {
      const sid = $("#ed-sig-select").value;
      const sig = v.savedSigs.find((s) => s.id === sid);
      if (!sig) {
        toast("Speichere zuerst eine Unterschrift im Tab „Signieren & Stempel“!", "info");
        return;
      }
      pushEdit({
        uid: nextId("ed"),
        type: "image_add",
        page: v.pageIndex,
        x_pct: 0.56,
        y_pct: 0.74,
        w_pct: 0.28,
        h_pct: 0.09,
        image_data_url: sig.data_url,
        rotation: 0,
      });
      updatePendingUI();
      renderEditsLayerForPage(v.pageIndex);
    });

    // Inline Text Modal
    $("#btn-ed-text-cancel").addEventListener("click", () => $("#ed-text-modal").classList.add("hidden"));
    $("#btn-ed-text-apply").addEventListener("click", () => applyTextEdit(false));
    $("#btn-ed-text-delete").addEventListener("click", () => applyTextEdit(true));

    // Inline Image Modal
    $("#btn-ed-img-cancel").addEventListener("click", () => $("#ed-img-modal").classList.add("hidden"));
    $("#btn-ed-img-delete").addEventListener("click", () => {
      const b = v.editingImgBlock;
      if (!b) return;
      const pIdx = v.editingImgPage;
      pushEdit({ uid: nextId("ed"), type: "image_delete", page: pIdx, block_id: b.id, bbox_pt: b.bbox_pt, xref: b.xref, x_pct: b.x_pct, y_pct: b.y_pct, w_pct: b.w_pct, h_pct: b.h_pct });
      v.editingImgBlock = null;
      $("#ed-img-modal").classList.add("hidden");
      updatePendingUI();
      renderDetectLayerForPage(pIdx);
      renderEditsLayerForPage(pIdx);
    });
    $("#btn-ed-img-replace").addEventListener("click", async () => {
      const b = v.editingImgBlock;
      if (!b || !api()) return;
      const pIdx = v.editingImgPage;
      const res = await api().pick_editor_image();
      if (!res || res.cancelled || !res.ok) return;
      pushEdit({
        uid: nextId("ed"),
        type: "image_replace",
        page: pIdx,
        block_id: b.id,
        bbox_pt: b.bbox_pt,
        xref: b.xref,
        x_pct: b.x_pct,
        y_pct: b.y_pct,
        w_pct: b.w_pct,
        h_pct: b.h_pct,
        image_data_url: res.image.data_url,
        rotation: 0,
      });
      v.editingImgBlock = null;
      $("#ed-img-modal").classList.add("hidden");
      updatePendingUI();
      renderDetectLayerForPage(pIdx);
      renderEditsLayerForPage(pIdx);
    });

    // 1-Click Scan -> Editable PDF (OCR + Graphic Region Detection)
    $("#btn-ed-scan-ocr")?.addEventListener("click", runScanToEditable);
    $("#btn-ed-scan-callout-run")?.addEventListener("click", runScanToEditable);

    // Quick Page Ops (applied to currently visible page)
    $("#btn-ed-page-rot").addEventListener("click", () => {
      pushPageOp({ uid: nextId("pop"), op: "rotate", page: v.pageIndex, angle: 90 });
      updatePendingUI();
      toast(`Seite ${v.pageIndex + 1} wird beim Speichern um 90° gedreht.`, "info");
    });
    $("#btn-ed-page-blank").addEventListener("click", () => {
      pushPageOp({ uid: nextId("pop"), op: "insert_blank_after", page: v.pageIndex });
      updatePendingUI();
      toast(`Leerseite nach Seite ${v.pageIndex + 1} vorgemerkt.`, "info");
    });
    $("#btn-ed-page-del").addEventListener("click", () => {
      const uniqueDeleted = new Set(v.pageOps.filter((p) => p.op === "delete").map((p) => p.page));
      if (uniqueDeleted.has(v.pageIndex)) {
        toast(`Seite ${v.pageIndex + 1} ist bereits zum Löschen vorgemerkt.`, "info");
        return;
      }
      const insertedBlanks = v.pageOps.filter((p) => p.op === "insert_blank_after").length;
      if (v.totalPages + insertedBlanks - uniqueDeleted.size <= 1) {
        toast("Mindestens eine Seite muss erhalten bleiben.", "error");
        return;
      }
      pushPageOp({ uid: nextId("pop"), op: "delete", page: v.pageIndex });
      updatePendingUI();
      toast(`Seite ${v.pageIndex + 1} zum Löschen vorgemerkt.`, "info");
    });

    // Unified Chronological Undo & Save
    $("#btn-ed-undo").addEventListener("click", () => {
      while (v.undoStack.length) {
        const last = v.undoStack.pop();
        if (last.kind === "edit") {
          const idx = v.edits.findIndex((x) => x.uid === last.uid);
          if (idx >= 0) {
            const [removed] = v.edits.splice(idx, 1);
            renderDetectLayerForPage(removed.page);
            renderEditsLayerForPage(removed.page);
            break;
          }
        } else if (last.kind === "pageOp") {
          const idx = v.pageOps.findIndex((x) => x.uid === last.uid);
          if (idx >= 0) {
            v.pageOps.splice(idx, 1);
            break;
          }
        }
      }
      updatePendingUI();
    });
    $("#btn-ed-save-copy").addEventListener("click", () => saveEdits("copy"));
    $("#btn-ed-save-as").addEventListener("click", () => saveEdits("save_as"));
    $("#btn-ed-save-overwrite").addEventListener("click", () => saveEdits("overwrite"));

    // Keyboard shortcuts inside Viewer
    document.addEventListener("keydown", (e) => {
      if (S.state.activeTab !== "viewer") return;
      if (e.ctrlKey && (e.key === "f" || e.key === "F")) {
        e.preventDefault();
        $("#v-search-input")?.focus();
      } else if (e.ctrlKey && (e.key === "z" || e.key === "Z") && v.editMode) {
        if (document.activeElement?.tagName !== "TEXTAREA" && document.activeElement?.tagName !== "INPUT") {
          e.preventDefault();
          $("#btn-ed-undo")?.click();
        }
      } else if (e.key === "Escape") {
        $("#ed-text-modal").classList.add("hidden");
        $("#ed-img-modal").classList.add("hidden");
      }
    });
  }

  // Keep viewer header showing loaded filename when returning to Viewer tab
  const origTabActivated = S.onTabActivated;
  S.onTabActivated = function (tab) {
    if (origTabActivated) origTabActivated(tab);
    if (tab === "viewer") updateViewerHeader();
  };

  S.initViewerEditor = initViewerEditor;
  S.openInViewer = openInViewer;
  S.handleViewerEvent = handleViewerEvent;
  S.refreshEditorSignatures = populateEditorSignatures;
  S.onViewerInitState = function (res) {
    if (res.editor_fonts) v.editorFonts = res.editor_fonts;
    if (res.ocr_languages) v.ocrLanguages = res.ocr_languages;
    if (res.default_pdf_status) renderDefaultPdfStatus(res.default_pdf_status);
    if (res.signatures) populateEditorSignatures(res.signatures);
    if (res.startup_pdf) {
      switchTab("viewer");
      openInViewer(res.startup_pdf, true, true);
    }
  };
  S.onViewerDeferredState = function (res) {
    if (res.editor_fonts) v.editorFonts = res.editor_fonts;
    if (res.ocr_languages) v.ocrLanguages = res.ocr_languages;
    if (res.signatures) populateEditorSignatures(res.signatures);
  };
})();
