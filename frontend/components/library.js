/* Document Library — Searchable CDSCO PDFs + Collapsible Official URL Import */

window.LibraryView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    const opts = await CDSCOApi.getFilterOptions();

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="docQ" class="input" style="flex:1;min-width:220px;" placeholder="Search PDF title or meeting..." />
            <select id="docComm" class="select" style="width:180px;">
              <option value="">All Committees</option>
              ${opts.committees.map((c) => `<option value="${esc(c.code)}">${esc(c.name)}</option>`).join("")}
            </select>
            <select id="docStatus" class="select" style="width:152px;">
              <option value="">All PDFs</option>
              <option value="extracted">Extracted</option>
              <option value="discovered">Pending Download</option>
              <option value="failed">Failed</option>
            </select>
            <button class="btn btn-primary" id="docFilterBtn">Filter</button>
          </div>
        </div>

        <details class="soft-fold">
          <summary>Import an Official CDSCO PDF URL</summary>
          <div class="row-wrap" style="margin-top:14px;gap:8px;">
            <input type="url" id="ingestUrlInput" class="input" style="flex:1;min-width:260px;"
              placeholder="https://cdsco.gov.in/... (official cdsco.gov.in / mohfw.gov.in / egazette.gov.in URL)" />
            <select id="ingestComm" class="select" style="width:160px;">
              <option value="SEC">SEC</option>
              <option value="DTAB">DTAB</option>
              <option value="DCC">DCC</option>
              <option value="TC">Technical Committee</option>
              <option value="APEX">Apex Committee</option>
              <option value="IND">IND</option>
            </select>
            <button class="btn btn-primary" id="ingestUrlBtn">Import PDF</button>
          </div>
          <div id="ingestStatus" class="text-sm" style="margin-top:10px;"></div>
        </details>

        <div class="card card-compact" id="docTableCard">Loading documents...</div>
      </div>
    `;

    const tableCard = document.getElementById("docTableCard");

    async function loadDocs() {
      tableCard.innerHTML = `<div class="loading-box">Loading PDFs...</div>`;
      const data = await CDSCOApi.getDocuments({
        q: document.getElementById("docQ").value.trim(),
        committee: document.getElementById("docComm").value,
        processing_status: document.getElementById("docStatus").value,
        limit: 100,
      });

      if (!data.documents.length) {
        tableCard.innerHTML = `<div class="muted text-sm">No documents match your filter.</div>`;
        return;
      }

      tableCard.innerHTML = `
        <div class="section-head" style="margin-bottom:8px;">
          <h3 class="section-title" style="font-size:15px;">CDSCO PDFs (${data.total})</h3>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Committee</th>
                <th>Meeting Date</th>
                <th>Decisions</th>
                <th>Status</th>
                <th>Open</th>
              </tr>
            </thead>
            <tbody>
              ${data.documents
                .map(
                  (d) => `
                <tr>
                  <td><strong>${esc(d.title)}</strong></td>
                  <td>
                    <div>${esc(d.committee_code || d.committee_name || "—")}</div>
                    ${d.subdivision_name ? `<div class="text-xs muted">${esc(d.subdivision_name.replace(/^SEC\s*/i, ""))}</div>` : ""}
                  </td>
                  <td style="white-space:nowrap;">${esc(d.meeting_date || "—")}</td>
                  <td><span class="badge badge-slate">${d.decision_count}</span></td>
                  <td>
                    <span class="badge ${d.processing_status === "extracted" ? "badge-green" : d.processing_status === "failed" ? "badge-rose" : "badge-slate"}">${esc(d.processing_status)}</span>
                  </td>
                  <td style="white-space:nowrap;">
                    <div class="row-wrap" style="gap:6px;">
                      ${d.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO</a>` : ""}
                      ${d.local_pdf_available ? `<a class="btn btn-primary btn-xs" href="/api/documents/${d.id}/pdf" target="_blank">Local PDF</a>` : ""}
                    </div>
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
    }

    document.getElementById("docFilterBtn").addEventListener("click", loadDocs);
    document.getElementById("docComm").addEventListener("change", loadDocs);
    document.getElementById("docStatus").addEventListener("change", loadDocs);
    document.getElementById("docQ").addEventListener("keydown", (e) => { if (e.key === "Enter") loadDocs(); });

    document.getElementById("ingestUrlBtn").addEventListener("click", async () => {
      const url = document.getElementById("ingestUrlInput").value.trim();
      const comm = document.getElementById("ingestComm").value;
      const stEl = document.getElementById("ingestStatus");
      if (!url) return;
      stEl.innerHTML = `<span class="muted">Downloading and extracting decisions...</span>`;
      try {
        const res = await CDSCOApi.ingestOfficialUrl({ url, committee_code: comm });
        stEl.innerHTML = `<div class="notice-well">Extracted <strong>${res.result.decisions_extracted}</strong> decision(s) from <em>${esc(res.result.title)}</em>.</div>`;
        loadDocs();
      } catch (err) {
        stEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });

    await loadDocs();
  }

  return { render };
})();
