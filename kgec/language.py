"""Clear: an optional writing language. It checks wording as a compiler checks code.

The rules describe clear research prose. They are not tuned to any AI detector.
"""

import re
from collections import Counter

from .feedback import CITE, MATH, item, review
from .science import quantities
from .util import KGECError

NAME = "clear"
TRIES = 5
MAX_WORDS = 30
MAX_BREAKS = 3
# Four sentences within four words of each other: 6% of paragraphs in real papers.
RHYTHM_RUN = 4
RHYTHM_RANGE = 4
MAX_TERMS = 200

FILLER = (
    r"moreover|furthermore|additionally|notably|importantly|crucially|ultimately|"
    r"it is (?:worth noting|important to note|worth mentioning|noteworthy)(?: that)?"
)
VAGUE = (
    r"play(?:s|ed|ing)? an? (?:\w+ )?(?:crucial|critical|vital|key|pivotal|important|significant) role|"
    r"due to the fact that|in order to|a wide (?:range|variety) of|a plethora of|"
    r"paves? the way|in the realm of|cutting-edge|seamless(?:ly)?|"
    r"leverag(?:e|es|ed|ing)|delv(?:e|es|ed|ing)|groundbreaking"
)
EMPHASIS = (
    r"very|extremely|incredibly|remarkably|truly|clearly|obviously|undoubtedly|vastly"
)
CONTRAST = r"not (?:only|just|merely|simply)\b[^.!?]*?\bbut(?: also)?"
VERB = (
    r"is|was|are|were|has|had|have|does|did|do|can|could|may|might|must|will|would|should|"
    r"means?|shows?|makes?|allows?|gives?|lets?|keeps?|requires?|ensures?|provides?|"
    r"suggests?|implies|reduces?|increases?|improves?|leads?|causes?|enables?|helps?|holds?"
)
UNCLEAR = rf"(?:(?:This|That|These|Those)\s+(?:{VERB})|It|They)\b"
# A determiner after the verb separates an added clause from a plain list of nouns.
TRAILING = (
    r",\s+(?:thereby\s+|thus\s+|\w+ly\s+)?(?!(?:includ|exclud|dur|accord|depend|regard|concern)ing\b)"
    r"\w{2,}ing\s+(?:the|a|an|its|their|this|that|these|those|it|them|us|all|each|every|both|any|more|no)\b"
)
STUDY = (
    r"measured|tested|evaluated|compared|analy[sz]ed|calculated|computed|observed|found|"
    r"shown|demonstrated|proposed|introduced|implemented|developed|designed|trained|"
    r"conducted|performed|carried out|collected|selected|investigated|examined"
)
# A passive that names its actor ("was tested by the vendor") is clear already.
HIDDEN = (
    rf"(?:it (?:is|was|has been|can be) (?:{STUDY}|argued|noted|seen|concluded|assumed) that|"
    rf"(?:was|were|has been|have been) (?:\w+ly )?(?:{STUDY}))(?![^.;]*\bby\b)"
)
SIDE = re.compile(r"\b(?:that|which|than|if|when|until|before|after|once|no|any)\b", re.I)
NOUN_ACTION = (
    r"(?:perform|conduct|carry out|carries out|undertake|undertook|make|made|do|did|provide)"
    r"(?:s|ed)? (?:an?|the) (?:\w+ )?(?:evaluation|analysis|comparison|assessment|"
    r"investigation|examination|measurement|calculation|study|description|discussion) of"
)
# A LaTeX "--" between digits is a range, as in 20--22.
DASH = r"—|(?<!-)---(?!-)|(?<![-\d])--(?!-)|(?<!-)--(?![-\d])|\s–\s"

