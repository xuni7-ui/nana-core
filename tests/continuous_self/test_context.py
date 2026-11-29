import json

import pytest
from pydantic import ValidationError

from nana_core.continuity.context import (ContextAssembler, ContextPolicy, ContextRequest,
    ObservationCoverage, record_coverage, self_frame)
from nana_core.continuity.contracts import MemoryType
from nana_core.contracts import CoreError
from .conftest import evidence
from .test_memory import add
from .test_privacy import CANARY


def request(**kwargs):
    kwargs.setdefault("task_privacy_class", "PUBLIC")  # explicitly synthetic/public instruction
    return ContextRequest(entity_id="synthetic-sister", scopes=("synthetic-home",),
        task_class="reading_card", task="Prepare a synthetic reading card", **kwargs)


def policy(**kwargs):
    return ContextPolicy(policy_id="synthetic-local", allowed_scopes=("synthetic-home",),
        readable_privacy=("PUBLIC", "PROJECT", "PERSONAL"), **kwargs)


def test_self_frame_reconstruction_context_budget_sources_and_stale_delete(cognitive):
    store, memory, authority = cognitive
    mid = add(memory, evidence(memory, "relevant", CANARY), CANARY, kind=MemoryType.SELF)
    record_coverage(store, ObservationCoverage(scope="synthetic-home", start_us=100, end_us=200,
                                              status="PARTIAL", dropped_count=1))
    assembler = ContextAssembler(store, authority)
    frame = self_frame(store, authority, entity_id="synthetic-sister", scopes=("synthetic-home",),
        privacy_classes=("PERSONAL",), capabilities=("local.read",), limitations=("No execution authority",))
    assert frame.self_memory_ids == (mid,) and frame.derived
    context = assembler.assemble(request(query_terms=(CANARY,)), policy())
    assembler.validate(context, request(query_terms=(CANARY,)), policy())
    assert context.manifest.input_tokens <= context.manifest.input_limit
    assert context.manifest.coverage[0].status == "PARTIAL"
    assert CANARY in context.model_dump_json()
    assert any(mid in b.source_memory_ids for b in context.blocks)
    assert frame.identity.identity_id == context.manifest.identity_id
    memory.forget(mid, authority)
    with pytest.raises(CoreError, match="STALE_CONTEXT"):
        assembler.validate(context, request(query_terms=(CANARY,)), policy())
    replacement = assembler.assemble(request(), policy())
    assert CANARY not in replacement.model_dump_json()
    with pytest.raises(CoreError, match="INSUFFICIENT_CONTEXT_BUDGET"):
        assembler.assemble(request(max_input_tokens=256, output_reserve_tokens=0), policy())
    assert not store.all("actions") and not store.all("grants")


def test_remote_privacy_filter_and_complete_conflict_bundle(cognitive):
    store, memory, authority = cognitive
    add(memory, evidence(memory, "personal", CANARY), CANARY)
    a = add(memory, evidence(memory, "pref-a", "A", privacy="PUBLIC"), "A", predicate_key="preference.x")
    b = add(memory, evidence(memory, "pref-b", "B", privacy="PUBLIC"), "B", predicate_key="preference.x")
    assembler = ContextAssembler(store, authority)
    req, pol = request(destination="DEVELOPMENT_REMOTE"), policy(remote_privacy=("PUBLIC",))
    context = assembler.assemble(req, pol)
    assert CANARY not in context.model_dump_json()
    conflicts = [b for b in context.blocks if b.kind == "UNRESOLVED_CONFLICT"]
    assert len(conflicts) == 1 and set(conflicts[0].source_memory_ids) == {a, b}
    assert {c["text"] for c in json.loads(conflicts[0].data_json)["claims"]} == {"A", "B"}
    assert context.manifest.coverage[0].status == "UNKNOWN"
    with pytest.raises(CoreError, match="CONTEXT_SCOPE_DENIED"):
        assembler.assemble(request(), pol.model_copy(update={"allowed_scopes": ("another-scope",)}))
    with pytest.raises(CoreError, match="CONTEXT_TASK_PRIVACY_DENIED"):
        assembler.assemble(request(destination="DEVELOPMENT_REMOTE", task_privacy_class="PERSONAL"), pol)
    altered = context.model_copy(update={"blocks": context.blocks[:-1]})
    with pytest.raises(CoreError, match="CONTEXT_TAMPERED"):
        assembler.validate(altered, req, pol)
    with pytest.raises(ValidationError):
        ObservationCoverage(scope="synthetic-home", start_us=100, end_us=200, status="FULL", dropped_count=1)


