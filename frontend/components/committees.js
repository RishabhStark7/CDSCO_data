/* Committees Explorer — Clean Skeuomorphic Cards */

window.CommitteesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading committees...</div>`;
    const data = await CDSCOApi.getCommittees();

    container.innerHTML = `
      <div class="grid-2">
        ${data.committees
          .map(
            (c) => `
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:8px;">
              <h3 class="section-title" style="font-size:15.5px;">${esc(c.name)}</h3>
              <div class="row-wrap">
                <button class="btn btn-outline btn-xs" data-browse-comm="${esc(c.code)}">Browse</button>
                <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { committee: c.code })}">Excel</a>
              </div>
            </div>
            <div class="text-xs muted" style="margin-bottom:12px;">
              <strong style="color:var(--ink-900);">${c.document_count}</strong> PDFs &middot;
              <strong style="color:var(--ink-900);">${c.decision_count}</strong> decisions
              ${c.earliest_date ? ` &middot; ${esc(c.earliest_date)} to ${esc(c.latest_date)}` : ""}
            </div>

            ${
              c.subdivisions && c.subdivisions.length
                ? `
              <div style="margin-top:8px;">
                <div class="field-label">Therapeutic Subdivisions (${c.subdivisions.length})</div>
                <div class="pill-bar" style="max-height:140px;overflow-y:auto;padding-bottom:4px;">
                  ${c.subdivisions
                    .map(
                      (s) => `
                    <button class="pill" style="height:28px;font-size:12px;padding:0 10px;" data-browse-comm="${esc(c.code)}" data-browse-sub="${esc(s.name)}">
                      ${esc(s.name.replace(/^SEC\s*/i, ""))} (${s.decision_count})
                    </button>`
                    )
                    .join("")}
                </div>
              </div>`
                : ""
            }
          </div>`
          )
          .join("")}
      </div>
    `;

    container.querySelectorAll("[data-browse-comm]").forEach((el) => {
      el.addEventListener("click", () => {
        const comm = el.getAttribute("data-browse-comm");
        const sub = el.getAttribute("data-browse-sub") || "";
        window.CDSCOApp.navigate("search", { query: "", filters: { committee: comm, subdivision: sub } });
      });
    });
  }

  return { render };
})();
