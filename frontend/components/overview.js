/* Home View — Clean Zomato-Style Discovery & Scannable Decision Feed */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;
  let activeFeedFilter = "approvals";

  function shortStatusLabel(r) {
    if (r.approval_signal && r.approval_signal.is_inferred_approved) {
      return { text: "Approved", cls: "badge-green", basis: approvalBasisShort(r.approval_signal) };
    }
    const raw = r.decision_classification || "";
    const low = raw.toLowerCase();
    if (low.includes("prohibition")) return { text: "Prohibition", cls: "badge-rose", basis: "" };
    if (low.includes("not recommended")) return { text: "Not Recommended", cls: "badge-rose", basis: "" };
    if (low.includes("approval") || low.includes("permission") || low.includes("clinical trial recommended")) {
      return { text: "Recommended", cls: "badge-green", basis: "" };
    }
    if (low.includes("deferred")) return { text: "Deferred", cls: "badge-amber", basis: "" };
    if (low.includes("revised") || low.includes("additional") || low.includes("further") || low.includes("referred")) {
      return { text: "Under Review", cls: "badge-amber", basis: "" };
    }
    if (low.includes("amendment") || low.includes("package insert") || low.includes("indication")) {
      return { text: "Update", cls: "badge-blue", basis: "" };
    }
    return { text: raw || "Record", cls: "badge-slate", basis: "" };
  }

  function approvalBasisShort(sig) {
    if (!sig) return "";
    const b = sig.approval_basis || "";
    if (b.includes("Phase III") && b.includes("Phase IV")) return "Phase III & IV";
    if (b.includes("Phase IV") || b.includes("PMS")) return "Phase IV / PMS";
    if (b.includes("Phase III")) return "Phase III Cleared";
    return "";
  }

  function displayDrugAndMfr(r) {
    let drug = (r.drug_name || "").trim();
    let mfr = (r.manufacturer_name || "").trim();
    // Guard against legacy rows where an FDC formulation string landed in manufacturer_name
    if (!drug && mfr && (mfr.includes("+") || mfr.includes("%") || /^FDC\//i.test(mfr))) {
      drug = mfr;
      mfr = "";
    }
    return { drug: drug || "Regulatory Record", mfr };
  }

  function renderDecisionCard(r) {
    const st = shortStatusLabel(r);
    const { drug, mfr } = displayDrugAndMfr(r);
    const snippet = CDSCOCharts.cleanText(
      (r.approval_signal && r.approval_signal.evidence_excerpt) ||
      r.recommendation_summary ||
      r.exact_recommendation ||
      ""
    ).slice(0, 175);

    const comm = r.committee_code || r.committee_name || "CDSCO";
    const sub = r.subdivision_name ? r.subdivision_name.replace(/^SEC\s*/i, "") : "";
    const metaParts = [
      mfr,
      sub ? `${comm} (${sub})` : comm,
      r.meeting_date || "",
      st.basis,
    ].filter(Boolean);

    return `
      <article class="decision-card" data-open-dec="${r.id}">
        <div class="dc-top">
          <div style="min-width:0;flex:1;">
            <div class="dc-drug">${esc(drug)}</div>
            <div class="dc-meta">${metaParts.map((p) => `<span>${esc(p)}</span>`).join("<span>&middot;</span>")}</div>
          </div>
          <span class="badge ${st.cls}">${esc(st.text)}</span>
        </div>

        <div class="dc-summary">${esc(snippet)}</div>

        <div class="dc-foot">
          <button class="btn-link" data-open-timeline="${esc(drug)}" onclick="event.stopPropagation()">Timeline</button>
          <div class="row-wrap" style="gap:6px;">
            ${
              r.original_pdf_url
                ? `<a class="btn btn-outline btn-xs" href="${esc(r.original_pdf_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">PDF</a>`
                : r.document_id
                ? `<a class="btn btn-outline btn-xs" href="/api/documents/${r.document_id}/pdf" target="_blank" onclick="event.stopPropagation()">PDF</a>`
                : ""
            }
            <button class="btn btn-outline btn-xs" data-open-dec="${r.id}" onclick="event.stopPropagation()">Details</button>
          </div>
        </div>
      </article>
    `;
  }

  async function render(container) {
    container.innerHTML = `
      <div class="stack">
        <!-- Quick-Browse Category Shelf -->
        <section>
          <div class="shelf-grid">
            <button class="shelf-tile" id="tileApproved">
              <div class="tile-orb orb-green">&#10003;</div>
              <div class="tile-title">Approved Drugs</div>
            </button>
            <button class="shelf-tile" id="tileAllDrugs">
              <div class="tile-orb">&#128138;</div>
              <div class="tile-title">All Drugs A&ndash;Z</div>
            </button>
            <button class="shelf-tile" id="tileSec">
              <div class="tile-orb orb-red">&#9877;</div>
              <div class="tile-title">SEC Decisions</div>
            </button>
            <button class="shelf-tile" id="tileProhibitions">
              <div class="tile-orb orb-ink">&#9940;</div>
              <div class="tile-title">Prohibitions</div>
            </button>
            <button class="shelf-tile" id="tileManufacturers">
              <div class="tile-orb">&#127981;</div>
              <div class="tile-title">Companies</div>
            </button>
          </div>
        </section>

        <!-- Filtered Live Feed -->
        <section>
          <div class="section-head">
            <h2 class="section-title">Recent Decisions</h2>
            <button class="btn-link" id="seeAllFeedLink">View all</button>
          </div>

          <div class="pill-bar" id="homeFeedPills" style="margin-bottom:16px;">
            <button class="pill ${activeFeedFilter === "approvals" ? "active" : ""}" data-feed="approvals">Approved</button>
            <button class="pill ${activeFeedFilter === "latest" ? "active" : ""}" data-feed="latest">Latest</button>
            <button class="pill ${activeFeedFilter === "phase4" ? "active" : ""}" data-feed="phase4">Phase IV / PMS</button>
            <button class="pill ${activeFeedFilter === "phase3" ? "active" : ""}" data-feed="phase3">Phase III Cleared</button>
            <button class="pill ${activeFeedFilter === "SEC" ? "active" : ""}" data-feed="SEC">SEC</button>
            <button class="pill ${activeFeedFilter === "DTAB" ? "active" : ""}" data-feed="DTAB">DTAB</button>
            <button class="pill ${activeFeedFilter === "TC" ? "active" : ""}" data-feed="TC">Technical Committee</button>
          </div>

          <div id="homeFeedGrid" class="decision-grid">
            <div class="loading-box" style="grid-column:1/-1;">Loading...</div>
          </div>
        </section>

        <!-- Folded Analytics -->
        <details class="soft-fold" id="analyticsFold">
          <summary>Analytics</summary>
          <div id="analyticsChartsArea" style="margin-top:20px;">
            <div class="muted text-sm">Loading...</div>
          </div>
        </details>
      </div>
    `;

    const feedGrid = document.getElementById("homeFeedGrid");

    async function loadFeed(filterKey) {
      activeFeedFilter = filterKey;
      feedGrid.innerHTML = `<div class="loading-box" style="grid-column:1/-1;">Loading...</div>`;
      try {
        let rows = [];
        if (filterKey === "approvals") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "all", limit: 12 });
          rows = d.results || [];
        } else if (filterKey === "phase4") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "phase4_pms", limit: 12 });
          rows = d.results || [];
        } else if (filterKey === "phase3") {
          const d = await CDSCOApi.getApprovedSignals({ signal: "phase3_cleared", limit: 12 });
          rows = d.results || [];
        } else if (filterKey === "latest") {
          const d = await CDSCOApi.search({ q: "", sort: "newest", limit: 12 });
          rows = d.results || [];
        } else {
          const d = await CDSCOApi.search({ q: "", committee: filterKey, sort: "newest", limit: 12 });
          rows = d.results || [];
        }

        if (!rows.length) {
          feedGrid.innerHTML = `<div class="card" style="grid-column:1/-1;"><div class="muted text-sm">No records found.</div></div>`;
          return;
        }
        feedGrid.innerHTML = rows.map(renderDecisionCard).join("");
        feedGrid.querySelectorAll("[data-open-dec]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
        });
        feedGrid.querySelectorAll("[data-open-timeline]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.navigate("timeline", { query: el.getAttribute("data-open-timeline") }));
        });
      } catch (err) {
        feedGrid.innerHTML = `<div class="alert alert-danger" style="grid-column:1/-1;">${esc(err.message)}</div>`;
      }
    }

    document.getElementById("tileApproved").addEventListener("click", () => window.CDSCOApp.navigate("approved"));
    document.getElementById("tileAllDrugs").addEventListener("click", () => window.CDSCOApp.navigate("search", { tab: "directory" }));
    document.getElementById("tileSec").addEventListener("click", () => window.CDSCOApp.navigate("search", { query: "", filters: { committee: "SEC" } }));
    document.getElementById("tileProhibitions").addEventListener("click", () => window.CDSCOApp.navigate("search", { query: "", filters: { classification: "Prohibition Recommended" } }));
    document.getElementById("tileManufacturers").addEventListener("click", () => window.CDSCOApp.navigate("companies", { tab: "manufacturers" }));

    document.getElementById("seeAllFeedLink").addEventListener("click", () => {
      if (["approvals", "phase4", "phase3"].includes(activeFeedFilter)) {
        window.CDSCOApp.navigate("approved", { signal: activeFeedFilter === "phase4" ? "phase4_pms" : activeFeedFilter === "phase3" ? "phase3_cleared" : "all" });
      } else if (["SEC", "DTAB", "TC"].includes(activeFeedFilter)) {
        window.CDSCOApp.navigate("search", { query: "", filters: { committee: activeFeedFilter } });
      } else {
        window.CDSCOApp.navigate("search", { query: "" });
      }
    });

    document.querySelectorAll("#homeFeedPills button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#homeFeedPills button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        loadFeed(btn.getAttribute("data-feed"));
      });
    });

    let chartsLoaded = false;
    document.getElementById("analyticsFold").addEventListener("toggle", async (e) => {
      if (!e.currentTarget.open || chartsLoaded) return;
      chartsLoaded = true;
      const area = document.getElementById("analyticsChartsArea");
      const charts = await CDSCOApi.getCharts();
      area.innerHTML = `
        <div class="grid-2" style="gap:24px;">
          <div>
            <div class="field-label" style="margin-bottom:12px;">By Committee</div>
            <div id="chartCommittee"></div>
          </div>
          <div>
            <div class="field-label" style="margin-bottom:12px;">Monthly Activity</div>
            <div id="chartMonthly"></div>
          </div>
          <div>
            <div class="field-label" style="margin-bottom:12px;">SEC Subdivisions</div>
            <div id="chartSubdiv"></div>
          </div>
          <div>
            <div class="field-label" style="margin-bottom:12px;">Outcomes</div>
            <div id="chartClass"></div>
          </div>
        </div>
      `;
      CDSCOCharts.renderHorizontalBars(document.getElementById("chartCommittee"), charts.committee_wise, "#e23744");
      CDSCOCharts.renderMonthlyColumns(document.getElementById("chartMonthly"), charts.monthly_activity);
      CDSCOCharts.renderHorizontalBars(document.getElementById("chartSubdiv"), charts.sec_subdivisions, "#267e3e");
      CDSCOCharts.renderHorizontalBars(document.getElementById("chartClass"), charts.decision_classifications);
    });

    await loadFeed(activeFeedFilter);
  }

  return { render, renderDecisionCard, shortStatusLabel, displayDrugAndMfr };
})();
