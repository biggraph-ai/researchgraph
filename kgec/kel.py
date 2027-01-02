"""KEL: a small engineering language with one text for each meaning record.

render(record) writes the text and parse(text) recovers the record. Neither uses a
model. A record may come from a person, a program or a language model; it is checked
here like any other untrusted input. KEL shows what a record says. It cannot show that
the record matches the source it was extracted from, or that the claim is true.
"""

import argparse
import json
import re
import sys
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .util import KGECError, load

ID = re.compile(r"[A-Z][A-Za-z]*[0-9]+")
NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
WORD = re.compile(r"[a-z]+(?:-[a-z]+)*")
BOUNDS = {"le": "at most", "ge": "at least", "lt": "less than", "gt": "more than"}
MODALS = ("shall", "may", "might")
RESERVED = frozenset(
    "the a an is be has have does not shall may might every no if then and according "
    "to of than higher lower by at most least less more between or".split()
)
PRONOUNS = frozenset(
    "it its they them their theirs this that these those he him his she her hers "
    "former latter itself themselves one ones such".split()
)
VAGUE = frozenset(
    "about around approximately nearly roughly almost some many several few most "
    "various significantly substantially considerably slightly usually often "
    "sometimes generally appropriately".split()
)


class KelError(KGECError):
    """A rejected record or text. `code` names the rule that it breaks."""

    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")
        self.code = code


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


Id = Annotated[str, Field(pattern=rf"^{ID.pattern}$")]
Mode = Literal["fact", "shall", "may", "might"]


class Every(Model):
    every: str


class No(Model):
    no: str


Subject = Id | Every | No


class Quantity(Model):
    bound: Literal["eq", "le", "ge", "lt", "gt", "between", "pm"]
    values: list[str]
    unit: str


class Clause(Model):
    subject: Subject
    mode: Mode = "fact"
    negative: bool = False


class Relate(Clause):
    type: Literal["relate"]
    verb: str
    object: Id
    roles: dict[str, Id] = {}


class Measure(Clause):
    type: Literal["measure"]
    attribute: str
    quantity: Quantity
    roles: dict[str, Id] = {}


class Compare(Clause):
    type: Literal["compare"]
    attribute: str
    direction: Literal["higher", "lower"]
    object: Id
    margin: Quantity | None = None
    roles: dict[str, Id] = {}


class State(Clause):
    type: Literal["state"]
    state: str


AnyClause = Annotated[Relate | Measure | Compare | State, Field(discriminator="type")]


class Statement(Model):
    when: list[AnyClause] = []
    then: AnyClause
    sources: list[Id] = []


class Entity(Model):
    id: Id
    kind: str


class Record(Model):
    entities: Annotated[list[Entity], Field(min_length=1)]
    statements: Annotated[list[Statement], Field(min_length=1)]


class Attribute(Model):
    article: Literal["a", "an"]
    dimension: str
    roles: list[str]


class Dimension(Model):
    units: list[str]
    differences: list[str]


class Verb(Model):
    third: str
    subjects: list[str] | None
    objects: list[str] | None
    roles: list[str]


