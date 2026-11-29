/* Settings & Local System Diagnostics View */

window.SettingsView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    container.innerHTML = `<div class="loading-box">Loading settings...</div>`;
    const data = await CDSCOApi.getSettings();
    const p = data.preferences;
    const d = data.diagnostics;

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <h3 class="card-title">Application &amp; Local AI Preferences</h3>
          <div class="grid-2" style="margin-bottom:14px;">
            <div>
              <label class="field-label">Local Ollama Base URL</label>
              <input type="text" id="prefOllamaUrl" class="input" value="${esc(p.ollama_base_url || "http://127.0.0.1:11434")}" />
            </div>
            <div>
              <label class="field-label">Local Ollama Language Model (Free Local Model)</label>
              <input type="text" id="prefOllamaModel" class="input" value="${esc(p.ollama_model || "llama3.1:8b")}" placeholder="e.g. llama3.1:8b, qwen2.5:7b, mistral" />
            </div>
            <div>
              <label class="field-label">GitHub Repository (Shared Verified Dataset Releases)</label>
              <input type="text" id="prefGithubRepo" class="input" value="${esc(p.github_repo || "RishabhStark7/CDSCO_data")}" />
            </div>
            <div>
              <label class="field-label">Max PDFs Per Run (0 = Unlimited One-Time Backfill &amp; All New Updates)</label>
              <input type="number" id="prefMaxDocs" class="input" value="${esc(p.scrape_max_new_docs_per_run ?? "0")}" min="0" max="10000" />
            </div>
            <div>
              <label class="field-label">Parallel Download Workers (1&ndash;8, default 4)</label>
              <input type="number" id="prefConcurrency" class="input" value="${esc(p.download_concurrency || "4")}" min="1" max="8" />
            </div>
            <div>
              <label class="field-label">Automatic Startup Update Check</label>
              <select id="prefAutoUpdate" class="select">
                <option value="true" ${p.auto_update_on_startup === "true" ? "selected" : ""}>Enabled (Recommended)</option>
                <option value="false" ${p.auto_update_on_startup === "false" ? "selected" : ""}>Disabled</option>
              </select>
            </div>
            <div>
              <label class="field-label">Polite CDSCO Request Delay (Seconds)</label>
              <input type="number" step="0.1" id="prefDelay" class="input" value="${esc(p.request_delay_seconds || "1.2")}" min="0.5" max="10" />
            </div>
          </div>
          <div class="row-wrap">
            <button class="btn btn-teal" id="savePrefsBtn">Save Preferences</button>
            <span id="savePrefsMsg" class="text-sm"></span>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Master Dataset Export</h3>
          <p class="text-xs muted" style="margin:0 0 12px;">
            Export all indexed CDSCO regulatory decisions with exact committee wording, controlled classifications, verified regulatory status notes, original CDSCO PDF URLs, and source page numbers.
          </p>
          <div class="row-wrap">
            <a class="btn btn-navy btn-sm" href="${CDSCOApi.exportUrl("xlsx", {})}">Download Full Master Excel (.xlsx)</a>
            <a class="btn btn-outline btn-sm" href="${CDSCOApi.exportUrl("csv", {})}">Download Full Master CSV (.csv)</a>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Local System &amp; Storage Diagnostics</h3>
          <div class="detail-grid">
            <div class="detail-kv"><div class="k">Application Version</div><div class="v">${esc(d.app_version)}</div></div>
            <div class="detail-kv"><div class="k">User-Writable Data Directory</div><div class="v mono">${esc(d.app_data_dir)}</div></div>
            <div class="detail-kv"><div class="k">SQLite Database File</div><div class="v mono">${esc(d.database_path)}</div></div>
            <div class="detail-kv"><div class="k">Downloaded PDF Archive</div><div class="v mono">${esc(d.pdf_archive_dir)}</div></div>
            <div class="detail-kv">
              <div class="k">Tesseract OCR</div>
              <div class="v">
                <span class="badge ${d.tesseract_available ? "badge-green" : "badge-amber"}">${d.tesseract_available ? "Available" : "Not Found"}</span>
                ${d.tesseract_path ? `<span class="text-xs muted mono"> ${esc(d.tesseract_path)}</span>` : ""}
              </div>
            </div>
            <div class="detail-kv">
              <div class="k">Local Ollama Status</div>
              <div class="v">
                <span class="badge ${d.ollama.available ? "badge-green" : "badge-amber"}">${d.ollama.available ? "Running" : "Not Running"}</span>
                <span class="text-xs muted"> ${esc(d.ollama.message)}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;

    document.getElementById("savePrefsBtn").addEventListener("click", async () => {
      const msg = document.getElementById("savePrefsMsg");
      msg.textContent = "Saving...";
      try {
        await CDSCOApi.saveSettings({
          ollama_base_url: document.getElementById("prefOllamaUrl").value.trim(),
          ollama_model: document.getElementById("prefOllamaModel").value.trim(),
          github_repo: document.getElementById("prefGithubRepo").value.trim(),
          scrape_max_new_docs_per_run: document.getElementById("prefMaxDocs").value.trim(),
          download_concurrency: document.getElementById("prefConcurrency").value.trim(),
          auto_update_on_startup: document.getElementById("prefAutoUpdate").value,
          request_delay_seconds: document.getElementById("prefDelay").value.trim(),
        });
        msg.innerHTML = `<span style="color:var(--emerald-fg);font-weight:600;">Preferences saved locally.</span>`;
      } catch (err) {
        msg.innerHTML = `<span style="color:var(--rose-fg);">${esc(err.message)}</span>`;
      }
    });
  }

  return { render };
})();
