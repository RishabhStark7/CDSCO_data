/* Manufacturers Directory — Quiet Graphite Two-Pane Layout */

window.ManufacturersView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="mfrSearchInput" class="input" style="max-width:360px;"
              placeholder="Search manufacturer" />
            ${DrugMonographView.intendedUseSelectHtml("mfrIntendedUse", "all", "width:165px;")}
            <button class="btn btn-primary" id="mfrSearchBtn">Search</button>
          </div>
        </div>
        <div class="grid-2" style="align-items:start;">
          <div class="card card-compact">
            <h2 class="section-title" style="margin-bottom:12px;">Manufacturers</h2>
            <div id="mfrList" class="muted text-sm">Loading manufacturers</div>
          </div>
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:12px;">
              <h2 class="section-title" id="mfrHistTitle">Submission history</h2>
              <span id="mfrExportBtns" class="row-wrap"></span>
            </div>
            <div id="mfrHistory" class="muted text-sm">Select a manufacturer</div>
          </div>
        </div>
      </div>
    `;

    const listEl = document.getElementById("mfrList");
    const histEl = document.getElementById("mfrHistory");
    const histTitle = document.getElementById("mfrHistTitle");
    const expEl = document.getElementById("mfrExportBtns");
    const inputEl = document.getElementById("mfrSearchInput");
    const iuEl = document.getElementById("mfrIntendedUse");

    async function loadManufacturers(q = "") {
      const iu = iuEl.value === "all" ? "" : iuEl.value;
      const data = await CDSCOApi.getManufacturers(q, iu);
      if (!data.manufacturers.length) {
        listEl.innerHTML = `<div class="muted text-sm">No matching manufacturers</div>`;
        return;
      }
      listEl.innerHTML = `
        <div class="table-wrap" style="max-height:560px;overflow-y:auto;">
          <table class="data-table">
            <thead><tr><th>Manufacturer</th><th style="text-align:right;">Records</th><th style="text-align:right;">Latest</th></tr></thead>
            <tbody>
              ${data.manufacturers
                .map(
                  (m) => `
                <tr class="clickable-row" tabindex="0" data-mfr="${esc(m.canonical_name)}">
                  <td style="font-weight:500;">${esc(m.canonical_name)}</td>
                  <td class="col-num">${m.decision_count}</td>
                  <td class="col-date" style="text-align:right;">${esc(m.latest_meeting_date || "—")}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      listEl.querySelectorAll("tr.clickable-row").forEach((tr) => {
        const select = () => {
          listEl.querySelectorAll("tr.clickable-row").forEach((r) => r.classList.remove("selected-row"));
          tr.classList.add("selected-row");
          loadHistory(tr.getAttribute("data-mfr"));
        };
        tr.addEventListener("click", select);
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(); } });
      });
    }

    async function loadHistory(mfrName) {
      const iu = iuEl.value === "all" ? "" : iuEl.value;
      histTitle.textContent = mfrName;
      expEl.innerHTML = `
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { q: mfrName, mode: "manufacturer", intended_use: iu })}">Excel</a>
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", { q: mfrName, mode: "manufacturer", intended_use: iu })}">CSV</a>
      `;
      histEl.innerHTML = `<div class="loading-box">Loading history</div>`;
      const res = await CDSCOApi.search({ q: mfrName, mode: "manufacturer", intended_use: iu, sort: "newest", limit: 150 });
      if (!res.results.length) {
        histEl.innerHTML = `<div class="muted text-sm">No decisions found</div>`;
        return;
      }
      histEl.innerHTML = `
        <div class="stack-sm" style="max-height:560px;overflow-y:auto;">
          ${res.results
            .map((r) => {
              const st = OverviewView.shortStatusLabel(r);
              return `
                <div class="decision-card" style="padding:16px;" data-dec-id="${r.id}">
                  <div class="dc-top">
                    <div class="dc-drug">${esc(r.drug_name || "Record")}</div>
                    <span class="status-tag ${st.cls}">${esc(st.text)}</span>
                  </div>
                  <div class="dc-meta"><span class="mono">${esc(r.meeting_date || "—")}</span><span>&middot;</span><span>${esc(r.committee_code || r.committee_name)}</span></div>
                  <div class="dc-summary">${esc(CDSCOCharts.cleanText(r.recommendation_summary || "").slice(0, 165))}</div>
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
    iuEl.addEventListener("change", () => loadManufacturers(inputEl.value.trim()));
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadManufacturers(inputEl.value.trim());
    });
    await loadManufacturers("");
  }

  return { render };
})();
