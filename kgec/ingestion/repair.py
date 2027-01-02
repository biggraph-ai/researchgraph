"""Read PDF text blocks as an author would: headings, page marks and whole paragraphs.

A PDF stores lines, not paragraphs. A paragraph that runs into the next column or page
arrives as two blocks. Only a clear continuation is joined, and the author can split it
again. Nothing is dropped here: page marks keep their text under their own kind.
"""

import re
from collections import Counter, defaultdict

import fitz

from . import PROTECTED_TITLE

PAGE_MARK = "page mark"
CAPTION = re.compile(
    r"(?:figure|fig\.|table|algorithm|listing|scheme|chart)\s*[A-Z]?\.?\d+", re.I
)
NUMBERED = re.compile(
    r"(?P<n>\d{1,2}(?:\.\d{1,2})*\.?|[A-Z](?:\.\d{1,2})*\.?|[IVX]{1,5}\.|Appendix [A-Z]\.?)"
    r"\s+(?=[^\W\d_])"
)
LIST_ITEM = re.compile(r"[•◦▪‣∙·–*-]\s|\(?(?:\d{1,2}|[a-z]|[ivx]+)[.)]\s")
SENTENCE_END = re.compile(r"[.!?:;][\"'”’)\]]*\s?\d{0,2}$")
COMMON = re.compile(r"\b(?:the|of|and|an?|to|in|is|are|we|for|with|that|as|by|on)\b")
ABBREVIATION = re.compile(r"\b(?:al|e\.g|i\.e|cf|vs|Figs?|Eqs?|Secs?|Refs?|Tabs?|resp)\.$")
WORD = re.compile(r"[(\[\"'“‘]*[^\W\d_]{2,}(?:[-’'][^\W\d_]+)*[.,;:!?)\]\"'”’]*")
MARGIN = 0.08
REPEATS = 3


def _words(text):
    """Share of tokens that are ordinary words. Equations and plot labels score low."""
    tokens = text.split()
    return sum(bool(WORD.fullmatch(t)) for t in tokens) / max(1, len(tokens))


def _lines(doc):
    """Every text line as (page, box, size, bold, vertical), outside the block structure."""
    pages = defaultdict(list)
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                sizes = Counter()
                bold = italic = total = 0
                for span in line["spans"]:
                    n = len(span["text"].strip())
                    sizes[round(span["size"], 1)] += n
                    total += n
                    heavy = span["flags"] & 16 or re.search(
                        r"bold|black|heavy|medi\b|cmbx", span["font"], re.I
                    )
                    bold += n if heavy else 0
                    italic += n if span["flags"] & 2 else 0
                if total:
                    pages[page.number + 1].append(
                        {
                            "box": line["bbox"],
                            "sizes": sizes,
                            "bold": bold > total / 2,
                            "italic": italic > total / 2,
                            "plain": max(bold, italic) < 0.95 * total,
                            "upright": abs(line["dir"][1]) < 0.1,
                        }
                    )
    return pages


def _fact(lines, body):
    sizes = Counter()
    for line in lines:
        sizes.update(line["sizes"])
    return {
        "lines": lines,
        "rows": len({round(line["box"][3] / 4) for line in lines}),
        "size": sizes.most_common(1)[0][0] if sizes else 0,
        "largest": max(sizes, default=0),
        "bold": bool(lines) and all(line["bold"] for line in lines),
        "italic": bool(lines) and all(line["italic"] for line in lines),
        "upright": not lines or any(line["upright"] for line in lines),
        "body": body,
    }


def _measure(rows, doc):
    pages = _lines(doc)
    everything = Counter()
    for lines in pages.values():
        for line in lines:
            everything.update(line["sizes"])
    body = everything.most_common(1)[0][0] if everything else 0
    for row in rows:
        x0, y0, x1, y1 = row["bbox"]
        own = [
            line
            for line in pages[row["page"]]
            if x0 - 1 <= (line["box"][0] + line["box"][2]) / 2 <= x1 + 1
            and y0 - 1 <= (line["box"][1] + line["box"][3]) / 2 <= y1 + 1
        ]
        yield _fact(own, body)


def _detach(rows, facts):
    """Give a numbered heading its own row when the PDF put it in a paragraph's block."""
    for row, fact in zip(rows, facts):
        texts = row["text"].strip().split("\n")
        levels = []  # Lines at one height: a number and its title are often separate.
        for line in fact["lines"]:
            if levels and line["box"][3] - levels[-1][0]["box"][3] < 3:
                levels[-1].append(line)
            else:
                levels.append([line])
        found = None
        # A mismatch means that the text and the line boxes cannot be paired up.
        whole = " ".join(row["text"].split())
        paired = len(texts) == len(fact["lines"]) and not _heading(whole, fact)
        if paired and NUMBERED.match(" ".join(texts[:2])):
            for n in range(1, min(3, len(levels) - 1) + 1):
                head = [line for level in levels[:n] for line in level]
                title = " ".join(" ".join(texts[: len(head)]).split())
                number = NUMBERED.match(title)
                capitals = number and title[number.end() :].isupper()
                if not number or (any(x["plain"] for x in head) and not capitals):
                    break
                if n > 1 and len(texts[len(head) - 1].strip()) < 3:  # A drop capital.
                    break
                if _heading(title, _fact(head, fact["body"])):
                    found = title, len(head)
        if found:
            title, n = found
            yield {**row, "id": row["id"] + "h", "text": title}, _fact(
                fact["lines"][:n], fact["body"]
            )
            row = {**row, "text": "\n".join(texts[n:])}
            fact = _fact(fact["lines"][n:], fact["body"])
        yield row, fact


