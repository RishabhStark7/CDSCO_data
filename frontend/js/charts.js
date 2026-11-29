/* Local zero-dependency SVG/HTML chart renderers (1mg Coral & Clinical Green palette) */

window.CDSCOCharts = (() => {
  const PALETTE = [
    "#ff6f61", "#1aab2a", "#2563eb", "#f59e0b", "#7c3aed",
    "#0891b2", "#dc2626", "#4b5563", "#059669", "#ea580c",
  ];

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderHorizontalBars(container, data, colorOverride = null) {
    if (!container) return;
    if (!data || !data.length) {
      container.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No data available yet.</div>`;
      return;
    }
    const maxVal = Math.max(...data.map((d) => d.value), 1);
    container.innerHTML = data
      .slice(0, 10)
      .map((item, idx) => {
        const pct = Math.max(4, Math.round((item.value / maxVal) * 100));
        const col = colorOverride || PALETTE[idx % PALETTE.length];
        return `
          <div class="bar-row" title="${esc(item.label)}: ${item.value}">
            <div class="bar-label">${esc(item.label)}</div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%;background:${col};"></div>
            </div>
            <div class="bar-val">${item.value}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderMonthlyColumns(container, data) {
    if (!container) return;
    if (!data || !data.length) {
      container.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No dated activity yet.</div>`;
      return;
    }
    const slice = data.slice(-12);
    const maxVal = Math.max(...slice.map((d) => d.value), 1);
    const w = 540;
    const h = 216;
    const padL = 32;
    const padB = 40;
    const padT = 20;
    const plotW = w - padL - 16;
    const plotH = h - padT - padB;
    const barGap = 8;
    const barW = Math.max(16, Math.floor((plotW - barGap * slice.length) / slice.length));

    const bars = slice
      .map((d, i) => {
        const bh = Math.max(4, Math.round((d.value / maxVal) * plotH));
        const x = padL + i * (barW + barGap) + 4;
        const y = padT + (plotH - bh);
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="4" fill="#ff6f61">
            <title>${esc(d.label)}: ${d.value}</title>
          </rect>
          <text x="${x + barW / 2}" y="${y - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#212121">${d.value}</text>
          <text x="${x + barW / 2}" y="${h - 14}" text-anchor="middle" font-size="10.5" fill="#666666">${esc(d.label)}</text>
        `;
      })
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:224px;">
        <line x1="${padL}" y1="${padT + plotH}" x2="${w - 8}" y2="${padT + plotH}" stroke="#d4d4d4" stroke-width="1"/>
        ${bars}
      </svg>
    `;
  }

  return { renderHorizontalBars, renderMonthlyColumns, esc };
})();
