/* Drug, Single-Ingredient, Strict FDC, and Multi-Mode Regulatory Search View */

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
          <h4>External Web Search (Preserves Full Query &amp; All Ingredients)</h4>
          <p class="text-xs muted" style="margin:0 0 12px;">${esc(ext.notices.external_warning)}</p>
          <div class="row-wrap">
            <a class="btn btn-navy" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">
              Search Google
            </a>
            <a class="btn btn-teal" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">
              Search CDSCO Website
            </a>
            <a class="btn btn-outline" target="_blank" rel="noopener noreferrer" href="${esc(ext.official_documents_search.url)}">
              Search Official Regulatory Documents
            </a>
          </div>
          <div class="text-xs muted mono" style="margin-top:8px;">
            CDSCO Query: ${esc(ext.cdsco_search.query)}
          </div>
        </div>
      `;
    }
    return `
      <div class="external-box" style="margin-top:14px;">
        <div class="row-wrap" style="justify-content:space-between;">
          <div>
            <strong>Search the Web</strong>
            <span class="text-xs muted"> &mdash; Check external sources for additional verification (not verified regulatory evidence).</span>
          </div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.google_search.url)}">Search Google</a>
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.cdsco_search.url)}">Search CDSCO</a>
            <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(ext.official_documents_search.url)}">Official Regulatory Docs</a>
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
              <th>Meeting Date</th>
              <th>Committee / Subdivision</th>
              <th>Drug / Product &amp; Composition</th>
              <th>Manufacturer</th>
              <th>Recommendation</th>
              <th>Classification</th>
              <th>PDF Source</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map(
                (r) => `
              <tr class="clickable-row" data-decision-id="${r.id}">
                <td style="white-space:nowrap;">
                  <strong>${esc(r.meeting_date || "N/A")}</strong>
                  <div class="text-xs muted">${esc(r.meeting_number || "")} ${r.agenda_number ? "&bull; " + esc(r.agenda_number) : ""}</div>
                </td>
                <td>
                  <div style="font-weight:600;">${esc(r.committee_name)}</div>
                  ${r.subdivision_name ? `<div class="text-xs muted">${esc(r.subdivision_name)}</div>` : ""}
                  ${r.cdsco_division ? `<div class="text-xs muted">${esc(r.cdsco_division)}</div>` : ""}
                </td>
                <td>
                  <div style="font-weight:700;color:var(--navy-900);">${esc(r.drug_name || "Regulatory Item")}</div>
                  ${r.brand_name ? `<div class="text-xs">Brand: <strong>${esc(r.brand_name)}</strong></div>` : ""}
                  ${r.fdc_composition ? `<div class="text-xs"><span class="badge badge-teal">FDC</span> ${esc(r.fdc_composition)}</div>` : ""}
                  ${r.strength ? `<div class="text-xs muted">${esc(r.strength)} ${esc(r.dosage_form || "")}</div>` : ""}
                  ${r.match_label ? `<div style="margin-top:3px;"><span class="badge badge-slate">${esc(r.match_label)}</span></div>` : ""}
                </td>
                <td>${esc(r.manufacturer_name || "—")}</td>
                <td style="max-width:340px;">
                  <div>${esc((r.recommendation_summary || r.exact_recommendation || "").slice(0, 200))}</div>
                  <div class="text-xs muted" style="margin-top:3px;">${esc(r.verified_regulatory_status)}</div>
                </td>
                <td>
                  <span class="badge ${classBadge(r.decision_classification)}">${esc(r.decision_classification)}</span>
                  <div class="text-xs muted" style="margin-top:4px;">${esc(r.data_layer === "shared_verified" ? "Shared Verified" : "Local Extracted")}</div>
                </td>
                <td style="white-space:nowrap;">
                  ${
                    r.original_pdf_url
                      ? `<a class="btn btn-outline btn-xs" href="${esc(r.original_pdf_url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">Original PDF${r.source_page_number ? " p." + r.source_page_number : ""}</a>`
                      : r.document_id
                      ? `<a class="btn btn-outline btn-xs" href="/api/documents/${r.document_id}/pdf" target="_blank" onclick="event.stopPropagation()">Local PDF</a>`
                      : "—"
                  }
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  async function runSearch(resultsEl) {
    resultsEl.innerHTML = `<div class="loading-box">Searching CDSCO database...</div>`;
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
    };

    try {
      const data = await CDSCOApi.search(params);

      // Duplicate or Ambiguity Confirmation Gate (Section 10)
      if (data.status === "confirmation_required") {
        resultsEl.innerHTML = `
          <div class="alert alert-warn">
            <h4 style="margin:0 0 6px;">Query Confirmation Required</h4>
            <p style="margin:0 0 8px;">${esc(data.message)}</p>
            ${
              data.duplicate_warnings && data.duplicate_warnings.length
                ? `<ul class="text-sm" style="margin:0 0 10px 18px;">${data.duplicate_warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`
                : ""
            }
            <div class="row-wrap">
              <button class="btn btn-teal btn-sm" id="confirmNormBtn">
                Confirm &amp; Search Normalized Composition: ${esc(data.normalized_interpretation)}
              </button>
            </div>
          </div>
          ${renderExternalSearchBlock(data.external_search, false)}
        `;
        document.getElementById("confirmNormBtn").addEventListener("click", () => {
          state.confirm_normalized = true;
          runSearch(resultsEl);
        });
        return;
      }

      const exportParams = { ...params };
      let headerInfo = `
        <div class="row-wrap" style="justify-content:space-between;margin-bottom:12px;">
          <div>
            <strong>${data.total}</strong> matching regulatory record(s)
            <span class="badge badge-slate" style="margin-left:6px;">Mode: ${esc(data.effective_mode)}</span>
          </div>
          <div class="row-wrap">
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("xlsx", exportParams)}">Export Excel (.xlsx)</a>
            <a class="btn btn-outline btn-xs" href="${CDSCOApi.exportUrl("csv", exportParams)}">Export CSV (.csv)</a>
          </div>
        </div>
      `;

      // Duplicate warning if confirmed
      let warnHtml = "";
      if (data.duplicate_warnings && data.duplicate_warnings.length) {
        warnHtml += `<div class="alert alert-warn text-sm">${data.duplicate_warnings.map((w) => `<div>${esc(w)}</div>`).join("")}</div>`;
      }

      // Strict FDC message banner
      if (data.effective_mode === "strict_fdc" && data.message) {
        const cls = data.total === 0 ? "alert-warn" : data.fdc_groups.exact.length === 0 ? "alert-info" : "alert-teal";
        warnHtml += `<div class="alert ${cls} text-sm"><strong>Strict FDC Matching:</strong> ${esc(data.message)}</div>`;
      }

      // Category tabs for Single-Ingredient search (Section 9)
      let categoryTabsHtml = "";
      let rowsToShow = data.results;
      if (data.effective_mode === "single_ingredient" && data.categories && Object.keys(data.categories).length) {
        const cats = data.categories;
        const tabDefs = [
          { id: "all", label: `All Ranked (${data.total})` },
          { id: "exact_single_ingredient", label: `1. Exact Single (${(cats.exact_single_ingredient || []).length})` },
          { id: "fdcs_containing_ingredient", label: `2. FDCs Containing (${(cats.fdcs_containing_ingredient || []).length})` },
          { id: "synonym_matches", label: `3. Synonym Matches (${(cats.synonym_matches || []).length})` },
          { id: "related_chemical_forms", label: `4. Related Chemical Forms (${(cats.related_chemical_forms || []).length})` },
        ];
        categoryTabsHtml = `
          <div class="pill-bar" id="catTabs">
            ${tabDefs
              .map(
                (t) =>
                  `<button class="pill ${state.activeCategoryTab === t.id ? "active" : ""}" data-cat="${t.id}">${esc(t.label)}</button>`
              )
              .join("")}
          </div>
        `;
        if (state.activeCategoryTab !== "all" && cats[state.activeCategoryTab]) {
          rowsToShow = cats[state.activeCategoryTab];
        }
      }

      // Unextracted discovered PDF matches (allows instant on-demand extraction of historical PDFs like 2024 SEC docs!)
      let unextractedHtml = "";
      if (data.unextracted_document_matches && data.unextracted_document_matches.length) {
        unextractedHtml = `
          <div class="alert alert-info" style="margin-bottom:14px;">
            <div style="font-weight:700;margin-bottom:6px;">
              Discovered CDSCO PDFs Matching "${esc(data.query)}" Not Yet Extracted (${data.unextracted_document_matches.length})
            </div>
            <div class="stack" style="gap:6px;">
              ${data.unextracted_document_matches
                .map(
                  (u) => `
                <div class="row-wrap" style="justify-content:space-between;background:#fff;padding:8px 10px;border-radius:8px;border:1px solid #bfdbfe;">
                  <div class="text-xs">
                    <strong>${esc(u.title)}</strong>
                    <div class="muted">${esc(u.committee_name || u.committee_code || "")} ${u.subdivision_name ? "&bull; " + esc(u.subdivision_name) : ""} &bull; ${esc(u.meeting_date || "N/A")}</div>
                  </div>
                  <div class="row-wrap" style="gap:6px;">
                    <button class="btn btn-teal btn-xs" data-extract-doc="${u.id}">Download &amp; Extract Now</button>
                    ${u.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(u.source_url)}" target="_blank" rel="noopener noreferrer">Open PDF</a>` : ""}
                  </div>
                </div>`
                )
                .join("")}
            </div>
          </div>
        `;
      }

      // Strict FDC grouped display
      let bodyHtml = "";
      if (data.total === 0) {
        bodyHtml = unextractedHtml + renderExternalSearchBlock(data.external_search, true);
      } else if (data.effective_mode === "strict_fdc" && data.fdc_groups) {
        const g = data.fdc_groups;
        if (g.exact && g.exact.length) {
          bodyHtml += `<h4 style="margin:8px 0;">Priority 1: Exact Ingredient-Set Matches (${g.exact.length})</h4>` + renderResultsTable(g.exact);
        }
        if (g.superset_plus_one && g.superset_plus_one.length) {
          bodyHtml += `<h4 style="margin:14px 0 8px;">Priority 2: Supersets (+1 Additional Ingredient) (${g.superset_plus_one.length})</h4>` + renderResultsTable(g.superset_plus_one);
        }
        if (g.superset_plus_multiple && g.superset_plus_multiple.length) {
          bodyHtml += `<h4 style="margin:14px 0 8px;">Priority 3: Supersets (+Multiple Additional Ingredients) (${g.superset_plus_multiple.length})</h4>` + renderResultsTable(g.superset_plus_multiple);
        }
        bodyHtml += unextractedHtml + renderExternalSearchBlock(data.external_search, false);
      } else {
        bodyHtml =
          unextractedHtml +
          (rowsToShow.length
            ? renderResultsTable(rowsToShow)
            : `<div class="muted text-sm" style="padding:14px 0;">No records in this category tab.</div>`) +
          renderExternalSearchBlock(data.external_search, false);
      }

      resultsEl.innerHTML = `<div class="card">${headerInfo}${warnHtml}${categoryTabsHtml}${bodyHtml}</div>`;

      // Bind one-click on-demand extraction buttons for discovered historical PDFs
      resultsEl.querySelectorAll("[data-extract-doc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const docId = Number(btn.getAttribute("data-extract-doc"));
          btn.disabled = true;
          btn.textContent = "Extracting...";
          try {
            await CDSCOApi.extractDocumentNow(docId);
            runSearch(resultsEl);
          } catch (err) {
            btn.disabled = false;
            btn.textContent = "Retry Extract";
          }
        });
      });

      // Bind row clicks to Decision Detail modal
      resultsEl.querySelectorAll("tr.clickable-row").forEach((tr) => {
        tr.addEventListener("click", () => {
          const did = tr.getAttribute("data-decision-id");
          if (did) window.CDSCOApp.openDecisionModal(Number(did));
        });
      });

      // Bind category tabs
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
    if (initialFilters) {
      Object.assign(state, initialFilters);
    }
    if (!filterOptions) {
      filterOptions = await CDSCOApi.getFilterOptions();
    }

    const modes = [
      { id: "auto", label: "Drug / Ingredient (Smart)" },
      { id: "exact_fdc", label: "Exact FDC (Strict)" },
      { id: "manufacturer", label: "Manufacturer" },
      { id: "brand", label: "Brand" },
      { id: "committee", label: "Committee" },
      { id: "application_number", label: "Application No." },
      { id: "full_text", label: "Full-Text Recommendations" },
    ];

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="pill-bar" id="searchModeBar">
            ${modes
              .map((m) => `<button class="pill ${state.mode === m.id ? "active" : ""}" data-mode="${m.id}">${esc(m.label)}</button>`)
              .join("")}
          </div>

          <div class="search-hero">
            <input type="text" id="mainSearchInput" class="search-main-input"
              value="${esc(state.q)}"
              placeholder="Search drug, salt, FDC, manufacturer, or regulatory decision..." autocomplete="off" />
            <button class="btn btn-navy" id="searchSubmitBtn">Search</button>
            <button class="btn btn-outline" id="searchClearBtn">Reset</button>
            <div class="autocomplete-list hidden" id="acList"></div>
          </div>

          <div class="text-xs muted" style="margin-bottom:8px;">
            Tip: For strict FDC searches use <span class="mono">A + B + C</span>, <span class="mono">A, B, C</span>, or space-separated ingredient names. Partial combinations are strictly excluded.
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
              <label class="field-label">Decision Classification</label>
              <select id="fltClass" class="select">
                <option value="">All Classifications</option>
                ${filterOptions.classifications.map((c) => `<option value="${esc(c)}" ${state.classification === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">Sort by Meeting Date</label>
              <select id="fltSort" class="select">
                <option value="newest" ${state.sort === "newest" ? "selected" : ""}>Newest First (Default)</option>
                <option value="oldest" ${state.sort === "oldest" ? "selected" : ""}>Oldest First</option>
              </select>
            </div>
            <div>
              <label class="field-label">Manufacturer</label>
              <input type="text" id="fltMfr" class="input" value="${esc(state.manufacturer)}" placeholder="Filter firm name..." />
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
              <label class="field-label">Verification Status</label>
              <select id="fltVerif" class="select">
                <option value="">All Statuses</option>
                ${filterOptions.verification_statuses.map((v) => `<option value="${esc(v)}" ${state.verification_status === v ? "selected" : ""}>${esc(v)}</option>`).join("")}
              </select>
            </div>
          </div>
        </div>

        <div id="searchResultsArea"></div>
      </div>
    `;

    const inputEl = document.getElementById("mainSearchInput");
    const acList = document.getElementById("acList");
    const resultsEl = document.getElementById("searchResultsArea");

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

    document.getElementById("searchSubmitBtn").addEventListener("click", syncFiltersAndSearch);
    document.getElementById("searchClearBtn").addEventListener("click", () => {
      state = {
        q: "", mode: "auto", committee: "", subdivision: "", manufacturer: "",
        date_from: "", date_to: "", classification: "", proposal_type: "",
        verification_status: "", sort: "newest", confirm_normalized: false, activeCategoryTab: "all",
      };
      render(container);
    });

    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") syncFiltersAndSearch();
    });

    // Live database-backed autocomplete
    inputEl.addEventListener("input", () => {
      clearTimeout(acTimer);
      const val = inputEl.value.trim();
      if (val.length < 2) {
        acList.classList.add("hidden");
        return;
      }
      acTimer = setTimeout(async () => {
        try {
          const cat = state.mode === "manufacturer" ? "manufacturer" : state.mode === "brand" ? "brand" : "all";
          const res = await CDSCOApi.autocomplete(val, cat);
          if (!res.suggestions.length) {
            acList.classList.add("hidden");
            return;
          }
          acList.innerHTML = res.suggestions
            .map(
              (s) => `
              <div class="ac-item" data-val="${esc(s.label)}">
                <div><strong>${esc(s.label)}</strong> <span class="text-xs muted">${esc(s.detail)}</span></div>
                <span class="ac-type">${esc(s.type)}</span>
              </div>`
            )
            .join("");
          acList.classList.remove("hidden");
          acList.querySelectorAll(".ac-item").forEach((el) => {
            el.addEventListener("click", () => {
              inputEl.value = el.getAttribute("data-val");
              syncFiltersAndSearch();
            });
          });
        } catch (_) {
          acList.classList.add("hidden");
        }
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

    await runSearch(resultsEl);
  }

  return { render, classBadge, renderExternalSearchBlock };
})();
