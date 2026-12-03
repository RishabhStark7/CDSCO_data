/* Bans & Restrictions View — CDSCO Section 26A Banned Drugs, Restricted FDCs, Schedule Controls & ADR Safety Alerts */

window.RestrictionsView = (() => {
  const esc = window.CDSCOCharts.esc;
  let state = {
    category: "all",
    drug_type: "all",
    intended_use: "all",
    q: "",
  };

  async function render(container, opts = {}) {
    if (opts && opts.category) state.category = opts.category;
    if (opts && opts.drug_type) state.drug_type = opts.drug_type;
    if (opts && opts.intended_use) state.intended_use = opts.intended_use;
    if (opts && opts.q !== undefined) state.q = opts.q;

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="section-head" style="margin-bottom:12px;">
            <div>
              <h2 class="section-title">Bans and restrictions</h2>
              <div class="text-xs muted tabular" id="restrictionsMeta" style="margin-top:4px;">Loading regulatory restrictions</div>
            </div>
            <div class="row-wrap">
              <div class="segmented" id="restrictionsTypeSwitch">
                <button class="seg-btn ${state.drug_type === "all" ? "active" : ""}" data-dtype="all">All</button>
                <button class="seg-btn ${state.drug_type === "single_salt" ? "active" : ""}" data-dtype="single_salt">Single salts</button>
                <button class="seg-btn ${state.drug_type === "fdc" ? "active" : ""}" data-dtype="fdc">FDCs</button>
              </div>
              <a class="btn btn-outline btn-sm" id="exportRestrictionsBtn" href="/api/export/restrictions/xlsx">Export Excel</a>
            </div>
          </div>

          <div class="row-wrap" style="justify-content:space-between;gap:12px;">
            <div class="tab-strip" id="restrictionsPills">
              <button class="tab-chip ${state.category === "all" ? "active" : ""}" data-cat="all">All restrictions</button>
              <button class="tab-chip ${state.category === "banned_sale" ? "active" : ""}" data-cat="banned_sale">Banned for sale</button>
              <button class="tab-chip ${state.category === "restricted_use" ? "active" : ""}" data-cat="restricted_use">Restricted use</button>
              <button class="tab-chip ${state.category === "schedule_control" ? "active" : ""}" data-cat="schedule_control">Schedule H1 / K / G</button>
              <button class="tab-chip ${state.category === "adr_safety" ? "active" : ""}" data-cat="adr_safety">ADR safety alerts</button>
              <button class="tab-chip ${state.category === "committee_prohibition" ? "active" : ""}" data-cat="committee_prohibition">Committee recommended</button>
            </div>
            <div class="row-wrap" style="gap:8px;">
              ${DrugMonographView.intendedUseSelectHtml("restrictionsIntendedUse", state.intended_use, "width:160px;")}
              <input type="text" id="restrictionsSearchInput" class="input" style="max-width:260px;"
                value="${esc(state.q)}" placeholder="Filter drug, FDC, or S.O. / G.S.R." />
            </div>
          </div>
        </div>

        <div id="restrictionsGrid" class="decision-grid">
          <div class="loading-box" style="grid-column:1/-1;">Loading banned and restricted records</div>
        </div>
      </div>
    `;

    const gridEl = document.getElementById("restrictionsGrid");
    const metaEl = document.getElementById("restrictionsMeta");
    const inputEl = document.getElementById("restrictionsSearchInput");
    const exportBtn = document.getElementById("exportRestrictionsBtn");

    async function load() {
      gridEl.innerHTML = `<div class="loading-box" style="grid-column:1/-1;">Loading banned and restricted records</div>`;
      exportBtn.href = `/api/export/restrictions/xlsx${CDSCOApi.qs({ category: state.category, drug_type: state.drug_type, intended_use: state.intended_use, q: state.q })}`;
      try {
        const data = await CDSCOApi.getRestrictions({
          category: state.category,
          drug_type: state.drug_type,
          intended_use: state.intended_use,
          q: state.q,
          limit: 1000,
        });
        metaEl.textContent = `${data.total.toLocaleString()} records (${data.banned_sale_count.toLocaleString()} banned for sale · ${data.restricted_use_count.toLocaleString()} restricted · ${data.schedule_control_count.toLocaleString()} schedule · ${data.adr_safety_count.toLocaleString()} ADR alerts)`;

        if (!data.results.length) {
          gridEl.innerHTML = `<div class="card" style="grid-column:1/-1;"><div class="muted text-sm">No matching banned or restricted drugs found</div></div>`;
          return;
        }

        gridEl.innerHTML = data.results.map((r) => OverviewView.renderDecisionCard(r)).join("");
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

    document.querySelectorAll("#restrictionsPills button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.category = btn.getAttribute("data-cat");
        document.querySelectorAll("#restrictionsPills button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        load();
      });
    });

    document.querySelectorAll("#restrictionsTypeSwitch button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.drug_type = btn.getAttribute("data-dtype");
        document.querySelectorAll("#restrictionsTypeSwitch button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        load();
      });
    });

    document.getElementById("restrictionsIntendedUse").addEventListener("change", (e) => {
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
