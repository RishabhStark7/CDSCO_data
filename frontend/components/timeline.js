/* Drug Timeline — Chronological Meeting History */

window.TimelineView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container, initialQuery = "") {
    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="section-head" style="margin-bottom:12px;">
            <h2 class="section-title">Drug timeline</h2>
            <span id="tlExportSlot" class="row-wrap"></span>
          </div>
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="tlQuery" class="input" style="flex:1;max-width:400px;"
              value="${esc(initialQuery || "")}"
              placeholder="Drug or ingredient name" />
            ${DrugMonographView.intendedUseSelectHtml("tlIntendedUse", "all", "width:165px;")}
            <select id="tlSort" class="select" style="width:140px;">
              <option value="newest">Newest</option>
              <option value="oldest">Oldest</option>
            </select>
            <button class="btn btn-primary" id="tlLoadBtn">Load</button>
          </div>
        </div>
        <div id="tlBody"></div>
      </div>
    `;

    const qEl = document.getElementById("tlQuery");
    const iuEl = document.getElementById("tlIntendedUse");
    const sortEl = document.getElementById("tlSort");
    const bodyEl = document.getElementById("tlBody");
    const expEl = document.getElementById("tlExportSlot");

    async function load() {
      const q = qEl.value.trim();
      const intended_use = iuEl.value === "all" ? "" : iuEl.value;
      const sort = sortEl.value;
      expEl.innerHTML = `
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", { q, sort, intended_use })}">Excel</a>
        <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", { q, sort, intended_use })}">CSV</a>
      `;
      bodyEl.innerHTML = `<div class="loading-box">Loading timeline</div>`;
      const data = await CDSCOApi.getTimeline({ q, sort, intended_use });

      if (!data.events.length) {
        bodyEl.innerHTML = `<div class="card">${SearchView.renderExternalSearchBlock(data.external_search, true)}</div>`;
        return;
      }

      bodyEl.innerHTML = `
        <div class="timeline-list">
          ${data.events
            .map((ev) => {
              const isRef = ev.event_type === "historical_reference";
              const st = OverviewView.shortStatusLabel(ev);
              return `
              <div class="timeline-item ${isRef ? "hist-ref" : ""}">
                <div class="timeline-dot"></div>
                <div class="row-wrap" style="justify-content:space-between;margin-bottom:8px;">
                  <div class="text-xs muted">
                    <span class="mono" style="color:var(--text-primary);">${esc(ev.meeting_date || "—")}</span>
                    &middot; ${esc(ev.committee || "CDSCO")}
                    ${isRef ? " &middot; Referenced past meeting" : ""}
                  </div>
                  <span class="status-tag ${st.cls}">${esc(st.text)}</span>
                </div>
                <div style="font-weight:500;color:var(--text-primary);margin-bottom:4px;">
                  ${esc(ev.drug_name || "Record")}
                  ${ev.manufacturer ? `<span class="text-xs muted" style="font-weight:400;"> &middot; ${esc(ev.manufacturer)}</span>` : ""}
                </div>
                <div class="text-sm secondary" style="margin-bottom:12px;">${esc(CDSCOCharts.cleanText(ev.recommendation || ""))}</div>
                <div class="row-wrap" style="justify-content:flex-end;">
                  ${ev.decision_id ? `<button class="btn btn-outline btn-xs" data-open-dec="${ev.decision_id}">Details</button>` : ""}
                  ${ev.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(ev.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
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
    iuEl.addEventListener("change", load);
    sortEl.addEventListener("change", load);
    qEl.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
    await load();
  }

  return { render };
})();
