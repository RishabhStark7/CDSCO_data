/* Committees Explorer — Clean Zero-Clutter Cards */

window.CommitteesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading...</div>`;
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
              ${c.document_count} PDFs &middot; ${c.decision_count} decisions
            </div>

            ${
              c.subdivisions && c.subdivisions.length
                ? `
              <div class="pill-bar" style="max-height:132px;overflow-y:auto;padding-bottom:4px;">
                ${c.subdivisions
                  .map(
                    (s) => `
                  <button class="pill" style="height:28px;font-size:12px;padding:0 10px;" data-browse-comm="${esc(c.code)}" data-browse-sub="${esc(s.name)}">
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
