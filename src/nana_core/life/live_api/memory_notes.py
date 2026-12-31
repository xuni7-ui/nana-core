"""Authenticated explicit note retention through the existing single Core IPC."""

from contextlib import closing
from typing import Literal
from pydantic import Field, model_serializer, model_validator
from .contracts import WriteRequest, Role, ApiError
from ..control import request as core_request


class MemoryNoteRequest(WriteRequest):
    text: str | None = Field(default=None, min_length=1, max_length=2048, repr=False)
    existing_note_id: str | None = Field(default=None, min_length=1, max_length=96)
    privacy_class: Literal["PUBLIC", "PROJECT", "PERSONAL"]
    consent: Literal[True]
    target_id: str | None = Field(default=None, min_length=1, max_length=96)

    # Explicit PROJECT feedback. Never infer or store a cue from ordinary chat.
    recall_cue: str | None = Field(default=None, min_length=2, max_length=64, repr=False)

    recall_exchange_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_serializer(mode="wrap")
    def compatible_receipt(self, handler):
        body = handler(self)
        if self.existing_note_id is None:
            body.pop("existing_note_id", None)
        else:
            body.pop("text", None)
        if self.recall_cue is None:
            body.pop("recall_cue", None)
        if self.recall_exchange_id is None:
            body.pop("recall_exchange_id", None)
        return body

    @model_validator(mode="before")
    @classmethod
    def explicit_consent(cls, value):
        if not isinstance(value, dict) or value.get("consent") is not True:
            raise ValueError("explicit retention consent required")
        if value.get("recall_exchange_id") is not None and (
            value.get("privacy_class") != "PROJECT" or value.get("recall_cue") is not None
        ):
            raise ValueError("one explicit project feedback source required")
        text = value.get("text")
        if value.get("existing_note_id") is not None:
            if text is not None or value.get("target_id") is not None or not value.get("recall_exchange_id"):
                raise ValueError("an existing note link requires one exchange and no edit")
        elif text is None:
            raise ValueError("a new or edited note requires text")
        if type(text) is str:
            from ..memory_notes import screen
            from ...contracts import CoreError

            try:
                screen(text)
                if value.get("recall_cue") is not None:
                    from ..memory_notes import validate_recall_cue
                    validate_recall_cue(value["recall_cue"], text, value.get("privacy_class"))
            except CoreError:
                raise ValueError("invalid memory note or retrieval feedback") from None
        return value


def save(service, principal, body):
    principal.require(Role.MANAGER)
    if body.privacy_class not in service.privacy_for(principal):
        raise ApiError("SCOPE_DENIED", 403)
    from ...storage import digest
    from .ledger import fingerprint

    request_id = "v2-note." + digest([principal.principal_id, body.idempotency_key])
    command = {
        "operation": "memory-note",
        **({"recall_exchange_id": body.recall_exchange_id} if body.recall_exchange_id else {}),
        **({"recall_cue": body.recall_cue} if body.recall_cue is not None else {}),
        "text": body.text,
        "privacy": body.privacy_class,
        "request_id": request_id,
        "target_id": body.existing_note_id or body.target_id,
        "surface_binding_id": service.binding.surface_binding_id,
        "request_digest": fingerprint(body.model_dump(mode="json")),
    }

    def before():
        service._check_surface_privacy(service.binding.surface_binding_id, body.privacy_class, retain=True)
        if command["target_id"]:
            try:
                target = _read(service, principal, command["target_id"], project_only=bool(body.existing_note_id))
            except Exception:
                raise ApiError("MEMORY_NOTE_TARGET_STALE", 409) from None
            from ..memory_notes import is_user_note
            from ...continuity.memory import PRIVACY_RANK

            if not is_user_note(target):
                raise ApiError("MEMORY_NOTE_TARGET_DENIED", 409)
            if body.existing_note_id:
                # Reuse the owner's unchanged-note contract without requiring
                # the client to resubmit the original text.
                command["text"] = target["text"]
            if PRIVACY_RANK[body.privacy_class] < PRIVACY_RANK[target["privacy_class"]]:
                raise ApiError("MEMORY_NOTE_PRIVACY_DOWNGRADE_DENIED", 403)

    def call():
        result = core_request(service.supervisor.home, command, timeout=6)
        if result.get("ok") is not True:
            raise ApiError("MEMORY_NOTE_REJECTED", 409)
        saved = result["result"]
        mid = saved.get("memory_id")
        if type(mid) is not str:
            raise ApiError("MEMORY_NOTE_UNVERIFIED", 503)
        # Independently reopen the original Store's read-only scope projection;
        # a successful dispatch or a returned ID alone is not a saved note.
        _verify(service, principal, body, mid, command=command, saved=saved)
        return saved

    return service._call(
        principal,
        body,
        "MEMORY_NOTE",
        Role.MANAGER,
        call,
        lambda row: row.get("state") == "USER_NOTE_SAVED" and row.get("nana_lived_experience") is False,
        before,
    )