# code: (pattern, message, rule, avoid, write)
PATTERNS = {
    "filler_opener": (
        FILLER,
        "Remove the filler and start with the subject.",
        "Start with the subject, not with filler.",
        "Moreover, the cache reduces latency.",
        "The cache also reduces latency.",
    ),
    "unclear_subject": (
        UNCLEAR,
        "Name the subject instead of a bare pronoun.",
        "Name the subject of each sentence.",
        "This reduces latency.",
        "This cache layout reduces latency.",
    ),
    "trailing_clause": (
        TRAILING,
        "Give the added action its own subject, or its own sentence.",
        'Do not attach a result as a loose "-ing" clause.',
        "The cache stores results, reducing the load.",
        "The cache stores results. The stored results reduce the load.",
    ),
    "dash_aside": (
        DASH,
        "Use a comma, parentheses or a new sentence instead of a dash.",
        "Do not use dashes for asides.",
        "The cache — a small one — was fast.",
        "The cache was small and fast.",
    ),
    "contrast_frame": (
        CONTRAST,
        "State both facts directly.",
        'Do not use "not only ... but also".',
        "The cache is not only fast but also small.",
        "The cache is fast and small.",
    ),
    "vague_phrase": (
        VAGUE,
        "Replace the phrase with the fact or a plain word.",
        "Use plain words that carry a fact.",
        "The cache plays a crucial role in performance.",
        "The cache halves the response time.",
    ),
    "hidden_actor": (
        HIDDEN,
        'Say who did it, such as "we measured". Keep the passive only if the actor is '
        "not you, and name the actor.",
        'Speak as the author. Say "we" or "I" for your own work.',
        "It was found that latency fell. Latency was measured twice.",
        "We found that latency fell. We measured latency twice.",
    ),
    "noun_action": (
        NOUN_ACTION,
        "Use the verb itself.",
        "Use a verb for an action, not a noun.",
        "We performed an analysis of the logs.",
        "We analyzed the logs.",
    ),
    "empty_emphasis": (
        EMPHASIS,
        "Remove the word, or give the measured size.",
        "Do not add emphasis without a measurement.",
        "The cache is extremely fast.",
        "The cache answers in 2 ms.",
    ),
}
START_ONLY = frozenset({"filler_opener", "unclear_subject"})
RULES = [
    {
        "code": "sentence_length",
        "rule": f"Use at most {MAX_WORDS} words in a sentence.",
    },
    {
        "code": "sentence_breaks",
        "rule": f"Use at most {MAX_BREAKS} commas, semicolons and colons in a sentence.",
    },
    *(
        {"code": code, "rule": rule, "avoid": avoid, "write": write}
        for code, (_, _, rule, avoid, write) in PATTERNS.items()
    ),
    {
        "code": "sentence_rhythm",
        "rule": f"Mix short and long sentences. Do not write {RHYTHM_RUN} in a row with "
        "nearly the same length.",
    },
    {
        "code": "term_variant",
        "rule": "Use the author's approved term every time. Do not vary it.",
    },
    {
        "code": "meaning",
        "rule": "Keep every number, citation, formula, negation and degree of certainty.",
    },
]
# Losing one of these changes what the paper claims.
MEANING = frozenset(
    "citation_sequence numeric_sequence percentage_sequence negative_sequence "
    "identifier_sequence formula quantity_units negation modality".split()
)
COMMAND = re.compile(r"\\(?:ref|eqref|autoref|cref|label|url|href)\*?\{[^}]*\}|\x60[^\x60]+\x60")
QUOTED = re.compile(r"“[^”]*”|``.*?''|(?<!\w)\"[^\"]*\"", re.DOTALL)
ABBREVIATION = re.compile(
    r"\b(?:e\.g|i\.e|etc|et al|cf|vs|resp|approx|Fig|Figs|Eq|Eqs|Sec|Tab|Ref|Refs|No|Dr|Prof|[A-Z])\."
)
SENTENCE = re.compile(r"\S.*?(?:[.!?][\"'”’)\]}]*(?=\s|$)|\Z)", re.DOTALL)


def _mask(text):
    """Hide what is not the author's own prose at the same length, so offsets hold."""
    for pattern in (MATH, CITE, COMMAND, QUOTED):
        text = pattern.sub(lambda m: "X" * len(m.group()), text)
    text = ABBREVIATION.sub(lambda m: m.group().replace(".", "_"), text)
    return re.sub(r"\\[a-zA-Z]+\*?", lambda m: " " * len(m.group()), text)


def sentences(text):
    """Offsets of each sentence in the original text."""
    return [m.span() for m in SENTENCE.finditer(_mask(text))]


def _search(pattern, text, start_only=False):
    compiled = re.compile(rf"(?:{pattern})", re.IGNORECASE)
    if start_only:
        found = re.match(rf"[\s\"'“(]*({pattern})", text, re.IGNORECASE)
        return [found.span(1)] if found else []
    return [m.span() for m in compiled.finditer(text)]


def _word(pattern):
    return rf"(?<![\w-])(?:{pattern})(?![\w-])"


def parse_terms(value):
    """Check {approved term: [other names]}. One name cannot mean two things."""
    if not isinstance(value, dict) or len(value) > MAX_TERMS:
        raise KGECError(f"Give up to {MAX_TERMS} terms, each with its other names")
    result = {}
    used = {}
    for term, others in value.items():
        if not isinstance(others, (list, tuple)):
            raise KGECError("Give each term a list of other names")
        names = [" ".join(str(n).split()) for n in (term, *others)]
        names = [names[0], *(n for n in dict.fromkeys(names[1:]) if n)]
        for name in names:
            if not 1 <= len(name) <= 80 or re.search(r"[,:\x00-\x1f\x7f]", name):
                raise KGECError("A term has up to 80 characters, without , or :")
            if used.setdefault(name.casefold(), names[0]) != names[0]:
                raise KGECError(f'"{name}" is listed under two terms')
        if names[0].casefold() in {n.casefold() for n in names[1:]}:
            raise KGECError(f'"{names[0]}" is listed as its own other name')
        result[names[0]] = names[1:]
    return result


