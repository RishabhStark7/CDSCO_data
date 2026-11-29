/* Committee Explorer & Historical Coverage View */

window.CommitteesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading committee structure and historical coverage...</div>`;
    const data = await CDSCOApi.getCommittees();

    container.innerHTML = `
      <div class="stack">
        <div class="alert alert-info text-sm">
          <strong>Coverage Transparency Notice:</strong> ${esc(data.coverage_notice)}
        </div>

        <div class="grid-2">
          ${data.committees
            .map(
              (c) => `
            <div class="card">
              <div class="card-title">
                <span>${esc(c.name)} <span class="badge badge-slate">${esc(c.code)}</span></span>
                <div class="row-wrap">
                  <button class="btn btn-outline btn-xs" data-browse-comm="${esc(c.code)}">Browse Decisions</button>
                  <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { committee: c.code })}">Excel</a>
                </div>
              </div>
              <p class="text-xs muted" style="margin:0 0 10px;">${esc(c.description || "")}</p>
              <div class="row-wrap" style="margin-bottom:10px;">
                <span class="badge badge-blue">Documents: ${c.document_count}</span>
                <span class="badge badge-teal">Decisions: ${c.decision_count}</span>
                ${c.earliest_date ? `<span class="badge badge-slate">Range: ${esc(c.earliest_date)} to ${esc(c.latest_date)}</span>` : ""}
                ${c.discovered_dynamically ? `<span class="badge badge-amber">Dynamically Discovered</span>` : ""}
              </div>

              ${
                c.subdivisions && c.subdivisions.length
                  ? `
                <div style="margin-top:8px;">
                  <div class="field-label">Therapeutic Subdivisions (${c.subdivisions.length})</div>
                  <div class="row-wrap" style="gap:6px;">
                    ${c.subdivisions
                      .map(
                        (s) => `
                      <button class="pill" data-browse-comm="${esc(c.code)}" data-browse-sub="${esc(s.name)}">
                        ${esc(s.name)} (${s.decision_count} dec / ${s.document_count} doc)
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
                <div style="margin-top:10px;">
                  <div class="field-label">Indexed Yearly Coverage</div>
                  <div class="row-wrap" style="gap:6px;">
                    ${c.yearly_coverage
                      .map((y) => `<span class="badge badge-slate">${esc(y.year)}: ${y.documents} doc / ${y.decisions} dec</span>`)
                      .join("")}
                  </div>
                </div>`
                  : `<div class="text-xs muted" style="margin-top:8px;">No documents extracted for this committee yet. Run Update Centre to discover historical PDFs.</div>`
              }
            </div>`
            )
            .join("")}
        </div>

        ${
          data.inaccessible_sources && data.inaccessible_sources.length
            ? `
          <div class="card">
            <h3 class="card-title">Inaccessible / Missing CDSCO Sources (${data.inaccessible_sources.length})</h3>
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Committee</th><th>URL</th><th>Error</th><th>Checked At</th></tr></thead>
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
