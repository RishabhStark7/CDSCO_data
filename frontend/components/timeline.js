/* Drug Regulatory Timeline View — Date-Wise Chronology */

window.TimelineView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container, initialQuery = "") {
    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="section-head" style="margin-bottom:12px;">
            <div>
              <h2 class="section-title">Drug Timeline</h2>
              <p class="section-sub">Chronological meeting history &amp; historical references</p>
            </div>
            <span id="tlExportSlot" class="row-wrap"></span>
          </div>
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="tlQuery" class="input" style="flex:1;max-width:440px;"
              value="${esc(initialQuery || "")}"
              placeholder="Enter drug or ingredient name (e.g. Vonoprazan, Siponimod)..." />
            <select id="tlSort" class="select" style="width:156px;">
              <option value="newest">Newest First</option>
              <option value="oldest">Oldest First</option>
            </select>
            <button class="btn btn-primary" id="tlLoadBtn">Show Timeline</button>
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
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { q, sort })}">Excel</a>
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", { q, sort })}">CSV</a>
      `;
      bodyEl.innerHTML = `<div class="loading-box">Loading timeline...</div>`;
      const data = await CDSCOApi.getTimeline({ q, sort });

      if (!data.events.length) {
        bodyEl.innerHTML = `<div class="card">${SearchView.renderExternalSearchBlock(data.external_search, true)}</div>`;
        return;
      }

      bodyEl.innerHTML = `
        <div class="timeline-list">
          ${data.events
            .map((ev) => {
              const isRef = ev.event_type === "historical_reference";
              return `
              <div class="timeline-item ${isRef ? "hist-ref" : ""}">
                <div class="timeline-dot"></div>
                <div class="row-wrap" style="justify-content:space-between;margin-bottom:6px;">
                  <div class="text-sm">
                    <strong>${esc(ev.meeting_date || "Date N/A")}</strong>
                    &middot; ${esc(ev.committee || "CDSCO")}
                    ${ev.subdivision ? `<span class="text-xs muted">(${esc(ev.subdivision.replace(/^SEC\s*/i, ""))})</span>` : ""}
                  </div>
                  <div class="row-wrap">
                    ${isRef ? `<span class="badge badge-slate">Referenced Past Meeting</span>` : ""}
                    <span class="badge ${SearchView.classBadge(ev.decision_classification)}">${esc(ev.decision_classification)}</span>
                  </div>
                </div>
                <div style="font-weight:800;color:var(--ink-900);margin-bottom:4px;">
                  ${esc(ev.drug_name || "Regulatory Item")}
                  ${ev.manufacturer ? `<span class="text-xs muted" style="font-weight:500;"> &middot; ${esc(ev.manufacturer)}</span>` : ""}
                </div>
                <div class="text-sm" style="color:var(--ink-700);margin-bottom:10px;">${esc(ev.recommendation || "")}</div>
                <div class="row-wrap" style="justify-content:flex-end;">
                  ${ev.decision_id ? `<button class="btn btn-outline btn-xs" data-open-dec="${ev.decision_id}">Details</button>` : ""}
                  ${ev.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(ev.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF${ev.source_page_number ? " p." + ev.source_page_number : ""}</a>` : ""}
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
