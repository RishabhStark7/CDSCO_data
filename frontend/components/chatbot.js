/* Grounded Local AI Chatbot View (Ollama + Deterministic Search Safeguards) */

window.ChatbotView = (() => {
  const esc = window.CDSCOCharts.esc;
  const history = [];

  const SAMPLES = [
    "Is tadalafil + paracetamol approved?",
    "What is the latest SEC recommendation for Denecimig?",
    "Which drugs were recommended for prohibition?",
    "Show DTAB discussions involving nicotine.",
    "What did Technical Committee recommend for LOMACART?",
    "Which manufacturers submitted proposals involving Marstacimab?",
  ];

  function formatBotHtml(text) {
    return esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/\n/g, "<br/>");
  }

  async function render(container) {
    const status = await CDSCOApi.getChatStatus();
    const statusCls = status.available && status.model_installed ? "alert-teal" : "alert-warn";

    container.innerHTML = `
      <div class="stack">
        <div class="alert ${statusCls}">
          <div class="row-wrap" style="justify-content:space-between;">
            <div>
              <strong>Local AI Engine (Ollama):</strong> ${esc(status.message)}
              <span class="badge badge-slate" style="margin-left:6px;">Model: ${esc(status.configured_model)}</span>
            </div>
            <button class="btn btn-outline btn-xs" id="goOllamaSettings">Configure Model</button>
          </div>
          ${status.install_instructions ? `<div class="text-xs" style="margin-top:6px;">${esc(status.install_instructions)}</div>` : ""}
        </div>

        <div class="card">
          <div class="field-label">Sample Regulatory Questions</div>
          <div class="pill-bar" id="chatSampleChips">
            ${SAMPLES.map((s) => `<button class="pill" data-q="${esc(s)}">${esc(s)}</button>`).join("")}
          </div>

          <div class="chat-messages" id="chatMessages">
            ${
              history.length === 0
                ? `<div class="muted text-sm" style="padding:18px 8px;">Ask a regulatory question below. Every answer is grounded strictly in deterministic CDSCO database retrieval — partial FDC matches are excluded, and committee recommendations are never misrepresented as final CDSCO approvals.</div>`
                : ""
            }
          </div>

          <div class="row-wrap">
            <input type="text" id="chatInput" class="input" style="flex:1;"
              placeholder="Ask about approvals, SEC/DTAB/TC recommendations, FDCs, manufacturers, or prohibitions..." />
            <button class="btn btn-navy" id="chatSendBtn">Ask Assistant</button>
          </div>
        </div>
      </div>
    `;

    const msgBox = document.getElementById("chatMessages");
    const inputEl = document.getElementById("chatInput");

    function renderHistory() {
      if (!history.length) return;
      msgBox.innerHTML = history
        .map((m, idx) => {
          if (m.role === "user") {
            return `<div class="chat-bubble user">${esc(m.text)}</div>`;
          }
          const d = m.data;
          const st = d.regulatory_status || {};
          const stBadge = st.is_final_verified
            ? "badge-green"
            : (st.status_category || "").toLowerCase().includes("prohibition") || (st.status_category || "").toLowerCase().includes("not recommended")
            ? "badge-rose"
            : "badge-amber";

          let extraHtml = "";
          if (d.requires_confirmation) {
            extraHtml += `
              <div style="margin-top:10px;">
                <button class="btn btn-teal btn-xs" data-confirm-idx="${idx}">
                  Confirm Normalized Query: ${esc(d.normalized_interpretation)}
                </button>
              </div>
            `;
          }

          if (d.citations && d.citations.length) {
            extraHtml += `
              <div class="chat-citations">
                <div class="field-label">Grounded Source Citations (${d.records_found} total record(s))</div>
                ${d.citations
                  .map(
                    (c) => `
                  <div class="row-wrap" style="justify-content:space-between;background:#f8fafc;padding:7px 10px;border-radius:7px;font-size:12px;">
                    <div>
                      <strong>${esc(c.drug_name || "Record")}</strong> &bull; ${esc(c.committee)} (${esc(c.meeting_date || "N/A")})
                      <span class="badge ${SearchView.classBadge(c.decision_classification)}" style="margin-left:4px;">${esc(c.decision_classification)}</span>
                    </div>
                    <div class="row-wrap">
                      <button class="btn btn-outline btn-xs" data-open-dec="${c.decision_id}">Detail</button>
                      ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF${c.source_page_number ? " p." + c.source_page_number : ""}</a>` : ""}
                    </div>
                  </div>`
                  )
                  .join("")}
              </div>
            `;
          }

          if (d.records_found === 0 && d.external_search) {
            extraHtml += SearchView.renderExternalSearchBlock(d.external_search, true);
          }

          return `
            <div class="chat-bubble bot">
              <div class="row-wrap" style="justify-content:space-between;margin-bottom:8px;">
                <span class="badge ${stBadge}">Status: ${esc(st.status_category || "Unknown")}</span>
                <span class="text-xs muted">${d.llm_used ? "Synthesized by local Ollama" : "Deterministic DB-grounded response"}</span>
              </div>
              <div class="text-sm">${formatBotHtml(d.answer)}</div>
              ${extraHtml}
            </div>
          `;
        })
        .join("");

      msgBox.scrollTop = msgBox.scrollHeight;

      msgBox.querySelectorAll("[data-open-dec]").forEach((btn) => {
        btn.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-open-dec"))));
      });
      msgBox.querySelectorAll("[data-confirm-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = history[Number(btn.getAttribute("data-confirm-idx"))];
          if (item) sendQuestion(item.data.question, true);
        });
      });
    }

    async function sendQuestion(question, confirmNormalized = false) {
      const q = (question || inputEl.value).trim();
      if (!q) return;
      inputEl.value = "";
      history.push({ role: "user", text: q });
      renderHistory();

      try {
        const res = await CDSCOApi.askChat(q, confirmNormalized);
        history.push({ role: "bot", data: res });
      } catch (err) {
        history.push({
          role: "bot",
          data: {
            question: q,
            answer: `Error querying regulatory assistant: ${err.message}`,
            regulatory_status: { status_category: "Error" },
            citations: [],
            records_found: 0,
            llm_used: false,
          },
        });
      }
      renderHistory();
    }

    document.getElementById("chatSendBtn").addEventListener("click", () => sendQuestion());
    inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") sendQuestion(); });
    document.getElementById("goOllamaSettings").addEventListener("click", () => window.CDSCOApp.navigate("settings"));
    document.querySelectorAll("#chatSampleChips button").forEach((btn) => {
      btn.addEventListener("click", () => sendQuestion(btn.getAttribute("data-q")));
    });

    renderHistory();
  }

  return { render };
})();
