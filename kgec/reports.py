"""The author's own record of AI use, and an optional detector report only they see.

A report is a measurement. Nothing here feeds a score into writing, checks or agents.
"""

import json
import re
import secrets
from datetime import UTC, datetime, timedelta

from .pangram import FRACTIONS, Pending, lock_text
from .paper_files import one_line
from .util import KGECError, digest, now
from .wording import place

DAILY_REPORTS = 5
MAX_WORDS = 25_000
ACCEPTED = "suggestion accepted by author"
EDITED = "suggestion edited by author"


def _heading(text):
    text = re.sub(r"^\\\w+\*?\s*(?:\[[^]]*\])?\{(.*)\}$", r"\1", text.strip(), flags=re.S)
    return one_line(text.splitlines()[0].strip("# ") if text else "").rstrip(".:")


def _wording(history, original):
    """Trace one paragraph: 'ai', 'mixed', 'author' or None for the original text."""
    seen = {original: None}
    state = None
    for text, origin in history:
        if origin == ACCEPTED:
            state = "ai"
        elif origin == EDITED:
            state = "mixed"
        elif origin.startswith("restored from"):
            state = seen.get(text)
        else:
            # Editing AI wording by hand does not remove the AI's part in it.
            state = "mixed" if state in {"ai", "mixed"} else "author"
        seen[text] = state
    return state


def statement(papers, paper, system=""):
    """Draft a disclosure from saved history. It claims nothing that KGEC did not see."""
    system = one_line(system)[:120] or "[name and version of the AI system]"
    with papers._db() as db:
        row = papers._paper(db, paper)
        papers._verify(db, row)
        history = {}
        for r in db.execute(
            "SELECT paragraph, text, origin FROM revisions WHERE paper=? ORDER BY seq",
            (paper,),
        ):
            history.setdefault(r["paragraph"], []).append((r["text"], r["origin"]))
    counts = {"ai": 0, "mixed": 0, "author": 0}
    sections = []
    section = None
    for block in json.loads(row["blocks"]):
        if block["kind"] == "section":
            section = _heading(block["text"])
        kind = _wording(history.get(block["id"], ()), block["text"])
        if kind:
            counts[kind] += 1
        if kind in {"ai", "mixed"} and section and section not in sections:
            sections.append(section)

    def paragraphs(n):
        return f"{n} paragraph" + ("" if n == 1 else "s")

    if counts["ai"] or counts["mixed"]:
        parts = []
        if counts["ai"]:
            parts.append(f"{paragraphs(counts['ai'])} as suggested")
        if counts["mixed"]:
            parts.append(f"{paragraphs(counts['mixed'])} after editing by the authors")
        text = (
            f"The authors used {system} through KGEC to suggest wording. AI-suggested "
            f"text appears in {' and in '.join(parts)}."
        )
        if sections:
            text += " The sections are: " + "; ".join(sections) + "."
        text += " The authors accepted each suggestion individually."
    else:
        text = "The saved paper contains no AI-suggested wording from KGEC."
    return {
        "paper": paper,
        "statement": text,
        "paragraphs": {
            "ai_suggested": counts["ai"],
            "ai_suggested_and_edited": counts["mixed"],
            "author_only": counts["author"],
        },
        "add_yourself": "KGEC cannot see AI used elsewhere: in the uploaded draft, in "
        "text pasted into your own edits, or for ideas, code, data and figures. Add that, "
        "and check your venue's rules.",
    }


def _text(papers, db, row):
    state = papers._state(db, row["id"], papers._head(db, row["id"]))
    spans = [
        (b["id"], one_line(state.get(b["id"], (b["text"], 0))[0]))
        for b in json.loads(row["blocks"])
        if b["kind"] == "prose"
    ]
    # Keep paragraphs apart only by blank lines, so passages can be placed again.
    spans = [(key, text) for key, text in spans if text]
    text = lock_text(spans)["text"]
    words = len(text.split())
    if not 1 <= words <= MAX_WORDS:
        raise KGECError(f"A report covers 1 to {MAX_WORDS:,} words. This has {words:,}.")
    return text, words, [key for key, _ in spans]


def view(papers, paper, viewer, client):
    """Show what would be sent, and the latest report this same browser asked for."""
    with papers._db() as db:
        row = papers._paper(db, paper)
        text, words, _ = _text(papers, db, row)
        last = db.execute(
            "SELECT * FROM reports WHERE paper=? AND viewer=? ORDER BY rowid DESC LIMIT 1",
            (paper, digest(viewer)),
        ).fetchone()
    result = {
        "title": row["title"],
        "words": words,
        "sha256": digest(text),
        "available": client is not None,
        "report": None,
    }
    if last is None:
        return result
    last = dict(last)
    if last["state"] == "running" and client is not None:
        # One poll per page view. The page reloads itself while the task runs.
        try:
            done = client(max_polls=1).poll(last["text"], last["task"])
            ids = json.loads(last["result"])["ids"]
            passages, missed = place(done["windows"], ids, last["text"])
            last.update(
                state="done",
                result=json.dumps(
                    {
                        **{k: done[k] for k in (*FRACTIONS, "version")},
                        "passages": passages,
                        "not_placed": missed,
                    }
                ),
            )
        except Pending:
            pass
        except KGECError:
            last["state"] = "failed"
        if last["state"] != "running":
            with papers._db(write=True) as db:
                db.execute(
                    "UPDATE reports SET state=?, result=?, text='' WHERE id=?",
                    (last["state"], last["result"], last["id"]),
                )
    result["report"] = {
        "state": last["state"],
        "created": last["created"],
        "current": last["sha"] == result["sha256"],
        "result": json.loads(last["result"]) if last["state"] == "done" else None,
    }
    if result["report"]["result"]:
        for p in result["report"]["result"].get("passages", ()):
            p["current"] = p["text"].strip() in text
    return result


def send(papers, paper, viewer, sha, client):
    """Send exactly the text the author agreed to, once. Never retry by itself."""
    if client is None:
        raise KGECError("Pangram reports are not available on this service")
    key = "r_" + secrets.token_hex(12)
    day = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    with papers._db(write=True) as db:
        text, _, ids = _text(papers, db, papers._paper(db, paper))
        if digest(text) != sha:
            raise KGECError("Your paper changed after this page was opened. Reload it.")
        if db.execute(
            "SELECT 1 FROM reports WHERE paper=? AND viewer=? AND sha=? "
            "AND state IN ('running', 'done')",
            (paper, digest(viewer), sha),
        ).fetchone():
            return
        # Count a request before sending it: a lost reply may still be charged.
        used = db.execute(
            "SELECT count(*) FROM report_log WHERE created>?", (day,)
        ).fetchone()[0]
        if used >= DAILY_REPORTS:
            raise KGECError(f"The limit is {DAILY_REPORTS} reports a day")
        db.execute("INSERT INTO report_log VALUES(?)", (now(),))
        db.execute(
            "INSERT INTO reports VALUES(?,?,?,?,?,'failed',NULL,?,?)",
            (key, paper, digest(viewer), sha, text, json.dumps({"ids": ids}), now()),
        )
    pangram = client(max_polls=1)
    pangram.catalog()
    task = pangram.submit(text)
    with papers._db(write=True) as db:
        db.execute("UPDATE reports SET state='running', task=? WHERE id=?", (task, key))
