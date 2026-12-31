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
