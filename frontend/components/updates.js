/* Sync & Settings View — Clean Local Archive, Review Queue, Preferences & Collapsed Advanced Tools */

window.UpdatesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading sync &amp; settings...</div>`;
    const [updStatus, syncHist, rq, settingsData] = await Promise.all([
      CDSCOApi.getUpdateStatus(),
      CDSCOApi.getSyncHistory(),
      CDSCOApi.getReviewQueue("pending"),
      CDSCOApi.getSettings(),
    ]);

    const p = settingsData.preferences || {};
    const d = settingsData.diagnostics || {};

    container.innerHTML = `
      <div class="stack">
        <!-- 1. Local Archive & Sync Card (Clean, Single Clear Primary Action) -->
        <div class="card">
          <div class="section-head" style="margin-bottom:10px;">
            <div>
              <h2 class="section-title">Local CDSCO Archive</h2>
              <p class="section-sub" id="updLiveMsg">${esc(updStatus.message)}</p>
            </div>
            <span id="updStatusBadge" class="badge ${updStatus.status === "running" ? "badge-teal" : updStatus.status === "paused" ? "badge-amber" : "badge-green"}">${esc(updStatus.status)}</span>
          </div>

          <div class="progress-well" style="margin-bottom:10px;">
            <div id="updProgressBar" class="progress-fill" style="width:${Math.min(100, updStatus.progress_percent || 0)}%;"></div>
          </div>

          <div id="updLiveCounts" class="text-xs muted" style="margin-bottom:18px;">
            <strong style="color:var(--ink-900);">${updStatus.total_extracted || 0} / ${updStatus.total_discovered || 0} PDFs (${updStatus.progress_percent || 0}%)</strong>
            &middot; Remaining: <strong style="color:var(--ink-900);">${updStatus.remaining_to_download || 0}</strong>
            ${updStatus.total_failed ? `&middot; Failed: ${updStatus.total_failed}` : ""}
            &middot; ${updStatus.initial_backfill_completed ? "Incremental updates active" : "One-time download in progress"}
          </div>

          <div class="row-wrap" style="gap:10px;">
            ${
              updStatus.status === "running"
                ? `<button class="btn btn-amber btn-sm" id="pauseUpdateBtn">Pause Download</button>`
                : `<button class="btn btn-primary btn-sm" id="extractAllRemainingBtn">${updStatus.initial_backfill_completed ? "Check New CDSCO PDFs" : "Resume Download"}</button>`
            }
            <button class="btn btn-outline btn-sm" id="runFullUpdateBtn">Check for Updates</button>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Export Master Excel</a>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", {})}">Export CSV</a>
          </div>
          <div id="updateActionFeedback" class="text-xs" style="margin-top:10px;"></div>
        </div>

        <!-- 2. Flagged Records Needing Quick Verification (Only shown if > 0) -->
        ${
          rq.items.length > 0
            ? `
          <div class="card">
            <div class="section-head" style="margin-bottom:12px;">
              <div>
                <h2 class="section-title">Needs Review (${rq.total})</h2>
                <p class="section-sub">Records extracted with low confidence or missing fields</p>
              </div>
            </div>
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr><th>Drug / Product</th><th>Committee &amp; Date</th><th>Note</th><th>Actions</th></tr>
                </thead>
                <tbody>
                  ${rq.items
                    .slice(0, 20)
                    .map(
                      (item) => `
                    <tr>
                      <td>
                        <strong>${esc(item.drug_name || "Missing Drug")}</strong>
                        <div class="text-xs muted">${esc(item.manufacturer_name || "—")}</div>
                      </td>
                      <td>${esc(item.committee_name)}<div class="text-xs muted">${esc(item.meeting_date || "—")}</div></td>
                      <td class="text-xs muted">${esc(item.reason)}</td>
                      <td style="white-space:nowrap;">
                        <button class="btn btn-outline btn-xs" data-review-edit="${item.decision_id}">Edit</button>
                        <button class="btn btn-green btn-xs" data-review-approve="${item.decision_id}">Verify</button>
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>`
            : ""
        }

        <!-- 3. Local AI & Sync Preferences -->
        <div class="card">
          <div class="section-head" style="margin-bottom:14px;">
            <div>
              <h2 class="section-title">AI &amp; Sync Preferences</h2>
              <p class="section-sub">
                Local AI: <strong style="color:var(--ink-900);">${d.ollama && d.ollama.available ? `Running (${esc(d.ollama.configured_model)})` : "Offline"}</strong>
                &middot; OCR: <strong style="color:var(--ink-900);">${d.tesseract_available ? "Available" : "Not found"}</strong>
              </p>
            </div>
          </div>
          <div class="grid-2" style="margin-bottom:16px;">
            <div>
              <label class="field-label">Local Ollama Model</label>
              <input type="text" id="prefOllamaModel" class="input" value="${esc(p.ollama_model || "qwen2.5:1.5b")}" placeholder="e.g. qwen2.5:1.5b" />
            </div>
            <div>
              <label class="field-label">Ollama URL</label>
              <input type="text" id="prefOllamaUrl" class="input" value="${esc(p.ollama_base_url || "http://127.0.0.1:11434")}" />
            </div>
            <div>
              <label class="field-label">Automatic Startup Update</label>
              <select id="prefAutoUpdate" class="select">
                <option value="true" ${p.auto_update_on_startup === "true" ? "selected" : ""}>Enabled</option>
                <option value="false" ${p.auto_update_on_startup === "false" ? "selected" : ""}>Disabled</option>
              </select>
            </div>
            <div>
              <label class="field-label">Download Concurrency (1&ndash;8)</label>
              <input type="number" id="prefConcurrency" class="input" value="${esc(p.download_concurrency || "4")}" min="1" max="8" />
            </div>
          </div>
          <div class="row-wrap">
            <button class="btn btn-primary btn-sm" id="savePrefsBtn">Save Preferences</button>
            <span id="savePrefsMsg" class="text-sm"></span>
          </div>
        </div>

        <!-- 4. Advanced / Developer Tools (Folded Away by Default) -->
        <details class="soft-fold">
          <summary>Advanced Sync, Storage Paths &amp; Publisher Tools</summary>
          <div class="stack" style="margin-top:16px;">
            <div class="row-wrap" style="gap:8px;">
              <select id="batchYearSelect" class="select" style="width:132px;height:34px;font-size:13px;">
                <option value="">All Years</option>
                <option value="2026">2026</option>
                <option value="2025">2025</option>
                <option value="2024">2024</option>
                <option value="2023">2023</option>
                <option value="2022">2022</option>
              </select>
              <button class="btn btn-outline btn-sm" id="extractSecYearBtn">Prioritize SEC Year</button>
              <button class="btn btn-outline btn-sm" id="runSyncOnlyBtn">Check GitHub Release</button>
              <button class="btn btn-outline btn-sm" id="refreshUpdatesBtn">Refresh Status</button>
            </div>

            <div class="detail-grid" style="margin-bottom:0;">
              <div class="detail-kv"><div class="k">Database File</div><div class="v mono">${esc(d.database_path || "")}</div></div>
              <div class="detail-kv"><div class="k">Local PDF Archive</div><div class="v mono">${esc(d.pdf_archive_dir || "")}</div></div>
              <div class="detail-kv"><div class="k">GitHub Dataset Repo</div><div class="v mono">${esc(p.github_repo || "RishabhStark7/CDSCO_data")}</div></div>
              <div class="detail-kv"><div class="k">Extraction Errors Logged</div><div class="v">${(syncHist.extraction_errors || []).length}</div></div>
            </div>

            <div>
              <div class="field-label" style="margin-bottom:8px;">Build Shared Release Snapshot</div>
              <div class="row-wrap">
                <select id="pubType" class="select" style="width:168px;height:36px;">
                  <option value="snapshot">Full Snapshot ZIP</option>
                  <option value="incremental">Incremental ZIP</option>
                </select>
                <input type="text" id="pubVersion" class="input" style="width:110px;height:36px;" value="v1" />
                <label class="text-xs" style="display:flex;align-items:center;gap:6px;">
                  <input type="checkbox" id="pubIncludeLocal" checked /> Include local records
                </label>
                <button class="btn btn-outline btn-sm" id="buildPkgBtn">Build Package</button>
              </div>
              <div id="pubOutput" class="text-xs" style="margin-top:8px;"></div>
            </div>
          </div>
        </details>
      </div>
    `;

    const fbEl = document.getElementById("updateActionFeedback");
    async function runBtnAction(btn, fn) {
      if (!btn) return;
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Working...";
      try {
        const res = await fn();
        if (fbEl && res && res.message) {
          fbEl.innerHTML = `<span style="color:var(--z-green);font-weight:700;">${esc(res.message)}</span>`;
        }
        window.CDSCOApp.pollUpdateStatus();
        setTimeout(() => render(container), 450);
      } catch (err) {
        btn.disabled = false;
        btn.textContent = orig;
        if (fbEl) fbEl.innerHTML = `<span style="color:var(--z-danger);font-weight:700;">${esc(err.message)}</span>`;
      }
    }

    document.getElementById("runFullUpdateBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () => CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true }))
    );
    const pauseBtn = document.getElementById("pauseUpdateBtn");
    if (pauseBtn) pauseBtn.addEventListener("click", (e) => runBtnAction(e.currentTarget, () => CDSCOApi.pauseUpdate()));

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
    document.getElementById("refreshUpdatesBtn").addEventListener("click", () => render(container));

    container.querySelectorAll("[data-review-edit]").forEach((btn) => {
      btn.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-review-edit")), () => render(container)));
    });
    container.querySelectorAll("[data-review-approve]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await CDSCOApi.verifyDecision(Number(btn.getAttribute("data-review-approve")), { status: "Verified", notes: "Verified in Sync & Settings" });
        render(container);
      });
    });

    document.getElementById("savePrefsBtn").addEventListener("click", async () => {
      const msg = document.getElementById("savePrefsMsg");
      msg.textContent = "Saving...";
      try {
        await CDSCOApi.saveSettings({
          ollama_base_url: document.getElementById("prefOllamaUrl").value.trim(),
          ollama_model: document.getElementById("prefOllamaModel").value.trim(),
          auto_update_on_startup: document.getElementById("prefAutoUpdate").value,
          download_concurrency: document.getElementById("prefConcurrency").value.trim(),
        });
        msg.innerHTML = `<span style="color:var(--z-green);font-weight:700;">Saved.</span>`;
      } catch (err) {
        msg.innerHTML = `<span style="color:var(--z-danger);">${esc(err.message)}</span>`;
      }
    });

    document.getElementById("buildPkgBtn").addEventListener("click", async () => {
      const outEl = document.getElementById("pubOutput");
      outEl.textContent = "Building package...";
      try {
        const res = await CDSCOApi.publishPackage({
          package_type: document.getElementById("pubType").value,
          version: document.getElementById("pubVersion").value.trim() || "v1",
          include_unverified: document.getElementById("pubIncludeLocal").checked,
        });
        outEl.innerHTML = `<div class="notice-well mono">${esc(res.zip_path)}<br/>SHA-256: ${esc(res.sha256)}</div>`;
      } catch (err) {
        outEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });
  }

  function updateLiveBar(st) {
    const badge = document.getElementById("updStatusBadge");
    const msg = document.getElementById("updLiveMsg");
    const bar = document.getElementById("updProgressBar");
    const counts = document.getElementById("updLiveCounts");
    if (!badge || !bar || !counts) return;
    badge.textContent = st.status || "idle";
    if (msg) msg.textContent = st.message || "";
    bar.style.width = `${Math.min(100, st.progress_percent || 0)}%`;
    counts.innerHTML = `
      <strong style="color:var(--ink-900);">${st.total_extracted || 0} / ${st.total_discovered || 0} PDFs (${st.progress_percent || 0}%)</strong>
      &middot; Remaining: <strong style="color:var(--ink-900);">${st.remaining_to_download || 0}</strong>
      ${st.total_failed ? `&middot; Failed: ${st.total_failed}` : ""}
      &middot; ${st.initial_backfill_completed ? "Incremental updates active" : "One-time download in progress"}
    `;
  }

  return { render, updateLiveBar };
})();
