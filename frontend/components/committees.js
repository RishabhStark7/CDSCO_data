/* Committee Explorer & Coverage View — Clean 1mg Theme */

window.CommitteesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading committees...</div>`;
    const data = await CDSCOApi.getCommittees();

    container.innerHTML = `
      <div class="stack">
        <div class="grid-2">
          ${data.committees
            .map(
              (c) => `
            <div class="card">
              <div class="card-title">
                <span>${esc(c.name)}</span>
                <div class="row-wrap">
                  <button class="btn btn-outline btn-xs" data-browse-comm="${esc(c.code)}">View Decisions</button>
                  <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { committee: c.code })}">Excel</a>
                </div>
              </div>
              <div class="row-wrap" style="margin-bottom:12px;gap:16px;">
                <span class="text-sm muted">Documents: <strong style="color:var(--ink-900);">${c.document_count}</strong></span>
                <span class="text-sm muted">Decisions: <strong style="color:var(--ink-900);">${c.decision_count}</strong></span>
                ${c.earliest_date ? `<span class="text-sm muted">${esc(c.earliest_date)} &ndash; ${esc(c.latest_date)}</span>` : ""}
              </div>

              ${
                c.subdivisions && c.subdivisions.length
                  ? `
                <div style="margin-top:12px;">
                  <div class="field-label">Subdivisions (${c.subdivisions.length})</div>
                  <div class="row-wrap" style="gap:8px;margin-top:4px;">
                    ${c.subdivisions
                      .map(
                        (s) => `
                      <button class="pill" data-browse-comm="${esc(c.code)}" data-browse-sub="${esc(s.name)}">
                        ${esc(s.name)} (${s.decision_count})
                      </button>`
                      )
                      .join("")}
                  </div>
                </div>`
                  : ""
              }

              ${
                c.yearly_coverage && c.yearly_coverage.length
                  ? `
                <div style="margin-top:16px;">
                  <div class="field-label">Coverage by Year</div>
                  <div class="row-wrap" style="gap:6px;margin-top:4px;">
                    ${c.yearly_coverage
                      .map((y) => `<span class="badge badge-slate">${esc(y.year)}: ${y.documents} docs</span>`)
                      .join("")}
                  </div>
                </div>`
                  : ""
              }
            </div>`
            )
            .join("")}
        </div>

        ${
          data.inaccessible_sources && data.inaccessible_sources.length
            ? `
          <div class="card">
            <h3 class="card-title">Inaccessible Sources (${data.inaccessible_sources.length})</h3>
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Committee</th><th>URL</th><th>Error</th><th>Checked</th></tr></thead>
                <tbody>
                  ${data.inaccessible_sources
                    .map(
                      (i) => `<tr><td>${esc(i.committee_code || "—")}</td><td class="mono">${esc(i.target_url)}</td><td>${esc(i.error_message)}</td><td>${esc(i.completed_at)}</td></tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>`
            : ""
        }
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
