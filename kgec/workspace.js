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
  if (dirty && !["draft", "select", "accept", "return"].includes(action))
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
        select: "Sent to the specialist. No editing rights granted yet.",
        accept: "Annotation accepted.",
        return: "Returned to the author.",
        skip: "Original retained.",
        export: "Verified graph saved in " + state.exported,
        rate: "Saved your private ratings.",
        withdraw: "Ratings excluded from future summaries.",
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
  if (state.desk) return renderDesk();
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
    claimConnections(state.neighborhood),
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
  const passage = p.nodes.find((n) => n.id === p.span);
  if (passage?.locked?.length) {
    // Offsets count Unicode characters, not UTF-16 units.
    const chars = Array.from(passage.text);
    a.append(
      el("small", "Keep these exactly as written, in this order"),
      ...passage.locked.map((x) =>
        el("div", chars.slice(x.start, x.end).join(""), "quote"),
      ),
    );
  }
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
  if (revisions.length && state.role === "author") ratings(a);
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

function choose(parent, title, items, value) {
  const label = el("label", title),
    select = el("select");
  for (const item of items) select.add(new Option(String(item), String(item)));
  select.value = value;
  label.append(select);
  parent.append(label);
  return select;
}
function ratings(a) {
  const box = el("details");
  box.append(
    el("summary", "Optional author validation"),
    el(
      "p",
      "Rate this saved revision from 1 (strongly disagree) to 5 (strongly agree). Your answers do not affect approval.",
    ),
  );
  const saved = state.rating;
  if (saved) {
    box.append(
      card(
        "Saved self-assessment",
        "Voice " + saved.voice + " / 5 · Fidelity " + saved.fidelity + " / 5",
      ),
      button("Withdraw ratings", () => act("withdraw")),
    );
  } else {
    const levels = ["", 1, 2, 3, 4, 5];
    const voice = choose(box, "This sounds like my writing", levels, "");
    const fidelity = choose(
      box,
      "This preserves my intended meaning",
      levels,
      "",
    );
    const label = el("label"),
      consent = el("input");
    consent.type = "checkbox";
    label.append(
      consent,
      " I consent to storing these ratings locally and including them in aggregate reports.",
    );
    box.append(
      label,
      el(
        "p",
        "Revising or withdrawing removes these ratings from future summaries. Older checkpoints and exported reports remain on disk.",
      ),
      button("Save ratings", () =>
        act("rate", {
          voice: Number(voice.value),
          fidelity: Number(fidelity.value),
          consent: consent.checked,
        }),
      ),
    );
  }
  a.append(box);
}

function literatureCards(parent, option) {
  if (!option.citations) return;
  for (const [heading, rows] of [
    ["Cited works", option.citations],
    ["Discovery only", option.discovery],
  ]) {
    if (!rows.length) continue;
    parent.append(
      el("h3", heading),
      el(
        "p",
        "Check the original publication. Abstract matches are unreviewed.",
      ),
    );
    for (const row of rows) {
      const label = [
        row.key && "[" + row.key + "]",
        row.doi,
        row.status.replaceAll("_", " "),
      ]
        .filter(Boolean)
        .join(" · ");
      const n = card(label, el("div", row.title || "No publication record"));
      const hit = row.passage;
      if (hit)
        n.append(
          el("div", hit.quote, "quote"),
          flagsNote(hit.flags),
          details("Abstract offsets and ranking", hit),
        );
      parent.append(n);
    }
  }
}

