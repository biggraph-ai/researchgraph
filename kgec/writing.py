"""Local author drafts. Only the selected revision can enter patch review."""

from copy import deepcopy
from difflib import unified_diff
from html import escape
from uuid import uuid4

from . import compiler, guards, subgraphs, voice
from .providers import Replay
from .schemas import OutlineDraft, WritingSession, check
from .util import KGECError, compact, digest, fingerprint, now


def _sealed(data, key):
    return {**data, key: fingerprint(data)}


def _verify(data, key):
    if data[key] != fingerprint({k: v for k, v in data.items() if k != key}):
        raise KGECError("Writing history changed")


def _literal(value):
    """An indented Markdown code block, including any embedded newlines."""
    return "\n".join("    " + line for line in value.splitlines())


def _issues(base, text, failed):
    lines = []
    for key, label, extract in (
        ("citation_sequence", "citations", guards.citations),
        ("percentage_sequence", "percentages", guards.percentages),
        ("negative_sequence", "negative values", guards.negatives),
        ("numeric_sequence", "numbers", guards.numbers),
        ("identifier_sequence", "identifiers", guards.references),
    ):
        if key in failed:
            for name, value in (("Source", base), ("Draft", text)):
                lines.append(
                    f"{name} {label} · " + (", ".join(extract(value)) or "none")
                )
    tips = {
        "scientific_bindings": "Check which subject, comparison and conditions apply to each measurement.",
        "quantity_units": "Check each value and its unit together.",
        "multiple_measurements": "Keep sentences with several measurements intact.",
        "changed_from_source": "Keep the existing paragraph if no edit is needed.",
        "source_syntax": "Keep each citation, formula and formatted phrase exactly as written and in its original order. Use plain prose for everything else.",
    }
    lines.extend(tips[key] for key in failed if key in tips)
    lines.append("Failed checks · " + ", ".join(failed))
    return _literal("\n".join(lines))


