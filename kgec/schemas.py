"""Strict wire contracts. Export with python -m kgec.schemas DIRECTORY."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
)

from .util import KGECError, digest, fingerprint, save

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(pattern=r"\S")]
SpanId = Annotated[str, Field(pattern=r"^b:[0-9]{2,}:[0-9]{2,}$")]
Relation = Literal[
    "SUPPORTED_BY",
    "QUALIFIED_BY",
    "QUALIFIES",
    "TESTS_HYPOTHESIS",
    "EXEMPLIFIED_BY",
    "DEPENDS_ON",
    "DEFINES",
]


def timestamp(value):
    if datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("Timestamp needs timezone")
    return value


Time = Annotated[str, AfterValidator(timestamp)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Evidence(Strict):
    span: SpanId
    quote: Text


class Fact(Strict):
    subject: Text
    predicate: Text
    value: Annotated[str, Field(pattern=r"^[+−-]?[0-9]+(?:[.][0-9]+)?$")]
    unit: Text
    condition: Text | None = None
    direction: Literal["more", "fewer", "less", "higher", "lower"] | None = None
    comparator: Text | None = None
    metric: Text | None = None
    citations: list[Text]


Category = Literal[
    "definition",
    "limitation",
    "hypothesis",
    "recommendation",
    "interpretation",
    "method",
    "manual",
]


class Claim(Strict):
    category: Category | None = None
    fact: Fact | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    assertion: Text
    quote: Text | None = None
    must_contain: list[Text] = Field(default_factory=list)
    must_not_contain: list[Text] = Field(default_factory=list)


class Link(Strict):
    type: Relation
    to: SpanId


class Tag(Strict):
    type: Literal[
        "concept",
        "definition",
        "limitation",
        "hypothesis",
        "experiment",
        "author",
        "equation",
        "table",
        "figure",
    ]
    quote: Text


class Annotation(Strict):
    tags: list[Tag] = Field(default_factory=list)
    role: Text = "unknown"
    claims: list[Claim | Text] = Field(min_length=1)
    links: list[Link] = Field(default_factory=list)


Annotations = dict[SpanId, Annotation]


class Suggestions(Strict):
    status: Literal["UNREVIEWED_ANNOTATION_SUGGESTIONS"]
    source_sha256: Hash
    annotations: Annotations
    instructions: Text


class Approval(Strict):
    inventory_sha256: Hash
    version: Literal["KGEC-annotations-3.4"]
    status: Literal["approved"]
    source_sha256: Hash
    annotations: Annotations
    reviewer: Text
    timestamp: Time
    review_hash: Hash


class Document(Strict):
    id: Literal["doc:original"]
    type: Literal["document"]
    sha256: Hash


class Mark(Strict):
    kind: Literal[
        "citation",
        "reference",
        "caption",
        "label",
        "bibliography",
        "bibliography_entry",
        "equation",
    ]
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    keys: list[Text] = Field(default_factory=list)


class LockedRange(Strict):
    """A range inside a block that every edit must keep verbatim."""

    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Block(Strict):
    locked: list[LockedRange] = Field(default_factory=list)
    fields: dict[Text, str] = Field(default_factory=dict)
    format: Literal["tex", "bib", "pdf", "docx", "md", "txt"]
    kind: Literal[
        "prose",
        "protected",
        "section",
        "table",
        "figure",
        "caption",
        "proof",
        "equation",
        "bibliography",
        "bibliography_entry",
        "code",
    ]
    native: int | None = Field(default=None, ge=0)
    column: Literal[0, 1, 2] | None = None
    level: int | None = Field(default=None, ge=1)
    marks: list[Mark] = Field(default_factory=list)
    keys: list[Text] = Field(default_factory=list)
    id: SpanId
    type: Literal["source_block"]
    page: int = Field(ge=1)
    block: int = Field(ge=0)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=1)
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    text: str
    sha256: Hash
    protected: bool
    policy: Literal["KEEP", "EDIT_CANDIDATE"]
    role: Text


class Obligation(Claim):
    id: Text
    type: Literal["claim_obligation"]
    annotation_status: Literal["approved"]
    review_hash: Hash


class Concept(Strict):
    id: Text
    type: Literal["concept", "move", "revision"]
    title: Text


class Anchor(Strict):
    span: SpanId
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Mention(Strict):
    fields: dict[Text, str] = Field(default_factory=dict)
    id: Text
    keys: list[Text] = Field(default_factory=list)
    type: Literal[
        "caption",
        "label",
        "proof",
        "reference",
        "bibliography_entry",
        "bibliography",
        "code",
        "section",
        "paragraph",
        "sentence",
        "entity",
        "quantity",
        "unit",
        "condition",
        "evidence",
        "definition",
        "equation",
        "table",
        "figure",
        "limitation",
        "hypothesis",
        "experiment",
        "author",
    ]
    anchor: Anchor
    text: Text


class Citation(Strict):
    id: Text
    type: Literal["citation"]
    anchor: Anchor
    text: Text
    keys: list[Text] = Field(min_length=1)


class Edge(Strict):
    type: (
        Relation
        | Literal[
            "CAPTION_OF",
            "REFERS_TO",
            "LABELS",
            "DENOTES",
            "HAS_QUANTITY",
            "MEASURED_IN",
            "UNDER_CONDITION",
            "COMPARED_WITH",
            "CITES",
            "CONTRADICTS",
            "SUBJECT",
            "ANCHORED_IN",
            "DESCRIBES",
            "AUTHORED_BY",
            "DERIVED_FROM",
            "EXTRACTED_FROM",
            "PART_OF",
            "PRECEDES",
            "CONCERNS",
            "USES_MOVE",
            "GROUNDED_IN",
            "OBSERVED_IN",
            "REVISES",
            "CONTEXT_FROM",
        ]
    )
    origin: Text = Field(alias="from")
    to: Text


GraphNode = Annotated[
    Document | Block | Obligation | Concept | Mention | Citation,
    Field(discriminator="type"),
]


class GraphData(Strict):
    version: Literal["KGEC-3.4"] = Field(alias="schema")
    source_sha256: Hash
    review: Approval | None
    nodes: list[GraphNode]
    edges: list[Edge]


class ParagraphSpec(Strict):
    id: Text
    section: Text
    objective: Text
    role: Text
    claims: list[Text] = Field(min_length=1)
    depends_on: list[Text] = Field(default_factory=list)
    preferences: list[Text] = Field(default_factory=list)


class Outline(Strict):
    version: Literal["KGEC-outline-3.3"] = Field(alias="schema")
    source_sha256: Hash
    paragraphs: list[ParagraphSpec] = Field(min_length=1)


class Neighbor(Strict):
    id: Text
    objective: Text
    role: Text


class ParaSubgraph(Strict):
    version: Literal["KGEC-paragraph-3.4"] = Field(alias="schema")
    mode: Literal["manuscript", "outline"]
    source_sha256: Hash
    paragraph_id: Text
    span: SpanId | None
    section: Text
    objective: Text
    role: Text
    preferences: list[Text]
    previous: Neighbor | None
    following: Neighbor | None
    dependencies: list[ParagraphSpec]
    depends_on: list[Text]
    claims: list[Text] = Field(min_length=1)
    prerequisite_claims: list[Text]
    missing_evidence: list[Text]
    conflicts: list[Edge]
    nodes: list[GraphNode]
    edges: list[Edge]
    status: Literal["READY_TO_DRAFT", "REVIEW_REQUIRED"]
    dependency_hash: Hash
    revision: int = Field(ge=1)
    history: list[Hash]
    version_hash: Hash


class Screen(Strict):
    decision: Literal["pass", "fail", "uncertain", "not_run"]
    issues: list[str]


class Voice(Strict):
    author_id: Text | None = None
    profile_hash: Hash | None = None
    role: Text
    source_features: dict[str, float]
    candidate_features: dict[str, float]
    reference_status: Literal["documented", "provisional", "unavailable"]
    source_distance: float | None
    candidate_distance: float | None
    interpretation: Text


class Revision(Strict):
    number: int = Field(ge=1)
    previous_hash: Hash
    text: Text
    created: Time
    revision_hash: Hash


class WritingSession(Strict):
    version: Literal["KGEC-writing-3.6"] = Field(alias="schema")
    session_id: Hash
    author_id: Text
    paragraph_id: Text
    paragraph_hash: Hash
    source_sha256: Hash
    profile_hash: Hash | None
    exclude_document: Text | None
    revisions: list[Revision]
    session_hash: Hash


class WritingReference(Strict):
    author_id: Text
    paragraph_hash: Hash
    session_hash: Hash
    revision_hash: Hash
    number: int = Field(ge=1)
    text_sha256: Hash


class OutlineDraft(Strict):
    version: Literal["KGEC-outline-draft-3.6"] = Field(alias="schema")
    status: Literal["PENDING_REVIEW"]
    paragraph_id: Text
    source_sha256: Hash
    writing: WritingReference
    claims: list[Text] = Field(min_length=1)
    text: Text


class Patch(Strict):
    writing: WritingReference | None = None
    span: SpanId
    source_sha256: Hash
    span_sha256: Hash
    context_sha256: Hash
    html: Text
    text: Text
    guards: dict[str, bool]
    semantic_screen: Screen
    obligations: list[Text] = Field(min_length=1)
    voice_measure: Voice
    patch_hash: Hash


class Decision(Strict):
    span: SpanId
    decision: Literal["REJECT", "ASK_AUTHOR", "KEEP", "PENDING_REVIEW"]
    guards: dict[str, bool] | None = None
    semantic: Screen | None = None
    reason: Text | None = None
    patch_hash: Hash | None = None


class Plan(Strict):
    version: Literal["KGEC-plan-3.2"] = Field(alias="schema")
    source_sha256: Hash
    graph_sha256: Hash
    profile_sha256: Hash
    patches: list[Patch]
    decisions: list[Decision]
    created: Time


class AssemblyItem(Strict):
    paragraph_id: Text
    objective: Text
    preferences: list[Text]
    history: list[Hash]
    revision_hashes: list[Hash]


class OutlineContext(Strict):
    source: Text
    dependencies: dict[Text, Text]


class OutlinePatch(Patch):
    outline_context: OutlineContext


class Assembly(Strict):
    version: Literal["KGEC-assembly-3.9"] = Field(alias="schema")
    source_sha256: Hash
    graph_sha256: Hash
    format: Literal["txt", "md", "tex", "docx", "pdf"]
    outline: Outline | None
    items: list[AssemblyItem] = Field(min_length=1)
    patches: list[Patch | OutlinePatch] = Field(min_length=1)
    decisions: list[Decision]
    assembly_hash: Hash


class Review(Strict):
    version: Literal["KGEC-review-3.2"]
    patch_hash: Hash
    span: SpanId
    reviewer: Text
    role: Literal["author", "technical"]
    decision: Literal["approve", "reject"]
    timestamp: Time
    preference: Text | None = None


class TechnicalDecision(Strict):
    version: Literal["KGEC-technical-3.7"]
    patch_hash: Hash
    span: SpanId
    reviewer: Text
    role: Literal["technical"]
    decision: Literal["approve", "reject", "uncertain"]
    timestamp: Time
    claim: Text
    reason: Text
    quote: Text | None
    evidence: list[Text]
    acknowledge: list[Text]
    previous_hash: Hash | None
    assessment_hash: Hash
    record_hash: Hash


class Finding(Strict):
    code: Text
    question: Text
    before: list[Text]
    after: list[Text]


ReviewStatus = Literal["PENDING", "UNCERTAIN", "REJECTED", "APPROVED"]


class ClaimReview(Strict):
    obligation: Obligation
    evidence: list[Mention]
    citations: list[Citation]
    findings: list[Finding]
    status: ReviewStatus


class PatchReview(Strict):
    span: SpanId
    patch_hash: Hash
    source: Text
    candidate: Text
    claims: list[ClaimReview]
    dependencies: dict[Text, Text]
    assessment_hash: Hash
    history: list[TechnicalDecision]
    status: ReviewStatus


class TechnicalReport(Strict):
    version: Literal["KGEC-technical-report-3.7"] = Field(alias="schema")
    source_sha256: Hash
    reviews_hash: Hash
    patches: list[PatchReview]
    status: ReviewStatus | Literal["NO_PATCHES"]


def check(model, data):
    try:
        TypeAdapter(model).validate_python(data, strict=True)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        raise KGECError(
            f"Invalid {getattr(model, '__name__', 'data')} at {error['loc']} ({error['type']})"
        ) from None
    return data


def check_plan(data):
    assembled = isinstance(data, dict) and data.get("schema") == "KGEC-assembly-3.9"
    check(Assembly if assembled else Plan, data)
    if assembled and (
        len(data["items"]) != len(data["patches"])
        or data["assembly_hash"]
        != fingerprint({k: v for k, v in data.items() if k != "assembly_hash"})
    ):
        raise KGECError("Assembly changed")
    expected = []
    for p in data["patches"]:
        origin = p.get("writing")
        if origin and (
            origin["text_sha256"] != digest(p["text"])
            or p["voice_measure"].get("author_id") != origin["author_id"]
        ):
            raise KGECError("Writing provenance mismatch")
        voice = p["voice_measure"]
        if (
            not assembled
            and voice.get("profile_hash")
            and voice["profile_hash"] != data["profile_sha256"]
        ):
            raise KGECError("Voice profile mismatch")
        if (
            fingerprint({k: v for k, v in p.items() if k != "patch_hash"})
            != p["patch_hash"]
        ):
            raise KGECError("Patch hash changed")
        expected.append((p["span"], p["patch_hash"]))
    pending = [
        (d["span"], d.get("patch_hash"))
        for d in data["decisions"]
        if d["decision"] == "PENDING_REVIEW"
    ]
    if pending != expected or len({s for s, _ in expected}) != len(expected):
        raise KGECError("Inconsistent plan decisions")
    return data


def check_reviews(rows):
    check(list[Review | TechnicalDecision], rows)
    for row in rows:
        if "preference" in row and (
            row["role"] != "author"
            or row["decision"] != "approve"
            or not row["preference"]
        ):
            raise KGECError("Invalid preference record")
    return rows


if __name__ == "__main__":
    import sys

    from .external_models import ExternalReport, Lock
    from .voice_models import Preference, Profile, Rules, Sample

    for name, model in {
        "lock": Lock,
        "external": ExternalReport,
        "writing": WritingSession,
        "outline-draft": OutlineDraft,
        "corpus": list[Sample],
        "terminology": Rules,
        "profile": Profile,
        "memory": list[Preference],
        "annotations": Annotations,
        "suggestions": Suggestions,
        "approval": Approval,
        "graph": GraphData,
        "assembly": Assembly,
        "plan": Plan,
        "reviews": list[Review | TechnicalDecision],
        "technical": TechnicalReport,
        "outline": Outline,
        "paragraph": ParaSubgraph,
    }.items():
        data = TypeAdapter(model).json_schema()
        version = {
            "assembly": "3.9",
            "lock": "3.8",
            "external": "3.8",
            "reviews": "3.7",
            "technical": "3.7",
            "writing": "3.6",
            "outline-draft": "3.6",
            "corpus": "3.5",
            "profile": "3.5",
            "memory": "3.5",
            "terminology": "3.5",
            "outline": "3.3",
            "paragraph": "3.4",
            "approval": "3.4",
            "graph": "3.4",
        }.get(name, "3.2")
        data["$id"] = f"urn:kgec:{version}:{name}"
        data["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        save(Path(sys.argv[1]) / f"{name}-{version}.json", data)
