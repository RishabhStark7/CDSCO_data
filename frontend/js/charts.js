/* Focused Telemetry Chart Moment + Editorial Text Reflow (unslop-calibrated) */

window.CDSCOCharts = (() => {
  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /** Clean single-line regulatory text for cards/snippets (removes PDF column line wraps). */
  function cleanText(raw) {
    if (!raw) return "";
    return String(raw)
      .replace(/\r\n?/g, "\n")
      .replace(/([A-Za-z])-\s*\n\s*([a-z])/g, "$1$2")
      .replace(/\s*\n+\s*/g, " ")
      .replace(/\s{2,}/g, " ")
      .replace(/\s+([,.;:)])/g, "$1")
      .replace(/\(\s+/g, "(")
      .trim();
  }

  /** Reflow narrow PDF column text into clean, full-width, consistently formatted paragraphs & list items. */
  function formatRegulatoryHtml(raw) {
    if (!raw) return `<p class="muted">Not available</p>`;
    const normalized = String(raw)
      .replace(/\r\n?/g, "\n")
      .replace(/([A-Za-z])-\s*\n\s*([a-z])/g, "$1$2");

    const lines = normalized.split("\n");
    const blocks = [];
    let current = "";
    let currentIsList = false;

    const LIST_RE = /^(?:(?:\d{1,2}|[a-z]|[ivx]{1,4})[.)]|\((?:\d{1,2}|[a-z]|[ivx]{1,4})\)|[•●▪\-–—])\s+/i;
    const NEW_PARA_RE = /^(?:After detailed deliberation|In light of|The committee (?:observed|noted|opined|deliberated|reviewed|recommended|agreed)|Accordingly\b|Further,|Subject to\b|Recommendation\s*[:\-]|Conditions?\s*[:\-]|Note\s*[:\-])/i;

    const flush = () => {
      const cleaned = current
        .replace(/\s{2,}/g, " ")
        .replace(/\s+([,.;:)])/g, "$1")
        .replace(/\(\s+/g, "(")
        .trim();
      if (cleaned) blocks.push({ text: cleaned, isList: currentIsList });
      current = "";
      currentIsList = false;
    };

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        flush();
        continue;
      }

      const isListLine = LIST_RE.test(line);
      const prevEndedSentence = /[.!?;:]$/.test(current.trim());
      const startsNewPara = prevEndedSentence && NEW_PARA_RE.test(line);

      if (isListLine) {
        flush();
        current = line;
        currentIsList = true;
      } else if (startsNewPara) {
        flush();
        current = line;
        currentIsList = false;
      } else {
        current = current ? `${current} ${line}` : line;
      }
    }
    flush();

    if (!blocks.length) return `<p class="muted">Not available</p>`;

    return blocks
      .map((b) =>
        b.isList
          ? `<p class="rec-item">${esc(b.text)}</p>`
          : `<p>${esc(b.text)}</p>`
      )
      .join("");
  }

  /** Ranked list with thin quiet graphite bars (lead item carries accent). */
  function renderHorizontalBars(container, data, highlightFirst = true) {
    if (!container) return;
    if (!data || !data.length) {
      container.innerHTML = `<div class="muted text-sm" style="padding:12px 0;">No data available</div>`;
      return;
    }
    const maxVal = Math.max(...data.map((d) => d.value), 1);
    container.innerHTML = data
      .slice(0, 7)
      .map((item, idx) => {
        const pct = Math.max(4, Math.round((item.value / maxVal) * 100));
        const col = highlightFirst && idx === 0 ? "#c92a38" : "#a3a3a3";
        return `
          <div class="bar-row" title="${esc(item.label)}: ${item.value}">
            <div class="bar-label">${esc(item.label)}</div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%;background:${col};"></div>
            </div>
            <div class="bar-val">${item.value.toLocaleString()}</div>
          </div>
        `;
      })
      .join("");
  }

  /** Primary Telemetry Chart Moment: muted graphite grid, mono labels, neutral bars + focused crimson accent on peak/latest period and smooth trend curve. */
  function renderMonthlyColumns(container, data) {
    if (!container) return;
    if (!data || !data.length) {
      container.innerHTML = `<div class="muted text-sm" style="padding:16px 0;">No dated activity yet</div>`;
      return;
    }
    const slice = data.slice(-12);
    const maxVal = Math.max(...slice.map((d) => d.value), 1);
    const yStep = Math.ceil(maxVal / 4 / 50) * 50 || Math.ceil(maxVal / 4) || 1;
    const yMax = Math.max(yStep * 4, maxVal);

    const w = 720;
    const h = 280;
    const padL = 44;
    const padR = 16;
    const padT = 24;
    const padB = 36;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const barGap = 12;
    const barW = Math.max(20, Math.floor((plotW - barGap * (slice.length - 1)) / slice.length));

    // Identify peak and latest indices for focused color
    let peakIdx = 0;
    slice.forEach((d, i) => {
      if (d.value >= slice[peakIdx].value) peakIdx = i;
    });
    const latestIdx = slice.length - 1;

    // Horizontal muted graphite gridlines
    const gridLines = [0, 1, 2, 3, 4]
      .map((step) => {
        const val = step * yStep;
        const y = padT + plotH - (val / yMax) * plotH;
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="rgba(23,23,23,0.07)" stroke-width="1"/>
          <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" fill="#737373">${val}</text>
        `;
      })
      .join("");

    // Smooth SVG polyline + soft area gradient under the telemetry curve
    const pts = slice.map((d, i) => {
      const cx = padL + i * (barW + barGap) + barW / 2;
      const cy = padT + plotH - (d.value / yMax) * plotH;
      return { x: cx, y: cy, val: d.value, label: d.label };
    });

    let linePath = "";
    let areaPath = "";
    if (pts.length > 1) {
      linePath = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
      for (let i = 1; i < pts.length; i++) {
        const prev = pts[i - 1];
        const curr = pts[i];
        const midX = ((prev.x + curr.x) / 2).toFixed(1);
        linePath += ` C ${midX} ${prev.y.toFixed(1)}, ${midX} ${curr.y.toFixed(1)}, ${curr.x.toFixed(1)} ${curr.y.toFixed(1)}`;
      }
      const baseY = (padT + plotH).toFixed(1);
      areaPath = `${linePath} L ${pts[pts.length - 1].x.toFixed(1)} ${baseY} L ${pts[0].x.toFixed(1)} ${baseY} Z`;
    }

    const bars = slice
      .map((d, i) => {
        const bh = Math.max(4, Math.round((d.value / yMax) * plotH));
        const x = padL + i * (barW + barGap);
        const y = padT + (plotH - bh);
        const isFocus = i === latestIdx || i === peakIdx;
        const fill = i === peakIdx ? "#c92a38" : i === latestIdx ? "#171717" : "#e4e4e7";
        const labelCol = isFocus ? "#171717" : "#737373";
        const shortLabel = d.label.length === 7 ? d.label.slice(2) : d.label;
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${bh}" rx="4" fill="${fill}">
            <title>${esc(d.label)}: ${d.value.toLocaleString()} decisions</title>
          </rect>
          ${isFocus ? `<text x="${x + barW / 2}" y="${y - 8}" text-anchor="middle" font-size="11" font-weight="500" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" fill="#171717">${d.value}</text>` : ""}
          <text x="${x + barW / 2}" y="${h - 12}" text-anchor="middle" font-size="11" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" fill="${labelCol}">${esc(shortLabel)}</text>
        `;
      })
      .join("");

    const dots = pts
      .map((p, i) => {
        const isFocus = i === peakIdx || i === latestIdx;
        return isFocus
          ? `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3.5" fill="#ffffff" stroke="${i === peakIdx ? "#c92a38" : "#171717"}" stroke-width="2"/>`
          : "";
      })
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;max-height:288px;display:block;">
        <defs>
          <linearGradient id="telAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#c92a38" stop-opacity="0.14"/>
            <stop offset="100%" stop-color="#c92a38" stop-opacity="0.0"/>
          </linearGradient>
        </defs>
        ${gridLines}
        ${areaPath ? `<path d="${areaPath}" fill="url(#telAreaGrad)"/>` : ""}
        ${bars}
        ${linePath ? `<path d="${linePath}" fill="none" stroke="#c92a38" stroke-width="1.75" stroke-linecap="round"/>` : ""}
        ${dots}
      </svg>
    `;
  }

  return { renderHorizontalBars, renderMonthlyColumns, esc, cleanText, formatRegulatoryHtml };
})();
