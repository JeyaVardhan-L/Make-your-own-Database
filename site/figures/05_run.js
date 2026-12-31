  /* ---------- chapter 5 ---------- */

  figures.pull = (body) => {
    const orders = [["Ana", 45], ["Bo", 32], ["Cy", 60], ["Dee", 28], ["Eli", 51], ["Flo", 75], ["Gus", 30], ["Hal", 48]];
    const board = stage({
      top: { title: "psql", body: "" }, limit: { title: "Limit 3" }, filter: { title: "Filter", body: "" }, scan: { title: "Table scan", body: "" },
    }, { columns: "repeat(4, minmax(0, 1fr))", areas: ["top limit filter scan"], gap: "20px 64px" }, { columns: "1fr", areas: ["top", "limit", "filter", "scan"], gap: "34px" });
    board.wires.push({ from: "scan", to: "filter" }, { from: "filter", to: "limit" }, { from: "limit", to: "top" });
    const say = readout();
    let at, passed, busy = false;
    const ask = btn("Ask for a row", pull, "main");
    function paint() {
      const note = (n, word) => `<small>${n} row${n === 1 ? "" : "s"} ${word}</small>`;
      board.set("scan", note(at, "read"));
      board.set("filter", `<small>price &gt; 40</small>${note(passed, "passed")}`);
      board.set("limit", note(passed, "passed on"));
      board.set("top", `<small>has ${orders.slice(0, at).filter((o) => o[1] > 40).map((o) => o[0]).join(", ") || "nothing yet"}</small>`);
      ask.disabled = busy || passed === 3;
      board.draw();
    }
    async function pull() {
      busy = true;
      paint();
      const from = at;
      while (at < orders.length) {
        const [name, price] = orders[at++], good = price > 40;
        board.mark(["scan", "filter"]);
        if (!await board.fly("scan", "filter", `${name} ${price}`, { ms: 550, css: good ? "" : "soft" })) return;
        paint();
        if (good) {
          passed++;
          board.mark(["filter", "limit"]);
          if (!await board.fly("filter", "limit", name, { ms: 450 })) return;
          board.mark(["limit", "top"]);
          if (!await board.fly("limit", "top", name, { ms: 450 })) return;
          break;
        }
      }
      busy = false;
      board.mark(["top"]);
      paint();
      const read = at - from;
      say.say(passed === 3 ? `The third row has arrived, and Limit stops. <b>${orders.length - at} rows of the table were never read.</b>`
        : `To deliver one row, the scan had to read ${read}. ${read > 1 ? "The filter did not let the others pass." : "The first one passed the filter."}`);
    }
    function reset() { board.stop(); at = passed = 0; busy = false; board.mark([]); paint(); say.say(`SELECT buyer FROM orders WHERE price > 40 LIMIT 3. The table has ${orders.length} rows. Nothing happens until somebody asks.`); }
    body.append(board.node, say, controls(ask, btn("Start again", reset)));
    reset();
  };

  figures.groups = (body) => {
    const orders = [["Rain Trio", 2, 45], ["Low Tide", 1, 32], ["Rain Trio", 4, 45], ["Brass Night", 2, 28], ["Low Tide", 3, 32], ["Rain Trio", 1, 45], ["Brass Night", 5, 28], ["Low Tide", 2, 32]];
    const list = el("div", { class: "toks tight" }), table = el("table", { class: "grid" }), say = readout();
    let at, groups;
    const next = btn("Next order", () => {
      const [concert, seats, price] = orders[at++], fresh = !groups.has(concert), g = groups.get(concert) || { n: 0, seats: 0, sum: 0 };
      groups.set(concert, { n: g.n + 1, seats: g.seats + seats, sum: g.sum + seats * price });
      draw(concert);
      say.say(at === orders.length ? `All ${orders.length} orders are read. Only now can the step hand over its ${groups.size} rows, because the last order might have changed any of them.`
        : fresh ? `${concert} is new, so it gets a group. ${seats} \u00d7 ${price} is ${seats * price}.` : `${concert} is there already. Add ${seats} seats and ${seats * price} euros. The order itself can be forgotten.`);
    }, "main");
    function draw(now) {
      list.replaceChildren(...orders.map(([c, s, p], i) => el("div", { class: `tok ${i === at - 1 ? "on" : ""}`, style: i < at - 1 ? "opacity:.45" : "" }, el("span", { class: "v" }, c), el("span", { class: "k" }, `${s} \u00d7 ${p}`))));
      table.replaceChildren(el("tr", {}, ...["concert", "orders", "seats", "euros"].map((h, i) => el("th", { class: i ? "num" : "" }, h))),
        ...[...groups].map(([c, g]) => el("tr", { class: c === now ? "on" : "" }, el("td", {}, c), ...[g.n, g.seats, g.sum].map((v) => el("td", { class: "num" }, String(v))))));
      if (!groups.size) table.append(el("tr", { class: "off" }, el("td", { colspan: "4" }, "no groups yet")));
      next.disabled = at === orders.length;
    }
    function reset() { at = 0; groups = new Map(); draw(); say.say("Eight orders wait. Each one goes to the group of its concert."); }
    body.append(lane("Orders", list), lane("Groups", table), say, controls(next, btn("Start again", reset)));
    reset();
  };
