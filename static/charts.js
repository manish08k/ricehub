"use strict";
/* Small SVG charts: column chart (daily sales), line chart (price trends), horizontal bars. No libraries.
   Specs: marks are thin (bars <= 24px, 4px rounded data-end, lines 2px, markers >= 8px with a 2px surface ring), hairline grid,
   a legend for 2+ series, a hover/keyboard readout, and a table view for every chart. Colours are CSS tokens (see features.css). */

const SVGNS = "http://www.w3.org/2000/svg";
function svg(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}

function niceTicks(max, n = 4) {
  if (max <= 0) return [0, 1];
  const raw = max / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const out = [];
  for (let v = 0; v < max + step * 0.999; v += step) out.push(+v.toFixed(6));
  return out;
}
function axisFormatter(max, money) {            // one style per axis: full numbers under 10,000, then K, then lakh (L)
  const pre = money ? "₹" : "";
  const z = (f) => (v) => (v === 0 ? pre + "0" : f(v));
  if (max >= 1e5) return z((v) => pre + +(v / 1e5).toFixed(2) + "L");
  if (max >= 1e4) return z((v) => pre + +(v / 1e3).toFixed(1) + "K");
  return (v) => pre + Math.round(v * 100) / 100;
}

function vizTable(headers, rows, caption) {   // the table view: every value reachable without hovering
  return h("details", { class: "viz-table" }, h("summary", {}, t("viewTable")),
    h("div", { class: "table-wrap" }, h("table", {}, caption ? h("caption", { class: "sr" }, caption) : null,
      h("thead", {}, h("tr", {}, headers.map((x) => h("th", {}, x)))),
      h("tbody", {}, rows.map((r) => h("tr", {}, r.map((x) => h("td", {}, x))))))));
}

function legend(series) {                      // line keys for lines; always present for two or more series
  return h("div", { class: "viz-legend" }, series.map((s) => h("span", {}, h("i", { style: `background:${s.color}` }), s.name)));
}

function tooltipPos(tip, box, x, y) {
  const w = tip.offsetWidth || 140, bw = box.clientWidth;
  tip.style.left = Math.max(4, Math.min(bw - w - 4, x + 12)) + "px";
  tip.style.top = Math.max(0, y - 8) + "px";
}

function watchResize(box, draw) {
  let last = 0;
  const run = () => { const w = box.clientWidth; if (w && Math.abs(w - last) > 1) { last = w; draw(); } };
  if (window.ResizeObserver) new ResizeObserver(run).observe(box); else window.addEventListener("resize", run);
  requestAnimationFrame(run);
}

