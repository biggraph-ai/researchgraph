"use strict";
// The author's editing page. Text from papers and agents is only ever set as text,
// never as markup. Nothing is saved until the author presses a button.

const $ = (id) => document.getElementById(id);
const ONLY = document.body.dataset.paper; // Set when the link opens a single paper.
const main = $("main");
const drafts = new Map(); // paragraph -> {text, base, suggestion}
const nodes = new Map(); // key -> {sign, node}
let doc = null;
let open = null; // The paragraph being edited.
let busy = false;
let shownJoin = -1;

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el && key !== "list") el[key] = value;
    else if (value !== false && value != null) el.setAttribute(key, value);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}
const button = (text, onclick, cls = "") =>
  h("button", { type: "button", className: cls, onclick }, text);
const say = (text) => ($("state").textContent = text);
function warn(text) {
  $("alert").textContent = text || "";
  $("alert").hidden = !text;
}
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const when = (iso) =>
  new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

async function send(name, body, headers) {
  let reply, data;
  try {
    reply = await fetch(`${location.pathname}/${name}`, { method: "POST", body, headers });
    data = await reply.json();
  } catch {
    throw Error("The service did not answer. Your text is still here. Try again.");
  }
  if (!reply.ok) throw Error(data.error || "Something went wrong");
  return data;
}
const call = (name, args = {}) =>
  send(name, JSON.stringify(args), { "Content-Type": "application/json" });
const onPaper = (name, args = {}) => call(name, { paper: doc.paper, ...args });

// Run one action at a time, and show its problem instead of losing it.
async function act(label, work) {
  if (busy) return;
  busy = true;
  warn("");
  say(label);
  try {
    say((await work()) || "");
  } catch (error) {
    say("");
    warn(error.message);
    // The page is behind an open dialog, so repeat the problem inside it.
    if ($("dialog").open) $("dialog").prepend(h("p", { role: "alert" }, error.message));
  } finally {
    busy = false;
  }
}

// Papers and upload

async function home() {
  doc = open = null;
  drafts.clear();
  nodes.clear();
  $("title").textContent = "Your papers";
  $("versions").hidden = $("export").hidden = true;
  const { papers } = await call("paper_list");
  const name = h("input", { id: "name", maxLength: 200, placeholder: "Title" });
  main.replaceChildren(
    h(
      "div",
      { className: "narrow" },
      h("h2", {}, papers.length ? "Open a paper" : "Add your first paper"),
      papers.length > 0 &&
        h(
          "ul",
          { className: "papers" },
          papers.map((p) => {
            const remove = button("Delete", () => {
              if (remove.dataset.sure)
                return act("Deleting…", async () => {
                  await call("paper_delete", { paper: p.paper });
                  await home();
                  return "Deleted";
                });
              remove.dataset.sure = "1";
              remove.textContent = "Delete for good?";
            });
            return h(
              "li",
              {},
              h(
                "div",
                {},
                button(p.title, () => act("Opening…", () => load(p.paper)), "link"),
                h(
                  "div",
                  { className: "quiet" },
                  p.format ? plural(p.revision, "saved change") : "Waiting for its file",
                ),
              ),
              remove,
            );
          }),
        ),
      h(
        "form",
        {
          className: "row",
          onsubmit: (e) => {
            e.preventDefault();
            act("Creating…", async () =>
              load((await call("paper_create", { title: name.value })).paper),
            );
          },
        },
        h("label", { htmlFor: "name" }, "New paper"),
        name,
        h("button", { className: "primary" }, "Create"),
      ),
    ),
  );
}

