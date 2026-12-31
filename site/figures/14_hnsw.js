  /* ---------- chapter 14 ---------- */

  /** A small graph index in the plane, with the same rules as hnsw.py. */
  function planeGraph(points, { links, first, spread, one, seed }) {
    const dice = random(seed), far = (a, b) => Math.hypot(points[a][0] - points[b][0], points[a][1] - points[b][1]);
    const layers = [], nodes = [];
    const near = (id, others) => others.filter((o) => o !== id).sort((a, b) => far(id, a) - far(id, b));
    const choose = (id, found, most) => {
      const chosen = [];
      for (const other of found) {
        if (!spread || chosen.every((c) => far(other, c) > far(other, id))) chosen.push(other);
        if (chosen.length === most) break;
      }
      return chosen;
    };
    points.forEach((_, id) => {
      let top = 1;
      while (top < 3 && dice() < one) top++;
      nodes.push(top);
      for (let layer = 0; layer < top; layer++) {
        const graph = layers[layer] ??= new Map(), most = layer ? links : first;
        const mine = choose(id, near(id, [...graph.keys()]), links);
        graph.set(id, mine);
        for (const other of mine) {
          const all = [...graph.get(other), id];
          graph.set(other, all.length > most ? choose(other, near(other, all), most) : all);
        }
      }
    });
    return { layers, nodes, entry: nodes.indexOf(Math.max(...nodes)) };
  }

  function random(seed) {
    return () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  }

  /** Draws points and links. `look(i)` gives the css of a point, or null to leave it out. */
  function drawPlane(board, points, links, look, extra, width, height) {
    const at = ([x, y]) => [(12 + x * (width - 24)).toFixed(1), (12 + y * (height - 24)).toFixed(1)];
    board.setAttribute("viewBox", `0 0 ${width} ${height}`);
    const lines = links.map(([a, b, css]) => { const [x1, y1] = at(points[a]), [x2, y2] = at(points[b]); return svgNode("line", { x1, y1, x2, y2, class: css || "" }); });
    const dots = points.map((p, i) => { const css = look(i); if (css === null) return ""; const [cx, cy] = at(p); return svgNode("circle", { cx, cy, r: css.includes("here") ? 7 : 4.5, class: css }); });
    board.replaceChildren(...lines, ...dots, ...extra.map((goal) => { const [x, y] = at(goal); return svgNode("rect", { x: x - 7, y: y - 7, width: 14, height: 14, class: "query" }); }));
  }

  figures.walk = (body) => {
    const dice = random(11), points = [];
    while (points.length < 90) {   // not too close to each other, so that links stay readable
      const p = [dice(), dice()];
      if (points.every((o) => Math.hypot((o[0] - p[0]) * 2, o[1] - p[1]) > 0.105)) points.push(p);
    }
    const graph = planeGraph(points, { links: 4, first: 6, spread: true, one: 0.25, seed: 4 });
    const goals = [[0.93, 0.86], [0.04, 0.88], [0.55, 0.1]], board = svgNode("svg", { class: "map plane", role: "img" }), box = el("div", { class: "mapbox" }, board), say = readout();
    const counts = el("div");
    let goal = 0, wide = 4, steps = [], at = 0, walk;
    const far = (id) => Math.hypot(points[id][0] - goals[goal][0], points[id][1] - goals[goal][1]);
    function plan() {
      const compared = new Set([graph.entry]);
      let start = [graph.entry];
      steps = [{ layer: graph.layers.length - 1, here: graph.entry, best: start, seen: new Set(compared), text: `The search begins at a fixed node on the top layer, layer ${graph.layers.length - 1}. It has only ${graph.layers.at(-1).size} nodes, so its links are long.` }];
      for (let layer = graph.layers.length - 1; layer >= 0; layer--) {
        const width = layer ? 1 : wide, seen = new Set(start);
        let todo = [...start], best = [...start];
        while (todo.length) {
          todo.sort((a, b) => far(a) - far(b));
          const here = todo.shift();
          best.sort((a, b) => far(a) - far(b));
          if (best.length >= width && far(here) > far(best.at(-1))) break;
          const news = graph.layers[layer].get(here).filter((id) => !seen.has(id));
          for (const id of news) {
            seen.add(id); compared.add(id);
            if (best.length < width || far(id) < far(best.at(-1))) {
              todo.push(id); best.push(id);
              best.sort((a, b) => far(a) - far(b));
              best.length = Math.min(best.length, width);
            }
          }
          if (news.length) steps.push({ layer, here, best: [...best], seen: new Set(compared), text: `Layer ${layer}: follow the links of the big node. ${news.length === 1 ? "One new neighbour is" : `${news.length} new neighbours are`} compared with the goal${best[0] === here ? ", and none is closer" : ""}.` });
        }
        if (layer) steps.push({ layer: layer - 1, here: best[0], best: [...best], seen: new Set(compared), text: `Nothing closer on layer ${layer}. Go down to layer ${layer - 1} at the same node.` });
        start = best;
      }
      const real = points.map((_, i) => i).sort((a, b) => far(a) - far(b)).slice(0, wide), right = start.filter((id) => real.includes(id)).length;
      steps.push({ layer: 0, here: -1, best: start, seen: new Set(compared), text: `Nothing on the list leads to a better node, so the walk ends. <b>${wide > 1 ? `${right} of the ${wide} nearest nodes were found` : right ? "It has found the nearest node" : "This is not the nearest node. The walk is in a dead end"}</b>, and ${compared.size} of ${points.length} points were compared.` });
    }
    function draw() {
      const s = steps[at], width = Math.round(box.clientWidth || 600), height = Math.round(Math.max(300, Math.min(width * 0.6, 400))), layer = graph.layers[s.layer], links = [];
      for (const [a, others] of layer) for (const b of others) if (a < b || !layer.get(b).includes(a)) links.push([a, b, a === s.here || b === s.here && layer.get(b).includes(a) ? "now" : ""]);
      links.sort((a, b) => a[2].length - b[2].length);
      drawPlane(board, points, links, (i) => `${layer.has(i) ? "" : "away"} ${s.seen.has(i) && layer.has(i) ? "seen" : ""} ${s.best.includes(i) ? "near" : ""} ${i === s.here ? "here" : ""}`, [goals[goal]], width, height);
      board.setAttribute("aria-label", `Layer ${s.layer} of the graph with ${layer.size} nodes. ${s.seen.size} of ${points.length} points were compared.`);
      counts.replaceChildren(grid(["layer", "nodes on it", "compared so far", "best list"], [[s.layer, layer.size, `${s.seen.size} of ${points.length}`, s.best.length]], [0, 1, 2, 3]));
    }
    function begin() {
      plan(); at = 0;
      const next = stepper(steps.length, (i) => { at = i; draw(); say.say(steps[i].text); });
      walk?.replaceWith(next); walk = next;
      draw(); say.say(steps[0].text);
    }
    plan();
    walk = el("div");
    body.append(controls(choice(["Goal 1", "Goal 2", "Goal 3"], (i) => { goal = i; begin(); }), choice(["Width 1", "Width 4"], (i) => { wide = i ? 4 : 1; begin(); }, 1)), box,
      legend(["Goal", "square"], ["Best so far", "dot"], ["Compared", "dot light"], ["Not compared", "dot pale"]), counts, say, walk);
    begin();
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  };

  figures.neighbours = (body) => {
    const dice = random(23), points = [];
    const group = (x, y, count) => { while (count) { const p = [x + (dice() - 0.5) * 0.3, y + (dice() - 0.5) * 0.62]; if (points.every((o) => Math.hypot((o[0] - p[0]) * 2, o[1] - p[1]) > 0.13)) { points.push(p); count--; } } };
    group(0.19, 0.5, 11); group(0.81, 0.5, 11);
    const start = 0, goal = points.reduce((best, p, i) => (p[0] > points[best][0] ? i : best), 0);
    const board = svgNode("svg", { class: "map plane", role: "img", "aria-label": "Two groups of points and the links between them" }), box = el("div", { class: "mapbox" }, board), say = readout();
    const order = points.map((_, i) => i).sort((a, b) => (a * 7) % points.length - (b * 7) % points.length), mixed = order.map((i) => points[i]);
    let spread = false, graph, path = [];
    const from = order.indexOf(start), to = order.indexOf(goal), far = (i) => Math.hypot(mixed[i][0] - mixed[to][0], mixed[i][1] - mixed[to][1]);
    function draw() {
      const width = Math.round(box.clientWidth || 600), links = [], layer = graph.layers[0];
      for (const [a, others] of layer) for (const b of others) links.push([a, b, path.some((p, i) => i && (p === a && path[i - 1] === b || p === b && path[i - 1] === a)) ? "now" : ""]);
      links.sort((a, b) => a[2].length - b[2].length);
      drawPlane(board, mixed, links, (i) => (i === path.at(-1) ? "near here" : path.includes(i) ? "near" : "seen"), [mixed[to]], width, Math.round(Math.max(240, Math.min(width * 0.42, 300))));
    }
    function build() {
      graph = planeGraph(mixed, { links: 3, first: 4, spread, one: 0, seed: 1 });
      path = [from];
      draw();
      say.say(spread ? "Each node takes a neighbour only if it is closer to the node than to the neighbours already chosen. Some links now lead out of the group." : "Each node is linked to the three nearest ones that were there before it. They are all in the same group.");
    }
    const go = btn("Walk to the square", () => {
      path = [from];
      for (;;) {
        const next = graph.layers[0].get(path.at(-1)).slice().sort((a, b) => far(a) - far(b))[0];
        if (next === undefined || far(next) >= far(path.at(-1))) break;
        path.push(next);
      }
      draw();
      say.say(path.at(-1) === to ? `<b>Arrived after ${path.length - 1} steps.</b>` : `<b>Stuck after ${path.length - 1} ${path.length === 2 ? "step" : "steps"}.</b> No link leads any closer to the square.`);
    }, "main");
    body.append(controls(choice(["Only the nearest", "Different directions"], (i) => { spread = i === 1; build(); })), box, say, controls(go));
    build();
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  };