class Lexicon(Model):
    """The words a project allows. The checks below are what the round trip relies on."""

    roles: list[str]
    kinds: dict[str, Literal["a", "an"]]
    dimensions: dict[str, Dimension]
    attributes: dict[str, Attribute]
    verbs: dict[str, Verb]
    states: dict[str, list[str] | None]

    def model_post_init(self, _):
        roles, thirds = set(self.roles), [v.third for v in self.verbs.values()]
        # parse() rejects these words wherever they appear, so no entry may use them.
        banned = PRONOUNS | VAGUE
        bad = []
        if len(roles) != len(self.roles) or roles & (RESERVED - {"at", "to"} | banned):
            bad.append("roles")
        for term in [*self.kinds, *self.attributes, *self.states]:
            words = term.split(" ")
            if not all(WORD.fullmatch(w) for w in words) or set(words) & (
                RESERVED | banned | roles
            ):
                bad.append(term)
        for kind in self.kinds:
            if set(kind.split(" ")) & set(thirds):
                bad.append(kind)
        if len(set(thirds)) != len(thirds):
            bad.append("verb forms")
        for word in [*self.verbs, *thirds]:
            if not WORD.fullmatch(word) or word in RESERVED | banned | roles:
                bad.append(word)
        bad += [word for word in roles if not WORD.fullmatch(word)]
        for d in self.dimensions.values():
            for unit in [*d.units, *d.differences]:
                if any(
                    not w
                    or w in RESERVED | roles
                    or w.lower() in banned | {"or"}
                    or re.search(r"[\s,.±]", w)
                    for w in unit.split(" ")
                ):
                    bad.append(unit)
        for verb in self.verbs.values():
            named = {*(verb.subjects or []), *(verb.objects or [])}
            if named - set(self.kinds) or set(verb.roles) - roles:
                bad.append(verb.third)
        for name, a in self.attributes.items():
            if a.dimension not in self.dimensions or set(a.roles) - roles:
                bad.append(name)
        for name, kinds in self.states.items():
            if set(kinds or []) - set(self.kinds):
                bad.append(name)
        if bad:
            raise ValueError("Unusable lexicon entries: " + ", ".join(sorted(set(bad))))


def lexicon(data):
    try:
        return Lexicon.model_validate(data)
    except ValidationError as e:
        raise KelError("lexicon", str(e)) from None


def record(data):
    try:
        return data if isinstance(data, Record) else Record.model_validate(data)
    except ValidationError as e:
        raise KelError("schema", str(e)) from None


# Meaning checks, shared by both directions.


def _quantity(q, units, *, margin=False):
    for v in q.values:
        if not NUMBER.fullmatch(v) or re.fullmatch(r"-0(?:\.0+)?", v):
            raise KelError("number-form", f"Write {v!r} as a plain decimal number")
    if len(q.values) != (2 if q.bound in {"between", "pm"} else 1):
        raise KelError("empty-range", f"Wrong number of values for {q.bound!r}")
    numbers = [Decimal(v) for v in q.values]
    if q.bound == "between" and numbers[0] >= numbers[1]:
        raise KelError("empty-range", "The lower limit must be below the upper limit")
    if (q.bound == "pm" and numbers[1] <= 0) or (margin and numbers[0] <= 0):
        raise KelError("empty-range", "A tolerance or a margin must be above zero")
    if q.unit not in units:
        raise KelError("unit-mismatch", f"{q.unit!r} is not one of {units}")


def _clause(c, kinds, lex):
    def kind(ref):
        if isinstance(ref, str):
            if ref not in kinds:
                raise KelError("undeclared-entity", f"{ref} is not declared")
            return kinds[ref]
        name = ref.every if isinstance(ref, Every) else ref.no
        if name not in lex.kinds:
            raise KelError("unknown-term", f"Unknown kind {name!r}")
        return name

    subject = kind(c.subject)
    if not isinstance(c.subject, str) and (
        c.negative or c.mode not in {"fact", "shall"}
    ):
        raise KelError("quantifier-scope", "Use 'every' or 'no' without 'not' or 'may'")
    if c.negative and c.mode == "may":
        raise KelError("ambiguous-modal", "Use 'shall not' or 'might not'")
    roles = {}
    if isinstance(c, Relate):
        if c.verb not in lex.verbs:
            raise KelError("unknown-term", f"Unknown verb {c.verb!r}")
        verb, obj = lex.verbs[c.verb], kind(c.object)
        for allowed, actual in ((verb.subjects, subject), (verb.objects, obj)):
            if allowed is not None and actual not in allowed:
                raise KelError("frame", f"{c.verb!r} does not take a {actual}")
        roles = verb.roles
    elif isinstance(c, State):
        if c.state not in lex.states:
            raise KelError("unknown-term", f"Unknown state {c.state!r}")
        allowed = lex.states[c.state]
        if allowed is not None and subject not in allowed:
            raise KelError("frame", f"A {subject} cannot be {c.state!r}")
    else:
        if c.attribute not in lex.attributes:
            raise KelError("unknown-term", f"Unknown attribute {c.attribute!r}")
        attribute = lex.attributes[c.attribute]
        roles, dimension = attribute.roles, lex.dimensions[attribute.dimension]
        if isinstance(c, Measure):
            if c.negative:
                raise KelError("negated-bound", "State the opposite limit instead")
            _quantity(c.quantity, dimension.units)
        else:
            kind(c.object)
            if c.object == c.subject:
                raise KelError("self-comparison", f"{c.object} is compared with itself")
            if c.margin:
                if c.negative:
                    raise KelError("negated-bound", "A negated margin has two readings")
                _quantity(c.margin, dimension.differences, margin=True)
    for role, ref in getattr(c, "roles", {}).items():
        if role not in roles:
            raise KelError("frame", f"{role!r} is not allowed here")
        kind(ref)


