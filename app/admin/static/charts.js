// Small SVG charts for the Analytics tab. No library: <div data-line='{labels, zero, series:[{name, values}]}'>
// and <div data-bars='{labels, name, values}'>. Every chart also has a plain table next to it in the page.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const H = 200, TOP = 12, BOTTOM = 24, LEFT = 40, RIGHT = 12;
  const svg = (tag, attrs, parent) => {
    const el = document.createElementNS(NS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  };
  const html = (tag, cls, text, parent) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    if (parent) parent.appendChild(el);
    return el;
  };
  const short = (n) => (n >= 1e6 ? +(n / 1e6).toFixed(2) + "M" : n >= 1e4 ? +(n / 1e3).toFixed(1) + "K" : n.toLocaleString("en-US"));

  // Round axis ticks, whole numbers only.
  function ticks(lo, hi) {
    const raw = Math.max((hi - lo) / 3, 1), mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    const out = [];
    for (let v = Math.floor(lo / step) * step; ; v += step) { out.push(v); if (v >= hi) return out; }
  }

  function draw(box, d, bars) {
    box.textContent = "";
    const series = bars ? [{ name: d.name, values: d.values }] : d.series;
    const all = series.flatMap((s) => s.values), n = d.labels.length;
    const t = ticks(bars || d.zero ? 0 : Math.min(...all), Math.max(...all, 1));
    const lo = t[0], hi = t[t.length - 1], W = box.clientWidth;
    const slot = (W - LEFT - RIGHT) / (bars ? n : Math.max(n - 1, 1));
    const x = (i) => LEFT + slot * (bars ? i + 0.5 : i);
    const y = (v) => TOP + (H - TOP - BOTTOM) * (1 - (v - lo) / (hi - lo));

    if (series.length > 1) {
      const legend = html("div", "legend", null, box);
      series.forEach((s, i) => { const item = html("span", null, null, legend); html("i", "key s" + (i + 1), null, item); item.append(s.name); });
    }
    const root = svg("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0,
      "aria-label": series.map((s) => s.name).join(", ") + ". Use the arrow keys to read values." }, box);
    for (const v of t) {
      svg("line", { x1: LEFT, x2: W - RIGHT, y1: y(v), y2: y(v), class: "grid-line" }, root);
      svg("text", { x: LEFT - 6, y: y(v) + 4, "text-anchor": "end" }, root).textContent = short(v);
    }
    const every = Math.ceil(n / Math.max(Math.floor((W - LEFT) / 64), 1));
    for (let i = 0; i < n; i += every) {
      const edge = !bars && i === 0 ? "start" : !bars && x(i) > W - 30 ? "end" : "middle";
      svg("text", { x: x(i), y: H - 6, "text-anchor": edge }, root).textContent = d.labels[i];
    }

    const cross = bars ? null : svg("line", { y1: TOP, y2: H - BOTTOM, class: "cross", visibility: "hidden" }, root);
    const marks = [];
    if (bars) {
      const w = Math.min(slot - 2, 24), base = y(0);
      d.values.forEach((v, i) => {
        const h = base - y(v), r = Math.min(4, h, w / 2), l = x(i) - w / 2;
        marks.push(svg("path", { class: "col", d: v ? `M${l},${base}V${y(v) + r}q0,${-r} ${r},${-r}H${l + w - r}q${r},0 ${r},${r}V${base}Z` : "" }, root));
      });
    } else {
      series.forEach((s, i) => {
        svg("path", { class: "ln s" + (i + 1), d: s.values.map((v, j) => (j ? "L" : "M") + x(j) + "," + y(v)).join("") }, root);
      });
      series.forEach((s, i) => marks.push(svg("circle", { r: 4, class: "dot s" + (i + 1), cx: x(n - 1), cy: y(s.values[n - 1]) }, root)));
    }

    const tip = html("div", "tip", null, box);
    let at = -1;
    function show(i) {
      at = Math.max(0, Math.min(n - 1, i));
      tip.textContent = "";
      html("div", "mut", d.labels[at], tip);
      series.forEach((s, k) => {
        const row = html("div", null, null, tip);
        if (series.length > 1) html("i", "key s" + (k + 1), null, row);
        html("b", null, s.values[at].toLocaleString("en-US"), row);
        row.append(" " + s.name);
      });
      if (bars) marks.forEach((m, k) => m.classList.toggle("dim", k !== at));
      else {
        cross.setAttribute("x1", x(at)); cross.setAttribute("x2", x(at)); cross.setAttribute("visibility", "visible");
        marks.forEach((m, k) => { m.setAttribute("cx", x(at)); m.setAttribute("cy", y(series[k].values[at])); });
      }
      tip.style.display = "block";
      tip.style.top = root.getBoundingClientRect().top - box.getBoundingClientRect().top + "px";
      const right = x(at) + 12 + tip.offsetWidth > W;
      tip.style.left = Math.max(0, right ? x(at) - 12 - tip.offsetWidth : x(at) + 12) + "px";
    }
    function hide() {
      tip.style.display = "none"; at = -1;
      if (bars) marks.forEach((m) => m.classList.remove("dim"));
      else {
        cross.setAttribute("visibility", "hidden");
        marks.forEach((m, k) => { m.setAttribute("cx", x(n - 1)); m.setAttribute("cy", y(series[k].values[n - 1])); });
      }
    }
    const find = (e) => show(Math.round((e.clientX - root.getBoundingClientRect().left - LEFT) / slot - (bars ? 0.5 : 0)));
    root.addEventListener("pointermove", find);
    root.addEventListener("pointerdown", find);
    root.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hide(); }); // a tap keeps its values on screen
    root.addEventListener("blur", hide);
    root.addEventListener("keydown", (e) => {
      const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (move) { e.preventDefault(); show(at < 0 ? n - 1 : at + move); } else if (e.key === "Escape") hide();
    });
  }

  for (const box of document.querySelectorAll("[data-line],[data-bars]")) {
    const bars = box.hasAttribute("data-bars"), d = JSON.parse(box.dataset.line || box.dataset.bars);
    let width = 0;
    new ResizeObserver(() => { if (box.clientWidth && box.clientWidth !== width) { width = box.clientWidth; draw(box, d, bars); } }).observe(box);
  }
})();
