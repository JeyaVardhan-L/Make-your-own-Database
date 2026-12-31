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
