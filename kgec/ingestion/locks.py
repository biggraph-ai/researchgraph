"""Inline syntax that an author keeps verbatim while editing the prose around it."""


def merge(ranges):
    """Sort ranges and join those that touch or overlap."""
    result = []
    for start, end in sorted(ranges):
        if result and start <= result[-1]["end"]:
            result[-1]["end"] = max(end, result[-1]["end"])
        else:
            result.append({"start": start, "end": end})
    return result


def masked(text, locked):
    """Replace each locked range by a plain word, for checks on the prose alone."""
    parts = []
    last = 0
    for lock in locked:
        parts.extend([text[last : lock["start"]], "x"])
        last = lock["end"]
    return "".join([*parts, text[last:]])


def flat(text):
    """Line wrapping inside a locked expression carries no meaning."""
    return " ".join(text.split())


def literals(block):
    return [
        flat(block["text"][lock["start"] : lock["end"]])
        for lock in block.get("locked", [])
    ]
