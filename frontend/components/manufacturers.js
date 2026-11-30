/* Manufacturers Directory & Submission History — Clean 2-Pane View */

window.ManufacturersView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="mfrSearchInput" class="input" style="max-width:400px;"
              placeholder="Search company or applicant name..." />
            <button class="btn btn-primary" id="mfrSearchBtn">Search</button>
          </div>
        </div>
        <div class="grid-2" style="align-items:start;">
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:10px;">
              <h3 class="section-title" style="font-size:15px;">Companies</h3>
            </div>
            <div id="mfrList" class="muted text-sm">Loading...</div>
          </div>
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:10px;">
              <h3 class="section-title" style="font-size:15px;" id="mfrHistTitle">Select a company</h3>
              <span id="mfrExportBtns" class="row-wrap"></span>
            </div>
            <div id="mfrHistory" class="muted text-sm">Choose any company on the left to see its CDSCO decisions and approvals.</div>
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
        listEl.innerHTML = `<div class="muted text-sm">No matching companies found.</div>`;
        return;
      }
      listEl.innerHTML = `
        <div class="table-wrap" style="max-height:540px;overflow-y:auto;">
          <table class="data-table">
            <thead><tr><th>Company</th><th>Records</th><th>Latest</th></tr></thead>
            <tbody>
              ${data.manufacturers
                .map(
                  (m) => `
                <tr class="clickable-row" data-mfr="${esc(m.canonical_name)}">
                  <td>
                    <strong>${esc(m.canonical_name)}</strong>
                    ${m.location ? `<div class="text-xs muted">${esc(m.location)}</div>` : ""}
                  </td>
                  <td><span class="badge badge-slate">${m.decision_count}</span></td>
                  <td class="text-xs muted" style="white-space:nowrap;">${esc(m.latest_meeting_date || "—")}</td>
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
      const res = await CDSCOApi.search({ q: mfrName, mode: "manufacturer", sort: "newest", limit: 150 });
      if (!res.results.length) {
        histEl.innerHTML = `<div class="muted text-sm">No decisions found for this company.</div>`;
        return;
      }
      histEl.innerHTML = `
        <div class="stack" style="gap:10px;max-height:540px;overflow-y:auto;padding-right:4px;">
          ${res.results
            .map((r) => {
              const st = OverviewView.shortStatusLabel(r);
              return `
                <div class="decision-card" style="padding:14px 16px;" data-dec-id="${r.id}">
                  <div class="dc-top">
                    <div class="dc-drug" style="font-size:14px;">${esc(r.drug_name || "Proposal")}</div>
                    <span class="badge ${st.cls}">${esc(st.text)}</span>
                  </div>
                  <div class="dc-meta">${esc(r.meeting_date || "—")} &middot; ${esc(r.committee_code || r.committee_name)}${r.subdivision_name ? " (" + esc(r.subdivision_name.replace(/^SEC\s*/i, "")) + ")" : ""}</div>
                  <div class="dc-summary">${esc((r.recommendation_summary || "").slice(0, 170))}</div>
                </div>`;
            })
            .join("")}
        </div>
      `;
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
