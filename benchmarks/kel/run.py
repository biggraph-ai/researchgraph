"""Run the KEL benchmark offline: python benchmarks/kel/run.py [results.json]

Every check is exact. Random parts use fixed seeds. Takes under a minute.
"""

import copy
import json
import random
import re
import sys
import time
from collections import Counter
from itertools import product
from pathlib import Path

from kgec.kel import BOUNDS, ID, NUMBER, KelError, lexicon, parse, record, render

HERE = Path(__file__).parent


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def body(case):
    return {k: case[k] for k in ("entities", "statements")}


class Grammar:
    """Counts the derivations of a sentence. It shares no code with kgec.kel's parser."""

    def __init__(self, lex):
        self.rules = {}
        for line in (HERE / "grammar.bnf").read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                name, right = line.split("=", 1)
                self.rules[name.strip()] = [a.split() for a in right.split(" | ")]
        d = lex.dimensions.values()
        self.words = {
            "ARTICLE": ["a", "an"],
            "KIND": lex.kinds,
            "ATTRIBUTE": lex.attributes,
            "STATE": lex.states,
            "ROLE": lex.roles,
            "BASE": lex.verbs,
            "THIRD": [v.third for v in lex.verbs.values()],
            "UNIT": {u for x in d for u in [*x.units, *x.differences]},
        }
        self.words = {k: [t.split() for t in v] for k, v in self.words.items()}

    def count(self, start, tokens):
        memo = {}

        def ends(symbol, i):
            key = symbol, i
            if key not in memo:
                memo[key] = found = Counter()
                if symbol == "empty":
                    found[i] = 1
                elif symbol.startswith('"'):
                    if tokens[i : i + 1] == [symbol[1:-1]]:
                        found[i + 1] = 1
                elif symbol in ("ID", "NUMBER"):
                    pattern = ID if symbol == "ID" else NUMBER
                    if i < len(tokens) and pattern.fullmatch(tokens[i]):
                        found[i + 1] = 1
                elif symbol in self.words:
                    for term in self.words[symbol]:
                        if tokens[i : i + len(term)] == term:
                            found[i + len(term)] += 1
                else:
                    for alternative in self.rules[symbol]:
                        reach = Counter({i: 1})
                        for part in alternative:
                            step = Counter()
                            for j, n in reach.items():
                                for k, m in ends(part, j).items():
                                    step[k] += n * m
                            reach = step
                        found.update(reach)
            return memo[key]

        return ends(start, 0)[len(tokens)]

    def text(self, text):
        """The number of derivations of a whole text."""
        blocks, total = text.split("\n\n"), 1
        if len(blocks) != 2 or not all(b.endswith(".") for b in blocks):
            return 0
        for block, start in zip(blocks, ("declaration", "statement"), strict=True):
            for s in block[:-1].split(". "):
                if start == "statement":
                    if s.split(" ")[0] not in {"The", "Every", "No", "If"}:
                        return 0
                    s = s[0].lower() + s[1:]
                tokens = s.replace(",", " ,").split(" ") + ["."]
                total *= self.count(start, tokens)
        return total


def attempt(f, *args):
    try:
        return f(*args), None
    except KelError as e:
        return None, e.code