function uploadView() {
  const file = h("input", { type: "file", id: "file", accept: ".pdf,.docx,.tex,.md,.txt" });
  main.replaceChildren(
    h(
      "form",
      {
        className: "narrow",
        onsubmit: (e) => {
          e.preventDefault();
          act("Reading your paper…", async () => {
            const chosen = file.files[0];
            if (!chosen) throw Error("Choose a file first");
            await send("upload", chosen, {
              "X-Filename": encodeURIComponent(chosen.name),
              "X-Paper": doc.paper,
            });
            return load(doc.paper);
          });
        },
      },
      h("h2", {}, "Upload your paper"),
      h("p", {}, h("label", { htmlFor: "file" }, "PDF, Word, LaTeX, Markdown or text file, up to 20 MB")),
      h("p", {}, file),
      h(
        "p",
        { className: "quiet" },
        "A Word or LaTeX file keeps its layout when you export. A PDF is rebuilt from its text, without figures.",
      ),
      h("button", { className: "primary" }, "Upload"),
    ),
  );
}

async function load(paper) {
  const next = await call("paper_document", { paper });
  const first = !doc || doc.paper !== paper || !doc.format;
  next.flags = first ? new Map() : doc.flags;
  doc = next;
  $("title").textContent = doc.title;
  document.title = `${doc.title} · KGEC`;
  $("home").disabled = Boolean(ONLY);
  $("versions").hidden = $("export").hidden = !doc.format;
  if (!doc.format) return void uploadView();
  if (first) {
    nodes.clear();
    shownJoin = -1;
    main.replaceChildren(
      h(
        "div",
        { className: "layout" },
        h("nav", { className: "sections", id: "sections", "aria-label": "Sections" }),
        h("div", {}, h("div", { id: "banner" }), h("div", { id: "blocks" })),
      ),
    );
  }
  render();
  flag(next);
}

// Mark wording that came from accepted suggestions, for the author to rewrite.
function flag(from) {
  from.flagged = from.revision ? onPaper("ai_wording") : Promise.resolve({ paragraphs: [] });
  from.flagged.then(
    (found) => {
      if (doc !== from) return;
      doc.flags = new Map(found.paragraphs.map((p) => [p.paragraph, p.sentences.length]));
      render();
    },
    () => {}, // The paragraph's own panel shows the problem.
  );
}

async function flags(id, box) {
  try {
    const { paragraphs, cannot_see } = await doc.flagged;
    const found = paragraphs.find((p) => p.paragraph === id);
    if (!found) return;
    box.append(
      h("h3", {}, "Came from an AI suggestion"),
      h("p", {}, "Put these sentences in your own words."),
      h(
        "ul",
        { className: "feedback" },
        found.sentences.map((s) =>
          h("li", {}, s.kind === "ai" ? "" : h("span", { className: "kind" }, "Partly: "), s.text),
        ),
      ),
      h("p", { className: "quiet" }, `KGEC cannot see: ${cannot_see}`),
    );
  } catch (error) {
    box.append(h("p", {}, error.message));
  }
}

// The paper in reading order