def check(data, lex):
    """Return the record if every statement is well formed, or raise KelError."""
    rec, kinds = record(data), {}
    for e in rec.entities:
        if e.id in kinds:
            raise KelError("duplicate-entity", f"{e.id} is declared twice")
        if e.kind not in lex.kinds:
            raise KelError("unknown-term", f"Unknown kind {e.kind!r}")
        kinds[e.id] = e.kind
    for s in rec.statements:
        for c in s.when:
            if c.mode != "fact":
                raise KelError("frame", "A condition states a fact")
        for c in [*s.when, s.then]:
            _clause(c, kinds, lex)
        if len(set(s.sources)) != len(s.sources):
            raise KelError("frame", "A source is named twice")
        for ref in s.sources:
            if ref not in kinds:
                raise KelError("undeclared-entity", f"{ref} is not declared")
    return rec


# Rendering: one template for each form, with no choices.


def _measure(q):
    v = q.values
    if q.bound == "between":
        number = f"between {v[0]} and {v[1]}"
    elif q.bound == "pm":
        number = f"{v[0]} ± {v[1]}"
    else:
        number = f"{BOUNDS[q.bound]} {v[0]}" if q.bound in BOUNDS else v[0]
    return f"{number} {q.unit}"


def _text(c, kinds, lex):
    def name(ref):
        if isinstance(ref, str):
            return f"the {kinds[ref]} {ref}"
        return f"every {ref.every}" if isinstance(ref, Every) else f"no {ref.no}"

    verb = {"relate": getattr(c, "verb", ""), "state": "be"}.get(c.type, "have")
    third = {"be": "is", "have": "has"}.get(verb) or lex.verbs[verb].third
    if c.mode != "fact":
        head = f"{c.mode} {'not ' if c.negative else ''}{verb}"
    elif c.negative:
        head = "is not" if c.type == "state" else f"does not {verb}"
    else:
        head = third
    out = [name(c.subject), head]
    if isinstance(c, State):
        out.append(c.state)
    elif isinstance(c, Relate):
        out.append(name(c.object))
    elif isinstance(c, Measure):
        article = lex.attributes[c.attribute].article
        out.append(f"{article} {c.attribute} of {_measure(c.quantity)}")
    else:
        out.append(f"a {c.direction} {c.attribute} than {name(c.object)}")
        if c.margin:
            out.append(f"by {_measure(c.margin)}")
    roles = getattr(c, "roles", {})
    out += [f"{r} {name(roles[r])}" for r in lex.roles if r in roles]
    return " ".join(out)


def render(data, lex):
    """The one text for this record."""
    rec = check(data, lex)
    kinds = {e.id: e.kind for e in rec.entities}
    lines = []
    for s in rec.statements:
        text = _text(s.then, kinds, lex)
        if s.when:
            text = (
                "if "
                + " and ".join(_text(c, kinds, lex) for c in s.when)
                + f", then {text}"
            )
        if s.sources:
            text += " according to " + " and ".join(
                f"the {kinds[i]} {i}" for i in s.sources
            )
        lines.append(text[0].upper() + text[1:] + ".")
    declared = [f"{e.id} is {lex.kinds[e.kind]} {e.kind}." for e in rec.entities]
    return " ".join(declared) + "\n\n" + " ".join(lines)


# Parsing: left to right, and each field ends at a word that the field cannot contain.


