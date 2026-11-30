/* Approved Drugs View — Clean Phase IV / PMS & Phase III Cleared Directory */

window.ApprovedView = (() => {
  const esc = window.CDSCOCharts.esc;
  let state = {
    signal: "all",
    q: "",
  };

  async function render(container, opts = {}) {
    if (opts && opts.signal) state.signal = opts.signal;
    if (opts && opts.q !== undefined) state.q = opts.q;

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="section-head" style="margin-bottom:12px;">
            <h2 class="section-title">Approved Drugs</h2>
            <a class="btn btn-outline btn-sm" id="exportApprovedBtn" href="/api/export/approved/xlsx">Export Excel</a>
          </div>

          <div class="row-wrap" style="justify-content:space-between;gap:12px;">
            <div class="pill-bar" id="approvedPills">
              <button class="pill ${state.signal === "all" ? "active" : ""}" data-sig="all">All</button>
              <button class="pill ${state.signal === "phase4_pms" ? "active" : ""}" data-sig="phase4_pms">Phase IV / PMS</button>
              <button class="pill ${state.signal === "phase3_cleared" ? "active" : ""}" data-sig="phase3_cleared">Phase III Cleared</button>
            </div>
            <input type="text" id="approvedSearchInput" class="input" style="max-width:280px;height:36px;"
              value="${esc(state.q)}" placeholder="Filter drug or company" />
          </div>
        </div>

        <div id="approvedGrid" class="decision-grid">
          <div class="loading-box" style="grid-column:1/-1;">Loading...</div>
        </div>
      </div>
    `;

    const gridEl = document.getElementById("approvedGrid");
    const inputEl = document.getElementById("approvedSearchInput");
    const exportBtn = document.getElementById("exportApprovedBtn");

    async function load() {
      gridEl.innerHTML = `<div class="loading-box" style="grid-column:1/-1;">Loading...</div>`;
      exportBtn.href = `/api/export/approved/xlsx${CDSCOApi.qs({ signal: state.signal, q: state.q })}`;
      try {
        const data = await CDSCOApi.getApprovedSignals({
          signal: state.signal,
          q: state.q,
          limit: 300,
        });

        if (!data.results.length) {
          gridEl.innerHTML = `<div class="card" style="grid-column:1/-1;"><div class="muted text-sm">No matching drugs found.</div></div>`;
          return;
        }

        gridEl.innerHTML = data.results.map((r) => OverviewView.renderDecisionCard(r)).join("");
        gridEl.querySelectorAll("[data-open-dec]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
        });
        gridEl.querySelectorAll("[data-open-timeline]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.navigate("timeline", { query: el.getAttribute("data-open-timeline") }));
        });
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
