"""Local-only author records and versioned aggregate profiles."""

from typing import Annotated, Literal

from pydantic import Field

from .schemas import Hash, Strict, Text

Identifier = Annotated[str, Field(pattern=r"^\S(?:.*\S)?$")]


class Sample(Strict):
    author_id: Identifier = "local"
    document_id: Identifier
    role: Identifier
    consent: bool
    provenance: Literal[
        "author_verified",
        "unverified",
        "provisional",
        "synthetic_example_not_author",
        "generated",
    ]
    split: Literal["train", "heldout"]
    text: Text
    share_with_model: bool = False


class Terms(Strict):
    preferred: dict[Text, list[Text]] = Field(default_factory=dict)
    avoid: list[Text] = Field(default_factory=list)


class Rules(Strict):
    author_id: Identifier
    roles: dict[Identifier, Terms]


class Holdout(Strict):
    document_id: Identifier
    role: Identifier
    text_hash: Hash
    features: dict[Text, float]
    distance: float | None


class Reference(Strict):
    status: Literal["documented", "provisional", "unavailable"]
    centroid: dict[Text, float]
    samples: int = Field(ge=0)
    verified_documents: int = Field(ge=0)
    approved_preferences: list[Text]


class Preference(Strict):
    author: Identifier
    role: Identifier
    span: Text
    patch_hash: Text
    preference: Text
    provenance: Literal["explicit author approval, not an author-written sample"]
    timestamp: Text
    record_hash: Hash


class Profile(Strict):
    version: Literal["KGEC-voice-3.5"] = Field(alias="schema")
    author_id: Identifier
    revision: int = Field(ge=1)
    previous_hash: Hash | None
    profile_hash: Hash
    profiles: dict[Identifier, Reference]
    rules: Rules
    training: list[Sample]
    heldout: list[Holdout]
    excluded: int = Field(ge=0)
    memory: list[Preference]
