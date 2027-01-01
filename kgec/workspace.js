"use strict";
const $ = (id) => document.getElementById(id);
const token = location.hash.slice(1);
let session = "",
  expiry;
function signOut() {
  session = "";
  state = undefined;
  dirty = false;
  clearTimeout(expiry);
  for (const id of [
    "filename",
    "identity",
    "section",
    "progress",
    "list",
    "mode",
    "page",
    "context",
  ])
    $(id).replaceChildren();
  document.querySelector("main").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  $("login").reset();
  $("account").focus();
}
$("login").onsubmit = (e) => {
  e.preventDefault();
  act("login", { name: $("account").value, password: $("password").value });
  $("password").value = "";
};
$("logout").onclick = () => act("logout");
let state,
  page = "write",
  busy = false,
  dirty = false;
function el(tag, text = "", cls = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  return n;
}
function button(text, fn, primary = false, disabled = false) {
  const b = el("button", text, primary ? "primary" : "");
  b.onclick = () => {
    if (!busy) fn();
  };
  b.disabled = disabled;
  return b;
}
function row(...children) {
  const n = el("div", "", "row");
  n.append(...children);
  return n;
}
function details(title, text, open = false) {
  const n = el("details");
  n.append(
    el("summary", title),
    el("pre", typeof text === "string" ? text : JSON.stringify(text, null, 2)),
  );
  n.open = open;
  return n;
}
function card(label, text) {
  const n = el("div", "", "card");
  n.append(el("small", label), text);
  return n;
}
function field(parent, title, placeholder = "") {
  const n = el("input"),
    label = el("label", title);
  n.placeholder = placeholder;
  label.append(n);
  parent.append(label);
  return n;
}
function notice(text, error = false) {
  $("notice").className = error ? "error" : "";
  $("notice").textContent = text;
}
async function act(action, params = {}, next = page) {
  if (busy) return;
  if (dirty && action !== "draft")
    return notice("Save your draft before continuing.", true);
  busy = true;
  document.querySelector("main").inert = true;
  notice("Working…");
  try {
    const response = await fetch("/api", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-KGEC-Session": session,
        Authorization: "Bearer " + token,
      },
      body: JSON.stringify({
        action,
        key: state?.key,
        version: state?.version,
        ...params,
      }),
    });
    if (!response.ok)
      throw Error(
        (await response.json()).error ||
          "Open the private link printed by KGEC.",
      );
    if (action === "download") {
      const link = el("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = params.file;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      notice("Download started.");
      return;
    }
    const data = await response.json();
    if (data.login || action === "logout") {
      signOut();
      notice("");
      return;
    }
    if (action === "login") {
      session = data.session;
      expiry = setTimeout(() => {
        signOut();
        notice("Session expired. Sign in again.");
      }, 1800000);
      busy = false;
      return await act("open");
    }
    state = data;
    $("login").hidden = true;
    $("logout").hidden = !state.role;
    if (action === "open")
      next = state.role === "technical" ? "review" : "write";
    dirty = false;
    page = next;
    render();
    notice(
      {
        keep: "Original retained. Your saved draft remains available.",
        draft: "Revision saved. Check the feedback below.",
        submit: "Submitted for assembly.",
        assemble: "Assembly built. Review each submitted paragraph.",
        author: "Author approval recorded.",
        technical: "Technical decision recorded.",
        preview: "Preview ready below.",
        release: "Approved manuscript ready below.",
        lock: "Locked locally. No text sent.",
      }[action] || "",
    );
  } catch (e) {
    if (e.message.includes("Session expired")) signOut();
    notice(e.message, true);
  } finally {
    busy = false;
    document.querySelector("main").inert = false;
  }
}
window.onbeforeunload = (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
};
function navigate(target) {
  if (dirty) return notice("Save your draft before switching tabs.", true);
  page = target;
  notice("");
  render();
}
function render() {
  const { nav, key, snapshot: p, outline, author, profile, fmt } = state;
  const index = nav.findIndex((x) => x.key === key);
  const submitted = nav.filter((x) => x.status === "Submitted").length;
  document.querySelector("main").hidden = false;
  $("filename").textContent = state.name;
  $("identity").textContent = state.role
    ? state.account + " · " + state.role
    : author + " · Demo";
  $("section").textContent = p.section.replace(/^#+ */, "") || "Paragraphs";
  $("progress").textContent = submitted + " of " + nav.length + " submitted";
  $("bar").max = nav.length;
  $("bar").value = submitted;
  $("mode").textContent =
    (outline ? "New outline" : "Source reconstruction") +
    " · " +
    fmt.toUpperCase() +
    (profile ? " · Voice profile active" : "");
  $("list").replaceChildren(
    ...nav.map((item, i) => {
      const b = button("", () =>
        act(
          "view",
          { key: item.key },
          page === "release"
            ? state.role === "technical"
              ? "review"
              : "write"
            : page,
        ),
      );
      b.append(
        el("small", String(i + 1).padStart(2, "0") + "   ·   " + item.status),
        el("span", item.text),
      );
      if (i === index) b.className = "active";
      return b;
    }),
  );
  document.querySelectorAll("nav button").forEach((b) => {
    b.hidden =
      state.role === "technical" &&
      ["write", "external"].includes(b.dataset.page);
    b.className = b.dataset.page === page ? "active" : "";
    b.onclick = () => navigate(b.dataset.page);
  });
  const ctx = $("context");
  ctx.replaceChildren(
    el("h2", "Paragraph graph"),
    el("p", p.nodes.length + " nodes  ·  " + p.edges.length + " links"),
  );
  for (const n of p.nodes) {
    if (n.type === "claim_obligation")
      ctx.append(
        card(
          p.claims.includes(n.id) ? "Required claim" : "Related claim",
          n.assertion,
        ),
      );
    if (["evidence", "citation"].includes(n.type))
      ctx.append(card(n.type + " · " + n.anchor.span, n.text));
  }
  ctx.append(
    details("Nodes and relationships", { nodes: p.nodes, edges: p.edges }),
    details("Writing brief", state.feedback),
  );
  const area = $("page");
  area.replaceChildren(
    el(
      "small",
      page === "release"
        ? "Document · " + fmt
        : "Paragraph " +
            (index + 1) +
            "  /  " +
            nav.length +
            "    ·    " +
            p.role,
    ),
  );
  ({ write, review, release, external })[page](area, nav[index]);
}
const latest = () => state.revisions.at(-1)?.text || "";
function write(a, item) {
  const { snapshot: p, revisions } = state;
  a.append(el("h1", "Write your paragraph"), el("p", p.objective));
  if (p.span)
    a.append(el("small", "Source passage"), el("div", item.text, "quote"));
  for (const pref of p.preferences) a.append(el("p", pref));
  if (p.status !== "READY_TO_DRAFT")
    return a.append(
      card("Drafting blocked", state.feedback),
      details(
        "Resolve in graph",
        { conflicts: p.conflicts, missing: p.missing_evidence },
        true,
      ),
    );
  const t = el("textarea");
  t.placeholder = "Write in your own words…";
  t.setAttribute("aria-label", "Paragraph draft");
  t.value = latest();
  const count = el("small");
  const save = button(
    "Save revision",
    () => act("draft", { text: t.value }),
    true,
  );
  const submit = button(
    "Submit",
    () => act("submit"),
    false,
    !latest() || item.status === "Submitted",
  );
  function change() {
    dirty = t.value !== latest();
    count.textContent =
      (t.value.match(/\S+/g) || []).length +
      " words · " +
      (dirty ? "Unsaved" : "Rev " + revisions.length);
    save.disabled = !dirty || !t.value.trim();
    submit.disabled = dirty || !latest() || item.status === "Submitted";
  }
  t.oninput = change;
  change();
  a.append(t, row(count, save, submit));
  if (!state.outline && latest() && item.status !== "Kept")
    a.append(button("Keep original", () => act("keep")));
  if (item.status === "Kept")
    a.append(
      el(
        "p",
        "Assembly keeps the original. Save a change or submit this draft to include it.",
      ),
    );
  if (item.status === "Submitted")
    a.append(row(button("Continue to assembly →", () => navigate("release"))));
  if (revisions.length)
    a.append(
      details(
        "Draft feedback",
        state.feedback.split("# Paragraph writing brief")[0],
        true,
      ),
      ...[...revisions]
        .reverse()
        .map((r) =>
          details("Revision " + r.number + " · " + r.created, r.text),
        ),
    );
}
function review(a) {
  const c = state.case;
  a.append(el("h1", "Paragraph review"));
  if (!c)
    return a.append(
      el("p", "Submit this paragraph and build the assembly to start review."),
      button("Go to assembly", () => navigate("release")),
    );
  const item = state.audit.paragraphs.find((p) => p.span === c.span);
  a.append(
    el("small", "Original"),
    el("div", c.source, "quote"),
    el("small", "Submitted revision"),
    el("div", c.candidate, "quote"),
    details("Connected passages", c.dependencies),
    details("Decision history", c.history),
    el(
      "p",
      state.role
        ? "Your signed-in account will be recorded with each decision."
        : "Demo only. Reviewer names are self-attested.",
    ),
  );
  if (!item.author_approved && state.role !== "technical") {
    const id = state.role ? null : field(a, "Author ID");
    a.append(
      button("Approve as author", () =>
        act("author", id ? { reviewer: id.value } : {}),
      ),
    );
  } else
    a.append(
      card(
        item.author_approved ? "Author approved" : "Author pending",
        state.author,
      ),
    );
  a.append(el("h2", "Technical review"));
  for (const claim of c.claims) {
    const box = card("Claim · " + claim.status, claim.obligation.assertion);
    box.append(
      details("Claim and citations", [claim.obligation, ...claim.citations]),
    );
    if (state.role === "author") {
      box.append(
        details("Evidence and findings", {
          evidence: claim.evidence,
          findings: claim.findings,
        }),
      );
      a.append(box);
      continue;
    }
    const checks = (items, show) =>
      items.map((item) => {
        const label = el("label"),
          n = el("input");
        n.type = "checkbox";
        label.append(n, " " + show(item));
        box.append(label);
        return n;
      });
    const evidence = checks(
      claim.evidence,
      (v) => "Verified evidence · " + v.text,
    );
    const flags = checks(claim.findings, (v) => "Checked · " + v.question);
    const reviewer = state.role ? null : field(box, "Specialist ID"),
      quote = field(box, "Exact quote from submitted revision"),
      reason = field(box, "Reason for decision");
    const decide = (decision) =>
      act("technical", {
        ...(reviewer ? { reviewer: reviewer.value } : {}),
        claim: claim.obligation.id,
        reason: reason.value,
        decision,
        quote: quote.value || null,
        evidence: claim.evidence
          .filter((_, i) => evidence[i].checked)
          .map((x) => x.id),
        acknowledge: claim.findings
          .filter((_, i) => flags[i].checked)
          .map((x) => x.code),
      });
    if (c.status !== "REJECTED")
      box.append(
        row(
          ...["approve", "uncertain", "reject"].map((d) =>
            button(
              d[0].toUpperCase() + d.slice(1),
              () => decide(d),
              d === "approve",
            ),
          ),
        ),
      );
    else box.append(el("p", "Rejected. Save and submit a new revision."));
    a.append(box);
  }
  a.append(button("Check assembly", () => navigate("release")));
}
function release(a) {
  const { audit, nav } = state;
  a.append(
    el("h1", "Manuscript assembly"),
    el(
      "p",
      state.outline
        ? "Submit every paragraph in the outline."
        : "Untouched passages remain as supplied. Submit started drafts or choose Keep original.",
    ),
    state.role === "technical"
      ? ""
      : button("Build assembly", () => act("assemble"), true),
  );
  if (audit) {
    a.append(
      el(
        "h2",
        audit.status === "READY_TO_COMPILE"
          ? "Ready to compile"
          : "Review required",
      ),
    );
    const selected = nav.filter((x) => x.status === "Submitted");
    audit.paragraphs.forEach((p, i) => {
      const n = card(
        "Paragraph " +
          (nav.indexOf(selected[i]) + 1) +
          " · Revision " +
          p.revision,
        "Author " +
          (p.author_approved ? "approved" : "pending") +
          "  ·  Technical " +
          p.technical_status.toLowerCase(),
      );
      n.append(
        row(
          button("Review paragraph", () =>
            act("view", { key: selected[i].key }, "review"),
          ),
        ),
      );
      a.append(n);
    });
    a.append(
      details("Assembly audit", audit),
      state.role === "technical"
        ? ""
        : row(
            button("Create preview", () => act("preview")),
            button(
              "Compile final",
              () => act("release"),
              true,
              audit.status !== "READY_TO_COMPILE",
            ),
          ),
    );
  }
  if (state.outputs.length) a.append(el("h2", "Saved documents"));
  for (const o of [...state.outputs].reverse())
    a.append(
      row(
        button("Download " + o.file, () => act("download", o)),
        el(
          "p",
          o.folder +
            (o.assembly === audit?.assembly_hash ? "" : " · earlier assembly"),
        ),
      ),
    );
}
function external(a) {
  a.append(
    el("h1", "Pangram evaluation"),
    el(
      "p",
      "Optional measurement of one saved revision. Results have no effect on editing or approval. A score cannot establish authorship.",
    ),
  );
  if (!latest()) return a.append(el("p", "Save a revision first."));
  a.append(
    el("div", latest(), "quote"),
    button("Lock saved revision", () => act("lock")),
  );
  if (!state.allow) a.append(el("p", "Offline mode. Uploads are disabled."));
  if (!state.lock) return;
  a.append(details("Local preflight", state.lock, true));
  if (state.evaluation) return a.append(el("pre", state.evaluation));
  if (state.allow) {
    const consent = field(
      a,
      "Paste the lock hash to authorize this passage for Pangram. Sending may incur charges.",
    );
    a.append(
      row(
        button("Send to Pangram", () =>
          act("measure", { confirm: consent.value }),
        ),
        button("Resume task", () => act("resume", { confirm: consent.value })),
      ),
    );
  }
}
act("open");
