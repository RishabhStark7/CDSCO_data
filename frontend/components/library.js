/* Document Library View + Submit Official CDSCO PDF URL */

window.LibraryView = (() => {
  const esc = window.CDSCOCharts.esc;

  async function render(container) {
    const opts = await CDSCOApi.getFilterOptions();

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="card-title">
            <span>Searchable CDSCO Document Library</span>
            <button class="btn btn-outline btn-xs" id="reingestSamplesBtn">Re-index Supplied Sample PDFs</button>
          </div>
          <div class="filter-grid">
            <div>
              <label class="field-label">Document Title / Meeting No.</label>
              <input type="text" id="docQ" class="input" placeholder="Search title..." />
            </div>
            <div>
              <label class="field-label">Committee</label>
              <select id="docComm" class="select">
                <option value="">All Committees</option>
                ${opts.committees.map((c) => `<option value="${esc(c.code)}">${esc(c.name)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">SEC Subdivision</label>
              <select id="docSub" class="select">
                <option value="">All Subdivisions</option>
                ${opts.subdivisions.map((s) => `<option value="${esc(s.name)}">${esc(s.name)}</option>`).join("")}
              </select>
            </div>
            <div>
              <label class="field-label">Processing Status</label>
              <select id="docStatus" class="select">
                <option value="">All Statuses</option>
                <option value="extracted">Extracted</option>
                <option value="discovered">Discovered (Not Yet Downloaded)</option>
                <option value="failed">Failed</option>
              </select>
            </div>
            <div>
              <label class="field-label">Meeting Date From</label>
              <input type="date" id="docDateFrom" class="input" />
            </div>
            <div>
              <label class="field-label">Meeting Date To</label>
              <input type="date" id="docDateTo" class="input" />
            </div>
            <div>
              <label class="field-label">Publication Date From</label>
              <input type="date" id="docPubFrom" class="input" />
            </div>
            <div style="display:flex;align-items:flex-end;">
              <button class="btn btn-navy" id="docFilterBtn" style="width:100%;">Filter Library</button>
            </div>
          </div>
        </div>

        <div class="card">
          <h3 class="card-title">Submit Official CDSCO PDF URL for Direct Ingestion</h3>
          <p class="text-xs muted" style="margin:0 0 10px;">
            Only official Indian government regulatory domains (cdsco.gov.in, mohfw.gov.in, egazette.gov.in, ipc.gov.in) are accepted. Imported decisions are marked <strong>Pending Review</strong> and never treated as independently verified automatically.
          </p>
          <div class="row-wrap">
            <input type="url" id="ingestUrlInput" class="input" style="flex:1;min-width:260px;"
              placeholder="https://cdsco.gov.in/opencms/opencms/system/modules/CDSCO.WEB/elements/common_download.jsp?num_id_pk=..." />
            <select id="ingestComm" class="select" style="width:150px;">
              <option value="SEC">SEC</option>
              <option value="DTAB">DTAB</option>
              <option value="DCC">DCC</option>
              <option value="TC">Technical Committee</option>
              <option value="APEX">Apex Committee</option>
              <option value="IND">IND</option>
            </select>
            <button class="btn btn-teal" id="ingestUrlBtn">Validate &amp; Import PDF</button>
          </div>
          <div id="ingestStatus" class="text-sm" style="margin-top:8px;"></div>
        </div>

        <div class="card" id="docTableCard">Loading documents...</div>
      </div>
    `;

    const tableCard = document.getElementById("docTableCard");

    async function loadDocs() {
      const data = await CDSCOApi.getDocuments({
        q: document.getElementById("docQ").value.trim(),
        committee: document.getElementById("docComm").value,
        subdivision: document.getElementById("docSub").value,
        processing_status: document.getElementById("docStatus").value,
        date_from: document.getElementById("docDateFrom").value,
        date_to: document.getElementById("docDateTo").value,
        pub_from: document.getElementById("docPubFrom").value,
      });

      if (!data.documents.length) {
        tableCard.innerHTML = `<div class="muted text-sm">No documents match your filter criteria.</div>`;
        return;
      }

      tableCard.innerHTML = `
        <div class="card-title"><span>Documents (${data.total})</span></div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Committee / Subdivision</th>
                <th>Meeting Date</th>
                <th>Publication Date</th>
                <th>Decisions</th>
                <th>Status</th>
                <th>PDF Links</th>
              </tr>
            </thead>
            <tbody>
              ${data.documents
                .map(
                  (d) => `
                <tr>
                  <td>
                    <strong>${esc(d.title)}</strong>
                    <div class="text-xs muted mono">${esc(d.stable_uid)} ${d.version_count > 1 ? "&bull; v" + d.version_count : ""}</div>
                  </td>
                  <td>
                    <div>${esc(d.committee_name || d.committee_code || "—")}</div>
                    ${d.subdivision_name ? `<div class="text-xs muted">${esc(d.subdivision_name)}</div>` : ""}
                  </td>
                  <td style="white-space:nowrap;">${esc(d.meeting_date || "—")}</td>
                  <td style="white-space:nowrap;">${esc(d.publication_date || "—")}</td>
                  <td><span class="badge badge-teal">${d.decision_count}</span></td>
                  <td>
                    <span class="badge ${d.processing_status === "extracted" ? "badge-green" : d.processing_status === "failed" ? "badge-rose" : "badge-slate"}">${esc(d.processing_status)}</span>
                    <div class="text-xs muted" style="margin-top:3px;">${esc(d.verification_status)}</div>
                  </td>
                  <td style="white-space:nowrap;">
                    <div class="row-wrap" style="gap:5px;">
                      ${d.source_url ? `<a class="btn btn-outline btn-xs" href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">CDSCO PDF</a>` : ""}
                      ${d.local_pdf_available ? `<a class="btn btn-navy btn-xs" href="/api/documents/${d.id}/pdf" target="_blank">Local PDF</a>` : `<span class="text-xs muted">No local copy</span>`}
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
    document.getElementById("docQ").addEventListener("keydown", (e) => { if (e.key === "Enter") loadDocs(); });

    document.getElementById("ingestUrlBtn").addEventListener("click", async () => {
      const url = document.getElementById("ingestUrlInput").value.trim();
      const comm = document.getElementById("ingestComm").value;
      const stEl = document.getElementById("ingestStatus");
      if (!url) return;
      stEl.innerHTML = `<span class="muted">Validating official URL, downloading PDF, and extracting decisions...</span>`;
      try {
        const res = await CDSCOApi.ingestOfficialUrl({ url, committee_code: comm });
        stEl.innerHTML = `<div class="alert alert-teal">${esc(res.notice)} Extracted <strong>${res.result.decisions_extracted}</strong> decision(s) from <em>${esc(res.result.title)}</em>.</div>`;
        loadDocs();
      } catch (err) {
        stEl.innerHTML = `<div class="alert alert-danger">${esc(err.message)}</div>`;
      }
    });

    document.getElementById("reingestSamplesBtn").addEventListener("click", async () => {
      await CDSCOApi.ingestSamples();
      loadDocs();
    });

    await loadDocs();
  }

  return { render };
})();
