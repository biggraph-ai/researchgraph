"""WordprocessingML body anchors. Preserve other ZIP parts without conversion."""

import re
from copy import deepcopy
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx.oxml.ns import qn
from lxml import etree

from ..util import KGECError
from .locks import literals, merge

PART = "word/document.xml"


def read(data):
    try:
        with ZipFile(BytesIO(data)) as z:
            if len(z.namelist()) != len(set(z.namelist())) or PART not in z.namelist():
                raise KGECError("Invalid DOCX package")
            if sum(i.file_size for i in z.infolist()) > 100_000_000:
                raise KGECError("DOCX exceeds uncompressed size budget")
            raw = z.read(PART)
        root = etree.fromstring(
            raw, etree.XMLParser(resolve_entities=False, no_network=True)
        )
        if root.getroottree().docinfo.doctype:
            raise KGECError("DOCX document type declarations are unsupported")
        body = root.find(qn("w:body"))
        if body is None:
            raise KGECError("Missing DOCX body")
        return root, body
    except (BadZipFile, etree.XMLSyntaxError, RuntimeError) as exc:
        raise KGECError("Cannot parse DOCX") from exc


def _format(run):
    """Visible formatting only. Proofing language does not change how text looks."""
    props = run.find(qn("w:rPr"))
    if props is None:
        return b""
    props = deepcopy(props)
    props.tail = None
    for name in ("w:lang", "w:noProof"):
        for child in props.findall(qn(name)):
            props.remove(child)
    return etree.tostring(props, method="c14n") if len(props) else b""


def _characters(p):
    """One (character, run) pair per letter, or None for anything but plain runs."""
    result = []
    for child in p:
        if child.tag in {qn("w:pPr"), qn("w:proofErr")}:
            continue
        if child.tag != qn("w:r"):
            return None
        for part in child:
            if part.tag == qn("w:t"):
                result.extend((c, child) for c in part.text or "")
            elif part.tag not in {qn("w:rPr"), qn("w:lastRenderedPageBreak")}:
                return None
    return result


def locate(text, expected):
    """Find each formatted phrase once, in order. Refuse any ambiguous position."""
    found = []
    for phrase in set(expected):
        pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
        found.extend((m.start(), m.end()) for m in re.finditer(pattern, text))
    found.sort()
    if [text[a:b] for a, b in found] != expected or any(
        a[1] > b[0] for a, b in zip(found, found[1:])
    ):
        return None
    # The unformatted text must stay the majority so its style remains the default.
    if 2 * sum(b - a for a, b in found) >= max(1, len(text)):
        return None
    return found


def _base(chars):
    counts = {}
    runs = {}
    for c, run in chars:
        if not c.isspace():
            key = runs.setdefault(run, _format(run))
            counts[key] = counts.get(key, 0) + 1
    return max(counts, key=counts.get) if counts else None


def _formatted(p):
    """Locked ranges of a paragraph with several runs, or None if it stays protected."""
    chars = _characters(p)
    if not chars:
        return None
    text = "".join(c for c, _ in chars)
    if text != text.strip() or re.search(r"[\x00-\x1f]", text):
        return None
    base = _base(chars)
    styles = {run: _format(run) for _, run in chars}
    ranges = []
    for i, (c, run) in enumerate(chars):
        if styles[run] != base and not c.isspace():
            a = i - len(re.search(r"\w*$", text[:i]).group())
            b = i + 1 + re.match(r"\w*", text[i + 1 :]).end()
            ranges.append((a, b))
    # Join neighboring words that share one formatted phrase.
    locked = merge(ranges)
    joined = []
    for lock in locked:
        gap = range(joined[-1]["end"], lock["start"]) if joined else ()
        if joined and all(chars[i][0].isspace() and styles[chars[i][1]] != base for i in gap):
            joined[-1]["end"] = lock["end"]
        else:
            joined.append(dict(lock))
    expected = [(r["start"], r["end"]) for r in joined]
    if locate(text, [text[a:b] for a, b in expected]) != expected:
        return None
    return joined


