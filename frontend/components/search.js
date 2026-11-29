/* Drug, Ingredient, Strict FDC Search + Featured All-Drugs Directory (1mg Theme, 8px Grid) */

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
    proposal_type: "",
    verification_status: "",
    sort: "newest",
    confirm_normalized: false,
    activeCategoryTab: "all",
    drugDirectoryLetter: "",
    drugDirectoryFilter: "",
    showDirectory: true,
  };
  let filterOptions = null;
  let acTimer = null;

  function classBadge(cls) {
    const c = (cls || "").toLowerCase();
    if (c.includes("prohibition") || c.includes("not recommended")) return "badge-rose";
    if (c.includes("approval") || c.includes("permission") || c.includes("clinical trial recommended") || c.includes("package insert") || c.includes("indication")) return "badge-green";
    if (c.includes("revised") || c.includes("additional") || c.includes("deferred") || c.includes("further") || c.includes("referred")) return "badge-amber";
    if (c.includes("amendment")) return "badge-blue";
    return "badge-slate";
  }

  function renderExternalSearchBlock(ext, isZeroResult) {
    if (!ext) return "";
    if (isZeroResult) {
      return `
        <div class="alert alert-warn">
          <div style="font-weight:700;margin-bottom:4px;">${esc(ext.notices.no_result)}</div>
          <div class="text-sm">${esc(ext.notices.disclaimer)}</div>
        </div>
        <div class="external-box">
          <h4>Search External Sources</h4>
          <div class="row-wrap" style="margin-top:8px;">
            <a class="btn btn-primary btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">Search Google</a>
            <a class="btn btn-green btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">Search CDSCO Website</a>
            <a class="btn btn-outline btn-sm" target="_blank" rel="noopener noreferrer" href="${esc(ext.official_documents_search.url)}">Official Regulatory Docs</a>
          </div>
          <div class="text-xs muted mono" style="margin-top:8px;">${esc(ext.cdsco_search.query)}</div>
        </div>
      `;
    }
    return `
      <div class="external-box">
        <div class="row-wrap" style="justify-content:space-between;">
          <span class="text-sm"><strong>Search the Web</strong></span>
          <div class="row-wrap">
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">Google</a>
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">CDSCO</a>
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.official_documents_search.url)}">Official Docs</a>
          </div>
        </div>
      </div>
    `;
  }

  function renderResultsTable(rows) {
    if (!rows || !rows.length) return "";
    return `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Committee</th>
              <th>Drug / Product</th>
              <th>Manufacturer</th>
              <th>Recommendation</th>
              <th>Classification</th>
              <th>PDF</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map(
                (r) => `
              <tr class="clickable-row" data-decision-id="${r.id}">
                <td style="white-space:nowrap;">
                  <strong>${esc(r.meeting_date || "—")}</strong>
                  ${r.agenda_number ? `<div class="text-xs muted">${esc(r.agenda_number)}</div>` : ""}
                </td>
                <td>
                  <div style="font-weight:600;">${esc(r.committee_code || r.committee_name)}</div>
                  ${r.subdivision_name ? `<div class="text-xs muted">${esc(r.subdivision_name)}</div>` : ""}
                </td>
                <td>
                  <div style="font-weight:700;color:var(--ink-900);">${esc(r.drug_name || "Regulatory Item")}</div>
                  ${r.brand_name ? `<div class="text-xs muted">Brand: ${esc(r.brand_name)}</div>` : ""}
                  ${r.fdc_composition ? `<div class="text-xs" style="margin-top:4px;"><span class="badge badge-teal">FDC</span> ${esc(r.fdc_composition)}</div>` : ""}
                  ${r.strength ? `<div class="text-xs muted">${esc(r.strength)} ${esc(r.dosage_form || "")}</div>` : ""}
                </td>
                <td>${esc(r.manufacturer_name || "—")}</td>
                <td style="max-width:340px;">${esc((r.recommendation_summary || r.exact_recommendation || "").slice(0, 190))}</td>
                <td><span class="badge ${classBadge(r.decision_classification)}">${esc(r.decision_classification)}</span></td>
                <td style="white-space:nowrap;">
                  ${
                    r.original_pdf_url
                      ? `<a class="btn btn-outline btn-xs" href="${esc(r.original_pdf_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">PDF${r.source_page_number ? " p." + r.source_page_number : ""}</a>`
                      : r.document_id
                      ? `<a class="btn btn-outline btn-xs" href="/api/documents/${r.document_id}/pdf" target="_blank" onclick="event.stopPropagation()">PDF</a>`
                      : "—"
                  }
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <div class="text-xs muted" style="margin-top:12px;">
        Committee recommendations do not independently establish final CDSCO approval or legal prohibition. Click any row for full wording and verification status.
      </div>
    `;
  }

  async function loadAllDrugsDirectory(dirBodyEl, countBadgeEl, onSelectDrug) {
    dirBodyEl.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">Loading drugs...</div>`;
    try {
      const data = await CDSCOApi.getDrugs({
        q: state.drugDirectoryFilter,
        letter: state.drugDirectoryLetter,
        limit: 600,
      });
      if (countBadgeEl) countBadgeEl.textContent = `${data.total_unique_drugs}`;
      if (!data.drugs.length) {
        dirBodyEl.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No indexed drugs match this filter.</div>`;
        return;
      }
      dirBodyEl.innerHTML = `
        <div class="drug-chip-grid">
          ${data.drugs
            .map(
              (d) => `
            <button class="drug-chip-card" data-pick-drug="${esc(d.drug_name)}" title="${esc(d.drug_name)}">
              <div style="min-width:0;flex:1;">
                <div class="drug-chip-name">${esc(d.drug_name)}</div>
                <div class="drug-chip-meta">${esc(d.latest_meeting_date || "—")} ${d.is_fdc ? "&bull; FDC" : ""} ${d.committees ? "&bull; " + esc(d.committees) : ""}</div>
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
      proposal_type: state.proposal_type,
      verification_status: state.verification_status,
      sort: state.sort,
      confirm_normalized: state.confirm_normalized ? "true" : "",
      limit: 250,
    };

    try {
      const data = await CDSCOApi.search(params);

      if (data.status === "confirmation_required") {
        resultsEl.innerHTML = `
          <div class="card">
            <div class="alert alert-warn">
              <div style="font-weight:700;margin-bottom:8px;">Confirm Query Composition</div>
              <div class="text-sm" style="margin-bottom:8px;">${esc(data.message)}</div>
              ${
                data.duplicate_warnings && data.duplicate_warnings.length
                  ? `<ul class="text-sm" style="margin:0 0 12px 16px;">${data.duplicate_warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`
                  : ""
              }
              <button class="btn btn-primary btn-sm" id="confirmNormBtn">
                Search: ${esc(data.normalized_interpretation)}
              </button>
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

      const exportParams = { ...params };
      const headerInfo = `
        <div class="row-wrap" style="justify-content:space-between;margin-bottom:16px;">
          <div class="text-sm"><strong>${data.total}</strong> result${data.total === 1 ? "" : "s"}${state.q ? ` for <strong>"${esc(state.q)}"</strong>` : ""}</div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", exportParams)}">Export Excel</a>
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", exportParams)}">Export CSV</a>
          </div>
        </div>
      `;

      let warnHtml = "";
      if (data.duplicate_warnings && data.duplicate_warnings.length) {
        warnHtml += `<div class="alert alert-warn text-sm">${data.duplicate_warnings.map((w) => `<div>${esc(w)}</div>`).join("")}</div>`;
      }
      if (data.effective_mode === "strict_fdc" && data.message) {
        const cls = data.total === 0 ? "alert-warn" : data.fdc_groups.exact.length === 0 ? "alert-info" : "alert-teal";
        warnHtml += `<div class="alert ${cls} text-sm">${esc(data.message)}</div>`;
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
          { id: "related_chemical_forms", label: `Related Salts (${(cats.related_chemical_forms || []).length})` },
        ];
        categoryTabsHtml = `
          <div class="pill-bar" id="catTabs">
            ${tabDefs
              .map((t) => `<button class="pill ${state.activeCategoryTab === t.id ? "active" : ""}" data-cat="${t.id}">${esc(t.label)}</button>`)
              .join("")}
          </div>
        `;
        if (state.activeCategoryTab !== "all" && cats[state.activeCategoryTab]) {
          rowsToShow = cats[state.activeCategoryTab];
        }
      }

      let unextractedHtml = "";
      if (data.unextracted_document_matches && data.unextracted_document_matches.length) {
        unextractedHtml = `
          <div class="alert alert-info">
            <div style="font-weight:700;margin-bottom:8px;">Unextracted CDSCO PDFs matching "${esc(data.query)}" (${data.unextracted_document_matches.length})</div>
            <div class="stack" style="gap:8px;">
              ${data.unextracted_document_matches
                .map(
                  (u) => `
                <div class="row-wrap" style="justify-content:space-between;background:#fff;padding:8px 12px;border-radius:8px;border:1px solid #bfdbfe;">
                  <div class="text-xs">
                    <strong>${esc(u.title)}</strong>
                    <div class="muted">${esc(u.committee_code || "")} &bull; ${esc(u.meeting_date || "—")}</div>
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
          bodyHtml += `<h4 style="margin:8px 0;">Exact Combination (${g.exact.length})</h4>` + renderResultsTable(g.exact);
        }
        if (g.superset_plus_one && g.superset_plus_one.length) {
          bodyHtml += `<h4 style="margin:16px 0 8px;">Supersets (+1 Ingredient) (${g.superset_plus_one.length})</h4>` + renderResultsTable(g.superset_plus_one);
        }
        if (g.superset_plus_multiple && g.superset_plus_multiple.length) {
          bodyHtml += `<h4 style="margin:16px 0 8px;">Supersets (+Multiple) (${g.superset_plus_multiple.length})</h4>` + renderResultsTable(g.superset_plus_multiple);
        }
        bodyHtml += unextractedHtml + renderExternalSearchBlock(data.external_search, false);
      } else {
        bodyHtml =
          unextractedHtml +
          (rowsToShow.length
            ? renderResultsTable(rowsToShow)
            : `<div class="muted text-sm" style="padding:16px 0;">No records in this tab.</div>`) +
          renderExternalSearchBlock(data.external_search, false);
      }

      resultsEl.innerHTML = `<div class="card">${headerInfo}${warnHtml}${categoryTabsHtml}${bodyHtml}</div>`;

      resultsEl.querySelectorAll("[data-extract-doc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const docId = Number(btn.getAttribute("data-extract-doc"));
          btn.disabled = true;
          btn.textContent = "Extracting...";
          try {
            await CDSCOApi.extractDocumentNow(docId);
            runSearch(resultsEl);
          } catch (_) {
            btn.disabled = false;
            btn.textContent = "Retry";
          }
        });
      });

      resultsEl.querySelectorAll("tr.clickable-row").forEach((tr) => {
        tr.addEventListener("click", () => {
          const did = tr.getAttribute("data-decision-id");
          if (did) window.CDSCOApp.openDecisionModal(Number(did));
        });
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

  async function render(container, initialQuery = null, initialFilters = null) {
    if (initialQuery !== null) {
      state.q = initialQuery;
      state.confirm_normalized = false;
      state.activeCategoryTab = "all";
    }
    if (initialFilters) Object.assign(state, initialFilters);
    if (!filterOptions) filterOptions = await CDSCOApi.getFilterOptions();

    const modes = [
      { id: "auto", label: "Drug / Ingredient" },
      { id: "exact_fdc", label: "Strict FDC" },
      { id: "manufacturer", label: "Manufacturer" },
      { id: "brand", label: "Brand" },
      { id: "committee", label: "Committee" },
      { id: "application_number", label: "Application No." },
      { id: "full_text", label: "Full Text" },
    ];
    const letters = ["", "A","B","C","D","E","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V","W","X","Y","Z","#"];

    container.innerHTML = `
      <div class="stack">
        <!-- Search & Filters Card -->
        <div class="card">
          <div class="pill-bar" id="searchModeBar">
            ${modes.map((m) => `<button class="pill ${state.mode === m.id ? "active" : ""}" data-mode="${m.id}">${esc(m.label)}</button>`).join("")}
          </div>

          <div class="search-hero">
            <input type="text" id="mainSearchInput" class="search-main-input"
              value="${esc(state.q)}"
              placeholder="Search drug, salt, FDC, manufacturer, or regulatory decision..." autocomplete="off" />
            <button class="btn btn-primary" id="searchSubmitBtn">Search</button>
            <button class="btn btn-outline" id="searchClearBtn">Reset</button>
            <div class="autocomplete-list hidden" id="acList"></div>
          </div>

          <div class="filter-grid">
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
              <label class="field-label">Classification</label>
              <select id="fltClass" class="select">
                <option value="">All Classifications</option>
                ${filterOptions.classifications.map((c) => `<option value="${esc(c)}" ${state.classification === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">Sort</label>
              <select id="fltSort" class="select">
                <option value="newest" ${state.sort === "newest" ? "selected" : ""}>Newest First</option>
                <option value="oldest" ${state.sort === "oldest" ? "selected" : ""}>Oldest First</option>
              </select>
            </div>
            <div>
              <label class="field-label">Manufacturer</label>
              <input type="text" id="fltMfr" class="input" value="${esc(state.manufacturer)}" placeholder="Firm name" />
            </div>
            <div>
              <label class="field-label">Date From</label>
              <input type="date" id="fltDateFrom" class="input" value="${esc(state.date_from)}" />
            </div>
            <div>
              <label class="field-label">Date To</label>
              <input type="date" id="fltDateTo" class="input" value="${esc(state.date_to)}" />
            </div>
            <div>
              <label class="field-label">Verification</label>
              <select id="fltVerif" class="select">
                <option value="">All</option>
                ${filterOptions.verification_statuses.map((v) => `<option value="${esc(v)}" ${state.verification_status === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
              </select>
            </div>
          </div>
        </div>

        <!-- Featured All Indexed Drugs Directory (A-Z) -->
        <div class="card">
          <div class="card-title">
            <div class="row-wrap">
              <span>All Listed Drugs</span>
              <span class="badge badge-teal" id="allDrugsCountBadge">...</span>
            </div>
            <div class="row-wrap">
              <input type="text" id="dirFilterInput" class="input" style="width:200px;height:32px;font-size:13px;"
                value="${esc(state.drugDirectoryFilter)}" placeholder="Filter drug list..." />
              <button class="btn btn-outline btn-sm" id="toggleDirBtn">${state.showDirectory ? "Hide" : "Show"}</button>
            </div>
          </div>
          <div id="dirWrap" class="${state.showDirectory ? "" : "hidden"}">
            <div class="az-bar" id="azBar">
              ${letters.map((l) => `<button class="az-btn ${state.drugDirectoryLetter === l ? "active" : ""}" data-az="${l}">${l || "All"}</button>`).join("")}
            </div>
            <div id="allDrugsBody"></div>
          </div>
        </div>

        <!-- Search Results -->
        <div id="searchResultsArea"></div>
      </div>
    `;

    const inputEl = document.getElementById("mainSearchInput");
    const acList = document.getElementById("acList");
    const resultsEl = document.getElementById("searchResultsArea");
    const dirBody = document.getElementById("allDrugsBody");
    const dirCount = document.getElementById("allDrugsCountBadge");
    const dirWrap = document.getElementById("dirWrap");
    const dirInput = document.getElementById("dirFilterInput");

    const syncFiltersAndSearch = () => {
      state.q = inputEl.value.trim();
      state.committee = document.getElementById("fltCommittee").value;
      state.subdivision = document.getElementById("fltSubdiv").value;
      state.classification = document.getElementById("fltClass").value;
      state.sort = document.getElementById("fltSort").value;
      state.manufacturer = document.getElementById("fltMfr").value.trim();
      state.date_from = document.getElementById("fltDateFrom").value;
      state.date_to = document.getElementById("fltDateTo").value;
      state.verification_status = document.getElementById("fltVerif").value;
      state.confirm_normalized = false;
      state.activeCategoryTab = "all";
      acList.classList.add("hidden");
      runSearch(resultsEl);
    };

    const pickDrugFromDirectory = (drugName) => {
      inputEl.value = drugName;
      state.mode = "auto";
      syncFiltersAndSearch();
      resultsEl.scrollIntoView({ behavior: "smooth", block: "start" });
    };

    document.getElementById("toggleDirBtn").addEventListener("click", (e) => {
      state.showDirectory = !state.showDirectory;
      dirWrap.classList.toggle("hidden", !state.showDirectory);
      e.currentTarget.textContent = state.showDirectory ? "Hide" : "Show";
    });

    document.querySelectorAll("#azBar button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.drugDirectoryLetter = btn.getAttribute("data-az");
        document.querySelectorAll("#azBar button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        loadAllDrugsDirectory(dirBody, dirCount, pickDrugFromDirectory);
      });
    });

    let dirTimer = null;
    dirInput.addEventListener("input", () => {
      clearTimeout(dirTimer);
      dirTimer = setTimeout(() => {
        state.drugDirectoryFilter = dirInput.value.trim();
        loadAllDrugsDirectory(dirBody, dirCount, pickDrugFromDirectory);
      }, 180);
    });

    document.getElementById("searchSubmitBtn").addEventListener("click", syncFiltersAndSearch);
    document.getElementById("searchClearBtn").addEventListener("click", () => {
      state = {
        q: "", mode: "auto", committee: "", subdivision: "", manufacturer: "",
        date_from: "", date_to: "", classification: "", proposal_type: "",
        verification_status: "", sort: "newest", confirm_normalized: false,
        activeCategoryTab: "all", drugDirectoryLetter: "", drugDirectoryFilter: "", showDirectory: true,
      };
      render(container);
    });

    inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") syncFiltersAndSearch(); });

    inputEl.addEventListener("input", () => {
      clearTimeout(acTimer);
      const val = inputEl.value.trim();
      if (val.length < 2) { acList.classList.add("hidden"); return; }
      acTimer = setTimeout(async () => {
        try {
          const cat = state.mode === "manufacturer" ? "manufacturer" : state.mode === "brand" ? "brand" : "all";
          const res = await CDSCOApi.autocomplete(val, cat);
          if (!res.suggestions.length) { acList.classList.add("hidden"); return; }
          acList.innerHTML = res.suggestions
            .map((s) => `<div class="ac-item" data-val="${esc(s.label)}"><span><strong>${esc(s.label)}</strong></span><span class="ac-type">${esc(s.type)}</span></div>`)
            .join("");
          acList.classList.remove("hidden");
          acList.querySelectorAll(".ac-item").forEach((el) => {
            el.addEventListener("click", () => {
              inputEl.value = el.getAttribute("data-val");
              syncFiltersAndSearch();
            });
          });
        } catch (_) { acList.classList.add("hidden"); }
      }, 180);
    });

    document.addEventListener("click", (e) => {
      if (!acList.contains(e.target) && e.target !== inputEl) acList.classList.add("hidden");
    });

    document.querySelectorAll("#searchModeBar button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mode = btn.getAttribute("data-mode");
        document.querySelectorAll("#searchModeBar button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        syncFiltersAndSearch();
      });
    });

    ["fltCommittee", "fltSubdiv", "fltClass", "fltSort", "fltDateFrom", "fltDateTo", "fltVerif"].forEach((id) => {
      document.getElementById(id).addEventListener("change", syncFiltersAndSearch);
    });

    await Promise.all([
      loadAllDrugsDirectory(dirBody, dirCount, pickDrugFromDirectory),
      runSearch(resultsEl),
    ]);
  }

  return { render, classBadge, renderExternalSearchBlock };
})();