def _verify(service, principal, body, mid, *, command, saved):
    from ..memory_notes import is_user_note

    if body.existing_note_id and mid != body.existing_note_id:
        raise ApiError("MEMORY_NOTE_UNVERIFIED", 503)
    unchanged = mid == command["target_id"] and (body.recall_exchange_id or body.recall_cue)
    note = _read(service, principal, mid, proof=command if unchanged else None)
    if unchanged:
        if (saved.get("note_unchanged") is not True or saved.get("correction_of") != note["correction_of"]
                or not is_user_note(note) or note["text"] != command["text"] or note["privacy_class"] != "PROJECT"):
            raise ApiError("MEMORY_NOTE_UNVERIFIED", 503)
        return
    if not is_user_note(note) or (note["text"], note["privacy_class"], note["correction_of"]) != (
        body.text,
        body.privacy_class,
        body.target_id,
    ):
        raise ApiError("MEMORY_NOTE_UNVERIFIED", 503)


def _read(service, principal, mid, *, proof=None, project_only=False):
    import sqlite3
    from ..inspector import _ReadView
    from ...continuity.memory import MemoryService

    path = service.supervisor.home / "subject/self.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        view = _ReadView(db, path, service.binding.scope, service.privacy_for(principal))
        header = view.one("memories", mid)
        if (not header or header["entity_id"] != service.binding.entity_id
                or (project_only and header["privacy_class"] != "PROJECT")):
            raise ApiError("SCOPE_DENIED", 403)
        note = MemoryService(view).read(mid)
        if (note["entity_id"], note["scope"]) != (service.binding.entity_id, service.binding.scope):
            raise ApiError("SCOPE_DENIED", 403)
        if proof:
            # A pre-existing ID and unchanged text prove nothing about this
            # feedback. Check the independent, current Core commit receipt.
            from ...continuity.records import RecordService
            from ...storage import digest

            records = RecordService(view)
            row = db.execute("SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' "
                             "AND target_id=?", ("user-note-request:" + digest(proof["request_id"]),)).fetchone()
            data = records.read(row[0])["payload"] if row and records.current_support(row[0]) else {}
            if (data.get("kind") != "USER_MEMORY_NOTE_RECEIPT" or data.get("note_unchanged") is not True
                    or data.get("memory_id") != mid or data.get("request_digest") != proof["request_digest"]):
                raise ApiError("MEMORY_NOTE_UNVERIFIED", 503)
        view.ensure_privacy_current()
        return note


