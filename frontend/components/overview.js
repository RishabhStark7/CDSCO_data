/* Home View — Zomato-Style Discovery, Quick Browse Shelf & Scannable Decision Feed */

window.OverviewView = (() => {
  const esc = window.CDSCOCharts.esc;
  let activeFeedFilter = "approvals";

  function shortStatusLabel(r) {
    if (r.approval_signal && r.approval_signal.is_inferred_approved) {
      const b = r.approval_signal.approval_basis || "Approved";
      if (b.includes("Phase III") && b.includes("Phase IV")) return { text: "Approved · Phase III & IV", cls: "badge-green" };
      if (b.includes("Phase IV") || b.includes("PMS")) return { text: "Approved · Phase IV / PMS", cls: "badge-green" };
      if (b.includes("Phase III")) return { text: "Approved · Phase III Cleared", cls: "badge-green" };
      return { text: "Approved", cls: "badge-green" };
    }
    const cls = r.decision_classification || "Decision";
    return { text: cls, cls: SearchView.classBadge(cls) };
  }

  function renderDecisionCard(r) {
    const st = shortStatusLabel(r);
    const snippet = (
      (r.approval_signal && r.approval_signal.evidence_excerpt) ||
      r.recommendation_summary ||
      r.exact_recommendation ||
      ""
    ).slice(0, 175);

    return `
      <article class="decision-card" data-open-dec="${r.id}">
        <div class="dc-top">
          <div style="min-width:0;flex:1;">
            <div class="dc-drug">${esc(r.drug_name || "Regulatory Item")}</div>
            <div class="dc-meta">
              ${r.manufacturer_name ? `<span>${esc(r.manufacturer_name)}</span><span>&middot;</span>` : ""}
              <span>${esc(r.committee_code || r.committee_name || "CDSCO")}${r.subdivision_name ? " (" + esc(r.subdivision_name.replace(/^SEC\s*/i, "")) + ")" : ""}</span>
              <span>&middot;</span>
              <span>${esc(r.meeting_date || "Date N/A")}</span>
            </div>
          </div>
          <span class="badge ${st.cls}">${esc(st.text)}</span>
        </div>

        ${r.fdc_composition ? `<div class="text-xs muted"><strong style="color:var(--ink-700);">FDC:</strong> ${esc(r.fdc_composition)}</div>` : ""}
        <div class="dc-summary">${esc(snippet)}</div>

        <div class="dc-foot">
          <button class="btn-link" data-open-timeline="${esc(r.drug_name || "")}" onclick="event.stopPropagation()">Timeline</button>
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
    container.innerHTML = `<div class="loading-box">Loading CDSCO feed...</div>`;
    const [ov, approvedMeta] = await Promise.all([
      CDSCOApi.getOverview(),
      CDSCOApi.getApprovedSignals({ limit: 1 }).catch(() => ({ total: 0, unique_drugs: 0 })),
    ]);
    const k = ov.kpis;

    const approvedBadge = document.getElementById("navApprovedCount");
    if (approvedBadge && approvedMeta.unique_drugs > 0) {
      approvedBadge.textContent = approvedMeta.unique_drugs;
      approvedBadge.classList.remove("hidden");
    }

    container.innerHTML = `
      <div class="stack">
        <!-- Quick-Browse Category Shelf (Zomato Style) -->
        <section>
          <div class="section-head">
            <div>
              <h2 class="section-title">What are you looking for?</h2>
              <p class="section-sub">${k.extracted_documents.toLocaleString()} of ${k.total_documents.toLocaleString()} CDSCO PDFs indexed &middot; ${k.total_decisions.toLocaleString()} decisions</p>
            </div>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Export All (.xlsx)</a>
          </div>

          <div class="shelf-grid">
            <button class="shelf-tile" id="tileApproved">
              <div class="tile-orb orb-green">&#10003;</div>
              <div>
                <div class="tile-title">Approved Drugs</div>
                <div class="tile-stat">${approvedMeta.unique_drugs} drugs &middot; Phase IV &amp; III</div>
              </div>
            </button>
            <button class="shelf-tile" id="tileAllDrugs">
              <div class="tile-orb">&#128138;</div>
              <div>
                <div class="tile-title">All Drugs A&ndash;Z</div>
                <div class="tile-stat">${k.unique_drugs.toLocaleString()} indexed drugs</div>
              </div>
            </button>
            <button class="shelf-tile" id="tileSec">
              <div class="tile-orb orb-red">&#9877;</div>
              <div>
                <div class="tile-title">SEC Decisions</div>
                <div class="tile-stat">Latest committee minutes</div>
              </div>
            </button>
            <button class="shelf-tile" id="tileProhibitions">
              <div class="tile-orb orb-ink">&#9940;</div>
              <div>
                <div class="tile-title">Prohibitions</div>
                <div class="tile-stat">Banned &amp; not recommended</div>
              </div>
            </button>
            <button class="shelf-tile" id="tileManufacturers">
              <div class="tile-orb">&#127981;</div>
              <div>
                <div class="tile-title">Companies</div>
                <div class="tile-stat">${k.unique_manufacturers.toLocaleString()} manufacturers</div>
              </div>
            </button>
          </div>
        </section>

        <!-- Quick-Filtered Live Feed -->
        <section>
          <div class="section-head">
            <h2 class="section-title">Recent Regulatory Activity</h2>
            <button class="btn-link" id="seeAllFeedLink">Explore all &rarr;</button>
          </div>

          <div class="pill-bar" id="homeFeedPills" style="margin-bottom:16px;">
            <button class="pill ${activeFeedFilter === "approvals" ? "active" : ""}" data-feed="approvals">Recent Approvals</button>
            <button class="pill ${activeFeedFilter === "latest" ? "active" : ""}" data-feed="latest">Latest Decisions</button>
            <button class="pill ${activeFeedFilter === "phase4" ? "active" : ""}" data-feed="phase4">Phase IV / PMS</button>
            <button class="pill ${activeFeedFilter === "phase3" ? "active" : ""}" data-feed="phase3">Phase III Cleared</button>
            <button class="pill ${activeFeedFilter === "SEC" ? "active" : ""}" data-feed="SEC">SEC</button>
            <button class="pill ${activeFeedFilter === "DTAB" ? "active" : ""}" data-feed="DTAB">DTAB</button>
            <button class="pill ${activeFeedFilter === "TC" ? "active" : ""}" data-feed="TC">Technical Committee</button>
          </div>

          <div id="homeFeedGrid" class="decision-grid">
            <div class="loading-box" style="grid-column:1/-1;">Loading decisions...</div>
          </div>
        </section>

        <!-- Analytics Folded Away Until Needed (Zero Cognitive Clutter) -->
        <details class="soft-fold" id="analyticsFold">
          <summary>Archive Breakdown &amp; Activity Charts</summary>
          <div id="analyticsChartsArea" style="margin-top:20px;">
            <div class="muted text-sm">Loading charts...</div>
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
          feedGrid.innerHTML = `<div class="card" style="grid-column:1/-1;"><div class="muted text-sm">No records found for this filter yet.</div></div>`;
          return;
        }
        feedGrid.innerHTML = rows.map(renderDecisionCard).join("");
        feedGrid.querySelectorAll("[data-open-dec]").forEach((el) => {
          el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
        });
        feedGrid.querySelectorAll("[data-open-timeline]").forEach((el) => {
          el.addEventListener("click", () => {
            const drug = el.getAttribute("data-open-timeline");
            window.CDSCOApp.navigate("timeline", { query: drug });
          });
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
            <div class="field-label" style="margin-bottom:12px;">Top SEC Subdivisions</div>
            <div id="chartSubdiv"></div>
          </div>
          <div>
            <div class="field-label" style="margin-bottom:12px;">By Decision Outcome</div>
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

  return { render, renderDecisionCard, shortStatusLabel };
})();
