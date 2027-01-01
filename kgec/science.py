"""Conservative extraction of explicitly stated, single-measurement sentences."""

import re

from .util import KGECError

NUMBER = r"[+−-]?[0-9]+(?:[.][0-9]+)?"
BASE_UNIT = r"(?:kg|mg|µg|μg|ug|g|km|cm|mm|µm|nm|m|ms|μs|µs|s|min|h|mL|L|kHz|MHz|Hz|kPa|Pa|kW|W|V|mV|K|°C|mol|mmol|J|kJ|%|percent|tokens?|calls?|samples?|trials?)"
UNIT = rf"{BASE_UNIT}(?:[²³]|\^[23])?(?:/{BASE_UNIT}(?:[²³]|\^[23])?)?"
MEASURE = re.compile(rf"(?<![\w.])({NUMBER})\s*({UNIT})(?!\w)")
CITE = r"\[\d+(?:\s*[,–-]\s*\d+)*\]"
NAME = r"[\w-]+(?:[ \t]+[\w-]+){0,7}?"
SENTENCE = re.compile(r"\S.*?(?:[.!?](?=\s|$)|\Z)", re.DOTALL)
STATEMENT = re.compile(
    rf"(?:(?:Under|During) (?P<prefix>{NAME}), )?"
    rf"(?P<subject>{NAME}) (?P<predicate>weighed|used|consumed|required|measured|produced|lasted|was|had|reached|took) "
    rf"(?P<value>{NUMBER})\s*(?P<unit>{UNIT})"
    rf"(?: (?P<direction>fewer|less|more|higher|lower)(?: (?P<metric>{NAME}))? than (?P<comparator>{NAME}))?"
    rf"(?: (?P<prep>under|during|at|in) (?P<suffix>{NAME}))?"
    rf"(?P<refs>(?: {CITE})*)[.]?"
)


def quantities(text):
    return [
        (v.replace("−", "-"), "%" if u == "percent" else u)
        for v, u in MEASURE.findall(text)
    ]


def citation_keys(text):
    return [re.sub(r"\s+", "", k).replace("–", "-") for k in text[1:-1].split(",")]


def parse(sentence):
    m = STATEMENT.fullmatch(sentence)
    if not m or (m["prefix"] and m["suffix"]):
        return None
    fields = {
        k: m[k]
        for k in (
            "subject",
            "predicate",
            "value",
            "unit",
            "direction",
            "metric",
            "comparator",
        )
        if m[k]
    }
    if m["prefix"]:
        fields["condition"] = sentence[: m.end("prefix")]
    elif m["suffix"]:
        fields["condition"] = sentence[m.start("prep") : m.end("suffix")]
    fields["citations"] = [
        key for ref in re.findall(CITE, m["refs"]) for key in citation_keys(ref)
    ]
    return fields, m


def statements(text):
    for sentence in SENTENCE.finditer(text):
        result = parse(sentence.group())
        if result:
            yield sentence, result[0]


def unique_offset(text, quote):
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        raise KGECError("Missing or ambiguous source quote")
    return start


def condition_key(fact):
    # Keep case-sensitive identifiers inside the condition intact.
    value = fact.get("condition", "")
    return value[:1].lower() + value[1:]


def multiple_measurements(text):
    # Preserve ambiguous multi-measurement sentences pending richer parsing.
    return [
        " ".join(s.group().split())
        for s in SENTENCE.finditer(text)
        if len(quantities(s.group())) > 1
    ]


def signature(fact):
    # Allow moving an introductory condition to the end of the same statement.
    return {**fact, "condition": condition_key(fact)}
