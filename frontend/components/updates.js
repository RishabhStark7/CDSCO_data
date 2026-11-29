/* Update Centre: Startup Updates, Shared Dataset Sync, Review Queue, and Publisher Tools */

window.UpdatesView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading update centre and review queue...</div>`;
    const [updStatus, syncHist, rq] = await Promise.all([
      CDSCOApi.getUpdateStatus(),
      CDSCOApi.getSyncHistory(),
      CDSCOApi.getReviewQueue("pending"),
    ]);

    const latestVer = (syncHist.database_versions && syncHist.database_versions[0]) || {};

    container.innerHTML = `
      <div class="stack">
        <div class="grid-2">
          <div class="card">
            <h3 class="card-title">
              <span>Local Archive Backfill &amp; Incremental Refresh</span>
              <span id="updStatusBadge" class="badge ${updStatus.status === "running" ? "badge-blue" : updStatus.status === "paused" ? "badge-amber" : updStatus.status === "offline" ? "badge-amber" : "badge-green"}">${esc(updStatus.status)}</span>
            </h3>
            <div style="margin-bottom:10px;">
              <span id="updModeBadge" class="badge ${updStatus.initial_backfill_completed ? "badge-green" : "badge-teal"}">
                ${updStatus.initial_backfill_completed ? "Mode: Full Archive Synced — Incremental Refresh Only" : "Mode: One-Time Full Historical Download (Resumable)"}
              </span>
            </div>
            <p id="updLiveMsg" class="text-sm" style="margin:0 0 8px;">${esc(updStatus.message)}</p>
            <div style="background:#e2e8f0;height:10px;border-radius:999px;overflow:hidden;margin-bottom:6px;">
              <div id="updProgressBar" style="width:${Math.min(100, updStatus.progress_percent || 0)}%;height:100%;background:var(--teal-600);transition:width 0.3s ease;"></div>
            </div>
            <div id="updLiveCounts" class="text-xs muted" style="margin-bottom:10px;">
              Local Archive: <strong>${updStatus.total_extracted || 0} / ${updStatus.total_discovered || 0} PDFs (${updStatus.progress_percent || 0}%)</strong>
              &bull; Remaining: <strong>${updStatus.remaining_to_download || 0}</strong>
              ${updStatus.total_failed ? `&bull; Failed: <strong>${updStatus.total_failed}</strong>` : ""}
              <br/>Local PDF Folder: <span class="mono">${esc(updStatus.pdf_archive_dir || "%LOCALAPPDATA%\\CDSCORegulatoryEngine\\pdfs")}</span>
            </div>
            <div class="row-wrap" style="margin-bottom:8px;">
              <select id="batchYearSelect" class="select" style="width:130px;">
                <option value="">All Years</option>
                <option value="2026">2026</option>
                <option value="2025">2025</option>
                <option value="2024">2024</option>
                <option value="2023">2023</option>
                <option value="2022">2022</option>
                <option value="2021">2021</option>
                <option value="2020">2020</option>
              </select>
              ${
                updStatus.status === "running"
                  ? `<button class="btn btn-amber btn-sm" id="pauseUpdateBtn">Pause Download (Saves Progress)</button>`
                  : `<button class="btn btn-teal btn-sm" id="extractAllRemainingBtn">${updStatus.initial_backfill_completed ? "Check & Download Newly Published PDFs" : "Resume One-Time Full Download (All Remaining)"}</button>`
              }
              <button class="btn btn-navy btn-sm" id="extractSecYearBtn">Prioritize Selected Year SEC</button>
              <button class="btn btn-outline btn-sm" id="extractSec50Btn">Extract Next 50 SEC</button>
            </div>
            <div class="row-wrap">
              <button class="btn btn-outline btn-sm" id="runFullUpdateBtn">Run Full Sync + CDSCO Check</button>
              <button class="btn btn-outline btn-sm" id="runSyncOnlyBtn">Check GitHub Shared Dataset</button>
              <button class="btn btn-outline btn-sm" id="refreshUpdatesBtn">Refresh Status</button>
            </div>
            <div id="updateActionFeedback" class="text-xs" style="margin-top:8px;"></div>
          </div>

          <div class="card">
            <h3 class="card-title">Shared Verified Dataset Synchronization</h3>
            <div class="detail-grid" style="margin-bottom:10px;">
              <div class="detail-kv"><div class="k">Shared Dataset Version</div><div class="v">${esc(latestVer.shared_dataset_version || "Local Only (No Release Synced Yet)")}</div></div>
              <div class="detail-kv"><div class="k">Incremental Sequence</div><div class="v">#${esc(latestVer.last_incremental_seq ?? 0)}</div></div>
              <div class="detail-kv"><div class="k">Schema Version</div><div class="v">${esc(latestVer.schema_version || "1.0.0")}</div></div>
              <div class="detail-kv"><div class="k">Distribution Channel</div><div class="v">GitHub Releases (Public Read)</div></div>
            </div>
            <p class="text-xs muted" style="margin:0;">
              Local discoveries stay in your local layer and never overwrite shared verified records. Only authorized publishers package verified snapshots into GitHub Releases.
            </p>
          </div>
        </div>

        <!-- Review Queue -->
        <div class="card">
          <h3 class="card-title">
            <span>Data Quality Review Queue (${rq.total} Pending)</span>
          </h3>
          ${
            rq.items.length === 0
              ? `<div class="muted text-sm">No pending low-confidence or flagged records in the review queue.</div>`
              : `
            <div class="table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Priority</th>
                    <th>Drug / Product</th>
                    <th>Committee &amp; Date</th>
                    <th>Confidence &amp; Flags</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  ${rq.items
                    .map(
                      (item) => `
                    <tr>
                      <td><span class="badge ${item.priority === "high" ? "badge-rose" : "badge-amber"}">${esc(item.priority)}</span></td>
                      <td>
                        <strong>${esc(item.drug_name || "Missing Drug Name")}</strong>
                        <div class="text-xs muted">${esc(item.manufacturer_name || "No manufacturer")}</div>
                      </td>
                      <td>${esc(item.committee_name)}<div class="text-xs muted">${esc(item.meeting_date || "Unclear date")}</div></td>
                      <td>
                        <span class="badge badge-slate">${esc(item.extraction_confidence)} (${item.confidence_score})</span>
                        <div class="text-xs muted" style="margin-top:3px;">${esc(item.reason)}</div>
                      </td>
                      <td style="white-space:nowrap;">
                        <button class="btn btn-outline btn-xs" data-review-edit="${item.decision_id}">Inspect / Correct</button>
                        <button class="btn btn-teal btn-xs" data-review-approve="${item.decision_id}">Mark Verified</button>
                      </td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
            </div>`
          }
        </div>

        <!-- Publisher Package Builder (for authorized dataset publishers) -->
        <div class="card">
          <h3 class="card-title">Authorized Publisher Workflow: Build Shared Dataset Release Package</h3>
          <p class="text-xs muted" style="margin:0 0 10px;">
            Generates <span class="mono">data-releases/manifest.json</span> and SHA-256 verified ZIP snapshot/update packages locally for upload to GitHub Releases. No GitHub tokens are stored in this app.
          </p>
          <div class="row-wrap">
            <select id="pubType" class="select" style="width:160px;">
              <option value="snapshot">Full Snapshot ZIP</option>
              <option value="incremental">Incremental Update ZIP</option>
            </select>
            <input type="text" id="pubVersion" class="input" style="width:130px;" value="v1" placeholder="Version e.g. v1" />
            <label class="text-xs" style="display:flex;align-items:center;gap:6px;">
              <input type="checkbox" id="pubIncludeLocal" checked /> Include local extracted records
            </label>
            <button class="btn btn-navy btn-sm" id="buildPkgBtn">Build Release Package</button>
          </div>
          <div id="pubOutput" class="text-sm" style="margin-top:10px;"></div>
        </div>

        <!-- Sync & Scrape History -->
        <div class="grid-2">
          <div class="card">
            <h3 class="card-title">Synchronization History</h3>
            ${
              syncHist.synchronization_history.length === 0
                ? `<div class="muted text-sm">No synchronization runs recorded yet.</div>`
                : `
              <div class="table-wrap">
                <table class="data-table">
                  <thead><tr><th>Type</th><th>Version</th><th>Status</th><th>Added/Upd</th><th>Completed</th></tr></thead>
                  <tbody>
                    ${syncHist.synchronization_history
                      .slice(0, 10)
                      .map(
                        (s) => `
                      <tr>
                        <td>${esc(s.sync_type)}</td>
                        <td>${esc(s.target_version || "—")}</td>
                        <td><span class="badge ${s.status === "completed" || s.status === "up_to_date" ? "badge-green" : "badge-amber"}">${esc(s.status)}</span></td>
                        <td>+${s.records_added} / ~${s.records_updated}</td>
                        <td class="text-xs muted">${esc(s.completed_at || "")}</td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>`
            }
          </div>

          <div class="card">
            <h3 class="card-title">Extraction Errors (${syncHist.extraction_errors.length})</h3>
            ${
              syncHist.extraction_errors.length === 0
                ? `<div class="muted text-sm">Zero extraction errors logged.</div>`
                : `
              <div class="table-wrap">
                <table class="data-table">
                  <thead><tr><th>Stage</th><th>Message</th><th>At</th></tr></thead>
                  <tbody>
                    ${syncHist.extraction_errors
                      .slice(0, 10)
                      .map(
                        (e) => `<tr><td><span class="badge badge-rose">${esc(e.error_stage)}</span></td><td class="text-xs">${esc(e.error_message)}</td><td class="text-xs muted">${esc(e.created_at)}</td></tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
              </div>`
            }
          </div>
        </div>
      </div>
    `;

    const fbEl = document.getElementById("updateActionFeedback");
    async function runBtnAction(btn, fn) {
      if (!btn) return;
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Working...";
      if (fbEl) fbEl.innerHTML = `<span class="muted">Sending request...</span>`;
      try {
        const res = await fn();
        if (fbEl && res && res.message) {
          fbEl.innerHTML = `<span style="color:var(--emerald-fg);font-weight:600;">${esc(res.message)}</span>`;
        }
        window.CDSCOApp.pollUpdateStatus();
        setTimeout(() => render(container), 450);
      } catch (err) {
        btn.disabled = false;
        btn.textContent = orig;
        if (fbEl) {
          fbEl.innerHTML = `<span style="color:var(--rose-fg);font-weight:600;">Action failed: ${esc(err.message)}</span>`;
        }
      }
    }

    document.getElementById("runFullUpdateBtn").addEventListener("click", (e) =>
      runBtnAction(e.currentTarget, () => CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true }))
    );
    const pauseBtn = document.getElementById("pauseUpdateBtn");
    if (pauseBtn) {
      pauseBtn.addEventListener("click", (e) => runBtnAction(e.currentTarget, () => CDSCOApi.pauseUpdate()));
    }
    const resumeBtn = document.getElementById("extractAllRemainingBtn");
    if (resumeBtn) {
      resumeBtn.addEventListener("click", (e) => {
        const yr = document.getElementById("batchYearSelect").value || null;
        return runBtnAction(e.currentTarget, () =>
          updStatus.initial_backfill_completed && !yr
            ? CDSCOApi.triggerUpdate({ run_sync: true, run_scrape: true })
            : CDSCOApi.processPending({ limit: 0, year: yr })
        );
      });
    }
    document.getElementById("extractSec50Btn").addEventListener("click", (e) => {
      const yr = document.getElementById("batchYearSelect").value || null;
      return runBtnAction(e.currentTarget, () =>
        CDSCOApi.processPending({ committee_codes: ["SEC"], limit: 50, year: yr })
      );
    });
    document.getElementById("extractSecYearBtn").addEventListener("click", (e) => {
      const yr = document.getElementById("batchYearSelect").value || null;
      return runBtnAction(e.currentTarget, () =>
        CDSCOApi.processPending({ committee_codes: ["SEC"], limit: 0, year: yr })
      );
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
        await CDSCOApi.verifyDecision(Number(btn.getAttribute("data-review-approve")), { status: "Verified", notes: "Verified in Update Centre" });
        render(container);
      });
    });

    document.getElementById("buildPkgBtn").addEventListener("click", async () => {
      const outEl = document.getElementById("pubOutput");
      outEl.innerHTML = `<span class="muted">Packaging release archive...</span>`;
      try {
        const res = await CDSCOApi.publishPackage({
          package_type: document.getElementById("pubType").value,
          version: document.getElementById("pubVersion").value.trim() || "v1",
          include_unverified: document.getElementById("pubIncludeLocal").checked,
        });
        outEl.innerHTML = `<div class="alert alert-teal text-xs">
          Built package: <span class="mono">${esc(res.zip_path)}</span><br/>
          SHA-256: <span class="mono">${esc(res.sha256)}</span><br/>
          Manifest: <span class="mono">${esc(res.manifest_path)}</span>
        </div>`;
      } catch (err) {
        outEl.innerHTML = `<div class="alert alert-danger text-xs">${esc(err.message)}</div>`;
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
      Local Archive: <strong>${st.total_extracted || 0} / ${st.total_discovered || 0} PDFs (${st.progress_percent || 0}%)</strong>
      &bull; Remaining: <strong>${st.remaining_to_download || 0}</strong>
      ${st.total_failed ? `&bull; Failed: <strong>${st.total_failed}</strong>` : ""}
      <br/>Local PDF Folder: <span class="mono">${esc(st.pdf_archive_dir || "%LOCALAPPDATA%\\CDSCORegulatoryEngine\\pdfs")}</span>
    `;
  }

  return { render, updateLiveBar };
})();