const find = (id) => doc.paragraphs.find((p) => p.paragraph === id);
const pendingFor = (id) => doc.pending_suggestions.find((s) => s.paragraph === id);
const changed = (p) => drafts.has(p.paragraph) && drafts.get(p.paragraph).text !== p.text;
const depth = (p) => (/^(?:\d+|[A-Z])\.\d/.test(p.text) ? " deep" : "");
const heading = (p) =>
  p.text
    .split("\n")[0]
    .replace(/^\\\w+\*?\s*(?:\[[^\]]*\])?\{(.*)\}$/, "$1")
    .replace(/^#+\s*/, "");

function render() {
  const items = [];
  let skipped = [];
  const flush = () => {
    if (!skipped.length) return;
    const group = skipped;
    skipped = [];
    const sign = JSON.stringify(group.map((p) => p.paragraph));
    items.push({ key: `skip ${group[0].paragraph}`, sign, make: () => skip(group) });
  };
  for (const p of doc.paragraphs) {
    if (p.kind === "page mark") continue;
    if (!p.editable && p.kind !== "section") {
      skipped.push(p);
      continue;
    }
    flush();
    const id = p.paragraph;
    const s = pendingFor(id);
    const isOpen = id === open;
    const sign = JSON.stringify([p, s && s.suggestion, isOpen, !isOpen && [changed(p), doc.flags.get(id)]]);
    items.push({ key: id, sign, make: () => (isOpen ? editor(p, s) : reading(p, s)) });
  }
  flush();
  // Replace only what changed, so that typing, focus and scrolling are left alone.
  const box = $("blocks");
  const keys = new Set(items.map((i) => i.key));
  for (const [key, old] of nodes)
    if (!keys.has(key)) {
      old.node.remove();
      nodes.delete(key);
    }
  let at = box.firstChild;
  for (const { key, sign, make } of items) {
    let entry = nodes.get(key);
    if (!entry || entry.sign !== sign) {
      const node = make();
      if (entry) {
        if (at === entry.node) at = node;
        entry.node.replaceWith(node);
      }
      entry = { sign, node };
      nodes.set(key, entry);
    }
    if (entry.node === at) at = at.nextSibling;
    else box.insertBefore(entry.node, at);
  }
  $("sections").replaceChildren(
    ...doc.paragraphs
      .filter((p) => p.kind === "section")
      .map((p) => h("a", { href: `#${p.paragraph}`, className: depth(p) }, heading(p))),
  );
  banner();
}

function skip(group) {
  const body = group.map((p) => h("p", {}, p.text));
  const kinds = new Set(group.map((p) => p.kind));
  const name = kinds.size === 1 && !kinds.has("protected") ? [...kinds][0].replace("_", " ") : "";
  return h(
    "details",
    { className: "skipped", open: group.length === 1 && group[0].text.length < 300 },
    h("summary", {}, name ? `Not edited here: ${name}` : "Not edited here: table, figure, equation or reference text"),
    body,
  );
}

function banner() {
  const joined = doc.paragraphs.filter((p) => p.joined.length);
  const waiting = doc.pending_suggestions;
  const jump = (id) => $(id).scrollIntoView({ block: "center" });
  $("banner").replaceChildren(
    ...[
      joined.length > 0 &&
        h(
          "div",
          { className: "banner" },
          h(
            "span",
            {},
            `KGEC joined ${plural(joined.length, "paragraph")} that ran across a page or column. Please check ${joined.length === 1 ? "it" : "them"}.`,
          ),
          button(
            "Show the next one",
            () => {
              shownJoin = (shownJoin + 1) % joined.length;
              jump(joined[shownJoin].paragraph);
            },
            "link",
          ),
        ),
      waiting.length > 0 &&
        h(
          "div",
          { className: "banner" },
          h("span", {}, `${plural(waiting.length, "suggestion")} to review.`),
          button("Open the first one", () => start(waiting[0].paragraph), "link"),
        ),
    ].filter(Boolean),
  );
}

const pages = (p) => {
  const all = [...new Set([p.page, ...p.joined.map((j) => j.page)])];
  return all.length > 1 ? `Joined from pages ${all.join(" and ")}` : `Joined from two columns on page ${all[0]}`;
};

function reading(p, suggestion) {
  const kind = p.kind === "section" ? `section${depth(p)}` : "prose";
  return h(
    "div",
    { className: `block ${kind} ${p.editable ? "editable" : ""}`, id: p.paragraph },
    h(
      "p",
      {
        className: "text",
        ...(p.kind === "section" ? { role: "heading", "aria-level": depth(p) ? 3 : 2 } : {}),
        // Selecting text to copy it should not open the editor.
        onclick: () => p.editable && !String(getSelection()) && start(p.paragraph),
      },
      p.text,
    ),
    h(
      "div",
      { className: "aside" },
      p.editable &&
        h("button", { type: "button", className: "edit", onclick: () => start(p.paragraph), "aria-label": `Edit: ${p.text.slice(0, 60)}` }, "Edit"),
      changed(p) && h("span", { className: "tag warn" }, "Not saved"),
      suggestion && h("span", { className: "tag" }, "Suggestion to review"),
      p.revision > 0 && h("span", {}, "Changed"),
      doc.flags.has(p.paragraph) && h("span", { className: "tag warn" }, "AI wording"),
      p.joined.length > 0 && h("span", {}, pages(p)),
    ),
  );
}

// Editing one paragraph

function start(id) {
  if (busy || !find(id)) return;
  leave();
  open = id;
  const p = find(id);
  if (!drafts.has(id)) drafts.set(id, { text: p.text, base: p.revision });
  render();
  const node = $(id);
  const area = node.querySelector("textarea");
  area.focus({ preventScroll: true });
  const box = node.getBoundingClientRect();
  if (box.top < 70 || box.bottom > innerHeight) node.scrollIntoView({ block: "start" });
}

function leave() {
  const p = open && find(open);
  if (open && (!p || !changed(p))) drafts.delete(open);
  open = null;
}

function close() {
  const last = open;
  leave();
  render();
  $(last)?.querySelector(".edit")?.focus({ preventScroll: true });
}

async function refresh() {
  await load(doc.paper);
}

function editor(p, suggestion) {
  const id = p.paragraph;
  const draft = drafts.get(id);
  const feedback = h("section", { "aria-live": "polite" });
  const area = h("textarea", { value: draft.text, maxLength: 20000, "aria-label": "Paragraph text" });
  const saveButton = button("Save", () => save(id), "primary");
  const grow = () => {
    area.style.height = "auto";
    area.style.height = `${area.scrollHeight + 4}px`;
  };
  let timer;
  let asked = 0;
  async function check() {
    const mine = ++asked;
    const text = draft.text;
    const dirty = text.trim() !== p.text;
    try {
      const { feedback: items } = await onPaper("paragraph_check", {
        paragraph: id,
        ...(dirty && text.trim() ? { text } : {}),
      });
      if (mine === asked) feedback.replaceChildren(...findings(items, dirty));
    } catch (error) {
      if (mine === asked)
        feedback.replaceChildren(h("h3", {}, "Feedback"), h("p", {}, error.message));
    }
  }
  area.addEventListener("input", () => {
    draft.text = area.value;
    saveButton.disabled = !changed(p);
    grow();
    clearTimeout(timer);
    timer = setTimeout(check, 500);
  });
  area.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      if (changed(p)) save(id);
    }
  });
  saveButton.disabled = !changed(p);
  const pdf = doc.format === "pdf" && p.kind === "prose";
  const extra = h("div");
  const past = h("section");
  history(p, past);
  const wording = h("section");
  flags(id, wording);
  check();
  requestAnimationFrame(grow);
  const moved = draft.base !== p.revision;
  return h(
    "div",
    { className: "block open", id },
    h(
      "div",
      {},
      moved && conflict(p, draft),
      area,
      h(
        "div",
        { className: "row end" },
        saveButton,
        button("Cancel", () => {
          drafts.delete(id);
          close();
        }),
        pdf && button("Split at cursor", () => split(p, draft, area.selectionStart)),
        pdf && button("Join with a later paragraph", () => extra.replaceChildren(joiner(p, draft))),
        button("Pin", () => extra.replaceChildren(pinForm(id))),
      ),
      p.joined.length > 0 && undoJoin(p, draft),
      extra,
    ),
    h(
      "div",
      { className: "panel" },
      suggestion && suggested(p, suggestion.suggestion, draft, area),
      feedback,
      wording,
      past,
    ),
  );
}

