"""Local two-person annotation before a writing project is initialized."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import get_args
from uuid import uuid4

from .evidence import Index
from .graph import Graph, ingest, review_annotations, verify_source
from .research import extract, fragment, targets
from .schemas import Category, Evidence, Strict, Text, check
from .science import SENTENCE, parse, unique_offset
from .semantics import compare, frame
from .util import KGECError, digest, fingerprint, load, now, save


class Selection(Strict):
    quote: Text
    category: Text
    evidence: list[Evidence]


def verify_bundle(folder, source, access):
    folder = Path(folder)
    receipt = load(folder / "receipt.json")
    record = receipt["record"]
    if (
        receipt["mac"] != access.tag("annotations", record)
        or record["accounts"] != access.names
    ):
        raise KGECError("Invalid annotation receipt")
    for filename, expected in record["files"].items():
        if digest((folder / filename).read_bytes()) != expected:
            raise KGECError("Changed annotation artifact")
    graph = Graph.read(folder / "graph.json")
    verify_source(graph, source)
    return graph


class Desk:
    def __init__(
        self,
        source,
        directory,
        access,
        max_spans=1000,
        max_chars=140000,
        *,
        encoder=None,
        library=None,
    ):
        self.src, self.root, self.access = Path(source), Path(directory), access
        self.limit = max_chars
        self.g = ingest(self.src)
        self.blocks = {b["id"]: b["text"] for b in self.g.spans if b["text"].strip()}
        self.keys = [n["id"] for n in targets(self.g)]
        if not self.keys or len(self.keys) > max_spans:
            raise KGECError("No reviewable prose or paragraph budget exceeded")
        self.index = Index(self.g, encoder)
        self.library = library
        if library:
            library.prepare(self.g, encoder)
        self.suggestions = extract(self.g)["annotations"]
        self.binding = fingerprint(
            [self.g.hash, self.suggestions, access.names, str(self.root.resolve())]
        )
        if encoder or library:
            self.binding = fingerprint(
                [
                    self.binding,
                    encoder.identity if encoder else None,
                    library.identity if library else None,
                ]
            )
        if self.root.resolve() in access.path.parents:
            raise KGECError("Keep credentials outside annotation projects")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_mode & 0o077:
            raise KGECError("Use a private annotation directory")
        self.version = max(
            (int(p.stem) for p in self.root.glob("*.json") if p.stem.isdigit()),
            default=0,
        )
        self.data = {}
        if not self.path(0).exists():
            if any(self.root.iterdir()):
                raise KGECError("Choose a fresh annotation directory")
            self.store(0, {})
        record = load(self.path(self.version))
        if record["mac"] != self.tag(self.version, record["entries"]):
            raise KGECError("Changed source, accounts or annotation checkpoint")
        self.data = record["entries"]

    def path(self, v):
        return self.root / f"{v:08d}.json"

    def tag(self, v, data):
        return self.access.tag("desk", [self.binding, v, data])

    def store(self, v, data):
        save(self.path(v), {"entries": data, "mac": self.tag(v, data)})

    def options(self, key):
        text = self.blocks[key]
        if len(text) > self.limit:
            raise KGECError("Paragraph exceeds budget")
        suggestions = {
            x["quote"]: x for x in self.suggestions.get(key, {}).get("claims", [])
        }
        options = []
        for m in SENTENCE.finditer(text):
            quote = m.group()
            if fragment(text, m.start(), quote) or text.find(quote) != text.rfind(
                quote
            ):
                continue
            item = suggestions.get(quote, {})
            options.append(
                {
                    "quote": quote,
                    "category": "measurement"
                    if item.get("fact")
                    else item.get("category", "manual"),
                    "start": m.start(),
                    "end": m.end(),
                }
            )
        return options

    def select(self, key, rows):
        check(list[Selection], rows)
        options = {o["quote"]: o for o in self.options(key)}
        if not rows or len({c["quote"] for c in rows}) != len(rows):
            raise KGECError("Choose distinct sentences")
        claims = []
        for row in rows:
            quote = row["quote"]
            if quote not in options:
                raise KGECError("Select a complete unique source sentence")
            evidence = row["evidence"]
            if not evidence or len(set(map(fingerprint, evidence))) != len(evidence):
                raise KGECError("Provide distinct evidence for each claim")
            for e in evidence:
                if e["span"] == key or e["span"] not in self.blocks:
                    raise KGECError("Choose another block for evidence")
                unique_offset(self.blocks[e["span"]], e["quote"])
            claim = {"quote": quote, "assertion": quote, "evidence": deepcopy(evidence)}
            fact = parse(quote)
            if fact and row["category"] == "measurement":
                claim["fact"] = fact[0]
            elif not fact and row["category"] in get_args(Category):
                claim["category"] = row["category"]
            else:
                raise KGECError("Invalid category or altered measurement")
            claims.append(claim)
        claims.sort(key=lambda c: options[c["quote"]]["start"])
        return {
            "claims": claims,
            "tags": [
                {"type": c["category"], "quote": c["quote"]}
                for c in claims
                if c.get("category") in {"definition", "limitation", "hypothesis"}
            ],
            "role": "results" if any("fact" in c for c in claims) else "discussion",
        }

    def export(self, data):
        rows = {
            k: data[k]["annotation"]
            for k in self.keys
            if data.get(k, {}).get("status") == "accepted"
        }
        if not rows or any(
            r["status"] in ("submitted", "returned") for r in data.values()
        ):
            raise KGECError("Resolve open decisions and approve at least one paragraph")
        approved = review_annotations(self.src, rows, self.access.names["technical"])
        graph = ingest(self.src, approved)
        summary = {
            "schema": "KGEC-annotations-3.12",
            "source_sha256": self.g.raw["source_sha256"],
            "accepted": len(rows),
            "retained": len(self.g.spans) - len(rows),
            "unseen": len(self.keys) - len(data),
            "skipped": sum(r["status"] == "skipped" for r in data.values()),
            "claims": sum(len(a["claims"]) for a in rows.values()),
            "version": self.version,
        }
        folder = "graph-" + uuid4().hex[:12]
        with TemporaryDirectory(dir=self.root) as tmp:
            files = {}
            for name, obj in [
                ("graph.json", graph.raw),
                ("summary.json", summary),
                ("decisions.json", data),
            ]:
                path = Path(tmp) / name
                save(path, obj)
                files[name] = digest(path.read_bytes())
            record = {"accounts": self.access.names, "files": files}
            save(
                Path(tmp) / "receipt.json",
                {"record": record, "mac": self.access.tag("annotations", record)},
            )
            Path(tmp).rename(self.root / folder)
        return folder

    def run(self, q, *, session=None):
        role = self.access.role(session)
        action, key = q["action"], q["key"]
        if (
            key not in self.keys
            or q["version"] != self.version
            or self.path(self.version + 1).exists()
        ):
            raise KGECError("Invalid paragraph or stale tab. Reload the project.")
        verify_source(self.g, self.src)
        data = deepcopy(self.data)
        entry = data.get(key, {})
        extra = {}
        if role == "author" and action in ("select", "skip"):
            entry = {
                "status": "skipped",
                "author": self.access.names[role],
                "submitted_at": now(),
            }
            if action == "select":
                entry.update(
                    status="submitted", annotation=self.select(key, q["claims"])
                )
            data[key] = entry
        elif role == "technical" and action in ("accept", "return"):
            if (
                entry.get("status") != "submitted"
                or not isinstance(q.get("reason"), str)
                or not q["reason"].strip()
            ):
                raise KGECError("A submitted paragraph and review reason are required")
            entry.update(
                status="accepted" if action == "accept" else "returned",
                reason=q["reason"],
                reviewer=self.access.names[role],
                reviewed_at=now(),
            )
        elif role == "author" and action == "export":
            extra["exported"] = self.export(data)
        elif action != "view":
            raise KGECError("Action unavailable for this role")
        options = self.options(key)
        for option in options:
            option["frame"] = frame(option["quote"])
            if self.library:
                option.update(self.library.ground(key, option["quote"], 3))
            if role == "author":
                option["candidates"] = self.index.search(key, option["quote"])
        checks = [
            [
                {
                    "span": e["span"],
                    "flags": compare(frame(c["quote"]), frame(e["quote"])),
                }
                for e in c["evidence"]
            ]
            for c in entry.get("annotation", {}).get("claims", [])
        ]
        if data != self.data:
            self.store(self.version + 1, data)
            self.version += 1
            self.data = data
        return {
            "desk": True,
            "name": self.src.name,
            "key": key,
            "version": self.version,
            "role": role,
            "account": self.access.names[role],
            "options": options,
            "checks": checks,
            "entry": deepcopy(entry),
            "categories": get_args(Category),
            "blocks": self.blocks,
            "nav": [
                {
                    "key": k,
                    "status": data.get(k, {}).get("status", "unseen"),
                    "proposals": len(self.suggestions.get(k, {}).get("claims", [])),
                }
                for k in self.keys
            ],
            **extra,
        }
