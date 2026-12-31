  /* ---------- chapter 16 ---------- */

  figures.gates = (body) => {
    const names = ["Who are you?", "This table?", "Which rows?", "How much?", "Answer"], say = readout(), sql = el("pre", { class: "asked" });
    const requests = [
      { name: "A wrong password", sql: "user mira, password \u2018red door\u2019", gates: ["no"], say: "The proof does not fit. The connection is closed, and the message does not tell if the user mira exists." },
      { name: "Another table", sql: "SELECT * FROM orders;", gates: ["mira", "no"], say: "Mira has the right to read bookings, and nothing else. <b>What was not granted is forbidden.</b>" },
      { name: "Other people\u2019s rows", sql: "SELECT id FROM bookings WHERE customer = 'ben';", gates: ["mira", "may read", "0 of 6", "0 rows", "0 rows"], say: "This is allowed, but the rule is added to the condition. No row belongs to mira and to ben. <b>The answer is empty, without an error.</b>" },
      { name: "A search", sql: "SELECT wish FROM bookings ORDER BY meaning <=> embed('illness') LIMIT 3;", gates: ["mira", "may read", "3 of 6", "3 rows", "3 rows"], say: "Only Mira\u2019s three bookings take part in the search. <b>The answers are the nearest among them.</b>" },
      { name: "Far too much", sql: "SELECT * FROM generate_series(1, 5000) AS n;", gates: ["mira", "no table", "no rule", "no"], say: "Nothing here is secret, but it is more than the 100 rows that mira may take. <b>She gets an error, and not the first hundred rows.</b>" },
      { name: "The owner", sql: "SELECT id FROM bookings;", gates: ["nightowl", "owner", "6 of 6", "no limit", "6 rows"], say: "The rules do not apply to the owner. <b>So never let the assistant log in as the owner.</b>" },
    ];
    const ids = names.map((_, i) => `g${i}`), board = stage(Object.fromEntries(ids.map((id, i) => [id, { title: names[i] }])),
      { columns: "repeat(5, minmax(0, 1fr))", areas: [ids.join(" ")], gap: "0 28px" }, { columns: "minmax(0, 1fr)", areas: ids, gap: "20px 0", below: 700 });
    function draw(r) {
      const stop = r.gates.indexOf("no");
      sql.textContent = r.sql;
      ids.forEach((id, i) => board.set(id, r.gates[i] === "no" ? "<b class=\"bad\">stop</b>" : r.gates[i] || "\u2013"));
      board.wires.length = 0;
      for (let i = 1; i < r.gates.length; i++) board.wires.push({ from: ids[i - 1], to: ids[i] });
      board.mark([ids[r.gates.length - 1]]);
      board.draw();
      say.say(stop < 0 ? r.say : `Stopped at question ${stop + 1}. ${r.say}`);
    }
    body.append(controls(choice(requests.map((r) => r.name), (i) => draw(requests[i]))), sql, board.node, say);
    draw(requests[0]);
  };

  figures.filter = (body) => {
    const COUNT = 120, WANT = 4, dice = random(11), points = [];
    while (points.length < COUNT) {
      const p = [dice(), dice()];
      if (points.every((o) => Math.hypot((o[0] - p[0]) * 2, o[1] - p[1]) > 0.09)) points.push(p);
    }
    const graph = planeGraph(points, { links: 4, first: 6, spread: true, one: 0.25, seed: 4 }), goal = [0.62, 0.4];
    const far = points.map((p) => Math.hypot(p[0] - goal[0], p[1] - goal[1])), near = points.map((_, i) => i).sort((a, b) => far[a] - far[b]);
    const mixed = points.map((_, i) => i).sort((a, b) => (a * 71) % COUNT - (b * 71) % COUNT);
    const board = svgNode("svg", { class: "map plane", role: "img" }), box = el("div", { class: "mapbox" }, board), table = el("div"), say = readout();
    let allowed = new Set(), mode = 1, results = [];
    /** The walk of hnsw.py. `fits` decides who may enter the list of the best. */
    function walk(start, width, layer, fits, looked) {
      const seen = new Set(start), todo = [...start], best = start.filter(fits), sort = (list) => list.sort((a, b) => far[a] - far[b]);
      start.forEach((id) => looked.add(id));
      while (todo.length) {
        const here = sort(todo).shift();
        if (best.length >= width && far[here] > far[best.at(-1)]) break;
        for (const id of graph.layers[layer].get(here)) {
          if (seen.has(id)) continue;
          seen.add(id); looked.add(id);
          if (best.length < width || far[id] < far[best.at(-1)]) {
            todo.push(id);
            if (!fits(id)) continue;
            sort(best.push(id) && best);
            best.length = Math.min(best.length, width);
          }
        }
      }
      return best;
    }
    function search(fits) {
      const looked = new Set();
      let start = [graph.entry];
      for (let layer = graph.layers.length - 1; layer; layer--) start = walk(start, 1, layer, () => true, looked);
      return [walk(start, WANT, 0, fits, looked), looked];
    }
    function count() {
      const fits = (id) => allowed.has(id), [after, seen] = search(() => true), [during, more] = search(fits);
      results = [[near.filter(fits).slice(0, WANT), allowed], [during, more], [after.filter(fits), seen]];
    }
    function draw() {
      const width = Math.round(box.clientWidth || 600), [found, looked] = results[mode], links = [];
      if (mode) for (const [a, others] of graph.layers[0]) for (const b of others) if (a < b || !graph.layers[0].get(b).includes(a)) links.push([a, b, ""]);
      drawPlane(board, points, links, (i) => `${allowed.has(i) ? "seen" : ""} ${found.includes(i) ? "near" : ""} ${looked.has(i) ? "looked" : ""}`, [goal], width, Math.round(Math.max(300, Math.min(width * 0.6, 400))));
      board.setAttribute("aria-label", `${COUNT} points, ${allowed.size} of them permitted. ${looked.size} were looked at and ${found.length} results were found.`);
    }
    function show() {
      count(); draw();
      const best = results[0][0], names = ["Before", "During", "After"], [found, looked] = results[mode], right = found.filter((id) => best.includes(id)).length;
      table.replaceChildren(grid(["filter", "looked at", "found", "of the nearest"], results.map(([list, seen], i) => [names[i], seen.size, list.length, `${list.filter((id) => best.includes(id)).length} of ${best.length}`]), [1, 2, 3]));
      say.say([`Every permitted point is compared, and no other: ${looked.size}. The result is always exact. <b>It is a good way when few points are permitted.</b>`,
        `The walk goes over grey points, but only permitted ones enter the list. It looked at ${looked.size} points and <b>found ${right} of the ${best.length} nearest.</b>`,
        `The walk finds the ${WANT} nearest points of all, and then forbidden ones are thrown out. <b>${found.length === WANT ? "Nothing was thrown out" : found.length ? `Only ${found.length} of ${WANT} ${found.length === 1 ? "is" : "are"} left` : "Nothing is left"}.</b>${found.length < best.length ? " It would have to search again, more widely." : ""}`][mode]);
    }
    const permit = (n) => { allowed = new Set(mixed.slice(0, n)); show(); };
    body.append(controls(label("Filter"), choice(["Before", "During", "After"], (i) => { mode = i; show(); }, 1)), slider("Permitted", 1, COUNT, 24, permit, (v) => `${v} of ${COUNT}`), box,
      legend(["Search text", "square"], ["Result", "dot"], ["Permitted", "dot light"], ["Forbidden", "dot pale"], ["Looked at", "dot ring"]), table, say);
    permit(24);
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  };
