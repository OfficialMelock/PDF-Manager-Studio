/* ==========================================================================
   PDF Manager Studio 2.0 — Pro Tools Module
   Export | Offline OCR | Sign/Watermark/Numbers | Security/Redact | Compare | Metadata
   ========================================================================== */

(() => {
  "use strict";

  const S = window.PDFStudio;
  const { $, $$, api, escapeHtml, toast, refreshHistory, pickSinglePdf, nextId } = S;

  const pro = {
    // Export
    exportPath: null,
    exportMode: "pages",
    exportFmt: "png",
    exportDpi: 200,
    exportLastFolder: "",

    // OCR
    ocrPath: null,
    ocrDpi: 240,
    ocrLastResult: null,

    // Annotate (Sign / Watermark / Numbers)
    annPath: null,
    annMode: "sign",
    annPageIndex: 0,
    annTotalPages: 1,
    sigColor: "#0f172a",
    sigHasStroke: false,
    sigPlacements: [], // { id, page, x_pct, y_pct, w_pct, h_pct, image_data_url, caption }
    savedSigs: [],
    wmLayout: "center",
    numPos: "bottom-center",

    // Security & Redact
    secPath: null,
    secEncrypted: false,
    secMode: "redact",
    redPageIndex: 0,
    redTotalPages: 1,
    redBoxes: [], // { id, page, x_pct, y_pct, w_pct, h_pct }

    // Compare
    cmpPathA: null,
    cmpPathB: null,
    cmpData: null,
    cmpPageIdx: 0,

    // Metadata
    metaPath: null,

    // Scanner & Printer Hub
    scanners: [],
    printers: [],
    selectedScannerId: null,
    devicesDiscoveredOnce: false,
    scanPages: [], // { uid, path, name, width, height, dpi, rotation, size_formatted, thumbnail }
    scanDpi: 200,
    scanColor: "color",
    scanSource: "platen",
    scanBusy: false,
    scanDragUid: null,
    lastScanPdfPath: "",
  };

  // =========================================================================
  // TOOL 5: PDF -> EXPORT (Images, Embedded Images, Text)
  // =========================================================================
  async function loadExportTool(pdfPath) {
    if (!api() || !pdfPath) return;
    const res = await api().inspect_single_pdf(pdfPath);
    if (!res || !res.ok) { toast(res?.error || "PDF konnte nicht geladen werden", "error"); return; }
    pro.exportPath = pdfPath;
    $("#export-file-label").textContent = `${res.data.name} (${res.data.pages} S.)`;
    $("#export-empty").classList.add("hidden");
    $("#export-workspace").classList.remove("hidden");
    $("#btn-run-export").disabled = false;
    $("#export-result-banner").classList.add("hidden");
    $("#export-gallery").innerHTML = "";
  }

  function updateExportModeUI() {
    $$("#export-mode-tabs .subtab-btn").forEach((b) => b.classList.toggle("active", b.dataset.exportMode === pro.exportMode));
    $("#export-opts-pages").classList.toggle("hidden", pro.exportMode !== "pages");
    $("#export-opts-embedded").classList.toggle("hidden", pro.exportMode !== "embedded");
    $("#export-opts-text").classList.toggle("hidden", pro.exportMode !== "text");
    $("#export-gallery").classList.toggle("hidden", pro.exportMode === "text");
    $("#export-text-box").classList.toggle("hidden", pro.exportMode !== "text");
    $("#btn-run-export").textContent =
      pro.exportMode === "pages" ? "Seiten als Bilder exportieren"
      : pro.exportMode === "embedded" ? "Originalbilder extrahieren"
      : "Text auslesen";
  }

  async function runExport() {
    if (!api() || !pro.exportPath) return;
    const btn = $("#btn-run-export");
    btn.disabled = true;
    try {
      if (pro.exportMode === "pages") {
        const res = await api().export_pdf_to_images(pro.exportPath, pro.exportFmt, pro.exportDpi, $("#export-range").value.trim());
        if (!res || res.cancelled) return;
        if (!res.ok) throw new Error(res.error);
        pro.exportLastFolder = res.result.folder;
        $("#export-result-banner").classList.remove("hidden");
        $("#export-result-title").textContent = `${res.result.count} ${res.result.format}-Bilder exportiert`;
        $("#export-result-meta").textContent = `${res.result.dpi} DPI · ${res.result.folder}`;
        $("#export-gallery").innerHTML = res.result.files
          .map((f) => `<div class="gallery-card" data-open-path="${escapeHtml(f.path)}">
            ${f.thumbnail ? `<img src="${f.thumbnail}" alt="" />` : ""}
            <strong title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</strong>
            <span>${f.width}×${f.height} · ${f.size_formatted}</span>
          </div>`)
          .join("");
        toast(`✓ ${res.result.count} Bilder erstellt!`, "success");
        refreshHistory();
      } else if (pro.exportMode === "embedded") {
        const res = await api().extract_embedded_images(pro.exportPath);
        if (!res || res.cancelled) return;
        if (!res.ok) throw new Error(res.error);
        if (res.result.count === 0) {
          toast("In dieser PDF wurden keine eingebetteten Bilder gefunden.", "info");
        } else {
          pro.exportLastFolder = res.result.folder;
          $("#export-result-banner").classList.remove("hidden");
          $("#export-result-title").textContent = `${res.result.count} Originalbilder extrahiert`;
          $("#export-result-meta").textContent = res.result.folder;
          $("#export-gallery").innerHTML = res.result.files
            .map((f) => `<div class="gallery-card" data-open-path="${escapeHtml(f.path)}">
              ${f.thumbnail ? `<img src="${f.thumbnail}" alt="" />` : ""}
              <strong title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</strong>
              <span>S.${f.page} · ${f.width}×${f.height} · ${f.size_formatted}</span>
            </div>`)
            .join("");
          toast(`✓ ${res.result.count} Originalbilder gespeichert!`, "success");
          refreshHistory();
        }
      } else {
        const res = await api().extract_pdf_text(pro.exportPath, $("#export-text-range").value.trim(), false);
        if (!res || res.cancelled) return;
        if (!res.ok) throw new Error(res.error);
        $("#export-text-area").value = res.result.words > 0 ? res.result.text : "(Kein Text gefunden — falls es ein Scan ist, nutze das OCR-Tool!)";
        $("#export-text-stats").textContent = `${res.result.words} Wörter · ${res.result.chars} Zeichen · ${res.result.pages} Seiten`;
        toast("✓ Text erfolgreich extrahiert!", "success");
      }
    } catch (err) {
      toast(`Fehler: ${err.message || err}`, "error");
    } finally {
      btn.disabled = false;
    }
  }

  // =========================================================================
  // TOOL 6: OFFLINE OCR
  // =========================================================================
  function loadOcrTool(filePath) {
    if (!filePath) return;
    pro.ocrPath = filePath;
    $("#ocr-file-label").textContent = filePath.split(/[/\\]/).pop();
    $("#ocr-empty").classList.add("hidden");
    $("#ocr-workspace").classList.remove("hidden");
    $("#ocr-result-banner").classList.add("hidden");
    $("#ocr-text-area").value = "";
    $("#btn-ocr-copy").disabled = true;
    $("#btn-run-ocr").disabled = false;
  }

  async function runOcr() {
    if (!api() || !pro.ocrPath) return;
    $("#btn-run-ocr").disabled = true;
    $("#ocr-progress-card").classList.remove("hidden");
    $("#ocr-progress-bar").style.width = "8%";
    $("#ocr-progress-pct").textContent = "0 %";
    $("#ocr-progress-text").textContent = "Starte Windows-11-OCR…";

    try {
      await api().start_ocr(
        pro.ocrPath,
        $("#ocr-lang-select").value || "",
        pro.ocrDpi,
        $("#ocr-skip-existing").checked
      );
    } catch (err) {
      $("#btn-run-ocr").disabled = false;
      $("#ocr-progress-card").classList.add("hidden");
      toast(`OCR-Fehler: ${err?.message || err}`, "error");
    }
  }

  // =========================================================================
  // TOOL 7: ANNOTATE (Interactive Sign Canvas + Watermark + Page Numbers)
  // =========================================================================
  async function loadAnnotateTool(pdfPath) {
    if (!api() || !pdfPath) return;
    pro.annPath = pdfPath;
    pro.annPageIndex = 0;
    pro.sigPlacements = [];
    $("#ann-file-label").textContent = pdfPath.split(/[/\\]/).pop();
    $("#ann-empty").classList.add("hidden");
    $("#ann-stage-wrap").classList.remove("hidden");
    $("#btn-sig-place").disabled = false;
    $("#btn-wm-apply").disabled = false;
    $("#btn-num-apply").disabled = false;
    await renderAnnotatePage();
    updateSigCount();
  }

  async function renderAnnotatePage() {
    if (!api() || !pro.annPath) return;
    const res = await api().render_single_page(pro.annPath, pro.annPageIndex);
    if (!res || !res.ok) { toast(res?.error || "Seite konnte nicht gerendert werden", "error"); return; }
    pro.annTotalPages = res.data.total_pages;
    pro.annPageIndex = res.data.page_index;
    const imgEl = $("#ann-page-img");
    const tlEl = $("#ann-text-layer");
    const syncAnnText = () => {
      if (tlEl && S.renderPdfTextLayer) {
        S.renderPdfTextLayer(tlEl, res.data.text_layer || [], res.data.width_pt || 595, res.data.height_pt || 842);
      }
    };
    imgEl.onload = syncAnnText;
    imgEl.src = res.data.data_url;
    if (imgEl.complete && imgEl.naturalWidth > 0) syncAnnText();
    $("#ann-page-indicator").textContent = `Seite ${res.data.page_num} / ${res.data.total_pages}`;
    renderSigOverlays();
  }

  function updateSigCount() {
    $("#sig-placed-count").textContent = String(pro.sigPlacements.length);
    $("#btn-sig-apply").disabled = pro.sigPlacements.length === 0;
  }

  function renderSigOverlays() {
    const container = $("#ann-overlays");
    if (pro.annMode !== "sign") {
      container.innerHTML = "";
      return;
    }
    const pageSigs = pro.sigPlacements.filter((p) => p.page === pro.annPageIndex);
    container.innerHTML = pageSigs
      .map((pl) => `
        <div class="sig-overlay" data-sig-id="${pl.id}"
             style="left:${pl.x_pct * 100}%; top:${pl.y_pct * 100}%; width:${pl.w_pct * 100}%; height:${pl.h_pct * 100}%;">
          <img src="${pl.image_data_url}" alt="Unterschrift" />
          ${pl.caption ? `<div class="sig-overlay-caption">${escapeHtml(pl.caption)}</div>` : ""}
          <button class="sig-overlay-del" data-del-sig="${pl.id}" title="Entfernen">×</button>
          <div class="sig-overlay-resize" data-resize-sig="${pl.id}"></div>
        </div>
      `)
      .join("");
  }

  function initSignaturePad() {
    const canvas = $("#sig-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    let drawing = false;
    let last = null;

    const getPos = (e) => {
      const r = canvas.getBoundingClientRect();
      return {
        x: ((e.clientX - r.left) / r.width) * canvas.width,
        y: ((e.clientY - r.top) / r.height) * canvas.height,
      };
    };

    canvas.addEventListener("pointerdown", (e) => {
      drawing = true;
      canvas.setPointerCapture(e.pointerId);
      last = getPos(e);
      pro.sigHasStroke = true;
    });

    canvas.addEventListener("pointermove", (e) => {
      if (!drawing || !last) return;
      const cur = getPos(e);
      ctx.strokeStyle = pro.sigColor;
      ctx.lineWidth = 3.2;
      ctx.beginPath();
      ctx.moveTo(last.x, last.y);
      ctx.lineTo(cur.x, cur.y);
      ctx.stroke();
      last = cur;
    });

    const stop = () => { drawing = false; last = null; };
    canvas.addEventListener("pointerup", stop);
    canvas.addEventListener("pointercancel", stop);

    $("#btn-sig-clear").addEventListener("click", () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      pro.sigHasStroke = false;
    });

    $$("#sig-colors .color-dot").forEach((dot) => {
      dot.addEventListener("click", () => {
        $$("#sig-colors .color-dot").forEach((d) => d.classList.remove("active"));
        dot.classList.add("active");
        pro.sigColor = dot.dataset.color;
      });
    });

    // Save signature locally for future reuse
    $("#btn-sig-save").addEventListener("click", async () => {
      if (!pro.sigHasStroke || !api()) { toast("Zeichne zuerst eine Unterschrift.", "info"); return; }
      const trimmed = trimCanvasToPng(canvas);
      const res = await api().save_signature("Unterschrift", trimmed);
      if (res && res.ok) {
        pro.savedSigs = res.signatures;
        renderSavedSignatures();
        if (S.refreshEditorSignatures) S.refreshEditorSignatures(res.signatures);
        toast("✓ Unterschrift gespeichert!", "success");
      }
    });

    // Place drawn signature onto current PDF page
    $("#btn-sig-place").addEventListener("click", () => {
      if (!pro.annPath) return;
      if (!pro.sigHasStroke) { toast("Bitte zeichne zuerst eine Unterschrift oder wähle eine gespeicherte aus.", "info"); return; }
      placeSignatureOnPage(trimCanvasToPng(canvas));
    });

    // Drag & resize placed signature overlays on the PDF page
    let activeDrag = null;
    $("#ann-overlays").addEventListener("pointerdown", (e) => {
      const delBtn = e.target.closest("[data-del-sig]");
      if (delBtn) {
        pro.sigPlacements = pro.sigPlacements.filter((x) => x.id !== delBtn.dataset.delSig);
        renderSigOverlays();
        updateSigCount();
        return;
      }
      const resizer = e.target.closest("[data-resize-sig]");
      const overlay = e.target.closest(".sig-overlay");
      if (!overlay) return;
      const pl = pro.sigPlacements.find((x) => x.id === overlay.dataset.sigId);
      if (!pl) return;
      const box = $("#ann-page-box").getBoundingClientRect();
      activeDrag = {
        mode: resizer ? "resize" : "move",
        pl,
        box,
        startX: e.clientX,
        startY: e.clientY,
        origX: pl.x_pct,
        origY: pl.y_pct,
        origW: pl.w_pct,
        origH: pl.h_pct,
      };
      e.preventDefault();
    });

    window.addEventListener("pointermove", (e) => {
      if (!activeDrag) return;
      const dx = (e.clientX - activeDrag.startX) / activeDrag.box.width;
      const dy = (e.clientY - activeDrag.startY) / activeDrag.box.height;
      const pl = activeDrag.pl;
      if (activeDrag.mode === "move") {
        pl.x_pct = Math.max(0, Math.min(1 - pl.w_pct, activeDrag.origX + dx));
        pl.y_pct = Math.max(0, Math.min(1 - pl.h_pct, activeDrag.origY + dy));
      } else {
        pl.w_pct = Math.max(0.08, Math.min(1 - pl.x_pct, activeDrag.origW + dx));
        pl.h_pct = Math.max(0.04, Math.min(1 - pl.y_pct, activeDrag.origH + dy));
      }
      renderSigOverlays();
    });

    window.addEventListener("pointerup", () => { activeDrag = null; });
  }

  function trimCanvasToPng(canvas) {
    // Tight-crop transparent padding so signature scales cleanly
    const ctx = canvas.getContext("2d");
    const { width, height } = canvas;
    const data = ctx.getImageData(0, 0, width, height).data;
    let minX = width, minY = height, maxX = 0, maxY = 0;
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        if (data[(y * width + x) * 4 + 3] > 10) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxX <= minX || maxY <= minY) return canvas.toDataURL("image/png");
    const pad = 10;
    const sx = Math.max(0, minX - pad), sy = Math.max(0, minY - pad);
    const sw = Math.min(width - sx, maxX - minX + pad * 2);
    const sh = Math.min(height - sy, maxY - minY + pad * 2);
    const out = document.createElement("canvas");
    out.width = sw;
    out.height = sh;
    out.getContext("2d").drawImage(canvas, sx, sy, sw, sh, 0, 0, sw, sh);
    return out.toDataURL("image/png");
  }

  function placeSignatureOnPage(dataUrl) {
    pro.sigPlacements.push({
      id: nextId("sig"),
      page: pro.annPageIndex,
      x_pct: 0.54,
      y_pct: 0.74,
      w_pct: 0.30,
      h_pct: 0.10,
      image_data_url: dataUrl,
      caption: $("#sig-caption").value.trim(),
    });
    renderSigOverlays();
    updateSigCount();
  }

  function renderSavedSignatures() {
    const wrap = $("#saved-sigs-wrap");
    if (!pro.savedSigs.length) {
      wrap.classList.add("hidden");
      return;
    }
    wrap.classList.remove("hidden");
    wrap.innerHTML = pro.savedSigs
      .map((s) => `
        <div class="saved-sig-chip" data-use-saved-sig="${escapeHtml(s.id)}" title="Klicken, um auf Seite zu platzieren">
          <img src="${s.data_url}" alt="${escapeHtml(s.name)}" />
          <button class="del-x" data-del-saved-sig="${escapeHtml(s.id)}">×</button>
        </div>
      `)
      .join("");
  }

  // =========================================================================
  // TOOL 8: SECURITY & TRUE REDACTION
  // =========================================================================
  async function loadSecurityTool(pdfPath) {
    if (!api() || !pdfPath) return;
    pro.secPath = pdfPath;
    pro.redBoxes = [];
    pro.redPageIndex = 0;
    $("#sec-file-label").textContent = pdfPath.split(/[/\\]/).pop();
    $("#sec-empty").classList.add("hidden");

    const infoRes = await api().inspect_single_pdf(pdfPath);
    if (!infoRes || !infoRes.ok) {
      toast(`PDF konnte nicht geprüft werden: ${infoRes?.error || "Unbekannter Fehler"}`, "error");
      pro.secPath = "";
      $("#sec-empty").classList.remove("hidden");
      return;
    }
    pro.secEncrypted = Boolean(infoRes.data.encrypted);

    $("#btn-enc-apply").disabled = pro.secEncrypted;
    $("#btn-dec-apply").disabled = false;
    $("#btn-red-apply").disabled = pro.secEncrypted;
    updateSecModeUI();

    if (!pro.secEncrypted) {
      $("#sec-locked-title").textContent = "PDF bereit zum Schutz";
      $("#sec-locked-sub").textContent = "Wähle rechts AES-256-Verschlüsselung, Passwort entfernen oder wechsle oben auf „Schwärzen“.";
      await renderRedactPage();
    } else {
      $("#sec-locked-title").textContent = "Passwortgeschützte PDF erkannt";
      $("#sec-locked-sub").textContent = "Wechsle rechts auf 'Entsperren', gib das Passwort ein und speichere eine entsperrte Kopie.";
    }
    updateRedCount();
  }

  function updateSecModeUI() {
    $$("#sec-subtabs .subtab-btn").forEach((b) => b.classList.toggle("active", b.dataset.secMode === pro.secMode));
    $("#sec-panel-redact").classList.toggle("hidden", pro.secMode !== "redact");
    $("#sec-panel-encrypt").classList.toggle("hidden", pro.secMode !== "encrypt");
    $("#sec-panel-decrypt").classList.toggle("hidden", pro.secMode !== "decrypt");

    const hasFile = Boolean(pro.secPath);
    $("#sec-redact-stage").classList.toggle("hidden", !hasFile || pro.secMode !== "redact" || pro.secEncrypted);
    $("#sec-locked-placeholder").classList.toggle("hidden", !hasFile || (pro.secMode === "redact" && !pro.secEncrypted));
  }

  async function renderRedactPage() {
    if (!api() || !pro.secPath || pro.secEncrypted) return;
    const res = await api().render_single_page(pro.secPath, pro.redPageIndex);
    if (!res || !res.ok) return;
    pro.redTotalPages = res.data.total_pages;
    pro.redPageIndex = res.data.page_index;
    $("#red-page-img").src = res.data.data_url;
    $("#red-page-indicator").textContent = `Seite ${res.data.page_num} / ${res.data.total_pages}`;
    renderRedOverlays();
  }

  function updateRedCount() {
    $("#red-box-count").textContent = String(pro.redBoxes.length);
  }

  function renderRedOverlays() {
    const pageBoxes = pro.redBoxes.filter((b) => b.page === pro.redPageIndex);
    $("#red-overlays").innerHTML = pageBoxes
      .map((b) => `
        <div class="redact-box" style="left:${b.x_pct * 100}%; top:${b.y_pct * 100}%; width:${b.w_pct * 100}%; height:${b.h_pct * 100}%;">
          <button class="redact-box-del" data-del-red="${b.id}">×</button>
        </div>
      `)
      .join("");
  }

  function initRedactionDrawing() {
    const boxEl = $("#red-page-box");
    let draft = null;

    boxEl.addEventListener("pointerdown", (e) => {
      if (e.target.closest("[data-del-red]")) {
        const id = e.target.closest("[data-del-red]").dataset.delRed;
        pro.redBoxes = pro.redBoxes.filter((b) => b.id !== id);
        renderRedOverlays();
        updateRedCount();
        return;
      }
      const rect = boxEl.getBoundingClientRect();
      const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
      draft = { id: nextId("red"), page: pro.redPageIndex, startX: x, startY: y, x_pct: x, y_pct: y, w_pct: 0, h_pct: 0, rect };
      pro.redBoxes.push(draft);
      e.preventDefault();
    });

    window.addEventListener("pointermove", (e) => {
      if (!draft) return;
      const cx = Math.max(0, Math.min(1, (e.clientX - draft.rect.left) / draft.rect.width));
      const cy = Math.max(0, Math.min(1, (e.clientY - draft.rect.top) / draft.rect.height));
      draft.x_pct = Math.min(draft.startX, cx);
      draft.y_pct = Math.min(draft.startY, cy);
      draft.w_pct = Math.abs(cx - draft.startX);
      draft.h_pct = Math.abs(cy - draft.startY);
      renderRedOverlays();
    });

    window.addEventListener("pointerup", () => {
      if (!draft) return;
      if (draft.w_pct < 0.012 || draft.h_pct < 0.01) {
        pro.redBoxes = pro.redBoxes.filter((b) => b.id !== draft.id);
      }
      draft = null;
      renderRedOverlays();
      updateRedCount();
    });
  }

  // =========================================================================
  // TOOL 9: PDF COMPARE
  // =========================================================================
  function setCompareSlot(slot, pdfPath) {
    if (!pdfPath) return;
    const name = pdfPath.split(/[/\\]/).pop();
    if (slot === "a") {
      pro.cmpPathA = pdfPath;
      $("#cmp-name-a").textContent = name;
      $("#cmp-meta-a").textContent = pdfPath;
    } else {
      pro.cmpPathB = pdfPath;
      $("#cmp-name-b").textContent = name;
      $("#cmp-meta-b").textContent = pdfPath;
    }
    $("#btn-run-compare").disabled = !(pro.cmpPathA && pro.cmpPathB);
  }

  function renderComparePage() {
    if (!pro.cmpData || !pro.cmpData.pages.length) return;
    const p = pro.cmpData.pages[pro.cmpPageIdx];
    $("#cmp-page-label").textContent = `Seite ${p.page} / ${pro.cmpData.pages.length}`;
    $("#cmp-diff-pct").textContent = `${String(p.diff_percent).replace(".", ",")} %`;
    const setImg = (id, src, tlId = null, textLayer = null, wPt = 595, hPt = 842) => {
      const el = $(id);
      const tl = tlId ? $(tlId) : null;
      if (!el) return;
      if (src) {
        const syncTl = () => {
          if (tl && S.renderPdfTextLayer) S.renderPdfTextLayer(tl, textLayer || [], wPt, hPt);
        };
        el.onload = syncTl;
        el.src = src;
        el.style.visibility = "visible";
        if (el.complete && el.naturalWidth > 0) syncTl();
      } else {
        el.removeAttribute("src");
        el.style.visibility = "hidden";
        if (tl) tl.textContent = "";
      }
    };
    setImg("#cmp-img-a", p.img_a || "", "#cmp-text-layer-a", p.text_layer_a || [], p.width_pt_a || 595, p.height_pt_a || 842);
    setImg("#cmp-img-b", p.img_b || "", "#cmp-text-layer-b", p.text_layer_b || [], p.width_pt_b || 595, p.height_pt_b || 842);
    setImg("#cmp-img-diff", p.img_diff || "");

    const list = $("#cmp-text-list");
    if (!p.text_changes || !p.text_changes.length) {
      list.innerHTML = `<span class="muted">Keine Text-Unterschiede auf dieser Seite erkannt.</span>`;
    } else {
      list.innerHTML = p.text_changes
        .map((c) => `<div class="diff-line ${c.kind}">${c.kind === "added" ? "+ " : "− "}${escapeHtml(c.text)}</div>`)
        .join("");
    }
  }

  // =========================================================================
  // TOOL 10: METADATA INSPECTOR
  // =========================================================================
  async function loadMetadataTool(pdfPath) {
    if (!api() || !pdfPath) return;
    const res = await api().inspect_metadata(pdfPath);
    if (!res || !res.ok) { toast(res?.error || "Fehler beim Lesen der Metadaten", "error"); return; }
    const d = res.data;
    pro.metaPath = pdfPath;
    $("#meta-file-label").textContent = `${d.name} (${d.size_formatted})`;
    $("#meta-empty").classList.add("hidden");
    $("#meta-form-wrap").classList.remove("hidden");
    $("#btn-meta-save").disabled = false;
    $("#btn-meta-anon").disabled = false;

    $("#meta-stats-row").innerHTML = `
      <span class="chip chip-doc">${escapeHtml(d.pdf_format)}</span>
      <span class="chip chip-txt">${d.pages} Seiten</span>
      <span class="chip chip-img">${d.image_count} Bilder · ${d.font_count} Schriften</span>
      <span class="chip ${d.has_xmp ? "chip-pdf" : "chip-txt"}">${d.has_xmp ? "XMP-Metadaten vorhanden" : "Kein XMP"}</span>
    `;
    $("#meta-title").value = d.fields.title || "";
    $("#meta-author").value = d.fields.author || "";
    $("#meta-subject").value = d.fields.subject || "";
    $("#meta-keywords").value = d.fields.keywords || "";
    $("#meta-creator").value = d.fields.creator || "";
    $("#meta-producer").value = d.fields.producer || "";
  }

  // =========================================================================
  // TOOL 11: NETWORK SCANNER & PRINTER HUB
  // =========================================================================
  function triggerDeviceDiscovery() {
    if (!api()) return;
    pro.devicesDiscoveredOnce = true;
    $("#scan-discover-status").textContent = "Suche Scanner & Drucker im lokalen Netzwerk (AirScan/eSCL + WIA)…";
    $("#btn-scan-discover").disabled = true;
    api().discover_devices();
  }

  function getSelectedScanner() {
    return pro.scanners.find((s) => s.id === pro.selectedScannerId) || null;
  }

  function renderDevicesDeck() {
    const scList = $("#scanners-list");
    $("#scanner-count-pill").textContent = String(pro.scanners.length);

    if (!pro.scanners.length) {
      scList.innerHTML = `<div class="muted" style="padding:8px 4px;">Kein Scanner gefunden. Prüfe, ob dein Scanner eingeschaltet &amp; im WLAN/USB verbunden ist, und klicke auf „Netzwerk neu scannen“.</div>`;
    } else {
      if (!pro.selectedScannerId || !getSelectedScanner()) {
        pro.selectedScannerId = pro.scanners[0].id;
      }
      scList.innerHTML = pro.scanners
        .map((sc) => {
          const isSel = sc.id === pro.selectedScannerId;
          const ipBadge = sc.ip ? `<span>${escapeHtml(sc.ip)}</span>` : "";
          const adfTag = sc.has_adf ? `<span class="chip chip-txt" style="padding:1px 6px;font-size:9.5px;">ADF</span>` : "";
          const webBtn = sc.admin_uri
            ? `<button class="btn btn-ghost btn-sm" data-open-url="${escapeHtml(sc.admin_uri)}" style="height:24px;padding:0 7px;font-size:11px;">Web-UI</button>`
            : "";
          return `
            <div class="device-card selectable ${isSel ? "selected" : ""}" data-select-scanner="${escapeHtml(sc.id)}">
              <div class="device-card-top">
                <div style="display:flex;align-items:center;gap:7px;min-width:0;">
                  <span class="status-dot ${sc.online ? "ok" : "warn"}"></span>
                  <span class="device-card-name" title="${escapeHtml(sc.name)}">${escapeHtml(sc.name)}</span>
                </div>
                ${webBtn}
              </div>
              <div class="device-card-sub">
                <span>${escapeHtml(sc.protocol)}</span>
                ${ipBadge}
                ${adfTag}
              </div>
            </div>
          `;
        })
        .join("");
    }

    const showVirtual = $("#chk-show-virtual-printers").checked;
    const visiblePrinters = pro.printers.filter((p) => showVirtual || !p.is_virtual);
    $("#printer-count-pill").textContent = String(visiblePrinters.length);
    const prList = $("#printers-list");

    if (!visiblePrinters.length) {
      prList.innerHTML = `<div class="muted" style="padding:8px 4px;">Keine Hardware-Drucker sichtbar (aktiviere ggf. „Virtuelle Drucker“).</div>`;
    } else {
      prList.innerHTML = visiblePrinters
        .map((pr) => {
          const lowSt = (pr.status || "").toLowerCase();
          const dotCls = lowSt.includes("offline") || lowSt.includes("fehler") || lowSt.includes("stau")
            ? "off"
            : lowSt.includes("niedrig") || lowSt.includes("angehalten")
            ? "warn"
            : "ok";
          const star = pr.is_default ? `<span title="Standarddrucker" style="color:var(--amber);">★</span>` : "";
          const printBtn = pr.installed
            ? `<button class="btn btn-secondary btn-sm" data-print-on="${escapeHtml(pr.name)}" style="height:25px;padding:0 8px;font-size:11px;">PDF drucken</button>`
            : `<span class="chip" style="padding:1px 6px;font-size:10px;">Nur Netzwerk</span>`;
          const webBtn = pr.admin_uri
            ? `<button class="btn btn-ghost btn-sm" data-open-url="${escapeHtml(pr.admin_uri)}" style="height:25px;padding:0 7px;font-size:11px;">Web-UI</button>`
            : "";
          return `
            <div class="device-card">
              <div class="device-card-top">
                <div style="display:flex;align-items:center;gap:7px;min-width:0;">
                  <span class="status-dot ${dotCls}"></span>
                  <span class="device-card-name" title="${escapeHtml(pr.name)}">${star} ${escapeHtml(pr.name)}</span>
                </div>
              </div>
              <div class="device-card-sub">
                <span>${escapeHtml(pr.status)}</span>
                ${pr.ip ? `<span>· ${escapeHtml(pr.ip)}</span>` : ""}
              </div>
              <div class="device-card-actions">${printBtn}${webBtn}</div>
            </div>
          `;
        })
        .join("");
    }

    updateScanButtons();
  }

  function updateScanButtons() {
    const hasScanner = Boolean(getSelectedScanner());
    const hasPages = pro.scanPages.length > 0;
    const badge = $("#badge-scanner");
    if (badge) {
      badge.textContent = String(pro.scanPages.length);
      badge.classList.toggle("hidden", !hasPages);
    }
    $("#btn-scan-now").disabled = !hasScanner || pro.scanBusy;
    $("#btn-scan-empty-go").disabled = !hasScanner || pro.scanBusy;
    $("#btn-scan-now-label").textContent = hasPages ? "+ Weitere Seite scannen" : "Seite jetzt scannen";
    $("#btn-scan-export").disabled = !hasPages || pro.scanBusy;
    $("#btn-scan-export-as").disabled = !hasPages || pro.scanBusy;
    $("#btn-scan-clear-pages").classList.toggle("hidden", !hasPages);
    $("#scan-pages-empty").classList.toggle("hidden", hasPages);
    $("#scan-pages-grid").classList.toggle("hidden", !hasPages);
    $("#scan-docx-embed-row").classList.toggle("hidden", !$("#fmt-docx").checked);
  }

  function renderScanPages() {
    updateScanButtons();
    const grid = $("#scan-pages-grid");
    if (!pro.scanPages.length) {
      grid.innerHTML = "";
      return;
    }

    grid.innerHTML = pro.scanPages
      .map((pg, idx) => `
        <div class="page-tile" draggable="true" data-scan-uid="${pg.uid}">
          <div class="merge-card-top">
            <span class="order-badge">#${idx + 1}</span>
            <span class="muted" style="font-size:10.5px;">${pg.dpi} DPI</span>
          </div>
          <div class="merge-card-thumb">
            <img src="${pg.thumbnail}" alt="Scan ${idx + 1}" style="transform:rotate(${pg.rotation}deg);" draggable="false" />
          </div>
          <div class="merge-card-controls">
            <div style="display:flex; gap:3px;">
              <button class="mini-btn" data-move-scan="${pg.uid}" data-dir="-1" ${idx === 0 ? "disabled" : ""}>←</button>
              <button class="mini-btn" data-move-scan="${pg.uid}" data-dir="1" ${idx === pro.scanPages.length - 1 ? "disabled" : ""}>→</button>
            </div>
            <div style="display:flex; gap:3px;">
              <button class="mini-btn" data-rot-scan="${pg.uid}" title="90° drehen">↻</button>
              <button class="mini-btn danger-hover" data-del-scan="${pg.uid}" title="Entfernen">×</button>
            </div>
          </div>
        </div>
      `)
      .join("");

    $$("[data-scan-uid]").forEach((tile) => {
      tile.addEventListener("dragstart", (e) => {
        pro.scanDragUid = tile.dataset.scanUid;
        tile.classList.add("dragging");
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/x-scan-uid", pro.scanDragUid);
      });
      tile.addEventListener("dragend", () => {
        pro.scanDragUid = null;
        $$("[data-scan-uid]").forEach((t) => t.classList.remove("dragging", "drag-over"));
      });
      tile.addEventListener("dragover", (e) => {
        if (!pro.scanDragUid || pro.scanDragUid === tile.dataset.scanUid) return;
        e.preventDefault();
        tile.classList.add("drag-over");
      });
      tile.addEventListener("dragleave", () => tile.classList.remove("drag-over"));
      tile.addEventListener("drop", (e) => {
        if (!pro.scanDragUid) return;
        e.preventDefault();
        e.stopPropagation();
        const f = pro.scanPages.findIndex((p) => p.uid === pro.scanDragUid);
        const t = pro.scanPages.findIndex((p) => p.uid === tile.dataset.scanUid);
        if (f !== -1 && t !== -1 && f !== t) {
          const [m] = pro.scanPages.splice(f, 1);
          pro.scanPages.splice(t, 0, m);
          pro.scanDragUid = null;
          renderScanPages();
        }
      });
    });
  }

  async function runScanNow() {
    const dev = getSelectedScanner();
    if (!dev || !api() || pro.scanBusy) return;
    pro.scanBusy = true;
    updateScanButtons();
    $("#scan-progress-card").classList.remove("hidden");
    $("#scan-progress-bar").style.width = "10%";
    $("#scan-progress-pct").textContent = "10 %";
    $("#scan-progress-text").textContent = `Verbinde mit ${dev.name}…`;

    try {
      await api().start_scan(dev, {
        dpi: pro.scanDpi,
        color_mode: pro.scanColor,
        source: pro.scanSource,
        enhance: $("#scan-enhance").checked,
      });
    } catch (err) {
      pro.scanBusy = false;
      $("#scan-progress-card").classList.add("hidden");
      updateScanButtons();
      toast(`Scan-Fehler: ${err?.message || err}`, "error");
    }
  }

  async function runScanExport(askFolder = false) {
    if (!api() || pro.scanBusy || !pro.scanPages.length) return;
    const formats = {
      pdf: $("#fmt-pdf").checked,
      pdf_ocr: $("#fmt-pdf-ocr").checked,
      docx: $("#fmt-docx").checked,
      png: $("#fmt-png").checked,
      jpg: $("#fmt-jpg").checked,
      txt: $("#fmt-txt").checked,
    };
    if (!Object.values(formats).some(Boolean)) {
      toast("Bitte wähle mindestens ein Ausgabeformat aus!", "error");
      return;
    }

    pro.scanBusy = true;
    updateScanButtons();
    $("#scan-progress-card").classList.remove("hidden");
    $("#scan-progress-bar").style.width = "10%";
    $("#scan-progress-pct").textContent = "10 %";
    $("#scan-progress-text").textContent = askFolder ? "Wähle Zielordner…" : "Bereite gewählte Ausgabeformate vor…";

    const specs = pro.scanPages.map((p) => ({ path: p.path, rotation: p.rotation }));
    const baseName = $("#scan-output-name").value.trim() || "Scan_Dokument";
    const lang = $("#ocr-lang-select")?.value || "";
    try {
      await api().start_scan_export(specs, baseName, formats, lang, $("#scan-docx-embed").checked, "", Boolean(askFolder));
    } catch (err) {
      pro.scanBusy = false;
      $("#scan-progress-card").classList.add("hidden");
      updateScanButtons();
      toast(`Export-Fehler: ${err?.message || err}`, "error");
    }
  }

  function setStagedScans(pages) {
    pro.scanPages = (pages || []).map((p) => ({ ...p, uid: nextId("scn") }));
    renderScanPages();
  }

  // =========================================================================
  // Wiring & Hooks
  // =========================================================================
  function initProTools() {
    initSignaturePad();
    initRedactionDrawing();

    // Export bindings
    const pickExp = async () => { const p = await pickSinglePdf(); if (p) loadExportTool(p); };
    $("#btn-export-pick").addEventListener("click", pickExp);
    $("#export-empty").addEventListener("click", pickExp);
    $$("#export-mode-tabs .subtab-btn").forEach((b) => b.addEventListener("click", () => { pro.exportMode = b.dataset.exportMode; updateExportModeUI(); }));
    $$("#export-fmt-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#export-fmt-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.exportFmt = b.dataset.fmt;
    }));
    $$("#export-dpi-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#export-dpi-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.exportDpi = parseInt(b.dataset.dpi, 10);
    }));
    $("#btn-run-export").addEventListener("click", runExport);
    $("#btn-export-open-folder").addEventListener("click", () => pro.exportLastFolder && api().reveal_file(pro.exportLastFolder));
    $("#btn-export-copy-text").addEventListener("click", async () => {
      const txt = $("#export-text-area").value;
      if (!txt) return;
      if (S.copyTextReliable) await S.copyTextReliable(txt, "✓ Text in Zwischenablage kopiert!");
    });
    $("#btn-export-save-txt").addEventListener("click", async () => {
      if (!pro.exportPath || !api()) return;
      const res = await api().extract_pdf_text(pro.exportPath, $("#export-text-range").value.trim(), true);
      if (!res || res.cancelled) return;
      if (res.ok) { toast("✓ Als .txt gespeichert!", "success"); refreshHistory(); api().reveal_file(res.result.saved_path); }
      else toast(res.error || "Speichern fehlgeschlagen", "error");
    });

    // OCR bindings
    const pickOcr = async () => {
      const res = await api().pick_single_file("ocr");
      if (res && res.ok && res.path) loadOcrTool(res.path);
    };
    $("#btn-ocr-pick").addEventListener("click", pickOcr);
    $("#ocr-empty").addEventListener("click", pickOcr);
    $$("#ocr-dpi-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#ocr-dpi-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.ocrDpi = parseInt(b.dataset.ocrDpi, 10);
    }));
    $("#btn-run-ocr").addEventListener("click", runOcr);
    $("#btn-ocr-open").addEventListener("click", () => pro.ocrLastResult && api().open_file(pro.ocrLastResult.path));
    $("#btn-ocr-reveal").addEventListener("click", () => pro.ocrLastResult && api().reveal_file(pro.ocrLastResult.path));
    $("#btn-ocr-copy").addEventListener("click", async () => {
      const txt = $("#ocr-text-area").value;
      if (!txt) return;
      if (S.copyTextReliable) await S.copyTextReliable(txt, "✓ OCR-Text in Zwischenablage kopiert!");
    });

    // Annotate bindings
    const pickAnn = async () => { const p = await pickSinglePdf(); if (p) loadAnnotateTool(p); };
    $("#btn-ann-pick").addEventListener("click", pickAnn);
    $("#ann-empty").addEventListener("click", pickAnn);
    $$("#ann-subtabs .subtab-btn").forEach((b) => b.addEventListener("click", () => {
      pro.annMode = b.dataset.annMode;
      $$("#ann-subtabs .subtab-btn").forEach((x) => x.classList.toggle("active", x.dataset.annMode === pro.annMode));
      $("#ann-panel-sign").classList.toggle("hidden", pro.annMode !== "sign");
      $("#ann-panel-watermark").classList.toggle("hidden", pro.annMode !== "watermark");
      $("#ann-panel-numbers").classList.toggle("hidden", pro.annMode !== "numbers");
      renderSigOverlays();
    }));
    $("#btn-ann-prev").addEventListener("click", () => { if (pro.annPageIndex > 0) { pro.annPageIndex--; renderAnnotatePage(); } });
    $("#btn-ann-next").addEventListener("click", () => { if (pro.annPageIndex < pro.annTotalPages - 1) { pro.annPageIndex++; renderAnnotatePage(); } });

    $("#saved-sigs-wrap").addEventListener("click", async (e) => {
      const del = e.target.closest("[data-del-saved-sig]");
      if (del) {
        e.stopPropagation();
        const res = await api().delete_signature(del.dataset.delSavedSig);
        if (res && res.ok) {
          pro.savedSigs = res.signatures;
          renderSavedSignatures();
          if (S.refreshEditorSignatures) S.refreshEditorSignatures(res.signatures);
        }
        return;
      }
      const chip = e.target.closest("[data-use-saved-sig]");
      if (chip && pro.annPath) {
        const s = pro.savedSigs.find((x) => x.id === chip.dataset.useSavedSig);
        if (s) placeSignatureOnPage(s.data_url);
      }
    });

    $("#btn-sig-apply").addEventListener("click", async () => {
      if (!pro.annPath || !pro.sigPlacements.length || !api()) return;
      const btn = $("#btn-sig-apply");
      btn.disabled = true;
      try {
        const res = await api().apply_signatures(pro.annPath, pro.sigPlacements);
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ ${res.result.name} signiert & gespeichert!`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });

    // Watermark
    $$("#wm-layout-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#wm-layout-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.wmLayout = b.dataset.wmLayout;
    }));
    $("#rng-wm-opacity").addEventListener("input", (e) => ($("#lbl-wm-opacity").textContent = `${e.target.value} %`));
    $("#rng-wm-angle").addEventListener("input", (e) => ($("#lbl-wm-angle").textContent = `${e.target.value}°`));
    $("#rng-wm-size").addEventListener("input", (e) => ($("#lbl-wm-size").textContent = `${e.target.value} pt`));
    $("#btn-wm-apply").addEventListener("click", async () => {
      if (!pro.annPath || !api()) return;
      const btn = $("#btn-wm-apply");
      btn.disabled = true;
      try {
        const res = await api().apply_watermark(pro.annPath, {
          text: $("#wm-text").value,
          layout: pro.wmLayout,
          opacity: parseInt($("#rng-wm-opacity").value, 10) / 100,
          angle: parseInt($("#rng-wm-angle").value, 10),
          font_size: parseInt($("#rng-wm-size").value, 10),
          color: $("#wm-color").value,
          page_range: $("#wm-range").value,
        });
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ Wasserzeichen auf ${res.result.name} angewendet!`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });

    // Page Numbers
    $$("#num-pos-grid .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#num-pos-grid .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.numPos = b.dataset.pos;
    }));
    $("#btn-num-apply").addEventListener("click", async () => {
      if (!pro.annPath || !api()) return;
      const btn = $("#btn-num-apply");
      btn.disabled = true;
      try {
        const res = await api().apply_page_numbers(pro.annPath, {
          template: $("#num-template").value,
          position: pro.numPos,
          header_text: $("#num-header").value,
          start_number: parseInt($("#num-start").value, 10) || 1,
          font_size: parseInt($("#num-size").value, 10) || 10,
          skip_first: $("#num-skip-first").checked,
        });
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ Seitenzahlen in ${res.result.name} eingefügt!`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });

    // Security bindings
    const pickSec = async () => { const p = await pickSinglePdf(); if (p) loadSecurityTool(p); };
    $("#btn-sec-pick").addEventListener("click", pickSec);
    $("#sec-empty").addEventListener("click", pickSec);
    $$("#sec-subtabs .subtab-btn").forEach((b) => b.addEventListener("click", () => { pro.secMode = b.dataset.secMode; updateSecModeUI(); }));
    $("#btn-red-prev").addEventListener("click", () => { if (pro.redPageIndex > 0) { pro.redPageIndex--; renderRedactPage(); } });
    $("#btn-red-next").addEventListener("click", () => { if (pro.redPageIndex < pro.redTotalPages - 1) { pro.redPageIndex++; renderRedactPage(); } });
    $("#btn-red-clear-boxes").addEventListener("click", () => { pro.redBoxes = []; renderRedOverlays(); updateRedCount(); });

    $("#btn-red-apply").addEventListener("click", async () => {
      if (!pro.secPath || !api()) return;
      const btn = $("#btn-red-apply");
      btn.disabled = true;
      try {
        const terms = $("#red-terms").value.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
        const res = await api().redact_pdf(pro.secPath, pro.redBoxes, terms);
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ ${res.result.redactions_applied} Stellen unwiderruflich geschwärzt!`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res.error || "Fehler beim Schwärzen", "error");
      } finally { btn.disabled = false; }
    });

    $("#btn-enc-apply").addEventListener("click", async () => {
      if (!pro.secPath || !api()) return;
      const btn = $("#btn-enc-apply");
      btn.disabled = true;
      try {
        const res = await api().encrypt_pdf(
          pro.secPath,
          $("#enc-user-pw").value,
          $("#enc-owner-pw").value,
          $("#enc-allow-print").checked,
          $("#enc-allow-copy").checked,
          $("#enc-allow-edit").checked
        );
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ Mit AES-256 geschützt: ${res.result.name}`, "success");
          refreshHistory();
          api().reveal_file(res.result.path);
        } else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = pro.secEncrypted; }
    });

    $("#btn-dec-apply").addEventListener("click", async () => {
      if (!pro.secPath || !api()) return;
      const btn = $("#btn-dec-apply");
      btn.disabled = true;
      try {
        const res = await api().decrypt_pdf(pro.secPath, $("#dec-pw").value);
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ Entsperrte PDF gespeichert: ${res.result.name}`, "success");
          refreshHistory();
          api().open_file(res.result.path);
        } else toast(res.error || "Passwort falsch", "error");
      } finally { btn.disabled = false; }
    });

    // Compare bindings
    $("#cmp-slot-a").addEventListener("click", async () => { const p = await pickSinglePdf(); if (p) setCompareSlot("a", p); });
    $("#cmp-slot-b").addEventListener("click", async () => { const p = await pickSinglePdf(); if (p) setCompareSlot("b", p); });
    $("#btn-run-compare").addEventListener("click", async () => {
      if (!pro.cmpPathA || !pro.cmpPathB || !api()) return;
      $("#btn-run-compare").disabled = true;
      $("#btn-run-compare").textContent = "Vergleiche…";
      try {
        const res = await api().compare_pdfs(pro.cmpPathA, pro.cmpPathB);
        if (!res || !res.ok) { toast(res?.error || "Vergleich fehlgeschlagen", "error"); return; }
        pro.cmpData = res.result;
        pro.cmpPageIdx = 0;
        $("#cmp-results").classList.remove("hidden");
        $("#btn-compare-report").classList.remove("hidden");
        const truncNote = pro.cmpData.truncated ? " · (Vorschau auf erste 25 Seiten begrenzt)" : "";
        $("#cmp-summary-stats").textContent = `${pro.cmpData.changed_pages} geänderte Seiten · ${pro.cmpData.identical_pages} identisch (${pro.cmpData.pages_a} vs. ${pro.cmpData.pages_b} Seiten)${truncNote}`;
        renderComparePage();
        toast("✓ Vergleich abgeschlossen!", "success");
      } catch (err) {
        toast(`Vergleich fehlgeschlagen: ${err?.message || err}`, "error");
      } finally {
        $("#btn-run-compare").disabled = false;
        $("#btn-run-compare").textContent = "Vergleichen";
      }
    });
    $("#btn-cmp-prev").addEventListener("click", () => { if (pro.cmpPageIdx > 0) { pro.cmpPageIdx--; renderComparePage(); } });
    $("#btn-cmp-next").addEventListener("click", () => { if (pro.cmpData && pro.cmpPageIdx < pro.cmpData.pages.length - 1) { pro.cmpPageIdx++; renderComparePage(); } });
    $("#btn-compare-report").addEventListener("click", async () => {
      if (!pro.cmpPathA || !pro.cmpPathB || !api()) return;
      const btn = $("#btn-compare-report");
      btn.disabled = true;
      try {
        const res = await api().export_compare_report(pro.cmpPathA, pro.cmpPathB);
        if (!res || res.cancelled) return;
        if (res.ok) { toast(`✓ Vergleichsbericht erstellt!`, "success"); refreshHistory(); api().open_file(res.result.path); }
        else toast(res.error || "Bericht fehlgeschlagen", "error");
      } finally { btn.disabled = false; }
    });

    // Metadata bindings
    const pickMeta = async () => { const p = await pickSinglePdf(); if (p) loadMetadataTool(p); };
    $("#btn-meta-pick").addEventListener("click", pickMeta);
    $("#meta-empty").addEventListener("click", pickMeta);
    $("#btn-meta-save").addEventListener("click", async () => {
      if (!pro.metaPath || !api()) return;
      const btn = $("#btn-meta-save");
      btn.disabled = true;
      try {
        const fields = {
          title: $("#meta-title").value,
          author: $("#meta-author").value,
          subject: $("#meta-subject").value,
          keywords: $("#meta-keywords").value,
          creator: $("#meta-creator").value,
          producer: $("#meta-producer").value,
        };
        const res = await api().update_metadata(pro.metaPath, fields, false);
        if (!res || res.cancelled) return;
        if (res.ok) { toast(`✓ Metadaten gespeichert: ${res.result.name}`, "success"); refreshHistory(); api().reveal_file(res.result.path); }
        else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });
    $("#btn-meta-anon").addEventListener("click", async () => {
      if (!pro.metaPath || !api()) return;
      const btn = $("#btn-meta-anon");
      btn.disabled = true;
      try {
        const res = await api().update_metadata(pro.metaPath, {}, true);
        if (!res || res.cancelled) return;
        if (res.ok) {
          toast(`✓ PDF komplett anonymisiert: ${res.result.name}`, "success");
          refreshHistory();
          loadMetadataTool(res.result.path);
        } else toast(res.error || "Fehler", "error");
      } finally { btn.disabled = false; }
    });

    // Scanner & Printer Hub bindings (use local calendar date, not UTC!)
    const nowLocal = new Date();
    const todayStamp = `${nowLocal.getFullYear()}-${String(nowLocal.getMonth() + 1).padStart(2, "0")}-${String(nowLocal.getDate()).padStart(2, "0")}`;
    $("#scan-output-name").value = `Scan_${todayStamp}`;

    $("#btn-scan-discover").addEventListener("click", triggerDeviceDiscovery);
    $("#chk-show-virtual-printers").addEventListener("change", renderDevicesDeck);
    $("#btn-scan-now").addEventListener("click", runScanNow);
    $("#btn-scan-empty-go").addEventListener("click", runScanNow);
    $("#btn-scan-export").addEventListener("click", () => runScanExport(false));
    $("#btn-scan-export-as").addEventListener("click", () => runScanExport(true));
    $("#btn-scan-clear-pages").addEventListener("click", async () => {
      if (pro.scanBusy || !pro.scanPages.length) return;
      if (!confirm(`Alle ${pro.scanPages.length} gescannten Seite(n) dauerhaft aus dem Scan-Ordner löschen?`)) return;
      const paths = pro.scanPages.map((p) => p.path);
      if (api()) {
        const res = await api().delete_scan_files(paths);
        if (res && res.ok) {
          const delSet = new Set(res.deleted_paths || []);
          pro.scanPages = pro.scanPages.filter((p) => !delSet.has(p.path));
          $("#scan-export-results").classList.add("hidden");
          renderScanPages();
          toast(`✓ ${res.deleted} Scan-Datei(en) dauerhaft von der Festplatte gelöscht.`, "info");
          if (res.failed && res.failed.length) {
            toast(`Einige Dateien konnten nicht gelöscht werden: ${res.failed[0]}`, "error", 5000);
          }
        }
      }
    });
    $("#fmt-docx").addEventListener("change", updateScanButtons);

    $$("#scan-dpi-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#scan-dpi-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.scanDpi = parseInt(b.dataset.scanDpi, 10);
    }));
    $$("#scan-color-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#scan-color-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.scanColor = b.dataset.scanColor;
    }));
    $$("#scan-source-seg .seg-btn").forEach((b) => b.addEventListener("click", () => {
      $$("#scan-source-seg .seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      pro.scanSource = b.dataset.scanSource;
    }));

    document.addEventListener("click", async (e) => {
      const openUrl = e.target.closest("[data-open-url]");
      if (openUrl) {
        e.stopPropagation();
        api()?.open_url(openUrl.dataset.openUrl);
        return;
      }
      const selSc = e.target.closest("[data-select-scanner]");
      if (selSc) {
        pro.selectedScannerId = selSc.dataset.selectScanner;
        renderDevicesDeck();
        return;
      }
      const printBtn = e.target.closest("[data-print-on]");
      if (printBtn && api()) {
        const printerName = printBtn.dataset.printOn;
        const res = await api().print_pdf(printerName, "");
        if (res && res.ok) {
          toast(`✓ ${res.result.file} (${res.result.pages} S.) an „${printerName}“ gesendet!`, "success");
        } else if (res && !res.cancelled) {
          toast(`Druckfehler: ${res.error}`, "error", 5000);
        }
        return;
      }
      const mv = e.target.closest("[data-move-scan]");
      if (mv && !pro.scanBusy) {
        const i = pro.scanPages.findIndex((p) => p.uid === mv.dataset.moveScan);
        const j = i + parseInt(mv.dataset.dir, 10);
        if (i >= 0 && j >= 0 && j < pro.scanPages.length) {
          [pro.scanPages[i], pro.scanPages[j]] = [pro.scanPages[j], pro.scanPages[i]];
          renderScanPages();
        }
        return;
      }
      const rot = e.target.closest("[data-rot-scan]");
      if (rot && !pro.scanBusy) {
        const pg = pro.scanPages.find((p) => p.uid === rot.dataset.rotScan);
        if (pg) { pg.rotation = (pg.rotation + 90) % 360; renderScanPages(); }
        return;
      }
      const del = e.target.closest("[data-del-scan]");
      if (del && !pro.scanBusy) {
        const victim = pro.scanPages.find((p) => p.uid === del.dataset.delScan);
        pro.scanPages = pro.scanPages.filter((p) => p.uid !== del.dataset.delScan);
        renderScanPages();
        if (victim && victim.path && api()) {
          const res = await api().delete_scan_files([victim.path]);
          if (res && res.ok && res.deleted > 0) {
            toast("Scan-Datei dauerhaft gelöscht.", "info");
          }
        }
        return;
      }
      const sendScan = e.target.closest("[data-scan-send]");
      if (sendScan && pro.lastScanPdfPath) {
        const target = sendScan.dataset.scanSend;
        if (target === "pages") { S.switchTab("pages"); S.loadPagesTool(pro.lastScanPdfPath); }
        else if (target === "annotate") { S.switchTab("annotate"); loadAnnotateTool(pro.lastScanPdfPath); }
      }
    });
  }

  S.initProTools = initProTools;
  S.loadAnnotateTool = loadAnnotateTool;
  S.setStagedScans = setStagedScans;
  S.onTabActivated = function (tab) {
    if (tab === "scanner" && !pro.devicesDiscoveredOnce) {
      triggerDeviceDiscovery();
    }
  };

  S.onInitialState = function (res) {
    // Populate OCR languages (prefer German 'de' first if installed)
    const sel = $("#ocr-lang-select");
    const langs = res.ocr_languages || [];
    if (langs.length) {
      sel.innerHTML = langs.map((l) => `<option value="${escapeHtml(l.tag)}">${escapeHtml(l.name)} (${escapeHtml(l.tag)})</option>`).join("");
      const deLang = langs.find((l) => l.tag.toLowerCase().startsWith("de"));
      if (deLang) sel.value = deLang.tag;
    } else {
      sel.innerHTML = `<option value="">Systemsprache (Standard)</option>`;
    }
    pro.savedSigs = res.signatures || [];
    renderSavedSignatures();
    if (res.staged_scans && res.staged_scans.length) {
      setStagedScans(res.staged_scans);
    }
  };

  S.handleProDrop = function (tab, paths) {
    if (!paths || !paths.length) return;
    const pdfs = paths.filter((p) => p.toLowerCase().endsWith(".pdf"));
    if (tab === "ocr") {
      loadOcrTool(paths[0]);
      return;
    }
    if (!pdfs.length) {
      toast("Dieser Bereich unterstützt nur PDF-Dateien.", "info");
      return;
    }
    if (tab === "export") loadExportTool(pdfs[0]);
    else if (tab === "annotate") loadAnnotateTool(pdfs[0]);
    else if (tab === "security") loadSecurityTool(pdfs[0]);
    else if (tab === "metadata") loadMetadataTool(pdfs[0]);
    else if (tab === "compare") {
      if (pdfs.length >= 2) {
        setCompareSlot("a", pdfs[0]);
        setCompareSlot("b", pdfs[1]);
      } else if (!pro.cmpPathA) {
        setCompareSlot("a", pdfs[0]);
      } else {
        setCompareSlot("b", pdfs[0]);
      }
    }
  };

  S.handleProEvent = function (evt) {
    if (evt.type === "ocr_progress") {
      const pct = Math.round((evt.progress || 0) * 100);
      $("#ocr-progress-bar").style.width = `${Math.max(5, pct)}%`;
      $("#ocr-progress-pct").textContent = `${pct} %`;
      $("#ocr-progress-text").textContent = evt.message || "Erkenne Text…";
    } else if (evt.type === "ocr_done") {
      $("#btn-run-ocr").disabled = false;
      setTimeout(() => $("#ocr-progress-card").classList.add("hidden"), 650);
      if (evt.cancelled) return;
      if (evt.ok) {
        pro.ocrLastResult = evt.result;
        $("#ocr-result-banner").classList.remove("hidden");
        $("#ocr-result-title").textContent = `${evt.result.name} erstellt`;
        $("#ocr-result-meta").textContent = `${evt.result.word_count} Wörter erkannt · ${evt.result.pages} Seiten · ${evt.result.size_formatted}`;
        $("#ocr-text-area").value = evt.result.recognized_text || "";
        $("#ocr-text-stats").textContent = `${evt.result.word_count} Wörter erkannt`;
        $("#btn-ocr-copy").disabled = false;
        toast(`✓ OCR fertig! ${evt.result.word_count} Wörter durchsuchbar gemacht.`, "success");
        refreshHistory();
      } else {
        toast(`OCR-Fehler: ${evt.error}`, "error", 5000);
      }
    } else if (evt.type === "devices_discovered") {
      $("#btn-scan-discover").disabled = false;
      if (evt.ok && evt.data) {
        pro.scanners = evt.data.scanners || [];
        pro.printers = evt.data.printers || [];
        const hwPrinters = pro.printers.filter((p) => !p.is_virtual).length;
        $("#scan-discover-status").textContent = `${pro.scanners.length} Scanner · ${hwPrinters} Hardware-Drucker erkannt (${(evt.data.duration_ms / 1000).toFixed(1).replace(".", ",")} s)`;
        renderDevicesDeck();
      } else {
        $("#scan-discover-status").textContent = `Gerätesuche fehlgeschlagen: ${evt.error || ""}`;
      }
    } else if (evt.type === "scan_progress" || evt.type === "scan_export_progress") {
      const pct = Math.round((evt.progress || 0) * 100);
      $("#scan-progress-bar").style.width = `${Math.max(8, pct)}%`;
      $("#scan-progress-pct").textContent = `${pct} %`;
      $("#scan-progress-text").textContent = evt.message || "Arbeite…";
    } else if (evt.type === "scan_done") {
      pro.scanBusy = false;
      setTimeout(() => $("#scan-progress-card").classList.add("hidden"), 600);
      if (evt.ok && evt.pages) {
        for (const p of evt.pages) {
          pro.scanPages.push({ ...p, uid: nextId("scn") });
        }
        renderScanPages();
        toast(`✓ ${evt.pages.length} ${evt.pages.length === 1 ? "Seite" : "Seiten"} erfolgreich gescannt!`, "success");
      } else {
        updateScanButtons();
        toast(`Scan-Fehler: ${evt.error || "Unbekannter Fehler"}`, "error", 5500);
      }
    } else if (evt.type === "scan_export_done") {
      pro.scanBusy = false;
      setTimeout(() => $("#scan-progress-card").classList.add("hidden"), 600);
      updateScanButtons();
      if (evt.cancelled) return;
      if (evt.ok && evt.result) {
        const res = evt.result;
        pro.lastScanPdfPath = res.primary_pdf_path || "";
        const box = $("#scan-export-results");
        box.classList.remove("hidden");
        const forwardRow = pro.lastScanPdfPath
          ? `<div style="display:flex;gap:6px;margin-top:4px;padding-top:6px;border-top:1px solid var(--border);">
               <button class="btn btn-accent-outline btn-sm" data-scan-send="pages">PDF im Seiten-Studio bearbeiten →</button>
               <button class="btn btn-ghost btn-sm" data-scan-send="annotate">Signieren / Stempeln →</button>
             </div>`
          : "";
        box.innerHTML =
          res.outputs
            .map((o) => `
              <div class="scan-res-row">
                <div class="scan-res-left">
                  <span class="chip chip-txt">${escapeHtml(o.label)}</span>
                  <strong title="${escapeHtml(o.path)}">${escapeHtml(o.name)}</strong>
                  <span class="muted">${escapeHtml(o.detail)} · ${escapeHtml(o.size_formatted)}</span>
                </div>
                <div style="display:flex;gap:6px;flex-shrink:0;">
                  <button class="btn btn-secondary btn-sm" data-open-path="${escapeHtml(o.path)}">Öffnen</button>
                  <button class="btn btn-ghost btn-sm" data-reveal-path="${escapeHtml(o.path)}">Ordner</button>
                </div>
              </div>
            `)
            .join("") + forwardRow;
        refreshHistory();
        toast(`✓ ${res.outputs.length} Ausgabeformat(e) erfolgreich gespeichert!`, "success");
      } else {
        toast(`Export-Fehler: ${evt.error}`, "error", 7000);
      }
    }
  };
})();
