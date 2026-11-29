/* Main Application Controller: Routing, Decision Detail + Manual Correction Modal, and Live Update Polling */

window.CDSCOApp = (() => {
  const esc = window.CDSCOCharts.esc;
  let currentView = "overview";
  let pollHandle = null;
  let lastBannerMsg = "";

  const VIEW_META = {
    overview: ["Overview", "Regulatory KPIs, dataset provenance, and committee analytics", OverviewView],
    search: ["Drug & FDC Search", "Ingredient-normalized single-salt and strict FDC search engine", SearchView],
    manufacturers: ["Manufacturer Search", "Applicant and pharmaceutical company regulatory histories", ManufacturersView],
    committees: ["Committee Explorer", "Dynamic CDSCO committee hierarchy, SEC subdivisions, and historical coverage", CommitteesView],
    timeline: ["Regulatory Timeline", "Chronological histories distinguishing current decisions from historical references", TimelineView],
    chatbot: ["AI Regulatory Chatbot", "Deterministic RAG assistant powered by local Ollama with approval safeguards", ChatbotView],
    library: ["Document Library", "Indexed CDSCO PDFs, direct source links, and official URL submission", LibraryView],
    updates: ["Update Centre", "Automatic startup sync, GitHub Releases verification, and Data Quality Review Queue", UpdatesView],
    settings: ["Settings", "Local Ollama configuration, update preferences, exports, and diagnostics", SettingsView],
  };

  async function navigate(viewName, opts = {}) {
    if (!VIEW_META[viewName]) viewName = "overview";
    currentView = viewName;

    const [title, subtitle, viewMod] = VIEW_META[viewName];
    document.getElementById("pageTitle").textContent = title;
    document.getElementById("pageSubtitle").textContent = subtitle;

    document.querySelectorAll("#navList .nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-view") === viewName);
    });
    document.getElementById("sidebar").classList.remove("open");

    const container = document.getElementById("viewContainer");
    try {
      if (viewName === "search") {
        await viewMod.render(container, opts.query !== undefined ? opts.query : null, opts.filters || null);
      } else {
        await viewMod.render(container);
      }
    } catch (err) {
      container.innerHTML = `<div class="alert alert-danger">Failed loading view: ${esc(err.message)}</div>`;
    }
  }

  async function openDecisionModal(decisionId, onUpdated = null) {
    const backdrop = document.getElementById("decisionModalBackdrop");
    const body = document.getElementById("modalBody");
    const titleEl = document.getElementById("modalTitle");
    const subEl = document.getElementById("modalSubtitle");

    backdrop.classList.remove("hidden");
    body.innerHTML = `<div class="loading-box">Loading decision record...</div>`;

    try {
      const [dec, opts] = await Promise.all([
        CDSCOApi.getDecision(decisionId),
        CDSCOApi.getFilterOptions(),
      ]);

      titleEl.textContent = dec.drug_name || "Regulatory Decision Detail";
      subEl.textContent = `${dec.stable_uid} • ${dec.committee_name}${dec.subdivision_name ? " (" + dec.subdivision_name + ")" : ""} • ${dec.meeting_date || "Date N/A"}`;

      body.innerHTML = `
        <div class="alert ${dec.final_regulatory_action ? "alert-teal" : "alert-warn"} text-sm">
          <div><strong>Committee Classification:</strong> ${esc(dec.decision_classification)}</div>
          <div><strong>Verified Regulatory Status:</strong> ${esc(dec.verified_regulatory_status)}</div>
          ${dec.final_regulatory_action ? `<div><strong>Final Regulatory Action:</strong> ${esc(dec.final_regulatory_action)}</div>` : ""}
          ${dec.supporting_evidence ? `<div><strong>Supporting Evidence:</strong> ${esc(dec.supporting_evidence)}</div>` : ""}
        </div>

        <div class="detail-grid">
          <div class="detail-kv"><div class="k">Committee</div><div class="v">${esc(dec.committee_name)}</div></div>
          <div class="detail-kv"><div class="k">SEC Subdivision / Division</div><div class="v">${esc(dec.subdivision_name || "—")} ${dec.cdsco_division ? "/ " + esc(dec.cdsco_division) : ""}</div></div>
          <div class="detail-kv"><div class="k">Meeting Date &amp; No.</div><div class="v">${esc(dec.meeting_date || "—")} (${esc(dec.meeting_number || "N/A")})</div></div>
          <div class="detail-kv"><div class="k">Agenda / Serial No.</div><div class="v">${esc(dec.agenda_number || "—")}</div></div>
          <div class="detail-kv"><div class="k">Manufacturer / Applicant</div><div class="v">${esc(dec.manufacturer_name || "—")}</div></div>
          <div class="detail-kv"><div class="k">Application / File No.</div><div class="v mono">${esc(dec.application_number || "—")}</div></div>
          <div class="detail-kv"><div class="k">Active Ingredients</div><div class="v">${esc(dec.active_ingredients_text || "—")}</div></div>
          <div class="detail-kv"><div class="k">Brand / Strength / Form</div><div class="v">${esc([dec.brand_name, dec.strength, dec.dosage_form, dec.route].filter(Boolean).join(" • ") || "—")}</div></div>
          <div class="detail-kv"><div class="k">Extraction Confidence</div><div class="v"><span class="badge badge-slate">${esc(dec.extraction_confidence)} (${dec.confidence_score})</span> ${dec.confidence_flags.length ? `<span class="text-xs muted">${esc(dec.confidence_flags.join(", "))}</span>` : ""}</div></div>
          <div class="detail-kv"><div class="k">Verification &amp; Layer</div><div class="v">${esc(dec.verification_status)} &bull; ${esc(dec.data_layer)}</div></div>
        </div>

        <div style="margin-bottom:14px;">
          <div class="field-label">Exact Committee Recommendation (Original Source Wording)</div>
          <div class="rec-box">${esc(dec.exact_recommendation)}</div>
        </div>

        ${
          dec.conditions
            ? `<div style="margin-bottom:14px;"><div class="field-label">Extracted Conditions</div><div class="rec-box">${esc(dec.conditions)}</div></div>`
            : ""
        }

        <div class="row-wrap" style="margin-bottom:16px;">
          ${dec.original_pdf_url ? `<a class="btn btn-teal btn-sm" href="${esc(dec.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Open Original CDSCO PDF${dec.source_page_number ? " (Page " + dec.source_page_number + ")" : ""}</a>` : ""}
          ${dec.document_id ? `<a class="btn btn-outline btn-sm" href="/api/documents/${dec.document_id}/pdf" target="_blank">Open Local PDF Copy</a>` : ""}
        </div>

        ${
          dec.historical_references && dec.historical_references.length
            ? `
          <div style="margin-bottom:16px;">
            <div class="field-label">Historical References Cited (Preserved Separately)</div>
            <div class="stack" style="gap:6px;">
              ${dec.historical_references
                .map(
                  (rf) => `
                <div style="background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:8px 10px;font-size:12.5px;">
                  <strong>${esc(rf.referenced_committee || "Previous Meeting")}</strong>
                  (${esc(rf.referenced_meeting_date || "Date N/A")})
                  <span class="badge ${rf.is_verified_link ? "badge-green" : "badge-amber"}" style="margin-left:6px;">${rf.is_verified_link ? "Linked" : "Unverified Historical Reference"}</span>
                  <div class="text-xs muted" style="margin-top:3px;">${esc(rf.reference_excerpt)}</div>
                </div>`
                )
                .join("")}
            </div>
          </div>`
            : ""
        }

        <!-- Manual Correction Editor (Preserves Audit History) -->
        <details style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:#f8fafc;">
          <summary style="font-weight:700;color:var(--navy-900);cursor:pointer;">Manual Correction &amp; Verification (Audit-Logged)</summary>
          <div class="grid-2" style="margin-top:12px;">
            <div>
              <label class="field-label">Drug / Product Name</label>
              <input type="text" id="editDrug" class="input" value="${esc(dec.drug_name || "")}" />
            </div>
            <div>
              <label class="field-label">Manufacturer</label>
              <input type="text" id="editMfr" class="input" value="${esc(dec.manufacturer_name || "")}" />
            </div>
            <div>
              <label class="field-label">Decision Classification</label>
              <select id="editClass" class="select">
                ${opts.classifications.map((c) => `<option value="${esc(c)}" ${dec.decision_classification === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">Verified Regulatory Status</label>
              <input type="text" id="editVerifStatus" class="input" value="${esc(dec.verified_regulatory_status || "")}" />
            </div>
            <div>
              <label class="field-label">Final Regulatory Action (Only if Independently Verified)</label>
              <input type="text" id="editFinalAction" class="input" value="${esc(dec.final_regulatory_action || "")}" placeholder="Leave blank unless Gazette/CDSCO approval verified" />
            </div>
            <div>
              <label class="field-label">Correction Reason</label>
              <input type="text" id="editReason" class="input" placeholder="e.g. Verified against original CDSCO PDF page" />
            </div>
          </div>
          <div class="row-wrap" style="margin-top:12px;">
            <button class="btn btn-navy btn-sm" id="saveCorrectionBtn">Save Audit-Logged Correction</button>
            <span id="editMsg" class="text-xs"></span>
          </div>
        </details>

        ${
          dec.correction_history && dec.correction_history.length
            ? `
          <div style="margin-top:14px;">
            <div class="field-label">Correction Audit History (${dec.correction_history.length})</div>
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Field</th><th>Original Value</th><th>New Value</th><th>Reason</th><th>At</th></tr></thead>
                <tbody>
                  ${dec.correction_history
                    .map(
                      (ch) => `<tr><td class="mono">${esc(ch.field_name)}</td><td class="text-xs muted">${esc(ch.original_value || "—")}</td><td class="text-xs">${esc(ch.new_value || "—")}</td><td class="text-xs">${esc(ch.reason || "")}</td><td class="text-xs muted">${esc(ch.corrected_at)}</td></tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>`
            : ""
        }
      `;

      document.getElementById("saveCorrectionBtn").addEventListener("click", async () => {
        const msg = document.getElementById("editMsg");
        msg.textContent = "Saving correction...";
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
          msg.innerHTML = `<span style="color:var(--emerald-fg);font-weight:600;">Correction saved &amp; audited.</span>`;
          if (onUpdated) onUpdated();
          openDecisionModal(decisionId, onUpdated);
        } catch (err) {
          msg.innerHTML = `<span style="color:var(--rose-fg);">${esc(err.message)}</span>`;
        }
      });
    } catch (err) {
      body.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
    }
  }

  async function pollUpdateStatus() {
    try {
      const st = await CDSCOApi.getUpdateStatus();
      const pill = document.getElementById("sidebarUpdatePill");
      const text = document.getElementById("sidebarUpdateText");
      const conn = document.getElementById("connBadge");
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

      pill.querySelector(".dot").className = `dot ${dotClass}`;
      text.textContent =
        st.status === "running"
          ? `Updating (${st.stage})...`
          : st.status === "offline"
          ? "Offline Mode (Local Data)"
          : "Local SQLite Up-to-Date";

      conn.className = `conn-badge ${st.status === "running" ? "running" : st.status === "offline" ? "offline" : "online"}`;
      conn.textContent =
        st.status === "running"
          ? "Updating in background..."
          : st.status === "offline"
          ? "Offline Mode"
          : "Online & Ready";

      if (st.status === "running" || (st.status === "completed" && st.completed_at && lastBannerMsg !== st.completed_at)) {
        bannerText.textContent = st.message;
        banner.classList.remove("hidden");
        if (st.status === "completed") {
          lastBannerMsg = st.completed_at;
          if (currentView === "overview") OverviewView.render(document.getElementById("viewContainer"));
          if (currentView === "updates") UpdatesView.render(document.getElementById("viewContainer"));
        } else if (st.status === "running" && currentView === "updates") {
          // Smoothly update progress bar & counters without resetting dropdowns or buttons
          if (UpdatesView.updateLiveBar) UpdatesView.updateLiveBar(st);
        }
      }

      // Update pending review badge
      const ov = await CDSCOApi.getOverview();
      const pending = ov.kpis.pending_reviews || 0;
      const badge = document.getElementById("navPendingBadge");
      if (pending > 0) {
        badge.textContent = pending;
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }

      clearTimeout(pollHandle);
      pollHandle = setTimeout(pollUpdateStatus, st.status === "running" ? 3000 : 25000);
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
        subEl.textContent = st.available && st.model_installed
          ? `Ollama connected (${st.configured_model})`
          : "Deterministic DB-grounded mode (Ollama offline)";
        dotEl.className = `dot ${st.available && st.model_installed ? "dot-idle" : "dot-offline"}`;
      } catch (_) {}
    }

    function renderDrawerMsgs() {
      if (!drawerHistory.length) return;
      msgsEl.innerHTML = drawerHistory
        .map((m, idx) => {
          if (m.role === "user") {
            return `<div class="chat-bubble user text-xs" style="padding:9px 12px;">${esc(m.text)}</div>`;
          }
          const d = m.data;
          const st = d.regulatory_status || {};
          const cites = (d.citations || [])
            .slice(0, 4)
            .map(
              (c) => `
              <div class="row-wrap" style="justify-content:space-between;background:#f8fafc;padding:5px 8px;border-radius:6px;font-size:11px;margin-top:4px;">
                <span><strong>${esc(c.drug_name || "Item")}</strong> (${esc(c.meeting_date || "N/A")})</span>
                <span>
                  <button class="btn btn-outline btn-xs" data-dr-dec="${c.decision_id}">Detail</button>
                  ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
                </span>
              </div>`
            )
            .join("");

          let extHtml = "";
          if (d.records_found === 0 && d.external_search) {
            extHtml = `
              <div class="row-wrap" style="margin-top:8px;gap:6px;">
                <a class="btn btn-navy btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.google_search.url)}">Search Google</a>
                <a class="btn btn-teal btn-xs" target="_blank" rel="noopener noreferrer" href="${esc(d.external_search.cdsco_search.url)}">Search CDSCO</a>
              </div>`;
          }
          const confBtn = d.requires_confirmation
            ? `<div style="margin-top:6px;"><button class="btn btn-teal btn-xs" data-dr-conf="${idx}">Confirm: ${esc(d.normalized_interpretation)}</button></div>`
            : "";

          return `
            <div class="chat-bubble bot text-xs" style="padding:10px 12px;">
              <div style="margin-bottom:5px;"><span class="badge badge-amber">${esc(st.status_category || "Status")}</span></div>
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
  }

  function init() {
    document.querySelectorAll("#navList .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.getAttribute("data-view")));
    });

    document.getElementById("mobileMenuBtn").addEventListener("click", () => {
      document.getElementById("sidebar").classList.toggle("open");
    });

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
                <div><strong>${esc(s.label)}</strong> <span class="text-xs muted">${esc(s.detail)}</span></div>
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

    // Persistent Floating AI Chatbot Drawer (Closed by Default on All Pages)
    initFloatingChatbot();

    document.getElementById("topbarUpdateBtn").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "Checking...";
      try {
        await CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true });
        pollUpdateStatus();
      } catch (err) {
        alert("Update check error: " + err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Check Updates";
      }
    });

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
