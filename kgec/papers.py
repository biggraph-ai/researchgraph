"""One private paper store per user: immutable sources, append-only edits and pins."""

import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import language
from .feedback import item, review
from .paper_files import FORMATS, MAX_PARAGRAPHS, exports, isolated, one_line
from .reports import ACCEPTED, EDITED
from .util import KGECError, digest, fingerprint, now
from .wording import compare_style, style

MAX_UPLOAD = 20_000_000
MAX_PAPERS = 50
MAX_TEXT = 20_000
MAX_REVISIONS = 20_000
MAX_PINS = 200
KEPT_EXPORTS = 10
APPROVAL = "author approved"
ORIGINAL = "original"
JOINED = re.compile(r"(?:joined|split) (?:with|into|from) (\S+)")
USER = re.compile(r"[A-Za-z0-9_.:@-]{1,128}")
VERSION = 4
SCHEMA = """
CREATE TABLE IF NOT EXISTS papers(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL,
  format TEXT, sha TEXT, source BLOB, blocks TEXT);
CREATE TABLE IF NOT EXISTS revisions(
  paper TEXT NOT NULL, seq INTEGER NOT NULL, paragraph TEXT NOT NULL,
  text TEXT NOT NULL, origin TEXT NOT NULL, created TEXT NOT NULL,
  prev TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY(paper, seq));
CREATE TABLE IF NOT EXISTS pins(
  paper TEXT NOT NULL, name TEXT NOT NULL, seq INTEGER NOT NULL,
  paragraph TEXT, created TEXT NOT NULL, PRIMARY KEY(paper, name));
CREATE TABLE IF NOT EXISTS suggestions(
  id TEXT PRIMARY KEY, paper TEXT NOT NULL, paragraph TEXT NOT NULL,
  base INTEGER NOT NULL, text TEXT NOT NULL, note TEXT NOT NULL,
  created TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS exports(
  id TEXT PRIMARY KEY, paper TEXT NOT NULL, seq INTEGER NOT NULL,
  name TEXT NOT NULL, sha TEXT NOT NULL, created TEXT NOT NULL, data BLOB);
CREATE TABLE IF NOT EXISTS languages(
  paper TEXT PRIMARY KEY, enabled INTEGER NOT NULL, terms TEXT NOT NULL,
  proposed TEXT);
CREATE TABLE IF NOT EXISTS attempts(
  paper TEXT NOT NULL, paragraph TEXT NOT NULL, failed INTEGER NOT NULL,
  PRIMARY KEY(paper, paragraph));
CREATE TABLE IF NOT EXISTS reports(
  id TEXT PRIMARY KEY, paper TEXT NOT NULL, viewer TEXT NOT NULL, sha TEXT NOT NULL,
  text TEXT NOT NULL, state TEXT NOT NULL, task TEXT, result TEXT,
  created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS report_log(created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS styles(paper TEXT PRIMARY KEY, agreed TEXT NOT NULL);
"""


def user_folder(user_id):
    """Hash the ID so that it is a safe folder name and does not appear on disk."""
    # An unfilled template such as {{USER_ID}} would put everyone in one folder.
    if not isinstance(user_id, str) or not USER.fullmatch(user_id):
        raise KGECError("Missing or invalid user ID")
    return digest("kgec-user\0" + user_id)


def _link(row, prev):
    return fingerprint(
        [prev, *(row[k] for k in ("seq", "paragraph", "text", "origin", "created"))]
    )


