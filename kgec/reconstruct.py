"""New documents from reviewed outline prose. Never evaluate author input as markup."""

import re
from io import BytesIO

from .ingestion import inventory
from .util import KGECError, atomic_write, digest


def blocks(plan):
    previous = None
    for spec, patch in zip(plan["outline"]["paragraphs"], plan["patches"], strict=True):
        section = spec["section"]
        if section != previous:
            yield True, section
            previous = section
        yield False, patch["text"]


def _word(rows):
    from docx import Document

    doc = Document()
    for heading, text in rows:
        if heading:
            doc.add_heading(text, level=1)
        else:
            doc.add_paragraph(text)
    out = BytesIO()
    doc.save(out)
    data = out.getvalue()
    actual = [(r["kind"] == "section", r["text"]) for r in inventory(data, "docx")]
    if actual != rows:
        raise KGECError("Word paragraph structure changed")
    return data


def _markdown(rows):
    from markdown_it import MarkdownIt

    encoded = []
    for heading, text in rows:
        # Escape active Markdown syntax while retaining ordinary numeric citations.
        plain = re.sub(r"([\\`*_{}<>!#~&|])", r"\\\1", text)
        plain = re.sub(r"\[(?!\d+(?:\s*[,–-]\s*\d+)*\])", r"\\[", plain)
        plain = plain.replace("](", r"]\(")
        plain = re.sub(r"^(\d{1,9})([.)])(?= )", r"\1\\\2", plain)
        plain = re.sub(r"^([+-])", r"\\\1", plain)
        encoded.append(("# " if heading else "") + plain)
    raw = "\n\n".join(encoded) + "\n"
    tokens = MarkdownIt("commonmark").parse(raw)
    actual = []
    for i, token in enumerate(tokens):
        if token.type == "inline":
            children = token.children or []
            if any(c.type != "text" for c in children):
                raise KGECError("Unsupported Markdown syntax")
            actual.append(
                (
                    tokens[i - 1].type == "heading_open",
                    "".join(c.content for c in children),
                )
            )
    if actual != rows or len(tokens) != 3 * len(rows):
        raise KGECError("Markdown paragraph structure changed")
    return raw.encode()


def _latex(rows):
    escape = {c: "\\" + c for c in "%$&#_{}"}
    escape.update(
        {
            "\\": r"\textbackslash{}",
            "~": r"\textasciitilde{}",
            "^": r"\textasciicircum{}",
            "<": r"\textless{}",
            ">": r"\textgreater{}",
        }
    )
    encoded = []
    for heading, text in rows:
        plain = "".join(escape.get(c, c) for c in text)
        encoded.append(r"\section*{" + plain + "}" if heading else plain)
    header = "\\documentclass{article}\n\\usepackage[T1]{fontenc}\n\\begin{document}"
    footer = r"\end{document}"
    data = ("\n\n".join([header, *encoded, footer]) + "\n").encode()
    if [r["text"] for r in inventory(data, "tex")] != [header, *encoded, footer]:
        raise KGECError("LaTeX paragraph structure changed")
    return data


def render(plan, output):
    rows = list(blocks(plan))
    if any(
        t != t.strip() or len(t.splitlines()) != 1 or any(ord(c) < 32 for c in t)
        for _, t in rows
    ):
        raise KGECError("Expected single-line sections and paragraphs")
    fmt = plan["format"]
    if fmt == "txt":
        data = ("\n\n".join(t for _, t in rows) + "\n").encode()
        if data.decode().splitlines()[::2] != [t for _, t in rows]:
            raise KGECError("Text round-trip failed")
    else:
        data = {"md": _markdown, "tex": _latex, "docx": _word}[fmt](rows)
    atomic_write(output, data)
    return {
        "format": fmt,
        "sha256": digest(data),
        "structure_verified": True,
        "sections": sum(h for h, _ in rows),
        "new_paragraphs": len(plan["patches"]),
    }