class _Sentence:
    def __init__(self, text, lex, kinds):
        words = text.split(" ")
        self.lex, self.kinds, self.i = lex, kinds, 0
        self.words = []
        for w in words:
            self.words += [w[:-1], ","] if w.endswith(",") else [w]
        self.words.append(".")
        self.thirds = {v.third: k for k, v in lex.verbs.items()}
        self.ends = RESERVED | set(lex.roles) | {",", "."}
        if "" in words:
            raise KelError("not-canonical", "Use one space between words")
        lower = [w.lower() for w in self.words]
        for w in lower:
            if w in PRONOUNS:
                raise KelError("pronoun", f"Name the entity instead of {w!r}")
            if w == "or":
                raise KelError("disjunction", "Write one statement for each case")
        for i, w in enumerate(lower):
            limit = w == "most" and i and lower[i - 1] == "at"
            if w in VAGUE and not limit:
                raise KelError("vague-term", f"State a value instead of {w!r}")
        if ("may", "not") in zip(lower, lower[1:], strict=False):
            raise KelError("ambiguous-modal", "Use 'shall not' or 'might not'")

    @property
    def word(self):
        return self.words[self.i]

    def take(self, *expected):
        if self.word not in expected:
            want = " or ".join(map(repr, expected))
            raise KelError("syntax", f"Expected {want}, found {self.word!r}")
        self.i += 1
        return self.words[self.i - 1]

    def skip(self, word):
        found = self.word == word
        self.i += found
        return found

    def until(self, stop):
        start = self.i
        while self.word not in self.ends and not stop(self.word):
            self.i += 1
        return " ".join(self.words[start : self.i])

    def term(self, entries, what, stop=lambda w: False):
        term = self.until(stop)
        if not term:
            raise KelError("syntax", f"Expected {what}, found {self.word!r}")
        if term not in entries:
            raise KelError("unknown-term", f"Unknown {what} {term!r}")
        return term

    def ref(self):
        self.take("the")
        kind = self.until(ID.fullmatch)
        if not ID.fullmatch(self.word):
            raise KelError("bare-reference", f"Add the identifier after 'the {kind}'")
        ref = self.word
        self.i += 1
        if ref not in self.kinds:
            raise KelError("undeclared-entity", f"{ref} is not declared")
        if kind != self.kinds[ref]:
            raise KelError("kind-mismatch", f"{ref} is a {self.kinds[ref]}")
        return ref

    def subject(self):
        for word in ("every", "no"):
            if self.skip(word):
                return {word: self.term(self.lex.kinds, "kind", self.thirds.get)}
        return self.ref()

    def quantity(self):
        bound, values = "eq", []
        if self.skip("between"):
            bound = "between"
            values = [self.number()]
            self.take("and")
        else:
            for key, words in BOUNDS.items():
                if self.words[self.i : self.i + 2] == words.split():
                    bound, self.i = key, self.i + 2
        values.append(self.number())
        if self.skip("±"):
            if bound != "eq":
                raise KelError("syntax", "A tolerance cannot follow a limit")
            bound = "pm"
            values.append(self.number())
        unit = self.until(lambda w: False)
        if not unit:
            raise KelError("syntax", "Add a unit")
        return {"bound": bound, "values": values, "unit": unit}

    def number(self):
        value = self.word
        if not NUMBER.fullmatch(value):
            raise KelError("number-form", f"Write {value!r} as a plain decimal number")
        self.i += 1
        return value

    def clause(self):
        c = {"subject": self.subject(), "mode": "fact", "negative": False}
        if self.word in MODALS:
            c["mode"] = self.take(*MODALS)
            c["negative"] = self.skip("not")
            verb = self.verb(
                {"be": "be", "have": "have"} | {v: v for v in self.lex.verbs}
            )
        elif self.skip("does"):
            self.take("not")
            c["negative"] = True
            verb = self.verb({"have": "have"} | {v: v for v in self.lex.verbs})
        else:
            verb = self.verb({"is": "be", "has": "have"} | self.thirds)
            c["negative"] = verb == "be" and self.skip("not")
        if verb == "be":
            return c | {"type": "state", "state": self.term(self.lex.states, "state")}
        if verb == "have":
            article = self.take("a", "an")
            if self.word in {"higher", "lower"}:
                c |= {"type": "compare", "direction": self.take("higher", "lower")}
                c["attribute"] = self.term(self.lex.attributes, "attribute")
                self.take("than")
                c["object"] = self.ref()
                c["margin"] = self.quantity() if self.skip("by") else None
                right = "a"
            else:
                c["type"] = "measure"
                c["attribute"] = self.term(self.lex.attributes, "attribute")
                self.take("of")
                c["quantity"] = self.quantity()
                right = self.lex.attributes[c["attribute"]].article
            if article != right:
                raise KelError("not-canonical", f"Use {right!r} here")
        else:
            c |= {"type": "relate", "verb": verb}
            if self.word in self.lex.roles or self.word in {".", ","}:
                raise KelError("frame", f"{verb!r} needs an object")
            c["object"] = self.ref()
        c["roles"], last = {}, -1
        while self.word in self.lex.roles:
            role = self.take(*self.lex.roles)
            if role in c["roles"]:
                raise KelError("frame", f"{role!r} is used twice")
            if self.lex.roles.index(role) < last:
                raise KelError("role-order", f"Put {role!r} earlier")
            last = self.lex.roles.index(role)
            c["roles"][role] = self.ref()
        return c

    def verb(self, forms):
        if self.word in self.ends and self.word not in forms:
            raise KelError("syntax", f"Expected a verb, found {self.word!r}")
        if self.word not in forms:
            raise KelError("unknown-term", f"Unknown verb {self.word!r}")
        self.i += 1
        return forms[self.words[self.i - 1]]

    def statement(self):
        first = self.words[0]
        if first not in {"The", "Every", "No", "If"}:
            raise KelError("syntax", f"A statement cannot start with {first!r}")
        self.words[0] = first.lower()
        s = {"when": [], "sources": []}
        if self.skip("if"):
            s["when"].append(self.clause())
            while self.skip("and"):
                s["when"].append(self.clause())
            if self.word == "then":
                raise KelError("not-canonical", "Put a comma before 'then'")
            self.take(",")
            self.take("then")
        s["then"] = self.clause()
        if self.skip("according"):
            self.take("to")
            s["sources"].append(self.ref())
            while self.skip("and"):
                s["sources"].append(self.ref())
        self.take(".")
        return s