def _committed_note(service, key, principal, saved, *, feedback_receipt=None):
    """Read a bound original-Core commit proof; never dispatch the note again."""
    import sqlite3
    from ...storage import digest
    from ...continuity.records import RecordService
    from ..inspector import _ReadView
    from ..memory_notes import is_user_note

    request_id = "v2-note." + digest([principal.principal_id, key])
    target = "user-note-request:" + digest(request_id)
    path = service.supervisor.home / "subject/self.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        view = _ReadView(db, path, service.binding.scope, service.privacy_for(principal))
        records = RecordService(view)
        row = db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=? ORDER BY rowid DESC LIMIT 1",
            (target,),
        ).fetchone()
        if not row or not records.current_support(row[0]):
            return None
        body = records.read(row[0])["payload"]
        if (
            body.get("kind") != "USER_MEMORY_NOTE_RECEIPT"
            or body.get("request_id") != request_id
            or body.get("request_digest") != saved["digest"]
        ):
            return None
        header = view.one("memories", body["memory_id"])
        if not header or header["entity_id"] != service.binding.entity_id:
            return None
        note = records.memory.read(body["memory_id"])
        if not is_user_note(note) or (note["entity_id"], note["scope"]) != (
            service.binding.entity_id,
            service.binding.scope,
        ):
            return None
        if feedback_receipt is not None:
            warm = feedback_receipt.result
            if ((warm and body["memory_id"] != warm.get("memory_id")) or note["privacy_class"] != "PROJECT"
                    or not body.get("recall_question_id") or body["recall_question_id"] not in records.support(row[0])):
                return None
            evidence = _question_stage(records, service.binding, body)
            if not evidence:
                return None
            stage, lesson = evidence
            result = {"recall_feedback": stage}
            if lesson and _has_reply(service, principal, records, lesson):
                result["recall_reuse"] = "RETAINED_SPACE_REPLY"
            view.ensure_privacy_current()
            return result
        view.ensure_privacy_current()
        return body


def _retained_surface(service):
    from ..config import load_config

    binding = service.binding
    return next((s for s in load_config(service.supervisor.home).surface_bindings
                 if s.binding_id == binding.surface_binding_id and s.platform == "nana.space"
                 and s.mode == "DEVELOPMENT_SHADOW_NO_SEND" and s.surface == "chat.direct"
                 and s.scope == binding.scope and s.entity_id == binding.entity_id
                 and "PROJECT" in s.retention_classes()), None)


def _has_reply(service, principal, records, lesson):
    from ..memory_notes import retained_lesson_reply
    from .contracts import Role

    if Role.CONVERSATION not in principal.roles:
        return False
    surface = _retained_surface(service)
    if not surface or not surface.enabled:
        return False
    proofs = service.ledger.verified_message_proofs(principal.principal_id)
    return retained_lesson_reply(records, surface, lesson, lambda mid, proof: proof in proofs)


def _question_stage(records, binding, body):
    """Check the original surface and question before disclosing any participation."""
    from ...continuity.retrieval_growth import correction_evidence

    mid = body["recall_question_id"]
    question = records.memory.read(mid)
    if (question["entity_id"], question["scope"], question["privacy_class"]) != (
            binding.entity_id, binding.scope, "PROJECT"):
        return None
    for (rid,) in records.store.db.execute(
        "SELECT d.record_id FROM record_dependencies d JOIN continuity_records r USING(record_id) "
        "WHERE d.parent_kind='MEMORY' AND d.parent_id=? AND d.relation_kind='SUPPORT' "
        "AND r.scope=? AND r.record_kind='RELATIONSHIP_EVENT' AND r.lifecycle='ACTIVE' "
        "AND r.privacy_class='PROJECT'", (mid, binding.scope)
    ):
        if not records.current_support(rid):
            continue
        data = records.read(rid)["payload"]
        if (data.get("person_kind") == "CONVERSATION_EXCHANGE" and data.get("user_memory_id") == mid
                and data.get("entity_id") == binding.entity_id and data.get("user_statement") == question["text"]
                and data.get("recall_span") == body.get("recall_span")
                and (data.get("recipient_context") or {}).get("binding_id") == binding.surface_binding_id):
            return correction_evidence(records, binding.entity_id, binding.scope, body, rid, data)
    return None