def gold(accept, reject, lex, grammar):
    base = {a["id"]: a for a in accept}
    out = {
        "documents": len(accept),
        "statements": sum(len(a["statements"]) for a in accept),
        "text_matches_gold": 0,
        "record_matches_gold": 0,
        "one_derivation": 0,
    }
    for a in accept:
        out["text_matches_gold"] += attempt(render, body(a), lex)[0] == a["text"]
        out["record_matches_gold"] += attempt(parse, a["text"], lex)[0] == record(
            body(a)
        )
        out["one_derivation"] += grammar.text(a["text"]) == 1
    rows, grammar_accepts = [], Counter()
    for n in reject:
        source = base[n["base"]]
        if n["level"] == "text":
            assert source["text"].count(n["old"]) == 1
            text = source["text"].replace(n["old"], n["new"])
            code = attempt(parse, text, lex)[1]
            grammar_accepts[n["code"]] += grammar.text(text) > 0
        else:
            changed = copy.deepcopy(body(source))
            at = changed
            for p in n["path"][:-1]:
                at = at[p]
            at[n["path"][-1]] = n["value"]
            code = attempt(render, changed, lex)[1]
        rows.append((n["level"], n["code"], code))
    return out | {
        "reject_cases": len(rows),
        "reject_text": sum(r[0] == "text" for r in rows),
        "reject_record": sum(r[0] == "record" for r in rows),
        "rejected": sum(r[2] is not None for r in rows),
        "right_reason": sum(r[1] == r[2] for r in rows),
        "reasons": len({r[1] for r in rows}),
        "text_cases_the_grammar_alone_accepts": sum(grammar_accepts.values()),
        "accepted_by_grammar_alone_by_reason": {
            k: v for k, v in sorted(grammar_accepts.items()) if v
        },
    }


SMALL = {
    # Terms that are prefixes or parts of each other, to look for a wrong split.
    "roles": ["to", "at"],
    "kinds": {"pump": "a", "pump station": "a"},
    "dimensions": {
        "length": {"units": ["m", "m eq"], "differences": ["m"]},
        "share": {"units": ["%"], "differences": ["points"]},
    },
    "attributes": {
        "rate": {"article": "a", "dimension": "share", "roles": ["at"]},
        "error rate": {"article": "an", "dimension": "length", "roles": ["to", "at"]},
    },
    "verbs": {
        "station": {
            "third": "stations",
            "subjects": None,
            "objects": None,
            "roles": ["to", "at"],
        },
        "open": {"third": "opens", "subjects": ["pump"], "objects": None, "roles": []},
    },
    "states": {"open": None, "open rate": ["pump"]},
}


def every_clause(ids):
    """Every clause over the small lexicon with these values, valid or not."""
    subjects = [*ids, *({q: k} for q in ("every", "no") for k in SMALL["kinds"])]
    heads = [
        {"subject": s, "mode": m, "negative": n}
        for s, m, n in product(subjects, ("fact", "shall", "may", "might"), (0, 1))
    ]
    for h in heads:
        h["negative"] = bool(h["negative"])
    roles = [
        {r: x for r, x in zip(SMALL["roles"], pair, strict=True) if x}
        for pair in product((None, ids[0], ids[-1]), repeat=2)
    ]
    quantities = [
        {"bound": b, "values": v, "unit": u}
        for b in ("eq", *BOUNDS, "between", "pm")
        for v in ([["1", "2"]] if b in ("between", "pm") else [["1"], ["2"]])
        for u in ("m", "m eq", "%", "points")
    ]
    tails = [{"type": "state", "state": s} for s in SMALL["states"]]
    tails += [
        {"type": "relate", "verb": v, "object": o, "roles": r}
        for v, o, r in product(SMALL["verbs"], ids, roles)
    ]
    tails += [
        {"type": "measure", "attribute": a, "quantity": q, "roles": r}
        for a, q, r in product(SMALL["attributes"], quantities, roles)
    ]
    tails += [
        {
            "type": "compare",
            "attribute": a,
            "direction": d,
            "object": o,
            "margin": q,
            "roles": r,
        }
        for a, d, o, q, r in product(
            SMALL["attributes"],
            ("higher", "lower"),
            ids,
            [None, *quantities],
            roles,
        )
    ]
    for h, t in product(heads, tails):
        yield h | t