class Workspace:
    def __init__(
        self,
        g,
        source,
        paragraph,
        author,
        *,
        outline=None,
        profile=None,
        exclude_document=None,
        max_chars=140000,
    ):
        self.g = g
        self.source = source
        self.p = paragraph
        self.author = author
        self.profile = {} if profile is None else profile
        self.exclude = exclude_document
        self.options = {"outline": outline, "max_chars": max_chars}

    def _context(self):
        subgraphs.validate(self.g, self.source, self.p, **self.options)
        if not self.author.strip() or self.author.strip() != self.author:
            raise KGECError("Provide an author ID without surrounding spaces")
        if self.profile:
            voice.validate_profile(self.profile, self.author)
        return {
            "author_id": self.author,
            "paragraph_id": self.p["paragraph_id"],
            "paragraph_hash": self.p["version_hash"],
            "source_sha256": self.p["source_sha256"],
            "profile_hash": self.profile.get("profile_hash"),
            "exclude_document": self.exclude,
        }

    def brief(self):
        self._context()
        return subgraphs.brief(
            self.g,
            self.source,
            self.p,
            profile=self.profile,
            exclude_document=self.exclude,
            **self.options,
        )

    def start(self):
        data = {
            "schema": "KGEC-writing-3.6",
            "session_id": digest(uuid4().hex),
            **self._context(),
            "revisions": [],
        }
        return check(WritingSession, _sealed(data, "session_hash"))

    def _paragraph(self, text):
        if (
            not text
            or text != text.strip()
            or len(text) > self.options["max_chars"]
            or len(text.splitlines()) != 1
            or any(ord(c) < 32 for c in text)
        ):
            raise KGECError(
                "Use one nonempty line of prose within the character limit, without surrounding spaces or control characters"
            )

    def validate(self, session):
        self.validate_history(session)
        if any(session[key] != v for key, v in self._context().items()):
            raise KGECError("Session author, paragraph or voice context changed")

    def validate_history(self, session):
        """Verify a saved revision chain without reopening the author's corpus."""
        check(WritingSession, session)
        _verify(session, "session_hash")
        parent = self._root(session)
        for i, row in enumerate(session["revisions"], 1):
            self._paragraph(row["text"])
            _verify(row, "revision_hash")
            if row["number"] != i or row["previous_hash"] != parent:
                raise KGECError("Broken writing history")
            parent = row["revision_hash"]

    @staticmethod
    def _root(session):
        return fingerprint(
            {k: v for k, v in session.items() if k not in {"revisions", "session_hash"}}
        )

    def draft(self, session, text):
        self.validate(session)
        self._paragraph(text)
        rows = session["revisions"]
        if rows and rows[-1]["text"] == text:
            raise KGECError("Draft is unchanged")
        parent = rows[-1]["revision_hash"] if rows else self._root(session)
        revision = _sealed(
            {
                "number": len(rows) + 1,
                "previous_hash": parent,
                "text": text,
                "created": now(),
            },
            "revision_hash",
        )
        data = deepcopy(session)
        data.pop("session_hash")
        data["revisions"].append(revision)
        return check(WritingSession, _sealed(data, "session_hash"))

    def export(self, session, number=None):
        self.validate(session)
        rows = session["revisions"]
        if number is None:
            number = len(rows)
        if not 1 <= number <= len(rows):
            raise KGECError("Choose an existing revision")
        return rows[number - 1]["text"]

    def _assessment(self, session):
        self.validate(session)
        if not session["revisions"]:
            raise KGECError("Write a draft first")
        text = session["revisions"][-1]["text"]
        candidate = "<p>" + escape(text, quote=False) + "</p>"
        sid = self.p["span"]
        claims = [self.g.nodes[c] for c in self.p["claims"]]
        if sid:
            span = self.g.nodes[sid]
            base = span["text"]
            ctx = self.g.editing_context(sid, self.options["max_chars"])
            checks, parsed = compiler.check_candidate(span, candidate, claims, ctx)
            checks["changed_from_source"] = compact(base) != compact(text)
        else:
            # Only direct obligations belong in a new paragraph, never prerequisites.
            base = " ".join(c.get("quote") or c["assertion"] for c in claims)
            checks, parsed = guards.test(base, candidate, claims)
        checks["exact_text"] = parsed == text
        return base, candidate, [key for key, passed in checks.items() if not passed]

    def feedback(self, session):
        base, _, failed = self._assessment(session)
        rows = session["revisions"]
        text = rows[-1]["text"]
        before = rows[-2]["text"] if len(rows) > 1 else base
        status = "Needs revision" if failed else "Ready for human review"
        lines = [
            f"# Draft {len(rows)} · {status}",
            "",
            "Check the evidence, scope and qualifications for each claim. These checks cannot establish semantic equivalence.",
            "",
            "## Changes since "
            + (
                "the previous draft"
                if len(rows) > 1
                else "the source or claim excerpts"
            ),
            "",
        ]
        diff = "\n".join(
            unified_diff(
                [before], [text], fromfile="before", tofile="draft", lineterm=""
            )
        )
        lines.extend([_literal(diff or "No changes"), ""])
        if failed:
            lines.extend(
                [
                    "## Checks to resolve",
                    "",
                    _issues(base, text, failed),
                    "",
                    "Compare the draft against the source figures, units, citations, conditions and required wording below.",
                    "",
                ]
            )
        if self.profile:
            comparison = voice.compare(self.profile, self.p["role"], before, text)
            terms = comparison["candidate_terms"]
            lines.extend(["## Optional style observations", ""])
            for term in terms["avoid"]:
                lines.extend(["Review this discouraged term", "", _literal(term), ""])
            for old, new in terms["alternatives"].items():
                lines.extend(
                    [
                        "Check whether the preferred term fits",
                        "",
                        _literal(old + " → " + new),
                        "",
                    ]
                )
            if comparison["reference_features"]:
                lines.extend(
                    ["| Measure | Draft | Role average |", "| --- | ---: | ---: |"]
                )
                for key in (
                    "mean_sentence_words",
                    "mean_word_length",
                    "hedge_rate",
                    "transition_rate",
                    "citation_rate",
                ):
                    lines.append(
                        f"| {key.replace('_', ' ')} | {comparison['candidate_features'][key]:.2f} | {comparison['reference_features'][key]:.2f} |"
                    )
                lines.extend(
                    ["", "Rates are per 100 words. These averages are descriptive.", ""]
                )
        return "\n".join(lines) + "\n" + self.brief()

    def submit(self, session):
        _, candidate, failed = self._assessment(session)
        if failed:
            raise KGECError("Resolve draft checks before review. Run write feedback.")
        row = session["revisions"][-1]
        origin = self.reference(session)
        sid = self.p["span"]
        if not sid:
            return check(
                OutlineDraft,
                {
                    "schema": "KGEC-outline-draft-3.6",
                    "status": "PENDING_REVIEW",
                    "writing": origin,
                    "source_sha256": self.p["source_sha256"],
                    "paragraph_id": self.p["paragraph_id"],
                    "claims": self.p["claims"],
                    "text": row["text"],
                },
            )
        provider = Replay({"candidates": {sid: {"html": candidate}}})
        plan = compiler.plan(
            self.g,
            self.source,
            provider,
            self.profile,
            target_span=sid,
            writing=origin,
            max_chars=self.options["max_chars"],
        )
        if len(plan["patches"]) != 1 or plan["patches"][0]["text"] != row["text"]:
            raise KGECError("The draft cannot be submitted unchanged")
        compiler.validate_plan(self.g, self.source, plan)
        return plan

    def reference(self, session):
        row = session["revisions"][-1]
        return {
            "author_id": self.author,
            "paragraph_hash": self.p["version_hash"],
            "session_hash": session["session_hash"],
            "revision_hash": row["revision_hash"],
            "number": row["number"],
            "text_sha256": digest(row["text"]),
        }
