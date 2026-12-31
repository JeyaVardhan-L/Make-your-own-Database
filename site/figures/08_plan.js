  /* ---------- chapter 8 ---------- */

  const NS = "http://www.w3.org/2000/svg";
  /** One element of a drawing. */
  function draw2(tag, attrs, ...kids) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  }

  /**
   * A small chart with lines. `x` and `y` are [from, to]; every line is { name, css, points }.
   * Redrawn at the real width, so that text keeps its size on a phone.
   */
  function chart({ x, y, xLabel, yLabel, xTicks, yTicks, showX = String, showY = String, height = 260 }) {
    const svg = draw2("svg", { class: "chart", role: "img" }), node = el("div", { class: "chartbox" }, svg);
    let lines = [], mark = null;
    const text = (px, py, what, anchor = "middle", css = "tick") => draw2("text", { x: px, y: py, "text-anchor": anchor, class: css }, what);
    function draw() {
      const W = node.clientWidth, H = height, L = 58, R = 14, T = 26, B = 46;
      if (!W) return;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);
      const px = (v) => L + ((v - x[0]) / (x[1] - x[0])) * (W - L - R), py = (v) => H - B - ((v - y[0]) / (y[1] - y[0])) * (H - T - B);
      svg.replaceChildren(
        ...yTicks.map((v) => draw2("path", { class: "rule", d: `M${L} ${py(v)}H${W - R}` })),
        ...yTicks.map((v) => text(L - 8, py(v) + 4, showY(v), "end")), ...xTicks.map((v) => text(px(v), H - B + 18, showX(v))),
        text(L + (W - L - R) / 2, H - 6, xLabel), text(L - 8, 14, yLabel, "start"),
        ...lines.map((l) => draw2("path", { class: `line ${l.css || ""}`, d: `M${l.points.filter((p) => p[1] <= y[1] * 1.0001).map((p) => `${px(p[0])} ${py(p[1])}`).join("L")}` })),
        ...lines.flatMap((l) => (l.dots ? l.points.map((p) => draw2("circle", { class: `dot ${l.css || ""}`, cx: px(p[0]), cy: py(p[1]), r: 4 })) : [])),
        ...(mark === null ? [] : [draw2("path", { class: "mark", d: `M${px(mark)} ${T}V${H - B}` }),
          ...lines.map((l) => l.at && l.at(mark) <= y[1] && draw2("circle", { class: `dot ${l.css || ""}`, cx: px(mark), cy: py(l.at(mark)), r: 5 })).filter(Boolean)]));
    }
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(node);
    return { node, set(more, at = null) { lines = more; mark = at; draw(); } };
  }

  const legend = (...items) => el("div", { class: "legend" }, items.map(([text, css]) => el("span", {}, el("i", { class: css }), text)));

  figures.cross = (body) => {
    const ROWS = 20000, FETCH = 3, SEARCH = 20, say = readout(), n = (x) => Math.round(x).toLocaleString("en-US");
    const scan = () => ROWS, index = (p) => SEARCH + (p / 100) * ROWS * FETCH, all = Array.from({ length: 51 }, (_, i) => i * 2);
    const view = chart({ x: [0, 100], y: [0, 60000], xLabel: "matching rows", yLabel: "cost", xTicks: [0, 25, 50, 75, 100], yTicks: [0, 20000, 40000, 60000], showX: (v) => `${v}%`, showY: (v) => (v ? `${v / 1000}k` : "0") });
    function draw(p) {
      view.set([{ css: "grey", points: all.map((v) => [v, scan()]), at: scan }, { points: all.map((v) => [v, index(v)]), at: index }], p);
      const a = scan(), b = index(p), hits = (p / 100) * ROWS;
      say.say(`${n(hits)} of ${n(ROWS)} rows match. The table scan costs ${n(a)}, whatever the condition is. The index costs ${n(b)}. <b>${b < a ? "Use the index." : "Read the table."}</b>`);
    }
    body.append(slider("Rows that match", 0, 100, 5, draw, (v) => `${v}%`), legend(["Index scan", ""], ["Table scan", "grey"]), view.node, say);
    draw(5);
  };

  figures.histogram = (body) => {
    const bounds = [20, 24, 26, 28, 30, 32, 35, 39, 45, 58, 120], ROWS = 1000, say = readout();
    const row = el("div", { class: "histogram" }), names = el("div", { class: "histogram names" });
    function draw(limit) {
      let sum = 0;
      row.replaceChildren(...bounds.slice(1).map((high, i) => {
        const low = bounds[i], part = Math.max(0, Math.min(1, (limit - low) / (high - low)));
        sum += part;
        return el("div", { class: "bucket" }, el("i", { style: `width:${part * 100}%` }), el("span", {}, "100"));
      }));
      const share = sum / 10;
      const last = bounds.findIndex((b) => b > limit);
      say.say(limit <= 20 ? "No order is cheaper than 20 euros, so the guess is 0 rows." : limit >= 120 ? "All parts are below the limit. The guess is 1,000 rows."
        : `${last - 1} part${last === 2 ? " is" : "s are"} completely below ${limit} euros, and the limit cuts through the next one. <b>The guess is about ${Math.round(share * ROWS)} of ${ROWS.toLocaleString("en-US")} rows.</b> Nobody had to look at them.`);
    }
    names.append(...bounds.map((b) => el("span", {}, String(b))));
    body.append(slider("price <", 15, 125, 31, draw, (v) => `${v} euros`), row, names, say,
      el("p", { class: "footnote" }, "Every part holds 100 rows. Below 40 euros the parts are narrow, because most prices are there. This picture has 10 parts and the code has 50. The code also counts a part that is cut either completely or not at all."));
    draw(31);
  };