function conflict(p, draft) {
  return h(
    "div",
    { className: "banner" },
    h("span", {}, "This paragraph was changed somewhere else while you were editing. The saved text is now:"),
    h("p", { className: "text" }, p.text),
    button("Use the saved text", () => {
      drafts.set(p.paragraph, { text: p.text, base: p.revision });
      redraw(p.paragraph);
    }),
    button("Keep my text", () => {
      draft.base = p.revision;
      redraw(p.paragraph);
    }),
  );
}

function redraw(id) {
  const entry = nodes.get(id);
  if (entry) entry.sign = "";
  render();
  $(id)?.querySelector("textarea")?.focus({ preventScroll: true });
}

const LABEL = { warning: "Check", note: "Note", language: "Writing language" };
function few(words) {
  const all = [...new Set(words)];
  return (all.slice(0, 8).join(", ") || "none") + (all.length > 8 ? ` and ${all.length - 8} more` : "");
}
function findings(items, dirty) {
  const title = dirty ? "Feedback on your edit" : "Feedback since upload";
  if (!items.length)
    return [h("h3", {}, title), h("p", { className: "quiet" }, dirty ? "No questions about this edit." : "No open questions.")];
  return [
    h("h3", {}, title),
    h(
      "ul",
      { className: "feedback" },
      items.map((f) =>
        h(
          "li",
          {},
          h("span", { className: `kind ${f.severity}` }, `${LABEL[f.severity] || "Note"}: `),
          f.message,
          f.at
            ? h("div", { className: "quiet" }, `In the text: ${f.before[0]}`)
            : (f.before.length > 0 || f.after.length > 0) &&
                h(
                  "div",
                  { className: "quiet" },
                  `Before: ${few(f.before)}. After: ${few(f.after)}.`,
                ),
        ),
      ),
    ),
    h("p", { className: "quiet" }, "Feedback never blocks a save."),
  ];
}

