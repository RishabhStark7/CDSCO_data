/* Document Library — Clean Searchable CDSCO PDFs */

window.LibraryView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    const opts = await CDSCOApi.getFilterOptions();

    container.innerHTML = `
      <div class="stack">
        <div class="card card-compact">
          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="docQ" class="input" style="flex:1;min-width:220px;" placeholder="Search PDF title" />
            <select id="docComm" class="select" style="width:180px;">
              <option value="">All Committees</option>
              ${opts.committees.map((c) => `<option value="${esc(c.code)}">${esc(c.name)}</option>`).join("")}
            </select>
            <select id="docStatus" class="select" style="width:140px;">
              <option value="">All PDFs</option>
              <option value="extracted">Indexed</option>
              <option value="discovered">Pending</option>
              <option value="failed">Failed</option>
            </select>
            <button class="btn btn-primary" id="docFilterBtn">Filter</button>
          </div>
        </div>

        <details class="soft-fold">
          <summary>Import Official PDF URL</summary>
          <div class="row-wrap" style="margin-top:14px;gap:8px;">
            <input type="url" id="ingestUrlInput" class="input" style="flex:1;min-width:260px;"
              placeholder="https://cdsco.gov.in/..." />
            <select id="ingestComm" class="select" style="width:152px;">
              <option value="SEC">SEC</option>
              <option value="DTAB">DTAB</option>
              <option value="DCC">DCC</option>
              <option value="TC">Technical Committee</option>
              <option value="APEX">Apex Committee</option>
              <option value="IND">IND</option>
            </select>
            <button class="btn btn-primary" id="ingestUrlBtn">Import</button>
          </div>
          <div id="ingestStatus" class="text-sm" style="margin-top:10px;"></div>
        </details>

        <div class="card card-compact" id="docTableCard">Loading...</div>
      </div>
    `;

    const tableCard = document.getElementById("docTableCard");

    async function loadDocs() {
      tableCard.innerHTML = `<div class="loading-box">Loading...</div>`;
      const data = await CDSCOApi.getDocuments({
        q: document.getElementById("docQ").value.trim(),
        committee: document.getElementById("docComm").value,
        processing_status: document.getElementById("docStatus").value,
        limit: 100,
      });

      if (!data.documents.length) {
        tableCard.innerHTML = `<div class="muted text-sm">No PDFs found.</div>`;
        return;
      }

      tableCard.innerHTML = `
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Committee</th>
                <th>Date</th>
                <th>Records</th>
                <th>Open</th>
              </tr>
            </thead>
            <tbody>
              ${data.documents
                .map(
                  (d) => `
                <tr>
                  <td><strong>${esc(d.title)}</strong></td>
                  <td class="text-xs muted">${esc(d.committee_code || d.committee_name || "—")}</td>
                  <td class="text-xs muted" style="white-space:nowrap;">${esc(d.meeting_date || "—")}</td>
                  <td class="text-xs muted">${d.decision_count}</td>
                  <td style="white-space:nowrap;">
                    <div class="row-wrap" style="gap:6px;">
                      ${d.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO</a>` : ""}
                      ${d.local_pdf_available ? `<a class="btn btn-primary btn-xs" href="/api/documents/${d.id}/pdf" target="_blank">Local</a>` : ""}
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
      stEl.innerHTML = `<span class="muted">Importing...</span>`;
      try {
        const res = await CDSCOApi.ingestOfficialUrl({ url, committee_code: comm });
        stEl.innerHTML = `<div class="notice-well">Imported ${res.result.decisions_extracted} decision(s).</div>`;
        loadDocs();
      } catch (err) {
        stEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });

    await loadDocs();
  }

  return { render };
})();
