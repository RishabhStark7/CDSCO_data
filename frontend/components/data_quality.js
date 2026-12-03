/* V4 Data Quality, Historical Audit & Coverage Dashboard + Categorized Review Queue */

window.DataQualityView = (() => {
  const esc = window.CDSCOCharts.esc;

  let activeDrillMetric = null;
  let activeQueueCat = "all";

  function fmtNum(n) {
    return Number(n || 0).toLocaleString();
  }

  function labelForKey(k) {
    return String(k || "")
      .replace(/_/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  async function loadDrilldown(panelEl, metric, title) {
    activeDrillMetric = metric;
    panelEl.innerHTML = `<div class="loading-box">Loading ${esc(title)} records</div>`;
    try {
      const data = await CDSCOApi.getDataQualityDrilldown(metric, 80);
      const rows = data.records || [];
      if (!rows.length) {
        panelEl.innerHTML = `<div class="notice-well">No records found for <strong>${esc(title)}</strong>.</div>`;
        return;
      }
      panelEl.innerHTML = `
        <div class="panel">
          <div class="panel-head">
            <div>
              <div class="panel-title">Drilldown: ${esc(title)} (${fmtNum(rows.length)} shown)</div>
              <div class="panel-sub">Click any record to open full evidence and original CDSCO PDF</div>
            </div>
            <button class="btn btn-outline btn-xs" id="dqCloseDrillBtn">Close</button>
          </div>
          <div style="overflow-x:auto;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Committee</th>
                  <th>Drug / item</th>
                  <th>Manufacturer</th>
                  <th>Status / detail</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                ${rows
                  .map(
                    (r) => `
                  <tr data-open-dec="${r.decision_id}" style="cursor:pointer;">
                    <td class="mono text-xs">${esc(r.meeting_date || "—")}</td>
                    <td class="text-xs">${esc(r.committee_name || "—")}</td>
                    <td style="font-weight:500;">${esc(r.drug_name || "(Missing drug name)")}</td>
                    <td class="text-xs secondary">${esc(r.manufacturer_name || "—")}</td>
                    <td class="text-xs secondary">${esc((r.detail_note || r.mapping_status || r.record_validity || "").slice(0, 140))}</td>
                    <td onclick="event.stopPropagation()">
                      <div class="row-wrap" style="gap:4px;">
                        ${r.canonical_drug_uid ? `<button class="btn btn-outline btn-xs" data-open-mono="${esc(r.canonical_drug_uid)}">Monograph</button>` : ""}
                        ${r.document_id ? `<a class="btn btn-outline btn-xs" href="/api/documents/${r.document_id}/pdf${r.source_page_number ? `#page=${r.source_page_number}` : ""}" target="_blank">PDF${r.source_page_number ? ` p.${r.source_page_number}` : ""}</a>` : ""}
                      </div>
                    </td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;

      const closeBtn = panelEl.querySelector("#dqCloseDrillBtn");
      if (closeBtn) closeBtn.addEventListener("click", () => { panelEl.innerHTML = ""; activeDrillMetric = null; });
      panelEl.querySelectorAll("[data-open-dec]").forEach((tr) => {
        tr.addEventListener("click", () => CDSCOApp.openDecisionModal(Number(tr.getAttribute("data-open-dec"))));
      });
      panelEl.querySelectorAll("[data-open-mono]").forEach((btn) => {
        btn.addEventListener("click", () => CDSCOApp.openDrugMonograph(btn.getAttribute("data-open-mono")));
      });
    } catch (err) {
      panelEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  async function loadReviewQueue(rootEl, category) {
    activeQueueCat = category || "all";
    const listEl = rootEl.querySelector("#dqQueueBody");
    if (!listEl) return;
    listEl.innerHTML = `<div class="loading-box">Loading review queue</div>`;
    try {
      const data = await CDSCOApi.getReviewQueue("pending", activeQueueCat, 40);
      const items = data.items || [];
      if (!items.length) {
        listEl.innerHTML = `<div class="notice-well">No pending review items in this category.</div>`;
        return;
      }
      listEl.innerHTML = `
        <div class="stack-sm">
          ${items
            .map(
              (it) => `
            <div class="notice-well" style="padding:14px 16px;" data-rq-row="${it.id}">
              <div class="row-wrap" style="justify-content:space-between;align-items:flex-start;gap:12px;">
                <div style="flex:1;min-width:220px;">
                  <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                    <span class="status-tag warn">${esc(labelForKey(it.review_category || "general_review"))}</span>
                    <span class="mono text-xs muted">Decision #${it.decision_id}${it.source_page_number ? ` · p.${it.source_page_number}` : ""}</span>
                    <span class="text-xs muted">${esc(it.committee_name || "")} ${esc(it.meeting_date || "")}</span>
                  </div>
                  <div style="font-weight:500;margin-bottom:3px;">${esc(it.drug_name || it.existing_value || "Unresolved record")}</div>
                  <div class="text-xs secondary">${esc(it.reason || it.proposal_reason || "")}</div>
                  ${it.proposed_value ? `<div class="text-xs" style="margin-top:4px;"><strong>Proposed:</strong> ${esc(it.proposed_value)}</div>` : ""}
                </div>
                <div class="row-wrap" style="gap:6px;">
                  <button class="btn btn-outline btn-xs" data-rq-open="${it.decision_id}">Inspect</button>
                  ${it.document_id ? `<a class="btn btn-outline btn-xs" href="/api/documents/${it.document_id}/pdf${it.source_page_number ? `#page=${it.source_page_number}` : ""}" target="_blank">PDF</a>` : ""}
                  <button class="btn btn-primary btn-xs" data-rq-action="confirm" data-rq-id="${it.id}">Confirm</button>
                  <button class="btn btn-outline btn-xs" data-rq-action="unresolved" data-rq-id="${it.id}">Unresolved</button>
                  <button class="btn btn-outline btn-xs" data-rq-action="reject" data-rq-id="${it.id}">Dismiss</button>
                </div>
              </div>
            </div>`
            )
            .join("")}
        </div>`;

      listEl.querySelectorAll("[data-rq-open]").forEach((btn) => {
        btn.addEventListener("click", () => CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-rq-open"))));
      });
      listEl.querySelectorAll("[data-rq-action]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const itemId = Number(btn.getAttribute("data-rq-id"));
          const action = btn.getAttribute("data-rq-action");
          btn.disabled = true;
          try {
            await CDSCOApi.resolveReviewQueueItem(itemId, { action, reviewer_notes: `Marked ${action} via V4 Data Quality dashboard` });
            const row = listEl.querySelector(`[data-rq-row="${itemId}"]`);
            if (row) row.remove();
          } catch (err) {
            btn.disabled = false;
            alert(err.message);
          }
        });
      });
    } catch (err) {
      listEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading live V4 data quality and coverage metrics</div>`;
    const dq = await CDSCOApi.getDataQuality();
    const ac = dq.archive_coverage || {};
    const eq = dq.extraction_quality || {};
    const ci = dq.canonical_identity || {};
    const cr = dq.component_roles || {};
    const rq = dq.review_queue || {};
    const ver = dq.versions || {};

    const validityRows = Object.entries(eq.record_validity_breakdown || {});
    const scopeRows = Object.entries(dq.regulatory_scope || {});
    const roleRows = Object.entries(cr.counts_by_role || {});
    const iuRows = Object.entries(dq.intended_use || {});
    const rqCatEntries = Object.entries(rq.pending_by_category || {});

    container.innerHTML = `
      <div class="stack-lg">
        <!-- Version & Live Coverage Strip -->
        <div class="notice-well" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
          <div>
            <div style="font-weight:500;">CDSCO RegIntel v${esc(ver.app_version || "4.0.0")} — Live Regulatory Data Integrity & Coverage</div>
            <div class="text-xs secondary" style="margin-top:2px;">
              Schema <span class="mono">${esc(ver.schema_version)}</span> &middot;
              Parser <span class="mono">${esc(ver.parser_version)}</span> &middot;
              Dictionary <span class="mono">${esc(ver.dictionary_version)}</span> &middot;
              All counts queried live from local SQLite
            </div>
          </div>
          <div class="row-wrap" style="gap:6px;">
            <span class="status-tag positive">${fmtNum(ac.documents_v4_audited)} / ${fmtNum(ac.total_documents)} PDFs audited (${ac.audit_coverage_percent}%)</span>
            <span class="status-tag">${fmtNum(eq.corrections_logged)} audit corrections</span>
          </div>
        </div>

        <!-- Primary Live KPIs -->
        <div class="grid-4">
          <div class="kpi-card">
            <div class="kpi-label">Genuine decisions</div>
            <div class="kpi-value tabular">${fmtNum(eq.genuine_decisions)}</div>
            <div class="kpi-sub">of ${fmtNum(eq.total_decision_rows)} total preserved rows</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Canonical drugs</div>
            <div class="kpi-value tabular">${fmtNum(ci.active_canonical_drugs)}</div>
            <div class="kpi-sub">${fmtNum(ci.single_ingredient_drugs)} single &middot; ${fmtNum(ci.fdc_drugs)} FDCs</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Cleanly mapped</div>
            <div class="kpi-value tabular">${ci.cleanly_mapped_percent_of_genuine}%</div>
            <div class="kpi-sub">${fmtNum((ci.mapping_status_breakdown || {}).mapped)} mapped &middot; ${fmtNum((ci.mapping_status_breakdown || {}).ambiguous)} ambiguous</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">V4 PDF recoveries</div>
            <div class="kpi-value tabular">${fmtNum(eq.v4_drug_names_recovered)}</div>
            <div class="kpi-sub">${fmtNum(eq.v4_manufacturers_recovered)} firms &middot; ${fmtNum(eq.v4_recommendations_repaired)} recs repaired</div>
          </div>
        </div>

        <!-- Clickable Drilldown Buttons -->
        <div class="panel">
          <div class="panel-head">
            <div>
              <div class="panel-title">Interactive integrity drilldowns</div>
              <div class="panel-sub">Inspect live records for any extraction, role, or reconciliation bucket</div>
            </div>
          </div>
          <div class="row-wrap" style="gap:8px;flex-wrap:wrap;">
            <button class="tab-chip" data-drill="recovered_v4" data-drill-title="V4 Layout-Recovered Drug Names">V4 PDF recovered (${fmtNum(eq.v4_drug_names_recovered)})</button>
            <button class="tab-chip" data-drill="unresolved_component_role" data-drill-title="Unresolved Component Roles (e.g. EDTA)">Unresolved component roles (${fmtNum(cr.unresolved_role_flags)})</button>
            <button class="tab-chip" data-drill="ambiguous" data-drill-title="Ambiguous Canonical Drug Mappings">Ambiguous drugs (${fmtNum((ci.mapping_status_breakdown || {}).ambiguous)})</button>
            <button class="tab-chip" data-drill="unresolved" data-drill-title="Remaining Unresolved Source Fragments">Unresolved fragments (${fmtNum((eq.record_validity_breakdown || {}).unresolved_fragment)})</button>
            <button class="tab-chip" data-drill="continuation_row" data-drill-title="Linked Continuation Rows">Linked continuations (${fmtNum((eq.record_validity_breakdown || {}).continuation_row)})</button>
            <button class="tab-chip" data-drill="duplicate_extraction" data-drill-title="Duplicate / Split Table Extractions">Split duplicates (${fmtNum((eq.record_validity_breakdown || {}).duplicate_extraction)})</button>
            <button class="tab-chip" data-drill="header_artifact" data-drill-title="Headers, Placeholders & Attendance Artifacts">Header / placeholder artifacts</button>
            <button class="tab-chip" data-drill="veterinary" data-drill-title="Veterinary & Dual-Use Records">Veterinary records (${fmtNum((dq.intended_use || {}).VETERINARY || 0)})</button>
          </div>
          <div id="dqDrillSlot" style="margin-top:16px;"></div>
        </div>

        <!-- Two-Column Breakdown: Record Validity + Source Archive Coverage -->
        <div class="grid-2">
          <div class="panel">
            <div class="panel-head">
              <div>
                <div class="panel-title">Record validity & extraction audit</div>
                <div class="panel-sub">Non-destructive classification of all ${fmtNum(eq.total_decision_rows)} preserved decision rows</div>
              </div>
            </div>
            <table class="data-table">
              <thead><tr><th>Classification</th><th style="text-align:right;">Rows</th></tr></thead>
              <tbody>
                ${validityRows.map(([k, v]) => `<tr><td>${esc(labelForKey(k))}</td><td class="tabular" style="text-align:right;font-weight:500;">${fmtNum(v)}</td></tr>`).join("")}
                <tr><td>Valid manufacturers (audited)</td><td class="tabular" style="text-align:right;font-weight:500;">${fmtNum(ci.manufacturers_valid)} <span class="text-xs muted">(${fmtNum(ci.manufacturers_invalid_flagged)} invalid flagged)</span></td></tr>
                <tr><td>Canonical drug redirects preserved</td><td class="tabular" style="text-align:right;font-weight:500;">${fmtNum(ci.canonical_redirects)}</td></tr>
              </tbody>
            </table>
          </div>

          <div class="panel">
            <div class="panel-head">
              <div>
                <div class="panel-title">Formulation component roles & intended use</div>
                <div class="panel-sub">Formulation-scoped role separation (never global substance locking)</div>
              </div>
            </div>
            <table class="data-table">
              <thead><tr><th>Component role</th><th style="text-align:right;">Assignments</th></tr></thead>
              <tbody>
                ${roleRows.map(([k, v]) => `<tr><td>${esc(labelForKey(k))}</td><td class="tabular" style="text-align:right;font-weight:500;">${fmtNum(v)}</td></tr>`).join("")}
              </tbody>
            </table>
            <div class="text-xs secondary" style="margin-top:12px;">
              <strong>Intended use (genuine decisions):</strong>
              ${iuRows.map(([k, v]) => `${esc(k)}: ${fmtNum(v)}`).join(" · ")}
            </div>
          </div>
        </div>

        <!-- Source Coverage & Regulatory Scope -->
        <div class="grid-2">
          <div class="panel">
            <div class="panel-head">
              <div>
                <div class="panel-title">CDSCO archive source coverage</div>
                <div class="panel-sub">${fmtNum(ac.local_pdfs_present)} local PDFs present on disk across ${fmtNum((ac.sources || []).length)} indexed source categories</div>
              </div>
            </div>
            <div style="overflow-x:auto;">
              <table class="data-table">
                <thead><tr><th>Source</th><th style="text-align:right;">Docs</th><th style="text-align:right;">Genuine</th><th>Date span</th></tr></thead>
                <tbody>
                  ${(ac.sources || [])
                    .map(
                      (s) => `
                    <tr>
                      <td><strong>${esc(s.code)}</strong> <span class="text-xs secondary">${esc(s.name)}</span></td>
                      <td class="tabular" style="text-align:right;">${fmtNum(s.documents)}</td>
                      <td class="tabular" style="text-align:right;">${fmtNum(s.genuine_decisions)}</td>
                      <td class="mono text-xs secondary">${esc(s.earliest_date || "—")} – ${esc(s.latest_date || "—")}</td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div class="panel">
            <div class="panel-head">
              <div>
                <div class="panel-title">Regulatory scope types</div>
                <div class="panel-sub">Independent regulatory actions (never collapsed into a single status)</div>
              </div>
            </div>
            <table class="data-table">
              <thead><tr><th>Regulatory scope</th><th style="text-align:right;">Decisions</th></tr></thead>
              <tbody>
                ${scopeRows.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="tabular" style="text-align:right;font-weight:500;">${fmtNum(v)}</td></tr>`).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Categorized V4 Review Queue -->
        <div class="panel">
          <div class="panel-head">
            <div>
              <div class="panel-title">Structured review queue (${fmtNum(rq.pending_total)} pending · ${fmtNum(rq.resolved_total)} resolved)</div>
              <div class="panel-sub">Confirm, mark unresolved, dismiss, or inspect original source PDFs with audit trail</div>
            </div>
          </div>
          <div class="row-wrap" style="gap:6px;margin-bottom:14px;flex-wrap:wrap;" id="dqQueueTabs">
            <button class="tab-chip active" data-rq-cat="all">All (${fmtNum(rq.pending_total)})</button>
            ${rqCatEntries.map(([cat, cnt]) => `<button class="tab-chip" data-rq-cat="${esc(cat)}">${esc(labelForKey(cat))} (${fmtNum(cnt)})</button>`).join("")}
          </div>
          <div id="dqQueueBody"></div>
        </div>

        <!-- Honest Coverage Limitations -->
        <div class="notice-well">
          <div style="font-weight:500;margin-bottom:6px;">Known archive coverage limitations</div>
          <ul style="margin:0;padding-left:18px;font-size:12.5px;color:var(--text-secondary);line-height:1.6;">
            ${(dq.known_limitations || []).map((l) => `<li>${esc(l)}</li>`).join("")}
          </ul>
        </div>
      </div>
    `;

    const drillSlot = container.querySelector("#dqDrillSlot");
    container.querySelectorAll("[data-drill]").forEach((btn) => {
      btn.addEventListener("click", () => {
        loadDrilldown(drillSlot, btn.getAttribute("data-drill"), btn.getAttribute("data-drill-title"));
      });
    });

    container.querySelectorAll("[data-rq-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        container.querySelectorAll("[data-rq-cat]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        loadReviewQueue(container, btn.getAttribute("data-rq-cat"));
      });
    });

    loadReviewQueue(container, "all");
  }

  return { render };
})();
