  /* ---------- chapter 1 ---------- */

  const card = (value, why, css = "") => el("div", { class: `tok ${css}` }, el("span", { class: "v" }, value), el("span", { class: "k" }, why));
  const four = (n) => [n >>> 24, (n >> 16) & 255, (n >> 8) & 255, n & 255].join(" ");
  const utf8 = (text) => [...new TextEncoder().encode(text)];

  figures.talk = (body) => {
    const steps = [
      { say: "<code>psql</code> has just connected. The pipe is open, and nobody has said anything yet." },
      { way: ["c", "s"], what: "encrypt?", cards: [[four(8), "length"], ["80877103", "a number that means \u201ccan we use SSL?\u201d"]], c: "asks for encryption", say: "The first question is about privacy. This message has no letter in front. <code>psql</code> asks twice, once for each kind of encryption it knows." },
      { way: ["s", "c"], what: "N", cards: [["N", "no"]], c: "goes on without", s: "said no", say: "One single byte, without a length. The connection stays open, and <code>psql</code> goes on without encryption." },
      { way: ["c", "s"], what: "hello", cards: [[four(63), "length"], ["0 3 0 0", "version 3.0"], ["user nightowl", "who I am"], ["database nightowl", "where I want to go"], ["application_name psql", "which program I am"], ["0", "the end"]], c: "waits to be let in", s: "knows the user", say: "<b>The startup message.</b> A version number, then names and values. In the real message a zero byte follows every word." },
      { way: ["s", "c"], what: "R  S  Z", cards: [["R", "come in, no password needed", "on"], ["S", "server_version is 14.0", "on"], ["S", "client_encoding is UTF8, and some more like this", "on"], ["Z", "ready for a query", "on"]], c: "shows its prompt", s: "waits for a query", say: "<b>Four kinds of news in one delivery.</b> Each has a letter and a length. <code>Z</code> is the important one. When it arrives, <code>psql</code> shows its prompt." },
      { way: ["c", "s"], what: "SELECT 1;", cards: [["Q", "a query", "on"], [four(14), "length"], ["SELECT 1;", "what you typed"], ["0", "the end"]], c: "waits for an answer", s: "has a query", say: "You press Enter. The letter <code>Q</code> says that this is a query, and its text comes along unchanged." },
      { way: ["s", "c"], what: "T  D  C  Z", cards: [["T", "one column, named ?column?, a whole number", "on"], ["D", "one row, holding 1", "on"], ["C", "finished, one row", "on"], ["Z", "ready for the next query", "on"]], c: "prints the table", s: "waits for a query", say: "<b>The answer.</b> Columns first, then the rows, then \u201cfinished\u201d. And <code>Z</code> again, because the server is ready for more." },
      { way: ["c", "s"], what: "X", cards: [["X", "goodbye", "on"], [four(4), "length, and no body"]], c: "closes", s: "closes", say: "You type <code>\\q</code>. The shortest message there is: a letter, and a length of 4 that counts only itself." },
    ];
    const board = stage({ c: { title: "psql" }, s: { title: "Your server" } }, { columns: "1fr 1fr", areas: ["c s"], gap: "0 300px" }, { columns: "1fr", areas: ["c", "s"], gap: "72px", below: 720 });
    board.wires.push({ from: "c", to: "s", head: false });
    const cards = el("div", { class: "toks shelf" }), say = readout();
    let turn = 0;
    function paint(at) {
      let c = "connected", s = "waits for the first message";
      for (const step of steps.slice(0, at + 1)) { c = step.c || c; s = step.s || s; }
      board.set("c", `<small>${c}</small>`);
      board.set("s", `<small>${s}</small>`);
      board.mark(steps[at].way ? [steps[at].way[1]] : []);
      cards.replaceChildren(...(steps[at].cards ? steps[at].cards.map((c) => card(...c)) : [el("span", { class: "empty" }, "No bytes yet")]));
      board.draw();
    }
    async function render(at, forward) {
      const mine = ++turn, { way, what, say: words } = steps[at];
      board.stop();
      if (forward && way) {
        paint(at - 1);
        board.mark([way[0]]);
        if (!await board.fly(...way, what) || mine !== turn) return;
      }
      paint(at);
      say.say(words);
    }
    body.append(board.node, cards, say, stepper(steps.length, render));
    render(0);
  };

  figures.frame = (body) => {
    const NEXT = "SELECT 2;";
    let sql = "SELECT 1;", got = 3;
    const pack = (text) => {
      const data = utf8(text), size = four(data.length + 5).split(" ");
      return [["Q", "type"], ...size.map((n) => [n, "size"]), ...data.map((b) => [b === 32 ? "\u00a0" : b > 32 && b < 127 ? String.fromCharCode(b) : String(b), "body"]), ["0", "body"]];
    };
    const rows = [el("div", { class: "cells" }), el("div", { class: "cells" })];
    const know = Object.fromEntries(["Type", "Length", "Body"].map((name) => [name, el("div", { class: "box mute" })]));
    const field = el("input", { class: "field", "aria-label": "A query", spellcheck: "false", autocomplete: "off", autocapitalize: "off", maxlength: "40", oninput: () => { sql = field.value; draw(); } });
    const say = readout(), slide = slider("Arrived", 0, 10, got, (v) => { got = v; draw(); }, (v) => `${v} bytes`);
    function draw() {
      const first = pack(sql), next = pack(NEXT), size = first.length;
      slide.limit(0, size + next.length);
      got = Math.min(got, size + next.length);
      slide.set(got);
      const paint = (row, bytes, from) => row.replaceChildren(...bytes.map(([shown, part], i) => cell(shown, from + i < got ? `wash ${part}` : "ghost dim")));
      paint(rows[0], first, 0);
      paint(rows[1], next, size);
      const facts = { Type: got > 0 ? "Q, a query" : "", Length: got > 4 ? `${size - 1}, so ${size - 5} more after it` : "", Body: got >= size ? "complete" : got > 5 ? `${got - 5} of ${size - 5} bytes` : "" };
      for (const name in know) {
        know[name].className = `box ${facts[name] ? "on" : "mute"}`;
        know[name].replaceChildren(el("h4", {}, name), el("small", {}, facts[name] || "not known yet"));
      }
      const left = got - size, bytes = (n) => `${n} byte${n === 1 ? "" : "s"}`;
      say.say(got === 0 ? "Nothing has arrived. The server waits."
        : got < 5 ? `The letter is here, and ${got === 1 ? "none" : `${got - 1}`} of the 4 length bytes. The server cannot know yet how long the message is. <b>Wait.</b>`
        : left < 0 ? `The length says ${size - 1}. That counts its own 4 bytes, so ${size - 5} bytes of body must follow. ${bytes(-left)} ${left === -1 ? "is" : "are"} missing. <b>Wait.</b>`
        : left === 0 ? '<span class="good">Complete.</span> The server can answer now. It did not have to look for an end mark, it only had to count.'
        : `<span class="good">The first message is complete.</span> The ${left === 1 ? "byte" : `${left} bytes`} after it belong${left === 1 ? "s" : ""} to the next one. ${left < next.length ? "They stay where they are until the rest has come." : "It is complete as well, so the server answers both, one after the other."}`);
    }
    const use = (text) => { sql = field.value = text; got = 3; draw(); };
    body.append(field, controls(label("Try"), ...["SELECT 1;", "", "SELECT 'Zo\u00eb';"].map((t) => chip(t || "(nothing)", () => use(t)))),
      slide, lane("This message", rows[0]), lane("The next one", rows[1]), el("div", { class: "trio thirds" }, Object.values(know)), say);
    use(sql);
  };

  figures.answer = (body) => {
    const picks = [
      { sql: "SELECT 1", value: "1", type: "23", kind: "whole number", bytes: "0 4", size: "4 bytes" },
      { sql: "SELECT 'owl'", value: "owl", type: "25", kind: "text", bytes: "-1", size: "the size varies" },
      { sql: "SELECT ''", value: "", type: "25", kind: "text", bytes: "-1", size: "the size varies" },
      { sql: "SELECT NULL", value: null, type: "25", kind: "text", bytes: "-1", size: "the size varies" },
    ];
    const lanes = el("div", {}), say = readout();
    function show(i) {
      const p = picks[i], size = p.value === null ? 0 : p.value.length;
      const row = (name, ...cards) => { const l = lane(name, el("div", { class: "toks flat" }, cards)); return l; };
      lanes.replaceChildren(
        row("Columns", card("T", "row description"), card(four(33), "length"), card("0 1", "one column"), card("?column?", "its name"), card(p.type, p.kind, "on"), card(p.bytes, p.size), card("\u2026", "four numbers you can ignore")),
        row("The row", card("D", "data row"), card(four(10 + size), "length"), card("0 1", "one value"), card(p.value === null ? "-1" : four(size), p.value === null ? "no value at all" : `${size} byte${size === 1 ? "" : "s"} follow${size === 1 ? "s" : ""}`, "on"), p.value ? card(p.value, "the value", "on") : null),
        row("The end", card("C", "command complete"), card(four(13), "length"), card("SELECT 1", "one row")));
      say.say([
        "The number 1 travels as text, as the letter <code>1</code>. The type 23 tells <code>psql</code> to treat it as a whole number and to line it up on the right.",
        "Text looks the same on the wire. Only the type is different, and the length of the value: 3 bytes. Your server learns this in chapter 4.",
        "<b>An empty text.</b> The length is 0, so nothing follows. There is a value here. It just has no letters in it.",
        "<b>NULL.</b> The length is -1. That is no real length, it is a sign that says \u201cthere is no value\u201d. No bytes follow. The <code>-1</code> is sent as the four bytes 255 255 255 255.",
      ][i]);
    }
    body.append(controls(choice(picks.map((p) => p.sql), show)), lanes, say);
    show(0);
  };

  figures.lunch = (body) => play(body, {
    names: ["One thread for all", "A thread for each client"],
    boxes: { a: { title: "Ana", body: "<small>opens psql</small>" }, s: { title: "Your server", body: "<small>waits at the door</small>" }, b: { title: "Bo", body: "<small>is in a hurry</small>" } },
    wires: [["a", "s"], ["b", "s"]],
    wide: { columns: "1fr 1.3fr 1fr", areas: ["a s b"], gap: "30px 120px" },
    narrow: { columns: "1fr 1fr", areas: ["a b", "s s"], gap: "56px 16px" },
    scripts: [[
      { say: "Ana and Bo both want to ask something. The server does everything itself, one thing after the other." },
      { go: [["a", "s", "hello"], ["s", "a", "ready"]], set: { a: "<small>has a prompt</small>", s: "<small>reads from Ana</small>" }, on: ["a", "s"], say: "Ana comes first. The server opens the door and waits for a query." },
      { set: { a: "<small>went to lunch, psql is still open</small>" }, on: ["s"], say: "Ana goes to lunch. No goodbye has come, so the server goes on waiting for the next message." },
      { go: [["b", "s", "hello"]], set: { b: "<small>sees nothing, no prompt</small>" }, bad: ["b"], say: '<span class="bad">Bo is stuck.</span> Bo\'s hello has arrived, but nobody reads it. The only thread is waiting for Ana.' },
      { go: [["a", "s", "X"], ["s", "b", "ready"]], set: { a: "<small>is back, and has left psql</small>", s: "<small>reads from Bo</small>", b: "<small>has a prompt at last</small>" }, on: ["b", "s"], say: "An hour later Ana says goodbye. Only now is it Bo's turn." },
    ], [
      { say: "The same day, with one change. The main thread only opens the door, and each client gets a thread." },
      { go: [["a", "s", "hello"], ["s", "a", "ready"]], set: { a: "<small>has a prompt</small>", s: "<small>main thread: at the door<br>thread 1: reads from Ana</small>" }, on: ["a", "s"], say: "Ana gets thread 1. The main thread is already back at the door." },
      { set: { a: "<small>went to lunch, psql is still open</small>" }, on: ["s"], say: "Ana goes to lunch. Thread 1 goes on waiting. It costs a little memory and does not bother anybody." },
      { go: [["b", "s", "hello"], ["s", "b", "ready"]], set: { b: "<small>has a prompt</small>", s: "<small>main thread: at the door<br>thread 1: reads from Ana<br>thread 2: reads from Bo</small>" }, on: ["b", "s"], say: '<span class="good">Bo gets in at once.</span> Nobody else uses thread 2.' },
      { go: [["b", "s", "SELECT 1;"], ["s", "b", "1"]], set: { b: "<small>has the answer</small>" }, on: ["b", "s"], say: "Bo has the answer before the soup is served." },
    ]],
  });