const save = (id) =>
  act("Saving…", async () => {
    const draft = drafts.get(id);
    if (draft.suggestion)
      await call("suggestion_decide", { suggestion: draft.suggestion, accept: true, text: draft.text });
    else
      await onPaper("paragraph_save", {
        paragraph: id,
        text: draft.text,
        expected_revision: draft.base,
      });
    drafts.delete(id);
    if (open === id) open = null;
    await refresh();
    return "Saved";
  });

function suggested(p, key, draft, area) {
  const box = h("section", {}, h("h3", {}, "Suggested text"));
  call("suggestion_get", { suggestion: key }).then(
    (item) => {
      const decide = (accept) =>
        act(accept ? "Saving…" : "Declining…", async () => {
          if (accept && changed(p)) throw Error("Save or cancel your own changes first");
          await call("suggestion_decide", { suggestion: key, accept });
          drafts.delete(p.paragraph);
          open = null;
          await refresh();
          return accept ? "Saved" : "Suggestion declined";
        });
      box.append(
        ...[
          item.note && h("p", {}, item.note),
          diff(item.current, item.text),
          item.stale
            ? h("p", {}, "The paragraph changed after this suggestion was made. Ask for a new one.")
            : findings(item.feedback, true).slice(1, -1),
          h(
            "div",
            { className: "row" },
            !item.stale && button("Accept", () => decide(true), "primary"),
            !item.stale &&
              button("Edit it first", () => {
                if (changed(p)) return warn("Save or cancel your own changes first.");
                draft.suggestion = key;
                area.value = item.text;
                area.dispatchEvent(new Event("input"));
                area.focus();
              }),
            button("Decline", () => decide(false)),
          ),
        ]
          .flat()
          .filter(Boolean),
      );
    },
    (error) => box.append(h("p", {}, error.message)),
  );
  return box;
}

const ORIGIN = (origin) =>
  origin === "author"
    ? "You edited it"
    : origin.startsWith("joined")
      ? "You joined two paragraphs"
      : origin.startsWith("split")
        ? "You split a paragraph"
        : origin.startsWith("restored")
          ? origin[0].toUpperCase() + origin.slice(1)
          : origin.includes("edited")
            ? "Suggestion, edited by you"
            : "Suggestion you accepted";