def _rebuild(p, block, text):
    """Write one default run per prose gap and copy the style of each locked phrase."""
    chars = _characters(p)
    base = _base(chars)
    default = next(run for c, run in chars if not c.isspace() and _format(run) == base)
    pieces = []
    last = 0
    targets = locate(text, literals(block))
    for (a, b), lock in zip(targets, block.get("locked", []), strict=True):
        pieces.append((default, text[last:a]))
        for c, run in chars[lock["start"] : lock["end"]]:
            if pieces[-1][0] is run:
                pieces[-1] = (run, pieces[-1][1] + c)
            else:
                pieces.append((run, c))
        last = b
    pieces.append((default, text[last:]))
    for child in list(p):
        if child.tag != qn("w:pPr"):
            p.remove(child)
    for run, content in pieces:
        if not content:
            continue
        new = etree.SubElement(p, qn("w:r"))
        if run.find(qn("w:rPr")) is not None:
            new.append(deepcopy(run.find(qn("w:rPr"))))
        t = etree.SubElement(new, qn("w:t"))
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = content


def word_blocks(data):
    _, body = read(data)
    rows = []
    for i, element in enumerate(body):
        text = "".join(
            child.text or ""
            for child in element.iter()
            if isinstance(child.tag, str)
            and etree.QName(child).localname in {"t", "instrText", "delText"}
        )
        row = {"native": i, "kind": "protected"}
        if element.tag == qn("w:tbl"):
            row["kind"] = "table"
            text = "\n".join(
                " | ".join(
                    "".join(t.text or "" for t in cell.iter(qn("w:t")))
                    for cell in tr.findall(qn("w:tc"))
                )
                for tr in element.findall(qn("w:tr"))
            )
        elif element.tag == qn("w:p"):
            style = element.find(qn("w:pPr") + "/" + qn("w:pStyle"))
            name = style.get(qn("w:val"), "") if style is not None else ""
            runs = element.findall(qn("w:r"))
            if name.lower().startswith("heading") and name[-1:] in list("123456789"):
                row.update(kind="section", level=int(name[-1]))
            elif name.lower() == "caption":
                row["kind"] = "caption"
            elif element.find(".//" + qn("w:drawing")) is not None:
                row["kind"] = "figure"
                text = text or "[Drawing]"
            elif any(
                isinstance(c.tag, str) and etree.QName(c).localname == "oMath"
                for c in element.iter()
            ):
                row["kind"] = "equation"
            elif (
                name in {"", "Normal", "BodyText"}
                and len(runs) == 1
                and all(c.tag in {qn("w:r"), qn("w:pPr")} for c in element)
                and all(c.tag in {qn("w:rPr"), qn("w:t")} for c in runs[0])
                and len(runs[0].findall(qn("w:t"))) == 1
            ):
                row["kind"] = "prose"
            elif (
                name in {"", "Normal", "BodyText"}
                and (locked := _formatted(element)) is not None
            ):
                row["kind"] = "prose"
                if locked:
                    row["locked"] = locked
        if text.strip():
            rows.append({**row, "text": text})
    return rows


def word_output(data, spans, patches):
    root, body = read(data)
    for block in spans:
        if block["id"] not in patches:
            continue
        p = body[block["native"]]
        chars = _characters(p)
        if (
            block["kind"] == "prose"
            and len(p.findall(qn("w:r"))) > 1
            and chars
            and "".join(c for c, _ in chars) == block["text"]
        ):
            _rebuild(p, block, patches[block["id"]]["text"])
            continue
        t = p.find(qn("w:r") + "/" + qn("w:t"))
        if block["kind"] != "prose" or t is None or t.text != block["text"]:
            raise KGECError("Unsupported DOCX edit")
        t.text = patches[block["id"]]["text"]
    if not patches:
        return data
    output = BytesIO()
    with ZipFile(BytesIO(data)) as src, ZipFile(output, "w") as dest:
        if any(name.startswith("_xmlsignatures/") for name in src.namelist()):
            raise KGECError("Cannot edit a signed DOCX")
        for info in src.infolist():
            dest.writestr(
                info,
                etree.tostring(
                    root, encoding="UTF-8", xml_declaration=True, standalone=True
                )
                if info.filename == PART
                else src.read(info),
            )
    return output.getvalue()