def terms_from_lines(text):
    """Read the setup page's format: one `term: other name, other name` per line."""
    result = {}
    for line in text.splitlines():
        if line.strip():
            term, _, others = line.partition(":")
            if term.strip() in result:
                raise KGECError(f'"{term.strip()}" is listed twice')
            result[term.strip()] = [n for n in others.split(",") if n.strip()]
    return parse_terms(result)


def terms_to_lines(terms):
    return "\n".join(f"{k}: {', '.join(v)}" if v else k for k, v in terms.items())


def check(paragraph, text, terms=None):
    """List every place where the text breaks a rule, like compiler errors."""
    masked = _mask(text)
    result = []

    def add(code, message, start, end):
        result.append(
            item(paragraph, "language", code, message, [text[start:end]], at=[start, end])
        )

    run = []
    for sentence in SENTENCE.finditer(masked):
        start, end = sentence.span()
        body = sentence.group()
        words = len(re.findall(r"\w+(?:[-'’./]\w+)*", body))
        breaks = len(re.findall(r"[,;:](?=\s)", body))
        run = [*run[1 - RHYTHM_RUN :], (words, start)]
        counts = [n for n, _ in run]
        even = max(counts) - min(counts) <= RHYTHM_RANGE and max(counts) <= 1.5 * min(counts)
        if len(run) == RHYTHM_RUN and even:
            add(
                "sentence_rhythm",
                f"These {RHYTHM_RUN} sentences have nearly the same length. Join two "
                "related ones or shorten one.",
                run[0][1],
                end,
            )
            run = []
        if words > MAX_WORDS:
            add(
                "sentence_length",
                f"Split this sentence. It has {words} words and the limit is {MAX_WORDS}.",
                start,
                end,
            )
        if breaks > MAX_BREAKS:
            add(
                "sentence_breaks",
                f"Split this sentence. It has {breaks} commas, semicolons or colons "
                f"and the limit is {MAX_BREAKS}.",
                start,
                end,
            )
        for code, (pattern, message, *_) in PATTERNS.items():
            if code not in {"dash_aside", "trailing_clause", *START_ONLY}:
                pattern = _word(pattern)
            elif code in START_ONLY:
                pattern = rf"(?:{pattern})(?![\w-])"
            for a, b in _search(pattern, body, code in START_ONLY):
                # The actor is clear when work is cited. Side clauses and "no skills
                # were tested" often read better as they are.
                if code == "hidden_actor" and (
                    CITE.search(text[start:end]) or SIDE.search(body[:a])
                ):
                    continue
                add(code, message, start + a, start + b)
    for term, others in (terms or {}).items():
        approved = [m.span() for m in re.finditer(_word(re.escape(term)), masked, re.I)]
        for other in others:
            for m in re.finditer(_word(re.escape(other)), masked, re.I):
                # "cache" may be another name for "result cache", which contains it.
                if not any(a <= m.start() and m.end() <= b for a, b in approved):
                    add("term_variant", f'Use the approved term "{term}".', *m.span())
    return sorted(result, key=lambda f: f["at"])


def meaning(paragraph, before, after, intended=()):
    """Changes that an AI rewrite must undo, unless the author asked for them."""
    unknown = set(intended) - MEANING
    if unknown:
        raise KGECError("intended_changes can name: " + ", ".join(sorted(MEANING)))
    return [
        f
        for f in review(paragraph, before, after)
        if f["code"] in MEANING - set(intended) and not _only_moved(f, before, after)
    ]


def _only_moved(finding, before, after):
    """Splitting a sentence can reorder facts. Only a lost or new one is a change."""
    x, y = finding["before"], finding["after"]
    if finding["code"] == "quantity_units":
        x, y = quantities(before), quantities(after)
    if finding["code"] == "negation":
        # "did not find any" and "found no" deny the same number of times.
        return len(x) == len(y)
    return Counter(x) == Counter(y)


def guide(terms):
    return {
        "language": NAME,
        "rules": RULES,
        "terms": terms,
        "tries": TRIES,
        "how": "Write, send the text with paragraph_suggest, fix each finding it "
        "returns, and send it again. Write in the author's direct voice: say who did what, and "
        "never claim work or an opinion that the paper does not state. If author_style is "
        "given, match its sentence length and manner, not its facts. Do not change the meaning to satisfy a rule.",
    }
