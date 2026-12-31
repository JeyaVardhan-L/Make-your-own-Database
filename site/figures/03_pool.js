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