def test_dialogue_uses_sourced_relationship_links_without_hydrating_unrelated_history(cognitive, monkeypatch):
    from nana_core.continuity.commitments import CommitmentCandidate, CommitmentService
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.projects import ProjectContent, ProjectService

    store, memory, authority = cognitive
    listed = add(memory, evidence(memory, "link", "Synthetic shared work"), "Synthetic shared work",
                 kind=MemoryType.RELATIONAL)
    unrelated = [
        add(memory, evidence(memory, f"dialogue-old-{number}", f"Unrelated episode {number}"),
            f"Unrelated episode {number}", kind=MemoryType.EPISODIC)
        for number in range(24)
    ]
    commitments = CommitmentService(store, authority)
    promise = commitments.propose(CommitmentCandidate(
        entity_id="synthetic-sister", scope="synthetic-home", description="Review the synthetic report",
        support_memory_ids=(listed,)))
    commitments.transition(promise, "ADOPTED", expected_revision=1, authority=authority)
    ProjectService(store, authority).save(
        project_id="synthetic-project", entity_id="synthetic-sister", scope="synthetic-home",
        content=ProjectContent(goal="Synthetic goal", current_state="Initial review"),
        source_memory_ids=(listed,), expected_revision=0, authority=authority)

    changes = []
    read = MemoryService.read

    def monitored(self, memory_id, **kwargs):
        if memory_id in unrelated:
            changes.append(memory_id)
        return read(self, memory_id, **kwargs)

    monkeypatch.setattr(MemoryService, "read", monitored)
    package = ContextAssembler(store, authority).assemble(
        request(task_privacy_class="PERSONAL"), policy(), pinned_only=True, conversation_topic="review",
    )
    links = next(block for block in package.blocks if block.kind == "RELATIONSHIP_LINKS")
    assert json.loads(links.data_json) == {
        "entity_id": "synthetic-sister", "adopted_commitment_ids": [promise],
        "shared_project_ids": ["synthetic-project"],
    }
    assert len(changes) == 0
    assert not any(block.kind in {"COMMITMENT", "PROJECT"} for block in package.blocks)
    memory.forget(listed, authority)
    replacement = ContextAssembler(store, authority).assemble(
        request(task_privacy_class="PERSONAL"), policy(), pinned_only=True, conversation_topic="review",
    )
    links = next(block for block in replacement.blocks if block.kind == "RELATIONSHIP_LINKS")
    assert json.loads(links.data_json) == {
        "entity_id": "synthetic-sister", "adopted_commitment_ids": [], "shared_project_ids": [],
    }
    assert not changes


def test_bounded_retrieval_and_hidden_counterevidence_never_loaded(cognitive, monkeypatch):
    store, memory, authority = cognitive
    for i in range(4):
        add(memory, evidence(memory, f"bounded-{i}", f"synthetic topic {i}", privacy="PUBLIC"), f"synthetic topic {i}")
    assert len(memory.query(scopes=("synthetic-home",), privacy_classes=("PUBLIC",), limit=2)) == 2
    assert memory.query_count(scopes=("synthetic-home",), privacy_classes=("PUBLIC",)) == 4
    add(memory, evidence(memory, "public-belief", "A", privacy="PUBLIC"), "A", predicate_key="private-counter")
    hidden = add(memory, evidence(memory, "hidden-correction", CANARY), CANARY, predicate_key="private-counter")
    forbidden_artifact = store.one("memories", hidden)["payload_artifact_id"]
    real_read = store.artifact
    def guarded(artifact_id):
        assert artifact_id != forbidden_artifact, "private counterevidence must not be loaded before policy"
        return real_read(artifact_id)
    monkeypatch.setattr(store, "artifact", guarded)
    with pytest.raises(CoreError, match="INSUFFICIENT_CONTRADICTION_CONTEXT"):
        ContextAssembler(store, authority).assemble(request(destination="DEVELOPMENT_REMOTE"),
                                                   policy(remote_privacy=("PUBLIC",)))
