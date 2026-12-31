  /* ---------- chapter 10 ---------- */

  figures.plug = (body) => {
    const say = readout(), boxes = el("div", { class: "trio thirds" });
    // What is where after each step: the pages in memory, the log file, the data file.
    const steps = [
      { memory: 200, log: [], file: 200, say: "One concert has 200 free seats. The page is in memory and in its file. A customer wants a ticket." },
      { memory: 199, log: [], file: 200, say: "The seat is taken and the order is written, both in memory only. The log record exists there too, but it is not on the disk yet." },
      { memory: 199, log: ["sale", "commit"], file: 200, say: "The log is on the disk, with the sale and the commit. <b>Only now does the customer get an answer.</b>", told: true },
      { memory: 199, log: ["sale", "commit"], file: 199, say: "Some time later the page goes to its file as well. Nobody had to wait for that.", told: true },
      { memory: 199, log: [], file: 199, say: "Checkpoint: all pages are in their files, so the log can start afresh.", told: true },
    ];
    let at = 0, dead = false, withLog = true;
    const now = () => {
      const s = steps[at];
      return withLog ? s : { ...s, log: [], say: ["", s.say, "Without a log, the server answers when the change is in memory. <b>The customer gets a confirmation.</b>", s.say, "Everything is in its file."][at] || s.say };
    };
    const next = btn("Next", () => { at++; draw(); }, "main"), plug = btn("Pull the plug", () => { dead = true; draw(); });
    const on = btn("Switch it on", () => {
      const s = now(), seats = s.log.length ? 199 : s.file;
      const lost = s.told && seats === 200;
      dead = false; at = seats === 199 ? 4 : 0;
      draw(`${s.log.length ? "The server reads the log and makes the change again." : "The log is empty, so the files are taken as they are."} There are ${seats} free seats. ` +
        (lost ? "<b class=\"bad\">The customer has a confirmation, and the order is gone.</b>" : s.told ? "<b class=\"good\">The order is there, as promised.</b>" : "<b class=\"good\">The sale never happened, and nobody was told that it did.</b>"));
    }, "main");
    const again = btn("Start again", () => { at = 0; dead = false; draw(); });
    function draw(text) {
      const s = now(), part = (name, css, ...kids) => el("div", { class: `box ${css}` }, el("h4", {}, name), el("div", { class: "body" }, ...kids));
      const seats = (n) => el("p", { style: "margin:0" }, `free: ${n}`);
      boxes.replaceChildren(part("Memory", dead ? "mute" : "on", dead ? el("p", { style: "margin:0" }, "empty") : seats(s.memory)),
        part("Log, on disk", s.log.length ? "on" : "mute", el("p", { style: "margin:0" }, s.log.length ? s.log.join(", ") : withLog ? "empty" : "none")),
        part("Data file, on disk", s.file === 199 ? "on" : "", seats(s.file)));
      next.hidden = plug.hidden = dead;
      on.hidden = !dead;
      next.disabled = at === steps.length - 1;
      say.say(text || (dead ? "The power is gone, and with it everything in memory. The disk still has what you see." : s.say));
    }
    body.append(controls(choice(["With a log", "Without"], (i) => { withLog = !i; at = 0; dead = false; draw(); })), boxes, say, controls(next, plug, on, again));
    draw();
  };

  figures.torn = (body) => {
    const PIECES = 8, changed = [0, 3, 6, 7], say = readout(), row = el("div", { class: "cells torn" }), rec = el("div", { class: "cells torn" });
    let cut = 4, repaired = false;
    function draw() {
      const all = Array.from({ length: PIECES }, (_, i) => i), isNew = (i) => i < cut || repaired;
      row.replaceChildren(...all.map((i) => (changed.includes(i) ? cell(isNew(i) ? "new" : "old", isNew(i) ? "on" : "bad") : cell("same", "dim"))));
      rec.replaceChildren(...all.map((i) => (changed.includes(i) ? cell("new", "on") : cell("", "ghost"))));
      const arrived = changed.filter((i) => i < cut).length;
      say.say(repaired ? "<b class=\"good\">Repaired.</b> The log had all four changed blocks, so it did not matter which of them had arrived."
        : arrived === 0 ? "The power failed before any changed block was written. The page is the old one."
        : arrived === changed.length ? "All changed blocks were written before the power failed."
        : `The power failed when ${arrived} of the ${changed.length} changed blocks were written. This mixture never existed in memory.`);
    }
    body.append(slider("Blocks written", 0, PIECES, cut, (v) => { cut = v; repaired = false; draw(); }),
      el("p", { class: "label", style: "margin:16px 0 6px" }, "The page on the disk"), row,
      el("p", { class: "label", style: "margin:14px 0 6px" }, "The record in the log"), rec, say,
      controls(btn("Repeat the record", () => { repaired = true; draw(); }, "main")));
    draw();
  };