def _summary_handle(records, surface, source_key, event_id, principal_id, key, proof, *, interrupted):
    import hashlib
    from ...storage import digest
    from ..surfaces import SurfaceSession
    from .ledger import fingerprint

    event_key = digest([surface.binding_id, event_id])
    row = records.store.db.execute(
        "SELECT record_id FROM subject_events WHERE source_key=? AND entity_id=? "
        "AND EXISTS (SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.project.surface-summary' "
        "AND source_reference=? AND state='AVAILABLE')",
        (source_key, surface.entity_id, "summary:" + event_key)).fetchone()
    owner = hashlib.sha256(principal_id.encode()).hexdigest()
    summary_ref = fingerprint(["PROJECT_SUMMARY", principal_id, key, event_id])
    if interrupted and not row:
        # The owner can commit the approved statement before accepting
        # a dialogue event. A second operation with the same client event
        # must not inherit the first operation's withdrawal handle.
        saved = records.store.db.execute(
            "SELECT m.memory_id,m.predicate_key,json_extract(CAST(a.payload AS TEXT),'$.retention_consent_ref') "
            "FROM continuity_evidence e JOIN memories m ON m.source_evidence_id=e.evidence_id "
            "JOIN artifacts a ON a.artifact_id=e.payload_artifact_id "
            "WHERE e.source_namespace='recorded.project.surface-summary' AND e.source_reference=? "
            "AND e.state='AVAILABLE' AND m.lifecycle='ACTIVE' AND m.assessment='CURRENT' "
            "AND m.entity_id=? AND m.scope=? AND m.privacy_class='PROJECT' AND m.authority='DIRECT' "
            "AND e.source_kind='USER_STATEMENT' AND json_extract(e.provenance_json,'$.coverage')='SUMMARY'",
            ("summary:" + event_key, surface.entity_id, surface.scope)).fetchone()
        if saved and saved[1] and any(saved[2] == SurfaceSession.summary_consent(owner, event_key, saved[1], ref)
                                      for ref in (proof, summary_ref)):
            return saved[0]
        return None
    if not row or not row[0] or not records.current_support(row[0]):
        return None
    event = records.read(row[0])["payload"]["input"]
    origin = event.get("surface") or {}
    prefix = "local:shadow:" + event_key[:40] + "."
    if (origin.get("session_id") != surface.binding_id or event.get("privacy_class") != "PROJECT"
            or origin.get("source_reference") not in (
                prefix + proof, prefix + summary_ref)):
        return None
    return SurfaceSession.project_summary_id(
        records.store, surface, owner,
        origin["conversation_id"], event_id, event["interaction_signal"]["topic_key"])


