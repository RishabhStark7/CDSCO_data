/* Dedicated Regulatory Drug Monograph Page (/drugs/{drug_id}) + Shared Drug Card & Intended-Use UI Helpers */

window.DrugMonographView = (() => {
  const esc = window.CDSCOCharts.esc;

  const INTENDED_USE_OPTIONS = [
    { value: "all", label: "All uses" },
    { value: "HUMAN", label: "Human" },
    { value: "VETERINARY", label: "Veterinary" },
    { value: "HUMAN_AND_VETERINARY", label: "Human & Veterinary" },
    { value: "UNSPECIFIED", label: "Unspecified" },
  ];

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

  function statusBadgeHtml(b) {
    if (!b) return "";
    const label = typeof b === "string" ? b : b.label || "";
    const tone = typeof b === "string" ? "" : b.tone || "";
    const cls = tone === "positive" ? "positive" : tone === "negative" ? "negative" : tone === "warn" ? "warn" : "";
    const tip = typeof b === "object" && b.scope_note ? ` title="${esc(b.scope_note)}"` : "";
    return `<span class="status-tag ${cls}"${tip}>${esc(label)}</span>`;
  }

  function renderDrugCard(card) {
    const uid = card.stable_uid || String(card.drug_id);
    const badges = (card.status_badges || []).slice(0, 4).map(statusBadgeHtml).join("");
    const dateSpan =
      card.earliest_event_date && card.latest_event_date
        ? card.earliest_event_date === card.latest_event_date
          ? card.latest_event_date
          : `${card.earliest_event_date} – ${card.latest_event_date}`
        : card.latest_event_date || card.earliest_event_date || "Date unclear";
    const bansCount = (card.prohibition_count || 0) + (card.restriction_count || 0);
    const exportXlsx = CDSCOApi.exportDrugUrl(uid, "xlsx");

    return `
      <article class="drug-card" data-open-monograph="${esc(uid)}">
        <div class="drug-card-head">
          <div style="min-width:0;flex:1;">
            <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
              <span class="type-pill ${card.is_fdc ? "type-fdc" : "type-single"}">
                ${card.is_fdc ? `FDC · ${card.ingredient_count} ingredients` : "Single ingredient"}
              </span>
              ${intendedUseBadge(card.intended_use_summary)}
              <span class="mono text-xs muted">${esc(uid)}</span>
            </div>
            <h3 class="drug-card-title">${esc(card.canonical_name)}</h3>
          </div>
          <div class="drug-card-rec-pill tabular">${(card.total_records || 0).toLocaleString()} record${card.total_records === 1 ? "" : "s"}</div>
        </div>

        <div class="badge-strip">${badges || `<span class="status-tag">Indexed</span>`}</div>

        <div class="drug-card-metrics tabular">
          <span><strong>${card.official_approval_count || 0}</strong> official approval${card.official_approval_count === 1 ? "" : "s"}</span>
          <span>&middot;</span>
          <span><strong>${card.committee_recommendation_count || 0}</strong> committee rec${card.committee_recommendation_count === 1 ? "" : "s"}</span>
          <span>&middot;</span>
          <span><strong>${bansCount}</strong> ban / restriction${bansCount === 1 ? "" : "s"}</span>
          <span>&middot;</span>
          <span><strong>${card.manufacturer_count || 0}</strong> manufacturer${card.manufacturer_count === 1 ? "" : "s"}</span>
          <span>&middot;</span>
          <span class="mono">${esc(dateSpan)}</span>
        </div>

        ${
          card.latest_committee_recommendation
            ? `<div class="drug-card-latest text-xs secondary">Latest committee: ${esc(card.latest_committee_recommendation)}</div>`
            : card.regulatory_summary_note
            ? `<div class="drug-card-latest text-xs secondary">${esc(card.regulatory_summary_note.slice(0, 180))}</div>`
            : ""
        }

        <div class="drug-card-foot" onclick="event.stopPropagation()">
          <div class="row-wrap" style="gap:6px;">
            <button class="btn btn-primary btn-xs" data-open-monograph="${esc(uid)}">View drug monograph</button>
            <button class="btn btn-outline btn-xs" data-open-monograph="${esc(uid)}" data-mono-tab="timeline">Timeline</button>
            <button class="btn btn-outline btn-xs" data-ask-drug="${esc(uid)}" data-ask-name="${esc(card.canonical_name)}">Ask assistant</button>
          </div>
          <a class="btn btn-outline btn-xs" href="${esc(exportXlsx)}">Export</a>
        </div>
      </article>
    `;
  }

  function wireDrugCardActions(rootEl) {
    rootEl.querySelectorAll("[data-open-monograph]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        const uid = el.getAttribute("data-open-monograph");
        const tab = el.getAttribute("data-mono-tab") || "overview";
        window.CDSCOApp.openDrugMonograph(uid, { tab });
      });
    });
    rootEl.querySelectorAll("[data-ask-drug]").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        window.CDSCOApp.openDrugAssistant(
          el.getAttribute("data-ask-drug"),
          el.getAttribute("data-ask-name") || ""
        );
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

  async function render(container, opts = {}) {
    if (opts && opts.drugId) state.drugId = opts.drugId;
    if (opts && opts.tab) state.activeTab = opts.tab;
    else if (opts && opts.resetTab) state.activeTab = "overview";
    if (opts && opts.intended_use !== undefined) state.intendedUse = opts.intended_use || "all";
    if (opts && opts.manufacturer !== undefined) state.manufacturer = opts.manufacturer || "";

    if (!state.drugId) {
      container.innerHTML = `<div class="card"><div class="muted">No drug selected. Return to Search to open a Regulatory Drug Monograph.</div></div>`;
      return;
    }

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

    const id = mono.identity;
    const ov = mono.overview;
    const uid = id.stable_uid;
    const exportParams = {
      intended_use: state.intendedUse === "all" ? "" : state.intendedUse,
      manufacturer: state.manufacturer,
      timeline_sort: state.timelineSort,
    };

    const pageTitle = document.getElementById("pageTitle");
    if (pageTitle) pageTitle.textContent = id.canonical_name;

    const iuCounts = id.intended_use_counts || {};
    const tabs = [
      { key: "overview", label: "Overview" },
      { key: "approvals", label: `Approvals (${(mono.approved_formulations || []).length})` },
      { key: "committees", label: `Committee decisions (${(mono.committee_decisions || []).length})` },
      { key: "restrictions", label: `Bans & restrictions (${(mono.bans_and_restrictions || []).length})` },
      { key: "timeline", label: `Timeline (${(mono.timeline || []).length})` },
      { key: "manufacturers", label: `Manufacturers (${(mono.manufacturers || []).length})` },
      { key: "documents", label: `Documents (${(mono.source_documents || []).length})` },
      { key: "related", label: `Related FDCs (${(mono.related_fdcs || []).length})` },
    ];

    container.innerHTML = `
      <div class="stack">
        <!-- Monograph Header -->
        <section class="card monograph-header">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-bottom:12px;">
            <button class="btn btn-outline btn-xs" id="monoBackBtn">&larr; Back to search</button>
            <div class="row-wrap" style="gap:6px;">
              <button class="btn btn-primary btn-sm" id="monoAskBtn">Ask assistant</button>
              <a class="btn btn-outline btn-sm" href="${esc(CDSCOApi.exportDrugUrl(uid, "xlsx", exportParams))}">Export Excel (9 sheets)</a>
              <a class="btn btn-outline btn-sm" href="${esc(CDSCOApi.exportDrugUrl(uid, "csv", exportParams))}">CSV</a>
              <a class="btn btn-outline btn-sm" href="${esc(CDSCOApi.exportDrugUrl(uid, "html", exportParams))}" target="_blank" rel="noopener noreferrer">Printable HTML</a>
            </div>
          </div>

          <div class="row-wrap" style="gap:8px;align-items:center;margin-bottom:6px;">
            <span class="type-pill ${id.is_fdc ? "type-fdc" : "type-single"}">
              ${id.is_fdc ? `Fixed-Dose Combination · ${id.ingredient_count} active ingredients` : "Single Ingredient"}
            </span>
            ${intendedUseBadge(id.intended_use_summary)}
            <span class="mono text-xs muted">${esc(uid)}</span>
          </div>

          <h2 class="monograph-title">${esc(id.canonical_name)}</h2>

          ${
            id.salt_forms && id.salt_forms.length
              ? `<div class="text-xs muted" style="margin-top:4px;">Salt forms documented: ${esc(id.salt_forms.join(" · "))}</div>`
              : ""
          }

          ${
            (id.component_roles || []).some((c) => c.component_role !== "ACTIVE_INGREDIENT" || c.role_review_required)
              ? `<div class="notice-well" style="margin-top:10px;padding:10px 14px;">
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

          <div class="badge-strip" style="margin-top:12px;">
            ${(ov.badges || []).map(statusBadgeHtml).join("") || `<span class="status-tag">Indexed</span>`}
          </div>

          <!-- Human vs. Veterinary Split + Scope-Aware Regulatory Summary -->
          <div class="scope-grid" style="margin-top:14px;">
            <div class="scope-box">
              <div class="field-label">Human regulatory status</div>
              <div class="text-sm" style="font-weight:500;">${esc(ov.human_status || "No records")}</div>
            </div>
            <div class="scope-box">
              <div class="field-label">Veterinary regulatory status</div>
              <div class="text-sm" style="font-weight:500;">${esc(ov.veterinary_status || "No records")}</div>
            </div>
          </div>

          <div class="notice-well" style="margin-top:12px;">
            <strong>Scope-aware regulatory assessment:</strong> ${esc(ov.regulatory_summary_note || "")}
          </div>

          <!-- Intended-Use & Active Manufacturer Filter Bar -->
          <div class="row-wrap" style="justify-content:space-between;align-items:center;margin-top:14px;padding-top:12px;border-top:1px solid var(--hairline);gap:10px;">
            <div class="tab-strip" id="monoIuBar">
              <button class="tab-chip ${state.intendedUse === "all" ? "active" : ""}" data-iu="all">All (${ov.all_records_total})</button>
              <button class="tab-chip ${state.intendedUse === "HUMAN" ? "active" : ""}" data-iu="HUMAN">Human (${(iuCounts.HUMAN || 0) + (iuCounts.HUMAN_AND_VETERINARY || 0)})</button>
              <button class="tab-chip ${state.intendedUse === "VETERINARY" ? "active" : ""}" data-iu="VETERINARY">Veterinary (${(iuCounts.VETERINARY || 0) + (iuCounts.HUMAN_AND_VETERINARY || 0)})</button>
              <button class="tab-chip ${state.intendedUse === "HUMAN_AND_VETERINARY" ? "active" : ""}" data-iu="HUMAN_AND_VETERINARY">Human &amp; Vet (${iuCounts.HUMAN_AND_VETERINARY || 0})</button>
              <button class="tab-chip ${state.intendedUse === "UNSPECIFIED" ? "active" : ""}" data-iu="UNSPECIFIED">Unspecified (${iuCounts.UNSPECIFIED || 0})</button>
            </div>
            ${
              state.manufacturer
                ? `<div class="row-wrap" style="gap:6px;align-items:center;">
                     <span class="status-tag warn">Manufacturer: ${esc(state.manufacturer)}</span>
                     <button class="btn btn-outline btn-xs" id="clearMfrFilterBtn">Clear</button>
                   </div>`
                : ""
            }
          </div>
        </section>

        <!-- 8 Monograph Navigation Tabs -->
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

    document.getElementById("monoBackBtn").addEventListener("click", () => {
      window.CDSCOApp.navigate("search");
    });
    document.getElementById("monoAskBtn").addEventListener("click", () => {
      window.CDSCOApp.openDrugAssistant(uid, id.canonical_name);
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
      btn.addEventListener("click", () => {
        state.activeTab = btn.getAttribute("data-tab") || "overview";
        document.querySelectorAll("#monoTabBar button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderActiveTab(mono, document.getElementById("monoTabContent"), container);
      });
    });

    renderActiveTab(mono, document.getElementById("monoTabContent"), container);
  }

  function renderActiveTab(mono, slot, rootContainer) {
    const tab = state.activeTab;
    const id = mono.identity;
    const ov = mono.overview;
    const counts = ov.counts || {};

    if (tab === "overview") {
      slot.innerHTML = `
        <div class="stack">
          <section class="stat-grid">
            <div class="stat-card">
              <div class="stat-label">Total regulatory records</div>
              <div class="stat-value">${(ov.filtered_records_total || 0).toLocaleString()}</div>
              <div class="stat-meta">Earliest: ${esc(ov.earliest_event_date || "—")} &middot; Latest: ${esc(ov.latest_event_date || "—")}</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Official CDSCO approvals</div>
              <div class="stat-value">${(counts.official_approvals || 0).toLocaleString()}</div>
              <div class="stat-meta">${counts.inferred_approvals || 0} additional clinical/PMS signal(s)</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Committee recommendations</div>
              <div class="stat-value">${(counts.committee_recommendations || 0).toLocaleString()}</div>
              <div class="stat-meta">${counts.rejections || 0} specific proposal rejection(s)</div>
            </div>
            <div class="stat-card">
              <div class="stat-label">Bans, restrictions &amp; safety</div>
              <div class="stat-value">${((counts.prohibitions || 0) + (counts.restrictions || 0)).toLocaleString()}</div>
              <div class="stat-meta">${counts.prohibitions || 0} Sec. 26A ban(s) &middot; ${counts.restrictions || 0} restriction/ADR order(s)</div>
            </div>
          </section>

          <div class="grid-2">
            <div class="card card-compact">
              <h3 class="section-title" style="margin-bottom:10px;">Canonical composition &amp; identity</h3>
              <div class="kv-list text-sm">
                <div><span class="muted">Canonical name:</span> <strong>${esc(id.canonical_name)}</strong></div>
                <div><span class="muted">Active ingredients (${id.ingredient_count}):</span> ${esc((id.ingredients || []).join(", "))}</div>
                <div><span class="muted">Salt forms preserved:</span> ${esc((id.salt_forms || []).join(", ") || "None documented")}</div>
                <div><span class="muted">Synonyms / aliases:</span> ${esc((id.synonyms || []).join(", ") || "None documented")}</div>
                <div><span class="muted">Unique manufacturers:</span> ${ov.unique_manufacturers_count}</div>
                <div><span class="muted">Deduplicated source PDFs:</span> ${ov.unique_documents_count}</div>
              </div>
            </div>

            <div class="card card-compact">
              <h3 class="section-title" style="margin-bottom:10px;">Published source name variants (${(id.published_names || []).length})</h3>
              <div class="stack-sm" style="max-height:220px;overflow-y:auto;">
                ${
                  (id.published_names || []).length
                    ? id.published_names.map((n) => `<div class="text-xs secondary" style="padding:4px 8px;background:var(--bg-raised);border-radius:6px;">${esc(n)}</div>`).join("")
                    : `<div class="text-xs muted">No name variants recorded.</div>`
                }
              </div>
            </div>
          </div>
        </div>
      `;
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
              (a) => `
            <details class="card card-compact expandable-row">
              <summary class="exp-summary">
                <div style="min-width:0;flex:1;">
                  <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                    <span class="status-tag positive">${esc(a.approval_type || a.approval_basis)}</span>
                    ${intendedUseBadge(a.intended_use_category, a.target_species)}
                    <span class="mono text-xs muted">${esc(a.meeting_date || "Date unclear")}</span>
                  </div>
                  <div style="font-weight:500;">${esc(a.drug_name || id.canonical_name)}</div>
                  <div class="text-xs muted" style="margin-top:2px;">
                    ${esc([a.strength, a.ingredient_ratio ? `Ratio ${a.ingredient_ratio}` : "", a.dosage_form, a.route, a.release_characteristics, a.manufacturer_name].filter(Boolean).join(" · ") || a.committee_name || "")}
                  </div>
                  ${a.indication ? `<div class="text-xs secondary" style="margin-top:4px;"><strong>Indication:</strong> ${esc(a.indication)}</div>` : ""}
                </div>
                <span class="text-xs muted">Expand &#9662;</span>
              </summary>
              <div class="exp-body">
                <div class="text-sm secondary" style="white-space:pre-wrap;margin-bottom:10px;">${esc(a.exact_recommendation || "")}</div>
                <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                  <div class="text-xs muted">${esc(a.document_title || "")}${a.source_page_number ? ` · Page ${a.source_page_number}` : ""}</div>
                  <div class="row-wrap" style="gap:6px;">
                    <button class="btn btn-outline btn-xs" data-open-dec="${a.decision_id}">Full record</button>
                    ${a.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(a.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Source PDF</a>` : ""}
                  </div>
                </div>
              </div>
            </details>`
            )
            .join("")}
        </div>`;
      wireDecisionButtons(slot);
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
            .map((c) => {
              const clsLow = (c.decision_classification || "").toLowerCase();
              const clsTone = clsLow.includes("not recommended") || clsLow.includes("prohibition") ? "negative" : clsLow.includes("recommended") ? "positive" : "warn";
              return `
              <details class="card card-compact expandable-row">
                <summary class="exp-summary">
                  <div style="min-width:0;flex:1;">
                    <div class="row-wrap" style="gap:6px;align-items:center;margin-bottom:4px;">
                      <span class="status-tag ${clsTone}">${esc(c.decision_classification || "Recorded")}</span>
                      ${intendedUseBadge(c.intended_use_category, c.target_species)}
                      <span class="mono text-xs muted">${esc(c.meeting_date || "Date unclear")}</span>
                      <span class="text-xs muted">${esc(c.subdivision_name || c.committee_name || "")}</span>
                    </div>
                    <div style="font-weight:500;">${esc(c.manufacturer_name || "Applicant not specified")} <span class="text-xs muted" style="font-weight:400;">· ${esc(c.drug_name || "")}</span></div>
                    <div class="text-xs secondary" style="margin-top:4px;">${esc((c.recommendation_summary || c.exact_recommendation || "").slice(0, 210))}</div>
                  </div>
                  <span class="text-xs muted">Expand &#9662;</span>
                </summary>
                <div class="exp-body">
                  ${c.proposal_description ? `<div class="text-xs muted" style="margin-bottom:8px;"><strong>Proposal:</strong> ${esc(c.proposal_description)}</div>` : ""}
                  <div class="text-sm secondary" style="white-space:pre-wrap;margin-bottom:10px;">${esc(c.exact_recommendation || "")}</div>
                  ${c.intended_use_evidence ? `<div class="text-xs muted" style="margin-bottom:8px;"><strong>Intended-use evidence (${esc(c.intended_use_confidence || "")}):</strong> ${esc(c.intended_use_evidence)}</div>` : ""}
                  <div class="row-wrap" style="justify-content:space-between;align-items:center;">
                    <div class="text-xs muted">${esc(c.verified_regulatory_status || "")}${c.source_page_number ? ` · Page ${c.source_page_number}` : ""}</div>
                    <div class="row-wrap" style="gap:6px;">
                      <button class="btn btn-outline btn-xs" data-open-dec="${c.decision_id}">Full record</button>
                      ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Source PDF</a>` : ""}
                    </div>
                  </div>
                </div>
              </details>`;
            })
            .join("")}
        </div>`;
      wireDecisionButtons(slot);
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
              (b) => `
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
                    <button class="btn btn-outline btn-xs" data-open-dec="${b.decision_id}">Full record</button>
                    ${b.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(b.original_pdf_url)}" target="_blank" rel="noopener noreferrer">Source PDF</a>` : ""}
                  </div>
                </div>
              </div>
            </details>`
            )
            .join("")}
        </div>`;
      wireDecisionButtons(slot);
      return;
    }

    if (tab === "timeline") {
      const events = mono.timeline || [];
      slot.innerHTML = `
        <div class="stack-sm">
          <div class="row-wrap" style="justify-content:space-between;align-items:center;">
            <div class="text-xs muted">${events.length} chronological event(s)</div>
            <div class="segmented" id="monoTlSortSwitch">
              <button class="seg-btn ${state.timelineSort === "newest" ? "active" : ""}" data-tlsort="newest">Newest first</button>
              <button class="seg-btn ${state.timelineSort === "oldest" ? "active" : ""}" data-tlsort="oldest">Oldest first</button>
            </div>
          </div>
          ${
            !events.length
              ? `<div class="card"><div class="muted text-sm">No timeline events match the current filter.</div></div>`
              : `<div class="timeline-list">
                  ${events
                    .map((ev) => {
                      const isRef = ev.event_type === "historical_reference";
                      const st = OverviewView.shortStatusLabel(ev);
                      return `
                        <div class="timeline-item ${isRef ? "hist-ref" : ""}">
                          <div class="timeline-dot"></div>
                          <div class="row-wrap" style="justify-content:space-between;margin-bottom:6px;">
                            <div class="row-wrap" style="gap:6px;align-items:center;">
                              <span class="mono text-xs" style="color:var(--text-primary);">${esc(ev.meeting_date || "Date unclear")}</span>
                              <span class="text-xs muted">&middot; ${esc(ev.subdivision_name || ev.committee_name || "CDSCO")}</span>
                              ${intendedUseBadge(ev.intended_use_category, ev.target_species)}
                              ${isRef ? `<span class="text-xs muted">&middot; Cited historical meeting</span>` : ""}
                            </div>
                            <span class="status-tag ${st.cls}">${esc(st.text)}</span>
                          </div>
                          <div style="font-weight:500;margin-bottom:4px;">
                            ${esc(ev.drug_name || id.canonical_name)}
                            ${ev.manufacturer_name ? `<span class="text-xs muted" style="font-weight:400;"> &middot; ${esc(ev.manufacturer_name)}</span>` : ""}
                          </div>
                          <details>
                            <summary class="text-sm secondary" style="cursor:pointer;">${esc((ev.recommendation_summary || ev.exact_recommendation || "").slice(0, 220))}</summary>
                            <div class="text-sm secondary" style="white-space:pre-wrap;margin-top:8px;padding-top:8px;border-top:1px solid var(--hairline);">${esc(ev.exact_recommendation || "")}</div>
                          </details>
                          <div class="row-wrap" style="justify-content:flex-end;margin-top:8px;gap:6px;">
                            ${ev.decision_id ? `<button class="btn btn-outline btn-xs" data-open-dec="${ev.decision_id}">Details</button>` : ""}
                            ${ev.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(ev.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF${ev.source_page_number ? ` p.${ev.source_page_number}` : ""}</a>` : ""}
                          </div>
                        </div>`;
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
      wireDecisionButtons(slot);
      return;
    }

    if (tab === "manufacturers") {
      const mfrs = mono.manufacturers || [];
      if (!mfrs.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No manufacturer/applicant names are documented in the indexed records for this drug.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="card card-compact">
          <div class="text-xs muted" style="margin-bottom:10px;">Click any manufacturer row to filter this entire drug monograph by that applicant.</div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Manufacturer / Applicant</th>
                  <th style="text-align:right;">Submissions</th>
                  <th>Date Range</th>
                  <th>Outcomes</th>
                  <th>Intended Use</th>
                </tr>
              </thead>
              <tbody>
                ${mfrs
                  .map(
                    (m) => `
                  <tr class="clickable-row ${state.manufacturer === m.manufacturer_name ? "selected-row" : ""}" data-filter-mfr="${esc(m.manufacturer_name)}">
                    <td style="font-weight:500;">${esc(m.manufacturer_name)}</td>
                    <td class="col-num">${m.submission_count}</td>
                    <td class="col-date">${esc(m.earliest_date || "—")} – ${esc(m.latest_date || "—")}</td>
                    <td class="text-xs secondary">${esc(Object.entries(m.outcomes || {}).map(([k, v]) => `${k} (${v})`).join(", "))}</td>
                    <td>${(m.intended_uses || []).map((u) => intendedUseBadge(u)).join(" ")}</td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;
      slot.querySelectorAll("[data-filter-mfr]").forEach((tr) => {
        tr.addEventListener("click", () => {
          const name = tr.getAttribute("data-filter-mfr") || "";
          state.manufacturer = state.manufacturer === name ? "" : name;
          render(rootContainer);
        });
      });
      return;
    }

    if (tab === "documents") {
      const docs = mono.source_documents || [];
      if (!docs.length) {
        slot.innerHTML = `<div class="card"><div class="muted text-sm">No source documents linked under the current filter.</div></div>`;
        return;
      }
      slot.innerHTML = `
        <div class="card card-compact">
          <div class="text-xs muted" style="margin-bottom:10px;">Deduplicated unique CDSCO source PDFs referencing ${esc(id.canonical_name)}.</div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Document Title</th>
                  <th>Committee</th>
                  <th>Date</th>
                  <th>Doc Intended Use</th>
                  <th style="text-align:right;">Records</th>
                  <th>Pages</th>
                  <th style="text-align:right;">Files</th>
                </tr>
              </thead>
              <tbody>
                ${docs
                  .map(
                    (doc) => `
                  <tr>
                    <td style="font-weight:500;">${esc(doc.title)}</td>
                    <td class="text-xs secondary">${esc(doc.committee_code || doc.committee_name || "—")}</td>
                    <td class="col-date">${esc(doc.meeting_date || "—")}</td>
                    <td>${intendedUseBadge(doc.document_intended_use_summary)}</td>
                    <td class="col-num">${doc.record_count}</td>
                    <td class="mono text-xs">${esc((doc.pages || []).map((p) => `p.${p}`).join(", ") || "—")}</td>
                    <td style="text-align:right;white-space:nowrap;">
                      <div class="row-wrap" style="justify-content:flex-end;gap:6px;">
                        ${doc.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(doc.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO PDF</a>` : ""}
                        ${doc.local_pdf_url ? `<a class="btn btn-primary btn-xs" href="${esc(doc.local_pdf_url)}" target="_blank">Local</a>` : ""}
                      </div>
                    </td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;
      return;
    }

    if (tab === "related") {
      const rel = mono.related_fdcs || [];
      const subtitle = id.is_fdc
        ? `Larger fixed-dose combinations containing ALL ${id.ingredient_count} active ingredients of ${id.canonical_name} (partial overlaps excluded).`
        : `Fixed-dose combinations containing ${id.canonical_name}.`;
      if (!rel.length) {
        slot.innerHTML = `
          <div class="card">
            <div class="text-xs muted" style="margin-bottom:6px;">${esc(subtitle)}</div>
            <div class="muted text-sm">No related larger combinations found in the indexed database.</div>
          </div>`;
        return;
      }
      slot.innerHTML = `
        <div class="stack-sm">
          <div class="text-xs muted">${esc(subtitle)}</div>
          <div class="decision-grid">
            ${rel
              .map(
                (r) => `
              <article class="drug-card" data-open-monograph="${esc(r.stable_uid)}">
                <div class="drug-card-head">
                  <div style="min-width:0;flex:1;">
                    <div class="row-wrap" style="gap:6px;margin-bottom:4px;">
                      <span class="type-pill type-fdc">FDC · ${r.ingredient_count} ingredients (+${r.additional_ingredient_count})</span>
                      ${intendedUseBadge(r.intended_use_summary)}
                    </div>
                    <h3 class="drug-card-title">${esc(r.canonical_name)}</h3>
                  </div>
                  <div class="drug-card-rec-pill tabular">${r.total_records} record${r.total_records === 1 ? "" : "s"}</div>
                </div>
                <div class="badge-strip">${(r.status_badges || []).slice(0, 3).map(statusBadgeHtml).join("")}</div>
                <div class="drug-card-foot" onclick="event.stopPropagation()">
                  <button class="btn btn-primary btn-xs" data-open-monograph="${esc(r.stable_uid)}">Open monograph</button>
                  <span class="mono text-xs muted">${esc(r.latest_event_date || "—")}</span>
                </div>
              </article>`
              )
              .join("")}
          </div>
        </div>`;
      wireDrugCardActions(slot);
    }
  }

  function wireDecisionButtons(el) {
    el.querySelectorAll("[data-open-dec]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-open-dec")));
      });
    });
  }

  return {
    render,
    renderDrugCard,
    wireDrugCardActions,
    intendedUseBadge,
    intendedUseSelectHtml,
    statusBadgeHtml,
  };
})();
