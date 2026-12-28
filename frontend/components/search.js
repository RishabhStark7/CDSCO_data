/* Simplified V4 Drug Search, Full-Width Exact Match, Compact Related FDC Table & A–Z Directory */

window.SearchView = (() => {
  const esc = window.CDSCOCharts.esc;

  let activeTab = "drugs"; // drugs (default) | records | az
  let filtersOpen = false;
  let azState = { letter: "", q: "", drug_type: "all", intended_use: "all", sort: "alpha" };
  let cachedFilterOpts = null;
  let activeSearchAbort = null;
  let activeAcAbort = null;

  let lastState = {
    query: "",
    mode: "auto",
    committee: "",
    subdivision: "",
    manufacturer: "",
    classification: "",
    date_from: "",
    date_to: "",
    intended_use: "all",
    drug_type: "all",
    sort: "relevance",
    exact_literal: false,
  };

  // Client-side state for compact Related FDC Table
  let relFdcState = {
    all: [],
    q: "",
    ingCount: "all",
    intendedUse: "all",
    evidence: "all",
    sort: "relevance",
    shown: 12,
  };

  function renderExternalSearchBlock(ext, showNotice = true) {
    if (!ext) return "";
    return `
      <div class="notice-well" style="margin-top:12px;">
        ${
          showNotice
            ? `<div style="font-weight:500;color:var(--text-primary);margin-bottom:4px;">No matching regulatory records were found in the currently indexed database.</div>
               <div class="text-xs muted" style="margin-bottom:10px;">Absence of indexed records does not confirm absence of approval, rejection, or prohibition.</div>`
            : ""
        }
        <div class="row-wrap" style="gap:8px;">
          <a class="btn btn-primary btn-sm" href="${esc(ext.google_search.url)}" target="_blank" rel="noopener noreferrer">Search Google</a>
          <a class="btn btn-outline btn-sm" href="${esc(ext.cdsco_search.url)}" target="_blank" rel="noopener noreferrer">Search CDSCO website</a>
        </div>
      </div>`;
  }

  function highlightTermsHtml(text, query) {
    const safe = esc(text || "");
    const terms = (query || "")
      .trim()
      .split(/[\s+,]+/)
      .filter((t) => t.length >= 3)
      .slice(0, 6);
    if (!terms.length) return safe;
    const pat = new RegExp(
      `(${terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`,
      "gi"
    );
    return safe.replace(pat, `<mark class="hl-match">$1</mark>`);
  }

  function countActiveAdvancedFilters() {
    let n = 0;
    if (lastState.mode && lastState.mode !== "auto") n++;
    if (lastState.drug_type && lastState.drug_type !== "all") n++;
    if (lastState.sort && lastState.sort !== "relevance") n++;
    if (lastState.committee) n++;
    if (lastState.subdivision) n++;
    if (lastState.classification) n++;
    if (lastState.manufacturer) n++;
    if (lastState.date_from || lastState.date_to) n++;
    return n;
  }

  function renderActiveFilterChipsHtml() {
    const chips = [];
    const add = (key, label) => chips.push(`<span class="filter-chip">${esc(label)}<button type="button" data-rm-filter="${esc(key)}" aria-label="Remove ${esc(label)}">&times;</button></span>`);
    if (lastState.intended_use && lastState.intended_use !== "all") add("intended_use", `Use: ${lastState.intended_use}`);
    if (lastState.mode && lastState.mode !== "auto") add("mode", `Mode: ${lastState.mode}`);
    if (lastState.drug_type && lastState.drug_type !== "all") add("drug_type", `Type: ${lastState.drug_type}`);
    if (lastState.committee) add("committee", `Committee: ${lastState.committee}`);
    if (lastState.subdivision) add("subdivision", `SEC: ${lastState.subdivision}`);
    if (lastState.classification) add("classification", `Decision: ${lastState.classification}`);
    if (lastState.manufacturer) add("manufacturer", `Applicant: ${lastState.manufacturer}`);
    if (lastState.date_from) add("date_from", `From: ${lastState.date_from}`);
    if (lastState.date_to) add("date_to", `To: ${lastState.date_to}`);
    if (lastState.sort && lastState.sort !== "relevance") add("sort", `Sort: ${lastState.sort}`);
    return chips.length ? `<div class="active-filter-chips">${chips.join("")}</div>` : "";
  }

  function renderRelatedFdcTableInto(slotEl) {
    if (!slotEl) return;
    const qLow = (relFdcState.q || "").trim().toLowerCase();
    let list = relFdcState.all.filter((c) => {
      if (qLow && !(c.canonical_name || "").toLowerCase().includes(qLow)) return false;
      if (relFdcState.ingCount === "2" && Number(c.ingredient_count || 0) !== 2) return false;
      if (relFdcState.ingCount === "3" && Number(c.ingredient_count || 0) !== 3) return false;
      if (relFdcState.ingCount === "4+" && Number(c.ingredient_count || 0) < 4) return false;
      if (relFdcState.intendedUse !== "all") {
        const iu = String(c.intended_use_summary || "UNSPECIFIED").toUpperCase();
        if (relFdcState.intendedUse === "HUMAN" && !["HUMAN", "HUMAN_AND_VETERINARY"].includes(iu)) return false;
        if (relFdcState.intendedUse === "VETERINARY" && !["VETERINARY", "HUMAN_AND_VETERINARY"].includes(iu)) return false;
      }
      if (relFdcState.evidence !== "all") {
        const ev = DrugMonographView.compactEvidenceSummary(c);
        if (relFdcState.evidence === "approval" && ev.key !== "approval") return false;
        if (relFdcState.evidence === "warning" && ev.key !== "prohibition" && ev.key !== "restriction") return false;
        if (relFdcState.evidence === "committee" && ev.key !== "committee") return false;
      }
      return true;
    });

    if (relFdcState.sort === "alpha") {
      list = [...list].sort((a, b) => (a.canonical_name || "").localeCompare(b.canonical_name || ""));
    } else if (relFdcState.sort === "records") {
      list = [...list].sort((a, b) => Number(b.total_records || 0) - Number(a.total_records || 0));
    }

    const visible = list.slice(0, relFdcState.shown);
    const remaining = Math.max(0, list.length - visible.length);

    slotEl.innerHTML = `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Drug combination</th>
              <th>Regulatory evidence</th>
              <th style="text-align:right;">Records</th>
              <th style="width:28px;"></th>
            </tr>
          </thead>
          <tbody>
            ${
              visible.length
                ? visible
                    .map((c) => {
                      const uid = c.stable_uid || String(c.drug_id);
                      const ev = DrugMonographView.compactEvidenceSummary(c);
                      const iuTxt = DrugMonographView.intendedUseText(c.intended_use_summary);
                      return `
                      <tr class="clickable-row" role="button" tabindex="0" data-open-monograph="${esc(uid)}">
                        <td>
                          <div style="font-weight:500;">${esc(c.canonical_name)}</div>
                          ${iuTxt ? `<div class="text-xs muted">${esc(iuTxt)}</div>` : ""}
                        </td>
                        <td>
                          <span class="evidence-line ${ev.tone}"><span class="evidence-dot"></span>${esc(ev.text)}</span>
                        </td>
                        <td class="col-num tabular">${Number(c.total_records || 0).toLocaleString()}</td>
                        <td class="muted" aria-hidden="true">&rarr;</td>
                      </tr>`;
                    })
                    .join("")
                : `<tr><td colspan="4" class="muted text-sm">No related combinations match these filters.</td></tr>`
            }
          </tbody>
        </table>
      </div>
      ${
        remaining > 0
          ? `<div style="margin-top:12px;text-align:center;">
               <button type="button" class="btn btn-outline btn-sm" id="relFdcShowMoreBtn">Show more (${remaining.toLocaleString()} remaining)</button>
             </div>`
          : ""
      }
    `;

    DrugMonographView.wireDrugCardActions(slotEl);
    const moreBtn = slotEl.querySelector("#relFdcShowMoreBtn");
    if (moreBtn) {
      moreBtn.addEventListener("click", () => {
        relFdcState.shown += 15;
        renderRelatedFdcTableInto(slotEl);
      });
    }
  }

  async function render(container, initial = {}) {
    if (initial && initial.query !== undefined) {
      lastState.query = initial.query || "";
      lastState.exact_literal = false;
    }
    if (initial && initial.mode) lastState.mode = initial.mode;
    if (initial && initial.tab) activeTab = initial.tab;
    if (initial && initial.filters) Object.assign(lastState, initial.filters);

    let opts = cachedFilterOpts || { committees: [], subdivisions: [], classifications: [] };
    if (!cachedFilterOpts) {
      try {
        opts = await CDSCOApi.getFilterOptions();
        cachedFilterOpts = opts;
      } catch (_) {}
    }
    if (!container.isConnected && container.id !== "viewContainer") return;

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px;">
            <div class="tab-strip" id="searchViewTabs">
              <button class="tab-chip ${activeTab === "drugs" ? "active" : ""}" data-stab="drugs">Drugs &amp; FDCs</button>
              <button class="tab-chip ${activeTab === "records" ? "active" : ""}" data-stab="records">Individual records</button>
              <button class="tab-chip ${activeTab === "az" ? "active" : ""}" data-stab="az">A–Z directory</button>
            </div>
          </div>

          <div id="searchControlsSlot"></div>
        </div>

        <div id="searchNotice"></div>
        <div id="searchResultMeta" class="text-sm secondary" style="font-weight:500;"></div>
        <div id="searchResultsArea"></div>
      </div>
    `;

    const controlsSlot = document.getElementById("searchControlsSlot");
    const resultsArea = document.getElementById("searchResultsArea");
    const noticeArea = document.getElementById("searchNotice");
    const metaArea = document.getElementById("searchResultMeta");
    let searchSeq = 0;

    document.querySelectorAll("#searchViewTabs button").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeTab = btn.getAttribute("data-stab") || "drugs";
        document.querySelectorAll("#searchViewTabs button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        mountControlsAndRun();
      });
    });

    function mountControlsAndRun() {
      noticeArea.innerHTML = "";
      metaArea.innerHTML = "";
      if (activeTab === "az") {
        renderAZControls();
        loadAZ();
      } else {
        renderSearchControls();
        runSearch(false);
      }
    }

    function renderSearchControls() {
      const advCount = countActiveAdvancedFilters();
      controlsSlot.innerHTML = `
        <div class="row-wrap" style="gap:8px;align-items:stretch;">
          <div style="position:relative;flex:1;min-width:260px;">
            <input type="text" id="srchQuery" class="input"
              value="${esc(lastState.query)}"
              placeholder="Search drug, salt, FDC (e.g. Ceftriaxone + Sulbactam), manufacturer, or keyword" autocomplete="off" />
            <div class="autocomplete-list hidden" id="srchAcList" role="listbox"></div>
          </div>
          ${DrugMonographView.intendedUseSelectHtml("srchIntendedUse", lastState.intended_use, "width:165px;")}
          <button type="button" class="btn btn-outline" id="srchFiltersToggleBtn" aria-expanded="${filtersOpen}">
            Filters${advCount ? ` (${advCount})` : ""}
          </button>
          <button type="button" class="btn btn-primary" id="srchBtn">Search</button>
        </div>

        <div id="srchActiveChips">${renderActiveFilterChipsHtml()}</div>

        <div id="srchFiltersPanel" class="${filtersOpen ? "" : "hidden"}" style="margin-top:12px;padding-top:12px;border-top:1px solid var(--hairline);">
          <div class="row-wrap" style="gap:8px;">
            <select id="srchMode" class="select" style="width:155px;" aria-label="Search mode">
              <option value="auto" ${lastState.mode === "auto" ? "selected" : ""}>Smart auto</option>
              <option value="drug" ${lastState.mode === "drug" ? "selected" : ""}>Drug / Salt</option>
              <option value="exact_fdc" ${lastState.mode === "exact_fdc" ? "selected" : ""}>Strict FDC</option>
              <option value="manufacturer" ${lastState.mode === "manufacturer" ? "selected" : ""}>Manufacturer</option>
              <option value="committee" ${lastState.mode === "committee" ? "selected" : ""}>Committee</option>
              <option value="application_number" ${lastState.mode === "application_number" ? "selected" : ""}>File / App No.</option>
              <option value="full_text" ${lastState.mode === "full_text" ? "selected" : ""}>Full text</option>
            </select>
            <select id="srchDrugType" class="select" style="width:135px;" aria-label="Drug type">
              <option value="all" ${lastState.drug_type === "all" ? "selected" : ""}>All drug types</option>
              <option value="single" ${lastState.drug_type === "single" ? "selected" : ""}>Single ingredient</option>
              <option value="fdc" ${lastState.drug_type === "fdc" ? "selected" : ""}>FDC only</option>
            </select>
            <select id="srchSort" class="select" style="width:145px;" aria-label="Sort">
              <option value="relevance" ${lastState.sort === "relevance" ? "selected" : ""}>Sort: Relevance</option>
              <option value="newest" ${lastState.sort === "newest" ? "selected" : ""}>Newest first</option>
              <option value="oldest" ${lastState.sort === "oldest" ? "selected" : ""}>Oldest first</option>
              ${activeTab === "drugs" ? `<option value="records" ${lastState.sort === "records" ? "selected" : ""}>Most records</option><option value="alpha" ${lastState.sort === "alpha" ? "selected" : ""}>A–Z</option>` : ""}
            </select>
            <select id="srchComm" class="select" style="width:195px;" aria-label="Committee">
              <option value="">All committees</option>
              ${(opts.committees || []).map((c) => `<option value="${esc(c.code)}" ${lastState.committee === c.code ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
            </select>
            <select id="srchSub" class="select" style="width:205px;" aria-label="SEC subdivision">
              <option value="">All SEC subdivisions</option>
              ${(opts.subdivisions || []).map((s) => `<option value="${esc(s.name)}" ${lastState.subdivision === s.name ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
            </select>
            <select id="srchCls" class="select" style="width:195px;" aria-label="Classification">
              <option value="">All classifications</option>
              ${(opts.classifications || []).map((cl) => `<option value="${esc(cl)}" ${lastState.classification === cl ? "selected" : ""}>${esc(cl)}</option>`).join("")}
            </select>
            <input type="text" id="srchMfr" class="input" style="width:175px;" value="${esc(lastState.manufacturer)}" placeholder="Manufacturer" />
            <input type="date" id="srchFrom" class="input" style="width:140px;" value="${esc(lastState.date_from)}" aria-label="Date from" />
            <input type="date" id="srchTo" class="input" style="width:140px;" value="${esc(lastState.date_to)}" aria-label="Date to" />
            <button type="button" class="btn btn-outline btn-sm" id="srchResetBtn">Reset filters</button>
          </div>
        </div>
      `;

      const qInput = document.getElementById("srchQuery");
      const acBox = document.getElementById("srchAcList");
      const toggleBtn = document.getElementById("srchFiltersToggleBtn");
      const panelEl = document.getElementById("srchFiltersPanel");
      let acTimer = null;
      let acItems = [];
      let acActiveIdx = -1;

      if (toggleBtn && panelEl) {
        toggleBtn.addEventListener("click", () => {
          filtersOpen = !filtersOpen;
          panelEl.classList.toggle("hidden", !filtersOpen);
          toggleBtn.setAttribute("aria-expanded", String(filtersOpen));
        });
      }

      function wireChipRemovals() {
        const chipsWrap = document.getElementById("srchActiveChips");
        if (!chipsWrap) return;
        chipsWrap.querySelectorAll("[data-rm-filter]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const k = btn.getAttribute("data-rm-filter");
            if (k === "intended_use" || k === "drug_type") lastState[k] = "all";
            else if (k === "mode") lastState.mode = "auto";
            else if (k === "sort") lastState.sort = "relevance";
            else if (k) lastState[k] = "";
            renderSearchControls();
            runSearch(false);
          });
        });
      }
      wireChipRemovals();

      function closeAc() {
        acBox.classList.add("hidden");
        acItems = [];
        acActiveIdx = -1;
      }

      function highlightAc(idx) {
        acActiveIdx = idx;
        acBox.querySelectorAll(".ac-item").forEach((el, i) => el.classList.toggle("active", i === acActiveIdx));
      }

      function selectAcItem(item) {
        closeAc();
        if (!item) return;
        if (item.drug_uid) {
          window.CDSCOApp.openDrugMonograph(item.drug_uid);
          return;
        }
        qInput.value = item.label || "";
        if (item.type === "manufacturer") {
          const modeEl = document.getElementById("srchMode");
          if (modeEl) modeEl.value = "manufacturer";
        }
        lastState.exact_literal = false;
        runSearch(false);
      }

      qInput.addEventListener("input", () => {
        lastState.exact_literal = false;
        clearTimeout(acTimer);
        const val = qInput.value.trim();
        if (val.length < 2) {
          closeAc();
          return;
        }
        acTimer = setTimeout(async () => {
          try {
            if (activeAcAbort) activeAcAbort.abort();
            activeAcAbort = new AbortController();
            const res = await CDSCOApi.autocomplete(val, "all", { signal: activeAcAbort.signal });
            acItems = (res.suggestions || []).slice(0, 10);
            acActiveIdx = -1;
            if (!acItems.length) {
              closeAc();
              return;
            }
            acBox.innerHTML = acItems
              .map(
                (s, i) => `
                <div class="ac-item ${s.is_secondary ? "ac-secondary" : ""}" role="option" data-ac-idx="${i}">
                  <span class="ac-label">${s.is_secondary ? "&#8627; " : ""}${esc(s.label)}</span>
                  <span class="ac-type">${esc(s.detail || s.type)}</span>
                </div>`
              )
              .join("");
            acBox.classList.remove("hidden");
            acBox.querySelectorAll(".ac-item").forEach((el) => {
              el.addEventListener("mousedown", (e) => {
                e.preventDefault();
                selectAcItem(acItems[Number(el.getAttribute("data-ac-idx"))]);
              });
            });
          } catch (_) {
            closeAc();
          }
        }, 160);
      });

      qInput.addEventListener("keydown", (e) => {
        const isOpen = !acBox.classList.contains("hidden") && acItems.length > 0;
        if (e.key === "ArrowDown" && isOpen) {
          e.preventDefault();
          highlightAc((acActiveIdx + 1) % acItems.length);
        } else if (e.key === "ArrowUp" && isOpen) {
          e.preventDefault();
          highlightAc((acActiveIdx - 1 + acItems.length) % acItems.length);
        } else if (e.key === "Escape") {
          closeAc();
        } else if (e.key === "Enter") {
          e.preventDefault();
          if (isOpen && acActiveIdx >= 0 && acItems[acActiveIdx]) {
            selectAcItem(acItems[acActiveIdx]);
          } else {
            closeAc();
            lastState.exact_literal = false;
            runSearch(false);
          }
        }
      });

      document.addEventListener("click", (e) => {
        if (!acBox.contains(e.target) && e.target !== qInput) closeAc();
      });

      document.getElementById("srchBtn").addEventListener("click", () => {
        closeAc();
        lastState.exact_literal = false;
        runSearch(false);
      });

      ["srchMode", "srchIntendedUse", "srchDrugType", "srchSort", "srchComm", "srchSub", "srchCls", "srchFrom", "srchTo"].forEach((id) => {
        const el = document.getElementById(id);
        if (el) {
          el.addEventListener("change", () => {
            readControlValues();
            const chipsSlot = document.getElementById("srchActiveChips");
            if (chipsSlot) {
              chipsSlot.innerHTML = renderActiveFilterChipsHtml();
              wireChipRemovals();
            }
            const adv = countActiveAdvancedFilters();
            if (toggleBtn) toggleBtn.textContent = `Filters${adv ? ` (${adv})` : ""}`;
            runSearch(false);
          });
        }
      });

      const resetBtn = document.getElementById("srchResetBtn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          lastState = {
            query: "", mode: "auto", committee: "", subdivision: "", manufacturer: "",
            classification: "", date_from: "", date_to: "", intended_use: "all",
            drug_type: "all", sort: "relevance", exact_literal: false,
          };
          renderSearchControls();
          runSearch(false);
        });
      }
    }

    function readControlValues() {
      const val = (id) => (document.getElementById(id) ? document.getElementById(id).value : "");
      lastState.query = val("srchQuery").trim();
      lastState.mode = val("srchMode") || "auto";
      lastState.intended_use = val("srchIntendedUse") || "all";
      lastState.drug_type = val("srchDrugType") || "all";
      lastState.sort = val("srchSort") || "relevance";
      lastState.committee = val("srchComm");
      lastState.subdivision = val("srchSub");
      lastState.classification = val("srchCls");
      lastState.manufacturer = val("srchMfr").trim();
      lastState.date_from = val("srchFrom");
      lastState.date_to = val("srchTo");
    }

    async function runSearch(confirmNormalized = false) {
      const reqId = ++searchSeq;
      if (activeSearchAbort) activeSearchAbort.abort();
      const searchCtrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      activeSearchAbort = searchCtrl;

      readControlValues();
      const params = {
        q: lastState.query,
        mode: lastState.mode,
        committee: lastState.committee,
        subdivision: lastState.subdivision,
        manufacturer: lastState.manufacturer,
        classification: lastState.classification,
        date_from: lastState.date_from,
        date_to: lastState.date_to,
        intended_use: lastState.intended_use === "all" ? "" : lastState.intended_use,
        drug_type: lastState.drug_type === "all" ? "" : lastState.drug_type,
        sort: lastState.sort,
        exact_literal: lastState.exact_literal ? "true" : "",
        confirm_normalized: confirmNormalized ? "true" : "",
      };

      // Update contextual Topbar Export menu with current search query & filters!
      if (window.CDSCOApp && window.CDSCOApp.setSearchExportParams) {
        window.CDSCOApp.setSearchExportParams(params);
      }

      resultsArea.innerHTML = `<div class="loading-box">Searching regulatory archive</div>`;
      noticeArea.innerHTML = "";
      metaArea.innerHTML = "";

      try {
        const reqOpts = searchCtrl ? { signal: searchCtrl.signal, timeoutMs: 25000 } : { timeoutMs: 25000 };
        if (activeTab === "drugs") {
          const data = await CDSCOApi.searchDrugs({ ...params, limit: 150 }, reqOpts);
          if (reqId !== searchSeq) return;
          if (data.requires_confirmation) {
            renderConfirmationGate(data);
            return;
          }
          renderUnifiedSearchResults(data);
        } else {
          const recSort = lastState.sort === "oldest" ? "oldest" : "newest";
          const data = await CDSCOApi.search({ ...params, sort: recSort, limit: 150 }, reqOpts);
          if (reqId !== searchSeq) return;
          if (data.requires_confirmation) {
            renderConfirmationGate(data);
            return;
          }
          renderRecordSearchResults(data);
        }
      } catch (err) {
        if (reqId !== searchSeq || (err && err.name === "AbortError" && !err.isTimeout)) return;
        const extLinks = {
          google_search: { url: `https://www.google.com/search?q=${encodeURIComponent(`CDSCO ${lastState.query || ""}`)}` },
          cdsco_search: { url: `https://www.google.com/search?q=${encodeURIComponent(`site:cdsco.gov.in ${lastState.query || ""}`)}` },
        };
        const errTitle = err && err.isTimeout
          ? "Search request timed out while waiting for the local database."
          : "Search could not be completed due to a technical error. Please retry.";
        resultsArea.innerHTML = `
          <div class="card card-compact">
            <div class="alert alert-danger" style="margin-bottom:12px;">
              <strong>${esc(errTitle)}</strong>
            </div>
            <div class="row-wrap" style="gap:8px;">
              <button class="btn btn-primary btn-sm" id="retrySearchBtn">Retry search</button>
              <a class="btn btn-outline btn-sm" href="${esc(extLinks.google_search.url)}" target="_blank" rel="noopener noreferrer">Search Google</a>
              <a class="btn btn-outline btn-sm" href="${esc(extLinks.cdsco_search.url)}" target="_blank" rel="noopener noreferrer">Search CDSCO website</a>
            </div>
          </div>`;
        const retryBtn = document.getElementById("retrySearchBtn");
        if (retryBtn) retryBtn.addEventListener("click", () => runSearch(confirmNormalized));
      }
    }

    function renderConfirmationGate(data) {
      resultsArea.innerHTML = "";
      noticeArea.innerHTML = `
        <div class="card card-compact">
          <div style="font-weight:500;margin-bottom:6px;">Confirm normalized search interpretation</div>
          <div class="text-sm secondary" style="margin-bottom:12px;">${esc(data.message)}</div>
          <div class="row-wrap" style="gap:8px;">
            <button class="btn btn-primary btn-sm" id="confirmNormBtn">Search as: ${esc(data.normalized_interpretation)}</button>
          </div>
          ${renderExternalSearchBlock(data.external_search, false)}
        </div>`;
      const btn = document.getElementById("confirmNormBtn");
      if (btn) btn.addEventListener("click", () => runSearch(true));
    }

    function renderUnifiedSearchResults(data) {
      const notices = [];

      if (data.fuzzy_correction && data.fuzzy_correction.applied) {
        const fc = data.fuzzy_correction;
        notices.push(`
          <div class="fuzzy-banner">
            <div>
              <strong>${esc(fc.banner || `Showing results for ${fc.corrected_query}.`)}</strong>
              <span class="text-xs muted" style="margin-left:6px;">Original: &ldquo;${esc(fc.original_query)}&rdquo;</span>
            </div>
            <button class="btn btn-outline btn-xs" id="searchLiteralOrigBtn">Search exact wording</button>
          </div>`);
      }

      if (data.did_you_mean && data.did_you_mean.length) {
        notices.push(`
          <div class="dym-strip">
            <span class="text-xs muted" style="font-weight:500;">Did you mean?</span>
            ${data.did_you_mean.map((c) => `<button class="tab-chip" data-dym-q="${esc(c.canonical_name)}">${esc(c.canonical_name)}</button>`).join("")}
          </div>`);
      }

      if (data.unresolved_ingredients && data.unresolved_ingredients.length) {
        notices.push(`
          <div class="notice-well" style="border-left:3px solid var(--sem-warn);">
            <strong>Clarification needed:</strong> Could not resolve ingredient(s): <strong>${esc(data.unresolved_ingredients.join(", "))}</strong>.
          </div>`);
      }

      noticeArea.innerHTML = notices.join("");

      const litBtn = document.getElementById("searchLiteralOrigBtn");
      if (litBtn) {
        litBtn.addEventListener("click", () => {
          lastState.exact_literal = true;
          runSearch(false);
        });
      }
      noticeArea.querySelectorAll("[data-dym-q]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const nextQ = btn.getAttribute("data-dym-q") || "";
          const qEl = document.getElementById("srchQuery");
          if (qEl) qEl.value = nextQ;
          lastState.query = nextQ;
          lastState.exact_literal = false;
          runSearch(false);
        });
      });

      metaArea.innerHTML = `
        <div class="row-wrap" style="justify-content:space-between;align-items:center;">
          <span>${esc(data.summary_headline || "")}</span>
          ${data.total_regulatory_records > 0 ? `<button class="btn-link text-xs" id="switchToIndividualBtn">View individual records &rarr;</button>` : ""}
        </div>`;
      const swBtn = document.getElementById("switchToIndividualBtn");
      if (swBtn) {
        swBtn.addEventListener("click", () => {
          activeTab = "records";
          document.querySelectorAll("#searchViewTabs button").forEach((b) =>
            b.classList.toggle("active", b.getAttribute("data-stab") === "records")
          );
          mountControlsAndRun();
        });
      }

      const exact = data.exact_drugs || [];
      const related = data.related_drugs || [];
      const sections = data.sections || {};
      const mfrs = sections.manufacturers || [];
      const ftsRecs = sections.regulatory_records || [];
      const docs = sections.source_documents || [];

      if (!exact.length && !related.length && !mfrs.length && !ftsRecs.length && !docs.length) {
        resultsArea.innerHTML = `<div class="card">${renderExternalSearchBlock(data.external_search, true)}</div>`;
        return;
      }

      let html = `<div class="stack">`;

      // Section 1: Exact Canonical Match (Full-Width Featured Card if single match!)
      if (exact.length) {
        const isSingleFeatured = exact.length === 1 && Boolean(data.query);
        const exactTitle = isSingleFeatured
          ? "Exact match"
          : data.query
          ? `Matching drugs (${exact.length})`
          : `Indexed drugs & FDCs (${(data.unique_drug_count || 0).toLocaleString()})`;
        html += `
          <div>
            <div class="field-label" style="margin-bottom:8px;">${esc(exactTitle)}</div>
            <div class="${isSingleFeatured ? "stack-sm" : "drug-card-grid"}">
              ${exact.map((c) => DrugMonographView.renderDrugCard(c, { featured: isSingleFeatured })).join("")}
            </div>
          </div>`;
      }

      // Section 2: Compact Filterable & Paginated Related FDC Table (Section 4)
      if (related.length) {
        relFdcState = {
          all: related,
          q: "",
          ingCount: "all",
          intendedUse: "all",
          evidence: "all",
          sort: "relevance",
          shown: 12,
        };
        const relTitle =
          data.effective_mode === "strict_fdc"
            ? `Related larger combinations (${related.length})`
            : `Related FDCs containing this drug (${related.length})`;
        html += `
          <section class="card card-compact">
            <div class="row-wrap" style="justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;">
              <div class="field-label" style="margin:0;">${esc(relTitle)}</div>
              <div class="row-wrap" style="gap:6px;flex-wrap:wrap;">
                <input type="text" id="relFdcSearch" class="input" style="width:190px;height:30px;font-size:12.5px;" placeholder="Filter combinations" />
                <select id="relFdcIngCount" class="select" style="width:130px;height:30px;font-size:12.5px;">
                  <option value="all">All counts</option>
                  <option value="2">2 ingredients</option>
                  <option value="3">3 ingredients</option>
                  <option value="4+">4+ ingredients</option>
                </select>
                <select id="relFdcUse" class="select" style="width:120px;height:30px;font-size:12.5px;">
                  <option value="all">All uses</option>
                  <option value="HUMAN">Human</option>
                  <option value="VETERINARY">Veterinary</option>
                </select>
                <select id="relFdcEv" class="select" style="width:155px;height:30px;font-size:12.5px;">
                  <option value="all">All evidence</option>
                  <option value="approval">Approval documented</option>
                  <option value="warning">Prohibition / restriction</option>
                  <option value="committee">Committee recs</option>
                </select>
                <select id="relFdcSort" class="select" style="width:125px;height:30px;font-size:12.5px;">
                  <option value="relevance">Relevance</option>
                  <option value="alpha">A–Z</option>
                  <option value="records">Most records</option>
                </select>
              </div>
            </div>
            <div id="relFdcTableSlot"></div>
          </section>`;
      }

      // Section 3: Matching Validated Manufacturers (with consolidated synonyms)
      if (mfrs.length) {
        html += `
          <div class="card card-compact">
            <div class="field-label" style="margin-bottom:10px;">Manufacturers (${mfrs.length})</div>
            <div class="stack-sm">
              ${mfrs
                .map((m) => {
                  const synHtml = window.ManufacturersView && typeof window.ManufacturersView.renderSynonymChips === "function"
                    ? window.ManufacturersView.renderSynonymChips(m.aliases || [], 5)
                    : "";
                  return `
                    <div class="decision-card" role="button" tabindex="0" data-search-mfr="${esc(m.canonical_name)}" style="padding:12px 14px;cursor:pointer;">
                      <div class="row-wrap" style="justify-content:space-between;align-items:baseline;gap:8px;">
                        <div style="font-weight:600;color:var(--text-primary);font-size:14px;">${esc(m.canonical_name)}</div>
                        <div class="row-wrap" style="gap:8px;">
                          <span class="text-xs mono" style="font-weight:600;">${m.decision_count} ${m.decision_count === 1 ? "record" : "records"}</span>
                          <span class="muted text-xs">&rarr;</span>
                        </div>
                      </div>
                      ${synHtml}
                    </div>`;
                })
                .join("")}
            </div>
          </div>`;
      }

      // Section 4: Regulatory Records (Keyword / Full-Text / Application Matches)
      if (ftsRecs.length) {
        html += `
          <div>
            <div class="field-label" style="margin-bottom:8px;">Regulatory records (${ftsRecs.length}${ftsRecs.length >= 40 ? "+" : ""})</div>
            <div class="stack-sm">
              ${ftsRecs
                .slice(0, 30)
                .map(
                  (r) => `
                <article class="card card-compact" style="cursor:pointer;" data-open-dec="${r.id}">
                  <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-bottom:4px;">
                    <div class="row-wrap" style="gap:6px;align-items:center;">
                      <span class="mono text-xs muted">${esc(r.meeting_date || "—")}</span>
                      <span class="text-xs muted">&middot; ${esc(r.subdivision_name || r.committee_code || r.committee_name || "CDSCO")}</span>
                      ${DrugMonographView.intendedUseBadge(r.intended_use_category, r.target_species)}
                    </div>
                    <span class="status-tag">${esc(r.decision_classification || "Recorded")}</span>
                  </div>
                  <div style="font-weight:500;margin-bottom:4px;">
                    ${esc(r.drug_name || r.canonical_drug_name || "Regulatory record")}
                    ${r.manufacturer_canonical || r.manufacturer_name ? `<span class="text-xs muted" style="font-weight:400;"> &middot; ${esc(r.manufacturer_canonical || r.manufacturer_name)}</span>` : ""}
                  </div>
                  <div class="text-xs secondary">${highlightTermsHtml(r.highlight_snippet || r.recommendation_summary || r.exact_recommendation || "", data.query)}</div>
                </article>`
                )
                .join("")}
            </div>
          </div>`;
      }

      // Section 5: Source Documents
      if (docs.length) {
        html += `
          <div class="card card-compact">
            <div class="field-label" style="margin-bottom:8px;">Source documents (${docs.length})</div>
            <div class="stack-sm">
              ${docs
                .map(
                  (d) => `
                <div class="row-wrap" style="justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--hairline);">
                  <div style="min-width:0;flex:1;">
                    <div class="text-sm" style="font-weight:500;">${highlightTermsHtml(d.title, data.query)}</div>
                    <div class="text-xs muted">${esc(d.committee_code || d.committee_name || "")} &middot; ${esc(d.meeting_date || "—")} &middot; ${d.decision_count || 0} records</div>
                  </div>
                  ${d.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">Source PDF</a>` : ""}
                </div>`
                )
                .join("")}
            </div>
          </div>`;
      }

      if (data.query && data.external_search) {
        html += renderExternalSearchBlock(data.external_search, false);
      }

      html += `</div>`;
      resultsArea.innerHTML = html;
      DrugMonographView.wireDrugCardActions(resultsArea);

      // Hydrate & wire Related FDC table controls
      const relSlot = document.getElementById("relFdcTableSlot");
      if (relSlot && related.length) {
        renderRelatedFdcTableInto(relSlot);
        const bindRel = (id, key, isInput = false) => {
          const el = document.getElementById(id);
          if (!el) return;
          el.addEventListener(isInput ? "input" : "change", () => {
            relFdcState[key] = el.value;
            relFdcState.shown = 12;
            renderRelatedFdcTableInto(relSlot);
          });
        };
        bindRel("relFdcSearch", "q", true);
        bindRel("relFdcIngCount", "ingCount");
        bindRel("relFdcUse", "intendedUse");
        bindRel("relFdcEv", "evidence");
        bindRel("relFdcSort", "sort");
      }

      resultsArea.querySelectorAll("[data-open-dec]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
      });
      resultsArea.querySelectorAll("[data-search-mfr]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const mname = btn.getAttribute("data-search-mfr") || "";
          const qEl = document.getElementById("srchQuery");
          if (qEl) qEl.value = mname;
          lastState.query = mname;
          lastState.mode = "manufacturer";
          renderSearchControls();
          runSearch(false);
        });
      });
    }

    function renderRecordSearchResults(data) {
      metaArea.textContent = `${(data.total || 0).toLocaleString()} individual regulatory record(s)`;
      const rows = data.results || [];
      if (!rows.length) {
        resultsArea.innerHTML = `<div class="card">${renderExternalSearchBlock(data.external_search, true)}</div>`;
        return;
      }
      resultsArea.innerHTML = `
        <div class="decision-grid">
          ${rows.map((r) => OverviewView.renderDecisionCard(r)).join("")}
        </div>
        ${data.query && data.external_search ? renderExternalSearchBlock(data.external_search, false) : ""}`;
      resultsArea.querySelectorAll("[data-open-dec]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(el.getAttribute("data-open-dec"))));
      });
      resultsArea.querySelectorAll("[data-open-timeline]").forEach((el) => {
        el.addEventListener("click", () => window.CDSCOApp.navigate("timeline", { query: el.getAttribute("data-open-timeline") }));
      });
      DrugMonographView.wireDrugCardActions(resultsArea);
    }

    function renderAZControls() {
      const letters = ["", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ".split(""), "0-9"];
      controlsSlot.innerHTML = `
        <div class="stack-sm">
          <div class="row-wrap" style="gap:8px;align-items:center;">
            <input type="text" id="azFilterInput" class="input" style="flex:1;min-width:220px;"
              value="${esc(azState.q)}" placeholder="Filter canonical drug or FDC name" />
            ${DrugMonographView.intendedUseSelectHtml("azIntendedUse", azState.intended_use, "width:165px;")}
            <select id="azDrugType" class="select" style="width:140px;">
              <option value="all" ${azState.drug_type === "all" ? "selected" : ""}>All types</option>
              <option value="single" ${azState.drug_type === "single" ? "selected" : ""}>Single ingredient</option>
              <option value="fdc" ${azState.drug_type === "fdc" ? "selected" : ""}>FDCs only</option>
            </select>
            <select id="azSort" class="select" style="width:140px;">
              <option value="alpha" ${azState.sort === "alpha" ? "selected" : ""}>A–Z</option>
              <option value="records" ${azState.sort === "records" ? "selected" : ""}>Most records</option>
              <option value="newest" ${azState.sort === "newest" ? "selected" : ""}>Newest activity</option>
            </select>
          </div>
          <div class="az-bar" id="azLetterBar">
            ${letters
              .map(
                (lt) =>
                  `<button class="az-btn ${azState.letter === lt ? "active" : ""}" data-letter="${esc(lt)}">${lt || "All"}</button>`
              )
              .join("")}
          </div>
        </div>`;

      let timer = null;
      document.getElementById("azFilterInput").addEventListener("input", (e) => {
        clearTimeout(timer);
        timer = setTimeout(() => {
          azState.q = e.target.value.trim();
          loadAZ();
        }, 180);
      });
      ["azIntendedUse", "azDrugType", "azSort"].forEach((id) => {
        document.getElementById(id).addEventListener("change", () => {
          azState.intended_use = document.getElementById("azIntendedUse").value;
          azState.drug_type = document.getElementById("azDrugType").value;
          azState.sort = document.getElementById("azSort").value;
          loadAZ();
        });
      });
      document.querySelectorAll("#azLetterBar button").forEach((btn) => {
        btn.addEventListener("click", () => {
          azState.letter = btn.getAttribute("data-letter") || "";
          document.querySelectorAll("#azLetterBar button").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          loadAZ();
        });
      });
    }

    async function loadAZ() {
      resultsArea.innerHTML = `<div class="loading-box">Loading A–Z directory</div>`;
      try {
        const data = await CDSCOApi.getDrugsAZ({
          letter: azState.letter,
          q: azState.q,
          drug_type: azState.drug_type,
          intended_use: azState.intended_use === "all" ? "" : azState.intended_use,
          sort: azState.sort,
          limit: 120,
        });
        metaArea.textContent = `${data.total.toLocaleString()} unique canonical drugs & FDCs · ${data.total_regulatory_records.toLocaleString()} regulatory records`;
        if (!data.drugs.length) {
          resultsArea.innerHTML = `<div class="card"><div class="muted text-sm">No canonical drugs match this A–Z filter.</div></div>`;
          return;
        }
        resultsArea.innerHTML = `
          <div class="drug-card-grid">
            ${data.drugs.map((c) => DrugMonographView.renderDrugCard(c)).join("")}
          </div>`;
        DrugMonographView.wireDrugCardActions(resultsArea);
      } catch (err) {
        resultsArea.innerHTML = `<div class="alert alert-danger">Search could not be completed due to a technical error. Please retry.</div>`;
      }
    }

    mountControlsAndRun();
  }

  return { render, renderExternalSearchBlock };
})();
