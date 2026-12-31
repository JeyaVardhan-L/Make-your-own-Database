  /* ---------- chapter 9 ---------- */

  /** A table: the first row holds the names; a later row may be { css, cells }. */
  function grid(names, rows, numbers = []) {
    const one = (tag, cells) => cells.map((text, i) => el(tag, numbers.includes(i) ? { class: "num" } : {}, String(text)));
    return el("table", { class: "grid" }, el("tr", {}, one("th", names)), rows.map((row) => el("tr", { class: row.css || "" }, one("td", row.cells || row))));
  }
  const titled = (name, ...kids) => el("div", {}, el("p", { class: "label", style: "margin:0 0 6px" }, name), ...kids);

  figures.views = (body) => {
    const store = el("div"), seen = el("div"), say = readout();
    let versions, next, mine, committed, snapshot, reads, level = 0;
    const counts = (n, snap) => n > 0 && n < snap.next && !snap.running.includes(n) && committed.has(n);
    const visible = (snap) => versions.find((v) => counts(v.made, snap) && !counts(v.removed, snap));
    const look = () => ({ next, running: mine ? [mine] : [] });

    const sell = btn("Sell a seat", () => {
      if (!mine) mine = next++;
      const old = versions.find((v) => (v.made === mine || committed.has(v.made)) && !(v.removed === mine || committed.has(v.removed)));
      old.removed = mine;
      versions.push({ free: old.free - 1, made: mine, removed: 0 });
      draw(`Transaction ${mine} did not touch the number ${old.free}. It wrote a new version with ${old.free - 1} and put its own number on the old one.`);
    }, "main");
    const commit = btn("Commit", () => { committed.add(mine); const n = mine; mine = 0; draw(`One byte changed: transaction ${n} has committed. From now on, new snapshots see its work.`); });
    const back = btn("Roll back", () => { const n = mine; mine = 0; draw(`Nothing was undone. The versions of transaction ${n} are still there, and nobody will ever see them.`); });
    const read = btn("Read", () => {
      const fresh = level === 0 || !snapshot;
      if (fresh) snapshot = look();
      const found = visible(snapshot);
      reads.push(found.free);
      draw(`${fresh ? `The report takes a snapshot: next number ${snapshot.next}, ${snapshot.running.length ? `running ${snapshot.running}` : "nobody running"}.` : "The report keeps its first snapshot."} <b>It sees ${found.free} free seats.</b>`);
    }, "main");
    function draw(text) {
      const shown = snapshot && visible(snapshot);
      const state = (n) => (n === mine ? "running" : committed.has(n) ? "committed" : "rolled back");
      store.replaceChildren(grid(["free", "made by", "removed by"], versions.map((v) => ({ css: v === shown ? "on" : "", cells: [v.free, `${v.made} (${state(v.made)})`, v.removed ? `${v.removed} (${state(v.removed)})` : "\u2013"] })), [0]));
      seen.replaceChildren(grid(["read", "free seats"], reads.length ? reads.slice(-4).map((r, i) => [reads.length - Math.min(4, reads.length) + i + 1, r]) : [["\u2013", "\u2013"]], [1]));
      commit.disabled = back.disabled = !mine;
      sell.disabled = versions.length > 5;
      say.say(text);
    }
    function reset() {
      versions = [{ free: 200, made: 1, removed: 0 }];
      next = 2; mine = 0; committed = new Set([1]); snapshot = null; reads = [];
      draw("One version is stored. Sell a seat, and read before and after the commit.");
    }
    body.append(controls(label("Isolation"), choice(["Read committed", "Repeatable read"], (i) => { level = i; reset(); })),
      el("div", { class: "pair sides" },
        el("div", {}, controls(label("Shop"), sell, commit, back), titled("Stored versions of one row", store)),
        el("div", {}, controls(label("Report"), read), titled("What the report got", seen))),
      say, controls(btn("Start again", reset)));
    reset();
  };

  figures.visible = (body) => {
    const names = ["Committed before", "Still running", "Rolled back"], say = readout(), box = el("div");
    let maker = 0, remover = 1;
    const why = ["had committed, so it counts", "was still running, so it does not count", "was rolled back, so it does not count"];
    function draw() {
      const good = maker === 0 && remover !== 0;
      box.replaceChildren(grid(["free", "made by", "removed by"], [{ css: good ? "on" : "off", cells: [199, 7, 9] }], [0]));
      say.say(`<b>${good ? "Visible." : "Not visible."}</b> The maker, 7, ${why[maker]}. ` + (maker ? "For you, this version was never made." : `The remover, 9, ${why[remover]}. ${good ? "For you, the version is still valid." : "For you, the version is gone."}`));
    }
    const line = (name, first, set) => controls(label(name), choice(names, (i) => { set(i); draw(); }, first));
    body.append(line("Transaction 7", maker, (i) => (maker = i)), line("Transaction 9", remover, (i) => (remover = i)), el("div", { style: "margin-top:16px" }, box), say,
      el("p", { class: "footnote" }, "\u201cBefore\u201d means before your snapshot. A transaction that commits after your snapshot is treated as if it were still running."));
    draw();
  };
