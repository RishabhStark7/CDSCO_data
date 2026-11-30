/* Main Application Controller — Clean Routing, Minimal Detail Modal & Ask AI */

window.CDSCOApp = (() => {
  const esc = window.CDSCOCharts.esc;
  let currentView = "overview";
  let companiesSubTab = "manufacturers";
  let pollHandle = null;
  let lastBannerMsg = "";

  const CompaniesHubView = {
    async render(container, opts = {}) {
      if (opts && opts.tab) companiesSubTab = opts.tab;
      container.innerHTML = `
        <div class="stack">
          <div>
            <div class="segmented" id="companiesSeg">
              <button class="seg-btn ${companiesSubTab === "manufacturers" ? "active" : ""}" data-ctab="manufacturers">Companies</button>
              <button class="seg-btn ${companiesSubTab === "committees" ? "active" : ""}" data-ctab="committees">Committees</button>
              <button class="seg-btn ${companiesSubTab === "library" ? "active" : ""}" data-ctab="library">PDFs</button>
            </div>
          </div>
          <div id="companiesSubArea"></div>
        </div>
      `;
      const subArea = document.getElementById("companiesSubArea");
      const loadSub = async (tab) => {
        companiesSubTab = tab;
        document.querySelectorAll("#companiesSeg button").forEach((b) =>
          b.classList.toggle("active", b.getAttribute("data-ctab") === tab)
        );
        if (tab === "committees") await CommitteesView.render(subArea);
        else if (tab === "library") await LibraryView.render(subArea);
        else await ManufacturersView.render(subArea);
      };
      document.querySelectorAll("#companiesSeg button").forEach((btn) => {
        btn.addEventListener("click", () => loadSub(btn.getAttribute("data-ctab")));
      });
      await loadSub(companiesSubTab);
    },
  };

  const VIEW_META = {
    overview: ["overview", OverviewView],
    approved: ["approved", ApprovedView],
    search: ["search", SearchView],
    companies: ["companies", CompaniesHubView],
    manufacturers: ["companies", CompaniesHubView],
    committees: ["companies", CompaniesHubView],
    library: ["companies", CompaniesHubView],
    timeline: ["search", TimelineView],
    chatbot: ["overview", ChatbotView],
    updates: ["updates", UpdatesView],
    settings: ["updates", UpdatesView],
  };

  async function navigate(viewName, opts = {}) {
    if (!VIEW_META[viewName]) viewName = "overview";
    currentView = viewName;

    const [activeTabKey, viewMod] = VIEW_META[viewName];

    document.querySelectorAll("#navList .nav-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view") === activeTabKey);
    });

    const container = document.getElementById("viewContainer");
    window.scrollTo({ top: 0, behavior: "instant" });

    try {
      if (viewName === "search") {
        await viewMod.render(
          container,
          opts.query !== undefined ? opts.query : null,
          opts.filters || null,
          opts.tab || null
        );
      } else if (viewName === "approved") {
        await viewMod.render(container, opts);
      } else if (["companies", "manufacturers", "committees", "library"].includes(viewName)) {
        const sub = opts.tab || (viewName === "committees" ? "committees" : viewName === "library" ? "library" : "manufacturers");
        await CompaniesHubView.render(container, { tab: sub });
      } else if (viewName === "timeline") {
        await viewMod.render(container, opts.query || "");
      } else {
        await viewMod.render(container);
      }
    } catch (err) {
      container.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  async function openDecisionModal(decisionId, onUpdated = null) {
    const backdrop = document.getElementById("decisionModalBackdrop");
    const body = document.getElementById("modalBody");
    const titleEl = document.getElementById("modalTitle");
    const subEl = document.getElementById("modalSubtitle");

    backdrop.classList.remove("hidden");
    body.innerHTML = `<div class="loading-box">Loading...</div>`;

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
          <span class="badge ${st.cls}">${esc(st.text)}</span>
          <div class="row-wrap">
            <button class="btn btn-outline btn-xs" id="modalTimelineBtn">Timeline</button>
            ${dec.original_pdf_url ? `<a class="btn btn-primary btn-xs" href="${esc(dec.original_pdf_url)}" target="_blank" rel="noopener noreferrer">CDSCO PDF</a>` : ""}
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
          <div class="detail-kv"><div class="k">Company</div><div class="v">${esc(mfr || "—")}</div></div>
          <div class="detail-kv"><div class="k">Ingredients</div><div class="v">${esc(dec.active_ingredients_text || "—")}</div></div>
          <div class="detail-kv"><div class="k">Strength &amp; Form</div><div class="v">${esc([dec.brand_name, dec.strength, dec.dosage_form, dec.route].filter(Boolean).join(" · ") || "—")}</div></div>
          <div class="detail-kv"><div class="k">Application No.</div><div class="v mono">${esc(dec.application_number || "—")}</div></div>
        </div>

        ${
          dec.historical_references && dec.historical_references.length
            ? `
          <div style="margin-bottom:20px;">
            <div class="field-label">Referenced Meetings</div>
            <div class="stack" style="gap:8px;">
              ${dec.historical_references
                .map(
                  (rf) => `
                <div class="notice-well" style="padding:12px 14px;">
                  <div class="text-xs"><strong>${esc(rf.referenced_committee || "Past Meeting")}</strong>${rf.referenced_meeting_date ? " &middot; " + esc(rf.referenced_meeting_date) : ""}</div>
                  <div class="text-xs muted" style="margin-top:4px;line-height:1.6;">${esc(CDSCOCharts.cleanText(rf.reference_excerpt))}</div>
                </div>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        <details class="soft-fold">
          <summary>Edit Record</summary>
          <div class="grid-2" style="margin-top:14px;">
            <div>
              <label class="field-label">Drug</label>
              <input type="text" id="editDrug" class="input" value="${esc(dec.drug_name || "")}" />
            </div>
            <div>
              <label class="field-label">Company</label>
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
              <label class="field-label">Gazette Action</label>
              <input type="text" id="editFinalAction" class="input" value="${esc(dec.final_regulatory_action || "")}" />
            </div>
            <div>
              <label class="field-label">Note</label>
              <input type="text" id="editReason" class="input" />
            </div>
          </div>
          <div class="row-wrap" style="margin-top:14px;">
            <button class="btn btn-primary btn-sm" id="saveCorrectionBtn">Save</button>
            <span id="editMsg" class="text-xs"></span>
          </div>
        </details>
      `;

      document.getElementById("modalTimelineBtn").addEventListener("click", () => {
        backdrop.classList.add("hidden");
        navigate("timeline", { query: drug });
      });

      document.getElementById("saveCorrectionBtn").addEventListener("click", async () => {
        const msg = document.getElementById("editMsg");
        msg.textContent = "Saving...";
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
          msg.innerHTML = `<span style="color:var(--z-green);font-weight:700;">Saved.</span>`;
          if (onUpdated) onUpdated();
          openDecisionModal(decisionId, onUpdated);
        } catch (err) {
          msg.innerHTML = `<span style="color:var(--z-danger);">${esc(err.message)}</span>`;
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

      const dotClass =
        st.status === "running"
          ? "dot-running"
          : st.status === "offline"
          ? "dot-offline"
          : st.status === "error"
          ? "dot-error"
          : "dot-idle";

      if (dot) dot.className = `dot ${dotClass}`;
      if (text) {
        text.textContent =
          st.status === "running"
            ? "Syncing"
            : st.status === "offline"
            ? "Offline"
            : "Synced";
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
    if (!fab || !drawer) return;

    const drawerHistory = [];

    const fmt = (t) =>
      esc(t)
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*(.+?)\*/g, "<em>$1</em>")
        .replace(/\n/g, "<br/>");

    async function refreshDrawerStatus() {
      try {
        const st = await CDSCOApi.getChatStatus();
        const ready = Boolean(st.available && st.model_installed);
        subEl.textContent = ready ? "Online" : "Search mode";
        dotEl.className = `dot ${ready ? "dot-idle" : "dot-offline"}`;
      } catch (_) {}
    }

    function renderDrawerMsgs() {
      if (!drawerHistory.length) return;
      msgsEl.innerHTML = drawerHistory
        .map((m, idx) => {
          if (m.role === "user") {
            return `<div class="chat-bubble user text-xs" style="padding:10px 12px;">${esc(m.text)}</div>`;
          }
          const d = m.data;
          const st = d.regulatory_status || {};
          const stBadge = st.is_final_verified || st.is_inferred_approved
            ? "badge-green"
            : (st.status_category || "").toLowerCase().includes("prohibition") || (st.status_category || "").toLowerCase().includes("not recommended")
            ? "badge-rose"
            : "badge-amber";

          const cites = (d.citations || [])
            .slice(0, 4)
            .map(
              (c) => `
              <div class="row-wrap" style="justify-content:space-between;background:var(--well-bottom);padding:6px 10px;border-radius:8px;font-size:11px;margin-top:6px;">
                <span><strong>${esc(c.drug_name || "Record")}</strong> (${esc(c.meeting_date || "—")})</span>
                <span class="row-wrap" style="gap:4px;">
                  <button class="btn btn-outline btn-xs" data-dr-dec="${c.decision_id}">Details</button>
                  ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
                </span>
              </div>`
            )
            .join("");

          let extHtml = "";
          if (d.records_found === 0 && d.external_search) {
            extHtml = `
              <div class="row-wrap" style="margin-top:8px;gap:6px;">
                <a class="btn btn-primary btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.google_search.url)}">Google</a>
                <a class="btn btn-green btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.cdsco_search.url)}">CDSCO</a>
              </div>`;
          }
          const confBtn = d.requires_confirmation
            ? `<div style="margin-top:6px;"><button class="btn btn-primary btn-xs" data-dr-conf="${idx}">Confirm: ${esc(d.normalized_interpretation)}</button></div>`
            : "";

          return `
            <div class="chat-bubble bot text-xs" style="padding:10px 12px;">
              <div style="margin-bottom:6px;"><span class="badge ${stBadge}">${esc(st.is_inferred_approved ? "Approved" : (st.status_category || "Status"))}</span></div>
              <div>${fmt(d.answer)}</div>
              ${confBtn}${cites}${extHtml}
            </div>`;
        })
        .join("");

      msgsEl.scrollTop = msgsEl.scrollHeight;
      msgsEl.querySelectorAll("[data-dr-dec]").forEach((b) =>
        b.addEventListener("click", () => openDecisionModal(Number(b.getAttribute("data-dr-dec"))))
      );
      msgsEl.querySelectorAll("[data-dr-conf]").forEach((b) =>
        b.addEventListener("click", () => {
          const it = drawerHistory[Number(b.getAttribute("data-dr-conf"))];
          if (it) askDrawer(it.data.question, true);
        })
      );
    }

    async function askDrawer(qOverride = null, confirmNorm = false) {
      const q = (qOverride || inputEl.value).trim();
      if (!q) return;
      inputEl.value = "";
      drawerHistory.push({ role: "user", text: q });
      renderDrawerMsgs();
      try {
        const res = await CDSCOApi.askChat(q, confirmNorm);
        drawerHistory.push({ role: "bot", data: res });
      } catch (err) {
        drawerHistory.push({
          role: "bot",
          data: { question: q, answer: `Error: ${err.message}`, regulatory_status: { status_category: "Error" }, citations: [], records_found: 0 },
        });
      }
      renderDrawerMsgs();
    }

    fab.addEventListener("click", () => {
      drawer.classList.remove("hidden");
      fab.classList.add("hidden");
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
    document.querySelectorAll("#navList .nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.getAttribute("data-view")));
    });

    const brandBtn = document.getElementById("brandHomeBtn");
    if (brandBtn) brandBtn.addEventListener("click", () => navigate("overview"));

    const syncChip = document.getElementById("headerSyncChip");
    if (syncChip) syncChip.addEventListener("click", () => navigate("updates"));

    const quick = document.getElementById("globalQuickSearch");
    const quickBtn = document.getElementById("globalSearchBtn");
    const globalAc = document.getElementById("globalAcList");
    let globalAcTimer = null;

    const triggerGlobalSearch = () => {
      const val = quick.value.trim();
      globalAc.classList.add("hidden");
      navigate("search", { query: val });
    };

    quick.addEventListener("keydown", (e) => {
      if (e.key === "Enter") triggerGlobalSearch();
    });
    if (quickBtn) quickBtn.addEventListener("click", triggerGlobalSearch);

    quick.addEventListener("input", () => {
      clearTimeout(globalAcTimer);
      const val = quick.value.trim();
      if (val.length < 2) {
        globalAc.classList.add("hidden");
        return;
      }
      globalAcTimer = setTimeout(async () => {
        try {
          const res = await CDSCOApi.autocomplete(val, "all");
          if (!res.suggestions.length) {
            globalAc.classList.add("hidden");
            return;
          }
          globalAc.innerHTML = res.suggestions
            .slice(0, 8)
            .map(
              (s) => `
              <div class="ac-item" data-val="${esc(s.label)}">
                <div><strong>${esc(s.label)}</strong></div>
                <span class="ac-type">${esc(s.type)}</span>
              </div>`
            )
            .join("");
          globalAc.classList.remove("hidden");
          globalAc.querySelectorAll(".ac-item").forEach((el) => {
            el.addEventListener("click", () => {
              quick.value = el.getAttribute("data-val");
              triggerGlobalSearch();
            });
          });
        } catch (_) {
          globalAc.classList.add("hidden");
        }
      }, 180);
    });
    document.addEventListener("click", (e) => {
      if (!globalAc.contains(e.target) && e.target !== quick) globalAc.classList.add("hidden");
    });

    initFloatingChatbot();

    document.getElementById("dismissBannerBtn").addEventListener("click", () => {
      document.getElementById("updateBanner").classList.add("hidden");
    });

    const closeModal = () => document.getElementById("decisionModalBackdrop").classList.add("hidden");
    document.getElementById("closeModalBtn").addEventListener("click", closeModal);
    document.getElementById("decisionModalBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "decisionModalBackdrop") closeModal();
    });

    navigate("overview");
    pollUpdateStatus();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
  return { navigate, openDecisionModal, pollUpdateStatus };
})();
