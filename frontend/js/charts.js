/* Lightweight zero-dependency local chart renderers (HTML/SVG) */

window.CDSCOCharts = (() => {
  const PALETTE = [
    "#0f2942", "#0d9488", "#1d4ed8", "#0f766e", "#d97706",
    "#be123c", "#475569", "#0369a1", "#15803d", "#7c3aed",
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
      container.innerHTML = `<div class="muted text-sm" style="padding:20px 0;">No data indexed yet for this chart.</div>`;
      return;
    }
    const maxVal = Math.max(...data.map((d) => d.value), 1);
    container.innerHTML = data
      .slice(0, 12)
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
      container.innerHTML = `<div class="muted text-sm" style="padding:20px 0;">No dated regulatory activity available yet.</div>`;
      return;
    }
    const slice = data.slice(-14);
    const maxVal = Math.max(...slice.map((d) => d.value), 1);
    const w = 540;
    const h = 210;
    const padL = 34;
    const padB = 42;
    const padT = 18;
    const plotW = w - padL - 12;
    const plotH = h - padT - padB;
    const barGap = 8;
    const barW = Math.max(14, Math.floor((plotW - barGap * slice.length) / slice.length));

    const bars = slice
      .map((d, i) => {
        const bh = Math.max(4, Math.round((d.value / maxVal) * plotH));
        const x = padL + i * (barW + barGap) + 4;
        const y = padT + (plotH - bh);
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="4" fill="#0d9488">
            <title>${esc(d.label)}: ${d.value} decisions</title>
          </rect>
          <text x="${x + barW / 2}" y="${y - 4}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f2942">${d.value}</text>
          <text x="${x + barW / 2}" y="${h - 14}" text-anchor="middle" font-size="10" fill="#64748b">${esc(d.label)}</text>
        `;
      })
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:230px;">
        <line x1="${padL}" y1="${padT + plotH}" x2="${w - 8}" y2="${padT + plotH}" stroke="#cbd5e1" stroke-width="1"/>
        ${bars}
      </svg>
    `;
  }

  return { renderHorizontalBars, renderMonthlyColumns, esc };
})();