// ---------------------------------------------------------------- column chart (one series)
function barChart({ data, format, aria, height = 220, money = true, valueName = "Value", color = "var(--series-1)" }) {
  const box = h("div", { class: "viz", tabindex: "0", role: "img", "aria-label": aria });
  const tip = h("div", { class: "viz-tip", hidden: true });
  let active = -1;
  const fmt = format || inr;
  const max = Math.max(0, ...data.map((d) => d.value));

  function draw() {
    box.querySelector("svg")?.remove();
    const W = box.clientWidth || 600, H = height, m = { l: 46, r: 8, t: 18, b: 26 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const ticks = niceTicks(max), top = ticks[ticks.length - 1], af = axisFormatter(top, money);
    const y = (v) => m.t + ih - (v / top) * ih;
    const slot = iw / data.length, bw = Math.min(24, Math.max(2, slot - Math.min(4, slot * 0.35)));
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, "aria-hidden": "true" });
    ticks.forEach((tk) => root.append(svg("line", { x1: m.l, x2: W - m.r, y1: y(tk), y2: y(tk), class: tk === 0 ? "viz-axis" : "viz-grid" }),
      svg("text", { x: m.l - 6, y: y(tk) + 4, "text-anchor": "end", class: "viz-tick" }, af(tk))));
    const labelAt = new Set([0, Math.floor((data.length - 1) / 2), data.length - 1]);
    data.forEach((d, i) => {
      const x = m.l + slot * i + (slot - bw) / 2, hgt = Math.max(0, (d.value / top) * ih), y0 = m.t + ih, r = Math.min(4, hgt, bw / 2);
      if (hgt > 0) root.append(svg("path", { class: "viz-bar", "data-i": i, style: `fill:${color}`,
        d: hgt < 4 ? `M${x},${y0} h${bw} v${-hgt} h${-bw}Z` : `M${x},${y0} V${y0 - hgt + r} a${r},${r} 0 0 1 ${r},${-r} H${x + bw - r} a${r},${r} 0 0 1 ${r},${r} V${y0}Z` }));
      if (labelAt.has(i)) root.append(svg("text", { x: Math.min(W - 4, Math.max(m.l, x + bw / 2)), y: H - 8, class: "viz-tick",
        "text-anchor": i === 0 ? "start" : i === data.length - 1 ? "end" : "middle" }, d.label));
    });
    const peak = data.reduce((a, d, i) => (d.value > data[a].value ? i : a), 0);   // label only the extreme; the rest is in the tooltip and table
    if (max > 0) root.append(svg("text", { x: m.l + slot * peak + slot / 2, y: y(data[peak].value) - 5, "text-anchor": "middle", class: "viz-peak" }, fmt(data[peak].value)));
    data.forEach((d, i) => root.append(svg("rect", { x: m.l + slot * i, y: m.t, width: slot, height: ih + 4, fill: "transparent", "data-hit": i,   // hit target: the whole column slot
      onpointermove: null })));
    box.prepend(root);
    root.querySelectorAll("[data-hit]").forEach((r) => {
      r.addEventListener("pointerenter", () => show(+r.dataset.hit, W, m, slot, y, top));
      r.addEventListener("pointermove", () => show(+r.dataset.hit, W, m, slot, y, top));
      r.addEventListener("pointerleave", hide);
    });
    box._geo = { W, m, slot, y, top };
    if (active >= 0) show(active, W, m, slot, y, top);
  }
  function show(i, W, m, slot, y, top) {
    active = i;
    const d = data[i];
    box.querySelectorAll(".viz-bar").forEach((b) => b.classList.toggle("hot", +b.dataset.i === i));
    tip.replaceChildren(h("div", { class: "viz-tip-h" }, d.full || d.label), h("div", { class: "viz-tip-row" }, h("i", { style: `background:${color}` }), h("b", {}, fmt(d.value)), h("span", {}, " " + valueName)),
      d.sub ? h("div", { class: "viz-tip-sub" }, d.sub) : null);
    tip.hidden = false;
    tooltipPos(tip, box, m.l + slot * i + slot / 2, y(d.value));
  }
  function hide() { active = -1; tip.hidden = true; box.querySelectorAll(".viz-bar.hot").forEach((b) => b.classList.remove("hot")); }
  box.addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const n = data.length;
    active = e.key === "Home" ? 0 : e.key === "End" ? n - 1 : Math.min(n - 1, Math.max(0, (active < 0 ? n : active) + (e.key === "ArrowRight" ? 1 : -1)));
    const g = box._geo; show(active, g.W, g.m, g.slot, g.y, g.top);
  });
  box.addEventListener("blur", hide);
  box.append(tip);
  watchResize(box, draw);
  return h("div", {}, box, vizTable([t("date"), valueName, ""], data.map((d) => [d.full || d.label, fmt(d.value), d.sub || ""])));
}

