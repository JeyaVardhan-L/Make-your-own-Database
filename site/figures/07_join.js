  /* ---------- chapter 7 ---------- */

  figures.match = (body) => {
    const orders = [["Ana", 1], ["Bo", 2], ["Cy", 1], ["Dee", 4], ["Eli", 2]], concerts = [[1, "Rain Trio"], [2, "Low Tide"], [3, "Brass Night"], [4, "Quiet Hour"]];
    const left = el("table", { class: "grid" }), right = el("table", { class: "grid" }), result = el("table", { class: "grid" }), say = readout();
    const loop = [], hash = [];
    orders.forEach(([who, id], o) => concerts.forEach(([cid, band], c) => loop.push({ o, c, hit: id === cid, say: id === cid ? `${who}'s order is for concert ${id}. Found, but the loop still goes on to the last concert.` : `${who}'s order is for concert ${id}. This is concert ${cid}, so it does not match.` })));
    concerts.forEach(([cid, band], c) => hash.push({ c, build: true, say: `First part: put ${band} into the dictionary under the key ${cid}.` }));
    orders.forEach(([who, id], o) => hash.push({ o, c: concerts.findIndex(([cid]) => cid === id), hit: true, say: `Second part: look up key ${id} for ${who}. One step, and the concert is there.` }));
    const scripts = [loop, hash];
    let mode = 0, at = 0;
    const step = btn("Next step", () => move(1), "main"), end = btn("To the end", () => move(99));
    function move(n) { at = Math.min(at + n, scripts[mode].length); draw(); }
    function draw() {
      const script = scripts[mode], now = script[at - 1] || {}, done = at === script.length;
      const inside = new Set(mode ? script.slice(0, at).filter((s) => s.build).map((s) => s.c) : []);
      left.replaceChildren(el("tr", {}, el("th", {}, "buyer"), el("th", { class: "num" }, "concert_id")), ...orders.map(([who, id], i) => el("tr", { class: i === now.o ? "on" : "" }, el("td", {}, who), el("td", { class: "num" }, String(id)))));
      right.replaceChildren(el("tr", {}, el("th", {}, mode ? "key" : "id"), el("th", {}, "band")), ...concerts.map(([id, band], i) => el("tr", { class: i === now.c ? "on" : mode && !inside.has(i) ? "off" : "" }, el("td", {}, String(id)), el("td", {}, band))));
      const found = script.slice(0, at).filter((s) => s.hit);
      result.replaceChildren(el("tr", {}, el("th", {}, "buyer"), el("th", {}, "band")), ...orders.map((_, i) => { const f = found[i]; return el("tr", { class: f ? (f === now ? "on" : "") : "off" }, el("td", {}, f ? orders[f.o][0] : "\u2013"), el("td", {}, f ? concerts[f.c][1] : "\u2013")); }));
      step.disabled = end.disabled = done;
      say.say(`<b>${at} ${mode ? "steps" : "comparisons"}.</b> ` + (at === 0 ? (mode ? "The dictionary is still empty." : "Each order will be compared with each concert.") : done ? (mode ? "Finished: 4 rows to fill the dictionary, 5 to look up." : "Finished: 5 orders times 4 concerts.") : now.say));
    }
    const side = (name, table) => el("div", {}, el("p", { class: "label", style: "margin:0 0 6px" }, name), table);
    body.append(controls(choice(["Nested loop", "Hash join"], (i) => { mode = i; at = 0; draw(); })), el("div", { class: "trio" }, side("Orders", left), side("Concerts", right), side("Result", result)), say, controls(step, end, btn("Start again", () => { at = 0; draw(); })));
    draw();
  };

  figures.early = (body) => {
    const ORDERS = 20000, CONCERTS = 200, view = treeview(), say = readout(), n = (x) => x.toLocaleString("en-US");
    let hall = false, price = false;
    function draw() {
      const left = price ? ORDERS / 4 : ORDERS, right = hall ? CONCERTS / 10 : CONCERTS, joined = left * (right / CONCERTS), last = (ORDERS / 4) / 10;
      const scan = (name, rows) => ({ title: `Scan ${name}`, body: `<small>${n(rows)} rows</small>`, css: "mute" });
      const above = [!hall && "hall", !price && "price"].filter(Boolean);
      const join = { title: "Hash join", css: "on", body: `<small>${n(joined)} rows come out</small>`, kids: [
        price ? { title: "Filter price", body: `<small>${n(left)} rows left</small>`, kids: [scan("orders", ORDERS)] } : scan("orders", ORDERS),
        hall ? { title: "Filter hall", body: `<small>${n(right)} rows left</small>`, kids: [scan("concerts", CONCERTS)] } : scan("concerts", CONCERTS)] };
      view.show(above.length ? { title: `Filter ${above.join(" and ")}`, body: `<small>${n(last)} rows left</small>`, kids: [join] } : join);
      say.say(hall && price ? `<b>${n(left + right)} rows go into the join.</b> Only pairs that belong to the answer are ever built.` : `${n(left + right)} rows go into the join, and ${n(joined)} come out. Of these, ${n(joined - last)} were built only to be thrown away.`);
    }
    body.append(controls(label("Below the join"), toggle("Filter hall", (on) => { hall = on; draw(); }), toggle("Filter price", (on) => { price = on; draw(); })), view.node, say,
      el("p", { class: "footnote" }, "An example with round numbers: 20,000 orders and 200 concerts. One concert in ten is in the Harbour Hall, and one order in four costs more than 4000."));
    draw();
  };
