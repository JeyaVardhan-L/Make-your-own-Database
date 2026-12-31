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