// ---------------------------------------------------------------- line chart (1..4 series on a shared time axis)
function lineChart({ series, format, aria, height = 260, money = true, yLabel }) {
  const all = series.flatMap((s) => s.points);
  const box = h("div", { class: "viz", tabindex: "0", role: "img", "aria-label": aria });
  const tip = h("div", { class: "viz-tip", hidden: true });
  const times = [...new Set(all.map((p) => p.t))].sort((a, b) => a - b);
  const fmt = format || inr;
  let active = -1;
  const DAY = 86400000;

  function draw() {
    box.querySelector("svg")?.remove();
    const W = box.clientWidth || 600, H = height, labels = W >= 520;
    const m = { l: 46, r: labels ? 104 : 14, t: 14, b: 28 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const vals = all.map((p) => p.v), lo = Math.min(...vals), hi = Math.max(...vals);
    const ticks = niceTicks(hi * 1.05 - Math.max(0, Math.floor(lo * 0.9)), 4).map((v) => v + Math.max(0, Math.floor(lo * 0.9)));
    const base = ticks[0], top = ticks[ticks.length - 1], af = axisFormatter(top, money);
    const t0 = times[0], t1 = times[times.length - 1] || t0 + 1;
    const X = (tt) => m.l + (t1 === t0 ? iw / 2 : ((tt - t0) / (t1 - t0)) * iw), Y = (v) => m.t + ih - ((v - base) / (top - base || 1)) * ih;
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, "aria-hidden": "true" });
    ticks.forEach((tk, i) => root.append(svg("line", { x1: m.l, x2: W - m.r, y1: Y(tk), y2: Y(tk), class: i === 0 ? "viz-axis" : "viz-grid" }),
      svg("text", { x: m.l - 6, y: Y(tk) + 4, "text-anchor": "end", class: "viz-tick" }, af(tk))));
    const idx = [0, Math.floor((times.length - 1) / 2), times.length - 1];
    [...new Set(idx)].forEach((i) => root.append(svg("text", { x: X(times[i]), y: H - 8, class: "viz-tick", "text-anchor": i === 0 ? "start" : i === times.length - 1 ? "end" : "middle" },
      new Date(times[i]).toLocaleDateString("en-IN", { day: "numeric", month: "short" }))));
    const ends = [];
    series.forEach((s) => {
      if (!s.points.length) return;
      const d = s.points.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
      root.append(svg("path", { d, class: "viz-line", style: `stroke:${s.color}` }));
      const last = s.points[s.points.length - 1];
      root.append(svg("circle", { cx: X(last.t), cy: Y(last.v), r: 4, class: "viz-dot", style: `fill:${s.color}` }));
      ends.push({ s, x: X(last.t), y: Y(last.v) });
    });
    // direct labels ride the line ends; if two would collide we skip them (the legend carries identity) instead of nudging
    if (labels && ends.length) {
      const sorted = [...ends].sort((a, b) => a.y - b.y);
      const crowded = sorted.some((e, i) => i && e.y - sorted[i - 1].y < 15);
      if (!crowded) ends.forEach((e) => root.append(svg("text", { x: e.x + 10, y: e.y + 4, class: "viz-endlabel" }, e.s.name.split(" (")[0])));
    }
    const cross = svg("line", { class: "viz-cross", y1: m.t, y2: m.t + ih, x1: 0, x2: 0, style: "display:none" });
    const dots = svg("g", {});
    root.append(cross, dots);
    const hit = svg("rect", { x: m.l, y: m.t, width: iw, height: ih + 6, fill: "transparent" });
    root.append(hit);
    box.prepend(root);

    const at = (i) => {
      active = i;
      const tt = times[i], x = X(tt);
      cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.style.display = "";
      dots.replaceChildren();
      const rows = [];
      series.forEach((s) => {
        const near = s.points.reduce((b, p) => (Math.abs(p.t - tt) < Math.abs(b.t - tt) ? p : b), s.points[0] || { t: Infinity, v: 0 });
        const has = s.points.length && Math.abs(near.t - tt) <= 4 * DAY;
        if (has) dots.append(svg("circle", { cx: x, cy: Y(near.v), r: 4, class: "viz-dot", style: `fill:${s.color}` }));
        rows.push(h("div", { class: "viz-tip-row" }, h("i", { style: `background:${s.color}` }), h("b", {}, has ? fmt(near.v) : "–"), h("span", {}, " " + s.name)));
      });
      tip.replaceChildren(h("div", { class: "viz-tip-h" }, new Date(tt).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })), rows);
      tip.hidden = false;
      tooltipPos(tip, box, x, m.t + 10);
    };
    box._at = at;
    const pick = (ev) => { const r = root.getBoundingClientRect(), px = ev.clientX - r.left; let best = 0; times.forEach((tt, i) => { if (Math.abs(X(tt) - px) < Math.abs(X(times[best]) - px)) best = i; }); at(best); };
    hit.addEventListener("pointermove", pick); hit.addEventListener("pointerdown", pick);
    hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.style.display = "none"; dots.replaceChildren(); active = -1; });
    if (active >= 0) at(active);
  }
  box.addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key) || !box._at) return;
    e.preventDefault();
    const n = times.length;
    box._at(e.key === "Home" ? 0 : e.key === "End" ? n - 1 : Math.min(n - 1, Math.max(0, (active < 0 ? n : active) + (e.key === "ArrowRight" ? 1 : -1))));
  });
  box.append(tip);
  watchResize(box, draw);
  const rows = times.map((tt) => [new Date(tt).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }),
    ...series.map((s) => { const p = s.points.find((q) => q.t === tt); return p ? fmt(p.v) : "–"; })]);
  return h("div", {}, series.length > 1 ? legend(series) : null, yLabel ? h("div", { class: "small mute" }, yLabel) : null, box,
    vizTable([t("date"), ...series.map((s) => s.name)], rows));
}

// ---------------------------------------------------------------- horizontal bars (value at the tip)
function hbars(rows, format) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  const fmt = format || inr;
  return h("div", { class: "hbars viz" }, rows.map((r) => h("div", { class: "hbar" },
    h("div", { class: "hbar-label" }, h("span", {}, r.label), r.sub ? h("span", { class: "mute small" }, r.sub) : null),
    h("div", { class: "hbar-track" }, h("div", { class: "hbar-fill", style: `width:${Math.max(1, (r.value / max) * 100)}%` }), h("span", { class: "hbar-val" }, fmt(r.value))))));
}
