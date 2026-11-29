/* Regulatory Timeline View (Date-wise History separating Current Decisions vs Historical References) */

window.TimelineView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="row-wrap">
            <input type="text" id="tlQuery" class="input" style="max-width:420px;"
              placeholder="Enter drug, ingredient, or product (e.g. LOMACART, Denecimig, Lindane, Nicotine)..." />
            <select id="tlSort" class="select" style="max-width:190px;">
              <option value="newest">Newest First (Default)</option>
              <option value="oldest">Oldest First</option>
            </select>
            <button class="btn btn-navy" id="tlLoadBtn">Load Timeline</button>
            <span id="tlExportSlot"></span>
          </div>
        </div>
        <div id="tlBody"></div>
      </div>
    `;

    const qEl = document.getElementById("tlQuery");
    const sortEl = document.getElementById("tlSort");
    const bodyEl = document.getElementById("tlBody");
    const expEl = document.getElementById("tlExportSlot");

    async function load() {
      const q = qEl.value.trim();
      const sort = sortEl.value;
      expEl.innerHTML = `
        <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", { q, sort })}">Export Excel</a>
        <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", { q, sort })}">Export CSV</a>
      `;
      bodyEl.innerHTML = `<div class="loading-box">Building regulatory timeline...</div>`;
      const data = await CDSCOApi.getTimeline({ q, sort });

      if (!data.events.length) {
        bodyEl.innerHTML = `<div class="card">${SearchView.renderExternalSearchBlock(data.external_search, true)}</div>`;
        return;
      }

      bodyEl.innerHTML = `
        <div class="alert alert-info text-sm">
          <strong>Timeline Notice:</strong> ${esc(data.disclaimer)}
          <div style="margin-top:6px;">
            <span class="badge badge-teal">Current Meeting Decisions: ${data.current_decision_count}</span>
            <span class="badge badge-amber" style="margin-left:6px;">Historical References Cited: ${data.historical_reference_count}</span>
          </div>
        </div>
        <div class="timeline-list">
          ${data.events
            .map((ev) => {
              const isRef = ev.event_type === "historical_reference";
              return `
              <div class="timeline-item ${isRef ? "hist-ref" : ""}">
                <div class="timeline-dot"></div>
                <div class="row-wrap" style="justify-content:space-between;margin-bottom:6px;">
                  <div>
                    <strong>${esc(ev.meeting_date || "Date N/A")}</strong>
                    &bull; <strong>${esc(ev.committee || "CDSCO")}</strong>
                    ${ev.subdivision ? `<span class="text-xs muted">(${esc(ev.subdivision)})</span>` : ""}
                    ${ev.meeting_number ? `<span class="text-xs muted">&bull; ${esc(ev.meeting_number)}</span>` : ""}
                  </div>
                  <div class="row-wrap">
                    <span class="badge ${isRef ? "badge-amber" : "badge-teal"}">${isRef ? "Historical Reference" : "Current Meeting Decision"}</span>
                    <span class="badge ${SearchView.classBadge(ev.decision_classification)}">${esc(ev.decision_classification)}</span>
                  </div>
                </div>
                <div style="font-weight:700;color:var(--navy-900);margin-bottom:4px;">
                  ${esc(ev.drug_name || "Regulatory Item")}
                  ${ev.manufacturer ? `<span class="text-xs muted" style="font-weight:500;"> &mdash; ${esc(ev.manufacturer)}</span>` : ""}
                </div>
                <div class="text-sm" style="margin-bottom:6px;">${esc(ev.recommendation || "")}</div>
                <div class="row-wrap" style="justify-content:space-between;">
                  <span class="text-xs muted">${esc(ev.verified_regulatory_status || "")}</span>
                  <div class="row-wrap">
                    ${ev.decision_id ? `<button class="btn btn-outline btn-xs" data-open-dec="${ev.decision_id}">Inspect Full Record</button>` : ""}
                    ${ev.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(ev.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Source PDF${ev.source_page_number ? " p." + ev.source_page_number : ""}</a>` : ""}
                  </div>
                </div>
              </div>`;
            })
            .join("")}
        </div>
      `;

      bodyEl.querySelectorAll("[data-open-dec]").forEach((btn) => {
        btn.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-open-dec"))));
      });
    }

    document.getElementById("tlLoadBtn").addEventListener("click", load);
    sortEl.addEventListener("change", load);
    qEl.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
    await load();
  }

  return { render };
})();
