/* Full-Screen Regulatory Assistant — Quiet Graphite Chat */

window.ChatbotView = (() => {
  const esc = window.CDSCOCharts.esc;
  const history = [];

  const SAMPLES = [
    "List all drugs approved for Phase 4 PMS or Phase 3 cleared",
    "List drugs banned for sale under Section 26A",
    "Show Schedule H1 and regulatory restrictions",
    "Is Vonoprazan + Amoxicillin approved?",
    "Is Amoxicillin + Serratiopeptidase banned?",
  ];

  function formatBotHtml(text) {
    return esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<span style='font-weight:500;color:var(--text-primary);'>$1</span>")
      .replace(/\n/g, "<br/>");
  }

  async function render(container) {
    const status = await CDSCOApi.getChatStatus();

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="section-head" style="margin-bottom:16px;">
            <h2 class="section-title">Regulatory assistant</h2>
            <div class="row-wrap" style="gap:8px;align-items:center;">
              ${DrugMonographView.intendedUseSelectHtml("chatIntendedUse", "all", "width:165px;")}
              ${!(status.available && status.model_installed) ? `<button class="btn btn-outline btn-sm" id="goOllamaSettings">Configure</button>` : ""}
            </div>
          </div>

          <div class="tab-strip" id="chatSampleChips" style="margin-bottom:16px;">
            ${SAMPLES.map((s) => `<button class="tab-chip" data-q="${esc(s)}">${esc(s)}</button>`).join("")}
          </div>

          <div class="chat-messages" id="chatMessages"></div>

          <div class="row-wrap" style="gap:8px;">
            <input type="text" id="chatInput" class="input" style="flex:1;"
              placeholder="Ask about a drug, approval, or committee decision" />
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
          if (m.role === "loading") {
            return `
              <div class="chat-bubble bot">
                <div class="text-xs muted" style="margin-bottom:8px;">${esc(m.text || "Checking CDSCO archive...")}</div>
                <button class="btn btn-outline btn-xs" data-chat-skip-ai="${idx}">Show instant local answer</button>
              </div>`;
          }
          const d = m.data;
          const st = d.regulatory_status || {};
          const stCls = (st.status_category || "").toLowerCase().includes("banned") || (st.status_category || "").toLowerCase().includes("prohibition") || (st.status_category || "").toLowerCase().includes("not recommended")
            ? "negative"
            : st.is_final_verified || st.is_inferred_approved
            ? "positive"
            : "warn";

          let extraHtml = "";
          const searchQ = (d.search_query || d.question || "").trim();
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
                <div class="row-wrap" style="justify-content:space-between;margin-bottom:6px;">
                  <div class="field-label" style="margin:0;">Sources (${d.citations.length}${d.records_found > d.citations.length ? ` of ${d.records_found.toLocaleString()}` : ""})</div>
                  ${searchQ ? `<button class="btn btn-outline btn-xs" data-chat-search="${esc(searchQ)}">View all ${d.records_found.toLocaleString()} in Search</button>` : ""}
                </div>
                ${d.citations
                  .map(
                    (c) => `
                  <div class="row-wrap" style="justify-content:space-between;background:var(--bg-card);padding:8px 12px;border-radius:8px;border:1px solid var(--hairline);font-size:12px;">
                    <div>
                      <span style="font-weight:500;">${esc(c.drug_name || "Record")}</span> &middot; <span class="muted">${esc(c.committee)}</span> <span class="mono muted">${esc(c.meeting_date || "—")}</span>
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
            extraHtml += `
              <div style="margin-top:12px;">
                ${searchQ ? `<div style="margin-bottom:8px;"><button class="btn btn-outline btn-sm" data-chat-search="${esc(searchQ)}">Open in Search</button></div>` : ""}
                ${SearchView.renderExternalSearchBlock(d.external_search, true)}
              </div>`;
          }

          return `
            <div class="chat-bubble bot">
              <div style="margin-bottom:8px;">
                <span class="status-tag ${stCls}">${esc(st.is_inferred_approved ? "Approved" : (st.status_category || "Status"))}</span>
              </div>
              <div class="text-sm secondary">${formatBotHtml(d.answer)}</div>
              ${extraHtml}
            </div>
          `;
        })
        .join("");

      msgBox.scrollTop = msgBox.scrollHeight;
      msgBox.querySelectorAll("[data-open-dec]").forEach((btn) => {
        btn.addEventListener("click", () => window.CDSCOApp.openDecisionModal(Number(btn.getAttribute("data-open-dec"))));
      });
      msgBox.querySelectorAll("[data-chat-search]").forEach((btn) => {
        btn.addEventListener("click", () => window.CDSCOApp.navigate("search", { query: btn.getAttribute("data-chat-search") || "" }));
      });
      msgBox.querySelectorAll("[data-confirm-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = history[Number(btn.getAttribute("data-confirm-idx"))];
          if (item) sendQuestion(item.data.question, true);
        });
      });
      msgBox.querySelectorAll("[data-chat-skip-ai]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = history[Number(btn.getAttribute("data-chat-skip-ai"))];
          if (item && item.skipFn) item.skipFn();
        });
      });
    }

    async function sendQuestion(question, confirmNormalized = false) {
      const q = (question || inputEl.value).trim();
      if (!q) return;
      inputEl.value = "";
      history.push({ role: "user", text: q });
      const controller = new AbortController();
      let settled = false;
      const fallbackToLocal = async () => {
        if (settled) return;
        settled = true;
        controller.abort();
        try {
          const iuEl = document.getElementById("chatIntendedUse");
          const iu = iuEl && iuEl.value !== "all" ? iuEl.value : "";
          const fastRes = await CDSCOApi.askChat(q, confirmNormalized, false, null, iu ? { intended_use: iu } : {});
          history[loadingIdx] = { role: "bot", data: fastRes };
        } catch (err2) {
          history[loadingIdx] = {
            role: "bot",
            data: {
              question: q,
              search_query: q,
              answer: `Error: ${err2.message}`,
              regulatory_status: { status_category: "Error" },
              citations: [],
              records_found: 0,
            },
          };
        }
        renderHistory();
      };
      const loadingIdx = history.push({
        role: "loading",
        text: "Checking CDSCO archive...",
        skipFn: fallbackToLocal,
      }) - 1;
      renderHistory();

      const timer = setTimeout(fallbackToLocal, 24000);
      try {
        const iuEl = document.getElementById("chatIntendedUse");
        const iu = iuEl && iuEl.value !== "all" ? iuEl.value : "";
        const res = await CDSCOApi.askChat(q, confirmNormalized, true, controller.signal, iu ? { intended_use: iu } : {});
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          history[loadingIdx] = { role: "bot", data: res };
          renderHistory();
        }
      } catch (_) {
        clearTimeout(timer);
        if (!settled) {
          await fallbackToLocal();
        }
      }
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
