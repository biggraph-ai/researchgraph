"""Wire contracts for the private external evaluation channel."""

from typing import Annotated, Literal

from pydantic import Field

from .schemas import Hash, Strict, Text, Time


class Offset(Strict):
    span: Text
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Lock(Strict):
    version: Literal["KGEC-lock-3.8"] = Field(alias="schema")
    variant: Literal["source", "candidate", "draft"]
    source_sha256: Hash
    binding: Hash
    text: Text
    text_sha256: Hash
    offsets: list[Offset] = Field(min_length=1)
    lock_hash: Hash


class Window(Strict):
    start: int | None
    end: int | None
    label: Text | None
    confidence: Literal["High", "Medium", "Low"] | None
    offset_verified: bool
    window_sha256: Hash | None


Fraction = Annotated[float, Field(ge=0, le=1)]


class Measurement(Strict):
    status: Literal["measured"]
    task_id: Text
    model: Text
    version: Text
    text_sha256: Hash
    returned_sha256: Hash
    exact_text: bool
    fraction_ai: Fraction
    fraction_ai_assisted: Fraction
    fraction_human: Fraction
    windows: list[Window]
    timestamp: Time


class MappedWindow(Strict):
    window: int
    spans: list[Text]
    label: Text | None
    confidence: Text | None
    action: Text


class Paragraph(Offset):
    text_sha256: Hash
    windows: list[int]


class Audit(Strict):
    submissions: int = Field(ge=0, le=1)
    polls: int = Field(ge=0, le=600)
    characters: int
    words: int
    mode: Literal["import", "submit", "resume"]
    consent: bool


class ExternalReport(Strict):
    version: Literal["KGEC-external-3.8"] = Field(alias="schema")
    origin: Literal["pangram-rest", "imported"]
    lock_hash: Hash
    measurement: Measurement
    review_queue: list[MappedWindow]
    paragraphs: list[Paragraph]
    unmapped_windows: list[int]
    audit: Audit
    note: Text
    report_hash: Hash