async function history(p, box) {
  if (!p.revision) return;
  try {
    const row = await onPaper("paragraph_get", { paragraph: p.paragraph });
    const versions = row.history.slice(1).map((r) => [ORIGIN(r.origin), when(r.created), r.text, r.revision]);
    if (!p.paragraph.includes("+")) versions.push(["Original upload", "", null, 0]);
    box.append(
      h("h3", {}, "Earlier versions"),
      h("p", { className: "quiet" }, `Current: ${ORIGIN(row.history[0].origin).toLowerCase()}, ${when(row.history[0].created)}`),
      h(
        "ul",
        { className: "history" },
        versions.map(([name, date, text, revision]) =>
          h(
            "li",
            {},
            h(
              "details",
              {},
              h("summary", {}, date ? `${name}, ${date}` : name),
              text === null ? h("p", { className: "quiet" }, "The text from your file.") : diff(row.text, text),
              button("Bring this back", () => restore({ revision, paragraph: p.paragraph })),
            ),
          ),
        ),
      ),
    );
  } catch (error) {
    box.append(h("p", {}, error.message));
  }
}

function restore(args) {
  return act("Restoring…", async () => {
    if ([...drafts.keys()].some((id) => find(id) && changed(find(id))))
      throw Error("Save or cancel your unsaved changes first");
    const done = await onPaper("version_restore", args);
    open = null;
    drafts.clear();
    $("dialog").close();
    await refresh();
    return done.paragraphs.length ? "Restored. Later edits stay in the history." : "Already the same";
  });
}

// Joining and splitting, for papers from a PDF

function clean(p, draft) {
  if (!changed(p)) return true;
  warn("Save or cancel your changes before you join or split this paragraph.");
  return false;
}

function split(p, draft, at) {
  if (!clean(p, draft)) return;
  cut(p, p.text.slice(0, at), p.text.slice(at));
}

function cut(p, first, second) {
  if (!first.trim() || !second.trim())
    return warn("Put the cursor where the new paragraph should start.");
  act("Splitting…", async () => {
    await onPaper("paragraph_split", {
      paragraph: p.paragraph,
      first,
      second,
      expected_revision: p.revision,
    });
    drafts.delete(p.paragraph);
    open = null;
    await refresh();
    return "Split into two paragraphs";
  });
}

function undoJoin(p, draft) {
  const letters = Array.from(p.text); // Positions count characters, not UTF-16 units.
  return h(
    "div",
    { className: "row end quiet" },
    `${pages(p)}.`,
    p.joined.map((j) => {
      const first = letters.slice(0, j.at).join("");
      const second = letters.slice(j.at).join("");
      return button(
        `Split before “${second.trim().split(/\s+/).slice(0, 4).join(" ")}…”`,
        () => clean(p, draft) && cut(p, first, second),
        "link",
      );
    }),
  );
}

function joiner(p, draft) {
  const at = doc.paragraphs.indexOf(p);
  const next = doc.paragraphs.slice(at + 1).filter((q) => q.kind === "prose").slice(0, 8);
  if (!next.length) return h("p", {}, "There is no later paragraph to join.");
  const choice = h(
    "select",
    { "aria-label": "Paragraph to add to the end of this one" },
    next.map((q) => h("option", { value: q.paragraph }, `Page ${q.page}: ${q.text.slice(0, 60)}`)),
  );
  return h(
    "div",
    { className: "row end" },
    choice,
    button("Join", () => {
      const other = find(choice.value);
      if (!clean(p, draft)) return;
      if (changed(other)) return warn("The other paragraph has unsaved changes.");
      act("Joining…", async () => {
        await onPaper("paragraph_join", {
          paragraph: p.paragraph,
          following: other.paragraph,
          expected_revision: p.revision,
          following_revision: other.revision,
        });
        drafts.delete(p.paragraph);
        drafts.delete(other.paragraph);
        open = null;
        await refresh();
        return "Joined";
      });
    }),
  );
}

// Versions and export

const unsaved = () => doc.paragraphs.filter(changed).length;
const unsavedNote = () =>
  unsaved() > 0 &&
  h("p", { role: "note" }, `${plural(unsaved(), "paragraph")} with unsaved changes will not be included.`);

