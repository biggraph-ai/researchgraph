"""Opt-in public search, offline DOI resolution and abstract inspection."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from .evidence import Ranker
from .neural import Encoder
from .semantics import frame
from .util import KGECError, digest, fingerprint, load

ENDPOINT = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
SCHEMA = "KGEC-library-3.14"


def doi(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"10\.[0-9]{4,9}/[-._;()/:a-zA-Z0-9]{1,250}", value
    ):
        raise KGECError("Expected a bare DOI")
    return value.lower()


class Library:
    def __init__(self, data, references=None):
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("works"), list)
            or len(data["works"]) > 200
        ):
            raise KGECError("Expected at most 200 literature records")
        self.identity = {
            "library_sha256": fingerprint(data),
            "references_sha256": fingerprint(references)
            if references is not None
            else None,
        }
        if set(data) != {"works"}:
            unsigned = {k: v for k, v in data.items() if k != "snapshot_hash"}
            if (
                set(unsigned) != {"schema", "provider", "query", "limit", "works"}
                or data.get("schema") != SCHEMA
                or data.get("provider") != "Europe PMC"
                or data.get("snapshot_hash") != fingerprint(unsigned)
            ):
                raise KGECError("Invalid literature snapshot")
            self.identity["provider"] = data["provider"]
        self.works = {}
        size = 0
        for work in data["works"]:
            if (
                not isinstance(work, dict)
                or set(work)
                - {"doi", "title", "abstract", "year", "authors", "id", "source"}
                or not all(isinstance(v, str) for v in work.values())
                or not work.get("title", "").strip()
            ):
                raise KGECError("Invalid literature record")
            key = doi(work.get("doi"))
            size += sum(map(len, work.values()))
            if (
                key in self.works
                or size > 1000000
                or len(work.get("abstract", "")) > 30000
            ):
                raise KGECError("Duplicate DOI or oversized literature record")
            self.works[key] = {**work, "doi": key}
        self.keys = {}
        self.source = None
        if references is not None:
            if (
                not isinstance(references, dict)
                or set(references) != {"keys", "source_sha256"}
                or not isinstance(references["keys"], dict)
                or not isinstance(references["source_sha256"], str)
            ):
                raise KGECError("Invalid reference map")
            self.source = references["source_sha256"]
            self.keys = {k: doi(v) for k, v in references["keys"].items()}

    def prepare(self, g, encoder):
        if self.source is not None and self.source != g.raw["source_sha256"]:
            raise KGECError("Reference map belongs to another manuscript version")
        self.graph = g
        self.index = Ranker(
            [
                {"id": k, "text": w.get("abstract", ""), "kind": "prose"}
                for k, w in self.works.items()
            ],
            encoder,
            external=True,
        )

    def ground(self, sid, quote, limit):
        block = self.graph.nodes[sid]
        offset = block["text"].index(quote)
        keys = list(frame(quote)["citations"])
        for mark in block.get("marks", []):
            if (
                mark["kind"] == "citation"
                and offset <= mark["start"]
                and mark["end"] <= offset + len(quote)
            ):
                keys.extend(mark["keys"])
        best = {}
        for hit in self.index.rank(None, quote):
            key = hit.pop("span")
            if key not in best:
                hit["abstract_sha256"] = digest(self.works[key]["abstract"])
                best[key] = hit

        def entry(key):
            work = self.works.get(key, {})
            status = (
                "UNMAPPED"
                if not key
                else "MISSING_RECORD"
                if not work
                else "METADATA_ONLY"
                if not work.get("abstract", "").strip()
                else "CANDIDATE"
                if key in best
                else "NO_MATCH"
            )
            return {
                "doi": key,
                "title": work.get("title"),
                "status": status,
                "passage": best.get(key),
            }

        citations = [{"key": k, **entry(self.keys.get(k))} for k in dict.fromkeys(keys)]
        cited = {c["doi"] for c in citations}
        discovery = [entry(k) for k in best if k not in cited][:limit]
        return {"citations": citations, "discovery": discovery}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise KGECError("Unexpected literature redirect")


def request(params):
    with build_opener(NoRedirect()).open(
        ENDPOINT + urlencode(params), timeout=30
    ) as response:
        raw = response.read(5000001)
    if len(raw) > 5000000:
        raise KGECError("Literature response too large")
    return json.loads(raw)


class Plain(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def clean(value):
    parser = Plain()
    parser.feed(value or "")
    parser.close()
    return " ".join("".join(parser.parts).split())


def fetch(query, allowed=False, limit=20):
    if (
        allowed is not True
        or not query.strip()
        or len(query) > 1000
        or not 1 <= limit <= 100
    ):
        raise KGECError(
            "Provide --allow-network, a search query up to 1000 characters and a limit from 1 to 100"
        )
    response = request(
        {"query": query, "format": "json", "resultType": "core", "pageSize": limit}
    )
    records = response.get("resultList") if isinstance(response, dict) else None
    if (
        not isinstance(records, dict)
        or not isinstance(records.get("result"), list)
        or len(records["result"]) > limit
    ):
        raise KGECError("Unexpected Europe PMC response")
    works = []
    for row in records["result"]:
        if not isinstance(row, dict):
            raise KGECError("Invalid Europe PMC record")
        if row.get("doi"):
            works.append(
                {
                    "doi": doi(row["doi"]),
                    "title": clean(row.get("title")),
                    "abstract": clean(row.get("abstractText")),
                    "authors": row.get("authorString") or "",
                    "year": row.get("pubYear") or "",
                    "id": row.get("id") or "",
                    "source": row.get("source") or "",
                }
            )
    data = {
        "schema": SCHEMA,
        "provider": "Europe PMC",
        "query": query,
        "limit": limit,
        "works": works,
    }
    data["snapshot_hash"] = fingerprint(data)
    Library(data)
    return data


def options(parser):
    for name in ("model", "library", "references"):
        parser.add_argument("--" + name)


def configure(args):
    if args.references and not args.library:
        raise KGECError("--references requires --library")
    return {
        "encoder": Encoder(args.model) if args.model else None,
        "library": Library(
            load(args.library), load(args.references) if args.references else None
        )
        if args.library
        else None,
    }


def reference_map(source, bib):
    from .ingestion import source_spans

    sha, _ = source_spans(source)
    _, items = source_spans(bib)
    if not items or items[0]["format"] != "bib":
        raise KGECError("Expected a BibTeX file")
    return {
        "source_sha256": sha,
        "keys": {
            item["keys"][0]: doi(item["fields"]["doi"])
            for item in items
            if item["fields"].get("doi")
        },
    }
