/* Overview Dashboard View (10 KPI cards + Data Layers + 4 Charts) */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading overview analytics...</div>`;
    const [ov, charts] = await Promise.all([CDSCOApi.getOverview(), CDSCOApi.getCharts()]);
    const k = ov.kpis;
    const layers = ov.data_layers;

    container.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Total Documents</div>
          <div class="kpi-value">${k.total_documents}</div>
          <div class="kpi-sub">${k.extracted_documents} extracted</div>
        </div>
        <div class="kpi-card teal">
          <div class="kpi-label">Total Decisions</div>
          <div class="kpi-value">${k.total_decisions}</div>
          <div class="kpi-sub">Individually searchable</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Unique Drugs / Products</div>
          <div class="kpi-value">${k.unique_drugs}</div>
          <div class="kpi-sub">Single &amp; FDC records</div>
        </div>
        <div class="kpi-card teal">
          <div class="kpi-label">Unique Ingredients</div>
          <div class="kpi-value">${k.unique_ingredients}</div>
          <div class="kpi-sub">${k.dictionary_ingredients} in dictionary</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Unique Manufacturers</div>
          <div class="kpi-value">${k.unique_manufacturers}</div>
          <div class="kpi-sub">Normalized applicants</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Latest Meeting Date</div>
          <div class="kpi-value small-val">${esc(k.latest_meeting_date || "N/A")}</div>
          <div class="kpi-sub">Newest committee meeting</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Latest Publication Date</div>
          <div class="kpi-value small-val">${esc(k.latest_publication_date || "N/A")}</div>
          <div class="kpi-sub">Newest CDSCO release</div>
        </div>
        <div class="kpi-card teal">
          <div class="kpi-label">Last Successful Update</div>
          <div class="kpi-value small-val">${esc(k.last_successful_update ? k.last_successful_update.slice(0, 16).replace("T", " ") : "Pending")}</div>
          <div class="kpi-sub">Auto-checked on startup</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Shared DB Version</div>
          <div class="kpi-value small-val">${esc(k.shared_database_version)}</div>
          <div class="kpi-sub">GitHub Releases sync</div>
        </div>
        <div class="kpi-card amber">
          <div class="kpi-label">Pending Reviews</div>
          <div class="kpi-value">${k.pending_reviews}</div>
          <div class="kpi-sub"><button class="btn-link" id="openReviewLink">Open Review Queue</button></div>
        </div>
      </div>

      <div class="card" style="margin-bottom:16px;">
        <div class="row-wrap" style="justify-content:space-between;">
          <div class="row-wrap">
            <strong>Dataset Layer Provenance:</strong>
            <span class="badge badge-green">Shared Verified: ${layers.shared_verified}</span>
            <span class="badge badge-blue">Local Extracted: ${layers.local_extracted}</span>
            <span class="badge badge-amber">Pending Review: ${layers.pending_review}</span>
          </div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Export Master Excel</a>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", {})}">Export Master CSV</a>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <h3 class="card-title">Committee-wise Decisions</h3>
          <div id="chartCommittee" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">Monthly Regulatory Activity</h3>
          <div id="chartMonthly" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">SEC Subdivision Distribution</h3>
          <div id="chartSubdiv" class="chart-container"></div>
        </div>
        <div class="card">
          <h3 class="card-title">Decision Classification Distribution</h3>
          <div id="chartClass" class="chart-container"></div>
        </div>
      </div>
    `;

    CDSCOCharts.renderHorizontalBars(document.getElementById("chartCommittee"), charts.committee_wise, "#0f2942");
    CDSCOCharts.renderMonthlyColumns(document.getElementById("chartMonthly"), charts.monthly_activity);
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartSubdiv"), charts.sec_subdivisions, "#0d9488");
    CDSCOCharts.renderHorizontalBars(document.getElementById("chartClass"), charts.decision_classifications);

    const revBtn = document.getElementById("openReviewLink");
    if (revBtn) revBtn.addEventListener("click", () => window.CDSCOApp.navigate("updates"));
  }

  return { render };
})();
