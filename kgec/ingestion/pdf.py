"""Keep native PDF block numbers separate from logical reading order."""

import re
from collections import Counter

import fitz

from ..util import KGECError


def pdf_blocks(data):
    rows = []
    try:
        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise KGECError("Encrypted PDF requires an unlocked source")
            for page in doc:
                mid = page.cropbox.width / 2
                blocks = []
                geometry = {
                    b["number"]: b
                    for b in page.get_text("dict")["blocks"]
                    if b["type"] == 0
                }
                sizes = Counter()
                for block in geometry.values():
                    for line in block["lines"]:
                        for span in line["spans"]:
                            sizes[round(span["size"], 1)] += len(span["text"])
                body_size = sizes.most_common(1)[0][0] if sizes else 0
                for native, b in enumerate(page.get_text("blocks")):
                    if b[6] != 0 or not b[4].strip():
                        continue
                    column = 1 if b[2] < mid else 2 if b[0] > mid else 0

                    native_lines = geometry.get(b[5], {}).get("lines", [])
                    heading = (
                        len(native_lines) == 1
                        and any(
                            sp["size"] > 1.15 * body_size or sp["flags"] & 16
                            for sp in native_lines[0]["spans"]
                        )
                        and re.fullmatch(
                            r"(?:(?:\d+\.)*\d+\.?\s+)?(?:abstract|introduction|results|methods|discussion|conclusions?|references|acknowledg[e]?ments|background|experiments|evaluation)",
                            b[4].strip(),
                            re.IGNORECASE,
                        )
                    )

                    def append(
                        rect,
                        text,
                        col,
                        native=native,
                        page=page,
                        blocks=blocks,
                        heading=heading,
                    ):
                        blocks.append(
                            {
                                "native": native,
                                "page": page.number + 1,
                                "bbox": list(rect),
                                "text": text,
                                "column": col,
                                "kind": "section" if heading else "prose",
                                **({"level": 1} if heading else {}),
                            }
                        )

                    if not column:
                        lines = geometry.get(b[5], {}).get("lines", [])
                        left = [line for line in lines if line["bbox"][2] < mid - 4]
                        right = [line for line in lines if line["bbox"][0] > mid + 4]
                        if left and right and len(left) + len(right) == len(lines):
                            for col, side in enumerate([left, right], 1):
                                rect = fitz.Rect()
                                for line in side:
                                    rect |= fitz.Rect(line["bbox"])
                                content = "".join(
                                    "".join(span["text"] for span in line["spans"])
                                    + "\n"
                                    for line in side
                                )
                                append(rect, content, col)
                            continue
                    append(b[:4], b[4], column)
                blocks.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
                # Full-width headings and footers delimit independent column bands.
                band = []

                def flush(band=band):
                    left = [b for b in band if b["column"] == 1]
                    right = [b for b in band if b["column"] == 2]

                    def overlaps(a, b):
                        return min(x["bbox"][1] for x in a) < max(
                            x["bbox"][3] for x in b
                        )

                    if (
                        left
                        and right
                        and overlaps(left, right)
                        and overlaps(right, left)
                    ):
                        rows.extend(left + right)
                    else:
                        for b in band:
                            b["column"] = 0
                        rows.extend(band)
                    band.clear()

                for b in blocks:
                    if not b["column"]:
                        flush()
                        rows.append(b)
                    else:
                        band.append(b)
                flush()
    except (fitz.FileDataError, RuntimeError) as exc:
        raise KGECError("Invalid PDF") from exc
    return rows
