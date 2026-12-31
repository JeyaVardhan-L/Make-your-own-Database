  /* ---------- chapter 12 ---------- */

  figures.garbage = (body) => {
    const SLOTS = 4, file = el("div", { class: "sheets" }), say = readout();
    let pages, free, report;       // a slot holds null or { free, gone }; `gone` counts sales, so it says when it was replaced
    let sales;
    const needed = (v) => v.gone && report && report.at < v.gone && report.at >= v.made;
    const state = (v) => (!v ? "empty" : !v.gone ? "current" : needed(v) ? "report" : report && v.gone > report.at ? "kept" : "garbage");
    const names = { empty: "empty", current: "current", report: "seen by the report", kept: "must stay", garbage: "garbage" };

    const sell = btn("Sell a seat", () => {
      const old = pages.flat().find((v) => v && !v.gone);
      sales++;
      old.gone = sales;
      let n = pages.findIndex((page) => page.includes(null)), grew = n < 0;
      if (grew) { pages.push(Array(SLOTS).fill(null)); n = pages.length - 1; }
      pages[n][pages[n].indexOf(null)] = { free: --free, made: sales, gone: 0 };
      draw(grew ? `There was no empty slot, so <b>the file has grown to ${pages.length} pages.</b> The table still has only one row.` : `The new version went into an empty slot on page ${n}. The file has the same size as before.`);
    }, "main");
    const open = btn("Open a report", () => {
      report = report ? null : { at: sales };
      draw(report ? `The report has taken a snapshot. It sees ${free} free seats, and it will see ${free} until it is closed.` : "The report is closed. Nobody needs its version any more.");
    });
    const clean = btn("Vacuum", () => {
      let gone = 0, stay = 0;
      pages = pages.map((page) => page.map((v) => { const s = state(v); if (s === "garbage") { gone++; return null; } if (s === "report" || s === "kept") stay++; return v; }));
      draw(`${gone ? `<b>${gone} ${gone === 1 ? "slot is" : "slots are"} empty again.</b>` : "There was nothing to take away."}${stay ? ` ${stay} old ${stay === 1 ? "version" : "versions"} had to stay, because the report began before ${stay === 1 ? "it was" : "they were"} replaced.` : ""} The file still has ${pages.length} ${pages.length === 1 ? "page" : "pages"}.`);
    });
    function draw(text) {
      file.replaceChildren(...pages.map((page, n) => el("div", { class: "sheetlet" }, el("p", { class: "label" }, `Page ${n}`),
        ...page.map((v) => { const s = state(v); return el("div", { class: `version ${s}` }, el("b", {}, v ? String(v.free) : "\u00a0"), el("small", {}, names[s])); }))));
      open.textContent = report ? "Close the report" : "Open a report";
      sell.disabled = pages.length >= 4 && !pages.flat().includes(null);
      say.say(text + (sell.disabled ? " The figure has no room for more pages. Try the vacuum, or close the report." : ""));
    }
    function reset() {
      sales = 0; free = 200; report = null;
      pages = [[{ free, made: 0, gone: 0 }, ...Array(SLOTS - 1).fill(null)]];
      draw("One concert, one row, one page. Each box is a slot, and the number is the count of free seats.");
    }
    body.append(file, say, controls(sell, open, clean, btn("Start again", reset)));
    reset();
  };

  figures.order = (body) => {
    const boxes = { index: { title: "Index" }, slot: { title: "Slot (3, 7)" } }, say = readout();
    const board = stage(boxes, { columns: "210px 210px", areas: ["index slot"], gap: "0 110px" }, { columns: "minmax(0, 1fr)", areas: ["index", "slot"], gap: "38px 0" });
    const plans = [
      [["17 \u2192 (3, 7)", "order 17, old", "Order 17 was deleted long ago. Its version is garbage, and an index entry leads to it."],
        ["no entry for 17", "order 17, old", "First the index entry goes. <b>If the server stops now,</b> there is a version that nobody finds and nobody can see. That does no harm."],
        ["no entry for 17", "empty", "Then the slot is emptied."],
        ["5012 \u2192 (3, 7)", "order 5012", "Order 5012 moves in and gets an index entry of its own. A search for 17 finds nothing, <b>and that is right.</b>"]],
      [["17 \u2192 (3, 7)", "order 17, old", "The same start. But now the slot is emptied first."],
        ["17 \u2192 (3, 7)", "empty", "<b>If the server stops now,</b> an index entry leads to an empty slot."],
        ["17 \u2192 (3, 7)", "order 5012", "Order 5012 moves in."],
        ["17 \u2192 (3, 7)", "order 5012", "Somebody searches for order 17. <b class=\"bad\">The index leads to order 5012.</b>", true]],
    ];
    let plan = plans[0], walk;
    function render(at) {
      const [entry, row, text, bad] = plan[at];
      board.set("index", entry);
      board.set("slot", row);
      board.wires.length = 0;
      if (entry.includes("\u2192")) board.wires.push({ from: "index", to: "slot", css: bad ? "bad" : "" });
      board.mark(bad ? ["slot"] : [], "bad");
      board.draw();
      say.say(text);
    }
    walk = stepper(4, render);
    body.append(controls(choice(["Index first", "Table first"], (i) => { plan = plans[i]; walk.reset(); })), board.node, say, walk);
    render(0);
  };
