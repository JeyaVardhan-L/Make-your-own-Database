  /* ---------- chapter 11 ---------- */

  figures.duet = (body) => {
    // One step: who speaks (0 or 1), the statement, the answer, and what it means. `late` answers the other side.
    const stories = [
      { names: ["Ana", "Bo"], table: [["A12", "\u2013"]], head: ["seat", "buyer"], steps: [
        { who: 0, sql: "SET buyer = 'Ana' WHERE seat is free", out: "UPDATE 1", say: "Ana changes the row. She has not committed yet." },
        { who: 1, sql: "SET buyer = 'Bo' WHERE seat is free", out: "waits", say: "Bo wants the same row. Nobody knows yet if Ana's change will count, so <b>Bo waits.</b>" },
        { who: 0, sql: "COMMIT", out: "COMMIT", late: "UPDATE 0", table: [["A12", "Ana"]], say: "Ana commits. Bo looks again: the seat is not free any more. <b>He changes nothing, and his program knows it.</b>" }] },
      { names: ["Ana", "Bo"], table: [["A11", "\u2013"], ["A13", "\u2013"]], head: ["seat", "buyer"], steps: [
        { who: 0, sql: "take A11", out: "UPDATE 1", say: "Ana takes A11." },
        { who: 1, sql: "take A13", out: "UPDATE 1", say: "Bo takes A13. The two rows have nothing to do with each other." },
        { who: 0, sql: "take A13", out: "waits", say: "Ana also wants A13. She waits for Bo." },
        { who: 1, sql: "take A11", out: "deadlock detected", bad: true, late: "UPDATE 1", say: "Bo wants A11, and Ana has it. Ana waits for Bo already, so this would be a circle. <b>Bo gets an error, his changes are void, and Ana can go on.</b>" },
        { who: 0, sql: "COMMIT", out: "COMMIT", table: [["A11", "Ana"], ["A13", "Ana"]], say: "Ana has both seats. Bo's program can start again from the beginning." }] },
      { names: ["Kim", "Lee"], table: [["Kim", "on duty"], ["Lee", "on duty"]], head: ["name", "door"], levels: true, steps: [
        { who: 0, sql: "how many are on duty?", out: "2", say: "Kim sees that two are on duty. One may go." },
        { who: 1, sql: "how many are on duty?", out: "2", say: "Lee sees the same." },
        { who: 0, sql: "sign off Kim", out: "UPDATE 1", say: "Kim changes only the row of Kim." },
        { who: 1, sql: "sign off Lee", out: "UPDATE 1", say: "Lee changes only the row of Lee. Different rows, so nobody waits." },
        { who: 0, sql: "COMMIT", out: "COMMIT", table: [["Kim", "gone"], ["Lee", "on duty"]], say: "Kim's change counts now." },
        { who: 1, sql: "COMMIT", out: "COMMIT", table: [["Kim", "gone"], ["Lee", "gone"]], say: "Lee's change counts, too. <b class=\"bad\">Nobody is at the door.</b>",
          strict: { out: "could not serialize access", bad: true, table: [["Kim", "gone"], ["Lee", "on duty"]], say: "Lee has read the row that Kim changed. <b>At this level that is an error.</b> Lee's program starts again, sees that Kim is gone, and stays." } }] },
    ];
    let story = stories[0], strict = false, walk;
    const talk = el("div", { class: "duet" }), store = el("div"), say = readout();
    const level = controls(label("Isolation"), choice(["Repeatable read", "Serializable"], (i) => { strict = i === 1; walk.reset(); }));
    function render(at) {
      const steps = story.steps.map((s) => (strict && s.strict ? { ...s, ...s.strict } : s));
      const shown = steps.slice(0, at), table = [story.table, ...shown.map((s) => s.table)].filter(Boolean).at(-1);
      const cells = story.names.map((name) => el("div", { class: "who" }, name));
      steps.forEach((s, i) => {
        if (i >= at) return cells.push(el("div", { class: "line ghost", style: `grid-column:${s.who + 1}` }, el("span", {}, "\u00a0"), el("small", {}, "\u00a0")));
        const later = s.out === "waits" && shown.slice(i + 1).find((x) => x.late);
        const out = later ? `waited, then ${later.late}` : s.out;
        cells.push(el("div", { class: `line ${i === at - 1 ? "on" : ""} ${out === "waits" ? "waits" : ""} ${s.bad ? "bad" : ""}`, style: `grid-column:${s.who + 1}` }, el("span", {}, s.sql), el("small", {}, out)));
      });
      talk.replaceChildren(...cells);
      store.replaceChildren(titled("Committed", grid(story.head, table)));
      level.hidden = !story.levels;
      say.say(at ? steps[at - 1].say : `${story.names[0]} is on the left and ${story.names[1]} on the right. Both have started a transaction.`);
    }
    walk = stepper(story.steps.length + 1, render);
    body.append(controls(choice(["The same seat", "A deadlock", "The empty door"], (i) => { story = stories[i]; walk.reset(story.steps.length + 1); })), level,
      el("div", { class: "pair sides" }, talk, store), say, walk);
    render(0);
  };

  figures.circle = (body) => {
    const names = ["Ana", "Bo", "Cy"], waits = {}, say = readout();
    // The third box is as wide as the other two together, so that every line is straight and none covers another.
    const areas = ["t0 . t1", "t2 t2 t2"];
    let from = null;
    const boxes = Object.fromEntries(names.map((name, i) => [`t${i}`, { title: name, body: "works", onclick: () => pick(i) }]));
    const board = stage(boxes, { columns: "170px 90px 170px", areas, gap: "44px 0" }, { columns: "minmax(0, 1fr) 48px minmax(0, 1fr)", areas, gap: "40px 0", below: 440 });
    const chain = (i) => { const path = [i]; while (waits[path.at(-1)] !== undefined) path.push(waits[path.at(-1)]); return path; };
    function pick(i) {
      if (from === null) {
        if (waits[i] !== undefined) return draw(`${names[i]} is waiting already, and a transaction can only wait for one other.`);
        from = i;
        return draw(`${names[i]} needs a row that somebody else has changed. Whose? Choose the other one.`);
      }
      if (i === from) { from = null; return draw("Choose somebody who has to wait."); }
      const path = chain(i), me = from;
      from = null;
      if (path.includes(me)) return draw(`${names[me]} asks: for whom is ${names[i]} waiting? The chain is ${path.slice(0, path.indexOf(me) + 1).map((k) => names[k]).join(", then ")}. It leads back to ${names[me]}. <b class="bad">Deadlock detected.</b> ${names[me]} gets an error, and those who waited for ${names[me]} can go on.`, () => { for (const k in waits) if (waits[k] === me) delete waits[k]; });
      waits[me] = i;
      draw(`${names[me]} follows the chain: ${path.map((k) => names[k]).join(", then ")}. It ends with ${names[path.at(-1)]}, who is not waiting. <b>So ${names[me]} may wait.</b>`);
    }
    function draw(text, then) {
      then?.();
      board.wires.length = 0;
      for (const k in waits) board.wires.push({ from: `t${k}`, to: `t${waits[k]}` });
      names.forEach((_, i) => board.set(`t${i}`, waits[i] !== undefined ? `waits for ${names[waits[i]]}` : "works"));
      board.mark(from === null ? [] : [`t${from}`]);
      board.draw();
      say.say(text);
    }
    body.append(board.node, say, controls(btn("Start again", () => { for (const k in waits) delete waits[k]; from = null; draw("Choose somebody who has to wait."); })));
    draw("Choose somebody who has to wait.");
  };
