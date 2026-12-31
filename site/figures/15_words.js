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