def _sentences(text):
    if not text.endswith("."):
        raise KelError("syntax", "End each sentence with a period")
    return text[:-1].split(". ")


def parse(text, lex):
    """The one record for this text, or KelError if the text is outside KEL."""
    blocks = text.split("\n\n")
    if len(blocks) != 2:
        raise KelError("syntax", "Write the declarations, a blank line, the statements")
    kinds, entities = {}, []
    for sentence in _sentences(blocks[0]):
        m = re.fullmatch(rf"({ID.pattern}) is (an?) (.+)", sentence)
        if not m:
            raise KelError("syntax", f"Not a declaration: {sentence!r}")
        ref, article, kind = m.groups()
        if kind not in lex.kinds:
            raise KelError("unknown-term", f"Unknown kind {kind!r}")
        if ref in kinds:
            raise KelError("duplicate-entity", f"{ref} is declared twice")
        if article != lex.kinds[kind]:
            raise KelError("not-canonical", f"Use {lex.kinds[kind]!r} before {kind!r}")
        kinds[ref] = kind
        entities.append({"id": ref, "kind": kind})
    statements = [_Sentence(s, lex, kinds).statement() for s in _sentences(blocks[1])]
    rec = check({"entities": entities, "statements": statements}, lex)
    if render(rec, lex) != text:
        raise KelError("not-canonical", "This is not the standard wording")
    return rec


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m kgec.kel", description=__doc__)
    p.add_argument("action", choices=["render", "parse"])
    p.add_argument("lexicon")
    p.add_argument("input")
    a = p.parse_args(argv)
    try:
        lex = lexicon(load(a.lexicon))
        if a.action == "render":
            text = render(load(a.input), lex)
            if parse(text, lex) != record(load(a.input)):
                raise KelError("round-trip", "The text does not give this record back")
            print(text)
        else:
            with open(a.input, encoding="utf-8") as f:
                rec = parse(f.read().rstrip("\n"), lex)
            print(json.dumps(rec.model_dump(), indent=1, ensure_ascii=False))
    except KelError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
