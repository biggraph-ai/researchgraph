"""Show authors which wording came from AI, and what their own writing looks like.

The flags exist so that an author can put the text in their own words. No agent rewrites
text because of them.
"""

import json
from difflib import SequenceMatcher

from .language import sentences
from .paper_files import one_line
from .util import KGECError, now
from .voice import centroid, distance, features, words

SAME = 0.9
SIMILAR = 0.7
MIN_SAMPLE = 25
MAX_SAMPLES = 300
EXAMPLES = 3


def _alike(a, b):
    """Similarity from 0 to 1. Anything clearly under SIMILAR counts as 0, to save time."""
    m = SequenceMatcher(None, a, b, autojunk=False)
    if m.real_quick_ratio() < SIMILAR or m.quick_ratio() < SIMILAR:
        return 0
    return m.ratio()


def _match(tokens, others):
    """How close a sentence is to the most similar of several others, from 0 to 1."""
    return max((_alike(tokens, o) for o in others), default=0)


def _tokens(text):
    return [t for t in (words(text[a:b]) for a, b in sentences(text)) if t]


def ai_wording(papers, paper):
    """Mark current sentences that came from accepted AI suggestions.

    This is a record, not a guess. It cannot see AI text that was in the uploaded file
    or was pasted into an author's own edit.
    """
    with papers._db() as db:
        row = papers._paper(db, paper)
        papers._verify(db, row)
        state = papers._state(db, paper, papers._head(db, paper))
        history = {
            (r["paragraph"], r["seq"]): r["text"]
            for r in db.execute(
                "SELECT seq, paragraph, text FROM revisions WHERE paper=?", (paper,)
            )
        }
        accepted = db.execute(
            "SELECT paragraph, base, text FROM suggestions "
            "WHERE paper=? AND status='accepted' ORDER BY created",
            (paper,),
        ).fetchall()
    blocks = json.loads(row["blocks"])
    texts = {b["id"]: b["text"] for b in blocks}
    ai = []
    for s in accepted:
        base = history.get((s["paragraph"], s["base"]), texts.get(s["paragraph"], ""))
        before = _tokens(base)
        for t in _tokens(s["text"]):
            kept = _match(t, before)
            # Sentences the AI left as the author wrote them are still the author's.
            if kept < SAME:
                ai.append((t, kept < SIMILAR))
    if not ai:
        return _flags(paper, [])
    original = [t for text in texts.values() for t in _tokens(text)]
    place_of = {key: n for n, key in enumerate(texts)}
    found = []
    # Compare with the whole paper, so text that moves to another paragraph keeps its flag.
    for key in sorted(state, key=lambda k: place_of.get(k.split("+")[0], 0)):
        text = state[key][0]
        marks = []
        for a, b in sentences(text):
            t = words(text[a:b])
            score, new = max(((_alike(t, o), new) for o, new in ai), default=(0, False))
            if not t or score < SIMILAR or _match(t, original) >= SAME:
                continue
            # ai_edited: AI changed the author's sentence, or the author changed AI's.
            kind = "ai" if score >= SAME and new else "ai_edited"
            marks.append({"start": a, "end": b, "kind": kind, "text": text[a:b]})
        if marks:
            found.append({"paragraph": key, "sentences": marks})
    return _flags(paper, found)


def _flags(paper, found):
    return {
        "paper": paper,
        "paragraphs": found,
        "cannot_see": "AI text that was already in the uploaded file, or that was "
        "pasted into the author's own edits.",
    }


def set_sample(papers, paper, use):
    """Only the author's own click or API call should reach this function."""
    with papers._db(write=True) as db:
        papers._paper(db, paper)
        db.execute("DELETE FROM styles WHERE paper=?", (paper,))
        if use:
            db.execute("INSERT INTO styles VALUES(?,?)", (paper, now()))
    return sample(papers, paper)


def sample(papers, paper):
    with papers._db() as db:
        row = papers._paper(db, paper)
        used = db.execute("SELECT 1 FROM styles WHERE paper=?", (paper,)).fetchone()
    return {"paper": paper, "title": row["title"], "used": bool(used)}


def style(papers):
    """Measure the uploaded text of papers that this author confirmed as their own."""
    with papers._db() as db:
        rows = db.execute(
            "SELECT blocks FROM papers JOIN styles ON styles.paper=papers.id "
            "ORDER BY styles.agreed"
        ).fetchall()
    texts = [
        one_line(b["text"])
        for r in rows
        for b in json.loads(r["blocks"])
        if b["kind"] == "prose" and len(words(b["text"])) >= MIN_SAMPLE
    ]
    texts = list(dict.fromkeys(texts))[:MAX_SAMPLES]
    if not texts:
        return None
    measured = [(features(t), t) for t in texts]
    typical = centroid([f for f, _ in measured])
    lengths = [len(t) for text in texts for t in _tokens(text)]
    mean = sum(lengths) / len(lengths)
    spread = (sum((n - mean) ** 2 for n in lengths) / len(lengths)) ** 0.5
    nearest = sorted(measured, key=lambda m: distance(m[0], typical))
    return {
        "papers": len(rows),
        "paragraphs": len(texts),
        "sentence_words": round(mean, 1),
        "sentence_spread": round(spread, 1),
        "examples": [t for _, t in nearest if len(t) <= 2000][:EXAMPLES],
    }


def compare_style(own, text):
    """Say how the sentence length differs from the author's own, or return None."""
    lengths = [len(t) for t in _tokens(text)]
    if own is None or len(lengths) < 3:
        return None
    mean = sum(lengths) / len(lengths)
    if abs(mean - own["sentence_words"]) <= max(5, own["sentence_spread"] / 2):
        return None
    return (
        f"These sentences average {mean:.0f} words. In the author's own papers they "
        f"average {own['sentence_words']:.0f}."
    )


def place(windows, ids, text):
    """Put a detector's passages into paragraphs. Leave out any that cannot be placed."""
    parts = text.split("\n\n")
    if len(parts) != len(ids):
        raise KGECError("The report does not match its text")
    passages = []
    missed = 0
    for w in windows:
        label = w["label"] or ""
        if not label or label.startswith("Human"):
            continue
        if not w["offset_verified"]:
            missed += 1
            continue
        start = 0
        for key, part in zip(ids, parts):
            a, b = max(w["start"], start), min(w["end"], start + len(part))
            if a < b:
                passages.append(
                    {
                        "paragraph": key,
                        "start": a - start,
                        "end": b - start,
                        "text": text[a:b],
                        "label": label,
                        "confidence": w["confidence"],
                    }
                )
            start += len(part) + 2
    return passages, missed
