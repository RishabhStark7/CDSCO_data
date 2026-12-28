/* V4 Interactive Regulatory Evidence Drill-Down Modal & Integrated Split-Pane Local PDF Viewer */

window.EvidenceModal = (() => {
  const esc = window.CDSCOCharts.esc;

  let activeState = {
    drugName: "",
    categoryTitle: "",
    subtitle: "",
    records: [],
    selectedPdf: null, // { docId, page, originalUrl, title }
    filterText: "",
    lastFocusEl: null,
    scrollY: 0,
    onOpenFullTab: null,
  };

  function getBackdrop() {
    return document.getElementById("evidenceModalBackdrop");
  }

  function close() {
    const bd = getBackdrop();
    if (!bd || bd.classList.contains("hidden")) return;
    bd.classList.add("hidden");
    if (window.CDSCOApp && typeof window.CDSCOApp.syncModalScrollLock === "function") {
      window.CDSCOApp.syncModalScrollLock();
    } else {
      document.documentElement.classList.remove("modal-scroll-locked");
      document.body.classList.remove("modal-scroll-locked");
    }
    window.scrollTo({ top: activeState.scrollY, behavior: "instant" });
    if (activeState.lastFocusEl && typeof activeState.lastFocusEl.focus === "function") {
      try {
        activeState.lastFocusEl.focus();
      } catch (_) {}
    }
  }

  function renderPdfPane() {
    const pdfSlot = document.getElementById("evModalPdfPane");
    const splitEl = document.getElementById("evModalSplit");
    if (!pdfSlot || !splitEl) return;

    const sel = activeState.selectedPdf;
    if (!sel) {
      splitEl.classList.remove("has-pdf");
      pdfSlot.innerHTML = "";
      return;
    }

    splitEl.classList.add("has-pdf");
    const pageNum = sel.page ? Number(sel.page) : 1;
    const localUrl = sel.docId ? `/api/documents/${sel.docId}/pdf#page=${pageNum}` : null;
    const downloadUrl = sel.docId ? `/api/documents/${sel.docId}/pdf` : sel.originalUrl;

    pdfSlot.innerHTML = `
      <div class="ev-pdf-toolbar">
        <div style="min-width:0;flex:1;">
          <div class="text-xs" style="font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(sel.title || "Source CDSCO PDF")}</div>
          <div class="text-xs muted">${sel.page ? `Page ${esc(sel.page)}` : "Document viewer"}</div>
        </div>
        <div class="row-wrap" style="gap:6px;">
          ${sel.originalUrl ? `<a class="btn btn-outline btn-xs" href="${esc(sel.originalUrl)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
          ${downloadUrl ? `<a class="btn btn-outline btn-xs" href="${esc(downloadUrl)}" target="_blank" rel="noopener noreferrer">New tab</a>` : ""}
          ${downloadUrl ? `<a class="btn btn-outline btn-xs" href="${esc(downloadUrl)}" download>Download</a>` : ""}
          <button class="btn btn-outline btn-xs" id="evClosePdfBtn" title="Hide PDF pane">Hide PDF</button>
        </div>
      </div>
      <div class="ev-pdf-frame-wrap">
        ${
          localUrl
            ? `<iframe class="ev-pdf-iframe" src="${esc(localUrl)}" title="Local CDSCO Source PDF"></iframe>`
            : `<div class="ev-pdf-fallback">
                 <div style="font-weight:500;margin-bottom:6px;">Locally cached PDF not available for inline preview</div>
                 <div class="text-xs secondary" style="margin-bottom:14px;">External CDSCO links cannot be embedded directly due to browser security headers. Open the original official document in a new tab to verify source evidence.</div>
                 ${sel.originalUrl ? `<a class="btn btn-primary btn-sm" href="${esc(sel.originalUrl)}" target="_blank" rel="noopener noreferrer">Open original CDSCO PDF</a>` : `<span class="text-xs muted">No PDF URL recorded for this entry.</span>`}
               </div>`
        }
      </div>
    `;

    const hideBtn = document.getElementById("evClosePdfBtn");
    if (hideBtn) {
      hideBtn.addEventListener("click", () => {
        activeState.selectedPdf = null;
        renderPdfPane();
      });
    }
  }

  function renderRecordList() {
    const listSlot = document.getElementById("evModalList");
    const countEl = document.getElementById("evModalCount");
    if (!listSlot) return;

    const q = (activeState.filterText || "").trim().toLowerCase();
    const filtered = q
      ? activeState.records.filter((r) => {
          const hay = [
            r.meeting_date,
            r.committee_name,
            r.subdivision_name,
            r.drug_name,
            r.manufacturer_name,
            r.decision_classification,
            r.regulatory_scope_type,
            r.approval_type,
            r.basis,
            r.gazette_number,
            r.exact_recommendation,
            r.recommendation_summary,
            r.indication,
          ]
            .filter(Boolean)
            .join(" ")
            .toLowerCase();
          return hay.includes(q);
        })
      : activeState.records;

    if (countEl) {
      countEl.textContent = `${filtered.length.toLocaleString()} record${filtered.length === 1 ? "" : "s"}`;
    }

    if (!filtered.length) {
      listSlot.innerHTML = `
        <div class="notice-well" style="margin:16px 0;">
          <div style="font-weight:500;margin-bottom:4px;">No matching regulatory records in this category</div>
          <div class="text-xs secondary">Absence of indexed records under this filter does not imply approval, rejection, or prohibition.</div>
        </div>`;
      return;
    }

    listSlot.innerHTML = filtered
      .map((r, idx) => {
        const dt = r.meeting_date || "Date unclear";
        const comm = r.subdivision_name || r.committee_name || "CDSCO";
        const decisionLbl =
          r.basis ||
          r.approval_type ||
          r.regulatory_scope_type ||
          r.decision_classification ||
          "Recorded";
        const decLow = String(decisionLbl).toLowerCase();
        const tone =
          decLow.includes("prohibit") || decLow.includes("ban") || decLow.includes("not recommended") || decLow.includes("rejected")
            ? "negative"
            : decLow.includes("approv") || decLow.includes("recommended")
            ? "positive"
            : decLow.includes("restrict") || decLow.includes("safety") || decLow.includes("adr") || decLow.includes("defer") || decLow.includes("data")
            ? "warn"
            : "";
        const summary = (r.recommendation_summary || r.exact_recommendation || r.proposal_description || "").trim().slice(0, 175);
        const docId = r.document_id || null;
        const page = r.source_page_number || 1;
        const pdfUrl = r.original_pdf_url || r.document_source_url || "";
        const isSelected = activeState.selectedPdf && activeState.selectedPdf.idx === idx;
        const mfr = r.manufacturer_canonical || r.manufacturer_name || "";
        const formLine = [r.strength, r.dosage_form, r.route, r.release_characteristics].filter(Boolean).join(" · ");

        return `
          <details class="ev-rec-item ${isSelected ? "ev-rec-selected" : ""}">
            <summary class="ev-rec-summary">
              <div style="min-width:0;flex:1;">
                <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:3px;">
                  <span class="mono text-xs" style="color:var(--text-primary);">${esc(dt)}</span>
                  <span class="text-xs muted">&middot; ${esc(comm)}</span>
                  <span class="status-tag ${tone}">${esc(decisionLbl)}</span>
                  ${r.intended_use_category && r.intended_use_category !== "UNSPECIFIED" ? DrugMonographView.intendedUseBadge(r.intended_use_category, r.target_species) : ""}
                </div>
                <div class="text-sm" style="font-weight:500;margin-bottom:2px;">${esc(r.drug_name || activeState.drugName)}</div>
                ${summary ? `<div class="text-xs secondary ev-rec-snip">${esc(summary)}${(r.exact_recommendation || "").length > 175 ? "…" : ""}</div>` : ""}
              </div>
              <div class="row-wrap" style="gap:6px;flex-shrink:0;" onclick="event.stopPropagation()">
                ${
                  docId || pdfUrl
                    ? `<button class="btn btn-outline btn-xs" data-ev-pdf="${idx}">View PDF${page ? ` p.${page}` : ""}</button>`
                    : ""
                }
              </div>
            </summary>
            <div class="ev-rec-body">
              <div class="ev-meta-grid">
                ${mfr ? `<div><span class="muted">Applicant / Manufacturer:</span> ${esc(mfr)}</div>` : ""}
                ${formLine ? `<div><span class="muted">Formulation:</span> ${esc(formLine)}</div>` : ""}
                ${r.indication ? `<div><span class="muted">Indication:</span> ${esc(r.indication)}</div>` : ""}
                ${r.gazette_number ? `<div><span class="muted">Gazette / Order:</span> <span class="mono">${esc(r.gazette_number)}</span></div>` : ""}
                ${r.regulatory_scope_type ? `<div><span class="muted">Regulatory scope:</span> ${esc(r.regulatory_scope_type)}</div>` : ""}
                ${r.intended_use_category ? `<div><span class="muted">Intended use:</span> ${esc(r.intended_use_category)}${r.target_species ? ` (${esc(r.target_species)})` : ""}</div>` : ""}
                ${r.verified_regulatory_status ? `<div><span class="muted">Verification:</span> ${esc(r.verified_regulatory_status)}</div>` : ""}
              </div>
              ${r.proposal_description ? `<div class="text-xs secondary" style="margin-top:8px;"><strong>Proposal:</strong> ${esc(r.proposal_description)}</div>` : ""}
              <div class="ev-rec-fulltext">${esc(r.exact_recommendation || r.recommendation_summary || "No verbatim recommendation text recorded.")}</div>
              ${r.conditions ? `<div class="text-xs secondary" style="margin-top:8px;"><strong>Conditions / Next action:</strong> ${esc(r.conditions)}</div>` : ""}
              <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-top:10px;padding-top:8px;border-top:1px solid var(--hairline);">
                <div class="text-xs muted">${esc(r.document_title || "CDSCO source document")}${page ? ` · Page ${page}` : ""}</div>
                <div class="row-wrap" style="gap:6px;">
                  ${docId || pdfUrl ? `<button class="btn btn-primary btn-xs" data-ev-pdf="${idx}">View PDF in split pane</button>` : ""}
                  ${pdfUrl ? `<a class="btn btn-outline btn-xs" href="${esc(pdfUrl)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                </div>
              </div>
            </div>
          </details>`;
      })
      .join("");

    listSlot.querySelectorAll("[data-ev-pdf]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const idx = Number(btn.getAttribute("data-ev-pdf"));
        const r = filtered[idx];
        if (!r) return;
        activeState.selectedPdf = {
          idx,
          docId: r.document_id || null,
          page: r.source_page_number || 1,
          originalUrl: r.original_pdf_url || r.document_source_url || "",
          title: r.document_title || `${r.committee_name || "CDSCO"} (${r.meeting_date || ""})`,
        };
        renderRecordList();
        renderPdfPane();
      });
    });
  }

  function open(opts) {
    const bd = getBackdrop();
    if (!bd) return;
    activeState.lastFocusEl = document.activeElement;
    activeState.scrollY = window.scrollY;
    activeState.drugName = opts.drugName || "Drug";
    activeState.categoryTitle = opts.categoryTitle || "Regulatory evidence";
    activeState.subtitle = opts.subtitle || "";
    activeState.records = Array.isArray(opts.records) ? opts.records : [];
    activeState.filterText = "";
    activeState.selectedPdf = opts.initialPdf || null;
    activeState.onOpenFullTab = opts.onOpenFullTab || null;

    document.getElementById("evModalTitle").textContent = `${activeState.drugName} — ${activeState.categoryTitle}`;
    document.getElementById("evModalSub").textContent = activeState.subtitle;
    const filterInput = document.getElementById("evModalFilterInput");
    if (filterInput) filterInput.value = "";
    const fullTabBtn = document.getElementById("evModalFullTabBtn");
    if (fullTabBtn) {
      fullTabBtn.classList.toggle("hidden", !activeState.onOpenFullTab);
      fullTabBtn.onclick = () => {
        const cb = activeState.onOpenFullTab;
        close();
        if (cb) cb();
      };
    }

    renderRecordList();
    renderPdfPane();

    bd.classList.remove("hidden");
    if (window.CDSCOApp && typeof window.CDSCOApp.syncModalScrollLock === "function") {
      window.CDSCOApp.syncModalScrollLock();
    } else {
      document.documentElement.classList.add("modal-scroll-locked");
      document.body.classList.add("modal-scroll-locked");
    }
    const closeBtn = document.getElementById("evModalCloseBtn");
    if (closeBtn) closeBtn.focus();
  }

  function init() {
    const bd = getBackdrop();
    if (!bd) return;
    const closeBtn = document.getElementById("evModalCloseBtn");
    if (closeBtn) closeBtn.addEventListener("click", close);
    bd.addEventListener("click", (e) => {
      if (e.target === bd) close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !bd.classList.contains("hidden")) close();
    });
    const filterInput = document.getElementById("evModalFilterInput");
    if (filterInput) {
      filterInput.addEventListener("input", (e) => {
        activeState.filterText = e.target.value || "";
        renderRecordList();
      });
    }
  }

  return { open, close, init };
})();
