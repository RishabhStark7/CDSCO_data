/* Overview Dashboard View — Clean 1mg Theme & 8px Grid */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading overview...</div>`;
    const [ov, charts] = await Promise.all([CDSCOApi.getOverview(), CDSCOApi.getCharts()]);
    const k = ov.kpis;
    const layers = ov.data_layers;

    container.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card accent-coral">
          <div class="kpi-label">Documents</div>
          <div class="kpi-value">${k.total_documents}</div>
          <div class="kpi-sub">${k.extracted_documents} extracted</div>
        </div>
        <div class="kpi-card accent-green">
          <div class="kpi-label">Decisions</div>
          <div class="kpi-value">${k.total_decisions}</div>
          <div class="kpi-sub">Indexed records</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Drugs &amp; Products</div>
          <div class="kpi-value">${k.unique_drugs}</div>
          <div class="kpi-sub"><button class="btn-link" id="browseDrugsLink">Browse all drugs</button></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Ingredients</div>
          <div class="kpi-value">${k.unique_ingredients}</div>
          <div class="kpi-sub">${k.dictionary_ingredients} dictionary</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Manufacturers</div>
          <div class="kpi-value">${k.unique_manufacturers}</div>
          <div class="kpi-sub">Normalized</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Latest Meeting</div>
          <div class="kpi-value small-val">${esc(k.latest_meeting_date || "—")}</div>
          <div class="kpi-sub">Committee date</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Latest Release</div>
          <div class="kpi-value small-val">${esc(k.latest_publication_date || "—")}</div>
          <div class="kpi-sub">CDSCO publication</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Last Sync</div>
          <div class="kpi-value small-val">${esc(k.last_successful_update ? k.last_successful_update.slice(0, 16).replace("T", " ") : "Pending")}</div>
          <div class="kpi-sub">Background updates</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Dataset Version</div>
          <div class="kpi-value small-val">${esc(k.shared_database_version === "Local Only (Not Yet Synced)" ? "Local" : k.shared_database_version)}</div>
          <div class="kpi-sub">Shared snapshot</div>
        </div>
        <div class="kpi-card accent-warn">
          <div class="kpi-label">Pending Reviews</div>
          <div class="kpi-value">${k.pending_reviews}</div>
          <div class="kpi-sub"><button class="btn-link" id="openReviewLink">Review queue</button></div>
        </div>
      </div>

      <div class="card" style="margin-bottom:24px;padding:16px 24px;">
        <div class="row-wrap" style="justify-content:space-between;">
          <div class="row-wrap" style="gap:16px;">
            <span class="text-sm"><strong>Dataset:</strong></span>
            <span class="text-sm muted">Verified: <strong style="color:var(--ink-900);">${layers.shared_verified}</strong></span>
            <span class="text-sm muted">Local: <strong style="color:var(--ink-900);">${layers.local_extracted}</strong></span>
            <span class="text-sm muted">Pending: <strong style="color:var(--ink-900);">${layers.pending_review}</strong></span>
          </div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Export Excel</a>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", {})}">Export CSV</a>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title">Committee Decisions</h3>
          <div id="chartCommittee" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">Monthly Activity</h3>
          <div id="chartMonthly" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">SEC Subdivisions</h3>
          <div id="chartSubdiv" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">Decision Classifications</h3>
          <div id="chartClass" class="chart-container"></div>
        </div>
      </div>
    `;

    CDSCOCharts.renderHorizontalBars(document.getElementById("chartCommittee"), charts.committee_wise, "#ff6f61");
    CDSCOCharts.renderMonthlyColumns(document.getElementById("chartMonthly"), charts.monthly_activity);
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartSubdiv"), charts.sec_subdivisions, "#1aab2a");
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartClass"), charts.decision_classifications);

    const revBtn = document.getElementById("openReviewLink");
    if (revBtn) revBtn.addEventListener("click", () => window.CDSCOApp.navigate("updates"));
    const drBtn = document.getElementById("browseDrugsLink");
    if (drBtn) drBtn.addEventListener("click", () => window.CDSCOApp.navigate("search", { query: "" }));
  }

  return { render };
})();