function pinForm(paragraph) {
  const name = h("input", { id: "pin-name", maxLength: 80, required: true, placeholder: "First submission" });
  return h(
    "form",
    {
      className: "row end",
      onsubmit: (e) => {
        e.preventDefault();
        act("Pinning…", async () => {
          const made = await onPaper("version_pin", {
            name: name.value,
            ...(paragraph ? { paragraph } : {}),
          });
          await refresh();
          if (paragraph) e.target.remove();
          else versions();
          return `Pinned “${made.pin}”`;
        });
      },
    },
    h("label", { htmlFor: "pin-name" }, paragraph ? "Pin this paragraph's saved text as" : "Pin the whole paper as"),
    name,
    h("button", { className: "primary" }, "Pin"),
  );
}

function show(title, ...children) {
  const dialog = $("dialog");
  dialog.replaceChildren(
    h("div", { className: "top" }, h("h2", { id: "dialog-title" }, title), button("Close", () => dialog.close())),
    ...children.flat().filter(Boolean),
  );
  if (!dialog.open) dialog.showModal();
}

function versions() {
  const pins = [
    ...[...doc.pins].reverse(),
    { name: "original", label: "Original upload", revision: 0 },
  ];
  show(
    "Versions",
    unsavedNote(),
    pinForm(),
    h(
      "ul",
      { className: "papers" },
      pins.map((pin) => {
        const back = button("Restore", () => {
          if (back.dataset.sure) return restore({ pin: pin.name });
          back.dataset.sure = "1";
          back.textContent = "Replace the current text?";
        });
        return h(
          "li",
          {},
          h(
            "div",
            {},
            pin.label || pin.name,
            h(
              "div",
              { className: "quiet" },
              [pin.created && when(pin.created), pin.paragraph && "one paragraph"].filter(Boolean).join(", "),
            ),
          ),
          h("div", { className: "row" }, !pin.paragraph && button("Compare", () => compare(pin)), back),
        );
      }),
    ),
    h("p", { className: "quiet" }, "A pin never changes. Restoring keeps your later edits in the history."),
  );
}

function compare(pin) {
  return act("Comparing…", async () => {
    const other = h(
      "select",
      { id: "other", onchange: () => fill() },
      h("option", { value: "" }, "the saved paper now"),
      doc.pins
        .filter((p) => !p.paragraph && p.name !== pin.name)
        .map((p) => h("option", { value: p.name }, p.name)),
    );
    const out = h("div");
    async function fill() {
      try {
        const { changes } = await onPaper("version_compare", {
          pin: pin.name,
          ...(other.value ? { other: other.value } : {}),
        });
        out.replaceChildren(
          h("p", { className: "quiet" }, changes.length ? `${plural(changes.length, "paragraph")} changed.` : "No differences."),
          ...changes.map((c) => diff(c.before, c.after)),
        );
      } catch (error) {
        out.replaceChildren(h("p", { role: "alert" }, error.message));
      }
    }
    await fill();
    show(
      `Compare “${pin.label || pin.name}”`,
      h("label", { htmlFor: "other" }, "With"),
      other,
      out,
      button("Back to versions", versions),
    );
  });
}

