"""WordprocessingML body anchors. Preserve other ZIP parts without conversion."""

from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx.oxml.ns import qn
from lxml import etree

from ..util import KGECError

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
        if text.strip():
            rows.append({**row, "text": text})
    return rows


def word_output(data, spans, patches):
    root, body = read(data)
    for block in spans:
        if block["id"] not in patches:
            continue
        p = body[block["native"]]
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
