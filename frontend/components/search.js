/* Drug-Centric Search & A-Z Directory — Drugs & FDCs (Default) | Individual Regulatory Records | All Drugs A-Z */

window.SearchView = (() => {
  const esc = window.CDSCOCharts.esc;

  let activeTab = "drugs"; // drugs (default) | records | az
  let azState = { letter: "", q: "", drug_type: "all", intended_use: "all", sort: "alpha" };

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
    sort: "newest",
  };

  function renderExternalSearchBlock(ext, showNotice = true) {
    if (!ext) return "";
    return `
      <div class="notice-well" style="margin-top:12px;">
        ${
          showNotice
            ? `<div style="font-weight:500;color:var(--text-primary);margin-bottom:4px;">No matching records found in the currently indexed CDSCO database.</div>
               <div class="text-xs muted" style="margin-bottom:10px;">Absence of indexed records does not confirm absence of approval, rejection, or prohibition.</div>`
            : ""
        }
        <div class="row-wrap" style="gap:8px;">
          <a class="btn btn-primary btn-sm" href="${esc(ext.google_search.url)}" target="_blank" rel="noopener noreferrer">Search Google</a>
          <a class="btn btn-outline btn-sm" href="${esc(ext.cdsco_search.url)}" target="_blank" rel="noopener noreferrer">Search CDSCO website</a>
        </div>
      </div>`;
  }

  async function render(container, initial = {}) {
    if (initial.query !== undefined) lastState.query = initial.query;
    if (initial.tab) activeTab = initial.tab;
    if (initial.filters) Object.assign(lastState, initial.filters);

    const opts = await CDSCOApi.getFilterOptions();

    container.innerHTML = `
      <div class="stack">
        <!-- 3-Tab Mode Bar (Section 3) -->
        <div class="card card-compact">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px;">
            <div class="tab-strip" id="searchViewTabs">
              <button class="tab-chip ${activeTab === "drugs" ? "active" : ""}" data-stab="drugs">Drugs &amp; FDCs</button>
              <button class="tab-chip ${activeTab === "records" ? "active" : ""}" data-stab="records">Individual regulatory records</button>
              <button class="tab-chip ${activeTab === "az" ? "active" : ""}" data-stab="az">All drugs A–Z</button>
            </div>
            <div id="searchExportBar" class="row-wrap" style="gap:6px;"></div>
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
    const exportBar = document.getElementById("searchExportBar");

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
        exportBar.innerHTML = "";
        renderAZControls();
        loadAZ();
      } else {
        renderSearchControls();
        runSearch(false);
      }
    }

    function renderSearchControls() {
      controlsSlot.innerHTML = `
        <div class="row-wrap" style="gap:8px;align-items:stretch;">
          <div style="position:relative;flex:1;min-width:260px;">
            <input type="text" id="srchQuery" class="input"
              value="${esc(lastState.query)}"
              placeholder="Drug, single salt, FDC (e.g. Ceftriaxone + Sulbactam), or manufacturer" autocomplete="off" />
            <div class="autocomplete-list hidden" id="srchAcList"></div>
          </div>
          <select id="srchMode" class="select" style="width:155px;">
            <option value="auto" ${lastState.mode === "auto" ? "selected" : ""}>Smart auto</option>
            <option value="drug" ${lastState.mode === "drug" ? "selected" : ""}>Drug / Salt</option>
            <option value="exact_fdc" ${lastState.mode === "exact_fdc" ? "selected" : ""}>Strict FDC</option>
            <option value="manufacturer" ${lastState.mode === "manufacturer" ? "selected" : ""}>Manufacturer</option>
            <option value="brand" ${lastState.mode === "brand" ? "selected" : ""}>Brand</option>
            <option value="committee" ${lastState.mode === "committee" ? "selected" : ""}>Committee</option>
            <option value="application_number" ${lastState.mode === "application_number" ? "selected" : ""}>File / App No.</option>
            <option value="full_text" ${lastState.mode === "full_text" ? "selected" : ""}>Full text</option>
          </select>
          ${DrugMonographView.intendedUseSelectHtml("srchIntendedUse", lastState.intended_use, "width:165px;")}
          <select id="srchDrugType" class="select" style="width:130px;">
            <option value="all" ${lastState.drug_type === "all" ? "selected" : ""}>All types</option>
            <option value="single" ${lastState.drug_type === "single" ? "selected" : ""}>Single salt</option>
            <option value="fdc" ${lastState.drug_type === "fdc" ? "selected" : ""}>FDC only</option>
          </select>
          <select id="srchSort" class="select" style="width:135px;">
            <option value="newest" ${lastState.sort === "newest" ? "selected" : ""}>Newest first</option>
            <option value="oldest" ${lastState.sort === "oldest" ? "selected" : ""}>Oldest first</option>
            ${activeTab === "drugs" ? `<option value="records" ${lastState.sort === "records" ? "selected" : ""}>Most records</option><option value="alpha" ${lastState.sort === "alpha" ? "selected" : ""}>A–Z</option>` : ""}
          </select>
          <button class="btn btn-primary" id="srchBtn">Search</button>
        </div>

        <details class="soft-fold" style="margin-top:10px;">
          <summary>Advanced filters (committee, SEC subdivision, classification, dates)</summary>
          <div class="row-wrap" style="gap:8px;margin-top:10px;">
            <select id="srchComm" class="select" style="width:200px;">
              <option value="">All committees</option>
              ${opts.committees.map((c) => `<option value="${esc(c.code)}" ${lastState.committee === c.code ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
            </select>
            <select id="srchSub" class="select" style="width:210px;">
              <option value="">All subdivisions</option>
              ${opts.subdivisions.map((s) => `<option value="${esc(s.name)}" ${lastState.subdivision === s.name ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
            </select>
            <select id="srchCls" class="select" style="width:200px;">
              <option value="">All classifications</option>
              ${(opts.classifications || []).map((cl) => `<option value="${esc(cl)}" ${lastState.classification === cl ? "selected" : ""}>${esc(cl)}</option>`).join("")}
            </select>
            <input type="text" id="srchMfr" class="input" style="width:180px;" value="${esc(lastState.manufacturer)}" placeholder="Manufacturer" />
            <input type="date" id="srchFrom" class="input" style="width:140px;" value="${esc(lastState.date_from)}" />
            <input type="date" id="srchTo" class="input" style="width:140px;" value="${esc(lastState.date_to)}" />
            <button class="btn btn-outline btn-sm" id="srchResetBtn">Reset</button>
          </div>
        </details>
      `;

      const qInput = document.getElementById("srchQuery");
      const acBox = document.getElementById("srchAcList");
      let acTimer = null;

      qInput.addEventListener("input", () => {
        clearTimeout(acTimer);
        const val = qInput.value.trim();
        if (val.length < 2) {
          acBox.classList.add("hidden");
          return;
        }
        acTimer = setTimeout(async () => {
          try {
            const res = await CDSCOApi.autocomplete(val, "all");
            if (!res.suggestions.length) {
              acBox.classList.add("hidden");
              return;
            }
            acBox.innerHTML = res.suggestions
              .slice(0, 8)
              .map(
                (s) => `
                <div class="ac-item" data-val="${esc(s.label)}" data-uid="${esc(s.drug_uid || "")}">
                  <span class="ac-label">${esc(s.label)}</span>
                  <span class="ac-type">${esc(s.detail || s.type)}</span>
                </div>`
              )
              .join("");
            acBox.classList.remove("hidden");
            acBox.querySelectorAll(".ac-item").forEach((el) => {
              el.addEventListener("click", () => {
                acBox.classList.add("hidden");
                qInput.value = el.getAttribute("data-val") || "";
                runSearch(false);
              });
            });
          } catch (_) {
            acBox.classList.add("hidden");
          }
        }, 160);
      });

      document.getElementById("srchBtn").addEventListener("click", () => runSearch(false));
      qInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          acBox.classList.add("hidden");
          runSearch(false);
        }
      });
      ["srchMode", "srchIntendedUse", "srchDrugType", "srchSort", "srchComm", "srchSub", "srchCls"].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener("change", () => runSearch(false));
      });
      const resetBtn = document.getElementById("srchResetBtn");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          lastState = {
            query: "", mode: "auto", committee: "", subdivision: "", manufacturer: "",
            classification: "", date_from: "", date_to: "", intended_use: "all", drug_type: "all", sort: "newest",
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
      lastState.sort = val("srchSort") || "newest";
      lastState.committee = val("srchComm");
      lastState.subdivision = val("srchSub");
      lastState.classification = val("srchCls");
      lastState.manufacturer = val("srchMfr").trim();
      lastState.date_from = val("srchFrom");
      lastState.date_to = val("srchTo");
    }

    async function runSearch(confirmNormalized = false) {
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
        confirm_normalized: confirmNormalized ? "true" : "",
      };

      exportBar.innerHTML = `
        <a class="btn btn-outline btn-xs" href="${esc(CDSCOApi.exportUrl("xlsx", params))}">Export Excel</a>
        <a class="btn btn-outline btn-xs" href="${esc(CDSCOApi.exportUrl("csv", params))}">CSV</a>
      `;

      resultsArea.innerHTML = `<div class="loading-box">${activeTab === "drugs" ? "Consolidating unique drugs & FDCs" : "Searching regulatory records"}</div>`;
      noticeArea.innerHTML = "";
      metaArea.innerHTML = "";

      try {
        if (activeTab === "drugs") {
          const data = await CDSCOApi.searchDrugs({ ...params, limit: 80 });
          if (data.requires_confirmation) {
            renderConfirmationGate(data);
            return;
          }
          renderDrugSearchResults(data);
        } else {
          const data = await CDSCOApi.search({ ...params, limit: 150 });
          if (data.requires_confirmation) {
            renderConfirmationGate(data);
            return;
          }
          renderRecordSearchResults(data);
        }
      } catch (err) {
        resultsArea.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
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

    function renderDrugSearchResults(data) {
      metaArea.innerHTML = `
        <div class="row-wrap" style="justify-content:space-between;align-items:center;">
          <span>${esc(data.summary_headline || "")}</span>
          ${data.total_regulatory_records > 0 ? `<button class="btn-link text-xs" id="switchToIndividualBtn">View ${data.total_regulatory_records.toLocaleString()} individual records &rarr;</button>` : ""}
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

      if (!exact.length && !related.length) {
        resultsArea.innerHTML = `
          <div class="card">
            ${renderExternalSearchBlock(data.external_search, true)}
          </div>`;
        return;
      }

      let html = `<div class="stack">`;

      if (exact.length) {
        const exactTitle =
          data.effective_mode === "strict_fdc"
            ? `Exact combination match (${exact.length} unique · ${data.exact_regulatory_records} records)`
            : data.query
            ? `Matching drugs & combinations (${exact.length})`
            : `Canonical drugs & FDCs (${data.unique_drug_count.toLocaleString()} indexed)`;
        html += `
          <div>
            <div class="field-label" style="margin-bottom:8px;">${esc(exactTitle)}</div>
            <div class="drug-card-grid">
              ${exact.map((c) => DrugMonographView.renderDrugCard(c)).join("")}
            </div>
          </div>`;
      }

      if (related.length) {
        const relTitle =
          data.effective_mode === "strict_fdc"
            ? `Related larger combinations containing all requested ingredients (${related.length} unique · ${data.related_regulatory_records} records)`
            : `Related FDCs & combinations (${related.length} unique · ${data.related_regulatory_records} records)`;
        html += `
          <div style="margin-top:8px;">
            <div class="field-label" style="margin-bottom:8px;">${esc(relTitle)}</div>
            <div class="drug-card-grid">
              ${related.map((c) => DrugMonographView.renderDrugCard(c)).join("")}
            </div>
          </div>`;
      }

      if (data.query && data.external_search) {
        html += renderExternalSearchBlock(data.external_search, false);
      }

      html += `</div>`;
      resultsArea.innerHTML = html;
      DrugMonographView.wireDrugCardActions(resultsArea);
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
              <option value="single" ${azState.drug_type === "single" ? "selected" : ""}>Single salts</option>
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
      resultsArea.innerHTML = `<div class="loading-box">Loading canonical A–Z directory</div>`;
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
        resultsArea.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }

    mountControlsAndRun();
  }

  return { render, renderExternalSearchBlock };
})();