const FORMAT = { docx: "Word", md: "Markdown", tex: "LaTeX", txt: "Plain text", pdf: "PDF" };
function exporting() {
  const format = h(
    "select",
    { id: "format" },
    doc.export_formats.map((f) => h("option", { value: f }, FORMAT[f] || f)),
  );
  const version = h(
    "select",
    { id: "version" },
    h("option", { value: "" }, "The saved paper now"),
    doc.pins.filter((p) => !p.paragraph).map((p) => h("option", { value: p.name }, p.name)),
  );
  const out = h("div", { "aria-live": "polite" });
  const make = button(
    "Create file",
    () =>
      act("Creating your file…", async () => {
        const made = await onPaper("paper_export", {
          format: format.value,
          ...(version.value ? { pin: version.value } : {}),
        });
        out.replaceChildren(
          h("p", {}, h("a", { className: "button", href: made.download_link }, `Download ${made.filename}`)),
          h("p", { className: "quiet" }, `Marked “${made.approval}”. This does not mean independently reviewed. ${made.note || ""}`),
        );
        return "Your file is ready";
      }),
    "primary",
  );
  const disclose = button("Draft an AI-use statement", () =>
    act("Reading your history…", async () => {
      const made = await onPaper("ai_use_statement", {});
      out.replaceChildren(h("p", { className: "text" }, made.statement), h("p", { className: "quiet" }, made.add_yourself));
    }),
  );
  const report = button("AI-detection report", () =>
    act("Opening…", async () => {
      const made = await onPaper("detector_report_link", {});
      out.replaceChildren(
        h("p", {}, h("a", { className: "button", href: made.report_link, target: "_blank", rel: "noreferrer" }, "Open the report page")),
        h("p", { className: "quiet" }, "Nothing is sent until you agree on that page."),
      );
    }),
  );
  show(
    "Export",
    unsavedNote(),
    h("label", { htmlFor: "format" }, "Format"),
    format,
    h("label", { htmlFor: "version" }, "Version"),
    version,
    h("div", { className: "row end" }, make, disclose, report),
    out,
  );
}

// Word-level differences. Very long texts are shown one after the other instead.
function diff(before, after) {
  // Keep each space with its word, so that spaces alone never count as a match.
  const a = before.match(/\S+\s*/g) || [];
  const b = after.match(/\S+\s*/g) || [];
  const box = h("p", { className: "diff" });
  const add = (tag, words) =>
    words.length && box.append(tag ? h(tag, {}, words.join("")) : words.join(""));
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < Math.min(a.length, b.length) - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const x = a.slice(head, a.length - tail);
  const y = b.slice(head, b.length - tail);
  add("", a.slice(0, head));
  if (x.length * y.length > 4e6) {
    add("del", x);
    add("ins", y);
  } else {
    const w = y.length + 1;
    const t = new Uint16Array((x.length + 1) * w);
    for (let i = x.length - 1; i >= 0; i--)
      for (let j = y.length - 1; j >= 0; j--)
        t[i * w + j] = x[i] === y[j] ? t[(i + 1) * w + j + 1] + 1 : Math.max(t[(i + 1) * w + j], t[i * w + j + 1]);
    let i = 0;
    let j = 0;
    let run = [];
    let kind = "";
    const put = (k, word) => {
      if (k !== kind) {
        add(kind, run);
        run = [];
        kind = k;
      }
      run.push(word);
    };
    while (i < x.length || j < y.length) {
      if (i < x.length && j < y.length && x[i] === y[j]) put("", x[(j++, i++)]);
      else if (j >= y.length || (i < x.length && t[(i + 1) * w + j] >= t[i * w + j + 1])) put("del", x[i++]);
      else put("ins", y[j++]);
    }
    add(kind, run);
  }
  add("", a.slice(a.length - tail));
  return box;
}

// An agent can suggest text, pin or restore from the chat while this page is open.
async function watch() {
  if (!doc?.format || busy || document.hidden) return;
  const paper = doc.paper;
  try {
    const now = await call("paper_outline", { paper, limit: 1 });
    if (busy || doc?.paper !== paper) return;
    const mark = (d) => JSON.stringify([d.revision, d.pins.length, d.pending_suggestions]);
    if (mark(now) !== mark(doc)) await refresh();
  } catch {
    // The next action will show the problem.
  }
}
setInterval(watch, 8000);
document.addEventListener("visibilitychange", watch);

addEventListener("beforeunload", (e) => {
  if (doc?.format && unsaved()) e.preventDefault();
});
$("versions").onclick = versions;
$("export").onclick = exporting;
$("home").onclick = () => {
  if (doc?.format && unsaved()) return warn("Save or cancel your unsaved changes first.");
  act("Opening…", home);
};
act("Opening…", () => (ONLY ? load(ONLY) : home()));
