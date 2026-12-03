/* Committees Explorer — Quiet Graphite Cards */

window.CommitteesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading committees</div>`;
    const data = await CDSCOApi.getCommittees();

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;">
            <div class="text-sm secondary">Filter committee browse &amp; Excel exports by intended use</div>
            ${DrugMonographView.intendedUseSelectHtml("commIntendedUse", "all", "width:170px;")}
          </div>
        </div>
      <div class="grid-2">
        ${data.committees
          .map(
            (c) => `
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:8px;">
              <h2 class="section-title">${esc(c.name)}</h2>
              <div class="row-wrap">
                <button class="btn btn-outline btn-xs" data-browse-comm="${esc(c.code)}">Browse</button>
                <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { committee: c.code })}">Excel</a>
              </div>
            </div>
            <div class="text-xs muted tabular" style="margin-bottom:12px;">
              ${c.document_count.toLocaleString()} PDFs &middot; ${c.decision_count.toLocaleString()} decisions
            </div>

            ${
              c.subdivisions && c.subdivisions.length
                ? `
              <div class="tab-strip" style="max-height:132px;overflow-y:auto;">
                ${c.subdivisions
                  .map(
                    (s) => `
                  <button class="tab-chip" style="height:28px;font-size:12px;padding:0 8px;" data-browse-comm="${esc(c.code)}" data-browse-sub="${esc(s.name)}">
                    ${esc(s.name.replace(/^SEC\s*/i, ""))}
                  </button>`
                  )
                  .join("")}
              </div>`
                : ""
            }
          </div>`
          )
          .join("")}
      </div>
      </div>
    `;

    const commIuEl = document.getElementById("commIntendedUse");
    container.querySelectorAll("[data-browse-comm]").forEach((el) => {
      el.addEventListener("click", () => {
        const comm = el.getAttribute("data-browse-comm");
        const sub = el.getAttribute("data-browse-sub") || "";
        const iu = commIuEl ? commIuEl.value : "all";
        window.CDSCOApp.navigate("search", { query: "", filters: { committee: comm, subdivision: sub, intended_use: iu } });
      });
    });
  }

  return { render };
})();
