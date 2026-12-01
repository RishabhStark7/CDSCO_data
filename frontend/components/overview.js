/* Overview — Asymmetric Split with Focused Telemetry Chart Moment & Live Approval Preview */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;
  let activeFeedFilter = "approvals";

  function shortStatusLabel(r) {
    if (r.restriction_signal && r.restriction_signal.is_restricted) {
      const rs = r.restriction_signal;
      const gaz = rs.gazette_number ? `${rs.gazette_number}` : "";
      if (rs.category === "banned_sale") {
        return { text: rs.is_banned_for_sale ? "Banned (Sec. 26A)" : "Banned (Stayed)", cls: "negative", basis: gaz || "Sec. 26A" };
      }
      if (rs.category === "schedule_control") {
        return { text: "Schedule control", cls: "warn", basis: gaz || "Drugs Rules, 1945" };
      }
      if (rs.category === "adr_safety") {
        return { text: "ADR alert", cls: "warn", basis: "Label safety update" };
      }
      if (rs.category === "restricted_use") {
        return { text: "Restricted", cls: "warn", basis: gaz || "CDSCO order" };
      }
      return { text: "Prohibition", cls: "negative", basis: "" };
    }
    if (r.approval_signal && r.approval_signal.is_inferred_approved) {
      return { text: "Approved", cls: "positive", basis: approvalBasisShort(r.approval_signal) };
    }
    const raw = r.decision_classification || "";
    const low = raw.toLowerCase();
    if (low.includes("banned") || low.includes("sec. 26a")) {
      return { text: "Banned (Sec. 26A)", cls: "negative", basis: r.application_number || r.meeting_number || "" };
    }
    if (low.includes("restricted / regulated")) {
      return { text: "Restricted", cls: "warn", basis: r.application_number || r.meeting_number || "" };
    }
    if (low.includes("safety / adr")) {
      return { text: "ADR alert", cls: "warn", basis: "Label safety update" };
    }
    if (low.includes("prohibition")) return { text: "Prohibition", cls: "negative", basis: "" };
    if (low.includes("not recommended")) return { text: "Not recommended", cls: "negative", basis: "" };
    if (low.includes("approval") || low.includes("permission") || low.includes("clinical trial recommended")) {
      return { text: "Recommended", cls: "positive", basis: "" };
    }
    if (low.includes("deferred")) return { text: "Deferred", cls: "warn", basis: "" };
    if (low.includes("revised") || low.includes("additional") || low.includes("further") || low.includes("referred")) {
      return { text: "Under review", cls: "warn", basis: "" };
    }
    if (low.includes("amendment") || low.includes("package insert") || low.includes("indication")) {
      return { text: "Label update", cls: "", basis: "" };
    }
    return { text: raw || "Record", cls: "", basis: "" };
  }

  function approvalBasisShort(sig) {
    if (!sig) return "";
    const b = sig.approval_basis || "";
    const kind = sig.drug_type_label ? (sig.drug_type_label === "FDC" ? "FDC" : "Single salt") : "";
    if (sig.is_official_approved || b.includes("Official CDSCO")) {
      return kind ? `${kind} · Official CDSCO list` : "Official CDSCO list";
    }
    if (b.includes("Phase III") && b.includes("Phase IV")) return kind ? `${kind} · Phase III and IV` : "Phase III and IV";
    if (b.includes("Phase IV") || b.includes("PMS")) return kind ? `${kind} · Phase IV / PMS` : "Phase IV / PMS";
    if (b.includes("Phase III")) return kind ? `${kind} · Phase III cleared` : "Phase III cleared";
    return kind;
  }

  function displayDrugAndMfr(r) {
    let drug = (r.drug_name || "").trim();
    let mfr = (r.manufacturer_name || "").trim();
    if (!drug && mfr && (mfr.includes("+") || mfr.includes("%") || /^FDC\//i.test(mfr))) {
      drug = mfr;
      mfr = "";
    }
    return { drug: drug || "Regulatory record", mfr };
  }

  function renderDecisionCard(r) {
    const st = shortStatusLabel(r);
    const { drug, mfr } = displayDrugAndMfr(r);
    const snippet = CDSCOCharts.cleanText(
      (r.restriction_signal && r.restriction_signal.evidence_excerpt) ||
      (r.approval_signal && r.approval_signal.evidence_excerpt) ||
      r.recommendation_summary ||
      r.exact_recommendation ||
      ""
    ).slice(0, 175);

    const comm = r.committee_code || r.committee_name || "CDSCO";
    const sub = r.subdivision_name ? r.subdivision_name.replace(/^SEC\s*/i, "") : "";
    const metaParts = [
      mfr,
      sub ? `${comm} (${sub})` : comm,
      r.meeting_date || "",
      st.basis,
    ].filter(Boolean);

    return `
      <article class="decision-card" data-open-dec="${r.id}">
        <div class="dc-top">
          <div style="min-width:0;flex:1;">
            <div class="dc-drug">${esc(drug)}</div>
            <div class="dc-meta">${metaParts.map((p) => `<span>${esc(p)}</span>`).join("<span>&middot;</span>")}</div>
          </div>
          <span class="status-tag ${st.cls}">${esc(st.text)}</span>
        </div>

        <div class="dc-summary">${esc(snippet)}</div>

        <div class="dc-foot">
          <button class="btn-link" data-open-timeline="${esc(drug)}" onclick="event.stopPropagation()">Timeline</button>
          <div class="row-wrap" style="gap:8px;">
            ${
              r.original_pdf_url
                ? `<a class="btn btn-outline btn-xs" href="${esc(r.original_pdf_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">PDF</a>`
                : r.document_id
                ? `<a class="btn btn-outline btn-xs" href="/api/documents/${r.document_id}/pdf" target="_blank" onclick="event.stopPropagation()">PDF</a>`
                : ""
            }
            <button class="btn btn-outline btn-xs" data-open-dec="${r.id}" onclick="event.stopPropagation()">Details</button>
          </div>
        </div>
      </article>
    `;
  }

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading overview</div>`;
    const [ov, charts, approvedRes] = await Promise.all([
      CDSCOApi.getOverview(),
      CDSCOApi.getCharts(),
      CDSCOApi.getApprovedSignals({ signal: "all", limit: 6 }).catch(() => ({ total: 0, unique_drugs: 0, results: [] })),
    ]);

    const k = ov.kpis;
    const pct = k.total_documents > 0 ? Math.round((k.extracted_documents / k.total_documents) * 100) : 0;
    const remaining = Math.max(0, (k.total_documents || 0) - (k.extracted_documents || 0));
    const latestMonth = (charts.monthly_activity && charts.monthly_activity.length)
      ? charts.monthly_activity[charts.monthly_activity.length - 1]
      : null;

    container.innerHTML = `
      <div class="stack">
        <!-- Row 1: Four Compact Tabular Stat Cards (Numbers Only, No Decoration) -->
        <section class="stat-grid">
          <div class="stat-card">
            <div class="stat-label">Indexed decisions</div>
            <div class="stat-value">${(k.total_decisions || 0).toLocaleString()}</div>
            <div class="stat-meta">${(k.extracted_documents || 0).toLocaleString()} PDFs processed</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Approved drugs</div>
            <div class="stat-value">${(approvedRes.unique_drugs || 0).toLocaleString()}</div>
            <div class="stat-meta">Phase IV / PMS and Phase III cleared</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Unique drugs</div>
            <div class="stat-value">${(k.unique_drugs || 0).toLocaleString()}</div>
            <div class="stat-meta">${(k.unique_manufacturers || 0).toLocaleString()} manufacturers</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Archive coverage</div>
            <div class="stat-value">${pct}%</div>
            <div class="stat-meta">${remaining === 0 ? "All discovered PDFs indexed" : `${remaining.toLocaleString()} PDFs remaining`}</div>
          </div>
        </section>

        <!-- Row 2: Asymmetric Split — Primary Telemetry Chart Moment (65%) + Live Approval Preview (35%) -->
        <section class="split-asymmetric">
          <div class="card telemetry-card">
            <div class="section-head">
              <div>
                <h2 class="section-title">Monthly regulatory activity</h2>
                <div class="text-xs muted" style="margin-top:4px;">
                  ${latestMonth ? `Latest period ${esc(latestMonth.label)} recorded ${latestMonth.value.toLocaleString()} committee decisions` : "CDSCO committee decisions by month"}
                </div>
              </div>
              <div class="chart-legend">
                <span class="legend-item"><span class="legend-swatch" style="background:#c92a38;"></span>Peak month</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#171717;"></span>Latest</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#e4e4e7;"></span>Prior</span>
              </div>
            </div>
            <div id="chartMonthly" class="telemetry-wrap"></div>
          </div>

          <!-- Real Code-Based Product Preview: Live Recent Approvals -->
          <div class="card">
            <div class="section-head">
              <h2 class="section-title">Recent approvals</h2>
              <button class="btn-link" id="openApprovedLink">View all</button>
            </div>
            <div class="preview-list" id="liveApprovalPreview">
              ${
                (approvedRes.results || []).length === 0
                  ? `<div class="muted text-sm">No approval records indexed yet</div>`
                  : (approvedRes.results || [])
                      .slice(0, 6)
                      .map((r) => {
                        const { drug, mfr } = displayDrugAndMfr(r);
                        const basis = approvalBasisShort(r.approval_signal);
                        return `
                          <div class="preview-row" data-open-dec="${r.id}">
                            <div style="min-width:0;flex:1;">
                              <div class="preview-drug">${esc(drug)}</div>
                              <div class="preview-meta">${esc([mfr, basis].filter(Boolean).join(" · ") || r.committee_code || "SEC")}</div>
                            </div>
                            <span class="col-date">${esc(r.meeting_date || "—")}</span>
                          </div>`;
                      })
                      .join("")
              }
            </div>
          </div>
        </section>

        <!-- Row 3: Recent Decisions Stream + Compact Committee Breakdown -->
        <section class="split-asymmetric">
          <div class="card">
            <div class="section-head">
              <h2 class="section-title">Committee decisions</h2>
              <button class="btn-link" id="seeAllFeedLink">Open search</button>
            </div>

            <div class="tab-strip" id="homeFeedPills" style="margin-bottom:16px;">
              <button class="tab-chip ${activeFeedFilter === "approvals" ? "active" : ""}" data-feed="approvals">Approved</button>
              <button class="tab-chip ${activeFeedFilter === "restrictions" ? "active" : ""}" data-feed="restrictions">Banned / restricted</button>
              <button class="tab-chip ${activeFeedFilter === "latest" ? "active" : ""}" data-feed="latest">Latest</button>
              <button class="tab-chip ${activeFeedFilter === "phase4" ? "active" : ""}" data-feed="phase4">Phase IV / PMS</button>
              <button class="tab-chip ${activeFeedFilter === "phase3" ? "active" : ""}" data-feed="phase3">Phase III cleared</button>
              <button class="tab-chip ${activeFeedFilter === "SEC" ? "active" : ""}" data-feed="SEC">SEC</button>
              <button class="tab-chip ${activeFeedFilter === "DTAB" ? "active" : ""}" data-feed="DTAB">DTAB</button>
              <button class="tab-chip ${activeFeedFilter === "TC" ? "active" : ""}" data-feed="TC">Technical</button>
            </div>

            <div id="homeFeedTable">
              <div class="loading-box">Loading decisions</div>
            </div>
          </div>

          <div class="card">
            <div class="section-head">
              <h2 class="section-title">Volume by committee</h2>
              <button class="btn-link" id="openCommitteesLink">Explore</button>
            </div>
            <div id="chartCommittee"></div>

            <div class="section-head" style="margin-top:24px;">
              <h2 class="section-title">Top SEC subdivisions</h2>
            </div>
            <div id="chartSubdiv"></div>
          </div>
        </section>
      </div>
    `;

    CDSCOCharts.renderMonthlyColumns(document.getElementById("chartMonthly"), charts.monthly_activity);
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartCommittee"), charts.committee_wise, true);
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartSubdiv"), charts.sec_subdivisions, false);

    document.getElementById("openApprovedLink").addEventListener("click", () => window.CDSCOApp.navigate("approved"));
    document.getElementById("openCommitteesLink").addEventListener("click", () => window.CDSCOApp.navigate("committees"));
    document.getElementById("liveApprovalPreview").querySelectorAll("[data-open-dec]").forEach((el) => {
      el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
    });

    const feedTable = document.getElementById("homeFeedTable");

    async function loadFeed(filterKey) {
      activeFeedFilter = filterKey;
      feedTable.innerHTML = `<div class="loading-box">Loading decisions</div>`;
      try {
        let rows = [];
        if (filterKey === "approvals") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "all", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "restrictions") {
          const d = await CDSCOApi.getRestrictions({ category: "all", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "phase4") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "phase4_pms", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "phase3") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "phase3_cleared", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "latest") {
          const d = await CDSCOApi.search({ q: "", sort: "newest", limit: 10 });
          rows = d.results || [];
        } else {
          const d = await CDSCOApi.search({ q: "", committee: filterKey, sort: "newest", limit: 10 });
          rows = d.results || [];
        }

        if (!rows.length) {
          feedTable.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No records match this filter</div>`;
          return;
        }

        feedTable.innerHTML = `
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Drug</th>
                  <th>Committee</th>
                  <th>Status</th>
                  <th style="text-align:right;">Source</th>
                </tr>
              </thead>
              <tbody>
                ${rows
                  .map((r) => {
                    const st = shortStatusLabel(r);
                    const { drug, mfr } = displayDrugAndMfr(r);
                    return `
                      <tr class="clickable-row" tabindex="0" data-open-dec="${r.id}">
                        <td class="col-date">${esc(r.meeting_date || "—")}</td>
                        <td>
                          <div style="font-weight:500;">${esc(drug)}</div>
                          ${mfr ? `<div class="text-xs muted">${esc(mfr)}</div>` : ""}
                        </td>
                        <td class="text-xs secondary">${esc(r.committee_code || r.committee_name || "CDSCO")}</td>
                        <td><span class="status-tag ${st.cls}">${esc(st.text)}</span></td>
                        <td style="text-align:right;white-space:nowrap;">
                          ${
                            r.original_pdf_url
                              ? `<a class="btn btn-outline btn-xs" href="${esc(r.original_pdf_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">PDF</a>`
                              : "—"
                          }
                        </td>
                      </tr>`;
                  })
                  .join("")}
              </tbody>
            </table>
          </div>
        `;

        feedTable.querySelectorAll("[data-open-dec]").forEach((tr) => {
          const open = () => window.CDSCOApp.openDecisionModal(Number(tr.getAttribute("data-open-dec")));
          tr.addEventListener("click", open);
          tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
        });
      } catch (err) {
        feedTable.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    document.getElementById("seeAllFeedLink").addEventListener("click", () => {
      if (activeFeedFilter === "restrictions") {
        window.CDSCOApp.navigate("restrictions", { category: "all" });
      } else if (["approvals", "phase4", "phase3"].includes(activeFeedFilter)) {
        window.CDSCOApp.navigate("approved", { signal: activeFeedFilter === "phase4" ? "phase4_pms" : activeFeedFilter === "phase3" ? "phase3_cleared" : "all" });
      } else if (["SEC", "DTAB", "TC"].includes(activeFeedFilter)) {
        window.CDSCOApp.navigate("search", { query: "", filters: { committee: activeFeedFilter } });
      } else {
        window.CDSCOApp.navigate("search", { query: "" });
      }
    });

    document.querySelectorAll("#homeFeedPills button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#homeFeedPills button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        loadFeed(btn.getAttribute("data-feed"));
      });
    });

    await loadFeed(activeFeedFilter);
  }

  return { render, renderDecisionCard, shortStatusLabel, displayDrugAndMfr };
})();
