/* Manufacturer Search & Regulatory Submission History View */

window.ManufacturersView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="row-wrap">
            <input type="text" id="mfrSearchInput" class="input" style="max-width:420px;"
              placeholder="Search pharmaceutical manufacturer / applicant (e.g. Pfizer, Novo Nordisk, Takeda, Micro Crispr)..." />
            <button class="btn btn-navy" id="mfrSearchBtn">Search Manufacturers</button>
          </div>
        </div>
        <div class="grid-2">
          <div class="card">
            <h3 class="card-title">Indexed Manufacturers</h3>
            <div id="mfrList">Loading...</div>
          </div>
          <div class="card">
            <h3 class="card-title">
              <span id="mfrHistTitle">Select a manufacturer</span>
              <span id="mfrExportBtns"></span>
            </h3>
            <div id="mfrHistory" class="muted text-sm">Click any manufacturer on the left to inspect all CDSCO committee decisions and export their history.</div>
          </div>
        </div>
      </div>
    `;

    const listEl = document.getElementById("mfrList");
    const histEl = document.getElementById("mfrHistory");
    const histTitle = document.getElementById("mfrHistTitle");
    const expEl = document.getElementById("mfrExportBtns");
    const inputEl = document.getElementById("mfrSearchInput");

    async function loadManufacturers(q = "") {
      const data = await CDSCOApi.getManufacturers(q);
      if (!data.manufacturers.length) {
        listEl.innerHTML = `<div class="muted text-sm">No matching manufacturers indexed.</div>`;
        return;
      }
      listEl.innerHTML = `
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Manufacturer</th><th>Location</th><th>Decisions</th><th>Latest Meeting</th></tr></thead>
            <tbody>
              ${data.manufacturers
                .map(
                  (m) => `
                <tr class="clickable-row" data-mfr="${esc(m.canonical_name)}">
                  <td><strong>${esc(m.canonical_name)}</strong></td>
                  <td class="text-xs muted">${esc(m.location || "—")}</td>
                  <td><span class="badge badge-teal">${m.decision_count}</span></td>
                  <td class="text-xs">${esc(m.latest_meeting_date || "—")}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      listEl.querySelectorAll("tr.clickable-row").forEach((tr) => {
        tr.addEventListener("click", () => loadHistory(tr.getAttribute("data-mfr")));
      });
    }

    async function loadHistory(mfrName) {
      histTitle.textContent = mfrName;
      expEl.innerHTML = `
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { q: mfrName, mode: "manufacturer" })}">Excel</a>
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", { q: mfrName, mode: "manufacturer" })}">CSV</a>
      `;
      histEl.innerHTML = `<div class="loading-box">Loading history...</div>`;
      const res = await CDSCOApi.search({ q: mfrName, mode: "manufacturer", sort: "newest" });
      if (!res.results.length) {
        histEl.innerHTML = `<div class="muted text-sm">No decisions found for this manufacturer.</div>`;
        return;
      }
      histEl.innerHTML = res.results
        .map(
          (r) => `
          <div style="border-bottom:1px solid var(--border);padding:10px 0;cursor:pointer;" data-dec-id="${r.id}">
            <div class="row-wrap" style="justify-content:space-between;">
              <strong>${esc(r.drug_name || "Proposal")}</strong>
              <span class="badge ${SearchView.classBadge(r.decision_classification)}">${esc(r.decision_classification)}</span>
            </div>
            <div class="text-xs muted">${esc(r.meeting_date || "N/A")} &bull; ${esc(r.committee_name)} ${r.subdivision_name ? "(" + esc(r.subdivision_name) + ")" : ""}</div>
            <div class="text-sm" style="margin-top:4px;">${esc((r.recommendation_summary || "").slice(0, 220))}</div>
          </div>`
        )
        .join("");
      histEl.querySelectorAll("[data-dec-id]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-dec-id"))));
      });
    }

    document.getElementById("mfrSearchBtn").addEventListener("click", () => loadManufacturers(inputEl.value.trim()));
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadManufacturers(inputEl.value.trim());
    });
    await loadManufacturers("");
  }

  return { render };
})();
