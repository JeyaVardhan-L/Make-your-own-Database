  /* ---------- chapter 13 ---------- */

  const svgNode = (tag, attributes = {}, ...kids) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...kids);
    return node;
  };

  figures.map = (body) => {
    const all = [...MAP.events.map((e) => [e[2], e[3]]), ...MAP.queries.map((q) => q.at)];
    const low = [0, 1].map((k) => Math.min(...all.map((p) => p[k]))), high = [0, 1].map((k) => Math.max(...all.map((p) => p[k])));
    const board = svgNode("svg", { class: "map", role: "img" }), list = el("div"), say = readout();
    let size = [], now = 0, picked = null;
    const spot = (p) => [14 + (p[0] - low[0]) / (high[0] - low[0]) * (size[0] - 28), 14 + (p[1] - low[1]) / (high[1] - low[1]) * (size[1] - 28)];
    function draw() {
      const width = Math.round(board.parentNode?.clientWidth || 600), query = MAP.queries[now], near = query.best.map((b) => b[0]);
      size = [width, Math.round(Math.min(380, Math.max(260, width * 0.55)))];
      board.setAttribute("viewBox", `0 0 ${size.join(" ")}`);
      board.setAttribute("aria-label", `Map of 200 events. The search text is a blue square, and the five nearest events are blue dots. The table below lists them.`);
      const dots = MAP.events.map((e, i) => {
        const [x, y] = spot([e[2], e[3]]), place = near.indexOf(i);
        const dot = svgNode("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: place < 0 ? 4 : 6, class: `${place < 0 ? "" : "near"} ${i === picked ? "picked" : ""}` });
        dot.addEventListener("click", () => { picked = i; draw(); say.say(`<b>${e[0]}.</b> ${e[1]}`); });
        return dot;
      });
      const [qx, qy] = spot(query.at);
      board.replaceChildren(...dots.filter((d) => !d.classList.contains("near")), ...dots.filter((d) => d.classList.contains("near")),
        svgNode("rect", { x: (qx - 7).toFixed(1), y: (qy - 7).toFixed(1), width: 14, height: 14, class: "query" }));
      list.replaceChildren(grid(["", "nearest events", "distance"], query.best.map(([i, d], k) => [k + 1, MAP.events[i][0], d.toFixed(3)]), [0, 2]));
    }
    const ask = (i) => { now = i; picked = null; draw(); const first = MAP.events[MAP.queries[i].best[0][0]]; say.say(`The search text is the blue square. The nearest event is <b>${first[0]}:</b> ${first[1]}`); };
    const wrap = el("div", { class: "mapbox" }, board);
    body.append(controls(choice(MAP.queries.map((q) => `\u201c${q.text}\u201d`), ask)), wrap, list, say);
    ask(0);
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(wrap);
  };

  figures.measure = (body) => {
    const board = svgNode("svg", { class: "map arrows", viewBox: "-150 -120 300 240", role: "img", "aria-label": "Two arrows that start at the same point" }), values = el("div"), say = readout();
    const a = [0.9, 0.45];
    let turn = 40, length = 1;
    const arrow = (v, css) => {
      const [x, y] = [v[0] * 72, -v[1] * 72], l = Math.hypot(x, y) || 1, ux = x / l, uy = y / l;
      return [svgNode("path", { class: css, d: `M0 0L${x.toFixed(1)} ${y.toFixed(1)}` }), svgNode("path", { class: css, d: `M${(x - 8 * ux - 5 * uy).toFixed(1)} ${(y - 8 * uy + 5 * ux).toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}L${(x - 8 * ux + 5 * uy).toFixed(1)} ${(y - 8 * uy - 5 * ux).toFixed(1)}` })];
    };
    function draw() {
      const base = Math.atan2(a[1], a[0]), size = Math.hypot(...a) * length, angle = base + turn * Math.PI / 180, b = [Math.cos(angle) * size, Math.sin(angle) * size];
      const dot = a[0] * b[0] + a[1] * b[1], ruler = Math.hypot(a[0] - b[0], a[1] - b[1]), cos = 1 - dot / (Math.hypot(...a) * size);
      const line = svgNode("path", { class: "ruler", d: `M${a[0] * 72} ${-a[1] * 72}L${(b[0] * 72).toFixed(1)} ${(-b[1] * 72).toFixed(1)}` });
      board.replaceChildren(line, ...arrow(a, "first"), ...arrow(b, "second"));
      const show = (x) => (Math.abs(x) < 0.0005 ? 0 : x).toFixed(3);
      values.replaceChildren(grid(["sign", "what it measures", "value"], [["<->", "the dashed line", show(ruler)], ["<=>", "the angle only", show(cos)], ["<#>", "angle and lengths", show(-dot)]], [2]));
      say.say(turn === 0 && length !== 1 ? "Both arrows point the same way, and only the length differs. <b>For the cosine distance they are the same.</b>" : turn === 0 ? "Both arrows are the same." : turn === 180 ? "The arrows point in opposite directions. <b>The cosine distance has its largest value, 2.</b>" : "Change the length, and watch which values stay the same.");
    }
    body.append(el("div", { class: "pair" }, el("div", { class: "mapbox small" }, board), values), say,
      slider("Angle", 0, 18, turn / 10, (v) => { turn = v * 10; draw(); }, (v) => `${v * 10}\u00b0`),
      slider("Length", 5, 15, 10, (v) => { length = v / 10; draw(); }, (v) => (v / 10).toFixed(1)));
    draw();
  };
