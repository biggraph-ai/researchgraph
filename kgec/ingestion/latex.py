"""Non-executing LaTeX AST inventory. Only plain body paragraphs are editable."""

import re

from pylatexenc import latexwalker as lw
from pylatexenc.macrospec import MacroSpec

from ..science import UNIT
from ..util import KGECError
from .locks import masked, merge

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
FORMATS = {
    "emph",
    "textbf",
    "textit",
    "textrm",
    "textsc",
    "textsf",
    "texttt",
    "textsubscript",
    "textsuperscript",
    "underline",
}
ESCAPED = set("%&$#_{}")
SPACES = {"~", "\\,"}
LIGATURES = {"``", "''", "--", "---"}
SPECIAL = re.compile(r"[\\{}$%#&_^~\x00-\x08\x0b\x0c\x0e-\x1f]")
BLANK = re.compile(r"\r?\n[ \t]*\r?\n")


def parse(text):
    context = lw.get_default_latex_context_db()
    specs = [MacroSpec(name, "*[[{" if name in CITES else "*[{") for name in COMMANDS]
    specs.extend(MacroSpec(name, "*[{") for name in HEADINGS)
    specs.extend(MacroSpec(name, "{") for name in FORMATS)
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


def _children(n):
    yield from getattr(n, "nodelist", None) or []
    if getattr(n, "nodeargd", None):
        yield from (a for a in n.nodeargd.argnlist if a)


def _lockable(n):
    """Accept known inline syntax only. Anything else protects the paragraph."""
    if isinstance(n, lw.LatexMathNode):
        # A comment would swallow prose if the author puts the formula on one line.
        pending = [n]
        while pending:
            node = pending.pop()
            if isinstance(node, lw.LatexCommentNode) or (
                getattr(node, "macroname", None) in COMMANDS
            ):
                return False
            pending.extend(_children(node))
        return n.displaytype == "inline"
    if isinstance(n, lw.LatexSpecialsNode):
        return n.specials_chars in LIGATURES | {"~"}
    if not isinstance(n, lw.LatexMacroNode):
        return False
    name = n.macroname
    if name in ESCAPED or name == ",":
        return True
    if name not in CITES | REFS | FORMATS:
        return False
    args = [a for a in n.nodeargd.argnlist if a]
    if not args or not isinstance(args[-1], lw.LatexGroupNode):
        return False
    return all(
        isinstance(child, lw.LatexCharsNode) or _lockable(child)
        for arg in args
        for child in (arg.nodelist if isinstance(arg, lw.LatexGroupNode) else [arg])
    )


def _range(text, n, lo, hi):
    """Widen syntax that sits inside a word or joins a number to its unit."""
    a, b = n.pos, n.pos + n.len
    # A macro without arguments owns its trailing space in the syntax tree.
    b -= len(text[a:b]) - len(text[a:b].rstrip())
    name = text[a:b]
    left = re.search(r"(?:\d[\d.,]*|\w+)$", text[lo:a])
    if name in SPACES:
        number = left and left.group()[0].isdigit()
        if number or text[lo:a].endswith(("$", "\\)")):
            unit = re.match(r"[^\W\d_][\w/²³-]*|\d[\d.,]*", text[b:hi])
            return lo + left.start() if number else a, b + (unit.end() if unit else 0)
    elif name not in {"``", "''"} and _name(n) not in CITES | REFS:
        right = re.match(r"\w+(?:[.,]\d+)*", text[b:hi])
        a = lo + left.start() if left else a
        b += right.end() if right else 0
        if isinstance(n, lw.LatexMathNode):
            unit = re.match(rf"\s+{UNIT}(?!\w)", text[b:hi])
            b += unit.end() if unit else 0
    return a, b


def _name(n):
    return getattr(n, "macroname", None)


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
            raw = text[start:end]
            first = start + len(raw) - len(raw.lstrip())
            locked = []
            if all(_lockable(n) for n in pending):
                locked = [
                    {"start": r["start"] - first, "end": r["end"] - first}
                    for r in merge(_range(text, n, start, end) for n in pending)
                ]
            protected = len(locked) < bool(pending) or SPECIAL.search(
                masked(text[first:end], locked)
            )
            extra = {"locked": locked} if locked and not protected else {}
            add(start, end, "protected" if protected else "prose", pending, **extra)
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
