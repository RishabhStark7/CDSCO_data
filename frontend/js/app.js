/* Application Controller — Unified 16px Line Icons, Quiet Navigation & Detail Modal */

window.CDSCOApp = (() => {
  const esc = window.CDSCOCharts.esc;
  let currentView = "overview";
  let navSeq = 0;
  let pollHandle = null;
  let lastBannerMsg = "";

  const VIEW_META = {
    overview: ["Overview", OverviewView],
    approved: ["Approved drugs", ApprovedView],
    restrictions: ["Bans and restrictions", RestrictionsView],
    search: ["Drug search", SearchView],
    drug_monograph: ["Regulatory drug monograph", DrugMonographView],
    timeline: ["Drug timeline", TimelineView],
    manufacturers: ["Manufacturers", ManufacturersView],
    committees: ["Committees", CommitteesView],
    library: ["Document library", LibraryView],
    chatbot: ["AI assistant", ChatbotView],
    data_quality: ["Data quality & coverage", DataQualityView],
    updates: ["Sync & settings", UpdatesView],
    settings: ["Sync & settings", UpdatesView],
  };

  let drawerDrugContext = null; // { drugId, drugName }
  let activeMonographCtx = null; // { drugId, drugName, exportParams }
  let activeSearchExportParams = {};
  let openDrawerScopedFn = null;

  function updateContextualExportMenu() {
    const dd = document.getElementById("topbarExportDropdown");
    const btn = document.getElementById("topbarExportBtn");
    if (!dd || !btn) return;

    let items = [];
    if (currentView === "drug_monograph" && activeMonographCtx && activeMonographCtx.drugId) {
      const uid = activeMonographCtx.drugId;
      const ep = activeMonographCtx.exportParams || {};
      items = [
        { label: "Monograph Excel (9 sheets)", href: CDSCOApi.exportDrugUrl(uid, "xlsx", ep) },
        { label: "Monograph CSV", href: CDSCOApi.exportDrugUrl(uid, "csv", ep) },
        { label: "Printable HTML monograph", href: CDSCOApi.exportDrugUrl(uid, "html", ep), blank: true },
      ];
    } else if (currentView === "search") {
      items = [
        { label: "Export search results (Excel)", href: CDSCOApi.exportUrl("xlsx", activeSearchExportParams) },
        { label: "Export search results (CSV)", href: CDSCOApi.exportUrl("csv", activeSearchExportParams) },
      ];
    } else {
      items = [
        { label: "Export archive (Excel)", href: CDSCOApi.exportUrl("xlsx", {}) },
        { label: "Export archive (CSV)", href: CDSCOApi.exportUrl("csv", {}) },
      ];
    }

    dd.innerHTML = items
      .map(
        (it) => `<a href="${esc(it.href)}" role="menuitem"${it.blank ? ' target="_blank" rel="noopener noreferrer"' : ""}>${esc(it.label)}</a>`
      )
      .join("");
  }

  function setActiveMonographContext(ctx) {
    activeMonographCtx = ctx || null;
    drawerDrugContext = ctx ? { drugId: String(ctx.drugId), drugName: ctx.drugName || String(ctx.drugId) } : null;
    updateContextualExportMenu();
    // Sync assistant drawer context badge if open
    const scopeBar = document.getElementById("chatDrugScopeBar");
    if (scopeBar && drawerDrugContext) {
      scopeBar.innerHTML = `<div class="row-wrap" style="justify-content:space-between;align-items:center;"><span class="text-xs"><strong>Scoped to:</strong> ${esc(drawerDrugContext.drugName)}</span><button class="btn-link text-xs" id="clearDrawerScopeBtn">All drugs</button></div>`;
      scopeBar.classList.remove("hidden");
      const clr = document.getElementById("clearDrawerScopeBtn");
      if (clr) clr.addEventListener("click", () => { drawerDrugContext = null; scopeBar.classList.add("hidden"); });
    }
  }

  function setSearchExportParams(params) {
    activeSearchExportParams = params || {};
    updateContextualExportMenu();
  }

  function hydrateIcons() {
    document.querySelectorAll("#navList .nav-row[data-icon]").forEach((row) => {
      const slot = row.querySelector(".nav-icon-slot");
      if (slot) slot.innerHTML = CDSCOIcons.icon(row.getAttribute("data-icon"));
    });
    const setIcon = (id, name) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = CDSCOIcons.icon(name);
    };
    setIcon("mobileMenuBtn", "menu");
    setIcon("globalSearchIcon", "search");
    setIcon("closeModalBtn", "x");
    setIcon("evModalCloseBtn", "x");
    setIcon("chatFabIcon", "message");
    setIcon("chatDrawerExpand", "maximize");
    setIcon("chatDrawerClose", "x");
  }

  async function navigate(viewName, opts = {}) {
    const myNavSeq = ++navSeq;
    if (!VIEW_META[viewName]) viewName = "overview";
    currentView = viewName;

    if (viewName !== "drug_monograph" && window.location.pathname.startsWith("/drugs/") && !opts.skipHistory) {
      window.history.pushState({ view: viewName }, "", "/");
    }

    const [title, viewMod] = VIEW_META[viewName];
    const titleEl = document.getElementById("pageTitle");
    if (titleEl) titleEl.textContent = title;

    // Avoid two competing search bars on the Drug Search page (Section 8)
    const globalSearchBar = document.getElementById("globalSearchBar");
    if (globalSearchBar) {
      globalSearchBar.classList.toggle("hidden", viewName === "search");
    }

    // Clear drug monograph assistant scope when leaving monograph view
    if (viewName !== "drug_monograph") {
      activeMonographCtx = null;
      drawerDrugContext = null;
      const scopeBar = document.getElementById("chatDrugScopeBar");
      if (scopeBar) scopeBar.classList.add("hidden");
    }
    updateContextualExportMenu();

    const activeKey = viewName === "settings" ? "updates" : viewName === "drug_monograph" ? "search" : viewName;
    document.querySelectorAll("#navList .nav-row").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view") === activeKey);
    });
    document.getElementById("sidebar").classList.remove("open");

    const rootContainer = document.getElementById("viewContainer");
    const container = document.createElement("div");
    container.setAttribute("data-nav-seq", String(myNavSeq));
    if (rootContainer) rootContainer.replaceChildren(container);
    window.scrollTo({ top: 0, behavior: "instant" });

    try {
      if (viewName === "search") {
        await viewMod.render(container, opts || {});
      } else if (viewName === "drug_monograph") {
        await viewMod.render(container, opts || {});
      } else if (viewName === "approved" || viewName === "restrictions") {
        await viewMod.render(container, opts);
      } else if (viewName === "timeline") {
        await viewMod.render(container, opts.query || "");
      } else {
        await viewMod.render(container);
      }
    } catch (err) {
      if (myNavSeq === navSeq) {
        container.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    }
  }

  async function openDrugMonograph(drugId, opts = {}) {
    if (!drugId) return;
    const cleanId = encodeURIComponent(String(drugId));
    const targetUrl = `/drugs/${cleanId}`;
    if (!opts.skipHistory && window.location.pathname !== targetUrl) {
      window.history.pushState({ view: "drug_monograph", drugId: String(drugId) }, "", targetUrl);
    }
    await navigate("drug_monograph", {
      drugId: String(drugId),
      tab: opts.tab || "overview",
      resetTab: !opts.tab,
      skipHistory: true,
    });
  }

  function openDrugAssistant(drugId, drugName = "") {
    drawerDrugContext = drugId ? { drugId: String(drugId), drugName: drugName || String(drugId) } : null;
    if (openDrawerScopedFn) openDrawerScopedFn();
  }

  function syncModalScrollLock() {
    const decOpen = !document.getElementById("decisionModalBackdrop")?.classList.contains("hidden");
    const evOpen = !document.getElementById("evidenceModalBackdrop")?.classList.contains("hidden");
    const locked = decOpen || evOpen;
    document.documentElement.classList.toggle("modal-scroll-locked", locked);
    document.body.classList.toggle("modal-scroll-locked", locked);
  }

  async function openDecisionModal(decisionId, onUpdated = null) {
    const backdrop = document.getElementById("decisionModalBackdrop");
    const body = document.getElementById("modalBody");
    const titleEl = document.getElementById("modalTitle");
    const subEl = document.getElementById("modalSubtitle");

    backdrop.classList.remove("hidden");
    syncModalScrollLock();
    body.scrollTop = 0;
    body.innerHTML = `<div class="loading-box">Loading record</div>`;

    try {
      const [dec, opts] = await Promise.all([
        CDSCOApi.getDecision(decisionId),
        CDSCOApi.getFilterOptions(),
      ]);

      const st = OverviewView.shortStatusLabel(dec);
      const { drug, mfr } = OverviewView.displayDrugAndMfr(dec);
      titleEl.textContent = drug;
      subEl.textContent = [
        dec.committee_name,
        dec.meeting_date || "",
        st.basis,
      ].filter(Boolean).join(" · ");

      body.innerHTML = `
        <div class="row-wrap" style="justify-content:space-between;margin-bottom:20px;">
          <div class="row-wrap" style="gap:6px;align-items:center;">
            <span class="status-tag ${st.cls}">${esc(st.text)}</span>
            ${window.DrugMonographView ? window.DrugMonographView.intendedUseBadge(dec.intended_use_category, dec.target_species) : ""}
          </div>
          <div class="row-wrap">
            ${dec.canonical_drug_uid ? `<button class="btn btn-primary btn-xs" id="modalMonographBtn">Drug monograph</button>` : ""}
            <button class="btn btn-outline btn-xs" id="modalTimelineBtn">Timeline</button>
            ${dec.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(dec.original_pdf_url)}" target="_blank" rel="noopener noreferrer">CDSCO PDF</a>` : ""}
            ${dec.document_id ? `<a class="btn btn-outline btn-xs" href="/api/documents/${dec.document_id}/pdf" target="_blank">Local PDF</a>` : ""}
          </div>
        </div>

        <div style="margin-bottom:20px;">
          <div class="field-label">Recommendation</div>
          <div class="rec-box">${CDSCOCharts.formatRegulatoryHtml(dec.exact_recommendation)}</div>
        </div>

        ${
          dec.conditions
            ? `<div style="margin-bottom:20px;"><div class="field-label">Conditions</div><div class="rec-box">${CDSCOCharts.formatRegulatoryHtml(dec.conditions)}</div></div>`
            : ""
        }

        <div class="detail-grid">
          <div class="detail-kv"><div class="k">Manufacturer</div><div class="v">${esc(mfr || "—")}</div></div>
          <div class="detail-kv"><div class="k">Ingredients</div><div class="v">${esc(dec.active_ingredients_text || "—")}</div></div>
          <div class="detail-kv"><div class="k">Strength and form</div><div class="v">${esc([dec.brand_name, dec.strength, dec.dosage_form, dec.route].filter(Boolean).join(" · ") || "—")}</div></div>
          <div class="detail-kv"><div class="k">Application number</div><div class="v mono">${esc(dec.application_number || "—")}</div></div>
          <div class="detail-kv"><div class="k">Intended use</div><div class="v">${esc(dec.intended_use_category || "UNSPECIFIED")}${dec.target_species ? ` (${esc(dec.target_species)})` : ""}</div></div>
          <div class="detail-kv"><div class="k">Intended-use evidence</div><div class="v text-xs">${esc(dec.intended_use_evidence || "—")}</div></div>
        </div>

        ${
          dec.historical_references && dec.historical_references.length
            ? `
          <div style="margin-bottom:20px;">
            <div class="field-label">Referenced meetings</div>
            <div class="stack-sm">
              ${dec.historical_references
                .map(
                  (rf) => `
                <div class="notice-well" style="padding:12px 16px;">
                  <div class="text-xs"><span style="font-weight:500;">${esc(rf.referenced_committee || "Past meeting")}</span>${rf.referenced_meeting_date ? " &middot; <span class='mono'>" + esc(rf.referenced_meeting_date) + "</span>" : ""}</div>
                  <div class="text-xs secondary" style="margin-top:4px;line-height:18px;">${esc(CDSCOCharts.cleanText(rf.reference_excerpt))}</div>
                </div>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        <details class="soft-fold">
          <summary>Edit record</summary>
          <div class="grid-2" style="margin-top:16px;">
            <div>
              <label class="field-label">Drug</label>
              <input type="text" id="editDrug" class="input" value="${esc(dec.drug_name || "")}" />
            </div>
            <div>
              <label class="field-label">Manufacturer</label>
              <input type="text" id="editMfr" class="input" value="${esc(dec.manufacturer_name || "")}" />
            </div>
            <div>
              <label class="field-label">Outcome</label>
              <select id="editClass" class="select">
                ${opts.classifications.map((c) => `<option value="${esc(c)}" ${dec.decision_classification === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">Verification</label>
              <input type="text" id="editVerifStatus" class="input" value="${esc(dec.verified_regulatory_status || "")}" />
            </div>
            <div>
              <label class="field-label">Gazette action</label>
              <input type="text" id="editFinalAction" class="input" value="${esc(dec.final_regulatory_action || "")}" />
            </div>
            <div>
              <label class="field-label">Note</label>
              <input type="text" id="editReason" class="input" />
            </div>
          </div>
          <div class="row-wrap" style="margin-top:16px;">
            <button class="btn btn-primary btn-sm" id="saveCorrectionBtn">Save</button>
            <span id="editMsg" class="text-xs"></span>
          </div>
        </details>
      `;

      const monoBtn = document.getElementById("modalMonographBtn");
      if (monoBtn && dec.canonical_drug_uid) {
        monoBtn.addEventListener("click", () => {
          backdrop.classList.add("hidden");
          syncModalScrollLock();
          openDrugMonograph(dec.canonical_drug_uid);
        });
      }

      document.getElementById("modalTimelineBtn").addEventListener("click", () => {
        backdrop.classList.add("hidden");
        syncModalScrollLock();
        navigate("timeline", { query: drug });
      });

      document.getElementById("saveCorrectionBtn").addEventListener("click", async () => {
        const msg = document.getElementById("editMsg");
        msg.textContent = "Saving";
        try {
          await CDSCOApi.correctDecision(decisionId, {
            updates: {
              drug_name: document.getElementById("editDrug").value.trim(),
              manufacturer_name: document.getElementById("editMfr").value.trim() || null,
              decision_classification: document.getElementById("editClass").value,
              verified_regulatory_status: document.getElementById("editVerifStatus").value.trim(),
              final_regulatory_action: document.getElementById("editFinalAction").value.trim() || null,
            },
            reason: document.getElementById("editReason").value.trim(),
          });
          msg.innerHTML = `<span style="color:var(--sem-positive);">Saved</span>`;
          if (onUpdated) onUpdated();
          openDecisionModal(decisionId, onUpdated);
        } catch (err) {
          msg.innerHTML = `<span style="color:var(--sem-negative);">${esc(err.message)}</span>`;
        }
      });
    } catch (err) {
      body.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  async function pollUpdateStatus() {
    try {
      const st = await CDSCOApi.getUpdateStatus();
      const dot = document.getElementById("headerSyncDot");
      const text = document.getElementById("headerSyncText");
      const banner = document.getElementById("updateBanner");
      const bannerText = document.getElementById("updateBannerText");

      const stateCls =
        st.status === "running"
          ? "running"
          : st.status === "offline"
          ? "offline"
          : st.status === "error"
          ? "error"
          : "";

      if (dot) dot.className = `status-dot ${stateCls}`.trim();
      if (text) {
        text.textContent =
          st.status === "running"
            ? "Syncing archive"
            : st.status === "offline"
            ? "Offline mode"
            : "Archive ready";
      }

      if (st.status === "running" && st.message) {
        if (bannerText) bannerText.textContent = st.message;
        if (banner) banner.classList.remove("hidden");
        if (currentView === "updates" && UpdatesView.updateLiveBar) {
          UpdatesView.updateLiveBar(st);
        }
      } else if (st.status === "completed" && st.completed_at && lastBannerMsg !== st.completed_at) {
        lastBannerMsg = st.completed_at;
        if (banner) banner.classList.add("hidden");
        if (currentView === "updates") UpdatesView.render(document.getElementById("viewContainer"));
      }

      clearTimeout(pollHandle);
      pollHandle = setTimeout(pollUpdateStatus, st.status === "running" ? 5000 : 30000);
    } catch (_) {
      clearTimeout(pollHandle);
      pollHandle = setTimeout(pollUpdateStatus, 15000);
    }
  }

  function initFloatingChatbot() {
    const fab = document.getElementById("chatFab");
    const drawer = document.getElementById("chatDrawer");
    const closeBtn = document.getElementById("chatDrawerClose");
    const expandBtn = document.getElementById("chatDrawerExpand");
    const inputEl = document.getElementById("chatDrawerInput");
    const sendBtn = document.getElementById("chatDrawerSend");
    const msgsEl = document.getElementById("chatDrawerMessages");
    const subEl = document.getElementById("chatDrawerStatus");
    const dotEl = document.getElementById("chatFabDot");
    const drDotEl = document.getElementById("chatDrawerDot");
    if (!fab || !drawer) return;

    const drawerHistory = [];

    const fmt = (t) =>
      esc(t)
        .replace(/\*\*(.+?)\*\*/g, "<span style='font-weight:500;color:var(--text-primary);'>$1</span>")
        .replace(/\n/g, "<br/>");

    async function refreshDrawerStatus() {
      try {
        const st = await CDSCOApi.getChatStatus();
        const ready = Boolean(st.available && st.model_installed);
        subEl.textContent = ready ? "Local model online" : "Search mode";
        const cls = ready ? "status-dot" : "status-dot offline";
        if (dotEl) dotEl.className = cls;
        if (drDotEl) drDotEl.className = cls;
      } catch (_) {}
    }

    function renderDrawerMsgs() {
      if (!drawerHistory.length) return;
      msgsEl.innerHTML = drawerHistory
        .map((m, idx) => {
          if (m.role === "user") {
            return `<div class="chat-bubble user">${esc(m.text)}</div>`;
          }
          if (m.role === "loading") {
            return `
              <div class="chat-bubble bot">
                <div class="text-xs muted" style="margin-bottom:8px;">${esc(m.text || "Checking CDSCO archive...")}</div>
                <button class="btn btn-outline btn-xs" data-dr-skip-ai="${idx}">Show instant local answer</button>
              </div>`;
          }
          const d = m.data;
          const st = d.regulatory_status || {};
          const stCls = (st.status_category || "").toLowerCase().includes("banned") || (st.status_category || "").toLowerCase().includes("prohibition") || (st.status_category || "").toLowerCase().includes("not recommended")
            ? "negative"
            : st.is_final_verified || st.is_inferred_approved
            ? "positive"
            : "warn";

          const allCites = d.citations || [];
          const renderCiteRow = (c) => `
              <div class="row-wrap" style="justify-content:space-between;background:var(--bg-card);padding:6px 10px;border-radius:6px;border:1px solid var(--hairline);font-size:12px;margin-top:6px;">
                <span style="min-width:0;flex:1;"><span style="font-weight:500;">${esc(c.drug_name || "Record")}</span> <span class="mono muted">${esc(c.meeting_date || "—")}</span></span>
                <span class="row-wrap" style="gap:4px;">
                  <button class="btn btn-outline btn-xs" data-dr-dec="${c.decision_id}">Details</button>
                  ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
                </span>
              </div>`;
          const headCites = allCites.slice(0, 4).map(renderCiteRow).join("");
          const extraCites = allCites.length > 4
            ? `<details style="margin-top:6px;"><summary class="text-xs muted" style="cursor:pointer;">Show ${allCites.length - 4} more sources</summary>${allCites.slice(4).map(renderCiteRow).join("")}</details>`
            : "";
          const searchQ = (d.search_query || d.question || "").trim();
          const searchFallbackHtml = searchQ
            ? `<div class="row-wrap" style="margin-top:8px;gap:8px;">
                <button class="btn btn-outline btn-xs" data-dr-search="${esc(searchQ)}">${
                  d.records_found > 0
                    ? `View all ${d.records_found.toLocaleString()} in Search`
                    : "Search local archive"
                }</button>
              </div>`
            : "";
          const cites = headCites + extraCites;

          let extHtml = "";
          if (d.records_found === 0 && d.external_search) {
            extHtml = `
              <div class="row-wrap" style="margin-top:8px;gap:8px;">
                <button class="btn btn-primary btn-xs" data-dr-search="${esc(searchQ)}">Search archive</button>
                <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.google_search.url)}">Google</a>
                <a class="btn btn-outline btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.cdsco_search.url)}">CDSCO</a>
              </div>`;
          }
          const confBtn = d.requires_confirmation
            ? `<div style="margin-top:8px;"><button class="btn btn-primary btn-xs" data-dr-conf="${idx}">Confirm: ${esc(d.normalized_interpretation)}</button></div>`
            : "";

          return `
            <div class="chat-bubble bot">
              <div style="margin-bottom:6px;"><span class="status-tag ${stCls}">${esc(st.is_inferred_approved ? "Approved" : (st.status_category || "Status"))}</span></div>
              <div class="secondary">${fmt(d.answer)}</div>
              ${confBtn}${cites}${d.records_found > 0 ? searchFallbackHtml : extHtml}
            </div>`;
        })
        .join("");

      msgsEl.scrollTop = msgsEl.scrollHeight;
      msgsEl.querySelectorAll("[data-dr-dec]").forEach((b) =>
        b.addEventListener("click", () => openDecisionModal(Number(b.getAttribute("data-dr-dec"))))
      );
      msgsEl.querySelectorAll("[data-dr-search]").forEach((b) =>
        b.addEventListener("click", () => {
          const sq = b.getAttribute("data-dr-search") || "";
          drawer.classList.add("hidden");
          fab.classList.remove("hidden");
          navigate("search", { query: sq });
        })
      );
      msgsEl.querySelectorAll("[data-dr-conf]").forEach((b) =>
        b.addEventListener("click", () => {
          const it = drawerHistory[Number(b.getAttribute("data-dr-conf"))];
          if (it) askDrawer(it.data.question, true);
        })
      );
      msgsEl.querySelectorAll("[data-dr-skip-ai]").forEach((b) =>
        b.addEventListener("click", () => {
          const it = drawerHistory[Number(b.getAttribute("data-dr-skip-ai"))];
          if (it && it.skipFn) it.skipFn();
        })
      );
    }

    async function askDrawer(qOverride = null, confirmNorm = false) {
      const q = (qOverride || inputEl.value).trim();
      if (!q) return;
      inputEl.value = "";
      drawerHistory.push({ role: "user", text: q });
      const controller = new AbortController();
      let settled = false;
      const fallbackToLocal = async () => {
        if (settled) return;
        settled = true;
        controller.abort();
        try {
          const fastRes = await CDSCOApi.askChat(
            q,
            confirmNorm,
            false,
            null,
            drawerDrugContext ? { drug_id: drawerDrugContext.drugId } : {}
          );
          drawerHistory[loadingIdx] = { role: "bot", data: fastRes };
        } catch (err2) {
          drawerHistory[loadingIdx] = {
            role: "bot",
            data: { question: q, search_query: q, answer: `Error: ${err2.message}`, regulatory_status: { status_category: "Error" }, citations: [], records_found: 0 },
          };
        }
        renderDrawerMsgs();
      };
      const loadingIdx = drawerHistory.push({
        role: "loading",
        text: "Checking CDSCO archive...",
        skipFn: fallbackToLocal,
      }) - 1;
      renderDrawerMsgs();

      const timer = setTimeout(fallbackToLocal, 24000);
      try {
        const res = await CDSCOApi.askChat(
          q,
          confirmNorm,
          true,
          controller.signal,
          drawerDrugContext ? { drug_id: drawerDrugContext.drugId } : {}
        );
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          drawerHistory[loadingIdx] = { role: "bot", data: res };
          renderDrawerMsgs();
        }
      } catch (_) {
        clearTimeout(timer);
        if (!settled) {
          await fallbackToLocal();
        }
      }
    }

    const scopeBar = document.getElementById("chatDrugScopeBar");
    const chipsBox = document.getElementById("chatDrawerChips");
    const DEFAULT_CHIPS_HTML = chipsBox ? chipsBox.innerHTML : "";

    function syncDrawerScopeUi() {
      if (!scopeBar) return;
      if (drawerDrugContext) {
        scopeBar.classList.remove("hidden");
        scopeBar.innerHTML = `
          <div class="row-wrap" style="justify-content:space-between;align-items:center;gap:6px;">
            <span class="text-xs"><strong>Drug context:</strong> ${esc(drawerDrugContext.drugName)}</span>
            <button class="btn btn-outline btn-xs" id="clearDrawerScopeBtn">Clear</button>
          </div>`;
        const clr = document.getElementById("clearDrawerScopeBtn");
        if (clr) {
          clr.addEventListener("click", () => {
            drawerDrugContext = null;
            syncDrawerScopeUi();
          });
        }
        if (chipsBox) {
          chipsBox.innerHTML = [
            "Is this approved for human or veterinary use?",
            "What strengths and indications are approved?",
            "Why was a manufacturer proposal not recommended?",
            "What changed since 2020?",
          ]
            .map((q) => `<button class="tab-chip" data-q="${esc(q)}">${esc(q)}</button>`)
            .join("");
          chipsBox.querySelectorAll("button").forEach((btn) =>
            btn.addEventListener("click", () => askDrawer(btn.getAttribute("data-q")))
          );
        }
      } else {
        scopeBar.classList.add("hidden");
        scopeBar.innerHTML = "";
        if (chipsBox) {
          chipsBox.innerHTML = DEFAULT_CHIPS_HTML;
          chipsBox.querySelectorAll("button").forEach((btn) =>
            btn.addEventListener("click", () => askDrawer(btn.getAttribute("data-q")))
          );
        }
      }
    }

    openDrawerScopedFn = () => {
      drawer.classList.remove("hidden");
      fab.classList.add("hidden");
      syncDrawerScopeUi();
      refreshDrawerStatus();
      inputEl.focus();
    };

    fab.addEventListener("click", () => {
      drawer.classList.remove("hidden");
      fab.classList.add("hidden");
      syncDrawerScopeUi();
      refreshDrawerStatus();
      inputEl.focus();
    });
    closeBtn.addEventListener("click", () => {
      drawer.classList.add("hidden");
      fab.classList.remove("hidden");
    });
    expandBtn.addEventListener("click", () => {
      drawer.classList.add("hidden");
      fab.classList.remove("hidden");
      navigate("chatbot");
    });
    sendBtn.addEventListener("click", () => askDrawer());
    inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") askDrawer(); });
    document.querySelectorAll("#chatDrawerChips button").forEach((btn) =>
      btn.addEventListener("click", () => askDrawer(btn.getAttribute("data-q")))
    );

    refreshDrawerStatus();
  }

  function init() {
    hydrateIcons();

    document.querySelectorAll("#navList .nav-row").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.getAttribute("data-view")));
    });

    const brandBtn = document.getElementById("brandHomeBtn");
    if (brandBtn) brandBtn.addEventListener("click", () => navigate("overview"));

    const mobBtn = document.getElementById("mobileMenuBtn");
    if (mobBtn) mobBtn.addEventListener("click", () => document.getElementById("sidebar").classList.toggle("open"));

    const syncChip = document.getElementById("headerSyncChip");
    if (syncChip) syncChip.addEventListener("click", () => navigate("updates"));

    const quick = document.getElementById("globalQuickSearch");
    const globalAc = document.getElementById("globalAcList");
    let globalAcTimer = null;
    let globalAcItems = [];
    let globalAcIdx = -1;

    const closeGlobalAc = () => {
      globalAc.classList.add("hidden");
      globalAcItems = [];
      globalAcIdx = -1;
    };

    const highlightGlobalAc = (idx) => {
      globalAcIdx = idx;
      globalAc.querySelectorAll(".ac-item").forEach((el, i) => {
        el.classList.toggle("active", i === globalAcIdx);
      });
    };

    const triggerGlobalSearch = () => {
      const val = quick.value.trim();
      closeGlobalAc();
      navigate("search", { query: val, tab: "drugs" });
    };

    const selectGlobalAcItem = (item) => {
      closeGlobalAc();
      if (!item) return;
      if (item.drug_uid) {
        quick.value = item.label || "";
        openDrugMonograph(item.drug_uid);
        return;
      }
      quick.value = item.label || "";
      navigate("search", {
        query: item.label || "",
        mode: item.type === "manufacturer" ? "manufacturer" : "auto",
        tab: "drugs",
      });
    };

    quick.addEventListener("keydown", (e) => {
      const isOpen = !globalAc.classList.contains("hidden") && globalAcItems.length > 0;
      if (e.key === "ArrowDown" && isOpen) {
        e.preventDefault();
        highlightGlobalAc((globalAcIdx + 1) % globalAcItems.length);
      } else if (e.key === "ArrowUp" && isOpen) {
        e.preventDefault();
        highlightGlobalAc((globalAcIdx - 1 + globalAcItems.length) % globalAcItems.length);
      } else if (e.key === "Escape") {
        closeGlobalAc();
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (isOpen && globalAcIdx >= 0 && globalAcItems[globalAcIdx]) {
          selectGlobalAcItem(globalAcItems[globalAcIdx]);
        } else {
          triggerGlobalSearch();
        }
      }
    });

    // Keyboard shortcut `/` focuses global search (standard app craft)
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
        e.preventDefault();
        quick.focus();
      }
      if (e.key === "Escape") {
        document.getElementById("decisionModalBackdrop").classList.add("hidden");
        syncModalScrollLock();
        closeGlobalAc();
      }
    });

    quick.addEventListener("input", () => {
      clearTimeout(globalAcTimer);
      const val = quick.value.trim();
      if (val.length < 2) {
        closeGlobalAc();
        return;
      }
      globalAcTimer = setTimeout(async () => {
        try {
          const res = await CDSCOApi.autocomplete(val, "all");
          globalAcItems = (res.suggestions || []).slice(0, 10);
          globalAcIdx = -1;
          if (!globalAcItems.length) {
            closeGlobalAc();
            return;
          }
          globalAc.innerHTML = globalAcItems
            .map(
              (s, i) => `
              <div class="ac-item ${s.is_secondary ? "ac-secondary" : ""}" data-gac-idx="${i}" title="${esc(s.label)}">
                <span class="ac-label">${s.is_secondary ? "&#8627; " : ""}${esc(s.label)}</span>
                <span class="ac-type">${esc(s.detail || s.type)}</span>
              </div>`
            )
            .join("");
          globalAc.classList.remove("hidden");
          globalAc.querySelectorAll(".ac-item").forEach((el) => {
            el.addEventListener("mousedown", (e) => {
              e.preventDefault();
              selectGlobalAcItem(globalAcItems[Number(el.getAttribute("data-gac-idx"))]);
            });
          });
        } catch (_) {
          closeGlobalAc();
        }
      }, 160);
    });
    document.addEventListener("click", (e) => {
      if (!globalAc.contains(e.target) && e.target !== quick) closeGlobalAc();
    });

    initFloatingChatbot();
    if (window.EvidenceModal) window.EvidenceModal.init();

    // Wire contextual Topbar Export dropdown
    const expBtn = document.getElementById("topbarExportBtn");
    const expDd = document.getElementById("topbarExportDropdown");
    if (expBtn && expDd) {
      expBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        updateContextualExportMenu();
        const isHidden = expDd.classList.toggle("hidden");
        expBtn.setAttribute("aria-expanded", String(!isHidden));
      });
      document.addEventListener("click", (e) => {
        if (!expDd.contains(e.target) && e.target !== expBtn) {
          expDd.classList.add("hidden");
          expBtn.setAttribute("aria-expanded", "false");
        }
      });
    }

    document.getElementById("dismissBannerBtn").addEventListener("click", () => {
      document.getElementById("updateBanner").classList.add("hidden");
    });

    const closeModal = () => {
      document.getElementById("decisionModalBackdrop").classList.add("hidden");
      syncModalScrollLock();
    };
    document.getElementById("closeModalBtn").addEventListener("click", closeModal);
    document.getElementById("decisionModalBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "decisionModalBackdrop") closeModal();
    });

    // Automatically keep background scroll locked whenever any popup modal is visible
    ["decisionModalBackdrop", "evidenceModalBackdrop"].forEach((id) => {
      const el = document.getElementById(id);
      if (el && typeof MutationObserver === "function") {
        new MutationObserver(syncModalScrollLock).observe(el, {
          attributes: true,
          attributeFilter: ["class"],
        });
      }
    });
    syncModalScrollLock();

    window.addEventListener("popstate", () => {
      const m = window.location.pathname.match(/^\/drugs\/([^/]+)$/);
      if (m) {
        openDrugMonograph(decodeURIComponent(m[1]), { skipHistory: true });
      } else {
        navigate("overview", { skipHistory: true });
      }
    });

    const initialDrugMatch = window.location.pathname.match(/^\/drugs\/([^/]+)$/);
    if (initialDrugMatch) {
      openDrugMonograph(decodeURIComponent(initialDrugMatch[1]), { skipHistory: true });
    } else {
      navigate("overview", { skipHistory: true });
    }
    // On every page load/refresh, check for newly published CDSCO PDFs & URLs if >= 15 min since last check
    CDSCOApi.checkUpdatesIfStale(15).catch(() => {}).finally(() => pollUpdateStatus());
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
  return {
    navigate,
    openDrugMonograph,
    openDrugAssistant,
    openDecisionModal,
    pollUpdateStatus,
    setActiveMonographContext,
    setSearchExportParams,
    syncModalScrollLock,
  };
})();
