/* Overview — Actionable Time-Windowed Regulatory Intelligence Dashboard */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;
  let activeWindow = "30d";
  let activeFeedFilter = "approvals";
  let activePreviewTab = "approvals";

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

  function formatDelta(curr, prev) {
    const diff = (curr || 0) - (prev || 0);
    if (prev === undefined || prev === null) return "";
    if (diff === 0) return `Same as prior (${prev})`;
    return `${diff > 0 ? "+" : ""}${diff} vs prior (${prev})`;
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

    const iuHtml =
      window.DrugMonographView && r.intended_use_category
        ? window.DrugMonographView.intendedUseBadge(r.intended_use_category, r.target_species)
        : "";
    const monoUid = r.canonical_drug_uid || "";

    return `
      <article class="decision-card" data-open-dec="${r.id}">
        <div class="dc-top">
          <div style="min-width:0;flex:1;">
            <div class="dc-drug">${esc(drug)}</div>
            <div class="dc-meta">${metaParts.map((p) => `<span>${esc(p)}</span>`).join("<span>&middot;</span>")}</div>
          </div>
          <div class="row-wrap" style="gap:4px;align-items:center;">
            ${iuHtml}
            <span class="status-tag ${st.cls}">${esc(st.text)}</span>
          </div>
        </div>

        <div class="dc-summary">${esc(snippet)}</div>

        <div class="dc-foot">
          <div class="row-wrap" style="gap:10px;">
            ${
              monoUid
                ? `<button class="btn-link" data-open-monograph="${esc(monoUid)}" onclick="event.stopPropagation()">Drug monograph</button>`
                : ""
            }
            <button class="btn-link" data-open-timeline="${esc(drug)}" onclick="event.stopPropagation()">Timeline</button>
          </div>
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
    container.innerHTML = `<div class="loading-box">Loading regulatory intelligence</div>`;
    const [insights, charts] = await Promise.all([
      CDSCOApi.getOverviewInsights(activeWindow),
      CDSCOApi.getCharts(),
    ]);

    const win = insights.window;
    const cur = insights.current;
    const prev = insights.previous;
    const arch = insights.archive_totals || {};
    const pct = arch.total_documents > 0 ? Math.round((arch.extracted_documents / arch.total_documents) * 100) : 0;
    const latestMonth = (charts.monthly_activity && charts.monthly_activity.length)
      ? charts.monthly_activity[charts.monthly_activity.length - 1]
      : null;

    const previewItems = activePreviewTab === "restrictions"
      ? (insights.latest_restrictions || [])
      : (insights.latest_approvals || []);

    container.innerHTML = `
      <div class="stack">
        <!-- Time Window Bar -->
        <div class="row-wrap" style="justify-content:space-between;align-items:center;">
          <div>
            <div style="font-size:15px;font-weight:500;color:var(--text-primary);">${esc(win.label)} regulatory activity</div>
            <div class="text-xs muted tabular" style="margin-top:2px;">
              ${esc(win.date_from)} to ${esc(win.date_to)} &middot; ${cur.total_decisions.toLocaleString()} CDSCO decisions recorded
            </div>
          </div>
          <div class="segmented" id="overviewWindowSwitch" role="group" aria-label="Time range">
            <button class="seg-btn ${activeWindow === "7d" ? "active" : ""}" data-win="7d">7 days</button>
            <button class="seg-btn ${activeWindow === "30d" ? "active" : ""}" data-win="30d">30 days</button>
            <button class="seg-btn ${activeWindow === "90d" ? "active" : ""}" data-win="90d">90 days</button>
            <button class="seg-btn ${activeWindow === "1y" ? "active" : ""}" data-win="1y">12 months</button>
          </div>
        </div>

        <!-- Row 1: Four Clickable Actionable KPI Cards -->
        <section class="stat-grid">
          <button class="stat-card clickable" id="kpiApprovedCard">
            <div class="stat-top">
              <div class="stat-label">Approved</div>
              <div class="stat-delta">${esc(formatDelta(cur.approved.total, prev.approved_total))}</div>
            </div>
            <div class="stat-value">${cur.approved.total.toLocaleString()}</div>
            <div class="stat-meta">${cur.approved.single_salts.toLocaleString()} single salts &middot; ${cur.approved.fdcs.toLocaleString()} FDCs</div>
          </button>

          <button class="stat-card clickable" id="kpiRestrictionsCard">
            <div class="stat-top">
              <div class="stat-label">Bans and restrictions</div>
              <div class="stat-delta">${esc(formatDelta(cur.restrictions.total, prev.restrictions_total))}</div>
            </div>
            <div class="stat-value">${cur.restrictions.total.toLocaleString()}</div>
            <div class="stat-meta">${cur.restrictions.bans_sec26a} bans &middot; ${cur.restrictions.restricted_use + cur.restrictions.schedule_controls} restricted &middot; ${cur.restrictions.adr_alerts} ADR alerts</div>
          </button>

          <button class="stat-card clickable" id="kpiPipelineCard">
            <div class="stat-top">
              <div class="stat-label">Clinical trials cleared</div>
              <div class="stat-delta">${esc(formatDelta(cur.pipeline.clinical_trials_recommended, prev.clinical_trials_recommended))}</div>
            </div>
            <div class="stat-value">${cur.pipeline.clinical_trials_recommended.toLocaleString()}</div>
            <div class="stat-meta">${cur.pipeline.label_updates.toLocaleString()} label / package insert updates</div>
          </button>

          <button class="stat-card clickable" id="kpiScrutinyCard">
            <div class="stat-top">
              <div class="stat-label">Rejections and queries</div>
              <div class="stat-delta">${esc(formatDelta(cur.scrutiny.total, prev.scrutiny_total))}</div>
            </div>
            <div class="stat-value">${cur.scrutiny.total.toLocaleString()}</div>
            <div class="stat-meta">${cur.scrutiny.rejected.toLocaleString()} not recommended &middot; ${cur.scrutiny.deferred_or_data_requested.toLocaleString()} deferred / data</div>
          </button>
        </section>

        <!-- Row 2: Compliance Pulse (Latest Actionable Regulatory Changes) -->
        ${
          (insights.compliance_pulse || []).length
            ? `
          <section class="card card-compact">
            <div class="section-head" style="margin-bottom:12px;">
              <h2 class="section-title">Latest compliance actions</h2>
              <button class="btn-link" id="openRestrictionsPulseBtn">All bans and restrictions</button>
            </div>
            <div class="pulse-grid">
              ${insights.compliance_pulse
                .map(
                  (item, idx) => `
                <button class="pulse-row" data-pulse-idx="${idx}">
                  <span class="status-tag ${esc(item.tag_cls)}" style="flex-shrink:0;">${esc(item.tag)}</span>
                  <span class="pulse-title" title="${esc(item.title)}">${esc(item.title)}</span>
                  <span class="col-date" style="flex-shrink:0;">${esc(item.date || "—")}</span>
                </button>`
                )
                .join("")}
            </div>
          </section>`
            : ""
        }

        <!-- Row 3: Asymmetric Split — Monthly Telemetry Chart (65%) + Live Approvals / Bans Preview (35%) -->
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

          <div class="card">
            <div class="section-head" style="margin-bottom:12px;">
              <div class="segmented" id="previewTabSwitch">
                <button class="seg-btn ${activePreviewTab === "approvals" ? "active" : ""}" data-ptab="approvals">Approvals</button>
                <button class="seg-btn ${activePreviewTab === "restrictions" ? "active" : ""}" data-ptab="restrictions">Bans &amp; alerts</button>
              </div>
              <button class="btn-link" id="openPreviewAllBtn">View all</button>
            </div>
            <div class="preview-list" id="liveActionPreview">
              ${
                previewItems.length === 0
                  ? `<div class="muted text-sm" style="padding:12px 0;">No items in this window — try 90 days or 12 months</div>`
                  : previewItems
                      .slice(0, 6)
                      .map((r) => {
                        const { drug, mfr } = displayDrugAndMfr(r);
                        const st = shortStatusLabel(r);
                        const subMeta = activePreviewTab === "restrictions"
                          ? [st.text, st.basis].filter(Boolean).join(" · ")
                          : [mfr, st.basis].filter(Boolean).join(" · ");
                        return `
                          <div class="preview-row" data-open-dec="${r.id}">
                            <div style="min-width:0;flex:1;">
                              <div class="preview-drug">${esc(drug)}</div>
                              <div class="preview-meta">${esc(subMeta || r.committee_code || "CDSCO")}</div>
                            </div>
                            <span class="col-date">${esc(r.meeting_date || "—")}</span>
                          </div>`;
                      })
                      .join("")
              }
            </div>
          </div>
        </section>

        <!-- Row 4: Actionable Decisions Stream (65%) + Therapeutic & Applicant Hotspots (35%) -->
        <section class="split-asymmetric">
          <div class="card">
            <div class="section-head">
              <h2 class="section-title">Decision stream</h2>
              <button class="btn-link" id="seeAllFeedLink">Open search</button>
            </div>

            <div class="tab-strip" id="homeFeedPills" style="margin-bottom:16px;">
              <button class="tab-chip ${activeFeedFilter === "approvals" ? "active" : ""}" data-feed="approvals">Approved</button>
              <button class="tab-chip ${activeFeedFilter === "restrictions" ? "active" : ""}" data-feed="restrictions">Banned / restricted</button>
              <button class="tab-chip ${activeFeedFilter === "rejections" ? "active" : ""}" data-feed="rejections">Rejections</button>
              <button class="tab-chip ${activeFeedFilter === "trials" ? "active" : ""}" data-feed="trials">Clinical trials</button>
              <button class="tab-chip ${activeFeedFilter === "labels" ? "active" : ""}" data-feed="labels">Label updates</button>
              <button class="tab-chip ${activeFeedFilter === "latest" ? "active" : ""}" data-feed="latest">Latest</button>
            </div>

            <div id="homeFeedTable">
              <div class="loading-box">Loading decisions</div>
            </div>
          </div>

          <div class="card">
            <div class="section-head" style="margin-bottom:10px;">
              <h2 class="section-title">Active therapeutic areas</h2>
              <span class="text-xs muted">${esc(win.label)}</span>
            </div>
            <div class="hotspot-list" id="therapeuticHotspots">
              ${
                (cur.top_therapeutic_areas || []).length === 0
                  ? `<div class="text-xs muted">No SEC meetings in this window</div>`
                  : cur.top_therapeutic_areas
                      .map(
                        (t) => `
                    <div class="hotspot-row" data-subdiv="${esc(t.label)}">
                      <span class="hotspot-name">${esc(t.label)}</span>
                      <span class="hotspot-count">${t.value.toLocaleString()}</span>
                    </div>`
                      )
                      .join("")
              }
            </div>

            <div class="section-head" style="margin-top:20px;margin-bottom:10px;">
              <h2 class="section-title">Most active applicants</h2>
              <button class="btn-link" id="openMfrsLink">All</button>
            </div>
            <div class="hotspot-list" id="applicantHotspots">
              ${
                (cur.top_applicants || []).length === 0
                  ? `<div class="text-xs muted">No manufacturer activity in this window</div>`
                  : cur.top_applicants
                      .map(
                        (m) => `
                    <div class="hotspot-row" data-mfr="${esc(m.label)}">
                      <span class="hotspot-name">${esc(m.label)}</span>
                      <span class="hotspot-count">${m.value.toLocaleString()}</span>
                    </div>`
                      )
                      .join("")
              }
            </div>
          </div>
        </section>

        <!-- Quiet Archive Coverage Footer -->
        <div class="row-wrap" style="justify-content:space-between;padding:4px 2px;font-size:12px;color:var(--text-muted);">
          <span class="tabular">
            Archive: ${(arch.total_decisions || 0).toLocaleString()} total decisions &middot;
            ${(arch.total_bans_and_restrictions || 0).toLocaleString()} bans &amp; restrictions &middot;
            ${(arch.extracted_documents || 0).toLocaleString()} / ${(arch.total_documents || 0).toLocaleString()} PDFs (${pct}%)
          </span>
          <button class="btn-link" id="openArchiveSettingsBtn" style="font-size:12px;">Sync and settings</button>
        </div>
      </div>
    `;

    CDSCOCharts.renderMonthlyColumns(document.getElementById("chartMonthly"), charts.monthly_activity);

    // Window switcher
    document.querySelectorAll("#overviewWindowSwitch button").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeWindow = btn.getAttribute("data-win");
        render(container);
      });
    });

    // Clickable KPI cards -> direct filtered views
    document.getElementById("kpiApprovedCard").addEventListener("click", () =>
      window.CDSCOApp.navigate("approved", { signal: "all" })
    );
    document.getElementById("kpiRestrictionsCard").addEventListener("click", () =>
      window.CDSCOApp.navigate("restrictions", { category: "all" })
    );
    document.getElementById("kpiPipelineCard").addEventListener("click", () =>
      window.CDSCOApp.navigate("search", {
        query: "",
        filters: { classification: "Clinical Trial Recommended", date_from: win.date_from },
      })
    );
    document.getElementById("kpiScrutinyCard").addEventListener("click", () =>
      window.CDSCOApp.navigate("search", {
        query: "",
        filters: { classification: "Not Recommended", date_from: win.date_from },
      })
    );

    const pulseAllBtn = document.getElementById("openRestrictionsPulseBtn");
    if (pulseAllBtn) {
      pulseAllBtn.addEventListener("click", () => window.CDSCOApp.navigate("restrictions", { category: "all" }));
    }
    container.querySelectorAll("[data-pulse-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = insights.compliance_pulse[Number(btn.getAttribute("data-pulse-idx"))];
        if (!item) return;
        if (item.action_view) {
          window.CDSCOApp.navigate(item.action_view, item.action_opts || {});
        } else if (item.decision_id) {
          window.CDSCOApp.openDecisionModal(item.decision_id);
        }
      });
    });

    // Right preview toggle (Approvals vs Bans & alerts)
    document.querySelectorAll("#previewTabSwitch button").forEach((btn) => {
      btn.addEventListener("click", () => {
        activePreviewTab = btn.getAttribute("data-ptab");
        render(container);
      });
    });
    document.getElementById("openPreviewAllBtn").addEventListener("click", () => {
      window.CDSCOApp.navigate(activePreviewTab === "restrictions" ? "restrictions" : "approved");
    });
    document.getElementById("liveActionPreview").querySelectorAll("[data-open-dec]").forEach((el) => {
      el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
    });

    // Therapeutic & applicant hotspot clicks
    container.querySelectorAll("[data-subdiv]").forEach((el) => {
      el.addEventListener("click", () =>
        window.CDSCOApp.navigate("search", {
          query: "",
          filters: { committee: "SEC", subdivision: `SEC ${el.getAttribute("data-subdiv")}`, date_from: win.date_from },
        })
      );
    });
    container.querySelectorAll("[data-mfr]").forEach((el) => {
      el.addEventListener("click", () =>
        window.CDSCOApp.navigate("search", {
          query: "",
          filters: { manufacturer: el.getAttribute("data-mfr"), date_from: win.date_from },
        })
      );
    });
    document.getElementById("openMfrsLink").addEventListener("click", () => window.CDSCOApp.navigate("manufacturers"));
    document.getElementById("openArchiveSettingsBtn").addEventListener("click", () => window.CDSCOApp.navigate("updates"));

    // Decision stream loader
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
        } else if (filterKey === "rejections") {
          const d = await CDSCOApi.search({ q: "", classification: "Not Recommended", sort: "newest", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "trials") {
          const d = await CDSCOApi.search({ q: "", classification: "Clinical Trial Recommended", sort: "newest", limit: 10 });
          rows = d.results || [];
        } else if (filterKey === "labels") {
          const d = await CDSCOApi.search({ q: "", classification: "Package Insert Update Recommended", sort: "newest", limit: 10 });
          rows = d.results || [];
        } else {
          const d = await CDSCOApi.search({ q: "", sort: "newest", limit: 10 });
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
                  <th>Source</th>
                  <th>Status</th>
                  <th style="text-align:right;">PDF</th>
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
      } else if (activeFeedFilter === "approvals") {
        window.CDSCOApp.navigate("approved", { signal: "all" });
      } else if (activeFeedFilter === "rejections") {
        window.CDSCOApp.navigate("search", { query: "", filters: { classification: "Not Recommended" } });
      } else if (activeFeedFilter === "trials") {
        window.CDSCOApp.navigate("search", { query: "", filters: { classification: "Clinical Trial Recommended" } });
      } else if (activeFeedFilter === "labels") {
        window.CDSCOApp.navigate("search", { query: "", filters: { classification: "Package Insert Update Recommended" } });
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
