/* Full-Screen AI Assistant View — Clean Skeuomorphic Chat */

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
        <div class="card">
          <div class="section-head" style="margin-bottom:14px;">
            <div>
              <h2 class="section-title">Ask Regulatory AI</h2>
              <p class="section-sub">
                ${status.available && status.model_installed ? `Local AI active (${esc(status.configured_model)})` : "Database search mode (local AI offline)"}
              </p>
            </div>
            ${!(status.available && status.model_installed) ? `<button class="btn btn-outline btn-sm" id="goOllamaSettings">Configure AI</button>` : ""}
          </div>

          <div class="pill-bar" id="chatSampleChips" style="margin-bottom:16px;">
            ${SAMPLES.map((s) => `<button class="pill" data-q="${esc(s)}">${esc(s)}</button>`).join("")}
          </div>

          <div class="chat-messages" id="chatMessages">
            ${
              history.length === 0
                ? `<div class="muted text-sm" style="padding:24px 8px;">Ask about drug approvals, Phase IV/PMS, FDCs, or committee recommendations.</div>`
                : ""
            }
          </div>

          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="chatInput" class="input" style="flex:1;"
              placeholder="Ask a question..." />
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
                  <div class="row-wrap" style="justify-content:space-between;background:var(--well-bottom);padding:8px 12px;border-radius:10px;font-size:12.5px;">
                    <div>
                      <strong>${esc(c.drug_name || "Record")}</strong> &middot; ${esc(c.committee)} (${esc(c.meeting_date || "—")})
                    </div>
                    <div class="row-wrap">
                      <button class="btn btn-outline btn-xs" data-open-dec="${c.decision_id}">Details</button>
                      ${c.original_pdf_url ? `<a class="btn btn-outline btn-xs" href="${esc(c.original_pdf_url)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}
                    </div>
                  </div>`
                  )
                  .join("")}
              </div>
            `;
          }

          if (d.records_found === 0 && d.external_search) {
            extraHtml += `<div style="margin-top:12px;">${SearchView.renderExternalSearchBlock(d.external_search, true)}</div>`;
          }

          return `
            <div class="chat-bubble bot">
              <div style="margin-bottom:8px;">
                <span class="badge ${stBadge}">${esc(st.status_category || "Status")}</span>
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
    if (cfgBtn) cfgBtn.addEventListener("click", () => window.CDSCOApp.navigate("updates"));
    document.querySelectorAll("#chatSampleChips button").forEach((btn) => {
      btn.addEventListener("click", () => sendQuestion(btn.getAttribute("data-q")));
    });

    renderHistory();
  }

  return { render };
})();
