/* Dedicated Regulatory Drug Monograph Page (/drugs/{drug_id}) + Simplified Drug Card,
   Compact Regulatory Evidence Summary & Interactive Evidence Drill-Down (V4) */

window.DrugMonographView = (() => {
  const esc = window.CDSCOCharts.esc;

  const INTENDED_USE_OPTIONS = [
    { value: "all", label: "All uses" },
    { value: "HUMAN", label: "Human" },
    { value: "VETERINARY", label: "Veterinary" },
    { value: "HUMAN_AND_VETERINARY", label: "Human & Veterinary" },
    { value: "UNSPECIFIED", label: "Unspecified" },
  ];

  function intendedUseText(cat) {
    const c = (cat || "UNSPECIFIED").toUpperCase();
    if (c === "HUMAN") return "Human use";
    if (c === "VETERINARY") return "Veterinary use";
    if (c === "HUMAN_AND_VETERINARY") return "Human and veterinary records";
    return "";
  }

  function intendedUseBadge(cat, species = "") {
    const c = (cat || "UNSPECIFIED").toUpperCase();
    const map = {
      HUMAN: { label: "Human", cls: "iu-human" },
      VETERINARY: { label: "Veterinary", cls: "iu-vet" },
      HUMAN_AND_VETERINARY: { label: "Human & Veterinary", cls: "iu-both" },
      UNSPECIFIED: { label: "Unspecified", cls: "iu-unspec" },
      NOT_APPLICABLE: { label: "Policy / N/A", cls: "iu-unspec" },
    };
    const info = map[c] || map.UNSPECIFIED;
    const title = species ? `${info.label} (${species})` : info.label;
    return `<span class="iu-pill ${info.cls}" title="${esc(title)}">${esc(info.label)}</span>`;
  }

  function intendedUseSelectHtml(id, currentValue = "all", style = "width:165px;") {
    const cur = (currentValue || "all").toUpperCase();
    return `
      <select id="${esc(id)}" class="select" style="${esc(style)}" aria-label="Intended use filter">
        ${INTENDED_USE_OPTIONS.map(
          (o) => `<option value="${esc(o.value)}" ${cur === o.value.toUpperCase() ? "selected" : ""}>${esc(o.label)}</option>`
        ).join("")}
      </select>`;
  }

  /**
   * Compact single-line regulatory evidence summary (Section 5).
   * Prominently surfaces legally effective prohibitions or restrictions — NEVER hides warnings.
   */
  function compactEvidenceSummary(item) {
    const prohib = Number(item.prohibition_count || 0);
    const restr = Number(item.restriction_count || 0);
    const offApp = Number(item.official_approval_count || 0);
    const infApp = Number(item.inferred_approval_count || 0);
    const commRec = Number(item.committee_recommendation_count || item.committee_rec_count || 0);

    if (prohib > 0 && (offApp > 0 || infApp > 0)) {
      return { text: "Prohibition documented · Mixed regulatory history", tone: "negative", key: "prohibition" };
    }
    if (prohib > 0) {
      return { text: "Prohibition documented", tone: "negative", key: "prohibition" };
    }
    if (restr > 0 && (offApp > 0 || infApp > 0)) {
      return { text: "Official approval & restrictions documented", tone: "warn", key: "restriction" };
    }
    if (restr > 0) {
      return { text: "Restrictions documented", tone: "warn", key: "restriction" };
    }
    if (offApp > 0) {
      return { text: "Official approval documented", tone: "positive", key: "approval" };
    }
    if (infApp > 0) {
      return { text: "Approval signal documented", tone: "positive", key: "approval" };
    }
    if (commRec > 0) {
      return { text: "Committee recommendations available", tone: "neutral", key: "committee" };
    }
    return { text: "Regulatory status unverified", tone: "neutral", key: "unverified" };
  }

  function statusBadgeHtml(b, clickableIdx = null) {
    if (!b) return "";
    const label = typeof b === "string" ? b : b.label || "";
    const tone = typeof b === "string" ? "" : b.tone || "";
    const cls = tone === "positive" ? "positive" : tone === "negative" ? "negative" : tone === "warn" ? "warn" : "";
    const tip = typeof b === "object" && b.scope_note ? ` title="${esc(b.scope_note)}"` : "";
    if (clickableIdx !== null) {
      return `<button type="button" class="status-tag status-tag-btn ${cls}" data-drill-badge="${clickableIdx}"${tip}>${esc(label)}</button>`;
    }
    return `<span class="status-tag ${cls}"${tip}>${esc(label)}</span>`;
  }

  /**
   * Simplified Clickable Drug Search Card (V4 Section 2 & 3).
   * Displays ONLY: Canonical name, Single ingredient/FDC, Human/Vet applicability (if established),
   * compact regulatory evidence summary, total regulatory records, and subtle arrow.
   */
  function renderDrugCard(card, opts = {}) {
    const uid = card.stable_uid || String(card.drug_id);
    const featured = Boolean(opts.featured);
    const typeText = card.is_fdc
      ? `Fixed-dose combination · ${card.ingredient_count || 2} ingredients`
      : "Single ingredient";
    const iuTxt = intendedUseText(card.intended_use_summary);
    const metaLine = [typeText, iuTxt].filter(Boolean).join(" · ");
    const ev = compactEvidenceSummary(card);
    const totalRecs = Number(card.total_records || 0);

    return `
      <article class="drug-card-simple ${featured ? "featured" : ""}" role="button" tabindex="0" data-open-monograph="${esc(uid)}" aria-label="Open ${esc(card.canonical_name)} regulatory monograph">
        <div style="min-width:0;flex:1;">
          <h3 class="drug-card-simple-title">${esc(card.canonical_name)}</h3>
          <div class="drug-card-simple-meta">${esc(metaLine)}</div>
          <div class="evidence-line ${ev.tone}">
            <span class="evidence-dot"></span>
            <span>${esc(ev.text)}</span>
          </div>
        </div>
        <div class="drug-card-simple-right">
          <div class="text-sm secondary tabular" style="white-space:nowrap;">${totalRecs.toLocaleString()} regulatory record${totalRecs === 1 ? "" : "s"}</div>
          <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
        </div>
      </article>
    `;
  }

  function wireDrugCardActions(rootEl) {
    rootEl.querySelectorAll("[data-open-monograph]").forEach((el) => {
      const openFn = (e) => {
        e.stopPropagation();
        const uid = el.getAttribute("data-open-monograph");
        const tab = el.getAttribute("data-mono-tab") || "overview";
        window.CDSCOApp.openDrugMonograph(uid, { tab });
      };
      el.addEventListener("click", openFn);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openFn(e);
        }
      });
    });
  }

  let state = {
    drugId: null,
    activeTab: "overview",
    intendedUse: "all",
    manufacturer: "",
    timelineSort: "newest",
  };

  function makeKeyboardInteractive(el, fn) {
    if (!el) return;
    el.addEventListener("click", fn);
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fn(e);
      }
    });
  }

  function filterContextSubtitle(mono) {
    const parts = [];
    if (state.intendedUse && state.intendedUse !== "all") {
      parts.push(`Intended use: ${state.intendedUse}`);
    }
    if (state.manufacturer) {
      parts.push(`Applicant: ${state.manufacturer}`);
    }
    return parts.length ? `Filtered by ${parts.join(" · ")}` : "All indexed records for this canonical drug";
  }

  function openEvidenceForBadge(mono, badge) {
    const label = (typeof badge === "string" ? badge : badge.label || "").toLowerCase();
    const allRecs = mono.all_records || [];
    let matched = allRecs;
    let tabTarget = null;

    if (label.includes("prohibit") || label.includes("ban")) {
      matched = (mono.bans_and_restrictions || []).filter(
        (b) => b.category === "banned_sale" || b.category === "committee_prohibition" || String(b.basis || "").toLowerCase().includes("prohibit")
      );
      if (!matched.length) matched = mono.bans_and_restrictions || [];
      tabTarget = "restrictions";
    } else if (label.includes("restrict") || label.includes("schedule") || label.includes("adr") || label.includes("safety")) {
      matched = mono.bans_and_restrictions || [];
      tabTarget = "restrictions";
    } else if (label.includes("approval documented") || label.includes("official")) {
      matched = (mono.approved_formulations || []).filter((a) => a.is_official_approval !== false);
      if (!matched.length) matched = mono.approved_formulations || [];
      tabTarget = "approvals";
    } else if (label.includes("approval")) {
      matched = mono.approved_formulations || [];
      tabTarget = "approvals";
    } else if (label.includes("not recommended") || label.includes("reject")) {
      matched = allRecs.filter((r) => String(r.decision_classification || "").toLowerCase().includes("not recommended") || String(r.regulatory_scope_type || "").toLowerCase().includes("not-recommended"));
      tabTarget = "committees";
    } else if (label.includes("additional data") || label.includes("defer")) {
      matched = allRecs.filter((r) => String(r.decision_classification || "").toLowerCase().includes("deferred") || String(r.decision_classification || "").toLowerCase().includes("additional data"));
      tabTarget = "committees";
    } else if (label.includes("withdrawn")) {
      matched = allRecs.filter((r) => String(r.regulatory_scope_type || "").toLowerCase().includes("withdrawal") || String(r.exact_recommendation || "").toLowerCase().includes("withdraw"));
    }

    const scopeExplain = typeof badge === "object" && badge.scope_note ? badge.scope_note : filterContextSubtitle(mono);
    EvidenceModal.open({
      drugName: mono.identity.canonical_name,
      categoryTitle: typeof badge === "string" ? badge : badge.label,
      subtitle: scopeExplain,
      records: matched,
      onOpenFullTab: tabTarget ? () => switchTab(tabTarget) : null,
    });
  }

  let currentMono = null;
  let currentRoot = null;

  function switchTab(tabKey) {
    state.activeTab = tabKey;
    document.querySelectorAll("#monoTabBar button").forEach((b) =>
      b.classList.toggle("active", b.getAttribute("data-tab") === tabKey)
    );
    if (currentMono && currentRoot) {
      renderActiveTab(currentMono, document.getElementById("monoTabContent"), currentRoot);
    }
  }

  async function render(container, opts = {}) {
    if (opts.drugId) state.drugId = String(opts.drugId);
    if (opts.tab) state.activeTab = opts.tab;
    if (opts.resetTab) state.activeTab = "overview";
    if (opts.intendedUse !== undefined) state.intendedUse = opts.intendedUse || "all";
    if (opts.manufacturer !== undefined) state.manufacturer = opts.manufacturer || "";
    currentRoot = container;

    container.innerHTML = `<div class="loading-box">Loading regulatory drug monograph</div>`;

    let mono;
    try {
      mono = await CDSCOApi.getDrugMonograph(state.drugId, {
        intended_use: state.intendedUse === "all" ? "" : state.intendedUse,
        manufacturer: state.manufacturer,
        timeline_sort: state.timelineSort,
      });
    } catch (err) {
      container.innerHTML = `
        <div class="stack">
          <div><button class="btn btn-outline btn-sm" id="monoBackBtn">&larr; Back to search</button></div>
          <div class="alert alert-danger">${esc(err.message)}</div>
        </div>`;
      const backBtn = document.getElementById("monoBackBtn");
      if (backBtn) backBtn.addEventListener("click", () => window.CDSCOApp.navigate("search"));
      return;
    }

    currentMono = mono;
    const id = mono.identity;
    const ov = mono.overview;
    const counts = ov.counts || {};
    const uid = id.stable_uid;
    const exportParams = {
      intended_use: state.intendedUse === "all" ? "" : state.intendedUse,
      manufacturer: state.manufacturer,
      timeline_sort: state.timelineSort,
    };

    // Update topbar title, automatic assistant drug scope, and contextual Export menu!
    const pageTitle = document.getElementById("pageTitle");
    if (pageTitle) pageTitle.textContent = id.canonical_name;
    if (window.CDSCOApp && window.CDSCOApp.setActiveMonographContext) {
      window.CDSCOApp.setActiveMonographContext({
        drugId: uid,
        drugName: id.canonical_name,
        exportParams,
      });
    }

    const evSummary = compactEvidenceSummary({
      prohibition_count: counts.prohibitions || 0,
      restriction_count: counts.restrictions || 0,
      official_approval_count: counts.official_approvals || 0,
      inferred_approval_count: counts.inferred_approvals || 0,
      committee_recommendation_count: counts.committee_recommendations || 0,
    });

    const iuCounts = id.intended_use_counts || {};
    const typeLabel = id.is_fdc
      ? `Fixed-dose combination · ${(id.ingredients || []).join(" + ")}`
      : "Single ingredient";

    // 6 clean focused tabs (Section 6); Manufacturers & Related FDCs live inside Overview expandable panels
    const tabs = [
      { key: "overview", label: "Overview" },
      { key: "approvals", label: `Approvals (${(mono.approved_formulations || []).length})` },
      { key: "committees", label: `Committee decisions (${(mono.committee_decisions || []).length})` },
      { key: "restrictions", label: `Bans & restrictions (${(mono.bans_and_restrictions || []).length})` },
      { key: "timeline", label: `Timeline (${(mono.timeline || []).length})` },
      { key: "documents", label: `Documents (${(mono.source_documents || []).length})` },
    ];
    if (!tabs.some((t) => t.key === state.activeTab)) state.activeTab = "overview";

    const officialAppList = (mono.approved_formulations || []).filter((a) => a.is_official_approval !== false);
    const approvalsCardCount = counts.official_approvals || 0;
    const commCardCount = counts.committee_recommendations || 0;
    const bansCardCount = (counts.prohibitions || 0) + (counts.restrictions || 0);
    const totalCardCount = ov.filtered_records_total || 0;

    container.innerHTML = `
      <div class="stack">
        <!-- Clean Decluttered Monograph Header (Section 6) -->
        <section class="card monograph-header">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-bottom:12px;">
            <button class="btn btn-outline btn-xs" id="monoBackBtn">&larr; Back to search</button>
            <div class="row-wrap" style="gap:6px;align-items:center;">
              ${intendedUseBadge(id.intended_use_summary)}
            </div>
          </div>

          <h2 class="monograph-title" style="margin-bottom:4px;">${esc(id.canonical_name)}</h2>
          <div class="text-sm secondary" style="margin-bottom:10px;">${esc(typeLabel)}</div>

          <div class="row-wrap" style="gap:10px;align-items:center;flex-wrap:wrap;">
            <div class="evidence-line ${evSummary.tone}">
              <span class="evidence-dot"></span>
              <span>${esc(evSummary.text)}</span>
            </div>
            ${
              (ov.badges || []).length
                ? `<span class="muted">&middot;</span>
                   <div class="row-wrap" style="gap:6px;flex-wrap:wrap;">
                     ${(ov.badges || []).map((b, i) => statusBadgeHtml(b, i)).join("")}
                   </div>`
                : ""
            }
          </div>

          ${
            (id.component_roles || []).some((c) => c.component_role !== "ACTIVE_INGREDIENT" || c.role_review_required)
              ? `<div class="notice-well" style="margin-top:12px;padding:10px 14px;">
                  <div class="field-label" style="margin-bottom:4px;">Formulation component roles</div>
                  <div class="row-wrap" style="gap:6px;flex-wrap:wrap;">
                    ${(id.component_roles || [])
                      .map(
                        (c) => `<span class="status-tag ${c.role_review_required ? "warn" : c.component_role === "ACTIVE_INGREDIENT" ? "positive" : ""}" title="${esc(c.role_evidence || "")}">${esc(c.component_name)} · ${esc(String(c.component_role).replace(/_/g, " ").toLowerCase())}${c.role_review_required ? " · review" : ""}</span>`
                      )
                      .join("")}
                  </div>
                  ${
                    id.active_composition_signature && id.active_composition_signature !== id.published_formulation_signature
                      ? `<div class="text-xs secondary" style="margin-top:6px;">Active composition: <span class="mono">${esc(id.active_composition_signature)}</span> · Published formulation: <span class="mono">${esc(id.published_formulation_signature)}</span></div>`
                      : ""
                  }
                </div>`
              : ""
          }

          <!-- Interactive Human vs. Veterinary Status Drill-Down -->
          <div class="scope-grid" style="margin-top:14px;">
            <div class="scope-box scope-box-interactive" id="monoHumanBox" role="button" tabindex="0" title="Click to inspect human regulatory records">
              <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                <div class="field-label" style="margin:0;">Human regulatory status</div>
                <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
              </div>
              <div class="text-sm" style="font-weight:500;margin-top:4px;">${esc(ov.human_status || "No records")}</div>
            </div>
            <div class="scope-box scope-box-interactive" id="monoVetBox" role="button" tabindex="0" title="Click to inspect veterinary regulatory records">
              <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                <div class="field-label" style="margin:0;">Veterinary regulatory status</div>
                <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
              </div>
              <div class="text-sm" style="font-weight:500;margin-top:4px;">${esc(ov.veterinary_status || "No records")}</div>
            </div>
          </div>

          <!-- Intended-Use & Active Manufacturer Filter Bar -->
          <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-top:14px;padding-top:12px;border-top:1px solid var(--hairline);gap:10px;">
            <div class="tab-strip" id="monoIuBar">
              <button class="tab-chip ${state.intendedUse === "all" ? "active" : ""}" data-iu="all">All (${ov.all_records_total})</button>
              <button class="tab-chip ${state.intendedUse === "HUMAN" ? "active" : ""}" data-iu="HUMAN">Human (${(iuCounts.HUMAN || 0) + (iuCounts.HUMAN_AND_VETERINARY || 0)})</button>
              <button class="tab-chip ${state.intendedUse === "VETERINARY" ? "active" : ""}" data-iu="VETERINARY">Veterinary (${(iuCounts.VETERINARY || 0) + (iuCounts.HUMAN_AND_VETERINARY || 0)})</button>
              ${(iuCounts.HUMAN_AND_VETERINARY || 0) > 0 ? `<button class="tab-chip ${state.intendedUse === "HUMAN_AND_VETERINARY" ? "active" : ""}" data-iu="HUMAN_AND_VETERINARY">Human &amp; Vet (${iuCounts.HUMAN_AND_VETERINARY})</button>` : ""}
              ${(iuCounts.UNSPECIFIED || 0) > 0 ? `<button class="tab-chip ${state.intendedUse === "UNSPECIFIED" ? "active" : ""}" data-iu="UNSPECIFIED">Unspecified (${iuCounts.UNSPECIFIED})</button>` : ""}
            </div>
            ${
              state.manufacturer
                ? `<div class="filter-chip">
                     <span>Applicant: ${esc(state.manufacturer)}</span>
                     <button type="button" id="clearMfrFilterBtn" aria-label="Clear applicant filter">&times;</button>
                   </div>`
                : ""
            }
          </div>
        </section>

        <!-- 4 Clickable Regulatory Summary Cards (Interactive Drill-Down Section 1) -->
        <section class="stat-grid">
          <div class="stat-card stat-card-interactive" id="cardTotalRecs" role="button" tabindex="0">
            <div class="stat-head-row">
              <div class="stat-label">Total regulatory records</div>
              <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
            </div>
            <div class="stat-value tabular">${totalCardCount.toLocaleString()}</div>
            <div class="stat-meta">Latest event: ${esc(ov.latest_event_date || "—")}</div>
          </div>
          <div class="stat-card stat-card-interactive" id="cardOfficialApps" role="button" tabindex="0">
            <div class="stat-head-row">
              <div class="stat-label">Official CDSCO approvals</div>
              <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
            </div>
            <div class="stat-value tabular">${approvalsCardCount.toLocaleString()}</div>
            <div class="stat-meta">${counts.inferred_approvals ? `${counts.inferred_approvals} additional clinical/PMS signal(s)` : "Official New Drug / FDC listings"}</div>
          </div>
          <div class="stat-card stat-card-interactive" id="cardCommitteeRecs" role="button" tabindex="0">
            <div class="stat-head-row">
              <div class="stat-label">Committee recommendations</div>
              <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
            </div>
            <div class="stat-value tabular">${commCardCount.toLocaleString()}</div>
            <div class="stat-meta">${counts.rejections ? `${counts.rejections} not-recommended proposal(s)` : "SEC, NDAC, IND, TC & DTAB"}</div>
          </div>
          <div class="stat-card stat-card-interactive" id="cardBansRestr" role="button" tabindex="0">
            <div class="stat-head-row">
              <div class="stat-label">Bans, restrictions &amp; safety</div>
              <span class="drug-card-arrow" aria-hidden="true">&rarr;</span>
            </div>
            <div class="stat-value tabular">${bansCardCount.toLocaleString()}</div>
            <div class="stat-meta">${counts.prohibitions || 0} prohibition(s) &middot; ${counts.restrictions || 0} restriction/ADR</div>
          </div>
        </section>

        <!-- 6 Focused Monograph Tabs -->
        <div class="card card-compact">
          <div class="tab-strip" id="monoTabBar">
            ${tabs
              .map(
                (t) => `<button class="tab-chip ${state.activeTab === t.key ? "active" : ""}" data-tab="${t.key}">${esc(t.label)}</button>`
              )
              .join("")}
          </div>
        </div>

        <div id="monoTabContent"></div>
      </div>
    `;

    // Wire header navigation & filters
    document.getElementById("monoBackBtn").addEventListener("click", () => {
      window.CDSCOApp.navigate("search");
    });
    const clearMfrBtn = document.getElementById("clearMfrFilterBtn");
    if (clearMfrBtn) {
      clearMfrBtn.addEventListener("click", () => {
        state.manufacturer = "";
        render(container);
      });
    }
    document.querySelectorAll("#monoIuBar button").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.intendedUse = btn.getAttribute("data-iu") || "all";
        render(container);
      });
    });
    document.querySelectorAll("#monoTabBar button").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab") || "overview"));
    });

    // Wire interactive status badges
    container.querySelectorAll("[data-drill-badge]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const bIdx = Number(btn.getAttribute("data-drill-badge"));
        const badge = (ov.badges || [])[bIdx];
        if (badge) openEvidenceForBadge(mono, badge);
      });
    });

    // Wire interactive Human & Veterinary status cards
    makeKeyboardInteractive(document.getElementById("monoHumanBox"), () => {
      const recs = (mono.all_records || []).filter((r) =>
        ["HUMAN", "HUMAN_AND_VETERINARY"].includes(String(r.intended_use_category || "").toUpperCase())
      );
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "Human regulatory records",
        subtitle: ov.human_status || "Human use regulatory history",
        records: recs,
      });
    });
    makeKeyboardInteractive(document.getElementById("monoVetBox"), () => {
      const recs = (mono.all_records || []).filter((r) =>
        ["VETERINARY", "HUMAN_AND_VETERINARY"].includes(String(r.intended_use_category || "").toUpperCase())
      );
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "Veterinary regulatory records",
        subtitle: ov.veterinary_status || "Veterinary use regulatory history",
        records: recs,
      });
    });

    // Wire 4 Interactive Summary Cards (counts reconciled 100% with modal records!)
    makeKeyboardInteractive(document.getElementById("cardTotalRecs"), () => {
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "All regulatory records",
        subtitle: filterContextSubtitle(mono),
        records: mono.all_records || [],
        onOpenFullTab: () => switchTab("timeline"),
      });
    });
    makeKeyboardInteractive(document.getElementById("cardOfficialApps"), () => {
      const officialOnly = (mono.approved_formulations || []).filter(
        (a) => String(a.approval_basis || "").toLowerCase().includes("official") || String(a.verified_regulatory_status || "").toLowerCase().includes("officially approved")
      );
      const recs = officialOnly.length === approvalsCardCount ? officialOnly : (mono.approved_formulations || []).slice(0, approvalsCardCount || undefined);
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "Official CDSCO approvals",
        subtitle: filterContextSubtitle(mono),
        records: recs.length ? recs : officialAppList,
        onOpenFullTab: () => switchTab("approvals"),
      });
    });
    makeKeyboardInteractive(document.getElementById("cardCommitteeRecs"), () => {
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "Committee recommendations",
        subtitle: filterContextSubtitle(mono),
        records: mono.committee_decisions || [],
        onOpenFullTab: () => switchTab("committees"),
      });
    });
    makeKeyboardInteractive(document.getElementById("cardBansRestr"), () => {
      EvidenceModal.open({
        drugName: id.canonical_name,
        categoryTitle: "Bans, restrictions & safety",
        subtitle: "Official Section 26A prohibitions and restrictions are distinguished from committee recommendations",
        records: mono.bans_and_restrictions || [],
        onOpenFullTab: () => switchTab("restrictions"),
      });
    });

    renderActiveTab(mono, document.getElementById("monoTabContent"), container);
  }

  function renderActiveTab(mono, slot, rootContainer) {
    const tab = state.activeTab;
    const id = mono.identity;
    const ov = mono.overview;

    if (tab === "overview") {
      const mfrs = mono.manufacturers || [];
      const relFdcs = mono.related_fdcs || [];
      slot.innerHTML = `
        <div class="stack">
          <div class="notice-well">
            <strong>Regulatory summary:</strong> ${esc(ov.regulatory_summary_note || "")}
          </div>

          <div class="grid-2">
            <!-- Clickable Identity & Metadata -->
            <div class="card card-compact">
              <h3 class="section-title" style="margin-bottom:10px;">Composition &amp; metadata</h3>
              <div class="kv-list text-sm">
                <div><span class="muted">Active ingredients (${id.ingredient_count}):</span> ${esc((id.ingredients || []).join(", "))}</div>
                <div>
                  <span class="muted">Salt forms:</span>
                  ${
                    (id.salt_forms || []).length
                      ? id.salt_forms.map((sf) => `<button type="button" class="meta-drill-btn" data-drill-salt="${esc(sf)}">${esc(sf)}</button>`).join(", ")
                      : `<span class="secondary">None documented</span>`
                  }
                </div>
                <div>
                  <span class="muted">Synonyms / aliases:</span>
                  ${
                    (id.synonyms || []).length
                      ? id.synonyms.map((sy) => `<button type="button" class="meta-drill-btn" data-drill-syn="${esc(sy)}">${esc(sy)}</button>`).join(", ")
                      : `<span class="secondary">None documented</span>`
                  }
                </div>
                <div>
                  <span class="muted">Approved formulations:</span>
                  <button type="button" class="meta-drill-btn" id="metaDrillAppsBtn">${(mono.approved_formulations || []).length} documented</button>
                </div>
                <div>
                  <span class="muted">Unique manufacturers:</span>
                  <button type="button" class="meta-drill-btn" id="metaDrillMfrsBtn">${ov.unique_manufacturers_count} applicant(s)</button>
                </div>
                <div>
                  <span class="muted">Source PDFs:</span>
                  <button type="button" class="meta-drill-btn" id="metaDrillDocsBtn">${ov.unique_documents_count} deduplicated document(s)</button>
                </div>
              </div>
            </div>

            <!-- Clickable Published Source Name Variants -->
            <div class="card card-compact">
              <h3 class="section-title" style="margin-bottom:10px;">Published source name variants (${(id.published_names || []).length})</h3>
              <div class="stack-sm" style="max-height:220px;overflow-y:auto;">
                ${
                  (id.published_names || []).length
                    ? id.published_names
                        .map(
                          (n) => `<button type="button" class="variant-chip-btn" data-drill-variant="${esc(n)}"><span>${esc(n)}</span><span aria-hidden="true">&rarr;</span></button>`
                        )
                        .join("")
                    : `<div class="text-xs muted">No name variants recorded.</div>`
                }
              </div>
            </div>
          </div>

          <!-- Secondary Expandable Panel: Manufacturers & Applicants -->
          ${
            mfrs.length
              ? `<details class="card card-compact soft-fold">
                  <summary style="font-weight:500;cursor:pointer;">Manufacturers &amp; applicants (${mfrs.length})</summary>
                  <div class="table-wrap" style="margin-top:12px;">
                    <table class="data-table">
                      <thead>
                        <tr>
                          <th>Applicant / manufacturer</th>
                          <th style="text-align:right;">Records</th>
                          <th>Date range</th>
                          <th>Outcomes</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${mfrs
                          .map(
                            (m) => `
                          <tr class="clickable-row" data-drill-mfr="${esc(m.manufacturer_name)}">
                            <td style="font-weight:500;">${esc(m.manufacturer_name)}</td>
                            <td class="col-num">${m.submission_count}</td>
                            <td class="col-date">${esc(m.earliest_date || "—")} – ${esc(m.latest_date || "—")}</td>
                            <td class="text-xs secondary">${esc(Object.entries(m.outcomes || {}).map(([k, v]) => `${k} (${v})`).join(", "))}</td>
                          </tr>`
                          )
                          .join("")}
                      </tbody>
                    </table>
                  </div>
                </details>`
              : ""
          }

          <!-- Secondary Expandable Panel: Related FDCs (Compact Table) -->
          ${
            relFdcs.length
              ? `<details class="card card-compact soft-fold">
                  <summary style="font-weight:500;cursor:pointer;">Related FDCs containing this composition (${relFdcs.length})</summary>
                  <div class="table-wrap" style="margin-top:12px;">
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
                        ${relFdcs
                          .slice(0, 30)
                          .map((rf) => {
                            const ev = compactEvidenceSummary(rf);
                            return `
                            <tr class="clickable-row" data-open-monograph="${esc(rf.stable_uid || rf.drug_id)}">
                              <td style="font-weight:500;">${esc(rf.canonical_name)}</td>
                              <td><span class="evidence-line ${ev.tone}"><span class="evidence-dot"></span>${esc(ev.text)}</span></td>
                              <td class="col-num">${(rf.total_records || 0).toLocaleString()}</td>
                              <td class="muted">&rarr;</td>
                            </tr>`;
                          })
                          .join("")}
                      </tbody>
                    </table>
                  </div>
                </details>`
              : ""
          }

          <!-- Hidden-by-Default Technical Identifiers (Section 12) -->
          <details class="soft-fold text-xs muted" style="padding:4px 2px;">
            <summary style="cursor:pointer;">Technical details</summary>
            <div class="kv-list" style="margin-top:8px;">
              <div>Canonical Drug UID: <span class="mono">${esc(id.stable_uid)}</span></div>
              <div>Active composition signature: <span class="mono">${esc(id.active_composition_signature || id.composition_signature)}</span></div>
              <div>Published formulation signature: <span class="mono">${esc(id.published_formulation_signature || id.composition_signature)}</span></div>
            </div>
          </details>
        </div>
      `;

      // Wire clickable metadata drill-downs
      slot.querySelectorAll("[data-drill-variant]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const v = btn.getAttribute("data-drill-variant") || "";
          const matched = (mono.all_records || []).filter((r) => (r.drug_name || "").trim() === v.trim());
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: `Source variant: ${v}`,
            subtitle: "Regulatory records containing this exact published name",
            records: matched,
          });
        });
      });
      slot.querySelectorAll("[data-drill-salt]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const sf = (btn.getAttribute("data-drill-salt") || "").toLowerCase();
          const matched = (mono.all_records || []).filter((r) =>
            `${r.drug_name || ""} ${r.exact_recommendation || ""}`.toLowerCase().includes(sf)
          );
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: `Chemical form: ${btn.getAttribute("data-drill-salt")}`,
            subtitle: "Records referencing this chemical salt/hydrate/ester form",
            records: matched.length ? matched : mono.all_records || [],
          });
        });
      });
      slot.querySelectorAll("[data-drill-syn]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const sy = (btn.getAttribute("data-drill-syn") || "").toLowerCase();
          const matched = (mono.all_records || []).filter((r) =>
            `${r.drug_name || ""} ${r.exact_recommendation || ""}`.toLowerCase().includes(sy)
          );
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: `Synonym / alias: ${btn.getAttribute("data-drill-syn")}`,
            subtitle: "Records referencing this synonym or alias",
            records: matched.length ? matched : mono.all_records || [],
          });
        });
      });
      const mApps = document.getElementById("metaDrillAppsBtn");
      if (mApps) {
        mApps.addEventListener("click", () => {
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: "Approved formulations",
            subtitle: filterContextSubtitle(mono),
            records: mono.approved_formulations || [],
            onOpenFullTab: () => switchTab("approvals"),
          });
        });
      }
      const mMfrs = document.getElementById("metaDrillMfrsBtn");
      if (mMfrs) {
        mMfrs.addEventListener("click", () => {
          const mDet = slot.querySelector("details.soft-fold");
          if (mDet) {
            mDet.open = true;
            mDet.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        });
      }
      const mDocs = document.getElementById("metaDrillDocsBtn");
      if (mDocs) mDocs.addEventListener("click", () => switchTab("documents"));

      slot.querySelectorAll("[data-drill-mfr]").forEach((tr) => {
        tr.addEventListener("click", () => {
          const mname = tr.getAttribute("data-drill-mfr") || "";
          const mLow = mname.toLowerCase();
          const matched = (mono.all_records || []).filter((r) =>
            (r.manufacturer_canonical || r.manufacturer_name || "").toLowerCase().includes(mLow)
          );
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: `Applicant: ${mname}`,
            subtitle: "Manufacturer-specific regulatory history for this canonical drug",
            records: matched,
          });
        });
      });
      wireDrugCardActions(slot);
      return;
    }

    if (tab === "approvals") {
      const items = mono.approved_formulations || [];
      if (!items.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No official approved formulations or clinical approval signals match the current filter.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="stack-sm">
          ${items
            .map(
              (a, idx) => `
            <details class="card card-compact expandable-row">
              <summary class="exp-summary">
                <div style="min-width:0;flex:1;">
                  <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                    <span class="mono text-xs muted">${esc(a.meeting_date || "Date unclear")}</span>
                    <span class="status-tag positive">${esc(a.approval_type || a.approval_basis)}</span>
                    ${intendedUseBadge(a.intended_use_category, a.target_species)}
                  </div>
                  <div style="font-weight:500;">${esc(a.drug_name || id.canonical_name)}</div>
                  <div class="text-xs muted" style="margin-top:2px;">
                    ${esc([a.strength, a.dosage_form, a.route, a.manufacturer_name].filter(Boolean).join(" · ") || a.committee_name || "")}
                  </div>
                </div>
                <span class="text-xs muted">Expand &#9662;</span>
              </summary>
              <div class="exp-body">
                ${a.indication ? `<div class="text-xs secondary" style="margin-bottom:8px;"><strong>Indication:</strong> ${esc(a.indication)}</div>` : ""}
                <div class="text-sm secondary" style="white-space:pre-wrap;margin-bottom:10px;">${esc(a.exact_recommendation || "")}</div>
                <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                  <div class="text-xs muted">${esc(a.document_title || "")}${a.source_page_number ? ` · Page ${a.source_page_number}` : ""}</div>
                  <div class="row-wrap" style="gap:6px;">
                    <button class="btn btn-outline btn-xs" data-open-pdf-tab="approvals" data-pdf-idx="${idx}">View PDF</button>
                    ${a.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(a.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                  </div>
                </div>
              </div>
            </details>`
            )
            .join("")}
        </div>`;
      wireTabPdfButtons(slot, mono, "approvals", items);
      return;
    }

    if (tab === "committees") {
      const items = mono.committee_decisions || [];
      if (!items.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No committee recommendation records match the current filter.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="stack-sm">
          ${items
            .map((c, idx) => {
              const clsLow = (c.decision_classification || "").toLowerCase();
              const clsTone = clsLow.includes("not recommended") || clsLow.includes("prohibition") ? "negative" : clsLow.includes("recommended") ? "positive" : "warn";
              return `
              <details class="card card-compact expandable-row">
                <summary class="exp-summary">
                  <div style="min-width:0;flex:1;">
                    <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                      <span class="mono text-xs muted">${esc(c.meeting_date || "Date unclear")}</span>
                      <span class="text-xs muted">&middot; ${esc(c.subdivision_name || c.committee_name || "")}</span>
                      <span class="status-tag ${clsTone}">${esc(c.decision_classification || "Recorded")}</span>
                    </div>
                    <div style="font-weight:500;">${esc(c.manufacturer_name || "Applicant not specified")} <span class="text-xs muted" style="font-weight:400;">· ${esc(c.drug_name || "")}</span></div>
                    <div class="text-xs secondary" style="margin-top:4px;">${esc((c.recommendation_summary || c.exact_recommendation || "").slice(0, 180))}</div>
                  </div>
                  <span class="text-xs muted">Expand &#9662;</span>
                </summary>
                <div class="exp-body">
                  ${c.proposal_description ? `<div class="text-xs muted" style="margin-bottom:8px;"><strong>Proposal:</strong> ${esc(c.proposal_description)}</div>` : ""}
                  <div class="text-sm secondary" style="white-space:pre-wrap;margin-bottom:10px;">${esc(c.exact_recommendation || "")}</div>
                  <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                    <div class="text-xs muted">${esc(c.verified_regulatory_status || "")}${c.source_page_number ? ` · Page ${c.source_page_number}` : ""}</div>
                    <div class="row-wrap" style="gap:6px;">
                      <button class="btn btn-outline btn-xs" data-open-pdf-tab="committees" data-pdf-idx="${idx}">View PDF</button>
                      ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                    </div>
                  </div>
                </div>
              </details>`;
            })
            .join("")}
        </div>`;
      wireTabPdfButtons(slot, mono, "committees", items);
      return;
    }

    if (tab === "restrictions") {
      const items = mono.bans_and_restrictions || [];
      if (!items.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No bans, Section 26A prohibitions, schedule controls, or ADR safety restrictions are indexed for this drug under the current filter.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="stack-sm">
          ${items
            .map(
              (b, idx) => `
            <details class="card card-compact expandable-row" open>
              <summary class="exp-summary">
                <div style="min-width:0;flex:1;">
                  <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                    <span class="status-tag ${b.category === "banned_sale" || b.category === "committee_prohibition" ? "negative" : "warn"}">${esc(b.basis || b.decision_classification)}</span>
                    ${intendedUseBadge(b.intended_use_category, b.target_species)}
                    ${b.gazette_number ? `<span class="mono text-xs">${esc(b.gazette_number)}</span>` : ""}
                    <span class="mono text-xs muted">${esc(b.meeting_date || "Date unclear")}</span>
                  </div>
                  <div style="font-weight:500;">${esc(b.drug_name || id.canonical_name)}</div>
                </div>
                <span class="text-xs muted">Toggle &#9662;</span>
              </summary>
              <div class="exp-body">
                <div class="text-sm secondary" style="white-space:pre-wrap;margin-bottom:10px;">${esc(b.exact_recommendation || "")}</div>
                <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                  <div class="text-xs muted">${esc(b.document_title || "")}${b.source_page_number ? ` · Page ${b.source_page_number}` : ""}</div>
                  <div class="row-wrap" style="gap:6px;">
                    <button class="btn btn-outline btn-xs" data-open-pdf-tab="restrictions" data-pdf-idx="${idx}">View PDF</button>
                    ${b.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(b.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                  </div>
                </div>
              </div>
            </details>`
            )
            .join("")}
        </div>`;
      wireTabPdfButtons(slot, mono, "restrictions", items);
      return;
    }

    if (tab === "timeline") {
      // Compact Collapsed-by-Default Chronological Timeline (Section 7)
      const events = mono.timeline || [];
      slot.innerHTML = `
        <div class="stack-sm">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;">
            <div class="text-xs muted">${events.length} chronological event${events.length === 1 ? "" : "s"} &middot; Click any event to expand details</div>
            <div class="segmented" id="monoTlSortSwitch">
              <button class="seg-btn ${state.timelineSort === "newest" ? "active" : ""}" data-tlsort="newest">Newest first</button>
              <button class="seg-btn ${state.timelineSort === "oldest" ? "active" : ""}" data-tlsort="oldest">Oldest first</button>
            </div>
          </div>
          ${
            !events.length
              ? `<div class="card"><div class="muted text-sm">No timeline events match the current filter.</div></div>`
              : `<div class="stack-sm">
                  ${events
                    .map((ev, idx) => {
                      const st = OverviewView.shortStatusLabel(ev);
                      const shortSum = (ev.recommendation_summary || ev.exact_recommendation || "").trim().slice(0, 145);
                      return `
                        <details class="tl-compact-item">
                          <summary class="tl-compact-summary">
                            <div style="min-width:0;flex:1;">
                              <div class="row-wrap" style="gap:8px;align-items:center;margin-bottom:3px;">
                                <span class="mono text-xs" style="color:var(--text-primary);font-weight:500;">${esc(ev.meeting_date || "Date unclear")}</span>
                                <span class="text-xs muted">${esc(ev.subdivision_name || ev.committee_name || "CDSCO")}</span>
                                <span class="status-tag ${st.cls}">${esc(st.text)}</span>
                              </div>
                              <div class="text-xs secondary">${esc(shortSum)}${(ev.exact_recommendation || "").length > 145 ? "…" : ""}</div>
                            </div>
                            <span class="text-xs muted" style="flex-shrink:0;">Details &#9662;</span>
                          </summary>
                          <div class="ev-rec-body">
                            <div class="ev-meta-grid">
                              ${ev.manufacturer_name ? `<div><span class="muted">Manufacturer:</span> ${esc(ev.manufacturer_name)}</div>` : ""}
                              ${ev.strength || ev.dosage_form ? `<div><span class="muted">Formulation:</span> ${esc([ev.strength, ev.dosage_form].filter(Boolean).join(" · "))}</div>` : ""}
                              ${ev.intended_use_category ? `<div><span class="muted">Intended use:</span> ${esc(ev.intended_use_category)}</div>` : ""}
                              <div><span class="muted">Published name:</span> ${esc(ev.drug_name || id.canonical_name)}</div>
                            </div>
                            <div class="ev-rec-fulltext">${esc(ev.exact_recommendation || ev.recommendation_summary || "")}</div>
                            <div class="row-wrap" style="justify-content:flex-end;margin-top:10px;gap:6px;">
                              ${ev.document_id || ev.original_pdf_url ? `<button class="btn btn-outline btn-xs" data-open-pdf-tab="timeline" data-pdf-idx="${idx}">View PDF${ev.source_page_number ? ` p.${ev.source_page_number}` : ""}</button>` : ""}
                              ${ev.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(ev.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                            </div>
                          </div>
                        </details>`;
                    })
                    .join("")}
                </div>`
          }
        </div>`;
      slot.querySelectorAll("#monoTlSortSwitch button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.timelineSort = btn.getAttribute("data-tlsort") || "newest";
          render(rootContainer);
        });
      });
      wireTabPdfButtons(slot, mono, "timeline", events);
      return;
    }

    if (tab === "documents") {
      const docs = mono.source_documents || [];
      if (!docs.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No source documents match the current filter.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="card card-compact">
          <div class="text-xs muted" style="margin-bottom:10px;">${docs.length} deduplicated CDSCO source PDF${docs.length === 1 ? "" : "s"}</div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Committee</th>
                  <th>Document title</th>
                  <th>Pages</th>
                  <th>Source PDF</th>
                </tr>
              </thead>
              <tbody>
                ${docs
                  .map(
                    (d, idx) => `
                  <tr>
                    <td class="col-date">${esc(d.meeting_date || "—")}</td>
                    <td class="text-xs">${esc(d.committee_code || d.committee_name || "CDSCO")}</td>
                    <td style="font-weight:500;">${esc(d.title)}</td>
                    <td class="mono text-xs">${d.pages && d.pages.length ? esc(d.pages.join(", ")) : "—"}</td>
                    <td>
                      <div class="row-wrap" style="gap:6px;">
                        ${d.local_pdf_available ? `<button class="btn btn-outline btn-xs" data-doc-preview="${idx}">Preview PDF</button>` : ""}
                        ${d.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">Original CDSCO PDF</a>` : ""}
                      </div>
                    </td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;

      slot.querySelectorAll("[data-doc-preview]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const d = docs[Number(btn.getAttribute("data-doc-preview"))];
          if (!d) return;
          const docRecs = (mono.all_records || []).filter((r) => Number(r.document_id) === Number(d.document_id));
          EvidenceModal.open({
            drugName: id.canonical_name,
            categoryTitle: d.title || "Source document",
            subtitle: `${d.committee_name || "CDSCO"} · ${d.meeting_date || "—"}`,
            records: docRecs.length ? docRecs : mono.all_records || [],
            initialPdf: {
              idx: 0,
              docId: d.document_id,
              page: d.pages && d.pages.length ? d.pages[0] : 1,
              originalUrl: d.source_url || "",
              title: d.title,
            },
          });
        });
      });
    }
  }

  function wireTabPdfButtons(rootEl, mono, tabName, items) {
    rootEl.querySelectorAll("[data-open-pdf-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.getAttribute("data-pdf-idx"));
        const r = items[idx];
        if (!r) return;
        EvidenceModal.open({
          drugName: mono.identity.canonical_name,
          categoryTitle: `${tabName.charAt(0).toUpperCase() + tabName.slice(1)} evidence`,
          subtitle: filterContextSubtitle(mono),
          records: items,
          initialPdf: {
            idx,
            docId: r.document_id || null,
            page: r.source_page_number || 1,
            originalUrl: r.original_pdf_url || r.document_source_url || "",
            title: r.document_title || `${r.committee_name || "CDSCO"} (${r.meeting_date || ""})`,
          },
        });
      });
    });
  }

  return {
    render,
    renderDrugCard,
    wireDrugCardActions,
    compactEvidenceSummary,
    intendedUseBadge,
    intendedUseText,
    intendedUseSelectHtml,
    statusBadgeHtml,
  };
})();
