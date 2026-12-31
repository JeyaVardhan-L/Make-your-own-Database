  /* ---------- chapter 17 ---------- */

  figures.times = (body) => {
    const times = RUNS.times, count = times.length, average = times.reduce((a, b) => a + b, 0) / count, board = svgNode("svg", { class: "bars", role: "img" }), box = el("div", { class: "chartbox" }, board), say = readout();
    let share = 50;
    function draw() {
      const W = box.clientWidth, H = 240, L = 44, B = 26, top = 125, step = (W - L) / count, y = (v) => H - B - v / top * (H - B - 10);
      if (!W) return;
      board.setAttribute("viewBox", `0 0 ${W} ${H}`);
      board.setAttribute("aria-label", `${count} orders, sorted by time. ${share} of them took no longer than ${times[share - 1]} ms.`);
      board.replaceChildren(
        ...[0, 40, 80, 120].flatMap((v) => [svgNode("path", { class: "rule", d: `M${L} ${y(v).toFixed(1)}H${W}` }), svgNode("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, String(v))]),
        ...times.map((v, i) => svgNode("rect", { class: i < share ? "on" : "", x: (L + i * step).toFixed(2), y: y(v).toFixed(2), width: Math.max(step - 1, 1).toFixed(2), height: (H - B - y(v)).toFixed(2) })),
        svgNode("path", { class: "average", d: `M${L} ${y(average).toFixed(1)}H${W}` }),
        svgNode("text", { x: L, y: H - 6 }, "fastest"), svgNode("text", { x: W, y: H - 6, "text-anchor": "end" }, "slowest"));
    }
    function show(v) {
      share = v; draw();
      const near = times.filter((t) => t > average / 2 && t < average * 1.5).length;
      say.say(`<b>${share} of ${count} orders took ${times[share - 1].toFixed(1)} ms or less.</b> The average is ${average.toFixed(1)} ms, and only ${near} of ${count} orders took about that long, between ${(average / 2).toFixed(0)} and ${(average * 1.5).toFixed(0)} ms.`);
    }
    body.append(slider("How many orders", 1, count, share, show, (v) => `${v} of ${count}`), box, legend(["Time of an order in ms", "block"], ["Average", "dash"]), say);
    show(50);
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  };

  figures.together = (body) => {
    const WORK = 0.8, board = svgNode("svg", { class: "lanes", role: "img" }), box = el("div", { class: "chartbox" }, board), say = readout();
    let count = 8, shared = false, DISK = 1;
    /** When does each customer work, and with which trip does the order reach the disk? */
    function plan() {
      const rows = [], trips = [];
      if (!shared) {
        for (let i = 0; i < count; i++) { const from = i * (WORK + DISK); rows.push({ work: from, trip: i, goes: true }); trips.push(from + WORK); }
        return { rows, trips, end: count * (WORK + DISK) };
      }
      let free = 0;
      for (let i = 0; i < count;) {
        const start = Math.max(free, (i + 1) * WORK);
        const first = i;
        while (i < count && (i + 1) * WORK <= start + 1e-9) { rows.push({ work: i * WORK, trip: trips.length, goes: i === first }); i++; }
        trips.push(start);
        free = start + DISK;
      }
      return { rows, trips, end: free };
    }
    function draw() {
      const W = box.clientWidth, L = 24, row = 26, { rows, trips } = plan(), x = (t) => L + t / (count * (WORK + DISK)) * (W - L - 1);
      if (!W) return;
      board.setAttribute("viewBox", `0 0 ${W} ${count * row + 4}`);
      board.replaceChildren(...rows.flatMap((r, i) => {
        const y = i * row + 5, done = x(r.work + WORK), trip = x(trips[r.trip]), wide = x(DISK) - L, parts = [svgNode("text", { x: 0, y: y + 14 }, String(i + 1))];
        if (r.work > 0) parts.push(svgNode("path", { class: "wait", d: `M${L} ${y + 9.5}H${x(r.work).toFixed(1)}` }));
        if (trip - done > 0.5) parts.push(svgNode("path", { class: "wait", d: `M${done.toFixed(1)} ${y + 9.5}H${trip.toFixed(1)}` }));
        parts.push(svgNode("rect", { class: "work", x: x(r.work).toFixed(1), y, width: (x(WORK) - L).toFixed(1), height: 19 }), svgNode("rect", { class: r.goes ? "disk" : "disk ride", x: trip.toFixed(1), y, width: wide.toFixed(1), height: 19 }));
        return parts;
      }));
    }
    function show() {
      const { trips, end } = plan(), alone = count * (WORK + DISK), text = `${count} ${count === 1 ? "order needs" : "orders need"} ${trips.length} ${trips.length === 1 ? "trip" : "trips"} to the disk`;
      board.setAttribute("aria-label", `${text} and ${end.toFixed(1)} ms.`);
      draw();
      say.say(!shared ? `${text}, one after the other. <b>All are done after ${end.toFixed(1)} ms.</b> While one waits for the disk, nobody else can work.`
        : `${text}. <b>All are done after ${end.toFixed(1)} ms${alone - end > 0.05 ? `, not ${alone.toFixed(1)} ms` : ""}.</b>${trips.length < count ? " The pale ones ride along with somebody else." : count > 1 ? " One can work while the other waits for the disk." : " Alone, there is nobody to share with."}`);
    }
    body.append(controls(choice(["One by one", "Together"], (i) => { shared = i === 1; show(); }), choice(["Fast disk, 1 ms", "Slow disk, 8 ms"], (i) => { DISK = i ? 8 : 1; show(); })), slider("Customers", 1, 8, count, (v) => { count = v; show(); }), box,
      legend(["Work in the database", "block"], ["Trip to the disk", "block light"], ["Rides along", "block pale"], ["Waits", "grey"]), say);
    show();
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(box);
  };

  figures.tradeoff = (body) => {
    const { ours, real } = RUNS, say = readout(), table = el("div");
    const view = chart({ x: [0.7, 1], y: [0, 16], xLabel: "recall", yLabel: "ms per search", xTicks: [0.7, 0.8, 0.9, 1], yTicks: [0, 4, 8, 12, 16], showX: (v) => v.toFixed(1), showY: String });
    const line = (runs, css) => ({ css, dots: true, points: runs.map(([, ms, recall]) => [recall, ms]) });
    function show(i) {
      const [width, a, ra] = ours[i], [, b, rb] = real[i];
      view.set([line(real, "grey"), { ...line(ours, ""), at: () => a }], ra);
      table.replaceChildren(grid(["ef_search = " + width, "recall", "half of them"], [["yours", ra.toFixed(3), `${a.toFixed(2)} ms`], ["PostgreSQL", rb.toFixed(3), `${b.toFixed(2)} ms`]], [1, 2]));
      say.say(`Your index finds ${(ra * 100).toFixed(1)}% of the really nearest ten, and half of the searches take ${a.toFixed(2)} ms or less. ${i ? `Compared with a list of ${ours[i - 1][0]}, that is ${(a - ours[i - 1][1]).toFixed(1)} ms more for ${((ra - ours[i - 1][2]) * 100).toFixed(1)} points of recall.` : "This is the fastest setting, and it misses more than a quarter."} <b>pgvector is ${(a / b).toFixed(1)} times as fast here.</b>`);
    }
    body.append(controls(label("ef_search"), choice(ours.map(([width]) => String(width)), show, 2)), legend(["Your database", ""], ["PostgreSQL with pgvector", "grey"]), view.node, table, say);
    show(2);
  };
