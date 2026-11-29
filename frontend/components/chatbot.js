/* Full-Page AI Assistant View — Clean 1mg Theme, Zero Redundant AI Badges */

window.ChatbotView = (() => {
  const esc = window.CDSCOCharts.esc;
  const history = [];

  const SAMPLES = [
    "List all drugs approved for Phase 4 PMS or Phase 3 cleared",
    "Is Vonoprazan approved?",
    "Is tadalafil + paracetamol approved?",
    "What did SEC recommend for Siponimod?",
    "Which drugs were recommended for prohibition?",
  ];

  function formatBotHtml(text) {
    return esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/\n/g, "<br/>");
  }

  async function render(container) {
    const status = await CDSCOApi.getChatStatus();

    container.innerHTML = `
      <div class="stack">
        ${
          !(status.available && status.model_installed)
            ? `
          <div class="card" style="padding:16px 24px;">
            <div class="row-wrap" style="justify-content:space-between;">
              <div class="text-sm">
                <strong>Ollama Offline</strong> &mdash; Running on local regulatory database search.
              </div>
              <button class="btn btn-outline btn-sm" id="goOllamaSettings">Configure Ollama</button>
            </div>
          </div>`
            : ""
        }

        <div class="card">
          <div class="pill-bar" id="chatSampleChips">
            ${SAMPLES.map((s) => `<button class="pill" data-q="${esc(s)}">${esc(s)}</button>`).join("")}
          </div>

          <div class="chat-messages" id="chatMessages">
            ${
              history.length === 0
                ? `<div class="muted text-sm" style="padding:24px 8px;">Ask a question about CDSCO committee recommendations, approvals, FDCs, or manufacturers.</div>`
                : ""
            }
          </div>

          <div class="row-wrap">
            <input type="text" id="chatInput" class="input" style="flex:1;"
              placeholder="Ask about approvals, SEC/DTAB/TC decisions, FDCs, or prohibitions..." />
            <button class="btn btn-primary" id="chatSendBtn">Send</button>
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
          const stBadge = st.is_final_verified || st.is_inferred_approved
            ? "badge-green"
            : (st.status_category || "").toLowerCase().includes("prohibition") || (st.status_category || "").toLowerCase().includes("not recommended")
            ? "badge-rose"
            : "badge-amber";

          let extraHtml = "";
          if (d.requires_confirmation) {
            extraHtml += `
              <div style="margin-top:12px;">
                <button class="btn btn-primary btn-sm" data-confirm-idx="${idx}">
                  Confirm: ${esc(d.normalized_interpretation)}
                </button>
              </div>
            `;
          }

          if (d.citations && d.citations.length) {
            extraHtml += `
              <div class="chat-citations">
                <div class="field-label">Sources (${d.records_found})</div>
                ${d.citations
                  .map(
                    (c) => `
                  <div class="row-wrap" style="justify-content:space-between;background:var(--surface-subtle);padding:8px 12px;border-radius:8px;font-size:12.5px;">
                    <div>
                      <strong>${esc(c.drug_name || "Record")}</strong> &bull; ${esc(c.committee)} (${esc(c.meeting_date || "—")})
                    </div>
                    <div class="row-wrap">
                      <button class="btn btn-outline btn-xs" data-open-dec="${c.decision_id}">View</button>
                      ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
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
              <div style="margin-bottom:8px;">
                <span class="badge ${stBadge}">${esc(st.status_category || "Status Unknown")}</span>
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
            answer: `Error: ${err.message}`,
            regulatory_status: { status_category: "Error" },
            citations: [],
            records_found: 0,
          },
        });
      }
      renderHistory();
    }

    document.getElementById("chatSendBtn").addEventListener("click", () => sendQuestion());
    inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") sendQuestion(); });
    const cfgBtn = document.getElementById("goOllamaSettings");
    if (cfgBtn) cfgBtn.addEventListener("click", () => window.CDSCOApp.navigate("settings"));
    document.querySelectorAll("#chatSampleChips button").forEach((btn) => {
      btn.addEventListener("click", () => sendQuestion(btn.getAttribute("data-q")));
    });

    renderHistory();
  }

  return { render };
})();
