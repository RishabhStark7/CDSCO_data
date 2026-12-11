/* Manufacturers Directory — Quiet Graphite Two-Pane Layout with Consolidated Synonyms */

window.ManufacturersView = (() => {
  const esc = window.CDSCOCharts.esc;

  function renderSynonymChips(aliases, maxShown = 4) {
    if (!Array.isArray(aliases) || !aliases.length) return "";
    const visible = aliases.slice(0, maxShown);
    const remaining = aliases.length - visible.length;
    return `
      <div class="row-wrap" style="gap:4px;margin-top:6px;align-items:center;">
        <span class="text-xs muted" style="font-size:11px;">Also listed as:</span>
        ${visible
          .map(
            (a) =>
              `<span class="meta-chip" style="font-size:11px;padding:1px 7px;background:var(--bg-subtle);border:1px solid var(--border);border-radius:999px;color:var(--text-secondary);">${esc(a)}</span>`
          )
          .join("")}
        ${
          remaining > 0
            ? `<span class="text-xs muted" style="font-size:11px;">+${remaining} more</span>`
            : ""
        }
      </div>`;
  }

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="mfrSearchInput" class="input" style="max-width:360px;"
              placeholder="Search manufacturer or synonym (e.g. Centaur Pharma)" />
            ${DrugMonographView.intendedUseSelectHtml("mfrIntendedUse", "all", "width:165px;")}
            <button class="btn btn-primary" id="mfrSearchBtn">Search</button>
          </div>
        </div>
        <div class="grid-2" style="align-items:start;">
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:12px;">
              <h2 class="section-title">Manufacturers</h2>
              <span id="mfrCountMeta" class="text-xs muted"></span>
            </div>
            <div id="mfrList" class="muted text-sm">Loading manufacturers</div>
          </div>
          <div class="card card-compact">
            <div class="section-head" style="margin-bottom:8px;">
              <h2 class="section-title" id="mfrHistTitle">Submission history</h2>
              <span id="mfrExportBtns" class="row-wrap"></span>
            </div>
            <div id="mfrHistSynonyms" style="margin-bottom:10px;"></div>
            <div id="mfrHistory" class="muted text-sm">Select a manufacturer</div>
          </div>
        </div>
      </div>
    `;

    const listEl = document.getElementById("mfrList");
    const countMeta = document.getElementById("mfrCountMeta");
    const histEl = document.getElementById("mfrHistory");
    const histTitle = document.getElementById("mfrHistTitle");
    const histSynEl = document.getElementById("mfrHistSynonyms");
    const expEl = document.getElementById("mfrExportBtns");
    const inputEl = document.getElementById("mfrSearchInput");
    const iuEl = document.getElementById("mfrIntendedUse");

    let currentManufacturers = [];

    async function loadManufacturers(q = "") {
      const iu = iuEl.value === "all" ? "" : iuEl.value;
      const data = await CDSCOApi.getManufacturers(q, iu);
      currentManufacturers = data.manufacturers || [];
      countMeta.textContent = `${currentManufacturers.length} canonical`;
      if (!currentManufacturers.length) {
        listEl.innerHTML = `<div class="muted text-sm">No matching manufacturers</div>`;
        return;
      }
      listEl.innerHTML = `
        <div class="stack-sm" style="max-height:580px;overflow-y:auto;padding-right:2px;">
          ${currentManufacturers
            .map(
              (m, idx) => `
            <div class="decision-card mfr-card-item" role="button" tabindex="0" data-mfr-idx="${idx}" style="padding:12px 14px;cursor:pointer;">
              <div class="row-wrap" style="justify-content:space-between;align-items:baseline;gap:8px;">
                <div style="font-weight:600;color:var(--text-primary);font-size:14px;">${esc(m.canonical_name)}</div>
                <div class="row-wrap" style="gap:8px;flex-shrink:0;">
                  <span class="text-xs mono" style="font-weight:600;color:var(--text-primary);">${m.decision_count} ${m.decision_count === 1 ? "record" : "records"}</span>
                  <span class="text-xs muted mono">${esc(m.latest_meeting_date || "—")}</span>
                </div>
              </div>
              ${renderSynonymChips(m.aliases, 4)}
            </div>`
            )
            .join("")}
        </div>
      `;
      listEl.querySelectorAll(".mfr-card-item").forEach((card) => {
        const select = () => {
          listEl.querySelectorAll(".mfr-card-item").forEach((c) => {
            c.classList.remove("selected-row");
            c.style.borderColor = "";
          });
          card.classList.add("selected-row");
          card.style.borderColor = "var(--accent, #1f2937)";
          const m = currentManufacturers[Number(card.getAttribute("data-mfr-idx"))];
          if (m) loadHistory(m);
        };
        card.addEventListener("click", select);
        card.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            select();
          }
        });
      });
    }

    async function loadHistory(mfr) {
      const mfrName = typeof mfr === "string" ? mfr : mfr.canonical_name;
      const aliases = typeof mfr === "object" && Array.isArray(mfr.aliases) ? mfr.aliases : [];
      const iu = iuEl.value === "all" ? "" : iuEl.value;
      histTitle.textContent = mfrName;
      histSynEl.innerHTML = aliases.length
        ? `<div class="notice-well" style="padding:8px 10px;">
             <div class="text-xs muted" style="margin-bottom:4px;font-weight:500;">Consolidated synonyms (${aliases.length})</div>
             <div class="row-wrap" style="gap:5px;">
               ${aliases
                 .map(
                   (a) =>
                     `<span style="font-size:11.5px;padding:2px 8px;background:var(--bg-surface);border:1px solid var(--border);border-radius:999px;color:var(--text-secondary);">${esc(a)}</span>`
                 )
                 .join("")}
             </div>
           </div>`
        : "";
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
                  <div class="dc-meta"><span class="mono">${esc(r.meeting_date || "—")}</span><span>&middot;</span><span>${esc(r.committee_code || r.committee_name)}</span>${r.manufacturer_name && r.manufacturer_name !== mfrName ? `<span>&middot;</span><span class="muted">As listed: ${esc(r.manufacturer_name)}</span>` : ""}</div>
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

  return { render, renderSynonymChips };
})();
