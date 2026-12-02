"""Versioned inputs and projections for source-backed context assembly."""

from typing import Literal

from pydantic import Field, model_validator

from ..contracts import DTO


class ObservationCoverage(DTO):
    scope: str
    start_us: int = Field(ge=0)
    end_us: int = Field(ge=0)
    status: Literal["FULL", "PARTIAL", "UNKNOWN"]
    dropped_count: int = Field(default=0, ge=0)
    disconnected: bool = False

    @model_validator(mode="after")
    def consistent(self):
        if self.end_us < self.start_us or (self.status == "FULL" and (self.dropped_count or self.disconnected)):
            raise ValueError("coverage window/loss inconsistent")
        return self


class ContextPolicy(DTO):
    policy_id: str = Field(min_length=1, max_length=96)
    allowed_scopes: tuple[str, ...] = Field(min_length=1, max_length=32)
    readable_privacy: tuple[Literal["PUBLIC", "PROJECT", "PERSONAL", "SECRET"], ...]
    remote_privacy: tuple[Literal["PUBLIC", "PROJECT", "PERSONAL"], ...] = ()


class ContextRequest(DTO):
    schema_version: Literal[1] = 1
    entity_id: str
    scopes: tuple[str, ...] = Field(min_length=1, max_length=32)
    task_class: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,96}$")
    task: str = Field(min_length=1, max_length=4096)
    task_privacy_class: Literal["PUBLIC", "PROJECT", "PERSONAL", "SECRET"] = "PERSONAL"
    query_terms: tuple[str, ...] = Field(default=(), max_length=32)
    destination: Literal["LOCAL_FIXTURE", "DEVELOPMENT_REMOTE"] = "LOCAL_FIXTURE"
    max_input_tokens: int = Field(default=12000, ge=256, le=131072)
    output_reserve_tokens: int = Field(default=512, ge=0, le=16384)


class ContextBlock(DTO):
    block_id: str
    kind: str
    data_json: str
    source_memory_ids: tuple[str, ...] = ()
    source_record_ids: tuple[str, ...] = ()
    source_evidence_ids: tuple[str, ...] = ()
    source_event_ids: tuple[str, ...] = ()


class ContextManifest(DTO):
    schema_version: Literal[1] = 1
    identity_id: str
    identity_revision: int
    state_token: str
    event_cutoff: int
    as_of_us: int
    policy_digest: str
    request_digest: str
    coverage: tuple[ObservationCoverage, ...]
    selected_ids: tuple[str, ...]
    omitted_ids: tuple[str, ...]
    omitted_total: int = 0
    omitted_tail_digest: str | None = None
    conflicts: tuple[str, ...]
    counter: str
    input_tokens: int
    input_limit: int
    retrieval_candidate_count: int
    retrieval_total_visible: int


class ContextPackage(DTO):
    manifest: ContextManifest
    blocks: tuple[ContextBlock, ...]
    content_digest: str