function renderDesk() {
  const { nav, key, blocks, entry, role, options } = state;
  const author = role === "author";
  const approved = nav.filter((x) => x.status === "accepted").length;
  document.querySelector("main").hidden = false;
  document.querySelector("nav").hidden = true;
  $("filename").textContent = state.name;
  $("identity").textContent = state.account + " · " + role;
  $("section").textContent = "Graph annotation";
  $("progress").textContent = approved + " of " + nav.length + " accepted";
  $("bar").max = nav.length;
  $("bar").value = approved;
  $("mode").textContent = "Unselected paragraphs stay unchanged.";
  $("list").replaceChildren(
    ...nav.map((item, i) => {
      const b = button("", () => act("view", { key: item.key }));
      b.append(
        el("small", i + 1 + " · " + item.status),
        el("span", blocks[item.key]),
        el("small", item.proposals + " suggestions"),
      );
      if (item.key === key) b.className = "active";
      return b;
    }),
  );
  const ctx = $("context");
  ctx.replaceChildren(
    el("h2", "Source blocks"),
    el("p", "Use an exact, unique quote from another block as evidence."),
  );
  const others = Object.keys(blocks).filter((k) => k !== key);
  const source = choose(ctx, "Inspect block", others, others[0]);
  const passage = el("div", "", "quote");
  source.onchange = () => {
    passage.textContent = blocks[source.value] || "";
  };
  source.onchange();
  ctx.append(passage);
  const a = $("page");
  a.replaceChildren(
    el("small", key + " · " + (entry.status || "unseen")),
    el("h1", author ? "Select claims" : "Review claims"),
    el("div", blocks[key], "quote"),
  );
  a.oninput = () => {
    dirty = true;
  };
  if (entry.reason)
    a.append(card("Specialist · " + entry.reviewer, entry.reason));
  const claims = entry.annotation?.claims || [];
  if (!author) {
    for (const [idx, c] of claims.entries()) {
      const box = card(c.category || "measurement", c.quote);
      box.append(
        details(
          "Claim analysis",
          options.find((o) => o.quote === c.quote).frame,
        ),
      );
      literatureCards(
        box,
        options.find((o) => o.quote === c.quote),
      );
      for (const [number, e] of c.evidence.entries())
        box.append(
          flagsNote(state.checks[idx][number].flags),
          card("Evidence · " + e.span, e.quote),
          details("Read supporting block", blocks[e.span]),
        );
      if (c.fact) box.append(details("Typed fact", c.fact, true));
      a.append(box);
    }
    if (entry.status === "submitted") {
      const reason = field(a, "Decision reason");
      a.append(
        row(
          button(
            "Accept annotation",
            () => act("accept", { reason: reason.value }),
            true,
          ),
          button("Return to author", () =>
            act("return", { reason: reason.value }),
          ),
        ),
      );
    } else a.append(el("p", "Select a submitted paragraph for review."));
    return;
  }
  a.append(
    el(
      "p",
      "Check the proposed labels and select each claim you want reviewed. Manual sentences have no suggested label. Verify scope, conditions and citations.",
    ),
  );
  const selections = [];
  for (const option of options) {
    const prior = claims.find((c) => c.quote === option.quote);
    const box = card(
      option.category === "manual"
        ? "Manual sentence"
        : "Suggested · " + option.category,
      option.quote,
    );
    const check = el("input"),
      label = el("label"),
      fields = el("div");
    check.type = "checkbox";
    check.checked = !!prior;
    label.append(check, " Include claim");
    box.append(label, fields);
    fields.hidden = !check.checked;
    check.onchange = () => {
      fields.hidden = !check.checked;
    };
    const category = choose(
      fields,
      "Category",
      option.category === "measurement" ? ["measurement"] : state.categories,
      prior?.category || option.category,
    );
    const evidence = el("div");
    fields.append(details("Claim analysis", option.frame));
    literatureCards(fields, option);
    const candidates = el("div");
    fields.append(candidates, evidence);
    function addEvidence(saved) {
      const group = el("div");
      choose(group, "Evidence block", others, saved?.span || source.value);
      field(group, "Evidence quote").value = saved?.quote || "";
      group.append(
        button("Remove evidence", () => {
          dirty = true;
          group.remove();
        }),
      );
      evidence.append(group);
    }
    candidates.append(
      el("h3", "Related passages"),
      el(
        "p",
        option.candidates.length
          ? "Ranked manuscript passages. Check each passage in context before using it."
          : "No close matches. Choose a block manually or keep the original.",
      ),
    );
    for (const hit of option.candidates) {
      const n = card("Unreviewed · " + hit.span, hit.quote);
      n.append(
        hit.cosine != null
          ? el("p", "Semantic similarity · " + hit.cosine)
          : "",
        el("p", "Shared terms · " + hit.concepts.join(", ")),
        hit.citations.length
          ? el("p", "Common citation keys · " + hit.citations.join(", "))
          : "",
        hit.same_measurement ? el("p", "Matching value and unit") : "",
        flagsNote(hit.flags),
      );
      const inspect = () => {
        source.value = hit.span;
        source.onchange();
      };
      n.append(
        row(
          button("Inspect", inspect),
          button("Use passage", () => {
            inspect();
            const existing = Array.from(evidence.children);
            if (
              existing.some(
                (g) =>
                  g.querySelector("select").value === hit.span &&
                  g.querySelector("input").value === hit.quote,
              )
            )
              return;
            const blank = existing.find((g) => !g.querySelector("input").value);
            if (blank) {
              blank.querySelector("select").value = hit.span;
              blank.querySelector("input").value = hit.quote;
            } else addEvidence(hit);
            dirty = true;
          }),
        ),
      );
      candidates.append(n);
    }
    if (prior) prior.evidence.forEach(addEvidence);
    else addEvidence();
    fields.append(
      button("Add evidence", () => {
        dirty = true;
        addEvidence();
      }),
    );
    selections.push(() =>
      check.checked
        ? {
            quote: option.quote,
            category: category.value,
            evidence: Array.from(evidence.children, (g) => ({
              span: g.querySelector("select").value,
              quote: g.querySelector("input").value,
            })),
          }
        : null,
    );
    a.append(box);
  }
  if (!options.length)
    a.append(
      el(
        "p",
        "No unique sentences. Keep the original or resolve ambiguous passages separately.",
      ),
    );
  a.append(
    row(
      button(
        "Send for review",
        () =>
          act("select", { claims: selections.map((f) => f()).filter(Boolean) }),
        true,
        !options.length,
      ),
      button("Keep original", () => act("skip")),
      button("Reset selection", () => {
        dirty = false;
        renderDesk();
      }),
    ),
    el(
      "p",
      "Sending again clears the previous decision. Export uses accepted paragraphs and keeps untouched passages.",
    ),
    button("Export reviewed graph", () => act("export"), false, !approved),
  );
  if (state.exported) a.append(card("Graph directory", state.exported));
}

function flagsNote(flags) {
  return el(
    "p",
    flags.length
      ? "Check differences in " +
          flags.map((x) => x.replaceAll("_", " ")).join(", ") +
          "."
      : "Check meaning and scope manually.",
  );
}

function claimConnections(graph) {
  const box = el("details");
  box.append(el("summary", "Claim connections"));
  for (const c of graph.claims) {
    box.append(card("Claim", c.quote), details("Claim analysis", c.frame));
    for (const ev of c.linked)
      box.append(
        card("Reviewed evidence · " + ev.span, ev.quote),
        flagsNote(ev.flags),
      );
    if (!c.linked.length) box.append(el("p", "No reviewed evidence linked."));
    for (const link of graph.connections) {
      if (link.from !== c.id && link.to !== c.id) continue;
      const peer = link.from === c.id ? link.to : link.from;
      const title = link.type.replaceAll("_", " ") + " · " + (link.via || peer);
      box.append(
        card(
          title,
          graph.related[peer] ||
            graph.claims.find((n) => n.id === peer)?.quote ||
            peer,
        ),
      );
    }
  }
  return box;
}