def exhaustive(pairs=10000):
    lex, seen = lexicon(SMALL), {}
    grammar = Grammar(lex)
    entities = [{"id": "A1", "kind": "pump"}, {"id": "A2", "kind": "pump station"}]
    out = Counter()
    valid = []

    def one(statement):
        rec = {"entities": entities, "statements": [statement]}
        text, _ = attempt(render, rec, lex)
        if text is None:
            return False
        out["texts"] += 1
        out["shared_texts"] += text in seen
        seen[text] = True
        out["not_recovered"] += attempt(parse, text, lex)[0] != record(rec)
        out["not_one_derivation"] += grammar.text(text) != 1
        return True

    for clause in every_clause(["A1", "A2"]):
        out["clauses_tried"] += 1
        if one({"then": clause}):
            valid.append(clause)
    out["single_clause_texts"] = out["texts"]
    rng = random.Random(1)
    facts = [c for c in valid if c["mode"] == "fact"]
    for _ in range(pairs):
        when = [rng.choice(facts) for _ in range(rng.choice((1, 2)))]
        sources = rng.choice(([], ["A1"], ["A2", "A1"]))
        s = {"when": when, "then": rng.choice(valid), "sources": sources}
        key = json.dumps(s, sort_keys=True)
        if key not in seen:
            seen[key] = True
            one(s)
    out["conditional_texts"] = out["texts"] - out["single_clause_texts"]
    return {k: out[k] for k in sorted(out)}


SAFE = "pump station rate error open opens feed feeds valve flow line sum".split()
UNSAFE = "it one most about such of at to on by or than IT".split()


def random_lexicon(rng):
    """Words drawn without care, so that many lexicons break a rule."""

    def word():
        return rng.choice(SAFE if rng.random() < 0.9 else UNSAFE)

    def term():
        return " ".join(word() for _ in range(rng.choice((1, 1, 2))))

    roles = sorted({rng.choice(("at", "to", "with", "about", word())) for _ in "12"})
    kinds = {term(): rng.choice(("a", "an")) for _ in range(2)}
    return {
        "roles": roles,
        "kinds": kinds,
        "dimensions": {"d": {"units": [term(), term()], "differences": [term()]}},
        "attributes": {term(): {"article": "a", "dimension": "d", "roles": roles}},
        "verbs": {
            word(): {
                "third": word(),
                "subjects": None,
                "objects": None,
                "roles": roles,
            }
        },
        "states": {term(): None},
    }


def random_clause(rng, lex, ids):
    quantity = {
        "bound": rng.choice(["eq", *BOUNDS]),
        "values": [rng.choice(("1", "0.50", "-3"))],
        "unit": rng.choice(lex.dimensions["d"].units),
    }
    attribute = {
        "attribute": rng.choice(list(lex.attributes)),
        "roles": {r: rng.choice(ids) for r in lex.roles if rng.random() < 0.5},
    }
    head = {
        "subject": rng.choice([*ids, {"every": rng.choice(list(lex.kinds))}]),
        "mode": rng.choice(("fact", "shall", "may", "might")),
        "negative": rng.random() < 0.3,
    }
    return head | rng.choice(
        [
            {"type": "state", "state": rng.choice(list(lex.states))},
            {
                "type": "relate",
                "verb": rng.choice(list(lex.verbs)),
                "object": rng.choice(ids),
                "roles": attribute["roles"],
            },
            {"type": "measure", "quantity": quantity} | attribute,
            {
                "type": "compare",
                "direction": "lower",
                "object": rng.choice(ids),
                "margin": None,
            }
            | attribute,
        ]
    )


def random_lexicons(n=20000, each=5):
    rng, out = random.Random(3), Counter()
    for _ in range(n):
        out["lexicons"] += 1
        lex, code = attempt(lexicon, random_lexicon(rng))
        if code:
            out["lexicons_rejected"] += 1
            continue
        kinds = list(lex.kinds)
        entities = [{"id": i, "kind": rng.choice(kinds)} for i in ("A1", "B2", "It3")]
        for _ in range(each):
            clause = random_clause(rng, lex, ["A1", "B2", "It3"])
            rec = {"entities": entities, "statements": [{"then": clause}]}
            text, code = attempt(render, rec, lex)
            if text:
                out["texts"] += 1
                out["not_recovered"] += attempt(parse, text, lex)[0] != record(rec)
    return {k: out[k] for k in sorted(out | {"not_recovered": out["not_recovered"]})}


