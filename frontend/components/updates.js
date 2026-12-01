/* Sync and Settings — Local Archive (Committee Minutes + Approved New Drugs) & Preferences */

window.UpdatesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading sync and settings</div>`;
    const [updStatus, syncHist, rq, settingsData] = await Promise.all([
      CDSCOApi.getUpdateStatus(),
      CDSCOApi.getSyncHistory(),
      CDSCOApi.getReviewQueue("pending"),
      CDSCOApi.getSettings(),
    ]);

    const p = settingsData.preferences || {};
    const d = settingsData.diagnostics || {};
    const ad = updStatus.approved_drugs_archive || {
      total_discovered: 0,
      total_extracted: 0,
      remaining: 0,
      progress_percent: 0,
      total_records: 0,
      single_salts: 0,
      fdcs: 0,
      source_url: "https://cdsco.gov.in/opencms/opencms/en/Approval_new/Approved-New-Drugs/",
    };
    const rs = updStatus.restrictions_archive || {
      total_discovered: 0,
      total_extracted: 0,
      remaining: 0,
      progress_percent: 0,
      total_records: 0,
      banned_sale: 0,
      restricted_use: 0,
      adr_safety: 0,
      source_url: "https://cdsco.gov.in/opencms/opencms/en/Drugs/FDC/",
    };

    container.innerHTML = `
      <div class="stack">
        <!-- Local Archive (Committee Minutes + Approved New Drugs Salt/FDC Processing) -->
        <div class="card">
          <div class="section-head" style="margin-bottom:12px;">
            <h2 class="section-title">Local archive</h2>
            <span id="updLiveCounts" class="mono muted">
              ${(updStatus.total_extracted || 0).toLocaleString()} / ${(updStatus.total_discovered || 0).toLocaleString()} PDFs
            </span>
          </div>

          <div class="progress-well" style="margin-bottom:12px;">
            <div id="updProgressBar" class="progress-fill" style="width:${Math.min(100, updStatus.progress_percent || 0)}%;"></div>
          </div>

          <div id="updLiveMsg" class="text-xs muted" style="margin-bottom:16px;">${esc(updStatus.message)}</div>

          <div class="row-wrap" style="gap:8px;">
            ${
              updStatus.status === "running"
                ? `<button class="btn btn-outline btn-sm" id="pauseUpdateBtn">Pause</button>`
                : `<button class="btn btn-primary btn-sm" id="extractAllRemainingBtn">${updStatus.initial_backfill_completed ? "Check new PDFs" : "Resume download"}</button>`
            }
            <button class="btn btn-outline btn-sm" id="runFullUpdateBtn">Sync all sources</button>
            ${
              (updStatus.total_failed || 0) > 0 && updStatus.status !== "running"
                ? `<button class="btn btn-outline btn-sm" id="retryFailedBtn">Retry ${updStatus.total_failed} failed</button>`
                : ""
            }
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Export Excel</a>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", {})}">Export CSV</a>
          </div>

          <!-- Dedicated Official CDSCO Approved New Drugs (Single Salts & FDCs) Processing Section -->
          <div style="margin-top:20px;padding-top:20px;border-top:1px solid var(--hairline);">
            <div class="section-head" style="margin-bottom:8px;">
              <div>
                <div style="font-size:14px;font-weight:500;color:var(--text-primary);">Approved new drugs (salts and FDCs)</div>
                <div id="adLiveMeta" class="text-xs muted tabular" style="margin-top:2px;">
                  ${ad.total_records.toLocaleString()} records &middot; ${ad.single_salts.toLocaleString()} single salts &middot; ${ad.fdcs.toLocaleString()} FDCs
                </div>
              </div>
              <span id="adLiveCounts" class="mono muted">
                ${ad.total_extracted.toLocaleString()} / ${ad.total_discovered.toLocaleString()} PDFs
              </span>
            </div>

            <div class="progress-well" style="margin-bottom:12px;">
              <div id="adProgressBar" class="progress-fill" style="width:${Math.min(100, ad.progress_percent || 0)}%;background:var(--sem-positive);"></div>
            </div>

            <div class="row-wrap" style="gap:8px;">
              <button class="btn btn-outline btn-sm" id="syncApprovedDrugsBtn">Sync approved drugs</button>
              <a class="btn btn-outline btn-sm" href="/api/export/approved/xlsx?signal=official_approved">Export approved Excel</a>
              <a class="btn btn-ghost btn-sm" href="${esc(ad.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO source page</a>
            </div>
          </div>

          <!-- Dedicated CDSCO Banned Drugs (Sec. 26A), Gazette Restrictions & ADR Safety Alerts Section -->
          <div style="margin-top:20px;padding-top:20px;border-top:1px solid var(--hairline);">
            <div class="section-head" style="margin-bottom:8px;">
              <div>
                <div style="font-size:14px;font-weight:500;color:var(--text-primary);">Bans and regulatory restrictions (Sec. 26A, Gazette and ADR)</div>
                <div id="rsLiveMeta" class="text-xs muted tabular" style="margin-top:2px;">
                  ${rs.total_records.toLocaleString()} records &middot; ${rs.banned_sale.toLocaleString()} banned for sale &middot; ${rs.restricted_use.toLocaleString()} restricted &middot; ${rs.adr_safety.toLocaleString()} ADR alerts
                </div>
              </div>
              <span id="rsLiveCounts" class="mono muted">
                ${rs.total_extracted.toLocaleString()} / ${rs.total_discovered.toLocaleString()} sources
              </span>
            </div>

            <div class="progress-well" style="margin-bottom:12px;">
              <div id="rsProgressBar" class="progress-fill" style="width:${Math.min(100, rs.progress_percent || 0)}%;background:var(--sem-negative);"></div>
            </div>

            <div class="row-wrap" style="gap:8px;">
              <button class="btn btn-outline btn-sm" id="syncRestrictionsBtn">Sync bans and restrictions</button>
              <a class="btn btn-outline btn-sm" href="/api/export/restrictions/xlsx">Export bans Excel</a>
              <a class="btn btn-ghost btn-sm" href="${esc(rs.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO FDC / ban portal</a>
            </div>
          </div>

          <div id="updateActionFeedback" class="text-xs" style="margin-top:12px;"></div>
        </div>

        <div class="card">
          <h2 class="section-title" style="margin-bottom:16px;">Preferences</h2>
          <div class="grid-2" style="margin-bottom:16px;">
            <div>
              <label class="field-label">Local AI model</label>
              <input type="text" id="prefOllamaModel" class="input" value="${esc(p.ollama_model || "qwen2.5:1.5b")}" />
            </div>
            <div>
              <label class="field-label">Ollama URL</label>
              <input type="text" id="prefOllamaUrl" class="input" value="${esc(p.ollama_base_url || "http://127.0.0.1:11434")}" />
            </div>
            <div>
              <label class="field-label">Check updates on launch</label>
              <select id="prefAutoUpdate" class="select">
                <option value="true" ${p.auto_update_on_startup === "true" ? "selected" : ""}>Enabled</option>
                <option value="false" ${p.auto_update_on_startup === "false" ? "selected" : ""}>Disabled</option>
              </select>
            </div>
            <div>
              <label class="field-label">Parallel downloads</label>
              <input type="number" id="prefConcurrency" class="input" value="${esc(p.download_concurrency || "4")}" min="1" max="8" />
            </div>
          </div>
          <div class="row-wrap">
            <button class="btn btn-primary btn-sm" id="savePrefsBtn">Save</button>
            <span id="savePrefsMsg" class="text-xs"></span>
          </div>
        </div>

        ${
          rq.items.length > 0
            ? `
          <details class="soft-fold">
            <summary>Review queue</summary>
            <div class="table-wrap" style="margin-top:16px;">
              <table class="data-table">
                <thead>
                  <tr><th>Drug</th><th>Committee</th><th>Date</th><th style="text-align:right;">Action</th></tr>
                </thead>
                <tbody>
                  ${rq.items
                    .slice(0, 20)
                    .map(
                      (item) => `
                    <tr>
                      <td style="font-weight:500;">${esc(item.drug_name || "Record")}</td>
                      <td class="text-xs secondary">${esc(item.committee_name)}</td>
                      <td class="col-date">${esc(item.meeting_date || "—")}</td>
                      <td style="text-align:right;white-space:nowrap;">
                        <button class="btn btn-outline btn-xs" data-review-edit="${item.decision_id}">Edit</button>
                        <button class="btn btn-primary btn-xs" data-review-approve="${item.decision_id}">Verify</button>
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </details>`
            : ""
        }

        <details class="soft-fold">
          <summary>Advanced diagnostics and packaging</summary>
          <div class="stack" style="margin-top:16px;gap:16px;">
            <div class="row-wrap" style="gap:8px;">
              <select id="batchYearSelect" class="select" style="width:132px;">
                <option value="">All years</option>
                <option value="2026">2026</option>
                <option value="2025">2025</option>
                <option value="2024">2024</option>
                <option value="2023">2023</option>
                <option value="2022">2022</option>
              </select>
              <button class="btn btn-outline btn-sm" id="extractSecYearBtn">Prioritize SEC year</button>
              <button class="btn btn-outline btn-sm" id="runSyncOnlyBtn">Check shared release</button>
            </div>

            <div class="detail-grid" style="margin-bottom:0;">
              <div class="detail-kv"><div class="k">Database</div><div class="v mono">${esc(d.database_path || "")}</div></div>
              <div class="detail-kv"><div class="k">PDF folder</div><div class="v mono">${esc(d.pdf_archive_dir || "")}</div></div>
              <div class="detail-kv"><div class="k">Local AI</div><div class="v">${d.ollama && d.ollama.available ? `Online (${esc(d.ollama.configured_model)})` : "Offline"}</div></div>
              <div class="detail-kv"><div class="k">OCR</div><div class="v">${d.tesseract_available ? "Available" : "Unavailable"}</div></div>
            </div>

            <div class="row-wrap">
              <select id="pubType" class="select" style="width:168px;">
                <option value="snapshot">Full snapshot ZIP</option>
                <option value="incremental">Incremental ZIP</option>
              </select>
              <input type="text" id="pubVersion" class="input" style="width:100px;" value="v1" />
              <label class="text-xs secondary" style="display:flex;align-items:center;gap:6px;">
                <input type="checkbox" id="pubIncludeLocal" checked /> Include local
              </label>
              <button class="btn btn-outline btn-sm" id="buildPkgBtn">Build package</button>
            </div>
            <div id="pubOutput" class="text-xs"></div>
          </div>
        </details>
      </div>
    `;

    const fbEl = document.getElementById("updateActionFeedback");
    async function runBtnAction(btn, fn) {
      if (!btn) return;
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Working";
      try {
        const res = await fn();
        if (fbEl && res && res.message) {
          fbEl.innerHTML = `<span style="color:var(--sem-positive);">${esc(res.message)}</span>`;
        }
        window.CDSCOApp.pollUpdateStatus();
        setTimeout(() => render(container), 450);
      } catch (err) {
        btn.disabled = false;
        btn.textContent = orig;
        if (fbEl) fbEl.innerHTML = `<span style="color:var(--sem-negative);">${esc(err.message)}</span>`;
      }
    }

    document.getElementById("runFullUpdateBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () => CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true }))
    );

    document.getElementById("syncApprovedDrugsBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () =>
        CDSCOApi.triggerUpdate({ run_sync: false, run_scrape: true, committee_codes: ["APPROVED_DRUGS"] })
      )
    );

    document.getElementById("syncRestrictionsBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () => CDSCOApi.syncRestrictions())
    );

    const pauseBtn = document.getElementById("pauseUpdateBtn");
    if (pauseBtn) pauseBtn.addEventListener("click", (e) => runBtnAction(e.currentTarget, () => CDSCOApi.pauseUpdate()));

    const retryFailedBtn = document.getElementById("retryFailedBtn");
    if (retryFailedBtn) {
      retryFailedBtn.addEventListener("click", (e) =>
        runBtnAction(e.currentTarget, () => CDSCOApi.processPending({ limit: 0, include_failed: true }))
      );
    }

    const resumeBtn = document.getElementById("extractAllRemainingBtn");
    if (resumeBtn) {
      resumeBtn.addEventListener("click", (e) =>
        runBtnAction(e.currentTarget, () =>
          updStatus.initial_backfill_completed
            ? CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true })
            : CDSCOApi.processPending({ limit: 0 })
        )
      );
    }

    document.getElementById("extractSecYearBtn").addEventListener("click", (e) => {
      const yr = document.getElementById("batchYearSelect").value || null;
      return runBtnAction(e.currentTarget, () => CDSCOApi.processPending({ committee_codes: ["SEC"], limit: 0, year: yr }));
    });
    document.getElementById("runSyncOnlyBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () => CDSCOApi.checkSync())
    );

    container.querySelectorAll("[data-review-edit]").forEach((btn) => {
      btn.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-review-edit")), () => render(container)));
    });
    container.querySelectorAll("[data-review-approve]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await CDSCOApi.verifyDecision(Number(btn.getAttribute("data-review-approve")), { status: "Verified", notes: "Verified" });
        render(container);
      });
    });

    document.getElementById("savePrefsBtn").addEventListener("click", async () => {
      const msg = document.getElementById("savePrefsMsg");
      msg.textContent = "Saving";
      try {
        await CDSCOApi.saveSettings({
          ollama_base_url: document.getElementById("prefOllamaUrl").value.trim(),
          ollama_model: document.getElementById("prefOllamaModel").value.trim(),
          auto_update_on_startup: document.getElementById("prefAutoUpdate").value,
          download_concurrency: document.getElementById("prefConcurrency").value.trim(),
        });
        msg.innerHTML = `<span style="color:var(--sem-positive);">Saved</span>`;
      } catch (err) {
        msg.innerHTML = `<span style="color:var(--sem-negative);">${esc(err.message)}</span>`;
      }
    });

    document.getElementById("buildPkgBtn").addEventListener("click", async () => {
      const outEl = document.getElementById("pubOutput");
      outEl.textContent = "Building";
      try {
        const res = await CDSCOApi.publishPackage({
          package_type: document.getElementById("pubType").value,
          version: document.getElementById("pubVersion").value.trim() || "v1",
          include_unverified: document.getElementById("pubIncludeLocal").checked,
        });
        outEl.innerHTML = `<div class="notice-well mono">${esc(res.zip_path)}</div>`;
      } catch (err) {
        outEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });
  }

  function updateLiveBar(st) {
    const msg = document.getElementById("updLiveMsg");
    const bar = document.getElementById("updProgressBar");
    const counts = document.getElementById("updLiveCounts");
    if (bar && counts) {
      if (msg) msg.textContent = st.message || "";
      bar.style.width = `${Math.min(100, st.progress_percent || 0)}%`;
      counts.textContent = `${(st.total_extracted || 0).toLocaleString()} / ${(st.total_discovered || 0).toLocaleString()} PDFs`;
    }
    const ad = st.approved_drugs_archive;
    if (ad) {
      const adBar = document.getElementById("adProgressBar");
      const adCounts = document.getElementById("adLiveCounts");
      const adMeta = document.getElementById("adLiveMeta");
      if (adBar) adBar.style.width = `${Math.min(100, ad.progress_percent || 0)}%`;
      if (adCounts) adCounts.textContent = `${(ad.total_extracted || 0).toLocaleString()} / ${(ad.total_discovered || 0).toLocaleString()} PDFs`;
      if (adMeta) adMeta.textContent = `${(ad.total_records || 0).toLocaleString()} records · ${(ad.single_salts || 0).toLocaleString()} single salts · ${(ad.fdcs || 0).toLocaleString()} FDCs`;
    }
    const rs = st.restrictions_archive;
    if (rs) {
      const rsBar = document.getElementById("rsProgressBar");
      const rsCounts = document.getElementById("rsLiveCounts");
      const rsMeta = document.getElementById("rsLiveMeta");
      if (rsBar) rsBar.style.width = `${Math.min(100, rs.progress_percent || 0)}%`;
      if (rsCounts) rsCounts.textContent = `${(rs.total_extracted || 0).toLocaleString()} / ${(rs.total_discovered || 0).toLocaleString()} sources`;
      if (rsMeta) rsMeta.textContent = `${(rs.total_records || 0).toLocaleString()} records · ${(rs.banned_sale || 0).toLocaleString()} banned for sale · ${(rs.restricted_use || 0).toLocaleString()} restricted · ${(rs.adr_safety || 0).toLocaleString()} ADR alerts`;
    }
  }

  return { render, updateLiveBar };
})();
