(function () {
  "use strict";

  /* Shared parts of all figures. build.py joins the files in this folder into one. */

  const figures = {};
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
  const esc = (text) => String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  /** el("div", { class: "x", onclick: f }, "text", child) */
  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) {
      if (name.startsWith("aria-")) { node.setAttribute(name, value); continue; }
      if (value === false || value == null) continue;
      if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
      else if (name === "html") node.innerHTML = value;
      else node.setAttribute(name, value === true ? "" : value);
    }
    node.append(...kids.flat().filter((kid) => kid != null));
    return node;
  }

  const btn = (text, onclick, css = "", attrs = {}) => el("button", { type: "button", class: `btn ${css}`, onclick, ...attrs }, text);
  const chip = (text, onclick) => el("button", { type: "button", class: "chip", onclick }, text);
  const controls = (...kids) => el("div", { class: "controls" }, ...kids);
  const label = (text) => el("span", { class: "label" }, text);
  const cell = (text, css = "") => el("span", { class: `cell ${css}` }, text);
  const lane = (name, ...kids) => el("div", { class: "lane" }, label(name), ...kids);

  /** The sentence under a figure that says what just happened. */
  function readout(html = "") {
    const node = el("div", { class: "readout", "aria-live": "polite", html });
    node.say = (plain) => {
      const text = plain.replace(/<[^>]*>|"([^"<]*)"/g, (all, quoted) => (quoted === undefined ? all : `\u201c${quoted}\u201d`)).replace(/(\w)'(\w)/g, "$1\u2019$2");
      if (node.innerHTML !== text) node.innerHTML = text;
    };
    return node;
  }

  /** Buttons of which exactly one is pressed. */
  function choice(options, onpick, first = 0) {
    const buttons = options.map((text, i) => btn(text, () => pick(i)));
    const pick = (i, quiet) => {
      buttons.forEach((b, k) => b.setAttribute("aria-pressed", k === i));
      if (!quiet) onpick(i);
    };
    pick(first, true);
    return el("span", { class: "group", role: "group" }, buttons);
  }

  function toggle(text, onchange, on = false) {
    const node = btn(text, () => {
      on = !on;
      node.setAttribute("aria-pressed", on);
      onchange(on);
    }, "", { "aria-pressed": on });
    return node;
  }

  function slider(name, min, max, value, oninput, show = String) {
    const out = el("output", {}, show(value));
    const input = el("input", { type: "range", min, max, value, "aria-label": name, oninput: () => { sync(); oninput(+input.value); } });
    const sync = () => { out.textContent = show(+input.value); input.setAttribute("aria-valuetext", show(+input.value)); };
    const node = el("div", { class: "slide" }, label(name), input, out);
    node.set = (v) => { input.value = v; sync(); };
    node.limit = (low, high) => { input.min = low; input.max = high; sync(); };
    return node;
  }

  /** Back and Next, and Play where that helps. */
  function stepper(count, render, { play = false } = {}) {
    let at = 0, playing = 0;
    const back = btn("Back", () => { stop(); go(at - 1); });
    const next = btn("Next", () => { stop(); go(at === count - 1 ? 0 : at + 1); }, "main");
    const place = el("span", { class: "count" });
    const run = play && btn("Play", async () => {
      if (playing) return stop();
      const mine = playing = Date.now();
      run.textContent = "Pause";
      if (at === count - 1) go(0);
      while (playing === mine && at < count - 1) {
        go(at + 1);
        await sleep(3400);
      }
      if (playing === mine) stop();
    });
    const stop = () => { playing = 0; if (run) run.textContent = "Play"; };
    function go(i, quiet) {
      const forward = i === at + 1;
      at = i;
      back.disabled = at === 0;
      next.textContent = at === count - 1 ? "Start again" : "Next";
      place.textContent = `${at + 1} / ${count}`;
      if (!quiet) render(at, forward);
    }
    const node = controls(back, next, place, run || null);
    node.reset = (n = count) => { stop(); count = n; go(0); };
    go(0, true);
    return node;
  }

  /* ---------- boxes joined by wires ---------- */

  const NARROW = 620;

  /**
   * A grid of boxes. `wide` and `narrow` are { columns, areas, gap }; an area is the id of a box.
   * Lines are worked out from where the boxes really are, so they always end at an edge.
   */
  function stage(boxes, wide, narrow) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "wires");
    svg.setAttribute("aria-hidden", "true");
    const node = el("div", { class: "stage" }, svg);
    const parts = {}, wires = [];
    let flights = 0;

    for (const [id, box] of Object.entries(boxes)) {
      const inner = [el("h4", {}, box.title), el("div", { class: "body" })];
      parts[id] = box.onclick
        ? el("button", { type: "button", class: "box click", onclick: box.onclick }, ...inner)
        : el("div", { class: "box" }, ...inner);
      parts[id].style.gridArea = id;
      node.append(parts[id]);
      set(id, box.body || "");
    }

    function set(id, body) {
      const target = parts[id].querySelector(".body");
      if (typeof body === "string") target.innerHTML = body; else target.replaceChildren(body);
    }

    const isSmall = () => node.clientWidth < (narrow.below || NARROW);
    const rect = (id) => {
      const a = parts[id].getBoundingClientRect(), b = node.getBoundingClientRect();
      return { l: a.left - b.left, r: a.right - b.left, t: a.top - b.top, b: a.bottom - b.top };
    };

    /** Corner points of the line from one box to another. `way` true: leave at the bottom. */
    function route(from, to, way) {
      const down = way === "narrow" ? isSmall() : way;
      const a = rect(from), b = rect(to);
      const row = [Math.max(a.t, b.t), Math.min(a.b, b.b)], col = [Math.max(a.l, b.l), Math.min(a.r, b.r)];
      const mid = (x, y) => Math.round((x + y) / 2) + 0.5;
      if (row[1] - row[0] > 14 && way !== "narrow") {
        const y = mid(...row);
        return a.r <= b.l ? [[a.r, y], [b.l, y]] : [[a.l, y], [b.r, y]];
      }
      if (col[1] - col[0] > 14) {
        const x = mid(...col);
        return a.b <= b.t ? [[x, a.b], [x, b.t]] : [[x, a.t], [x, b.b]];
      }
      if (down) {
        const [y1, y2] = a.b <= b.t ? [a.b, b.t] : [a.t, b.b], x1 = mid(a.l, a.r), x2 = mid(b.l, b.r), y = mid(y1, y2);
        return [[x1, y1], [x1, y], [x2, y], [x2, y2]];
      }
      const [x1, x2] = a.r <= b.l ? [a.r, b.l] : [a.l, b.r], y1 = mid(a.t, a.b), y2 = mid(b.t, b.b), x = mid(x1, x2);
      return [[x1, y1], [x, y1], [x, y2], [x2, y2]];
    }

    function draw() {
      const small = isSmall(), plan = small ? narrow : wide;
      node.style.gridTemplateColumns = plan.columns;
      node.style.gridTemplateAreas = plan.areas.map((row) => `"${row}"`).join(" ");
      node.style.gap = plan.gap || (small ? "26px 22px" : "30px 60px");
      let paths = "";
      for (const wire of wires) {
        if (wire.hidden || !node.clientWidth) continue;
        const points = route(wire.from, wire.to, wire.down), css = `${wire.css || ""} ${wire.dash ? "dash" : ""}`;
        paths += `<path class="${css}" d="M${points.map((p) => p.join(" ")).join("L")}"/>`;
        if (wire.head !== false) {
          const [x, y] = points.at(-1), [px, py] = points.at(-2), dx = Math.sign(x - px) * 6, dy = Math.sign(y - py) * 6;
          paths += `<path class="head ${wire.css || ""}" d="M${x - dx - dy * 0.7} ${y - dy - dx * 0.7}L${x} ${y}L${x - dx + dy * 0.7} ${y - dy + dx * 0.7}"/>`;
        }
      }
      svg.innerHTML = paths;
    }

    /** A small label that travels along the line between two boxes. */
    async function fly(from, to, text, { ms = 750, css = "", down, always = false } = {}) {
      const mine = flights;
      if (reduced.matches || !node.clientWidth) return always ? sleep(ms).then(() => mine === flights) : mine === flights;
      const points = route(from, to, down), pill = el("span", { class: `pill fly ${css}` }, text);
      node.append(pill);
      const lengths = points.slice(1).map((p, i) => Math.hypot(p[0] - points[i][0], p[1] - points[i][1]));
      const total = lengths.reduce((a, b) => a + b, 0) || 1, w = pill.offsetWidth, h = pill.offsetHeight, start = performance.now();
      return new Promise((done) => {
        (function frame(now) {
          const time = Math.min(Math.max((now - start) / ms, 0), 1);
          if (mine !== flights || !node.isConnected) { pill.remove(); return done(false); }
          let left = total * (time < 0.5 ? 2 * time * time : 1 - 2 * (1 - time) ** 2), i = 0;
          while (i < lengths.length - 1 && left > lengths[i]) left -= lengths[i++];
          const part = lengths[i] ? Math.min(left / lengths[i], 1) : 1;
          const x = points[i][0] + (points[i + 1][0] - points[i][0]) * part, y = points[i][1] + (points[i + 1][1] - points[i][1]) * part;
          const safe = Math.max(0, Math.min(node.clientWidth - w, x - w / 2));
          pill.style.transform = `translate(${safe}px, ${y - h / 2}px)`;
          if (time < 1) return requestAnimationFrame(frame);
          pill.remove();
          done(true);
        })(start);
      });
    }

    new ResizeObserver(() => requestAnimationFrame(draw)).observe(node);
    return {
      node, parts, wires, set, draw, fly,
      stop() { flights++; node.querySelectorAll(".fly").forEach((pill) => pill.remove()); },
      mark(ids, css = "on") { for (const id in parts) parts[id].classList.toggle(css, ids.includes(id)); },
    };
  }

  /* ---------- trees ---------- */

  /**
   * A tree of boxes. A node is { title, body, css, kids }. Where a tree is too wide for the screen,
   * it becomes a list with steps to the right. Lines are measured, so they end at the boxes.
   */
  function treeview() {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "wires");
    svg.setAttribute("aria-hidden", "true");
    const holder = el("div", { class: "holder" }), node = el("div", { class: "stage treeview" }, svg, holder);
    let links = [];

    function grow(item) {
      const box = el(item.onclick ? "button" : "div", { class: `box ${item.onclick ? "click" : ""} ${item.css || ""}`, type: item.onclick && "button", onclick: item.onclick },
        el("h4", {}, item.title), item.body ? el("div", { class: "body", html: item.body }) : null);
      const kids = (item.kids || []).map(grow);
      kids.forEach((kid) => links.push([box, kid.firstChild, item.off]));
      return el("div", { class: "limb" }, box, kids.length ? el("div", { class: "twigs" }, kids) : null);
    }

    function draw() {
      if (!node.clientWidth) return;
      node.classList.remove("outline");
      if (holder.scrollWidth > node.clientWidth + 1) node.classList.add("outline");
      const small = node.classList.contains("outline"), zero = node.getBoundingClientRect();
      const at = (box) => { const r = box.getBoundingClientRect(); return { l: r.left - zero.left, r: r.right - zero.left, t: r.top - zero.top, b: r.bottom - zero.top }; };
      svg.innerHTML = links.map(([from, to]) => {
        const a = at(from), b = at(to), half = (x, y) => Math.round((x + y) / 2) + 0.5;
        const points = small ? [[Math.round(a.l) + 12.5, a.b], [Math.round(a.l) + 12.5, half(b.t, b.b)], [b.l, half(b.t, b.b)]]
          : [[half(a.l, a.r), a.b], [half(a.l, a.r), half(a.b, b.t)], [half(b.l, b.r), half(a.b, b.t)], [half(b.l, b.r), b.t]];
        return `<path d="M${points.map((p) => p.join(" ")).join("L")}"/>`;
      }).join("");
    }

    new ResizeObserver(() => requestAnimationFrame(draw)).observe(node);
    return { node, draw, show(...roots) { links = []; holder.replaceChildren(...roots.map(grow)); draw(); } };
  }

  /**
   * A stage with a script. Each step may have:
   *   go    [[from, to, label], ...] what travels, one after the other
   *   set   { id: html }             what the boxes say afterwards (kept until changed)
   *   on, bad   [ids]                which boxes stand out
   *   say   html                     the sentence below
   */
  function play(body, { boxes, wires, wide, narrow, scripts, names, before, auto }) {
    const board = stage(boxes, wide, narrow), text = readout();
    board.wires.push(...wires.map(([from, to, more]) => ({ from, to, head: false, ...more })));
    let steps = scripts[0];

    async function render(at, forward) {
      board.stop();
      const step = steps[at];
      text.say(step.say);
      if (forward && step.go) {
        paint(at - 1);
        board.mark([]);
        board.mark([], "bad");
        for (const [from, to, what, more] of step.go) {
          board.mark([from, to]);
          if (!await board.fly(from, to, what, more)) return;
        }
      }
      paint(at);
    }

    function paint(at) {
      const now = {};
      for (const id in boxes) now[id] = boxes[id].body || "";
      steps.slice(0, at + 1).forEach((step) => Object.assign(now, step.set));
      for (const id in now) board.set(id, now[id]);
      board.mark(steps[at].on || []);
      board.mark(steps[at].bad || [], "bad");
      board.draw();
    }

    const walk = stepper(steps.length, render, { play: auto });
    if (names) body.append(controls(choice(names, (i) => { steps = scripts[i]; walk.reset(steps.length); })));
    if (before) body.append(before);
    body.append(board.node, text, walk);
    render(0);
  }

  function start() {
    document.querySelectorAll("[data-fig]").forEach((body) => {
      body.replaceChildren();
      try { figures[body.dataset.fig](body); }
      catch (error) {
        console.error(error);
        body.replaceChildren(el("p", {}, "This figure failed to load. The text around it says the same thing."));
      }
    });
  }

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

  /* ---------- chapter 2 ---------- */

  figures.page = (body) => {
    const SIZE = 8192, NAMES = ["Ana, seat A12", "Bo, two seats, row C", "Cy", "Dee, standing, pays at the door", "Eli, balcony", "Flo, row F with friends"];
    let slots, high, next, news;
    const list = el("div", { class: "cells" }), paper = el("div", { class: "sheet" }), say = readout();
    const low = () => 20 + slots.length * 4, room = () => high - low() - 4;
    const wanted = () => 700 + ((next * 613) % 5) * 260;
    const add = btn("Add a row", () => {
      const size = wanted(), name = NAMES[next % NAMES.length];
      if (size > room()) return say.say(`<span class="bad">No room.</span> The next row needs ${size} bytes and 4 for its slot. The middle has ${Math.max(high - low(), 0)}. ${slots.some((s) => !s) || gaps() ? "But there are gaps between the records. Press Compact." : "The database would go on with a new page."}`);
      let i = slots.findIndex((s) => !s);
      const again = i >= 0;
      if (!again) i = slots.length;
      high -= size;
      slots[i] = { at: high, size, name };
      next++;
      news = i;
      draw();
      say.say(`${size} bytes went to position ${high}, right in front of the last record. ${again ? `Slot ${i} was empty, so it is used again.` : `Slot ${i} was added at the front and says where the record is.`}`);
    }, "main");
    const pack = btn("Compact", () => {
      high = SIZE;
      slots.forEach((s) => { if (s) { high -= s.size; s.at = high; } });
      news = -1;
      draw();
      say.say("The records moved to the end and the gaps are gone. Look at the slots: their numbers are the same, only the positions changed.");
    });
    const gaps = () => SIZE - high - slots.reduce((n, s) => n + (s ? s.size : 0), 0);
    function drop(i) {
      const gone = slots[i];
      slots[i] = null;
      news = -1;
      draw();
      say.say(`${gone.name} is deleted. Slot ${i} is empty now, and ${gone.size} bytes are a gap that nobody uses. The other slots keep their numbers.`);
    }
    function draw() {
      const pct = (n) => `${(n / SIZE) * 100}%`;
      list.replaceChildren(...slots.map((s, i) => el("button", { type: "button", class: `slotcell ${s ? "" : "none"} ${i === news ? "new" : ""}`, disabled: !s, onclick: () => drop(i), "aria-label": s ? `Slot ${i}, delete ${s.name}` : `Slot ${i}, empty` }, el("b", {}, `slot ${i}`), el("span", {}, s ? `at ${s.at}` : "empty"))));
      if (!slots.length) list.append(el("span", { class: "empty" }, "no slots yet"));
      paper.replaceChildren(
        el("span", { class: "bit head", style: `left:0;width:${pct(low())}` }),
        ...slots.map((s, i) => s && el("span", { class: `bit row ${i === news ? "new" : ""}`, style: `left:${pct(s.at)};width:${pct(s.size)}` }, String(i))).filter(Boolean));
      pack.disabled = !gaps();
    }
    function reset() { slots = []; high = SIZE; next = 0; news = -1; draw(); say.say("An empty page. The header takes 20 bytes, and everything else is free."); }
    body.append(controls(add, pack, btn("Start again", reset)), lane("Slots (press one to delete its row)", list),
      el("div", { class: "ends" }, el("span", {}, "byte 0"), el("span", {}, "free space in the middle"), el("span", {}, "8192")), paper, say);
    reset();
    for (let i = 0; i < 3; i++) add.click();
    say.say("This page holds three rows. The slots grow from the left, the records from the right. Add more.");
  };

  figures.row = (body) => {
    const state = { number: 7, buyer: "Zo\u00eb", paid: true, nulls: new Set() };
    const out = el("div", { class: "parts still" }), say = readout();
    const names = ["number", "buyer", "paid"], kinds = { number: "integer", buyer: "text", paid: "boolean" };
    const part = (title, bytes, css = "") => el("div", { class: `chunk ${css}` }, el("div", { class: "cells small" }, bytes.map((b) => cell(b, "wash"))), el("small", {}, title));
    const hex = (n) => n.toString(16).padStart(2, "0");
    function draw() {
      const bits = names.reduce((n, name, i) => n | (state.nulls.has(name) ? 1 << i : 0), 0), text = utf8(state.buyer), n = state.number >>> 0;
      const there = (name) => !state.nulls.has(name), four = (x) => [x >>> 24, (x >> 16) & 255, (x >> 8) & 255, x & 255].map(hex);
      const none = (name) => (there(name) ? "" : "dim");
      out.replaceChildren(...[
        part("missing values", [0, 0, 0, 0, 0, 0, 0, bits].map(hex)),
        part("number", four(there("number") ? n : 0), none("number")),
        part("buyer: length", four(there("buyer") ? text.length : 0), none("buyer")),
        part("paid", [hex(there("paid") && state.paid ? 1 : 0)], none("paid")),
        there("buyer") && text.length > 0 && part("buyer: text", text.map(hex))].filter(Boolean));
      const total = out.querySelectorAll(".cell").length;
      say.say(state.nulls.size ? `<b>${total} bytes.</b> The first eight bytes make the number ${bits}, which is ${bits.toString(2).padStart(3, "0")} in bits. A 1 means that a value is missing, and the bit on the right belongs to the first column. Its field contains only zeros.`
        : `<b>${total} bytes.</b> ${text.length !== [...state.buyer].length ? `The name has ${[...state.buyer].length} letters and ${text.length} bytes. The length counts bytes.` : "The first eight bytes are 0, so nothing is missing. The bytes are shown in hexadecimal, two characters for each."}`);
    }
    const field = el("input", { class: "field", "aria-label": "Buyer", maxlength: "14", spellcheck: "false", autocomplete: "off", value: state.buyer, oninput: () => { state.buyer = field.value; draw(); } });
    body.append(slider("number", 0, 1000, 7, (v) => { state.number = v; draw(); }), el("div", { class: "slide" }, label("buyer"), field, el("output")),
      controls(toggle("paid", (on) => { state.paid = on; draw(); }, true), el("span", { class: "gap" }), label("Set to NULL"), ...names.map((name) => toggle(name, (on) => { on ? state.nulls.add(name) : state.nulls.delete(name); draw(); }))),
      el("div", { style: "height:18px" }), out, say);
    draw();
  };

  /* ---------- chapter 3 ---------- */

  /** The pool from the chapter, small enough to watch. */
  function makePool(size) {
    const frames = [];                  // the clock: the hand is at the front
    return {
      frames, hits: 0, misses: 0,
      ask(n, change) {
        let frame = frames.find((f) => f.n === n);
        const news = { hit: !!frame, spared: [], out: null };
        if (frame) { this.hits++; frame.recent = true; }
        else {
          this.misses++;
          while (frames.length >= size) {
            const f = frames.shift();
            if (f.recent) { f.recent = false; news.spared.push(f.n); frames.push(f); } else news.out = f;
          }
          frame = { n, recent: true, dirty: false };
          frames.push(frame);
        }
        if (change) frame.dirty = true;
        return news;
      },
    };
  }

  figures.clock = (body) => {
    let pool, places;
    const row = el("div", { class: "quad" }), say = readout(), score = el("span", { class: "tally" });
    let change = false;
    function ask(n) {
      const news = pool.ask(n, change);
      if (!news.hit) {
        const at = news.out ? places.indexOf(news.out.n) : places.indexOf(null);
        places[at] = n;
      }
      draw(n);
      const list = (all) => all.join(", ").replace(/, (\d+)$/, " and $1");
      say.say(news.hit ? `<span class="good">Page ${n} is here.</span> No trip to the disk. It gets a fresh mark.${change ? " It was changed, so it is dirty now." : ""}`
        : !news.out ? `Page ${n} comes from the disk and takes a free frame.${change ? " It was changed at once, so it is dirty." : ""}`
        : `${news.spared.length ? `The hand passed page${news.spared.length > 1 ? "s" : ""} ${list(news.spared)} and took ${news.spared.length > 1 ? "their marks" : "its mark"} away. ` : ""}<b>Page ${news.out.n} had no mark, so it leaves.</b> ${news.out.dirty ? '<span class="bad">It was dirty and is written to the disk first.</span>' : "The disk has the same bytes, so it can simply be dropped."}`);
    }
    function draw(now) {
      row.replaceChildren(...places.map((n) => {
        const f = pool.frames.find((x) => x.n === n);
        return el("div", { class: `box ${!f ? "mute" : n === now ? "on" : ""}` }, el("h4", {}, f ? `Page ${n}` : "empty frame"),
          el("small", {}, !f ? "\u00a0" : f.recent ? "used lately" : "no mark"), el("small", { class: f && f.dirty ? "warn" : "" }, !f ? "\u00a0" : f.dirty ? "dirty" : "clean"));
      }));
      score.textContent = `${pool.hits} hits, ${pool.misses} trips to the disk`;
    }
    function reset() { pool = makePool(4); places = [null, null, null, null]; [1, 2, 3].forEach((n) => { pool.ask(n); places[n - 1] = n; }); pool.hits = pool.misses = 0; draw(); say.say("Three pages are in memory. Ask for page 2 and then for some pages that are not here."); }
    body.append(controls(label("Page"), ...[1, 2, 3, 4, 5, 6, 7].map((n) => btn(String(n), () => ask(n))), el("span", { class: "gap" }), toggle("change it too", (on) => { change = on; })),
      row, say, controls(btn("Start again", reset), score));
    reset();
  };

  figures.hits = (body) => {
    const PAGES = 200;
    let seed = 7;
    const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    const evening = Array.from({ length: 4000 }, () => Math.floor(PAGES * random() ** 4));
    const report = Array.from({ length: 4000 }, (_, i) => i % PAGES);
    const run = (trace, size) => { const pool = makePool(size); trace.forEach((n) => pool.ask(n)); return pool.hits / trace.length; };
    const sizes = Array.from({ length: 21 }, (_, i) => Math.max(1, i * 10)), curves = [evening, report].map((t) => sizes.map((s) => run(t, s)));
    const bars = [0, 1].map(() => el("div", { class: "fillbar" }, el("i"), el("span")));
    const say = readout();
    function draw(i) {
      curves.forEach((c, k) => {
        bars[k].firstChild.style.width = `${c[i] * 100}%`;
        bars[k].lastChild.textContent = `${Math.round(c[i] * 100)}%`;
      });
      say.say(sizes[i] >= PAGES ? "Now every page fits. Only the first look at each page goes to the disk."
        : `With ${sizes[i]} of ${PAGES} pages in memory, the evening finds its page ${Math.round(curves[0][i] * 100)}% of the time. The report finds ${curves[1][i] < 0.01 ? "almost nothing. It always needs the page that has just left" : `${Math.round(curves[1][i] * 100)}%`}.`);
    }
    body.append(slider("Frames", 0, 20, 5, draw, (i) => String(sizes[i])), lane("Busy evening", bars[0]), lane("Big report", bars[1]), say,
      el("p", { class: "footnote" }, "Your browser simulates this with the pool from this chapter: 200 pages and 4000 requests. In the evening a few pages are far more popular than the rest. The report reads all pages from first to last, again and again."));
    draw(5);
  };

  /* ---------- chapter 4 ---------- */

  const sqlFigure = {
    pattern: /\s+|(\d+(?:\.\d+)?)|('(?:[^']|'')*')|([^\W\d]\w*)|(<=|>=|<>|!=|\|\||[-+*/%(),.;=<>])/y,
    strength: { or: 1, and: 2, "=": 5, "<>": 5, "!=": 5, "<": 5, "<=": 5, ">": 5, ">=": 5, "||": 7, "+": 8, "-": 8, "*": 9, "/": 9, "%": 9 },
    kinds: ["", "number", "text", "word", "symbol"],
    words: ["select", "from", "where", "and", "or", "not", "as"],
  };

  /** The tokens of a text, or a message about the first thing that is not one. */
  function cut(text) {
    const found = [], { pattern } = sqlFigure;
    pattern.lastIndex = 0;
    while (pattern.lastIndex < text.length) {
      const at = pattern.lastIndex, match = pattern.exec(text);
      if (!match) return { found, wrong: text.slice(at, at + 12) };
      const kind = [1, 2, 3, 4].find((k) => match[k] !== undefined);
      if (kind) found.push({ kind: sqlFigure.kinds[kind], value: kind === 3 ? match[0].toLowerCase() : match[0] });
    }
    return { found };
  }

  /** The parser of the chapter, for SELECT ... FROM ... WHERE only. */
  function parseSql(list) {
    let at = 0;
    const peek = () => (list[at] || {}).value, next = () => (list[at++] || {}).value;
    const fail = () => { throw new Error(at < list.length ? `syntax error at or near "${list[at].value}"` : "syntax error at end of input"); };
    const expect = (value) => (peek() === value ? next() : fail());
    function value() {
      const token = list[at] || fail();
      if (token.value === "(") { next(); const inner = expression(0); expect(")"); return inner; }
      if (token.value === "-" || token.value === "not") { next(); return { title: token.value, kids: [expression(token.value === "not" ? 3 : 10)] }; }
      if (token.kind === "symbol" || (token.kind === "word" && sqlFigure.words.includes(token.value))) fail();
      next();
      if (token.kind === "word" && peek() === "(") { next(); const kids = [expression(0)]; while (peek() === ",") { next(); kids.push(expression(0)); } expect(")"); return { title: `${token.value}( )`, kids }; }
      return { title: token.value, body: `<small>${token.kind === "word" ? "column" : token.kind}</small>`, css: "mute" };
    }
    function expression(level) {
      let left = value();
      while ((sqlFigure.strength[peek()] || 0) > level) { const word = next(); left = { title: word, kids: [left, expression(sqlFigure.strength[word])] }; }
      return left;
    }
    let tree;
    if (peek() === "select") {
      next();
      const items = [], item = () => (peek() === "*" ? (next(), { title: "*", body: "<small>all columns</small>", css: "mute" }) : expression(0));
      do { if (items.length) next(); items.push(item()); } while (peek() === ",");
      tree = { title: "SELECT", css: "on", kids: [{ title: "what", kids: items }] };
      if (peek() === "from") { next(); tree.kids.push({ title: "from", kids: [{ title: (list[at] || fail()).kind === "word" ? next() : fail(), body: "<small>table</small>", css: "mute" }] }); }
      if (peek() === "where") { next(); tree.kids.push({ title: "where", kids: [expression(0)] }); }
    } else tree = expression(0);
    if (peek() === ";") next();
    if (at < list.length) fail();
    return tree;
  }

  figures.parse = (body) => {
    const samples = ["1 + 2 * 3", "(1 + 2) * 3", "10 - 4 - 3", "SELECT buyer FROM orders WHERE price > 40 AND NOT paid", "SELECT buyer FROM WHERE"];
    const field = el("input", { class: "field", "aria-label": "SQL", maxlength: "80", spellcheck: "false", autocomplete: "off", oninput: draw });
    const toks = el("div", { class: "toks tight" }), tree = treeview(), say = readout();
    function draw() {
      const { found, wrong } = cut(field.value);
      toks.replaceChildren(...found.map((t) => el("div", { class: "tok" }, el("span", { class: "v" }, t.value), el("span", { class: "k" }, t.kind))));
      if (!found.length) toks.append(el("span", { class: "empty" }, "nothing yet"));
      try {
        if (wrong) throw new Error(`syntax error at or near "${wrong}"`);
        if (!found.length) { tree.show(); return say.say("Type something, or pick an example."); }
        const root = parseSql(found);
        tree.show(root);
        const steps = (n) => (n.kids || []).reduce((sum, k) => sum + steps(k), (n.kids || []).length && !["SELECT", "what", "from", "where"].includes(n.title) ? 1 : 0);
        const count = steps(root), total = calculate(root);
        say.say(`${found.length} tokens. ${count === 0 ? "Nothing to calculate here." : `${count} operator${count > 1 ? "s" : ""} to calculate, starting at the bottom.`} ${total === null ? "" : `The result is <b>${total}</b>.`}`);
      } catch (error) {
        tree.show();
        say.say(`<span class="bad">${esc(error.message)}</span> The tokens are fine on their own, but the parser finds no sentence in them.`);
      }
    }
    function calculate(n) {
      if (!n.kids) return /^\d/.test(n.title) ? +n.title : null;
      const v = n.kids.map(calculate);
      if (v.includes(null)) return null;
      const whole = (x) => (v.every(Number.isInteger) ? Math.trunc(x) : x);
      const f = { "+": () => v[0] + v[1], "-": () => (v.length > 1 ? v[0] - v[1] : -v[0]), "*": () => v[0] * v[1], "/": () => (v[1] ? whole(v[0] / v[1]) : null) }[n.title];
      return f ? f() : null;
    }
    body.append(field, controls(label("Try"), ...samples.map((s) => chip(s, () => { field.value = s; draw(); }))), el("div", { style: "height:18px" }), lane("Tokens", toks), tree.node, say);
    field.value = samples[0];
    draw();
  };

  figures.unknown = (body) => {
    const conditions = [["price > 40", (p) => (p === null ? null : p > 40)], ["NOT (price > 40)", (p) => (p === null ? null : !(p > 40))],
      ["price > 40 OR price <= 40", (p) => (p === null ? null : true)], ["price = NULL", () => null], ["price IS NULL", (p) => p === null]];
    const table = el("table", { class: "grid" }), say = readout();
    let price = 45;
    function draw() {
      table.replaceChildren(el("tr", {}, el("th", {}, "WHERE"), el("th", {}, "answer"), el("th", {}, "Cy's order")),
        ...conditions.map(([text, f]) => { const v = f(price); return el("tr", { class: v ? "on" : "" }, el("td", {}, text), el("td", {}, v === null ? "unknown" : String(v)), el("td", {}, v ? "found" : "left out")); }));
      say.say(price === null ? "The price is not known, so nobody can say whether it is above 40. <b>Four of the five conditions are unknown, and the order is left out.</b> Only IS NULL gives a clear answer."
        : `The price is ${price}. The first two conditions are opposites, and one of them finds the order. Only the comparison with NULL is unknown.`);
    }
    body.append(controls(label("Cy's price"), choice(["45", "30", "NULL"], (i) => { price = [45, 30, null][i]; draw(); })), table, say);
    draw();
  };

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

  /* ---------- chapter 6 ---------- */

  /** A small B+tree with room for `most` numbers in a page. */
  function smallTree(most = 4) {
    let root = { leaf: true, keys: [] };
    const child = (page, key) => page.keys.filter((k) => k <= key).length;
    function split(above, i) {
      const left = above.kids[i], middle = Math.ceil(left.keys.length / 2);
      let right, up;
      if (left.leaf) { right = { leaf: true, keys: left.keys.splice(middle) }; up = right.keys[0]; }
      else { right = { keys: left.keys.splice(middle), kids: left.kids.splice(middle) }; up = left.keys.pop(); }
      above.keys.splice(i, 0, up);
      above.kids.splice(i + 1, 0, right);
      right.fresh = true;
      return up;
    }
    return {
      get root() { return root; },
      depth() { let n = 1; for (let p = root; !p.leaf; p = p.kids[0]) n++; return n; },
      path(key) { const way = [root]; while (!way.at(-1).leaf) way.push(way.at(-1).kids[child(way.at(-1), key)]); return way; },
      add(key) {
        const news = { splits: 0, grew: false };
        const clean = (p) => { delete p.fresh; (p.kids || []).forEach(clean); };
        clean(root);
        const full = (p) => p.keys.length >= most;
        if (full(root)) { root = { keys: [], kids: [root] }; split(root, 0); news.grew = true; news.splits++; }
        let page = root;
        while (!page.leaf) {
          const i = child(page, key);
          if (full(page.kids[i])) { split(page, i); news.splits++; } else page = page.kids[i];
        }
        if (page.keys.includes(key)) return null;
        page.keys.push(key);
        page.keys.sort((a, b) => a - b);
        return news;
      },
    };
  }

  figures.grow = (body) => {
    const view = treeview(), say = readout();
    const order = [40, 12, 77, 25, 58, 91, 33, 5, 66, 19, 84, 47, 71, 29, 62, 8, 95, 53, 37, 16];
    let tree, at, last;
    function paint(way = [], key) {
      const node = (page) => ({
        title: page.keys.join("  ") || "empty", css: `${way.includes(page) ? "on" : ""} ${page.leaf ? "" : "mute"}`,
        body: `<small>${page === tree.root ? "root" : page.leaf ? "leaf" : "shows the way"}${page.fresh ? ", new" : ""}</small>`,
        kids: (page.kids || []).map(node),
      });
      view.show(node(tree.root));
    }
    const add = btn("Add a number", () => {
      const key = order[at++], news = tree.add(key);
      last = key;
      paint(tree.path(key));
      const levels = tree.depth();
      say.say(news.grew ? `${key} arrives, and the top page is full. It splits, and a new root appears above. <b>The tree has ${levels} levels now, for all leaves at once.</b>`
        : news.splits ? `The page for ${key} was full. It split into two, and the level above got one more entry.` : `${key} goes to its place in the leaf. There was room, so nothing else changes.`);
      add.disabled = at === order.length;
      find.disabled = false;
    }, "main");
    const find = btn("Search", () => {
      const seen = order.slice(0, at), key = seen[(seen.indexOf(last) + 3) % seen.length], way = tree.path(key);
      last = key;
      paint(way);
      say.say(`Where is ${key}? ${way.length} page${way.length > 1 ? "s" : ""} to read: ${way.map((p) => `[${p.keys.join(" ")}]`).join(", then ")}. A table scan would look at up to ${seen.length} rows.`);
    });
    function reset() { tree = smallTree(); at = 0; for (let i = 0; i < 6; i++) tree.add(order[at++]); last = order[0]; add.disabled = false; paint(); say.say("Each page has room for 4 numbers. A real page of 8 KB has room for hundreds. Add some and watch what happens to full pages."); }
    body.append(view.node, say, controls(add, find, btn("Start again", reset)));
    reset();
  };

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

  /* ---------- chapter 8 ---------- */

  const NS = "http://www.w3.org/2000/svg";
  /** One element of a drawing. */
  function draw2(tag, attrs, ...kids) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  }

  /**
   * A small chart with lines. `x` and `y` are [from, to]; every line is { name, css, points }.
   * Redrawn at the real width, so that text keeps its size on a phone.
   */
  function chart({ x, y, xLabel, yLabel, xTicks, yTicks, showX = String, showY = String, height = 260 }) {
    const svg = draw2("svg", { class: "chart", role: "img" }), node = el("div", { class: "chartbox" }, svg);
    let lines = [], mark = null;
    const text = (px, py, what, anchor = "middle", css = "tick") => draw2("text", { x: px, y: py, "text-anchor": anchor, class: css }, what);
    function draw() {
      const W = node.clientWidth, H = height, L = 58, R = 14, T = 26, B = 46;
      if (!W) return;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);
      const px = (v) => L + ((v - x[0]) / (x[1] - x[0])) * (W - L - R), py = (v) => H - B - ((v - y[0]) / (y[1] - y[0])) * (H - T - B);
      svg.replaceChildren(
        ...yTicks.map((v) => draw2("path", { class: "rule", d: `M${L} ${py(v)}H${W - R}` })),
        ...yTicks.map((v) => text(L - 8, py(v) + 4, showY(v), "end")), ...xTicks.map((v) => text(px(v), H - B + 18, showX(v))),
        text(L + (W - L - R) / 2, H - 6, xLabel), text(L - 8, 14, yLabel, "start"),
        ...lines.map((l) => draw2("path", { class: `line ${l.css || ""}`, d: `M${l.points.filter((p) => p[1] <= y[1] * 1.0001).map((p) => `${px(p[0])} ${py(p[1])}`).join("L")}` })),
        ...lines.flatMap((l) => (l.dots ? l.points.map((p) => draw2("circle", { class: `dot ${l.css || ""}`, cx: px(p[0]), cy: py(p[1]), r: 4 })) : [])),
        ...(mark === null ? [] : [draw2("path", { class: "mark", d: `M${px(mark)} ${T}V${H - B}` }),
          ...lines.map((l) => l.at && l.at(mark) <= y[1] && draw2("circle", { class: `dot ${l.css || ""}`, cx: px(mark), cy: py(l.at(mark)), r: 5 })).filter(Boolean)]));
    }
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(node);
    return { node, set(more, at = null) { lines = more; mark = at; draw(); } };
  }

  const legend = (...items) => el("div", { class: "legend" }, items.map(([text, css]) => el("span", {}, el("i", { class: css }), text)));

  figures.cross = (body) => {
    const ROWS = 20000, FETCH = 3, SEARCH = 20, say = readout(), n = (x) => Math.round(x).toLocaleString("en-US");
    const scan = () => ROWS, index = (p) => SEARCH + (p / 100) * ROWS * FETCH, all = Array.from({ length: 51 }, (_, i) => i * 2);
    const view = chart({ x: [0, 100], y: [0, 60000], xLabel: "matching rows", yLabel: "cost", xTicks: [0, 25, 50, 75, 100], yTicks: [0, 20000, 40000, 60000], showX: (v) => `${v}%`, showY: (v) => (v ? `${v / 1000}k` : "0") });
    function draw(p) {
      view.set([{ css: "grey", points: all.map((v) => [v, scan()]), at: scan }, { points: all.map((v) => [v, index(v)]), at: index }], p);
      const a = scan(), b = index(p), hits = (p / 100) * ROWS;
      say.say(`${n(hits)} of ${n(ROWS)} rows match. The table scan costs ${n(a)}, whatever the condition is. The index costs ${n(b)}. <b>${b < a ? "Use the index." : "Read the table."}</b>`);
    }
    body.append(slider("Rows that match", 0, 100, 5, draw, (v) => `${v}%`), legend(["Index scan", ""], ["Table scan", "grey"]), view.node, say);
    draw(5);
  };

  figures.histogram = (body) => {
    const bounds = [20, 24, 26, 28, 30, 32, 35, 39, 45, 58, 120], ROWS = 1000, say = readout();
    const row = el("div", { class: "histogram" }), names = el("div", { class: "histogram names" });
    function draw(limit) {
      let sum = 0;
      row.replaceChildren(...bounds.slice(1).map((high, i) => {
        const low = bounds[i], part = Math.max(0, Math.min(1, (limit - low) / (high - low)));
        sum += part;
        return el("div", { class: "bucket" }, el("i", { style: `width:${part * 100}%` }), el("span", {}, "100"));
      }));
      const share = sum / 10;
      const last = bounds.findIndex((b) => b > limit);
      say.say(limit <= 20 ? "No order is cheaper than 20 euros, so the guess is 0 rows." : limit >= 120 ? "All parts are below the limit. The guess is 1,000 rows."
        : `${last - 1} part${last === 2 ? " is" : "s are"} completely below ${limit} euros, and the limit cuts through the next one. <b>The guess is about ${Math.round(share * ROWS)} of ${ROWS.toLocaleString("en-US")} rows.</b> Nobody had to look at them.`);
    }
    names.append(...bounds.map((b) => el("span", {}, String(b))));
    body.append(slider("price <", 15, 125, 31, draw, (v) => `${v} euros`), row, names, say,
      el("p", { class: "footnote" }, "Every part holds 100 rows. Below 40 euros the parts are narrow, because most prices are there. This picture has 10 parts and the code has 50. The code also counts a part that is cut either completely or not at all."));
    draw(31);
  };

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

  /* Made by site/make_map.py. Do not edit. */
  const MAP = {"events":[["Rain Trio","Piano, double bass and brushes on the drums. Slow pieces that leave a lot of room between the notes.",-0.301,0.153],["Marta Vellin","A single piano in a dark room. Quiet pieces for the end of the week, best heard with closed eyes.",-0.354,-0.117],["The Copper Lanterns","Two guitars, a fiddle and songs about leaving home. Everybody sings along at the end.",-0.175,0.012],["Gravel Saints","Heavy guitars, double bass drums and a singer who growls. Bring something for your ears.",0.145,-0.052],["Quiet Harbour","Soft synthesizers and recordings of waves. People lie on mats and some of them fall asleep.",-0.134,-0.286],["Nine Volt Parade","Twenty songs in forty minutes. Fast, angry and very funny.",0.166,-0.039],["Orchestra of the Old Mill","A large orchestra plays two symphonies about the sea, with a break of twenty minutes.",-0.203,-0.048],["Paper Moons","Bright songs with clapping hands and choruses that stay in your head for days.",0.076,-0.052],["Ida Solheim Quartet","Saxophone and piano in long, calm lines. Music for a snowy evening.",-0.555,0.079],["The Night Bakers","A warm voice, an organ and four horns. Old love songs in a small club.",-0.238,-0.136],["Kilo Drift","Hard beats until six in the morning. The room is dark and the bass is deep.",0.087,0.023],["Tamsin Oakes","One voice and one guitar. Songs about rivers, birds and people who are missed.",0.034,0.034],["Choir of Saint Anne","Forty singers in a stone church, without any instruments. Music from the sixteenth century.",-0.387,-0.12],["Bright Teeth","A comedian talks about dentists, mothers and trains that never come.",0.312,-0.248],["The Lamp Lighters","Songs about animals for children from three to six, with a dancing bear.",0.119,0.131],["Fjordlight","Long tones from an organ and a guitar with a bow. It changes so slowly that you hardly notice.",-0.217,-0.205],["Red Clay Stompers","Harmonica, slide guitar and a foot that never stops. Dancing is hard to avoid.",0.238,0.229],["Salon Mirabel","French songs about rain, wine and lost letters, with an accordion.",-0.344,0.082],["Iron Orchard","Slow and extremely loud. The walls of the hall will shake.",0.169,-0.125],["Lena Brandt reads","The author reads from her new novel about three sisters who inherit a lighthouse.",0.137,-0.209],["Stars Above the Roof","An astronomer explains how stars are born and die. Afterwards we look through a telescope.",0.266,0.057],["Samba do Bairro","Fifteen drummers and a brass section. The street party moves into the hall.",0.121,0.437],["Cello After Dark","One cello, candles and music by Bach. The concert begins at ten in the evening.",-0.413,0.017],["The Tin Whistles","Quick dances with flutes and fiddles. Someone will teach you the steps.",-0.111,0.24],["Violet Static","Three guitars and a wall of sound, with a gentle voice somewhere behind it.",-0.213,-0.217],["Grandma's Radio","A big band plays hits from the thirties. Dress up and bring your dancing shoes.",0.019,0.271],["Kitchen Knives","A trio that breaks at least one string per song. Short, loud and cheerful.",-0.01,-0.059],["Moonmilk","Dreamy electronic music with whispered words and slow lights on the ceiling.",-0.147,-0.198],["Puppets in the Attic","A puppet show about a mouse who is afraid of the dark. For children from four.",0.062,-0.095],["Tomas Rey","Guitar, hands and a dancer whose shoes are an instrument of their own.",0.004,0.388],["The Long Way Down","Two climbers are stuck on a mountain for a night and tell each other the truth.",0.311,-0.113],["Sunday Strings","A string quartet at eleven in the morning. Coffee and cake are included.",-0.307,0.023],["Basement Tapes Club","Four young rappers and a DJ who still uses records. Clever words over dusty beats.",0.099,-0.094],["Hanna Lund","Improvised piano music, slow and clear as cold water. No two evenings are the same.",-0.439,0.015],["Brass Against the Wind","Twelve trumpets, trombones and tubas play marches, pop songs and a lullaby.",-0.09,0.05],["The Honest Thieves","Two clowns try to rob a bank and are too polite to do it.",0.286,-0.166],["Winter Garden","Harp and soft electronics among the plants of the old greenhouse. Blankets are provided.",-0.136,-0.049],["Ember and Ash","Big songs with big drums. The crowd knows every word.",0.335,-0.115],["Opera in Ninety Minutes","A famous love story with everything that is boring cut out. Two singers die beautifully.",-0.16,-0.162],["Little Bear's Orchestra","Children meet the violin, the flute and the drum, and may try them afterwards.",-0.191,0.103],["Night Swimmers","Two sisters sing about summer, cold lakes and first love.",-0.092,0.02],["Delta Mail","An old man, an old guitar and stories about trains and bad luck.",0.318,0.106],["The Clockwork Ballet","Twelve dancers move like the parts of a machine until one of them wants to be free.",0.047,0.416],["Poems and Tea","Five poets read quiet poems. There is ginger tea and nobody has to clap.",0.007,-0.316],["Subwoofer Church","Techno in an old church. The bass comes up through the floor.",0.103,-0.012],["Rosa Menta","Boleros and slow love songs from Havana, sung close to the microphone.",-0.316,0.041],["How Bridges Stand","An engineer shows why some bridges last for a thousand years and others fall.",0.171,0.106],["Holy Racket","Teenagers with borrowed amplifiers and a lot to say about school.",0.229,-0.079],["The Velvet Hour","Late night ballads for trumpet and piano. The lights are low and nobody talks.",-0.308,-0.096],["Gallows Hill","Black metal with painted faces, fire and very fast drums.",0.441,0.346],["Lullabies for Grown People","Eight voices sing lullabies from all over Europe. A soft end to a hard week.",-0.137,-0.252],["Dust Bowl Letters","Banjo and close harmonies. Songs that sound as if they were a hundred years old.",-0.215,-0.127],["The Silent Film Hour","A silent comedy from 1924 with a pianist who plays along live.",-0.225,-0.216],["Queen of the Quarry","A woman takes over a stone works in 1950 and nobody wants to take orders from her.",0.29,0.045],["Neon Tigers","Dancers, confetti and a stage full of lights. Loud, colourful and made for jumping.",0.168,0.181],["Bach for Breakfast","An organ concert at nine in the morning. Bread rolls are served in the garden.",-0.185,0.084],["The Slow Readers","Sleepy guitars and mumbled words. Perfect for people who dislike being shouted at.",0.184,-0.542],["Feet of Thunder","Thirty people stamp, clap and leap. You can feel the floor move.",0.282,0.251],["Vinyl Sermon","A choir, a preacher's voice and a rhythm section that makes standing still impossible.",-0.051,-0.312],["What the Whales Say","A biologist plays recordings of whales and explains what they might mean.",0.267,-0.341],["Midnight Tram","Clarinet, vibraphone and bass. Relaxed swing for the last drink of the day.",-0.118,0.065],["Three Chords and a Dog","The dog sleeps on the stage. The band does not let anyone else sleep.",0.132,-0.142],["Elsewhere Ensemble","New music for violin, percussion and kitchen tools. Curious ears are welcome.",-0.209,-0.054],["Saudade Street","A singer in a black shawl, two guitars and all the longing in the world.",-0.004,0.24],["The Great Balloon Race","A noisy play with flying paper balloons. Children help the pilot to win.",0.266,0.011],["Halogen","Fast drum and bass with a light show. Not for sensitive eyes.",0.238,-0.041],["Sofia Arnaud","Tender songs at the piano, between speaking and singing.",-0.464,-0.052],["Bones of the Giant","Five men with beards and long, slow, crushing songs about ice.",0.234,0.092],["An Evening of Bad Advice","The audience asks and two comedians answer. Please do nothing they say.",0.344,-0.373],["Harp and Hearth","Harp music by an open fire. Bring wool socks and somebody you like.",0.004,-0.057],["Bluebird Social","Learn to swing dance in an hour, then dance to a live band until midnight.",-0.125,0.306],["The Glass Mountain","A fairy tale opera with a mountain made of real ice on the stage.",0.066,0.11],["Concrete Flowers","Honest rap about growing up in tower blocks, with a live drummer.",0.389,0.183],["Hammock Music","You lie in a hammock while somebody plays bells and singing bowls. An hour of peace.",0.103,-0.227],["Letters to a Stranger","Two people write to each other for forty years and meet only once.",-0.01,-0.165],["Wild Geese","A women's choir sings songs about the north, the light and the way home.",-0.114,-0.089],["The Rust Belt Kings","Sweat, long hair and guitar solos. Exactly like 1975.",0.299,0.25],["Mambo Nº 9","A twelve piece band and a dance floor. Salsa lesson at eight, concert at nine.",-0.079,0.503],["Snow on the Strings","Chamber music by northern composers, gentle and a little sad.",-0.452,-0.165],["Machine Room","Industrial noise from machines that were built for this evening.",-0.004,0.041],["Seven Cups","Seven players and a lot of cups to hit, blow and shake. Wild free jazz.",0.344,0.151],["The Bread Song","We bake, sing and count to ten. For children from two and their tired parents.",-0.065,-0.287],["Ghosts of the Canal","An actor leads you along the water at night and tells horrible stories.",0.341,-0.179],["Harlow and Finch","Two voices so close that they sound like one. Mostly sad songs, softly sung.",-0.266,-0.292],["Sirens and Smoke","Dark rock with violins and a singer who hardly moves.",0.02,-0.016],["The Understudy","A play in which everything goes wrong, on purpose and perfectly timed.",0.218,0.008],["Lanterns on the River","A free concert outdoors. A wind orchestra plays while paper lights float past.",0.017,0.162],["Deep Field","Pictures from a space telescope and an hour of very slow music.",-0.164,0.051],["Kasbah Nights","Oud, violin and hand drums. Songs from Algiers and Oran with mint tea.",-0.144,0.214],["Rattlebag","Stories, riddles and murder ballads with a drum made of goatskin.",0.197,-0.19],["Double Espresso","Two saxophones chase each other at a speed that should not be allowed.",0.009,0.2],["Songs My Mother Hid","Forbidden songs from the cabarets of the twenties, sung with a wink.",-0.208,-0.189],["The Patient Gardener","An old gardener talks about roses, waiting and why he never used a clock.",0.189,-0.145],["Black Kettle","Fast, precise and furious. The band asks everyone to look after each other in the pit.",0.541,0.275],["Blue Hour Piano","Soft piano at sunset with a view of the river. A calm start to the evening.",-0.492,0.075],["Tiny Volcano","Experiments with smoke, bangs and foam for the entire family.",0.45,-0.023],["House of Mirrors","Six dancers and twelve mirrors. After a while you no longer know who is real.",0.064,0.254],["The Accordion Republic","Polkas, tangos and waltzes from nine countries on one instrument.",-0.403,0.434],["Hush","The quietest concert of the year. Shoes stay outside and phones stay off.",-0.081,-0.188],["Fast Car, Slow Heart","Electric pianos and songs about driving home alone at night.",-0.218,-0.01],["Requiem for a River","Choir and orchestra mourn a river that has dried up. Solemn and moving.",-0.157,0.043],["The Brothers Quill","Three brothers, three beards, one microphone. Cheerful songs about terrible things.",0.16,-0.241],["Turbine","Two turntables in a former power station. Doors open at midnight.",-0.088,0.13],["Women Who Measured the Sky","A historian tells the story of the women who calculated the paths of the stars by hand.",0.206,0.017],["Goodnight, Accordion","A bedtime concert in pyjamas. Teddy bears get in for free.",-0.201,-0.046],["Grand Slam","Eight poets have five minutes each. The audience decides who wins.",0.089,-0.026],["Ottoman Sofa","Slow instrumental pieces from Istanbul on clarinet, zither and hand drum.",-0.227,0.11],["The Last Lighthouse Keeper","One actor, one lamp, a storm. A quiet play about being alone.",0.139,-0.306],["Bubblegum Riot","Sweet melodies, rude words and a very pink stage.",0.183,-0.212],["Six Feet of Snow","Winter blues with a warm organ. The bar serves hot soup.",-0.012,0.006],["Mozart by Candlelight","A small orchestra in wigs plays serenades by the light of three hundred candles.",-0.229,-0.053],["Riot at the Library","Loud songs about quiet places. All proceeds go to the city library.",-0.137,-0.123],["Old Wood","A lute player presents music and instruments from the year 1600.",-0.3,0.147],["Lucky Cat","Cheerful melodies from old game consoles. It makes you want to jump over things.",0.193,0.104],["The Whispering Gallery","You wear headphones and follow voices through an empty museum.",-0.013,-0.407],["Marching Season","Free entry. The brass bands of the valley compete for a silver cup.",0.127,0.288],["Dr Bloom's Memory Show","A man remembers the names of the whole audience and forgets his own.",0.116,-0.151],["Low Tide","A guitar trio plays unhurried music with the windows open to the sea.",-0.049,0.052],["Thunder Road Revue","Three hours of rock and roll with a piano that gets climbed on.",0.089,0.284],["Voices of the Steppe","Throat singing and horse head fiddles. One singer makes two notes at once.",-0.165,-0.142],["Paint It Yourself","Paint a picture in two hours while a pianist plays. Wine included, talent not needed.",-0.081,0.133],["Breathe Out","Gentle yoga with live cello music. Suitable for beginners and stiff backs.",-0.193,-0.059],["The Drum Circle","Everybody gets a drum. After an hour, it even sounds good.",0.259,0.117],["Harvest Home","A barn, long tables, cider and dancing until the last guest falls over.",0.111,0.315],["The Invisible Orchestra","The orchestra plays in complete darkness. You hear it move around you.",-0.123,-0.107],["Cassette Summer","All the hits of the eighties, played by people who were there.",0.001,0.05],["Kings of Nothing","Two rappers argue in rhymes. The loser buys the drinks.",0.489,-0.04],["Under Ice","A documentary about divers in the Arctic, with live music on a grand piano.",-0.236,0.054],["Tango for Beginners","Come alone or as a couple. The band is patient and so is the teacher.",-0.089,0.16],["Shipwreck Choir","Sixty people sing sea shanties at the top of their lungs. You are the sixty first.",-0.028,-0.094],["Marble Rooms","A singer without words walks through a museum, and the echo does the rest.",-0.279,-0.159],["The Hammer and the Bell","Heavy metal with church bells and a choir of monks from the loudspeaker.",0.102,-0.21],["Sister Mercy Jones","A huge voice. When she sings quietly, the bar staff stop washing glasses.",0.097,-0.247],["Counting Sheep","A sheep cannot sleep and asks the children for help. Ends in a big yawn.",0.296,-0.345],["The Weather Machine","An inventor sells sunshine and gets into trouble with the farmers.",0.395,-0.031],["Glasshouse","Cool, precise electronic pop between palm trees.",-0.018,0.093],["Bourbon Street Parade","A street band from New Orleans style funerals to New Orleans style parties.",-0.065,0.447],["Schubert, Mostly","A baritone and a pianist walk through a winter of unhappy love.",-0.462,-0.042],["Loose Screws","Do it yourself. The band built its guitars from old furniture.",0.05,0.22],["A Short History of Noise","Why do some sounds hurt and others comfort us? A physicist demonstrates.",0.181,-0.39],["Juniper Lane","Songs for long walks. Mandolin, bass and two people who have been friends since school.",-0.245,0.135],["The Midnight Post","A pianist answers letters from the audience with music. Intimate and slow.",-0.376,-0.138],["Ballroom Ghosts","Waltzes and foxtrots in a ballroom with mirrors. Evening dress is encouraged.",-0.176,0.328],["Pocket Opera","Three singers, one piano, and a complete opera that fits into a pub.",-0.418,0.025],["Zebra Crossing","Breakdancers from four countries compete on a round stage.",0.079,0.489],["The Cinema of Small Things","Ten short films about ordinary objects. The director is there and likes questions.",-0.051,-0.113],["Stone and Feather","A heavy dancer and a light one. An hour without words about falling and catching.",0.239,0.106],["Dreams of the Night Nurse","A nurse reads from the diary of her night shifts. Funny and tender.",0.083,-0.118],["Rainforest","Sixteen loudspeakers and recordings from the jungle. You are surrounded by frogs.",0.122,-0.303],["Red Shoes, Blue Smoke","Three dancers and a singer from Seville. Proud, loud and full of fire.",0.103,0.289],["String Theory","A violinist and a physicist explain how strings make sound and perhaps the universe.",-0.123,-0.229],["Bonfire Hymns","Outdoors around a fire. Song sheets are handed out and nobody is judged.",0.204,-0.033],["Four Hands","Two pianists share one piano and try not to hit each other.",-0.267,0.153],["The Loudest Band in Ghent","We measured it. Free earplugs at the door.",-0.009,-0.097],["Wendy and the Wolves","Rough guitars and a clear voice that sings about forests.",0.233,-0.241],["Tea for Two Tubas","Two tubas, a teapot and jokes that only work in low notes.",0.016,-0.011],["Snail Mail","Gentle pop from a bedroom. The singer reads letters between the songs.",-0.195,-0.344],["Caravan of Drums","Drummers from Senegal, Japan and Brazil play together for the first time.",0.13,0.307],["The Museum of Lost Songs","A singer collects songs that nobody remembers and gives them one more evening.",-0.109,-0.12],["Night Train to Trieste","Six strangers, one compartment and a suitcase that ticks.",-0.01,0.14],["Slow Food, Slow Music","Five courses and a jazz trio. It takes four hours and nobody is in a hurry.",-0.109,0.068],["Kraken","Songs about sea monsters with a guitarist who plays under water. Almost.",0.171,0.048],["Hello, Little Owl","A small owl learns to fly at night. With shadows, songs and glowing eyes.",0.023,-0.14],["Gospel Brunch","A joyful gospel choir, pancakes and a lot of hand clapping on Sunday morning.",-0.022,-0.193],["The Art of Falling Asleep","A sleep researcher explains what helps and what does not. Yawning is allowed.",0.311,-0.394],["Silver Needle","Minimal music from old records. It ticks, clicks and calms you down.",-0.145,-0.053],["Harmonica Joe","He is eighty one years old and still starts every concert with a joke about his knee.",0.077,-0.032],["The Fifth Season","A modern ballet about a year that will not end. Danced in water.",-0.041,0.569],["Under the Chestnut Tree","Free open air serenades. Bring a blanket and something to eat.",0.077,0.175],["Two Left Feet","A dance teacher who cannot dance explains his method.",0.22,0.354],["The Oak and the Radio","A village in 1943 listens in secret. A tense play for three actors.",-0.09,-0.239],["Golden Hour","Smooth soul with a flute. For people who own too many cushions.",-0.078,-0.091],["Fishbone Alley","Trumpets, off beat guitars and everybody jumping at once.",0.215,0.196],["Northern Lights Trio","Piano, bass and drums play peaceful music about winter, space and silence.",-0.329,-0.003],["The Coal Mine Requiem","A miners' choir remembers the pit that closed forty years ago.",0.131,-0.217],["Robot Karaoke","You sing, a robot judges, and it is not polite.",0.033,-0.003],["Songs for Sleeping Trains","Quiet guitar loops in the hall of an old railway station after the last train.",-0.187,-0.01],["Carnival of the Crows","Masks, bagpipes and a procession through the old town at dusk.",0.024,0.185],["The Bookbinder's Daughter","A new opera about a girl who hides messages in the spines of books.",0.118,-0.25],["Fuzz Machine","Garage rock with a broken organ. It smells of cables and spilled beer.",0.333,-0.033],["Lemon Tree Serenade","Soft guitar and brushed drums from Rio. Like the last hour at the beach.",-0.015,0.365],["Read to Me","Actors read bedtime stories to adults. Pillows are available at the bar.",0.138,-0.361],["The Seven Bridges Run","A free concert that walks. The band crosses all bridges and you follow it.",-0.131,0.297],["Ink and Thunder","Metal songs based on old sailors' tattoos. The drummer explains each one.",0.285,0.281],["Violin in the Dark","A solo violin, slow movements only, in a crypt under the cathedral.",-0.308,0.03],["Pepper and Salt","A duo with ukulele and washboard. Silly, charming and out of tune.",0.102,-0.014],["Tides","Eight dancers move like water. Soothing to watch.",0.035,0.232],["The Late Shift","Calm beats and spoken words for people who work when others sleep.",0.081,-0.357],["Fireworks for Beginners","A chemist explains colours and bangs, first in the lab and then in the sky.",0.181,0.055],["After the Rain","Simple melodies on an old upright piano. The rain is on tape, unless it is real.",-0.206,0.049],["Tarantella","Fast dances from the south of Italy that were once a cure for spider bites.",0.06,0.433],["Cardboard Kingdom","Children build a city out of boxes, and then a giant comes.",0.307,0.023],["One Hundred Guitars","Exactly that, all at the same time.",0.018,0.183],["The Kindness of Pianos","A pianist talks about fear and plays pieces that have helped against it.",-0.187,-0.072],["Closing Time","The last concert before the club closes for good. Tears, whisky and slow tunes.",-0.223,0.041],["The Sleepy Moles","Moles dig, sing and get lost under a garden. Loud laughter is allowed.",0.155,-0.347],["Evening Prayer for Doubters","Slow songs in a small chapel. Nobody will ask what you believe.",0.031,-0.34],["Two Hundred Knots","A storm of guitars and drums. The singer stands at a ship's wheel.",0.12,0.344],["Chess and Clarinets","Play chess at small tables while two clarinets talk to each other. A gentle Sunday afternoon.",-0.262,0.098],["The Bakery Tapes","A baker raps about getting up at three. Fresh bread at the end.",0.046,0.081]],"queries":[{"text":"something calm for a Sunday evening","at":[-0.127,-0.188],"best":[[94,0.404],[98,0.412],[121,0.435],[151,0.448],[111,0.463]]},{"text":"dance all night","at":[-0.023,0.497],"best":[[70,0.213],[167,0.266],[142,0.327],[77,0.335],[42,0.392]]},{"text":"I cannot sleep","at":[0.262,-0.276],"best":[[164,0.369],[61,0.394],[187,0.455],[98,0.547],[133,0.569]]},{"text":"a sad love story","at":[0.142,-0.229],"best":[[38,0.495],[56,0.524],[83,0.524],[41,0.53],[158,0.549]]},{"text":"loud and angry music","at":[0.24,-0.175],"best":[[56,0.353],[5,0.373],[108,0.436],[111,0.444],[18,0.449]]},{"text":"not calm","at":[0.071,-0.217],"best":[[98,0.422],[187,0.425],[165,0.491],[121,0.55],[94,0.562]]}]};

  /* ---------- chapter 13 ---------- */

  const svgNode = (tag, attributes = {}, ...kids) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...kids);
    return node;
  };

  figures.map = (body) => {
    const all = [...MAP.events.map((e) => [e[2], e[3]]), ...MAP.queries.map((q) => q.at)];
    const low = [0, 1].map((k) => Math.min(...all.map((p) => p[k]))), high = [0, 1].map((k) => Math.max(...all.map((p) => p[k])));
    const board = svgNode("svg", { class: "map", role: "img" }), list = el("div"), say = readout();
    let size = [], now = 0, picked = null;
    const spot = (p) => [14 + (p[0] - low[0]) / (high[0] - low[0]) * (size[0] - 28), 14 + (p[1] - low[1]) / (high[1] - low[1]) * (size[1] - 28)];
    function draw() {
      const width = Math.round(board.parentNode?.clientWidth || 600), query = MAP.queries[now], near = query.best.map((b) => b[0]);
      size = [width, Math.round(Math.min(380, Math.max(260, width * 0.55)))];
      board.setAttribute("viewBox", `0 0 ${size.join(" ")}`);
      board.setAttribute("aria-label", `Map of 200 events. The search text is a blue square, and the five nearest events are blue dots. The table below lists them.`);
      const dots = MAP.events.map((e, i) => {
        const [x, y] = spot([e[2], e[3]]), place = near.indexOf(i);
        const dot = svgNode("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: place < 0 ? 4 : 6, class: `${place < 0 ? "" : "near"} ${i === picked ? "picked" : ""}` });
        dot.addEventListener("click", () => { picked = i; draw(); say.say(`<b>${e[0]}.</b> ${e[1]}`); });
        return dot;
      });
      const [qx, qy] = spot(query.at);
      board.replaceChildren(...dots.filter((d) => !d.classList.contains("near")), ...dots.filter((d) => d.classList.contains("near")),
        svgNode("rect", { x: (qx - 7).toFixed(1), y: (qy - 7).toFixed(1), width: 14, height: 14, class: "query" }));
      list.replaceChildren(grid(["", "nearest events", "distance"], query.best.map(([i, d], k) => [k + 1, MAP.events[i][0], d.toFixed(3)]), [0, 2]));
    }
    const ask = (i) => { now = i; picked = null; draw(); const first = MAP.events[MAP.queries[i].best[0][0]]; say.say(`The search text is the blue square. The nearest event is <b>${first[0]}:</b> ${first[1]}`); };
    const wrap = el("div", { class: "mapbox" }, board);
    body.append(controls(choice(MAP.queries.map((q) => `\u201c${q.text}\u201d`), ask)), wrap, list, say);
    ask(0);
    new ResizeObserver(() => requestAnimationFrame(draw)).observe(wrap);
  };

  figures.measure = (body) => {
    const board = svgNode("svg", { class: "map arrows", viewBox: "-150 -120 300 240", role: "img", "aria-label": "Two arrows that start at the same point" }), values = el("div"), say = readout();
    const a = [0.9, 0.45];
    let turn = 40, length = 1;
    const arrow = (v, css) => {
      const [x, y] = [v[0] * 72, -v[1] * 72], l = Math.hypot(x, y) || 1, ux = x / l, uy = y / l;
      return [svgNode("path", { class: css, d: `M0 0L${x.toFixed(1)} ${y.toFixed(1)}` }), svgNode("path", { class: css, d: `M${(x - 8 * ux - 5 * uy).toFixed(1)} ${(y - 8 * uy + 5 * ux).toFixed(1)}L${x.toFixed(1)} ${y.toFixed(1)}L${(x - 8 * ux + 5 * uy).toFixed(1)} ${(y - 8 * uy - 5 * ux).toFixed(1)}` })];
    };
    function draw() {
      const base = Math.atan2(a[1], a[0]), size = Math.hypot(...a) * length, angle = base + turn * Math.PI / 180, b = [Math.cos(angle) * size, Math.sin(angle) * size];
      const dot = a[0] * b[0] + a[1] * b[1], ruler = Math.hypot(a[0] - b[0], a[1] - b[1]), cos = 1 - dot / (Math.hypot(...a) * size);
      const line = svgNode("path", { class: "ruler", d: `M${a[0] * 72} ${-a[1] * 72}L${(b[0] * 72).toFixed(1)} ${(-b[1] * 72).toFixed(1)}` });
      board.replaceChildren(line, ...arrow(a, "first"), ...arrow(b, "second"));
      const show = (x) => (Math.abs(x) < 0.0005 ? 0 : x).toFixed(3);
      values.replaceChildren(grid(["sign", "what it measures", "value"], [["<->", "the dashed line", show(ruler)], ["<=>", "the angle only", show(cos)], ["<#>", "angle and lengths", show(-dot)]], [2]));
      say.say(turn === 0 && length !== 1 ? "Both arrows point the same way, and only the length differs. <b>For the cosine distance they are the same.</b>" : turn === 0 ? "Both arrows are the same." : turn === 180 ? "The arrows point in opposite directions. <b>The cosine distance has its largest value, 2.</b>" : "Change the length, and watch which values stay the same.");
    }
    body.append(el("div", { class: "pair" }, el("div", { class: "mapbox small" }, board), values), say,
      slider("Angle", 0, 18, turn / 10, (v) => { turn = v * 10; draw(); }, (v) => `${v * 10}\u00b0`),
      slider("Length", 5, 15, 10, (v) => { length = v / 10; draw(); }, (v) => (v / 10).toFixed(1)));
    draw();
  };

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

  /* Made by site/make_ranks.py. Do not edit. */
  const RANKS = {"names":["Rain Trio","Marta Vellin","The Copper Lanterns","Gravel Saints","Quiet Harbour","Nine Volt Parade","Orchestra of the Old Mill","Paper Moons","Ida Solheim Quartet","The Night Bakers","Kilo Drift","Tamsin Oakes","Choir of Saint Anne","Bright Teeth","The Lamp Lighters","Fjordlight","Red Clay Stompers","Salon Mirabel","Iron Orchard","Lena Brandt reads","Stars Above the Roof","Samba do Bairro","Cello After Dark","The Tin Whistles","Violet Static","Grandma's Radio","Kitchen Knives","Moonmilk","Puppets in the Attic","Tomas Rey","The Long Way Down","Sunday Strings","Basement Tapes Club","Hanna Lund","Brass Against the Wind","The Honest Thieves","Winter Garden","Ember and Ash","Opera in Ninety Minutes","Little Bear's Orchestra","Night Swimmers","Delta Mail","The Clockwork Ballet","Poems and Tea","Subwoofer Church","Rosa Menta","How Bridges Stand","Holy Racket","The Velvet Hour","Gallows Hill","Lullabies for Grown People","Dust Bowl Letters","The Silent Film Hour","Queen of the Quarry","Neon Tigers","Bach for Breakfast","The Slow Readers","Feet of Thunder","Vinyl Sermon","What the Whales Say","Midnight Tram","Three Chords and a Dog","Elsewhere Ensemble","Saudade Street","The Great Balloon Race","Halogen","Sofia Arnaud","Bones of the Giant","An Evening of Bad Advice","Harp and Hearth","Bluebird Social","The Glass Mountain","Concrete Flowers","Hammock Music","Letters to a Stranger","Wild Geese","The Rust Belt Kings","Mambo Nº 9","Snow on the Strings","Machine Room","Seven Cups","The Bread Song","Ghosts of the Canal","Harlow and Finch","Sirens and Smoke","The Understudy","Lanterns on the River","Deep Field","Kasbah Nights","Rattlebag","Double Espresso","Songs My Mother Hid","The Patient Gardener","Black Kettle","Blue Hour Piano","Tiny Volcano","House of Mirrors","The Accordion Republic","Hush","Fast Car, Slow Heart","Requiem for a River","The Brothers Quill","Turbine","Women Who Measured the Sky","Goodnight, Accordion","Grand Slam","Ottoman Sofa","The Last Lighthouse Keeper","Bubblegum Riot","Six Feet of Snow","Mozart by Candlelight","Riot at the Library","Old Wood","Lucky Cat","The Whispering Gallery","Marching Season","Dr Bloom's Memory Show","Low Tide","Thunder Road Revue","Voices of the Steppe","Paint It Yourself","Breathe Out","The Drum Circle","Harvest Home","The Invisible Orchestra","Cassette Summer","Kings of Nothing","Under Ice","Tango for Beginners","Shipwreck Choir","Marble Rooms","The Hammer and the Bell","Sister Mercy Jones","Counting Sheep","The Weather Machine","Glasshouse","Bourbon Street Parade","Schubert, Mostly","Loose Screws","A Short History of Noise","Juniper Lane","The Midnight Post","Ballroom Ghosts","Pocket Opera","Zebra Crossing","The Cinema of Small Things","Stone and Feather","Dreams of the Night Nurse","Rainforest","Red Shoes, Blue Smoke","String Theory","Bonfire Hymns","Four Hands","The Loudest Band in Ghent","Wendy and the Wolves","Tea for Two Tubas","Snail Mail","Caravan of Drums","The Museum of Lost Songs","Night Train to Trieste","Slow Food, Slow Music","Kraken","Hello, Little Owl","Gospel Brunch","The Art of Falling Asleep","Silver Needle","Harmonica Joe","The Fifth Season","Under the Chestnut Tree","Two Left Feet","The Oak and the Radio","Golden Hour","Fishbone Alley","Northern Lights Trio","The Coal Mine Requiem","Robot Karaoke","Songs for Sleeping Trains","Carnival of the Crows","The Bookbinder's Daughter","Fuzz Machine","Lemon Tree Serenade","Read to Me","The Seven Bridges Run","Ink and Thunder","Violin in the Dark","Pepper and Salt","Tides","The Late Shift","Fireworks for Beginners","After the Rain","Tarantella","Cardboard Kingdom","One Hundred Guitars","The Kindness of Pianos","Closing Time","The Sleepy Moles","Evening Prayer for Doubters","Two Hundred Knots","Chess and Clarinets","The Bakery Tapes"],"queries":[{"text":"a quiet evening with a saxophone","meaning":[60,8,94,83,52,173,33,4,48,141,62,9,22,84,98,90,119,121,156,160,73,58,91,99,189,75,114,34,111,15,143,187,184,24,176,137,78,165,26,12],"words":[8,142,94,1,107,196,79,158,111,43,4,176,68,22,89,24,52,127,47,65,84,161,71,72,171,109,117,141,179,185,14,91,118,6,15,64,162,131,38,166]},{"text":"rain trio","meaning":[123,86,40,134,20,46,80,2,17,182,49,16,189,41,177,11,64,160,194,188,136,57,161,63,176,186,54,132,107,158,117,3,146,78,172,71,151,26,47,109],"words":[0,189,17,117,173,26,160]},{"text":"loud guitars and drums","meaning":[3,173,122,176,18,79,89,49,111,62,84,131,149,16,197,37,26,56,148,157,4,9,114,24,75,51,34,0,2,183,58,32,65,119,99,54,73,153,139,76],"words":[3,197,18,54,149,49,172,26,195,37,88,173,154,157,192,111,180,24,56,63,138,2,0,185,146,84,41,11,34,69,150,43,48,80,100,4,39,81,131,188]}],"average":15.8,"count":{"the":117,"piano":13,"evening":8,"saxophone":1}};

  /* ---------- chapter 15 ---------- */

  figures.points = (body) => {
    const TEXTS = RANKS.names.length, words = Object.keys(RANKS.count), say = readout(), table = el("div");
    const rarity = (n) => Math.log(1 + (TEXTS - n + 0.5) / (n + 0.5)), part = (often, length) => often * 2.2 / (often + 1.2 * (0.25 + 0.75 * length / RANKS.average));
    const view = chart({ x: [0, 10], y: [0, 12], xLabel: "how often the word is in the text", yLabel: "points", xTicks: [0, 2, 4, 6, 8, 10], yTicks: [0, 4, 8, 12], showX: String, showY: String });
    let word = 1, often = 1, length = 20;
    function draw() {
      length = Math.max(length, often);
      size.set(length);
      const rare = rarity(RANKS.count[words[word]]), f = (n) => rare * part(n, length), all = Array.from({ length: 41 }, (_, i) => i / 4);
      view.set([{ points: all.map((n) => [n, f(n)]), at: f }], often);
      table.replaceChildren(grid(["rarity", "often and length", "points"], [[rare.toFixed(2), part(often, length).toFixed(2), f(often).toFixed(2)]], [0, 1, 2]));
      say.say(`\u201c${words[word]}\u201d is in ${RANKS.count[words[word]]} of ${TEXTS} texts. This text has ${length} words${often ? `, and ${often === 1 ? "one of them is" : `${often} of them are`} \u201c${words[word]}\u201d. <b>It gets ${f(often).toFixed(2)} points.</b>` : `, but not \u201c${words[word]}\u201d. <b>It gets no points.</b>`}`);
    }
    const size = slider("Length", 1, 100, length, (v) => { length = v; draw(); }, (v) => `${v} ${v === 1 ? "word" : "words"}`);
    body.append(controls(choice(words.map((w) => `\u201c${w}\u201d`), (i) => { word = i; draw(); }, 1)),
      slider("How often", 0, 10, often, (v) => { often = v; draw(); }, (v) => `${v} times`), size, view.node, table, say);
    draw();
  };

  figures.merge = (body) => {
    const SHOW = 8, lists = el("div", { class: "ranks" }), say = readout();
    let query = RANKS.queries[0], picked = null;
    const place = (list, i) => list.indexOf(i) + 1, part = (p) => (p ? 1 / (60 + p) : 0);
    function draw() {
      const total = new Map();
      for (const list of [query.meaning, query.words]) list.forEach((i, k) => total.set(i, (total.get(i) || 0) + part(k + 1)));
      const both = [...total.keys()].sort((a, b) => total.get(b) - total.get(a));
      picked ??= both[0];
      const column = (title, list) => el("div", {}, el("p", { class: "label" }, title), el("ol", {}, ...list.slice(0, SHOW).map((i) => {
        const button = btn(RANKS.names[i], () => { picked = i; draw(); });
        button.setAttribute("aria-pressed", i === picked);
        return el("li", {}, button);
      })));
      const old = [...lists.querySelectorAll("button")].indexOf(document.activeElement);
      lists.replaceChildren(column("By meaning", query.meaning), column("By words", query.words), column("Merged", both));
      if (old >= 0) lists.querySelectorAll("button")[old]?.focus();
      const a = place(query.meaning, picked), b = place(query.words, picked), show = (p, name) => (p ? `place ${p} by ${name}` : `not among the first 40 by ${name}`), sum = [a, b].filter(Boolean).map((p) => `1/${60 + p}`).join(" + ");
      say.say(`<b>${RANKS.names[picked]}:</b> ${show(a, "meaning")}, ${show(b, "words")}. ${sum} = ${total.get(picked).toFixed(4)}, which is <b>place ${place(both, picked)}</b> after the merge.`);
    }
    body.append(controls(choice(RANKS.queries.map((q) => `\u201c${q.text}\u201d`), (i) => { query = RANKS.queries[i]; picked = i === 1 ? RANKS.names.indexOf("Rain Trio") : null; draw(); })), lists, say);
    draw();
  };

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

  /* Measured. Made by site/make_runs.py. */
  const RUNS = {"times": [2.31, 2.7, 2.71, 2.72, 2.73, 2.84, 2.85, 2.88, 3.07, 3.18, 3.24, 3.26, 3.28, 3.29, 3.31, 3.32, 3.34, 3.39, 3.4, 3.41, 3.41, 3.45, 3.46, 3.48, 3.53, 3.53, 3.54, 3.54, 3.58, 3.61, 3.61, 3.63, 3.66, 3.68, 3.69, 3.69, 3.74, 3.75, 3.77, 3.78, 3.79, 3.82, 3.84, 3.85, 3.86, 3.89, 3.97, 4.02, 4.08, 4.1, 4.11, 4.2, 4.2, 4.31, 4.37, 4.39, 4.43, 4.53, 4.55, 4.68, 4.77, 4.97, 5.02, 6.05, 8.62, 19.76, 82.57, 82.84, 82.98, 83.86, 84.51, 84.65, 84.79, 84.86, 85.13, 85.14, 85.3, 85.43, 85.45, 86.49, 87.09, 87.39, 87.78, 88.23, 88.5, 88.65, 88.88, 88.92, 89.1, 89.2, 89.26, 89.45, 89.94, 90.26, 90.44, 90.62, 92.37, 93.44, 94.82, 120.24], "ours": [[10, 2.93, 0.721], [20, 4.07, 0.835], [40, 6.01, 0.932], [80, 9.09, 0.983], [160, 15.15, 0.997]], "real": [[10, 0.52, 0.795], [20, 0.66, 0.9], [40, 0.86, 0.959], [80, 1.08, 0.993], [160, 1.61, 0.999]]};

  /* ---------- the cover ---------- */

  figures.machine = (body) => {
    const part = (what, chapters) => `<small>${what}<br><b>chapter${/\D/.test(chapters) ? "s" : ""} ${chapters}</b></small>`;
    play(body, {
      names: ["Ask a question", "Save an order"],
      boxes: {
        c: { title: "psql", body: part("asks", "1") }, p: { title: "Parser", body: part("understands SQL", "4") },
        l: { title: "Planner", body: part("picks the best way", "8") }, r: { title: "Runner", body: part("does the work", "5, 7, 9, 11") },
        b: { title: "Buffer pool", body: part("pages in memory", "3") }, w: { title: "Log", body: part("every change, first", "10") },
        f: { title: "Files", body: part("tables and indexes", "2, 6, 14") },
      },
      wires: [["c", "p"], ["p", "l"], ["l", "r"], ["r", "b"], ["b", "w"], ["b", "f"]],
      wide: { columns: "repeat(4, 1fr)", areas: ["c p l r", ". . w b", ". . . f"], gap: "44px 72px" },
      narrow: { columns: "1fr 1fr", areas: ["c p", "r l", "b w", "f ."], gap: "44px 40px" },
      scripts: [[
        { say: "This is the database you will have at the end. Press Next to send a question through it." },
        { go: [["c", "p", "SELECT"]], on: ["p"], say: "The question arrives as text. The parser finds out what it means and turns it into a tree." },
        { go: [["p", "l", "tree"]], on: ["l"], say: "There are usually several ways to find the answer. The planner estimates what each would cost and picks one." },
        { go: [["l", "r", "plan"]], on: ["r"], say: "The runner carries out the plan and passes rows from one step to the next." },
        { go: [["r", "b", "page 7?"], ["b", "f", "read"], ["f", "b", "page 7"]], on: ["b"], say: "Rows live in pages of 8 KB. If a page is not in memory, the buffer pool gets it from the file." },
        { go: [["b", "r", "rows"]], set: { c: "<small>has its answer<br><b>chapter 1</b></small>" }, on: ["r", "c"], say: "The runner keeps the rows this user may see, and sends them back as a table." },
      ], [
        { say: "Now somebody buys a ticket. The order must survive even if the power fails a moment later." },
        { go: [["c", "p", "INSERT"], ["p", "l", "tree"], ["l", "r", "plan"]], on: ["r"], say: "The way in is the same: parser, planner, runner." },
        { go: [["r", "b", "new row"]], on: ["b"], say: "The new row goes into a page in memory. Nothing is on the disk yet." },
        { go: [["b", "w", "change"]], on: ["w"], say: "First the change goes into the log, and the log is forced onto the disk. Only then does the buyer hear \"sold\"." },
        { go: [["b", "f", "page"]], on: ["f"], say: "The page itself is written later, when there is time. If the power fails before that, the log has everything that is needed to repair it." },
      ]],
    });
  };

  /* Must stay last: draws every figure on the page. */
  start();
})();
