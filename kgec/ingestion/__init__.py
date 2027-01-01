"""Source-bound adapters for KGEC 3.4. No includes or remote resources are read."""

import re
from collections import defaultdict
from pathlib import Path

from ..util import KGECError, digest, fingerprint


def markdown(text):
    from markdown_it import MarkdownIt

    parser = MarkdownIt("commonmark").enable("table")
    starts = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", text)), len(text)]
    spans = []
    for token in parser.parse(text):
        if token.level or token.map is None or token.nesting < 0:
            continue
        a, b = (starts[i] for i in token.map)
        raw = text[a:b].rstrip("\r\n")
        if not raw.strip():
            continue
        kind = {
            "heading_open": "section",
            "paragraph_open": "prose",
            "fence": "code",
            "code_block": "code",
            "table_open": "table",
        }.get(token.type, "protected")
        if kind == "prose":
            if re.match(r"!\[", raw):
                kind = "figure"
            elif re.search(r"[\x60$]|!?\[[^]]*\]\(|<[^>]+>|[*_]{1,2}\S", raw):
                kind = "protected"
        row = {"start": a, "end": a + len(raw), "text": raw, "kind": kind}
        if kind == "figure":
            alt = re.match(r"!\[([^\]]+)\]", raw)
            if alt:
                row["marks"] = [
                    {"kind": "caption", "start": alt.start(1), "end": alt.end(1)}
                ]
        if kind == "prose":
            for match in re.finditer(r"\[([^\]\n]*@[\w:./-]+[^\]\n]*)\]", raw):
                keys = re.findall(r"@([\w:./-]+)", match[1])
                row.setdefault("marks", []).append(
                    {
                        "kind": "citation",
                        "start": match.start(),
                        "end": match.end(),
                        "keys": keys,
                    }
                )
                row["kind"] = "protected"
        if kind == "section":
            row["level"] = int(token.tag[1:])
        spans.append(row)
    return spans


def bibtex(text):
    from bibtexparser.bparser import BibTexParser

    # Split only at entry boundaries and preserve original text, including nested fields.
    starts = list(re.finditer(r"(?m)^[ \t]*@([a-zA-Z]+)\s*[{(]", text))
    seen = set()
    rows = []
    for i, m in enumerate(starts):
        if m[1].lower() in {"comment", "preamble", "string"}:
            continue
        start = m.start()
        raw = text[
            start : starts[i + 1].start() if i + 1 < len(starts) else len(text)
        ].rstrip()
        parser = BibTexParser(ignore_nonstandard_types=False, interpolate_strings=False)
        entries = parser.parse(raw).entries
        if len(entries) != 1 or not entries[0].get("ID"):
            raise KGECError("Malformed BibTeX entry")
        key = entries[0]["ID"]
        if key in seen:
            raise KGECError("Duplicate bibliography key")
        seen.add(key)
        rows.append(
            {
                "start": start,
                "end": start + len(raw),
                "text": raw,
                "kind": "bibliography_entry",
                "keys": [key],
                "fields": {k: v for k, v in entries[0].items() if isinstance(v, str)},
            }
        )
    return rows


def inventory(data, suffix):
    fmt = suffix.lower().lstrip(".")
    if fmt == "pdf":
        from .pdf import pdf_blocks

        rows = pdf_blocks(data)
    elif fmt == "docx":
        from .word import word_blocks

        rows = word_blocks(data)
    elif fmt in {"txt", "md", "tex", "bib"}:
        text = data.decode("utf-8")
        if fmt == "tex":
            from .latex import latex_blocks

            rows = latex_blocks(text)
        elif fmt == "bib":
            rows = bibtex(text)
        elif fmt == "md":
            rows = markdown(text)
        else:
            rows = [
                {"start": m.start(), "end": m.end(), "text": m.group(), "kind": "prose"}
                for m in re.finditer(r"\S[\s\S]*?(?=\n\s*\n|\Z)", text)
            ]
    else:
        raise KGECError("Expected PDF, DOCX, UTF-8 TXT, Markdown, LaTeX or BibTeX")
    counts = defaultdict(int)
    protected_level = None
    for row in rows:
        title = row["text"].strip()
        if row["kind"] == "section":
            if protected_level and row["level"] <= protected_level:
                protected_level = None
            if fmt == "tex":
                title = re.sub(
                    r"^\\\w+\*?\s*(?:\[[^]]*\])?\{(.*)\}$",
                    r"\1",
                    title,
                    flags=re.DOTALL,
                )
            if fmt == "pdf":
                title = re.sub(r"^[.0-9]+\s+", "", title)
            if fmt == "md":
                title = title.splitlines()[0].strip("# ")
        if re.fullmatch(
            r"references|bibliography|acknowledg[e]?ments?|funding|author contributions?|conflicts? of interest|competing interests?|disclosures?",
            title,
            re.IGNORECASE,
        ):
            protected_level = row.get("level", 1)
        if protected_level and row["kind"] == "prose":
            row["kind"] = "protected"
        page = row.setdefault("page", 1)
        i = counts[page]
        counts[page] += 1
        row.update(format=fmt, id=f"b:{page:02d}:{i:02d}", block=i)
    return rows


def source_spans(path):
    p = Path(path)
    data = p.read_bytes()
    return digest(data), inventory(data, p.suffix)


def binding(items):
    return fingerprint(items)


def safe_candidate(span, text):
    if span["format"] == "tex":
        from .latex import BLANK, SPECIAL

        return not SPECIAL.search(text) and not BLANK.search(text)
    if span["format"] == "md":
        blocks = markdown(text)
        return (
            len(blocks) == 1
            and blocks[0]["kind"] == "prose"
            and blocks[0]["text"] == text
        )
    if span["format"] == "docx":
        return not re.search(r"[\x00-\x1f]", text)
    return True


def bibliography(g, path):
    if Path(path).suffix.lower() != ".bib":
        raise KGECError("Expected a BibTeX file")
    sha, items = source_spans(path)
    if not items or items[0]["format"] != "bib":
        raise KGECError("Expected a BibTeX file")
    entries = {i["keys"][0]: i["id"] for i in items}
    links = []
    used = set()
    for n in g.nodes.values():
        if n["type"] != "citation":
            continue
        for key in n["keys"]:
            links.append({"citation": n["id"], "key": key, "entry": entries.get(key)})
            used.add(key)
    return {
        "source_sha256": g.raw["source_sha256"],
        "bibliography_sha256": sha,
        "links": links,
        "missing": sorted(used - entries.keys()),
        "unused": sorted(entries.keys() - used),
    }