class Papers:
    """Every method sees only the papers in this user's own database."""

    def __init__(self, root, folder):
        if not re.fullmatch(r"[0-9a-f]{64}", folder):
            raise KGECError("Invalid user folder")
        self.path = Path(root) / "users" / folder / "papers.db"

    @classmethod
    def for_user(cls, root, user_id):
        return cls(root, user_folder(user_id))

    @contextmanager
    def _db(self, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            # Deleted papers must not stay readable in free database pages.
            db.execute("PRAGMA secure_delete=ON")
            if db.execute("PRAGMA user_version").fetchone()[0] < VERSION:
                db.executescript(
                    f"BEGIN IMMEDIATE;{SCHEMA}PRAGMA user_version={VERSION};COMMIT;"
                )
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    # Reading

    @staticmethod
    def _paper(db, paper, ready=True):
        row = db.execute("SELECT * FROM papers WHERE id=?", (paper,)).fetchone()
        if row is None:
            raise KGECError("Paper not found")
        if ready and row["source"] is None:
            raise KGECError("This paper is still waiting for its file")
        return row

    @staticmethod
    def _head(db, paper):
        return db.execute(
            "SELECT coalesce(max(seq), 0) FROM revisions WHERE paper=?", (paper,)
        ).fetchone()[0]

    @staticmethod
    def _state(db, paper, seq):
        """Paragraphs changed up to one revision, as {id: (text, revision)}."""
        return {
            r["paragraph"]: (r["text"], r["last"])
            for r in db.execute(
                "SELECT paragraph, text, max(seq) AS last FROM revisions "
                "WHERE paper=? AND seq<=? GROUP BY paragraph",
                (paper, seq),
            )
        }

    @staticmethod
    def _layout(row, state):
        """Blocks in reading order, with their current text, after joins and splits.

        Joins and splits are ordinary revisions, so pins and restore cover them. A
        paragraph joined into another one has empty text. The second half of a split
        gets the ID of the first half plus "+1", "+2" and so on.
        """
        children = {}
        for key in state:
            parent, mark, n = key.rpartition("+")
            if mark:
                children.setdefault(parent, []).append((int(n), key))

        def walk(block):
            text = state.get(block["id"], (block["text"], 0))[0]
            if text:
                yield {**block, "text": text}
            # The newest split is nearest to the paragraph that was cut.
            for _, key in sorted(children.get(block["id"], ()), reverse=True):
                yield from walk({**block, "id": key})

        return [b for block in json.loads(row["blocks"]) for b in walk(block)]

    @staticmethod
    def _editable(block):
        # A PDF is rebuilt from its text, so its headings are plain text too.
        return block["kind"] == "prose" or (
            block["kind"] == "section" and block["format"] == "pdf"
        )

    def _block(self, row, paragraph, state, editable=False):
        for block in self._layout(row, state):
            if block["id"] == paragraph:
                if editable and not self._editable(block):
                    raise KGECError(f"A {block['kind']} block cannot be edited here")
                return block
        if paragraph in state or paragraph in {
            b["id"] for b in json.loads(row["blocks"])
        }:
            raise KGECError("This paragraph was joined or split. Load the paper again.")
        raise KGECError("Paragraph not found")

    def _verify(self, db, row):
        """Detect damaged or hand-edited history before anything is built from it."""
        prev = self._genesis(row)
        if digest(row["source"]) != row["sha"]:
            raise KGECError("The stored source file is damaged")
        rows = db.execute(
            "SELECT * FROM revisions WHERE paper=? ORDER BY seq", (row["id"],)
        )
        for n, r in enumerate(rows, 1):
            if r["seq"] != n or r["prev"] != prev or r["hash"] != _link(r, prev):
                raise KGECError("The stored edit history is damaged")
            prev = r["hash"]

    @staticmethod
    def _genesis(row):
        return fingerprint([row["id"], row["sha"], digest(row["blocks"])])

    def list(self):
        with self._db() as db:
            return [
                {
                    "paper": r["id"],
                    "title": r["title"],
                    "created": r["created"],
                    "format": r["format"],
                    "status": "ready" if r["format"] else "waiting for upload",
                    "revision": self._head(db, r["id"]),
                }
                for r in db.execute(
                    "SELECT id, title, created, format FROM papers ORDER BY created"
                )
            ]

    @staticmethod
    def _parts(block, state):
        """Pages that an untouched paragraph was joined from, and where to undo it."""
        if block["id"] in state:
            return []
        return [{"page": p["page"], "at": p["at"]} for p in block.get("joined", ())]

    def find(self, paper):
        with self._db() as db:
            row = self._paper(db, paper, ready=False)
        return {"paper": paper, "title": row["title"], "format": row["format"]}

    def document(self, paper):
        """The whole paper with full text, for the author's editing page."""
        found = self.find(paper)
        if found["format"] is None:
            return found
        return self.outline(paper, 0, 2 * MAX_PARAGRAPHS, full=True)

    def outline(self, paper, start=0, limit=100, full=False):
        if start < 0 or not (1 <= limit <= 500 or full):
            raise KGECError("Use a start of 0 or more and a limit from 1 to 500")
        with self._db() as db:
            row = self._paper(db, paper)
            head = self._head(db, paper)
            rules = self._rules(db, paper)
            state = self._state(db, paper, head)
            pins = [
                dict(r)
                for r in db.execute(
                    "SELECT name, seq AS revision, paragraph, created FROM pins "
                    "WHERE paper=? ORDER BY seq, created",
                    (paper,),
                )
            ]
            pending = [
                dict(r)
                for r in db.execute(
                    "SELECT id AS suggestion, paragraph FROM suggestions "
                    "WHERE paper=? AND status='pending'",
                    (paper,),
                )
            ]
        blocks = self._layout(row, state)
        pending = [p for p in pending if p["paragraph"] in {b["id"] for b in blocks}]
        shown = []
        for b in blocks[start : start + limit]:
            shown.append(
                {
                    "paragraph": b["id"],
                    "kind": b["kind"],
                    "editable": self._editable(b),
                    "page": b["page"],
                    **(
                        {"text": b["text"], "joined": self._parts(b, state)}
                        if full
                        else {"preview": one_line(b["text"])[:120]}
                    ),
                    "revision": state.get(b["id"], (None, 0))[1],
                }
            )
        end = start + len(shown)
        return {
            "paper": paper,
            "title": row["title"],
            "format": row["format"],
            "language": language.NAME if rules is not None else None,
            "export_formats": list(exports(row["format"])),
            "revision": head,
            "total": len(blocks),
            "next_start": end if end < len(blocks) else None,
            "paragraphs": shown,
            "pins": pins,
            "pending_suggestions": pending,
        }

    def paragraph(self, paper, paragraph):
        with self._db() as db:
            row = self._paper(db, paper)
            state = self._state(db, paper, self._head(db, paper))
            block = self._block(row, paragraph, state)
            history = [
                dict(r)
                for r in db.execute(
                    "SELECT seq AS revision, origin, created, text FROM revisions "
                    "WHERE paper=? AND paragraph=? ORDER BY seq",
                    (paper, paragraph),
                )
            ]
        source = {b["id"]: b["text"] for b in json.loads(row["blocks"])}
        # After a join or split, compare with the text as it was joined or split.
        original = source.get(paragraph, "")
        seen = {original: original}
        for r in history:
            if JOINED.fullmatch(r["origin"]):
                original = r["text"]
            elif r["origin"].startswith("restored from"):
                original = seen.get(r["text"], original)
            seen[r["text"]] = original
        return {
            "paper": paper,
            "paragraph": paragraph,
            "kind": block["kind"],
            "editable": self._editable(block),
            "text": block["text"],
            "revision": history[-1]["revision"] if history else 0,
            "original": original,
            "history": [r for r in reversed(history) if r["text"]][:20],
        }

    def check(self, paper, paragraph, text=None):
        """Compare a draft with the current text, or the current text with the source."""
        row = self.paragraph(paper, paragraph)
        if text is None:
            before, after = row["original"], row["text"]
        else:
            before, after = row["text"], self._clean(text)
        return {
            "paper": paper,
            "paragraph": paragraph,
            "compared_with": "original" if text is None else "current",
            "feedback": self._feedback(paper, paragraph, before, after),
        }

    # Creating

    def create(self, title):
        title = one_line(title)
        if not 1 <= len(title) <= 200:
            raise KGECError("Give the paper a title of up to 200 characters")
        paper = "p_" + secrets.token_hex(12)
        stale = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        with self._db(write=True) as db:
            db.execute(
                "DELETE FROM papers WHERE source IS NULL AND created<?", (stale,)
            )
            if db.execute("SELECT count(*) FROM papers").fetchone()[0] >= MAX_PAPERS:
                raise KGECError(f"The limit is {MAX_PAPERS} papers. Delete one first.")
            db.execute(
                "INSERT INTO papers(id, title, created) VALUES(?,?,?)",
                (paper, title, now()),
            )
        return {"paper": paper, "title": title}

    def upload(self, paper, filename, data):
        fmt = filename.rpartition(".")[2].lower()
        if fmt not in FORMATS:
            raise KGECError("Upload a PDF, Word, LaTeX, Markdown or text file")
        if not 0 < len(data) <= MAX_UPLOAD:
            raise KGECError(f"The file must be 1 byte to {MAX_UPLOAD // 10**6} MB")
        with self._db() as db:
            if self._paper(db, paper, ready=False)["source"] is not None:
                raise KGECError("This paper already has its file")
        blocks = isolated("parse", data, fmt=fmt)
        with self._db(write=True) as db:
            done = db.execute(
                "UPDATE papers SET format=?, sha=?, source=?, blocks=? "
                "WHERE id=? AND source IS NULL",
                (fmt, digest(data), data, json.dumps(blocks), paper),
            )
            if not done.rowcount:
                raise KGECError("This paper already has its file")
        return {
            "paper": paper,
            "format": fmt,
            "sha256": digest(data),
            "blocks": len(blocks),
            "editable": sum(b["kind"] == "prose" for b in blocks),
        }

    def delete(self, paper):
        with self._db(write=True) as db:
            self._paper(db, paper, ready=False)
            for table in (
                "revisions",
                "pins",
                "suggestions",
                "exports",
                "languages",
                "attempts",
                "reports",
                "styles",
            ):
                db.execute(f"DELETE FROM {table} WHERE paper=?", (paper,))
            db.execute("DELETE FROM papers WHERE id=?", (paper,))
        return {"deleted": paper}

    # Editing

    @staticmethod
    def _clean(text):
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            raise KGECError("Write some text. Removing a paragraph is not supported.")
        if len(text) > MAX_TEXT:
            raise KGECError(f"A paragraph can have up to {MAX_TEXT} characters")
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", text):
            raise KGECError("Remove control characters from the text")
        return text

    def _fits(self, row, state, changes):
        """Return changes that the source format can hold, or explain the problem."""
        if row["format"] in {"pdf", "docx"}:
            changes = {k: one_line(v) for k, v in changes.items()}
        if row["format"] != "pdf":
            edits = {k: text for k, (text, _) in state.items()} | changes
            isolated(
                "render",
                row["source"],
                blocks=json.loads(row["blocks"]),
                edits=edits,
                fmt=row["format"],
            )
        return changes

    def _append(self, db, row, changes, origin):
        last = db.execute(
            "SELECT seq, hash FROM revisions WHERE paper=? ORDER BY seq DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        seq, prev = last or (0, self._genesis(row))
        if seq + len(changes) > MAX_REVISIONS:
            raise KGECError("This paper has reached its limit of saved edits")
        for paragraph, text in changes.items():
            seq += 1
            r = {
                "seq": seq,
                "paragraph": paragraph,
                "text": text,
                "origin": origin if isinstance(origin, str) else origin[paragraph],
                "created": now(),
            }
            link = _link(r, prev)
            db.execute(
                "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)",
                (row["id"], *r.values(), prev, link),
            )
            prev = link
        return seq

    def _change(self, paper, prepare, origin, finish=None):
        """Validate outside the write lock, then save only if nothing moved meanwhile."""
        for _ in range(3):
            with self._db() as db:
                row = self._paper(db, paper)
                head = self._head(db, paper)
                state = self._state(db, paper, head)
                changes = prepare(db, row, state)
            changes = self._fits(row, state, changes) if changes else {}
            with self._db(write=True) as db:
                self._paper(db, paper)
                if self._head(db, paper) != head:
                    continue
                if finish:
                    finish(db)
                return self._append(db, row, changes, origin), row, state, changes
        raise KGECError("The paper is being edited elsewhere. Try again.")

    def _current(self, row, state, paragraph, expected):
        text = self._block(row, paragraph, state, editable=True)["text"]
        if state.get(paragraph, (None, 0))[1] != expected:
            raise KGECError("This paragraph changed after you opened it. Load it again.")
        return text

    def save(
        self, paper, paragraph, text, expected_revision, origin="author", finish=None
    ):
        text = self._clean(text)

        def prepare(db, row, state):
            current = self._current(row, state, paragraph, expected_revision)
            return {} if text == current else {paragraph: text}

        _, row, state, changes = self._change(paper, prepare, origin, finish)
        before = self._block(row, paragraph, state)["text"]
        now_at = self.paragraph(paper, paragraph)
        return {
            "paper": paper,
            "paragraph": paragraph,
            "saved": bool(changes),
            "revision": now_at["revision"],
            "feedback": self._feedback(
                paper, paragraph, before, changes.get(paragraph, before)
            ),
        }

    def suggest(self, paper, paragraph, text, note="", intended_changes=()):
        """Keep proposed text beside the paper until the author decides.

        With the writing language on, text that breaks it goes back to the agent. After
        a few tries the author gets it anyway, with the open findings shown.
        """
        text = self._clean(text)
        note = one_line(note)[:500]
        with self._db() as db:
            row = self._paper(db, paper)
            state = self._state(db, paper, self._head(db, paper))
            current = self._block(row, paragraph, state, editable=True)["text"]
            rules = self._rules(db, paper)
        revision = state.get(paragraph, (None, 0))[1]
        text = self._fits(row, state, {paragraph: text})[paragraph]
        if text == current:
            raise KGECError("The suggestion is the same as the current text")
        problems = []
        if rules is not None:
            problems = language.meaning(paragraph, current, text, intended_changes)
            problems += language.check(paragraph, text, rules)
        if problems:
            failed = self._failed(paper, paragraph)
            if failed < language.TRIES:
                return {
                    "paper": paper,
                    "paragraph": paragraph,
                    "status": "needs changes",
                    "tries_left": language.TRIES - failed,
                    "feedback": problems,
                }
        key = "s_" + secrets.token_hex(12)
        with self._db(write=True) as db:
            self._paper(db, paper)
            db.execute(
                "DELETE FROM attempts WHERE paper=? AND paragraph=?", (paper, paragraph)
            )
            db.execute(
                "DELETE FROM suggestions WHERE paper=? AND paragraph=? "
                "AND status='pending'",
                (paper, paragraph),
            )
            db.execute(
                "INSERT INTO suggestions VALUES(?,?,?,?,?,?,?,'pending')",
                (key, paper, paragraph, revision, text, note, now()),
            )
        return {
            "suggestion": key,
            "paper": paper,
            "paragraph": paragraph,
            "status": "pending",
            "feedback": self._feedback(paper, paragraph, current, text),
        }

    def _failed(self, paper, paragraph):
        with self._db(write=True) as db:
            self._paper(db, paper)
            return db.execute(
                "INSERT INTO attempts VALUES(?,?,1) ON CONFLICT(paper, paragraph) "
                "DO UPDATE SET failed=failed+1 RETURNING failed",
                (paper, paragraph),
            ).fetchone()[0]

    def suggestion(self, key):
        with self._db() as db:
            row = db.execute("SELECT * FROM suggestions WHERE id=?", (key,)).fetchone()
        if row is None:
            raise KGECError("This suggestion was replaced or removed")
        current = self.paragraph(row["paper"], row["paragraph"])
        return {
            **dict(row),
            "suggestion": key,
            "current": current["text"],
            "stale": current["revision"] != row["base"],
            "feedback": self._feedback(
                row["paper"], row["paragraph"], current["text"], row["text"]
            ),
        }

    def decide(self, key, accept, text=None):
        """Only the author's own click or API call should reach this method."""
        item = self.suggestion(key)

        def close(db):
            done = db.execute(
                "UPDATE suggestions SET status=? WHERE id=? AND status='pending'",
                ("accepted" if accept else "declined", key),
            )
            if not done.rowcount:
                raise KGECError("This suggestion was already decided")

        if not accept:
            with self._db(write=True) as db:
                close(db)
            return {"suggestion": key, "status": "declined"}
        text = item["text"] if text is None else self._clean(text)
        same = text == item["text"]
        saved = self.save(
            item["paper"],
            item["paragraph"],
            text,
            item["base"],
            ACCEPTED if same else EDITED,
            close,
        )
        return {"suggestion": key, "status": "accepted", **saved}

    # Repairing paragraphs that a PDF broke. Only the author's own action gets here.

    @staticmethod
    def _rebuilt(row):
        if row["format"] != "pdf":
            raise KGECError(
                "Only papers from a PDF can be joined or split here. In other formats, "
                "change the paragraphs in your own file."
            )

    def join(self, paper, paragraph, following, expected_revision, following_revision):
        """Move a later paragraph's text to the end of this one."""

        def prepare(db, row, state):
            self._rebuilt(row)
            first = self._current(row, state, paragraph, expected_revision)
            second = self._current(row, state, following, following_revision)
            order = [b["id"] for b in self._layout(row, state) if b["kind"] == "prose"]
            if not {paragraph, following} <= set(order):
                raise KGECError("Only two body paragraphs can be joined")
            if order.index(following) <= order.index(paragraph):
                raise KGECError("Join a paragraph with one that comes after it")
            # A word cut at the end of a line keeps its hyphen in the PDF.
            cut = re.search(r"[^\W\d_]-$", first) and second[:1].islower()
            return {
                paragraph: self._clean(first[:-1] + second if cut else f"{first} {second}"),
                following: "",
            }

        self._change(
            paper,
            prepare,
            {paragraph: f"joined with {following}", following: f"joined into {paragraph}"},
        )
        return self.paragraph(paper, paragraph)

    def split(self, paper, paragraph, first, second, expected_revision):
        """Cut one paragraph in two. The two halves must hold exactly its saved text."""
        first, second = one_line(self._clean(first)), one_line(self._clean(second))
        origin = {}

        def prepare(db, row, state):
            self._rebuilt(row)
            text = self._current(row, state, paragraph, expected_revision)
            if "".join((first + second).split()) != "".join(text.split()):
                raise KGECError("Save your changes before you split this paragraph")
            if len(self._layout(row, state)) >= 2 * MAX_PARAGRAPHS:
                raise KGECError("This paper has too many paragraphs")
            used = [
                int(key.rpartition("+")[2])
                for key in state
                if key.rpartition("+")[0] == paragraph
            ]
            new = f"{paragraph}+{max(used, default=0) + 1}"
            origin.clear()
            origin.update(
                {paragraph: f"split with {new}", new: f"split from {paragraph}"}
            )
            return {paragraph: first, new: second}

        self._change(paper, prepare, origin)
        return {**self.paragraph(paper, paragraph), "new_paragraph": [*origin][1]}

    # Writing language

    @staticmethod
    def _rules(db, paper):
        """The approved terms when the language is on, or None when it is off."""
        row = db.execute(
            "SELECT terms FROM languages WHERE paper=? AND enabled", (paper,)
        ).fetchone()
        return json.loads(row["terms"]) if row else None

    def _feedback(self, paper, paragraph, before, after):
        result = review(paragraph, before, after)
        with self._db() as db:
            rules = self._rules(db, paper)
        if rules is not None:
            result += language.check(paragraph, after, rules)
            note = compare_style(style(self), after)
            if note:
                result.append(item(paragraph, "note", "author_style", note))
        return result

    def language(self, paper):
        with self._db() as db:
            self._paper(db, paper, ready=False)
            row = db.execute(
                "SELECT * FROM languages WHERE paper=?", (paper,)
            ).fetchone()
        terms = json.loads(row["terms"]) if row else {}
        proposed = row and row["proposed"]
        return {
            "paper": paper,
            "enabled": bool(row and row["enabled"]),
            **language.guide(terms),
            "author_style": style(self),
            "proposed_terms": json.loads(proposed) if proposed else None,
        }

    def propose_language(self, paper, terms):
        """Keep an agent's term list aside. The author decides on the setup page."""
        proposed = json.dumps(language.parse_terms(terms))
        with self._db(write=True) as db:
            self._paper(db, paper, ready=False)
            db.execute(
                "INSERT INTO languages VALUES(?,0,'{}',?) ON CONFLICT(paper) "
                "DO UPDATE SET proposed=excluded.proposed",
                (paper, proposed),
            )
        return {"paper": paper, "proposed_terms": json.loads(proposed)}

    def set_language(self, paper, enabled, terms=None):
        """Only the author's own click or API call should reach this method."""
        kept = None if terms is None else json.dumps(language.parse_terms(terms))
        with self._db(write=True) as db:
            self._paper(db, paper, ready=False)
            db.execute(
                "INSERT INTO languages VALUES(?,?,coalesce(?,'{}'),NULL) "
                "ON CONFLICT(paper) DO UPDATE SET enabled=excluded.enabled, "
                "terms=coalesce(?, terms), proposed=NULL",
                (paper, bool(enabled), kept, kept),
            )
            db.execute("DELETE FROM attempts WHERE paper=?", (paper,))
        return self.language(paper)

    # Versions

    def pin(self, paper, name, paragraph=None):
        name = one_line(name)
        if not 1 <= len(name) <= 80 or name.lower() == ORIGINAL:
            raise KGECError(f'Use a name of up to 80 characters, not "{ORIGINAL}"')
        with self._db(write=True) as db:
            row = self._paper(db, paper)
            head = self._head(db, paper)
            if paragraph is not None:
                self._block(row, paragraph, self._state(db, paper, head))
            used = [
                r["name"]
                for r in db.execute("SELECT name FROM pins WHERE paper=?", (paper,))
            ]
            if name in used:
                raise KGECError("That name is already pinned. Pins never change.")
            if len(used) >= MAX_PINS:
                raise KGECError(f"The limit is {MAX_PINS} pinned versions")
            db.execute(
                "INSERT INTO pins VALUES(?,?,?,?,?)",
                (paper, name, head, paragraph, now()),
            )
        return {"paper": paper, "pin": name, "revision": head, "paragraph": paragraph}

    def _version(self, db, paper, pin, revision):
        """Resolve a pin name or revision number to (revision, paragraph or None)."""
        if (pin is None) == (revision is None):
            raise KGECError("Give either a pin name or a revision number")
        if pin is not None:
            if one_line(pin).lower() == ORIGINAL:
                return 0, None
            row = db.execute(
                "SELECT seq, paragraph FROM pins WHERE paper=? AND name=?",
                (paper, one_line(pin)),
            ).fetchone()
            if row is None:
                raise KGECError("Pinned version not found")
            return row["seq"], row["paragraph"]
        if not 0 <= revision <= self._head(db, paper):
            raise KGECError("Revision not found")
        return revision, None

    @staticmethod
    def _together(db, paper, target, source, then, state):
        """Paragraphs to restore with this one, so that a join or split loses no text."""
        links = {}
        for r in db.execute(
            "SELECT paragraph, origin FROM revisions WHERE paper=? "
            "AND (origin LIKE 'joined %' OR origin LIKE 'split %')",
            (paper,),
        ):
            other = JOINED.fullmatch(r["origin"])[1]
            links.setdefault(r["paragraph"], set()).add(other)
            links.setdefault(other, set()).add(r["paragraph"])
        group, queue = {target}, [target]
        while queue:
            for key in links.get(queue.pop(), set()) - group:
                group.add(key)
                queue.append(key)

        def shown(version):
            return {k for k in group if version.get(k, (source.get(k, ""),))[0]}

        return {target} if shown(then) == shown(state) else group

    def compare(self, paper, pin, other=None):
        """List paragraphs that differ between a pin and another pin or the saved text."""
        with self._db() as db:
            row = self._paper(db, paper)
            sides = []
            for name in (pin, other):
                seq = (
                    self._head(db, paper)
                    if name is None
                    else self._version(db, paper, name, None)[0]
                )
                sides.append(self._layout(row, self._state(db, paper, seq)))
        old, new = ({b["id"]: b["text"] for b in side} for side in sides)
        order = [b["id"] for b in json.loads(row["blocks"])]
        place = {key: i for i, key in enumerate(order)}
        keys = sorted(old.keys() | new.keys(), key=lambda k: place[k.partition("+")[0]])
        return {
            "paper": paper,
            "before": pin,
            "after": other,
            "changes": [
                {"paragraph": k, "before": old.get(k, ""), "after": new.get(k, "")}
                for k in keys
                if old.get(k) != new.get(k)
            ],
        }

    def restore(self, paper, pin=None, revision=None, paragraph=None):
        """Bring earlier text back as new revisions. Nothing in the history is lost."""
        found = {}

        def prepare(db, row, state):
            self._verify(db, row)
            seq, only = self._version(db, paper, pin, revision)
            if only and paragraph and only != paragraph:
                raise KGECError("That pin holds a different paragraph")
            target = paragraph or only
            blocks = {b["id"]: b for b in json.loads(row["blocks"])}
            source = {k: b["text"] for k, b in blocks.items()}
            then = self._state(db, paper, seq)
            targets = None
            if target:
                root = blocks.get(target.partition("+")[0])
                if root is None or not (target in source or target in state):
                    raise KGECError("Paragraph not found")
                if not self._editable(root):
                    raise KGECError(f"A {root['kind']} block cannot be edited here")
                targets = self._together(db, paper, target, source, then, state)
            found.update(before=self._head(db, paper), version=seq)
            result = {}
            for key, (text, _) in state.items():
                old = then[key][0] if key in then else source.get(key, "")
                if text != old and (targets is None or key in targets):
                    result[key] = old
            return result

        head, _, _, changes = self._change(
            paper, prepare, f"restored from {pin or f'revision {revision}'}"
        )
        return {
            "paper": paper,
            "restored_from_revision": found["version"],
            "previous_revision": found["before"],
            "revision": head,
            "paragraphs": list(changes),
        }

    # Exporting

    def export(self, paper, fmt=None, pin=None):
        """Build one file from text the author saved or accepted, with no reviewer."""
        with self._db() as db:
            row = self._paper(db, paper)
            self._verify(db, row)
            seq, only = (
                (self._head(db, paper), None)
                if pin is None
                else self._version(db, paper, pin, None)
            )
            if only:
                raise KGECError("That pin holds one paragraph. Pin the whole paper.")
            state = self._state(db, paper, seq)
        edits = {k: text for k, (text, _) in state.items() if text}
        blocks = json.loads(row["blocks"])
        if row["format"] == "pdf":
            blocks = self._layout(row, state)
        fmt = (fmt or exports(row["format"])[0]).lower().lstrip(".")
        data = isolated(
            "render",
            row["source"],
            blocks=blocks,
            edits=edits,
            fmt=fmt,
        )
        slug = re.sub(r"[^a-z0-9]+", "-", row["title"].lower()).strip("-")[:60]
        name = f"{slug or 'paper'}-{APPROVAL.replace(' ', '-')}.{fmt}"
        key = "e_" + secrets.token_hex(12)
        with self._db(write=True) as db:
            self._paper(db, paper)
            db.execute(
                "INSERT INTO exports VALUES(?,?,?,?,?,?,?)",
                (key, paper, seq, name, digest(data), now(), data),
            )
            # Keep each export's record, but only the newest files.
            db.execute(
                "UPDATE exports SET data=NULL WHERE paper=? AND id NOT IN (SELECT id "
                "FROM exports WHERE paper=? ORDER BY rowid DESC LIMIT ?)",
                (paper, paper, KEPT_EXPORTS),
            )
        result = {
            "export": key,
            "paper": paper,
            "revision": seq,
            "format": fmt,
            "filename": name,
            "sha256": digest(data),
            "approval": APPROVAL,
            "independently_reviewed": False,
            "edited_paragraphs": len(edits),
        }
        if row["format"] == "pdf":
            result["note"] = (
                "Rebuilt from the PDF's text. The original layout and figures are not "
                "included, and tables and equations are plain text. Page numbers and "
                "repeated page headers are left out."
            )
        return result

    def exported(self, key):
        with self._db() as db:
            row = db.execute("SELECT * FROM exports WHERE id=?", (key,)).fetchone()
        if row is None or row["data"] is None:
            raise KGECError("This file is no longer available. Export it again.")
        return row["name"], row["data"]