def current_review_handle(service, key, principal, receipt, *, client_message_id=None):
    """Recover a supported manager action or basis. Never replay retained wording."""
    import sqlite3
    from .contracts import Completion
    from ...continuity.records import RecordService
    from ...contracts import CoreError
    from ...storage import digest
    from ..inspector import _ReadView
    from ..memory_notes import correction_receipts
    from .ledger import fingerprint

    saved = service.ledger.entry(key)
    if not saved or saved["principal"] != principal.principal_id:
        return receipt
    proof = fingerprint([principal.principal_id, key, saved["digest"]])
    binding = service.binding
    home = service.supervisor.home
    try:
        surface = _retained_surface(service)
        if not surface:
            return receipt
        path = home / "subject/self.db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            view = _ReadView(db, path, binding.scope, service.privacy_for(principal))
            records = RecordService(view)
            event_id = service.message_event_id(principal, client_message_id or receipt.client_request_id)
            source_key = "local.surface." + digest([surface.platform, surface.adapter, surface.surface,
                                                    digest([surface.binding_id, event_id])])
            if client_message_id is None:
                mid = _summary_handle(records, surface, source_key, event_id, principal.principal_id, key, proof,
                                      interrupted=receipt.state == Completion.UNKNOWN)
                if mid:
                    view.ensure_privacy_current()
                    receipt = receipt.model_copy(update={"result":{"summary_memory_ids":[mid]}})
            # A live summary proves only its own retention. Do not issue
            # feedback handles or infer how an unacknowledged turn ended.
            if receipt.state != Completion.VERIFIED:
                return receipt
            row = db.execute(
                "SELECT r.record_id FROM subject_events e JOIN subject_cycles c USING(subject_event_id) "
                "JOIN record_dependencies d ON d.parent_id=c.record_id "
                "JOIN continuity_records r ON r.record_id=d.record_id "
                "WHERE e.source_key=? AND e.entity_id=? AND d.parent_kind='RECORD' AND d.relation_kind='SUPPORT' "
                "AND r.record_kind='RELATIONSHIP_EVENT' AND r.privacy_class='PROJECT' "
                "AND r.scope=? AND r.lifecycle='ACTIVE' LIMIT 2",
                (source_key, binding.entity_id, binding.scope)).fetchall()
            if len(row) != 1 or not records.current_support(row[0][0]):
                return receipt
            rid = row[0][0]
            data = records.read(rid)["payload"]
            if (data.get("person_kind") != "CONVERSATION_EXCHANGE" or data.get("space_receipt_ref") != proof
                    or data.get("entity_id") != binding.entity_id
                    or (data.get("recipient_context") or {}).get("binding_id") != surface.binding_id):
                return receipt
            result = {}
            from ...continuity.lived_language import reviewable_video_reply
            if reviewable_video_reply(data, space_binding=surface.binding_id):
                result = {"exchange_record_id":rid, "shared_video_reply":"RETAINED_REPLY"}
            elif link := data.get("space_confirmed_link"):
                if data.get("judgment") == "WATCH" and records.current_support(link):
                    result = {"recall_basis": "CONFIRMED_LINK"}
            elif (not data.get("recall_span") and data.get("judgment") == "WATCH"
                  and (lesson := data.get("recall_lesson_record_id")) and records.current_support(lesson)):
                result = {"recall_basis": "LEARNED_METHOD"}
            elif data.get("recall_span") and not correction_receipts(view, binding.scope, data["user_memory_id"]):
                if data.get("judgment") == "ASK":
                    result = {"recall_exchange_id":rid}
                elif data.get("judgment") == "WATCH" and data.get("recall_prediction_id"):
                    result = {"exchange_record_id":rid, "recall_review":"LINK_DIFFERENT_EXISTING_NOTE",
                              "recall_basis":"LEARNED_METHOD" if data.get("recall_lesson_record_id") else "SAVED_NOTE"}
            view.ensure_privacy_current()
            return receipt.model_copy(update={"result":{**receipt.result, **result}})
    except (CoreError, OSError, sqlite3.Error, ValueError):
        return receipt


def current_feedback(service, key, principal, receipt):
    """Recheck the stage and reuse evidence without recovering text or changing the ledger."""
    saved = service.ledger.entry(key)
    if not saved or saved["principal"] != principal.principal_id:
        return receipt
    try:
        feedback = _committed_note(service, key, principal, saved, feedback_receipt=receipt)
    except Exception:
        return receipt
    if not feedback:
        return receipt
    return receipt.model_copy(update={"result": {**receipt.result, **feedback}})


def reconcile(service, key, principal, receipt):
    """Read a bound original-Core commit proof; never dispatch the note again."""
    from ..memory_notes import _receipt
    from .contracts import Completion

    if Role.MANAGER not in principal.roles:
        return receipt
    with service.write_lock:
        saved = service.ledger.entry(key)
        if not saved or saved["principal"] != principal.principal_id:
            return receipt
        try:
            body = _committed_note(service, key, principal, saved)
            if not body:
                return receipt
        except Exception:
            return receipt  # Absent/withdrawn/unavailable never means failure or retry.
        current = service.ledger.read(key, principal.principal_id)
        if current.state != Completion.UNKNOWN:
            return current
        service._record_verified(
            key, principal, _receipt(
                body["memory_id"], body.get("correction_of"), body.get("recall_cue") or body.get("recall_question_id"),
                unchanged=body.get("note_unchanged", False),
            )
        )
        service._prune_receipt_cache()
        return service.ledger.read(key, principal.principal_id)
