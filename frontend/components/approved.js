/* Approved Drugs View — Official CDSCO Salt Approvals, Phase IV / PMS & Phase III Cleared */

window.ApprovedView = (() => {
  const esc = window.CDSCOCharts.esc;
  let state = {
    signal: "all",
    drug_type: "all",
    intended_use: "all",
    q: "",
    limit: 500,
  };

  async function render(container, opts = {}) {
    if (opts && opts.signal) state.signal = opts.signal;
    if (opts && opts.drug_type) state.drug_type = opts.drug_type;
    if (opts && opts.intended_use) state.intended_use = opts.intended_use;
    if (opts && opts.q !== undefined) state.q = opts.q;

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="section-head" style="margin-bottom:12px;">
            <div>
              <h2 class="section-title">Approved drugs</h2>
              <div class="text-xs muted tabular" id="approvedMeta" style="margin-top:4px;">Loading approved drugs</div>
            </div>
            <div class="row-wrap">
              <div class="segmented" id="approvedTypeSwitch">
                <button class="seg-btn ${state.drug_type === "all" ? "active" : ""}" data-dtype="all">All</button>
                <button class="seg-btn ${state.drug_type === "single_salt" ? "active" : ""}" data-dtype="single_salt">Single salts</button>
                <button class="seg-btn ${state.drug_type === "fdc" ? "active" : ""}" data-dtype="fdc">FDCs</button>
              </div>
              <a class="btn btn-outline btn-sm" id="exportApprovedBtn" href="/api/export/approved/xlsx">Export Excel</a>
            </div>
          </div>

          <div class="row-wrap" style="justify-content:space-between;gap:12px;">
            <div class="tab-strip" id="approvedPills">
              <button class="tab-chip ${state.signal === "all" ? "active" : ""}" data-sig="all">All sources</button>
              <button class="tab-chip ${state.signal === "official_approved" ? "active" : ""}" data-sig="official_approved">CDSCO approved list</button>
              <button class="tab-chip ${state.signal === "phase4_pms" ? "active" : ""}" data-sig="phase4_pms">Phase IV / PMS</button>
              <button class="tab-chip ${state.signal === "phase3_cleared" ? "active" : ""}" data-sig="phase3_cleared">Phase III cleared</button>
            </div>
            <div class="row-wrap" style="gap:8px;">
              ${DrugMonographView.intendedUseSelectHtml("approvedIntendedUse", state.intended_use, "width:160px;")}
              <input type="text" id="approvedSearchInput" class="input" style="max-width:260px;"
                value="${esc(state.q)}" placeholder="Filter salt, FDC, or manufacturer" />
            </div>
          </div>
        </div>

        <div id="approvedGrid" class="decision-grid">
          <div class="loading-box" style="grid-column:1/-1;">Loading approved records</div>
        </div>
      </div>
    `;

    const gridEl = document.getElementById("approvedGrid");
    const metaEl = document.getElementById("approvedMeta");
    const inputEl = document.getElementById("approvedSearchInput");
    const exportBtn = document.getElementById("exportApprovedBtn");

    async function load() {
      gridEl.innerHTML = `<div class="loading-box" style="grid-column:1/-1;">Loading approved records</div>`;
      exportBtn.href = `/api/export/approved/xlsx${CDSCOApi.qs({ signal: state.signal, drug_type: state.drug_type, intended_use: state.intended_use, q: state.q })}`;
      try {
        const data = await CDSCOApi.getApprovedSignals({
          signal: state.signal,
          drug_type: state.drug_type,
          intended_use: state.intended_use,
          q: state.q,
          limit: state.limit,
        });
        metaEl.textContent = `${data.total.toLocaleString()} records (${data.single_salt_count.toLocaleString()} single salts · ${data.fdc_count.toLocaleString()} FDCs) across ${data.unique_documents.toLocaleString()} CDSCO PDFs`;

        if (!data.results.length) {
          gridEl.innerHTML = `<div class="card" style="grid-column:1/-1;"><div class="muted text-sm">No matching drugs found</div></div>`;
          return;
        }

        const moreHtml =
          data.total > data.results.length && state.limit < 2000
            ? `<div style="grid-column:1/-1;text-align:center;margin-top:8px;"><button class="btn btn-outline btn-sm" id="loadMoreApprovedBtn">Load more (showing ${data.results.length.toLocaleString()} of ${data.total.toLocaleString()})</button></div>`
            : "";
        gridEl.innerHTML = data.results.map((r) => OverviewView.renderDecisionCard(r)).join("") + moreHtml;
        const lmBtn = document.getElementById("loadMoreApprovedBtn");
        if (lmBtn) {
          lmBtn.addEventListener("click", () => {
            state.limit = Math.min(2000, state.limit + 500);
            load();
          });
        }
        gridEl.querySelectorAll("[data-open-dec]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
        });
        gridEl.querySelectorAll("[data-open-timeline]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.navigate("timeline", { query: el.getAttribute("data-open-timeline") }));
        });
        DrugMonographView.wireDrugCardActions(gridEl);
      } catch (err) {
        gridEl.innerHTML = `<div class="alert alert-danger" style="grid-column:1/-1;">${esc(err.message)}</div>`;
      }
    }

    document.querySelectorAll("#approvedPills button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.signal = btn.getAttribute("data-sig");
        document.querySelectorAll("#approvedPills button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        load();
      });
    });

    document.querySelectorAll("#approvedTypeSwitch button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.drug_type = btn.getAttribute("data-dtype");
        document.querySelectorAll("#approvedTypeSwitch button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        load();
      });
    });

    document.getElementById("approvedIntendedUse").addEventListener("change", (e) => {
      state.intended_use = e.target.value;
      load();
    });

    let timer = null;
    inputEl.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        state.q = inputEl.value.trim();
        load();
      }, 200);
    });

    await load();
  }

  return { render };
})();
