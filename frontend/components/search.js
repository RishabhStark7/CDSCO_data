/* Streamlined Search & Browse All Drugs (A-Z) — Zomato Collapsible Filter Drawer & Decision Cards */

window.SearchView = (() => {
  const esc = window.CDSCOCharts.esc;
  let state = {
    q: "",
    mode: "auto",
    committee: "",
    subdivision: "",
    manufacturer: "",
    date_from: "",
    date_to: "",
    classification: "",
    sort: "newest",
    confirm_normalized: false,
    activeCategoryTab: "all",
    activeViewTab: "results", // "results" | "directory"
    filtersOpen: false,
    drugDirectoryLetter: "",
    drugDirectoryFilter: "",
  };
  let filterOptions = null;

  function classBadge(cls) {
    const c = (cls || "").toLowerCase();
    if (c.includes("prohibition") || c.includes("not recommended")) return "badge-rose";
    if (c.includes("approval") || c.includes("permission") || c.includes("clinical trial recommended") || c.includes("package insert") || c.includes("indication")) return "badge-green";
    if (c.includes("revised") || c.includes("additional") || c.includes("deferred") || c.includes("further") || c.includes("referred")) return "badge-amber";
    if (c.includes("amendment")) return "badge-blue";
    return "badge-slate";
  }

  function activeFilterCount() {
    let n = 0;
    if (state.mode !== "auto") n++;
    if (state.committee) n++;
    if (state.subdivision) n++;
    if (state.classification) n++;
    if (state.manufacturer) n++;
    if (state.date_from || state.date_to) n++;
    return n;
  }

  function renderExternalSearchBlock(ext, isZeroResult) {
    if (!ext) return "";
    if (isZeroResult) {
      return `
        <div class="notice-well">
          <div style="font-weight:700;margin-bottom:4px;">No matching CDSCO records found locally.</div>
          <div class="text-sm muted" style="margin-bottom:12px;">${esc(ext.notices.disclaimer)}</div>
          <div class="row-wrap">
            <a class="btn btn-primary btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">Search Google</a>
            <a class="btn btn-green btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">Search CDSCO</a>
            <a class="btn btn-outline btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.official_documents_search.url)}">Official Docs</a>
          </div>
        </div>
      `;
    }
    return `
      <div class="row-wrap" style="justify-content:space-between;padding-top:16px;border-top:1px solid var(--hairline);margin-top:16px;">
        <span class="text-xs muted">Check external sources</span>
        <div class="row-wrap">
          <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">Google</a>
          <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">CDSCO</a>
        </div>
      </div>
    `;
  }

  function renderCards(rows) {
    if (!rows || !rows.length) return "";
    return `<div class="decision-grid">${rows.map((r) => OverviewView.renderDecisionCard(r)).join("")}</div>`;
  }

  async function loadAllDrugsDirectory(dirBodyEl, onSelectDrug) {
    dirBodyEl.innerHTML = `<div class="loading-box">Loading drugs...</div>`;
    try {
      const data = await CDSCOApi.getDrugs({
        q: state.drugDirectoryFilter,
        letter: state.drugDirectoryLetter,
        limit: 600,
      });
      if (!data.drugs.length) {
        dirBodyEl.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No drugs match this filter.</div>`;
        return;
      }
      dirBodyEl.innerHTML = `
        <div class="text-xs muted" style="margin-bottom:12px;">Showing ${data.drugs.length} of ${data.total_unique_drugs} indexed drugs. Click any drug to view decisions.</div>
        <div class="drug-chip-grid">
          ${data.drugs
            .map(
              (d) => `
            <button class="drug-chip-card" data-pick-drug="${esc(d.drug_name)}" title="${esc(d.drug_name)}">
              <div style="min-width:0;flex:1;">
                <div class="drug-chip-name">${esc(d.drug_name)}</div>
                <div class="drug-chip-meta">${esc(d.latest_meeting_date || "—")}${d.is_fdc ? " &middot; FDC" : ""}${d.committees ? " &middot; " + esc(d.committees) : ""}</div>
              </div>
              <span class="drug-chip-count">${d.decision_count}</span>
            </button>`
            )
            .join("")}
        </div>
      `;
      dirBodyEl.querySelectorAll("[data-pick-drug]").forEach((btn) => {
        btn.addEventListener("click", () => onSelectDrug(btn.getAttribute("data-pick-drug")));
      });
    } catch (err) {
      dirBodyEl.innerHTML = `<div class="alert alert-danger text-sm">${esc(err.message)}</div>`;
    }
  }

  async function runSearch(resultsEl) {
    resultsEl.innerHTML = `<div class="loading-box">Searching records...</div>`;
    const params = {
      q: state.q,
      mode: state.mode,
      committee: state.committee,
      subdivision: state.subdivision,
      manufacturer: state.manufacturer,
      date_from: state.date_from,
      date_to: state.date_to,
      classification: state.classification,
      sort: state.sort,
      confirm_normalized: state.confirm_normalized ? "true" : "",
      limit: 200,
    };

    try {
      const data = await CDSCOApi.search(params);

      if (data.status === "confirmation_required") {
        resultsEl.innerHTML = `
          <div class="card">
            <div class="notice-well" style="margin-bottom:16px;">
              <div style="font-weight:700;margin-bottom:6px;">Confirm ingredients</div>
              <div class="text-sm muted" style="margin-bottom:12px;">${esc(data.message)}</div>
              <button class="btn btn-primary btn-sm" id="confirmNormBtn">Search ${esc(data.normalized_interpretation)}</button>
            </div>
            ${renderExternalSearchBlock(data.external_search, false)}
          </div>
        `;
        document.getElementById("confirmNormBtn").addEventListener("click", () => {
          state.confirm_normalized = true;
          runSearch(resultsEl);
        });
        return;
      }

      const headerInfo = `
        <div class="row-wrap" style="justify-content:space-between;margin-bottom:16px;">
          <div class="text-sm"><strong>${data.total}</strong> result${data.total === 1 ? "" : "s"}${state.q ? ` for <strong>"${esc(state.q)}"</strong>` : ""}</div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", params)}">Export Excel</a>
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", params)}">Export CSV</a>
          </div>
        </div>
      `;

      let warnHtml = "";
      if (data.effective_mode === "strict_fdc" && data.message) {
        warnHtml += `<div class="notice-well text-sm" style="margin-bottom:16px;">${esc(data.message)}</div>`;
      }

      let categoryTabsHtml = "";
      let rowsToShow = data.results;
      if (data.effective_mode === "single_ingredient" && data.categories && Object.keys(data.categories).length) {
        const cats = data.categories;
        const tabDefs = [
          { id: "all", label: `All (${data.total})` },
          { id: "exact_single_ingredient", label: `Single (${(cats.exact_single_ingredient || []).length})` },
          { id: "fdcs_containing_ingredient", label: `FDCs (${(cats.fdcs_containing_ingredient || []).length})` },
          { id: "synonym_matches", label: `Synonyms (${(cats.synonym_matches || []).length})` },
        ].filter((t) => t.id === "all" || (cats[t.id] && cats[t.id].length > 0));
        if (tabDefs.length > 1) {
          categoryTabsHtml = `
            <div class="pill-bar" id="catTabs" style="margin-bottom:16px;">
              ${tabDefs
                .map((t) => `<button class="pill ${state.activeCategoryTab === t.id ? "active" : ""}" data-cat="${t.id}">${esc(t.label)}</button>`)
                .join("")}
            </div>
          `;
        }
        if (state.activeCategoryTab !== "all" && cats[state.activeCategoryTab]) {
          rowsToShow = cats[state.activeCategoryTab];
        }
      }

      let unextractedHtml = "";
      if (data.unextracted_document_matches && data.unextracted_document_matches.length) {
        unextractedHtml = `
          <div class="notice-well" style="margin-bottom:16px;">
            <div style="font-weight:700;margin-bottom:8px;">Matching CDSCO PDFs not yet extracted (${data.unextracted_document_matches.length})</div>
            <div class="stack" style="gap:8px;">
              ${data.unextracted_document_matches
                .map(
                  (u) => `
                <div class="row-wrap" style="justify-content:space-between;background:#fff;padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);">
                  <div class="text-xs">
                    <strong>${esc(u.title)}</strong>
                    <div class="muted">${esc(u.committee_code || "")} &middot; ${esc(u.meeting_date || "—")}</div>
                  </div>
                  <div class="row-wrap">
                    <button class="btn btn-green btn-xs" data-extract-doc="${u.id}">Extract Now</button>
                    ${u.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(u.source_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
                  </div>
                </div>`
                )
                .join("")}
            </div>
          </div>
        `;
      }

      let bodyHtml = "";
      if (data.total === 0) {
        bodyHtml = unextractedHtml + renderExternalSearchBlock(data.external_search, true);
      } else if (data.effective_mode === "strict_fdc" && data.fdc_groups) {
        const g = data.fdc_groups;
        if (g.exact && g.exact.length) {
          bodyHtml += `<div class="field-label" style="margin:8px 0 10px;">Exact Combination (${g.exact.length})</div>` + renderCards(g.exact);
        }
        if (g.superset_plus_one && g.superset_plus_one.length) {
          bodyHtml += `<div class="field-label" style="margin:20px 0 10px;">With +1 Ingredient (${g.superset_plus_one.length})</div>` + renderCards(g.superset_plus_one);
        }
        if (g.superset_plus_multiple && g.superset_plus_multiple.length) {
          bodyHtml += `<div class="field-label" style="margin:20px 0 10px;">With Additional Ingredients (${g.superset_plus_multiple.length})</div>` + renderCards(g.superset_plus_multiple);
        }
        bodyHtml += unextractedHtml + renderExternalSearchBlock(data.external_search, false);
      } else {
        bodyHtml =
          unextractedHtml +
          (rowsToShow.length
            ? renderCards(rowsToShow)
            : `<div class="card"><div class="muted text-sm">No records in this tab.</div></div>`) +
          renderExternalSearchBlock(data.external_search, false);
      }

      resultsEl.innerHTML = `${headerInfo}${warnHtml}${categoryTabsHtml}${bodyHtml}`;

      resultsEl.querySelectorAll("[data-extract-doc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          btn.textContent = "Extracting...";
          try {
            await CDSCOApi.extractDocumentNow(Number(btn.getAttribute("data-extract-doc")));
            runSearch(resultsEl);
          } catch (_) {
            btn.disabled = false;
            btn.textContent = "Retry";
          }
        });
      });

      resultsEl.querySelectorAll("[data-open-dec]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
      });
      resultsEl.querySelectorAll("[data-open-timeline]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.navigate("timeline", { query: el.getAttribute("data-open-timeline") }));
      });
      resultsEl.querySelectorAll("#catTabs button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.activeCategoryTab = btn.getAttribute("data-cat");
          runSearch(resultsEl);
        });
      });
    } catch (err) {
      resultsEl.innerHTML = `<div class="alert alert-danger">Search failed: ${esc(err.message)}</div>`;
    }
  }

  async function render(container, initialQuery = null, initialFilters = null, initialTab = null) {
    if (initialQuery !== null) {
      state.q = initialQuery;
      state.confirm_normalized = false;
      state.activeCategoryTab = "all";
      state.activeViewTab = "results";
    }
    if (initialFilters) {
      Object.assign(state, initialFilters);
      state.activeViewTab = "results";
    }
    if (initialTab) {
      state.activeViewTab = initialTab;
    }
    if (!filterOptions) filterOptions = await CDSCOApi.getFilterOptions();

    const fCount = activeFilterCount();
    const letters = ["", "A","B","C","D","E","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V","W","X","Y","Z","#"];

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="justify-content:space-between;margin-bottom:14px;">
            <div class="segmented" id="searchViewSwitch">
              <button class="seg-btn ${state.activeViewTab === "results" ? "active" : ""}" data-vtab="results">Search Decisions</button>
              <button class="seg-btn ${state.activeViewTab === "directory" ? "active" : ""}" data-vtab="directory">Browse All Drugs (A&ndash;Z)</button>
            </div>
            <div class="row-wrap">
              <button class="btn btn-outline btn-sm" id="toggleFiltersBtn">
                Filters${fCount ? ` (${fCount})` : ""}
              </button>
              ${fCount || state.q ? `<button class="btn btn-ghost btn-sm" id="searchClearBtn">Reset</button>` : ""}
            </div>
          </div>

          <div id="searchControlsWrap" class="${state.activeViewTab === "directory" ? "hidden" : ""}">
            <div class="row-wrap" style="gap:8px;">
              <input type="text" id="mainSearchInput" class="input" style="flex:1;"
                value="${esc(state.q)}"
                placeholder="Type drug name, strict FDC (A + B), or manufacturer..." autocomplete="off" />
              <select id="fltSort" class="select" style="width:156px;">
                <option value="newest" ${state.sort === "newest" ? "selected" : ""}>Newest First</option>
                <option value="oldest" ${state.sort === "oldest" ? "selected" : ""}>Oldest First</option>
              </select>
              <button class="btn btn-primary" id="searchSubmitBtn">Search</button>
            </div>

            <!-- Collapsible Filter Tray (Hidden by Default for Low Cognitive Load) -->
            <div id="filterDrawer" class="filter-drawer ${state.filtersOpen ? "" : "hidden"}">
              <div class="filter-grid">
                <div>
                  <label class="field-label">Search Mode</label>
                  <select id="fltMode" class="select">
                    <option value="auto" ${state.mode === "auto" ? "selected" : ""}>Smart (Drug / FDC)</option>
                    <option value="exact_fdc" ${state.mode === "exact_fdc" ? "selected" : ""}>Strict FDC Only</option>
                    <option value="manufacturer" ${state.mode === "manufacturer" ? "selected" : ""}>Manufacturer</option>
                    <option value="brand" ${state.mode === "brand" ? "selected" : ""}>Brand</option>
                    <option value="full_text" ${state.mode === "full_text" ? "selected" : ""}>Full Text</option>
                  </select>
                </div>
                <div>
                  <label class="field-label">Committee</label>
                  <select id="fltCommittee" class="select">
                    <option value="">All Committees</option>
                    ${filterOptions.committees.map((c) => `<option value="${esc(c.code)}" ${state.committee === c.code ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
                  </select>
                </div>
                <div>
                  <label class="field-label">SEC Subdivision</label>
                  <select id="fltSubdiv" class="select">
                    <option value="">All Subdivisions</option>
                    ${filterOptions.subdivisions.map((s) => `<option value="${esc(s.name)}" ${state.subdivision === s.name ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
                  </select>
                </div>
                <div>
                  <label class="field-label">Decision Outcome</label>
                  <select id="fltClass" class="select">
                    <option value="">All Outcomes</option>
                    ${filterOptions.classifications.map((c) => `<option value="${esc(c)}" ${state.classification === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
                  </select>
                </div>
                <div>
                  <label class="field-label">Manufacturer</label>
                  <input type="text" id="fltMfr" class="input" value="${esc(state.manufacturer)}" placeholder="Company name" />
                </div>
                <div>
                  <label class="field-label">From Date</label>
                  <input type="date" id="fltDateFrom" class="input" value="${esc(state.date_from)}" />
                </div>
                <div>
                  <label class="field-label">To Date</label>
                  <input type="date" id="fltDateTo" class="input" value="${esc(state.date_to)}" />
                </div>
                <div style="display:flex;align-items:flex-end;">
                  <button class="btn btn-primary" id="applyFiltersBtn" style="width:100%;">Apply Filters</button>
                </div>
              </div>
            </div>
          </div>

          <div id="dirControlsWrap" class="${state.activeViewTab === "directory" ? "" : "hidden"}">
            <div class="row-wrap" style="margin-bottom:12px;">
              <input type="text" id="dirFilterInput" class="input" style="max-width:340px;"
                value="${esc(state.drugDirectoryFilter)}" placeholder="Filter drugs by name..." />
            </div>
            <div class="az-bar" id="azBar">
              ${letters.map((l) => `<button class="az-btn ${state.drugDirectoryLetter === l ? "active" : ""}" data-az="${l}">${l || "All"}</button>`).join("")}
            </div>
            <div id="allDrugsBody"></div>
          </div>
        </div>

        <div id="searchResultsArea" class="${state.activeViewTab === "directory" ? "hidden" : ""}"></div>
      </div>
    `;

    const inputEl = document.getElementById("mainSearchInput");
    const resultsEl = document.getElementById("searchResultsArea");
    const dirBody = document.getElementById("allDrugsBody");
    const filterDrawer = document.getElementById("filterDrawer");
    const toggleFiltersBtn = document.getElementById("toggleFiltersBtn");

    const syncFiltersAndSearch = () => {
      state.q = inputEl.value.trim();
      state.mode = document.getElementById("fltMode").value;
      state.committee = document.getElementById("fltCommittee").value;
      state.subdivision = document.getElementById("fltSubdiv").value;
      state.classification = document.getElementById("fltClass").value;
      state.sort = document.getElementById("fltSort").value;
      state.manufacturer = document.getElementById("fltMfr").value.trim();
      state.date_from = document.getElementById("fltDateFrom").value;
      state.date_to = document.getElementById("fltDateTo").value;
      state.confirm_normalized = false;
      state.activeCategoryTab = "all";
      const cnt = activeFilterCount();
      toggleFiltersBtn.textContent = cnt ? `Filters (${cnt})` : "Filters";
      runSearch(resultsEl);
    };

    const pickDrugFromDirectory = (drugName) => {
      state.q = drugName;
      state.mode = "auto";
      state.activeViewTab = "results";
      render(container, drugName);
    };

    document.querySelectorAll("#searchViewSwitch button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeViewTab = btn.getAttribute("data-vtab");
        render(container);
      });
    });

    toggleFiltersBtn.addEventListener("click", () => {
      state.filtersOpen = !state.filtersOpen;
      filterDrawer.classList.toggle("hidden", !state.filtersOpen);
    });

    const clearBtn = document.getElementById("searchClearBtn");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        state = {
          q: "", mode: "auto", committee: "", subdivision: "", manufacturer: "",
          date_from: "", date_to: "", classification: "", sort: "newest",
          confirm_normalized: false, activeCategoryTab: "all",
          activeViewTab: state.activeViewTab, filtersOpen: false,
          drugDirectoryLetter: "", drugDirectoryFilter: "",
        };
        render(container);
      });
    }

    document.getElementById("searchSubmitBtn").addEventListener("click", syncFiltersAndSearch);
    document.getElementById("applyFiltersBtn").addEventListener("click", () => {
      state.filtersOpen = false;
      filterDrawer.classList.add("hidden");
      syncFiltersAndSearch();
    });
    inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") syncFiltersAndSearch(); });
    document.getElementById("fltSort").addEventListener("change", syncFiltersAndSearch);

    document.querySelectorAll("#azBar button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.drugDirectoryLetter = btn.getAttribute("data-az");
        document.querySelectorAll("#azBar button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        loadAllDrugsDirectory(dirBody, pickDrugFromDirectory);
      });
    });

    let dirTimer = null;
    document.getElementById("dirFilterInput").addEventListener("input", (e) => {
      clearTimeout(dirTimer);
      dirTimer = setTimeout(() => {
        state.drugDirectoryFilter = e.target.value.trim();
        loadAllDrugsDirectory(dirBody, pickDrugFromDirectory);
      }, 180);
    });

    if (state.activeViewTab === "directory") {
      await loadAllDrugsDirectory(dirBody, pickDrugFromDirectory);
    } else {
      await runSearch(resultsEl);
    }
  }

  return { render, classBadge, renderExternalSearchBlock };
})();