def _marks(rows, facts, doc):
    """Page numbers, margin stamps, and headers or footers that repeat across pages."""
    found = set()
    seen = defaultdict(set)
    for i, row in enumerate(rows):
        text = " ".join(row["text"].split())
        height = doc[row["page"] - 1].cropbox.height
        top, bottom = row["bbox"][1] / height, row["bbox"][3] / height
        left = row["bbox"][2] < 0.08 * doc[row["page"] - 1].cropbox.width
        if not facts[i]["upright"]:
            if left:
                found.add(i)
        elif (bottom < MARGIN or top > 1 - MARGIN) and len(text) < 200:
            if re.fullmatch(r"(?:page\s*)?(?:\d+|[ivxl]{2,})(?:\s*(?:/|of)\s*\d+)?", text, re.I):
                found.add(i)
            else:
                # Running headers often alternate, so compare them without numbers.
                key = (re.sub(r"\d+", "#", text), round(row["bbox"][1] / 6))
                seen[key].add((i, row["page"]))
    for group in seen.values():
        if len({page for _, page in group}) >= REPEATS:
            found |= {i for i, _ in group}
    return found


def _heading(text, fact):
    """Return the level of a heading, or 0. Only a distinct style makes a heading."""
    if not 1 <= fact["rows"] <= 3 or not 3 <= len(text) <= 140:
        return 0
    if re.search(r"[.,;:]$", text) or CAPTION.match(text):
        return 0
    bigger = fact["size"] >= fact["body"] + 0.8
    number = NUMBERED.match(text)
    if number:
        title = text[number.end() :]
        # Small capitals use a smaller font for most letters, so look at the largest.
        styled = bigger or fact["bold"] or fact["italic"] or title == title.upper()
        if not styled or fact["largest"] < fact["body"] - 0.6 or len(title) < 3:
            return 0
        if _words(title) < 0.5 and not (fact["bold"] and "." in number["n"]):
            return 0
        return number["n"].rstrip(".").count(".") + 1
    return 1 if bigger and len(text.split()) > 1 and _words(text) >= 0.5 else 0


def _paragraph(text, fact):
    """Running text, as opposed to a label, an equation or a row of a table."""
    lower = text[:1].islower()
    if lower:
        return _words(text) >= 0.5
    return _words(text) >= 0.6 and fact["rows"] > 1 and bool(COMMON.search(text))


def _continues(a, b, fact_a):
    """Whether block b carries on the sentence that block a leaves open."""
    first, second = a["text"].strip(), " ".join(b["text"].split())
    if (a["page"], a["column"]) == (b["page"], b["column"]):
        return False
    if b["page"] - a["page"] > 2 or len(first) < 60:
        return False
    if SENTENCE_END.search(first) and not ABBREVIATION.search(first):
        return False
    # Text that runs on fills its last line. A title, label or equation rarely does.
    width = a["bbox"][2] - a["bbox"][0]
    boxes = [line["box"] for line in fact_a["lines"]] or [a["bbox"]]
    bottom = max(box[3] for box in boxes)
    edge = max(box[2] for box in boxes if bottom - box[3] < 4)
    if edge < a["bbox"][2] - 0.08 * width or LIST_ITEM.match(second):
        return False
    if second[:1].islower():
        return True
    # A capital can also start a new paragraph, so ask for more evidence.
    return (
        b["bbox"][2] - b["bbox"][0] > 0.85 * width
        and bool(re.search(r"[^\W\d_]{2}[,-]?$|[,)\]]$", first))
    )


def repair(data, rows):
    """Return rows with headings, page marks and joined paragraphs. Keeps block IDs."""
    with fitz.open(stream=data, filetype="pdf") as doc:
        pairs = list(_detach(rows, _measure(rows, doc)))
        rows, facts = [p[0] for p in pairs], [p[1] for p in pairs]
        marks = _marks(rows, facts, doc)
    front = [i for i, row in enumerate(rows) if row["page"] == 1 and i not in marks]
    title_at = max(front, key=lambda i: facts[i]["size"], default=None)
    guarded = started = False
    for i, (row, fact) in enumerate(zip(rows, facts, strict=True)):
        text = " ".join(row["text"].split())
        if i in marks:
            row["kind"] = PAGE_MARK
            continue
        numbered = bool(NUMBERED.match(text))
        name = NUMBERED.sub("", text, count=1)
        known = (
            row["kind"] == "section"
            or name.lower() == "abstract"
            or bool(PROTECTED_TITLE.fullmatch(name))
        )
        level = row.get("level") or _heading(text, fact) or int(known)
        # Before the first section, large type is the title or an author's name.
        if not (started or known or numbered or i == title_at):
            level = 0
        if level:
            started = started or known or numbered
            row.update(kind="section", level=level)
            # An appendix after the references is the author's text again.
            guarded = bool(PROTECTED_TITLE.fullmatch(name)) or (guarded and level > 1)
        elif guarded or not fact["upright"] or _words(text) < 0.34:
            row["kind"] = "protected"
        else:
            row["kind"] = "prose"
    result = []
    open_row = None
    for row, fact in zip(rows, facts, strict=True):
        body = (
            row["kind"] == "prose"
            and abs(fact["size"] - fact["body"]) <= 0.6
            and not CAPTION.match(row["text"].strip())
            and _paragraph(row["text"].strip(), fact)
        )
        if body and open_row and _continues(open_row[1], row, open_row[2]):
            target = open_row[0]
            target.setdefault("joined", []).append(
                {"id": row["id"], "page": row["page"], "text": row["text"]}
            )
            open_row = (target, row, fact)
            continue
        if body:
            open_row = (row, row, fact)
        elif row["kind"] == "section":
            open_row = None
        result.append(row)
    return result
