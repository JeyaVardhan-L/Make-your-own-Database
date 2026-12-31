/* Checks every step of every figure on a page. Not part of the website.
   Paste it into the browser's console, then run: await audit()
   It reports text or boxes that stick out, boxes that overlap, and lines that
   do not end at a box or that run through one. */
window.audit = async function () {
  const problems = new Set(), wait = (ms) => new Promise((done) => setTimeout(done, ms));
  let looked = 0;
  function look(fig, where) {
    looked++;
    const body = fig.querySelector(".fig-body"), frame = body.getBoundingClientRect(), note = (what) => problems.add(`#${fig.id} ${where}: ${what}`);
    if (document.documentElement.scrollWidth > document.documentElement.clientWidth) note("the page scrolls sideways");
    for (const node of body.querySelectorAll("*")) {
      if (node.closest("svg") || node.closest(".scroll") || node.tagName === "INPUT") continue;
      const r = node.getBoundingClientRect();
      if (r.width && (r.left < frame.left - 1 || r.right > frame.right + 1)) note(`<${node.className || node.tagName}> sticks out`);
      if (node.scrollWidth > node.clientWidth + 1 && node.clientWidth && getComputedStyle(node).display !== "inline") note(`<${node.className || node.tagName}> "${node.textContent.slice(0, 24)}" is cut off`);
    }
    for (const stage of body.querySelectorAll(".stage")) {
      const zero = stage.getBoundingClientRect();
      const boxes = [...stage.querySelectorAll(".box:not(.gone)")].map((b) => { const r = b.getBoundingClientRect(); return { name: b.querySelector("h4")?.textContent, l: r.left - zero.left, r: r.right - zero.left, t: r.top - zero.top, b: r.bottom - zero.top }; });
      boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => { if (a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 1 && b.t < a.b - 1) note(`${a.name} and ${b.name} overlap`); }));
      for (const path of stage.querySelectorAll(".wires path:not(.head)")) {
        const points = path.getAttribute("d").slice(1).split("L").map((p) => p.split(" ").map(Number));
        for (const [x, y] of [points[0], points.at(-1)]) {
          if (!boxes.some((b) => x >= b.l - 1.5 && x <= b.r + 1.5 && y >= b.t - 1.5 && y <= b.b + 1.5 && Math.min(Math.abs(x - b.l), Math.abs(x - b.r), Math.abs(y - b.t), Math.abs(y - b.b)) <= 1.5)) note(`a line ends in the air at ${x},${y}`);
        }
        const length = path.getTotalLength();
        for (let s = 3; s < length - 3; s += 4) {
          const p = path.getPointAtLength(s), hit = boxes.find((b) => p.x > b.l + 2 && p.x < b.r - 2 && p.y > b.t + 2 && p.y < b.b - 2);
          if (hit) { note(`a line runs through ${hit.name}`); break; }
        }
      }
    }
  }
  for (const fig of document.querySelectorAll(".fig")) {
    const button = (text) => [...fig.querySelectorAll("button")].find((b) => b.textContent === text);
    const walk = async (where) => {
      await wait(60);
      look(fig, where);
      for (let i = 2; i < 40 && button("Next"); i++) {
        button("Next").click();
        do await wait(80); while (fig.querySelector(".fly"));
        await wait(80);
        look(fig, `${where}, step ${i}`);
      }
    };
    const groups = [...fig.querySelectorAll(".group")];
    if (!groups.length) await walk("start");
    for (const group of groups) for (const choice of group.querySelectorAll("button")) { choice.click(); await walk(choice.textContent); }
    for (const chip of fig.querySelectorAll(".chip")) { chip.click(); await wait(40); look(fig, `chip ${chip.textContent}`); }
    const other = [...fig.querySelectorAll(".btn")].filter((b) => !b.closest(".group") && !["Next", "Back", "Start again", "Play"].includes(b.textContent));
    for (let i = 0; i < 16 && other.length && !button("Next"); i++) for (const b of other) if (!b.disabled) { b.click(); do await wait(60); while (fig.querySelector(".fly")); look(fig, `${b.textContent}, round ${i + 1}`); }
    for (const slider of fig.querySelectorAll("input[type=range]")) for (let v = +slider.min; v <= +slider.max; v += Math.max(1, Math.round((slider.max - slider.min) / 40))) { slider.value = v; slider.dispatchEvent(new Event("input")); look(fig, `slider ${v}`); }
  }
  return { width: innerWidth, looked, problems: [...problems] };
};
