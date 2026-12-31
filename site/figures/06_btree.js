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