def edits(case, lex):
    """Every record that differs from this one in a single field."""
    ids = [e["id"] for e in case["entities"]]
    choices = {
        "verb": list(lex.verbs),
        "attribute": list(lex.attributes),
        "state": list(lex.states),
        "mode": ["fact", "shall", "may", "might"],
        "negative": [True, False],
        "direction": ["higher", "lower"],
        "object": ids,
        "subject": ids,
        "bound": ["eq", *BOUNDS],
        "unit": sorted({u for d in lex.dimensions.values() for u in d.units}),
    }

    def walk(x, path):
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            here = [*path, k]
            if isinstance(v, dict | list):
                yield from walk(v, here)
            if "roles" in path[-1:]:
                yield from ((here, i) for i in ids if i != v)
            elif "values" in path[-1:]:
                yield here, v + "1" if "." in v else v + "0"
            elif k in choices:
                yield from ((here, c) for c in choices[k] if c != v)

    for path, value in walk(case["statements"], []):
        changed = copy.deepcopy(body(case))
        at = changed["statements"]
        for p in path[:-1]:
            at = at[p]
        at[path[-1]] = value
        yield path, changed


def without_ids(text):
    head, statements = text.split("\n\n")
    return head + "\n\n" + re.sub(rf" {ID.pattern}\b", "", statements)


def single_edits(accept, lex):
    out, ambiguous = Counter(), set()
    for a in accept:
        for path, changed in edits(a, lex):
            out["edits"] += 1
            text, code = attempt(render, changed, lex)
            if code:
                out["rejected"] += 1
                continue
            out["valid"] += 1
            out["valid_and_round_trips"] += attempt(parse, text, lex)[0] == record(
                changed
            )
            out["valid_and_text_changes"] += text != a["text"]
            if without_ids(text) == without_ids(a["text"]):
                out["hidden_without_identifiers"] += 1
                ambiguous.add(a["id"])
    return dict(out) | {
        "documents_ambiguous_without_identifiers": len(ambiguous),
        "documents": len(accept),
    }


def damaged(accept, lex, n=20000):
    """Random one-word damage to correct texts."""
    rng, out = random.Random(2), Counter()
    words = sorted(
        {w for a in accept for w in a["text"].replace("\n\n", " ").split(" ")}
    )
    for _ in range(n):
        a = rng.choice(accept)
        head, statements = a["text"].split("\n\n")
        w = statements.split(" ")
        i = rng.randrange(len(w) - 1)
        kind = rng.choice(("drop", "repeat", "swap", "replace"))
        if kind == "drop":
            del w[i]
        elif kind == "repeat":
            w.insert(i, w[i])
        elif kind == "swap":
            w[i], w[i + 1] = w[i + 1], w[i]
        else:
            w[i] = rng.choice(words)
        text = head + "\n\n" + " ".join(w)
        if text == a["text"]:
            continue
        out["damaged_texts"] += 1
        rec, code = attempt(parse, text, lex)
        if code:
            out["rejected"] += 1
        else:
            out["still_valid"] += 1
            out["still_valid_by_" + kind] += 1
            out["same_record_as_before"] += rec == record(body(a))
            out["not_reproduced"] += render(rec, lex) != text
    return {k: out[k] for k in sorted(out)}


def speed(accept, lex, seconds=1.0):
    start, n = time.perf_counter(), 0
    while time.perf_counter() - start < seconds:
        for a in accept:
            parse(render(body(a), lex), lex)
            n += len(a["statements"])
    return round(1000 * (time.perf_counter() - start) / n, 3)


def run():
    lex = lexicon(read("lexicon.json"))
    accept, reject = read("accept.json"), read("reject.json")
    return {
        "gold": gold(accept, reject, lex, Grammar(lex)),
        "exhaustive": exhaustive(),
        "random_lexicons": random_lexicons(),
        "single_edits": single_edits(accept, lex),
        "damaged": damaged(accept, lex),
        "ms_per_statement_round_trip": speed(accept, lex),
    }


if __name__ == "__main__":
    results = json.dumps(run(), indent=1)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(results + "\n", encoding="utf-8")
    print(results)
