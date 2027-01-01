"""Non-executing LaTeX AST inventory. Only plain body paragraphs are editable."""

import re

from pylatexenc import latexwalker as lw
from pylatexenc.macrospec import MacroSpec

from ..util import KGECError

HEADINGS = (
    "part",
    "chapter",
    "section",
    "subsection",
    "subsubsection",
    "paragraph",
    "subparagraph",
)
CITES = {
    "cite",
    "citep",
    "citet",
    "citealp",
    "citeauthor",
    "citeyear",
    "autocite",
    "parencite",
    "textcite",
    "nocite",
    "footcite",
}
REFS = {"ref", "eqref", "pageref", "autoref", "cref", "Cref", "vref"}
COMMANDS = {
    **dict.fromkeys(CITES, "citation"),
    **dict.fromkeys(REFS, "reference"),
    "label": "label",
    "caption": "caption",
    "bibitem": "bibliography_entry",
    "bibliography": "bibliography",
    "addbibresource": "bibliography",
}
ENVIRONMENTS = {
    **dict.fromkeys(
        (
            "equation",
            "align",
            "alignat",
            "gather",
            "multline",
            "displaymath",
            "math",
            "eqnarray",
        ),
        "equation",
    ),
    **dict.fromkeys(("proof", "theorem", "lemma", "corollary", "proposition"), "proof"),
    **dict.fromkeys(("verbatim", "lstlisting", "minted"), "code"),
    **dict.fromkeys(("table", "tabular", "tabularx", "longtable"), "table"),
    "figure": "figure",
    "thebibliography": "bibliography",
}
SPECIAL = re.compile(r"[\\{}$%#&_^~\x00-\x08\x0b\x0c\x0e-\x1f]")
BLANK = re.compile(r"\r?\n[ \t]*\r?\n")


def parse(text):
    context = lw.get_default_latex_context_db()
    specs = [MacroSpec(name, "*[[{" if name in CITES else "*[{") for name in COMMANDS]
    specs.extend(MacroSpec(name, "*[{") for name in HEADINGS)
    context.add_context_category("kgec", macros=specs, prepend=True)
    try:
        nodes, _, length = lw.LatexWalker(
            text, latex_context=context, tolerant_parsing=False
        ).get_latex_nodes()
    except (lw.LatexWalkerError, IndexError, RecursionError, ValueError) as exc:
        raise KGECError("Malformed or unsupported LaTeX") from exc
    if length != len(text):
        raise KGECError("Incomplete LaTeX parse")
    return nodes


def marks(nodes, base):
    for n in nodes:
        if isinstance(n, lw.LatexMathNode):
            yield {
                "kind": "equation",
                "start": n.pos - base,
                "end": n.pos + n.len - base,
            }
        if isinstance(n, lw.LatexMacroNode) and n.macroname in COMMANDS:
            kind = COMMANDS[n.macroname]
            args = n.nodeargd.argnlist
            arg = args[-1] if args else None
            if not isinstance(arg, lw.LatexGroupNode):
                raise KGECError("Expected braced LaTeX argument")
            label = arg.latex_verbatim()[1:-1]
            mark = {"kind": kind, "start": n.pos - base, "end": n.pos + n.len - base}
            if kind != "caption":
                mark["keys"] = [s.strip() for s in label.split(",")]
                if not all(mark["keys"]):
                    raise KGECError("Empty LaTeX key")
            yield mark
        if isinstance(n, lw.LatexEnvironmentNode) and n.environmentname.rstrip("*") in {
            "verbatim",
            "lstlisting",
            "minted",
        }:
            continue
        yield from marks(getattr(n, "nodelist", []) or [], base)
        if getattr(n, "nodeargd", None):
            yield from marks(
                [a for a in getattr(n.nodeargd, "argnlist", []) if a], base
            )


def latex_blocks(text):
    roots = parse(text)
    docs = [n for n in roots if getattr(n, "environmentname", None) == "document"]
    if len(docs) > 1 or (
        not docs
        and any(getattr(n, "macroname", None) == "documentclass" for n in roots)
    ):
        raise KGECError("Expected one document environment")
    rows = []

    def add(a, b, kind, children=(), **fields):
        raw = text[a:b]
        if not raw.strip():
            return
        a += len(raw) - len(raw.lstrip())
        b -= len(raw) - len(raw.rstrip())
        row = {"start": a, "end": b, "text": text[a:b], "kind": kind, **fields}
        tokens = list(marks(children, a))
        if tokens:
            row["marks"] = tokens
        rows.append(row)

    def body(nodes, lo, hi):
        # Split only at top-level blank lines and whole structural nodes.
        start = lo
        pending = []

        def flush(end):
            nonlocal start
            protected = bool(pending) or SPECIAL.search(text[start:end])
            add(start, end, "protected" if protected else "prose", pending)
            pending.clear()
            start = end

        for n in nodes:
            name = getattr(n, "macroname", None)
            if isinstance(n, lw.LatexEnvironmentNode):
                flush(n.pos)
                env = n.environmentname.rstrip("*")
                if env == "abstract":
                    inner = n.nodelist
                    if inner:
                        add(n.pos, inner[0].pos, "protected")
                        end = inner[-1].pos + inner[-1].len
                        body(inner, inner[0].pos, end)
                        add(end, n.pos + n.len, "protected")
                    else:
                        add(n.pos, n.pos + n.len, "protected")
                else:
                    add(n.pos, n.pos + n.len, ENVIRONMENTS.get(env, "protected"), [n])
                start = n.pos + n.len
            elif name == "label" and not text[start : n.pos].strip():
                flush(n.pos)
                add(n.pos, n.pos + n.len, "protected", [n])
                start = n.pos + n.len
            elif name in HEADINGS:
                flush(n.pos)
                add(
                    n.pos, n.pos + n.len, "section", [n], level=HEADINGS.index(name) + 1
                )
                start = n.pos + n.len
            elif isinstance(n, lw.LatexCharsNode):
                for gap in BLANK.finditer(text, n.pos, n.pos + n.len):
                    flush(gap.start())
                    start = gap.end()
            elif isinstance(n, lw.LatexSpecialsNode) and not n.latex_verbatim().strip():
                flush(n.pos)
                start = n.pos + n.len
            else:
                pending.append(n)
        flush(hi)

    if docs:
        doc = docs[0]
        children = doc.nodelist
        if not children:
            raise KGECError("Empty LaTeX body")
        end = children[-1].pos + children[-1].len
        add(0, children[0].pos, "protected")
        body(children, children[0].pos, end)
        add(end, len(text), "protected")
    else:
        body(roots, 0, len(text))
    return rows
