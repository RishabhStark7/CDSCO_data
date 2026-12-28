/* API client for CDSCO Regulatory Intelligence Engine */

window.CDSCOApi = (() => {
  async function request(path, options = {}) {
    const { timeoutMs = 25000, signal: extSignal, headers: extHeaders, ...fetchOpts } = options || {};
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timedOut = false;
    let timer = null;
    const onExtAbort = () => {
      if (ctrl) ctrl.abort();
    };
    if (extSignal && ctrl) {
      if (extSignal.aborted) {
        ctrl.abort();
      } else {
        extSignal.addEventListener("abort", onExtAbort, { once: true });
      }
    }
    if (ctrl && timeoutMs > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        ctrl.abort();
      }, timeoutMs);
    }

    let res;
    try {
      res = await fetch(path, {
        headers: { "Content-Type": "application/json", ...(extHeaders || {}) },
        ...fetchOpts,
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
    } catch (err) {
      if (timedOut) {
        const toErr = new Error("Search timed out while the regulatory database was busy. Please retry.");
        toErr.isTimeout = true;
        throw toErr;
      }
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
      if (extSignal && ctrl) extSignal.removeEventListener("abort", onExtAbort);
    }
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        msg = err.detail || err.message || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  function qs(params) {
    const sp = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
    });
    const s = sp.toString();
    return s ? `?${s}` : "";
  }

  return {
    qs,
    getOverview: () => request("/api/overview"),
    getOverviewInsights: (window = "30d") => request(`/api/overview/insights${qs({ window })}`),
    getCharts: () => request("/api/charts"),
    getFilterOptions: (opts = {}) => request("/api/filters/options", { timeoutMs: 6000, ...opts }),
    search: (params, opts = {}) => request(`/api/search${qs(params)}`, { timeoutMs: 25000, ...opts }),
    searchDrugs: (params, opts = {}) => request(`/api/search/drugs${qs(params)}`, { timeoutMs: 25000, ...opts }),
    getDrugsAZ: (params) => request(`/api/drugs/az${qs(params)}`),
    getDrugMonograph: (drugId, params = {}) =>
      request(`/api/drugs/${encodeURIComponent(drugId)}${qs(params)}`),
    exportDrugUrl: (drugId, format = "xlsx", params = {}) =>
      `/api/drugs/${encodeURIComponent(drugId)}/export/${format}${qs(params)}`,
    autocomplete: (q, category = "all", opts = {}) =>
      request(`/api/autocomplete${qs({ q, category })}`, { timeoutMs: 6000, ...opts }),
    getDecision: (id) => request(`/api/decisions/${id}`),
    correctDecision: (id, payload) =>
      request(`/api/decisions/${id}/correct`, { method: "PATCH", body: JSON.stringify(payload) }),
    verifyDecision: (id, payload) =>
      request(`/api/decisions/${id}/verify`, { method: "POST", body: JSON.stringify(payload) }),
    getTimeline: (params) => request(`/api/timeline${qs(params)}`),
    getReviewQueue: (status = "pending", category = "all", limit = 100) =>
      request(`/api/review-queue${qs({ status, category, limit })}`),
    resolveReviewQueueItem: (itemId, payload) =>
      request(`/api/review-queue/${itemId}/resolve`, { method: "POST", body: JSON.stringify(payload) }),
    getDataQuality: () => request("/api/data-quality"),
    getDataQualityDrilldown: (metric, limit = 100) =>
      request(`/api/data-quality/drilldown${qs({ metric, limit })}`),
    getDocuments: (params) => request(`/api/documents${qs(params)}`),
    ingestOfficialUrl: (payload) =>
      request("/api/documents/ingest-url", { method: "POST", body: JSON.stringify(payload) }),
    extractDocumentNow: (docId) =>
      request(`/api/documents/${docId}/extract`, { method: "POST" }),
    ingestSamples: () => request("/api/documents/ingest-samples", { method: "POST" }),
    getCommittees: () => request("/api/committees"),
    getManufacturers: (q = "", intended_use = "") =>
      request(`/api/manufacturers${qs({ q, intended_use })}`),
    getDrugs: (params = {}) => request(`/api/drugs${qs(params)}`),
    getApprovedSignals: (params = {}) => request(`/api/approvals/inferred${qs(params)}`),
    getRestrictions: (params = {}) => request(`/api/restrictions${qs(params)}`),
    getChatStatus: () => request("/api/chat/status"),
    askChat: (question, confirm_normalized = false, use_llm = true, signal = null, extra = {}) =>
      request("/api/chat", {
        method: "POST",
        timeoutMs: 90000,
        body: JSON.stringify({
          question,
          confirm_normalized,
          use_llm,
          ...(extra && extra.drug_id ? { drug_id: extra.drug_id } : {}),
          ...(extra && extra.intended_use ? { intended_use: extra.intended_use } : {}),
        }),
        ...(signal ? { signal } : {}),
      }),
    getUpdateStatus: () => request("/api/updates/status"),
    triggerUpdate: (payload = {}) =>
      request("/api/updates/trigger", { method: "POST", body: JSON.stringify(payload) }),
    syncRestrictions: () =>
      request("/api/updates/sync-restrictions", { method: "POST" }),
    checkUpdatesIfStale: (minIntervalMinutes = 15) =>
      request(`/api/updates/check-if-stale${qs({ min_interval_minutes: minIntervalMinutes })}`, { method: "POST" }),
    processPending: (payload = {}) =>
      request("/api/updates/process-pending", { method: "POST", body: JSON.stringify(payload) }),
    pauseUpdate: () =>
      request("/api/updates/pause", { method: "POST" }),
    checkSync: () => request("/api/sync/check", { method: "POST" }),
    getSyncHistory: () => request("/api/sync/history"),
    publishPackage: (payload) =>
      request("/api/sync/publish", { method: "POST", body: JSON.stringify(payload) }),
    getSettings: () => request("/api/settings"),
    saveSettings: (preferences) =>
      request("/api/settings", { method: "PUT", body: JSON.stringify({ preferences }) }),
    exportUrl: (format, params) => `/api/export/${format}${qs(params)}`,
  };
})();
