/* Local zero-dependency SVG/HTML chart renderers (Zomato Crimson & Approval Green) */

window.CDSCOCharts = (() => {
  const PALETTE = [
    "#e23744", "#267e3e", "#57534e", "#c87412", "#244f8c",
    "#78716c", "#b42318", "#1d6431", "#a15c07", "#44403c",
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
      container.innerHTML = `<div class="muted text-sm" style="padding:12px 0;">No data yet.</div>`;
      return;
    }
    const maxVal = Math.max(...data.map((d) => d.value), 1);
    container.innerHTML = data
      .slice(0, 8)
      .map((item, idx) => {
        const pct = Math.max(5, Math.round((item.value / maxVal) * 100));
        const col = colorOverride || PALETTE[idx % PALETTE.length];
        return `
          <div class="bar-row" title="${esc(item.label)}: ${item.value}">
            <div class="bar-label">${esc(item.label)}</div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%;background:linear-gradient(180deg, ${col} 0%, ${col}dd 100%);"></div>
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
      container.innerHTML = `<div class="muted text-sm" style="padding:12px 0;">No dated activity yet.</div>`;
      return;
    }
    const slice = data.slice(-10);
    const maxVal = Math.max(...slice.map((d) => d.value), 1);
    const w = 520;
    const h = 200;
    const padL = 24;
    const padB = 34;
    const padT = 22;
    const plotW = w - padL - 12;
    const plotH = h - padT - padB;
    const barGap = 10;
    const barW = Math.max(18, Math.floor((plotW - barGap * slice.length) / slice.length));

    const bars = slice
      .map((d, i) => {
        const bh = Math.max(6, Math.round((d.value / maxVal) * plotH));
        const x = padL + i * (barW + barGap) + 4;
        const y = padT + (plotH - bh);
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="6" fill="url(#zBarGrad)">
            <title>${esc(d.label)}: ${d.value}</title>
          </rect>
          <text x="${x + barW / 2}" y="${y - 6}" text-anchor="middle" font-size="11" font-weight="700" fill="#1c1917">${d.value}</text>
          <text x="${x + barW / 2}" y="${h - 12}" text-anchor="middle" font-size="10.5" fill="#78716c">${esc(d.label)}</text>
        `;
      })
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:210px;">
        <defs>
          <linearGradient id="zBarGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#ef4b57"/>
            <stop offset="100%" stop-color="#c42330"/>
          </linearGradient>
        </defs>
        <line x1="${padL}" y1="${padT + plotH}" x2="${w - 8}" y2="${padT + plotH}" stroke="rgba(28,25,23,0.12)" stroke-width="1"/>
        ${bars}
      </svg>
    `;
  }

  return { renderHorizontalBars, renderMonthlyColumns, esc };
})();
