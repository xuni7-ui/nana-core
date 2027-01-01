"""Versioned application transitions into original UDS/Inspector contracts.

No Subject constructor or OperatorAuthority. A session role admits an application
request; Core still decides WHAT/WHY and retains its original execution checks.
"""

from contextlib import closing
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from ...contracts import CoreError
from ..control import request as core_request, LIMIT
from ..inspector import inspect
from .contracts import ApiError, Completion, Envelope, Page, Role
from .ledger import OperationLedger, fingerprint

_WITHDRAWAL_OBSERVED = "WITHDRAWAL_OBSERVED_ACK_UNKNOWN"

PAGE_SECTIONS = {
    Page.HOME: ("activities", "concerns", "needs", "affect", "interests", "relationship", "goals"),
    Page.CHAT: ("decisions", "experience", "source_lifecycle"),
    Page.MEMORIES: ("experience", "provenance", "source_lifecycle"),
    Page.GOALS: ("goals", "suppressed_deferred", "unknown"),
    Page.JOURNAL: ("activities", "experience", "decisions"),
    Page.WORLD: ("world", "concerns", "source_lifecycle"),
    Page.GROWTH: ("skills", "learning", "experience"),
    Page.DEVICES: ("authority", "provider"),
    Page.RUNTIME: ("runtime", "health", "provider", "queue", "unknown", "authority"),
    Page.SETTINGS: ("authority", "provider", "suppressed_deferred"),
}


def _verified_silence(row):
    return (row.get('state')=='CORE_INPUT_REVIEWED_NO_REPLY'
        and row.get('render_state')=='C_CHOSE_SILENCE' and row.get('intention')=='NO_ACTION'
        and 'text' in row and row['text'] is None and row.get('exchange_record_id') is None
        and row.get('reply_response_id') is None and row.get('respond_to_memory_ids')==[]
        and type(row.get('raw_body_persisted')) is bool
        and type(row.get('message_memory_id')) is str
        and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',row['message_memory_id']) is not None)


class GatewayService:
    def __init__(
        self,
        supervisor,
        auth,
        state_root,
        *,
        allow_provider_configuration=False,
        allow_provider_runtime_budget=False,
        credential_resolver=None,
        platform_event_secret_refs=None,
        nanalink_observers=(),
        nanalink_bilibili_sources=(),
        nanalink_bilibili_dynamics=(),
        allow_platform_login=False,
    ):
        self.supervisor, self.auth = supervisor, auth
        self.allow_provider_configuration = allow_provider_configuration
        self.allow_provider_runtime_budget = allow_provider_runtime_budget
        self.credential_resolver = credential_resolver
        self.allow_platform_login = allow_platform_login
        from ...nanalink.login import LoginBroker
        self.platform_login = LoginBroker()
        self.binding = supervisor.binding
        self.generation = secrets.token_hex(16)
        self.ledger = OperationLedger(Path(state_root) / "operations.json")
        self.write_lock = threading.RLock()
        self._platform_fence_lock = threading.RLock()
        self._platform_fence_version = None
        self.priority_lock = threading.RLock()
        self.read_lock = threading.RLock()
        self.provider_catalog_after = 0
        self.event_sequence = 0
        self.event_digest = None
        self.events = []
        self.receipt_privacy = {}
        self.receipt_scopes = {}
        self.sequence_owner = None  # Observed original Core capability, never inferred from Gateway version.
        self.continuation_owner = None
        self.candidate_readiness_owner = None
        self.continuation_lock = threading.RLock()  # Short metadata admission, never a model wait.
        self.continuation_dispatch_lock = threading.RLock()
        self.inflight_messages = {}  # Parent bindings only; no message bodies/history.
        from .platform_events import PlatformEvents

        self.nanalink_bilibili_sources = tuple(nanalink_bilibili_sources)
        if len(self.nanalink_bilibili_sources) > 16 or any(not re.fullmatch(r"[a-z][a-z0-9._-]{0,63}", v) for v in self.nanalink_bilibili_sources):
            raise ApiError("NANALINK_SOURCE_BINDING_INVALID")
        self.nanalink_bilibili_dynamics = tuple(nanalink_bilibili_dynamics)
        if len(self.nanalink_bilibili_dynamics) > 16 or any(not re.fullmatch(r"[a-z][a-z0-9._-]{0,63}",v) for v in self.nanalink_bilibili_dynamics):
            raise ApiError("NANALINK_SOURCE_BINDING_INVALID")
        self.platform_events = PlatformEvents(self, platform_event_secret_refs or {})
        from ...nanalink.console import NanaLinkObserver
        self.nanalink_observer = NanaLinkObserver(nanalink_observers, credential_resolver)

    def _prune_receipt_cache(self):
        # Warm body visibility follows the bounded host ledger, never an
        # unbounded second dialogue history. Archived metadata has no wording.
        hot = self.ledger.document.read()['receipts']
        for cache in (self.receipt_privacy, self.receipt_scopes):
            for key in tuple(cache):
                if key not in hot:
                    cache.pop(key, None)

    def _scoped_receipt(self, key, principal):
        receipt = self.ledger.read(key, principal.principal_id)
        if (receipt.error == _WITHDRAWAL_OBSERVED
                and (Role.MANAGER not in principal.roles or "PROJECT" not in self.privacy_for(principal))):
            return receipt.model_copy(update={"error": "UNKNOWN_NEEDS_RECONCILIATION"})
        return receipt

    def _receipt(self, key, principal):
        receipt = self._scoped_receipt(key, principal)
        if receipt.state==Completion.UNKNOWN and receipt.operation=='MEMORY_NOTE':
            from .memory_notes import reconcile
            receipt=reconcile(self,key,principal,receipt)
        if receipt.state==Completion.UNKNOWN and receipt.operation=='LANGUAGE_FEEDBACK':
            receipt=self.reconcile_language_feedback(key,principal,receipt)
        # Only a warm receipt whose body was withheld has a cleared
        # watermark. A cold receipt still has no in-process metadata.
        withheld = self.receipt_privacy.get(key, "") is None
        if withheld or (receipt.result and (
            self.receipt_privacy.get(key) != self._privacy_watermark()
            or not set(self.receipt_scopes.get(key, ())) <= set(self.privacy_for(principal))
        )):
            self.ledger.volatile.pop(key, None)
            if key in self.receipt_privacy:
                self.receipt_privacy[key] = None
            return receipt.model_copy(update={"result": {"state": "BODY_WITHHELD_SOURCE_CHANGED"}})
        if (receipt.result and receipt.operation in {"MESSAGE", "MESSAGE_SEQUENCE"}
                and Role.MANAGER not in principal.roles):
            # A new login can retain the same principal ID with fewer roles.
            # Project the current view without rewriting the original receipt.
            restricted = {"recall_exchange_id", "recall_basis", "recall_review", "shared_video_reply",
                          "summary_memory_ids", "summary_correction_of"}

            def visible(row):
                return {key: value for key, value in row.items() if key not in restricted}

            result = visible(receipt.result)
            if receipt.operation == "MESSAGE_SEQUENCE" and "results" in result:
                result["results"] = [visible(row) for row in result["results"]]
            return receipt.model_copy(update={"result": result})
        return receipt

    def privacy_for(self, principal=None):
        """Intersection of host binding and explicitly granted application role.

        Old devices and metadata-only responses never inherit PERSONAL merely
        because the host later permits it. Surface/Provider/Manager gates remain.
        """
        private = principal is not None and Role.PRIVATE_CONTEXT in principal.roles
        return tuple(p for p in self.binding.privacy if p != "PERSONAL" or private)

    def envelope(self, data, *, coverage="CURRENT", refs=(), principal=None):
        status = self.supervisor.status()
        return Envelope(
            realm=self.binding.realm,
            subject_id=self.binding.subject_id,
            lineage_binding=self.binding.lineage_binding,
            owner_epoch=status["owner_epoch"],
            run_generation=self.generation,
            session_generation=self.auth.generation,
            as_of_us=time.time_ns() // 1000,
            revision=self.ledger.revision,
            coverage=coverage,
            privacy_scope=self.privacy_for(principal),
            source_refs=tuple(refs)[:32],
            capabilities={
                "memory_metadata": True,
                "memory_search": True,
                "memory_notes": True,
                "recall_existing_note_link": bool(principal and Role.MANAGER in principal.roles
                                                  and "PROJECT" in self.privacy_for(principal)),
                "conversation_feedback": True,
                "memory_use_feedback": True,
                "video_topic_sharing_feedback": True,
                "video_topic_welcome": True,
                "long_reply_feedback": True,
                "backup_status": True,
                "body_cache": False,
                "background_push": "UNAVAILABLE",
                "device_control": False,
                "social_delivery": "NOT_AUTHORIZED",
                "provider_authority": False,
                "provider_configuration_write": self.allow_provider_configuration,
                "provider_runtime_configuration": self.allow_provider_runtime_budget is True and self.allow_provider_configuration is True and self.supervisor.provider_live_authorized is True,
                "provider_readiness": True,
                "provider_candidate_readiness": (self.allow_provider_configuration is True
                    and status['process_ready'] is True
                    and self.candidate_readiness_owner == (status['owner_epoch'], status.get('source_commit'))),
                "chat_streaming": True,
                "conversation_sequence": status.get('process_ready') is True and self.sequence_owner==(status['owner_epoch'],status.get('source_commit')),
                "conversation_continuation": status.get('process_ready') is True and self.continuation_owner==(status['owner_epoch'],status.get('source_commit')),
                "provider_model_discovery": self.allow_provider_configuration and self.credential_resolver is not None,
                "native_secret_binding": self.allow_provider_configuration and self.credential_resolver is not None,
                "durable_provider_binding": bool(getattr(self.credential_resolver, "persistent", False)),
                "shared_life_retention": True,
                "conversation_history": True,
                "platform_bilibili_history": True,
                "shared_life_candidates": True,
                "notification_inbox": True,
                "background_poll_hints": True,
                "platform_configuration_write": self.allow_provider_configuration,
                "platform_native_secret_binding": self.allow_provider_configuration
                and self.credential_resolver is not None,
            },
            data=data,
        ).model_dump(mode="json")

    def bootstrap(self, principal):
        principal.require(Role.READER)
        status = self.supervisor.status()
        return self.envelope(
            {
                "host": status,
                "roles": [r.value for r in principal.roles],
                "provider": self.provider_status(retention_for=principal),
                "pages": [p.value for p in Page],
                "notifications": {
                    "foreground": "SUPPORTED_AFTER_NATIVE_PERMISSION",
                    "background": "OS_SCHEDULED_METADATA_SUBSCRIPTION",
                    "instant_push": False,
                    "physical_delivery": "NOT_RUN",
                },
                "first_life": "NOT_READY",
                "identity_provenance": "EXISTING_BOUND_SUBJECT_NOT_AUTOMATIC_GENESIS",
            },
            principal=principal,
        )

    def conversation_history(self, principal):
        principal.require(Role.CONVERSATION)
        with self.read_lock:
            self.supervisor.verify_binding()
            before = self._privacy_watermark()
            response = core_request(
                self.supervisor.home,
                {
                    "operation": "conversation-history",
                    "privacy": list(self.privacy_for(principal)),
                    "scope": self.binding.scope,
                    "entity_id": self.binding.entity_id,
                },
            )
            if response.get("ok") is not True:
                raise ApiError("CONVERSATION_HISTORY_UNAVAILABLE", 503)
            after = self._privacy_watermark()
            data = (
                response["result"] if before == after else {"items": [], "coverage": "SOURCE_CHANGED_REFRESH_REQUIRED"}
            )
            data["privacy_watermark"] = after
            # Only original body-free metadata owned by this principal; no replay.
            data['pending_receipts_coverage'] = 'RECENT_ONLY_ARCHIVED_METADATA_AVAILABLE_BY_ORIGINAL_ID'
            data["pending_receipts"] = [
                {"receipt_id": key, "state": row["receipt"]["state"]}
                for key, row in self.ledger.document.read()["receipts"].items()
                if row["principal"] == principal.principal_id
                and row["receipt"]["operation"] in {"MESSAGE","MESSAGE_SEQUENCE"}
                and row["receipt"]["state"] in {"REQUESTED", "UNKNOWN"}
            ][-32:]
            return self.envelope(data, principal=principal)

    def shared_candidates(self, principal):
        principal.require(Role.CONVERSATION)
        with self.read_lock:
            self.supervisor.verify_binding()
            before = self._privacy_watermark()
            response = core_request(
                self.supervisor.home,
                {
                    "operation": "shared-candidates",
                    "privacy": list(self.privacy_for(principal)),
                    "scope": self.binding.scope,
                    "entity_id": self.binding.entity_id,
                },
            )
            if response.get("ok") is not True:
                raise ApiError("SHARED_CANDIDATES_UNAVAILABLE", 503)
            after = self._privacy_watermark()
            data = (
                response["result"] if before == after else {"items": [], "coverage": "SOURCE_CHANGED_REFRESH_REQUIRED"}
            )
            data["privacy_watermark"] = after
            return self.envelope(data, principal=principal)

    def notification_inbox(self, principal):
        principal.require(Role.CONVERSATION)
        with self.read_lock:
            self.supervisor.verify_binding()
            before = self._privacy_watermark()
            response = core_request(
                self.supervisor.home,
                {
                    "operation": "notification-inbox",
                    "privacy": list(self.privacy_for(principal)),
                    "scope": self.binding.scope,
                    "entity_id": self.binding.entity_id,
                },
            )
            if response.get("ok") is not True:
                raise ApiError("NOTIFICATION_INBOX_UNAVAILABLE", 503)
            after = self._privacy_watermark()
            data = response["result"] if before == after else {"items": [], "state": "SOURCE_CHANGED_REFRESH_REQUIRED"}
            return self.envelope({**data, "privacy_watermark": after}, principal=principal)

    def bilibili_history(self, principal):
        principal.require(Role.READER)
        with self.read_lock:
            self.supervisor.verify_binding()
            before = self._privacy_watermark()
            response = core_request(
                self.supervisor.home,
                {
                    "operation": "bilibili-history",
                    "privacy": list(self.privacy_for(principal)),
                    "scope": self.binding.scope,
                    "entity_id": self.binding.entity_id,
                },
            )
            if response.get("ok") is not True:
                raise ApiError("BILIBILI_HISTORY_UNAVAILABLE", 503)
            after = self._privacy_watermark()
            if before != after:
                return self.envelope(
                    {"items": [], "privacy_watermark": after, "state": "SOURCE_CHANGED_REFRESH_REQUIRED"},
                    coverage="STALE",
                    principal=principal,
                )
            return self.envelope({**response["result"], "privacy_watermark": after}, principal=principal)

    def backup_status(self, principal):
        """Derived existing receipt metadata; never opens a snapshot or PC path."""
        principal.require(Role.READER)
        self.supervisor.verify_binding()
        rows = self.ledger.document.read()["receipts"].values()
        # A caller only sees receipts it owns. No backup body or host path.
        local = [
            {
                "receipt_id": r["receipt"]["receipt_id"],
                "state": r["receipt"]["state"],
                "dispatch_happened": r["receipt"]["dispatch_happened"],
                "created_at_us": r["created_at_us"],
            }
            for r in rows
            if r["principal"] == principal.principal_id and r["receipt"]["operation"] == "BACKUP"
        ][-16:]
        return self.envelope(
            {
                "local_receipts": local,
                "scope": "OWN_CALLER_METADATA_ONLY",
                "offsite_state": "STATUS_NOT_EXPOSED",
                "disaster_recovery": "NOT_QUALIFIED_BY_THIS_PROJECTION",
                "pc_delivery": "NOT_OBSERVED",
                "restore_check": "NOT_OBSERVED",
                "backup_schedule": "NOT_EXPOSED",
                "runnable_clone": False,
            },
            principal=principal,
        )

    def provider_candidate_readiness(self, principal, candidate):
        principal.require(Role.HOST_ADMIN)
        if not self.allow_provider_configuration or "PROJECT" not in self.privacy_for(principal):
            raise ApiError("PROVIDER_CONFIGURATION_DISABLED", 403)
        self.supervisor.verify_binding()
        if not self.supervisor.status()["process_ready"]:
            raise ApiError("UNAVAILABLE_CORE_STOPPED", 503)
        result = core_request(self.supervisor.home, {
            "operation": "provider-candidate-readiness", **candidate,
        }, timeout=2)
        data = result.get("result")
        if (result.get("ok") is not True or type(data) is not dict
                or data.get("candidate") != candidate or data.get("dispatch_happened") is not False
                or type(data.get("network_calls")) is not int or data["network_calls"] != 0):
            raise ApiError("PROVIDER_CANDIDATE_READINESS_UNAVAILABLE", 503)
        return self.envelope(data, principal=principal)

    def provider_status(self, *, retention_for=None):
        status = self.supervisor.status()
        self.sequence_owner = None
        self.continuation_owner = None
        self.candidate_readiness_owner = None
        if not status["process_ready"]:
            return {"state": "UNAVAILABLE_CORE_STOPPED", "real_model_qualification": "NOT_RUN_THIS_MISSION"}
        try:
            result = core_request(self.supervisor.home, {"operation": "view", "view": "status"}, timeout=2)
            if result.get("ok") is not True:
                raise ApiError("CORE_UNAVAILABLE", 503)
            capability=result['result'].get('conversation_sequence')
            if (result['result'].get('identity_id')==self.binding.subject_id
                    and type(capability) is dict and capability.get('schema_version')==1
                    and capability.get('max_inputs')==4 and capability.get('ipc_bytes')==LIMIT):
                self.sequence_owner=(status['owner_epoch'],status.get('source_commit'))
            continuation=result['result'].get('conversation_continuation')
            if (result['result'].get('identity_id')==self.binding.subject_id
                    and type(continuation) is dict and continuation.get('schema_version')==1
                    and continuation.get('max_pending')==1 and continuation.get('enabled') is True
                    and continuation.get('retained_coalescing') is False):
                self.continuation_owner=(status['owner_epoch'],status.get('source_commit'))
            candidate_readiness = result['result'].get('provider_candidate_readiness')
            if (result['result'].get('identity_id') == self.binding.subject_id
                    and type(candidate_readiness) is int and candidate_readiness == 1):
                self.candidate_readiness_owner = (status['owner_epoch'], status.get('source_commit'))
            retention = {}
            if retention_for and result["result"].get("identity_id") == self.binding.subject_id:
                # Reuse the running owner's status reply. Disk settings can be ahead of the owner.
                classes = result["result"].get("retention_classes", {})
                allowed = classes.get(self.binding.surface_binding_id) if type(classes) is dict else None
                if type(allowed) is list:
                    writable = [p for p in self.privacy_for(retention_for) if p in allowed
                                and Role.CONVERSATION in retention_for.roles]
                    states = result["result"].get("space_binding_states")
                    state = states.get(self.binding.surface_binding_id) if type(states) is dict else None
                    if state not in ("CURRENT", "DISABLED", "OWNER_RESTART_REQUIRED", "CONFIG_UNAVAILABLE"):
                        state = "UNVERIFIED"
                    retention["conversation_retention"] = {
                        "binding_state": state,
                        "recoverable_summary_ids": ["PROJECT"] if (state == "CURRENT" and "PROJECT" in writable
                                                                   and Role.MANAGER in retention_for.roles) else [],
                        "default": "TRANSIENT_TEXT",
                        "explicit_raw": writable,
                        "explicit_shared_topic_summary": [p for p in writable if p in ("PROJECT", "PERSONAL")
                                                          and Role.MANAGER in retention_for.roles],
                    }
            return {
                **retention,
                "state": result["result"].get("provider", "UNKNOWN"),
                "readiness": result["result"].get("provider_readiness", {"state": "UNAVAILABLE_OLD_RUNTIME"}),
                "real_model_qualification": "NOT_RUN_THIS_MISSION",
                "secret_value_available_to_client": False,
            }
        except (CoreError, OSError):
            return {"state": "UNKNOWN", "real_model_qualification": "NOT_RUN_THIS_MISSION"}

    def snapshot(self, principal, page):
        principal.require(Role.READER)
        page = Page(page)
        with self.read_lock:
            self.supervisor.verify_binding()
            try:
                privacy_before = self._privacy_watermark()
                view = inspect(
                    self.supervisor.home,
                    scope=self.binding.scope,
                    entity_id=self.binding.entity_id,
                    privacy=self.privacy_for(principal),
                    limit=16,
                )
            except (CoreError, OSError, ValueError):
                return self.envelope(
                    {"page": page.value, "items": [], "reason": "SOURCE_PROJECTION_UNAVAILABLE"},
                    coverage="UNAVAILABLE",
                    principal=principal,
                )
            if view.identity_id != self.binding.subject_id:
                raise ApiError("INVALID_IDENTITY", 409)
            privacy_after = self._privacy_watermark()
            if privacy_before != privacy_after:
                return self.envelope(
                    {"page": page.value, "items": [], "reason": "SOURCE_CHANGED_REFRESH_REQUIRED"},
                    coverage="STALE",
                    principal=principal,
                )
            items = []
            for name in PAGE_SECTIONS[page]:
                for row in view.sections.get(name, ()):
                    items.append({"section": name, **row.model_dump(mode="json")})
            status = self.supervisor.status()
            data = {
                "page": page.value,
                "items": items,
                "host": status,
                "resources": view.resources,
                "projection_coverage": view.coverage,
                "provider": self.provider_status(),
                "limitations": {
                    "private_history": "NOT_IMPORTED_OR_AUTHORIZED",
                    "memory_bodies": "EXPLICIT_DEVICE_AND_HOST_SCOPE",
                    "phone_control": "NO_DEVICE_AGENT",
                    "background_push": "NOT_QUALIFIED",
                },
                "privacy_watermark": privacy_after,
            }
            if page == Page.SETTINGS:
                from .provider_settings import projection

                try:
                    current = (
                        core_request(
                            self.supervisor.home, {"operation": "view", "view": "provider-settings"}, timeout=2
                        )
                        if status["process_ready"]
                        else {}
                    )
                    data["provider_settings"] = (
                        current["result"] if current.get("ok") is True else projection(self.supervisor.home)
                    )
                except (CoreError, OSError, ValueError):
                    data["provider_settings"] = {"state": "UNAVAILABLE", "no_default_provider_selected": True}
            if page == Page.MEMORIES:
                data["memories"] = self._memories(principal)
                if self._privacy_watermark() != privacy_after:
                    return self.envelope(
                        {"page": page.value, "items": [], "memories": [], "reason": "SOURCE_CHANGED_REFRESH_REQUIRED"},
                        coverage="STALE",
                        principal=principal,
                    )
            if page == Page.DEVICES:
                state = (
                    core_request(self.supervisor.home, {"operation": "platform-status"}, timeout=2)
                    if status["process_ready"]
                    else {}
                )
                channels = state.get("result", {}).get("channels", []) if state.get("ok") is True else []
                data["surfaces"] = [
                    {"platform": "nana.space", "state": "BOUND_TO_THIS_SUBJECT"},
                    *[{"platform": c["platform"] + "." + c["channel_id"], "state": c["state"]} for c in channels],
                    {"platform": "android.device-control", "state": "NO_DEVICE_AGENT"},
                ]
                data["platform_runtime"] = state.get("result", {"state": "OWNER_UNAVAILABLE"})
            if page == Page.RUNTIME and Role.HOST_ADMIN in principal.roles:
                data["registered_releases"] = [
                    {"release_id": release.release_id, "source_commit": release.source_commit}
                    for release in self.supervisor.releases.values()
                ]
            coverage = "CURRENT" if status["process_ready"] else "STALE"
            if not items and coverage == "CURRENT":
                coverage = "NO_DATA"
            refs = tuple(dict.fromkeys(r["reference"] for r in items))[:32]
            return self.envelope(data, coverage=coverage, refs=refs, principal=principal)

    def _privacy_watermark(self):
        # Original Inspector already validated the original journal. Hash only,
        # no second memory or deletion authority and no exposed host path.
        from ...continuity.privacy import _load
        # The owner holds the only deletion authority. A read-only BFF must
        # synchronize changed platform consent before projecting old evidence.
        import sqlite3
        config = self.supervisor.home / 'life.json'
        database = self.supervisor.home / 'subject/self.db'
        def version():
            st=config.stat()
            return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns
        try:
            with self._platform_fence_lock:
                for _ in range(3):
                    before=version()
                    if before == self._platform_fence_version:
                        break
                    db=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=2)
                    try:
                        row=db.execute("SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.platform.bilibili.dynamic' LIMIT 1").fetchone()
                    finally:
                        db.close()
                    if row:
                        result=core_request(self.supervisor.home,{'operation':'platform-privacy-safe-point'},timeout=5)
                        if result.get('ok') is not True or result.get('result',{}).get('state')!='CURRENT':
                            raise CoreError('PLATFORM_SOURCE_FENCE_UNAVAILABLE')
                    after=version()
                    if before==after:
                        self._platform_fence_version=after
                        break
                else:
                    raise CoreError('PLATFORM_SOURCE_CONFIG_CHANGED_RETRY_READ')
        except (OSError,sqlite3.Error,CoreError,ValueError,TypeError):
            raise ApiError('PLATFORM_SOURCE_FENCE_UNAVAILABLE',503) from None

        side = Path(str(self.supervisor.home / "subject/self.db") + ".privacy.json")
        link = _load(side)
        anchor = Path(link.get("anchor_path", str(side)))
        return hashlib.sha256(anchor.read_bytes()).hexdigest()

    def events_since(self, principal, cursor=None):
        principal.require(Role.READER)
        with self.read_lock:
            snapshot = self.snapshot(principal, Page.HOME)
            stable = {
                "items": snapshot["data"].get("items", []),
                "host": snapshot["data"].get("host", {}),
                "privacy": snapshot["data"].get("privacy_watermark"),
                "revision": snapshot["revision"],
            }
            value = fingerprint(stable)
            if value != self.event_digest:
                self.event_sequence += 1
                self.event_digest = value
                self.events.append(
                    {
                        "sequence": self.event_sequence,
                        "kind": "INVALIDATE_SCOPED_SNAPSHOT",
                        "as_of_us": snapshot["as_of_us"],
                        "source_refs": [],  # Shared invalidation ring contains no private references.
                    }
                )
                self.events = self.events[-64:]
            gap = False
            sequence = 0
            if cursor:
                parts = cursor.split(".")
                if len(parts) != 2 or parts[0] != self.generation or not parts[1].isdigit():
                    gap = True
                else:
                    sequence = int(parts[1])
                    gap = sequence > self.event_sequence or (self.events and sequence < self.events[0]["sequence"] - 1)
            events = [] if gap else [e for e in self.events if e["sequence"] > sequence][:32]
            return self.envelope(
                {
                    "cursor": self.generation + "." + str(self.event_sequence),
                    "gap": bool(gap),
                    "snapshot_required": bool(gap),
                    "events": events,
                    "no_command_replay": True,
                },
                principal=principal,
            )

    @staticmethod
    def _operation_payload(body, operation):
        payload = body.model_dump(mode="json")
        if operation == "MESSAGE" and payload.get("require_model") is False:
            payload.pop("require_model")  # Preserve v2 receipt fingerprints.
        if operation == "MESSAGE" and payload.get("retain_shared_life") is False:
            payload.pop("retain_shared_life")
        return payload

    def _prepare(self, principal, body, operation, role):
        principal.require(role)
        payload = self._operation_payload(body, operation)
        old = self.ledger.prior(body.idempotency_key, principal.principal_id, payload)
        if old:
            return old
        if body.run_generation != self.generation:
            raise ApiError("STALE_RUN_NO_REPLAY", 409)
        status = self.supervisor.status()
        if body.owner_epoch != status["owner_epoch"]:
            raise ApiError("STALE_EPOCH", 409)
        self.ledger.reserve(
            body.idempotency_key,
            principal.principal_id,
            payload,
            operation,
            body.expected_revision,
            body.client_request_id,
        )
        return None

    def _record_verified(self, key, principal, result, *, privacy_before=None):
        # Verification belongs to the owner. Losing the privacy view after
        # that point can only withhold the body, never undo the terminal state.
        scopes = self.privacy_for(principal)
        try:
            watermark = privacy_before if privacy_before is not None else self._privacy_watermark()
        except (ApiError, CoreError, OSError):
            watermark = None
        self.ledger.transition(key, Completion.VERIFIED, result=result if watermark is not None else None)
        self.receipt_privacy[key] = watermark
        self.receipt_scopes[key] = scopes

    def _call(self, principal, body, operation, role, call, verify, before=None, *, priority=False, dispatch_lock=None, bind_privacy_before=False):
        # Receipt metadata CAS is independently locked. Only existing restrictive
        # controls may bypass the long conversational dispatch lock; the original
        # owner still serializes actual effects at its transport-wait safe point.
        with (dispatch_lock if dispatch_lock is not None else self.priority_lock if priority else self.write_lock):
            old = self._prepare(principal, body, operation, role)
            if old:
                return self.envelope(
                    self._receipt(body.idempotency_key, principal).model_dump(mode="json"), principal=principal
                )
            key = body.idempotency_key
            try:
                if before is not None:
                    before()
            except ApiError as exc:
                self.ledger.transition(key, Completion.REJECTED, error=exc.code)
                return self.envelope(
                    self.ledger.read(key, principal.principal_id).model_dump(mode="json"), principal=principal
                )
            try:
                # Persist dispatch intention before any possible real effect.
                self.ledger.transition(key, Completion.RUNNING, dispatched=True)
                privacy_before = self._privacy_watermark() if bind_privacy_before else None
                result = call()
                if not verify(result):
                    raise ApiError("RESULT_UNVERIFIED", 503)
            except Exception as exc:
                # An observation about the source cannot settle the command.
                error = "UNKNOWN_NEEDS_RECONCILIATION"
                if operation == "WITHDRAW" and isinstance(exc, ApiError) and exc.code == _WITHDRAWAL_OBSERVED:
                    error = exc.code
                self.ledger.transition(key, Completion.UNKNOWN, error=error)
            else:
                self._record_verified(key, principal, result, privacy_before=privacy_before)
            self._prune_receipt_cache()
            receipt=(self._receipt(key,principal) if bind_privacy_before or self.receipt_privacy.get(key, "") is None
                else self.ledger.read(key,principal.principal_id))
            return self.envelope(
                receipt.model_dump(mode="json"), principal=principal
            )

    def _committed_language_feedback(self, key, principal, *, video=False):
        """Verify the original review and its live source in one read snapshot."""
        import sqlite3
        from ...continuity.records import RecordService
        from ...storage import digest
        from ..inspector import _ReadView

        if Role.MANAGER not in principal.roles:
            return None
        saved=self.ledger.entry(key)
        if not saved or saved['principal']!=principal.principal_id:
            return None
        sample_id='web-review.'+digest([principal.principal_id,key])
        path=self.supervisor.home / 'subject/self.db'
        try:
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                db.row_factory=sqlite3.Row
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                view=_ReadView(db,path,self.binding.scope,self.privacy_for(principal))
                records=RecordService(view)
                event=db.execute("SELECT data_json FROM events WHERE source_namespace='language.review' AND source_key=?",(sample_id,)).fetchone()
                if not event:return None
                rid=json.loads(event[0])['data']['record_id']
                row=records.read(rid);payload=row['payload']
                sample=payload.get('sample',{})
                if (payload.get('person_kind')!='LIVED_LANGUAGE_SAMPLE'
                        or payload.get('request_digest')!=saved['digest']
                        or sample.get('sample_id')!=sample_id
                        or sample.get('provenance')!='USER_PROVIDED_REVIEW'
                        or sample.get('body_storage')!='DEPENDENT_RECORD'
                        or not records.current_support(rid)):
                    return None
                exchange=records.read(sample['review_target'])
                if exchange['payload'].get('entity_id')!=self.binding.entity_id:
                    return None
                if video:
                    from ...continuity.lived_language import current_video_review, reviewable_video_reply
                    turn = exchange['payload']
                    if (exchange['privacy_class'] != 'PROJECT' or not payload.get('video_topic_sharing')
                            or not reviewable_video_reply(turn, space_binding=self.binding.surface_binding_id)
                            or not records.current_support(sample['review_target'])):
                        return None
                    result = current_video_review(view, self.binding.scope, self.binding.entity_id,
                                                  turn['topic'], rid)
                view.ensure_privacy_current()
                return result if video else rid
        except Exception:
            return None

    def reconcile_language_feedback(self, key, principal, receipt):
        """Only a matching original commit can settle UNKNOWN; never resend."""
        with self.write_lock:
            rid = self._committed_language_feedback(key, principal)
            if not rid:
                return receipt
            current=self.ledger.read(key,principal.principal_id)
            if current.state!=Completion.UNKNOWN:return current
            self._record_verified(key,principal,{'state':'EXPLICIT_FEEDBACK_SAVED',
                'sample_record_id':rid,'delivery_proven':False,'human_naturalness_qualified':False,
                'learning_state':'NOT_RECONCILED','reconciled_from_original_commit':True})
            self._prune_receipt_cache()
            return self.ledger.read(key,principal.principal_id)

    def language_feedback(self, principal, body):
        """Retain an explicit review through the original owner, not delivery proof."""
        import sqlite3
        from ...continuity.records import RecordService
        from ...continuity.lived_language import LanguageSample, response_matches, reviewable_video_reply
        from ...storage import canonical, digest
        from ..inspector import _ReadView

        principal.require(Role.MANAGER)
        sample=body.sample.model_copy(update={'sample_id':'web-review.'+digest([principal.principal_id,body.idempotency_key])})

        def read_record(record_id):
            path=self.supervisor.home / 'subject/self.db'
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                db.row_factory=sqlite3.Row
                db.execute('PRAGMA query_only=ON')
                db.execute('BEGIN')
                view=_ReadView(db,path,self.binding.scope,self.privacy_for(principal))
                records=RecordService(view)
                row=records.read(record_id)
                if not records.current_support(record_id):
                    raise ApiError('FEEDBACK_SOURCE_UNAVAILABLE',409)
                view.ensure_privacy_current()
                return row

        def before():
            try:
                exchange=read_record(body.exchange_record_id)
            except CoreError:
                raise ApiError('FEEDBACK_SOURCE_UNAVAILABLE',409) from None
            payload=exchange['payload']
            if sample.video_topic_sharing and (exchange['privacy_class']!='PROJECT'
                    or not reviewable_video_reply(payload, space_binding=self.binding.surface_binding_id)):
                raise ApiError('VIDEO_REVIEW_BINDING_REQUIRED',409)
            if (sample.provenance!='USER_PROVIDED_REVIEW' or sample.human_judgment=='UNREVIEWED'
                    or sample.review_target!=body.exchange_record_id
                    or payload.get('person_kind')!='CONVERSATION_EXCHANGE'
                    or payload.get('entity_id')!=self.binding.entity_id
                    or exchange['scope']!=self.binding.scope
                    or not response_matches(sample,payload.get('assistant_utterance'),body.response_sha256)):
                raise ApiError('FEEDBACK_TURN_MISMATCH',409)

        def call():
            response=core_request(self.supervisor.home,{'operation':'language-feedback',
                'sample':sample.model_dump(mode='json'),'exchange_record_id':body.exchange_record_id,
                **({'response_sha256':body.response_sha256} if body.response_sha256 is not None else {}),
                'request_digest':fingerprint(body.model_dump(mode='json'))})
            if response.get('ok') is not True:
                raise ApiError('FEEDBACK_CORE_UNCONFIRMED',503)
            result=response['result']
            record=read_record(result['sample_record_id'])
            saved=LanguageSample.model_validate_json(canonical(record['payload']['sample']))
            expected=sample.model_copy(update={'body_storage':'DEPENDENT_RECORD','memory_use':None,'video_topic_sharing':None})
            use=sample.memory_use.model_dump(mode='json') if sample.memory_use else None
            if (saved!=expected or record['payload'].get('memory_use_feedback')!=use
                    or record['payload'].get('video_topic_sharing')!=sample.video_topic_sharing
                    or record['payload'].get('response_sha256')!=body.response_sha256):
                raise ApiError('FEEDBACK_COMMIT_UNVERIFIED',503)
            return {**result,'state':'EXPLICIT_FEEDBACK_SAVED','delivery_proven':False}

        return self._call(principal,body,'LANGUAGE_FEEDBACK',Role.MANAGER,call,
            lambda result:result.get('state')=='EXPLICIT_FEEDBACK_SAVED',before)

    def _recall_receipt(self, principal, body, binding_id, row):
        safe = {}
        if (Role.MANAGER in principal.roles and body.retain_shared_life and body.privacy_class == "PROJECT"
                and binding_id == self.binding.surface_binding_id
                and row.get("raw_body_persisted") is True and row.get("exchange_record_id")):
            if row.get("shared_video_reply") == "RETAINED_REPLY":
                # The manager can review this retained exchange. A natural
                # follow-up need not disclose a prior candidate identifier.
                safe["shared_video_reply"] = "RETAINED_REPLY"
            if row.get("judgment") == "ASK" and row.get("recall_exchange_id") == row["exchange_record_id"]:
                safe["recall_exchange_id"] = row["recall_exchange_id"]
            elif row.get("judgment") == "WATCH" and row.get("recall_review") == "LINK_DIFFERENT_EXISTING_NOTE":
                safe["recall_review"] = row["recall_review"]
            if row.get("judgment") == "WATCH" and row.get("recall_basis") in (
                "LEARNED_METHOD", "SAVED_NOTE", "CONFIRMED_LINK"
            ):
                safe["recall_basis"] = row["recall_basis"]
        return safe

    def _check_surface_privacy(self, binding_id, privacy, *, retain):
        from ..config import load_config

        try:
            bindings = load_config(self.supervisor.home).surface_bindings
        except (CoreError, OSError, ValueError):
            raise ApiError("SURFACE_CONFIG_UNAVAILABLE", 503) from None
        surface = next((b for b in bindings if b.binding_id == binding_id), None)
        if not surface or not surface.enabled or privacy not in surface.permitted_privacy:
            raise ApiError("SURFACE_PRIVACY_NOT_BOUND", 403)
        if retain and privacy not in surface.retention_classes():
            raise ApiError("SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED", 403)

    def send_sequence(self,principal,body):
        if body.privacy_class not in self.privacy_for(principal):raise ApiError('SCOPE_DENIED',403)
        observations=[]
        proof = None
        if body.retain_shared_life and body.privacy_class == "PROJECT" and Role.MANAGER in principal.roles:
            proof = fingerprint([principal.principal_id, body.idempotency_key,
                                 fingerprint(self._operation_payload(body, "MESSAGE_SEQUENCE"))])
        for message in body.messages:
            event_id = self.message_event_id(principal, message.client_message_id)
            observations.append({'binding_id':self.binding.surface_binding_id,'event_id':event_id,
                'thread_id':body.thread_id,'topic':body.topic,'text':message.text,
                'privacy_class':body.privacy_class,'retain_shared_life':body.retain_shared_life})
            if proof:
                observations[-1]['space_receipt_ref'] = proof
        command={'operation':'surface-sequence','observations':observations}
        if len(json.dumps(command).encode())>=LIMIT:raise ApiError('CORE_INPUT_BOUND',413)

        def before():
            self.supervisor.verify_binding()
            self.provider_status()  # Original read-only status; old/stopped Core never gets a batch.
            status=self.supervisor.status()
            if not status['process_ready'] or self.sequence_owner!=(status['owner_epoch'],status.get('source_commit')):
                raise ApiError('CONVERSATION_SEQUENCE_UNAVAILABLE',409)
            self._check_surface_privacy(self.binding.surface_binding_id, body.privacy_class, retain=body.retain_shared_life)
            if body.require_model:
                from ...continuity.dialogue_shadow.bridge import LiteralSpanInterpreter
                if any(LiteralSpanInterpreter().interpret(m.text).kind in {'DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY'} for m in body.messages):
                    return  # Literal boundary still reaches original C without a model bill.
                try:ready=core_request(self.supervisor.home,{'operation':'provider-readiness','privacy':body.privacy_class},timeout=2)
                except (CoreError,OSError):raise ApiError('PROVIDER_READINESS_UNAVAILABLE',503) from None
                state=ready.get('result',{}).get('state') if ready.get('ok') is True else 'PROVIDER_READINESS_UNAVAILABLE'
                if state!='READY_LOCAL_GATES':raise ApiError(state if isinstance(state,str) else 'PROVIDER_READINESS_UNAVAILABLE',409)
                # SurfaceSession interprets every new input. With no literal
                # boundary, only retained inputs each need their own render.
                from ..readiness import projected_budget_block
                size = len(body.messages)
                try:
                    block = projected_budget_block(ready["result"]["budget"],
                        calls=size * 2 if body.retain_shared_life else size + 1)
                except (KeyError, TypeError):
                    raise ApiError("PROVIDER_READINESS_UNAVAILABLE", 503) from None
                if block:
                    raise ApiError(block, 409)

        def call():
            response=core_request(self.supervisor.home,command)
            if response.get('ok') is not True:raise ApiError('CORE_SEQUENCE_UNVERIFIED',409)
            value=response['result'];rows=value.get('results',[])
            if value.get('state')!='SHADOW_SEQUENCE_REVIEWED' or len(rows)!=len(body.messages):
                raise ApiError('CORE_SEQUENCE_UNVERIFIED',503)
            safe=[]
            allowed={'state','text','provider_state','render_state','mode','judgment','intention','message_memory_id',
                'exchange_record_id','raw_body_persisted','route','respond_to_memory_ids'}
            for message,row in zip(body.messages,rows):
                if (row.get('state') not in {'SHADOW_REPLY_CANDIDATE','SHADOW_INPUT_REVIEWED_NO_REPLY','ALREADY_REVIEWED_NO_REPLAY','ALREADY_REVIEWED_SOURCE_RETIRED'}
                        and not _verified_silence(row)):
                    raise ApiError('CORE_SEQUENCE_UNVERIFIED',503)
                safe.append({**{k:v for k,v in row.items() if k in allowed},
                    **self._recall_receipt(principal, body, self.binding.surface_binding_id, row),
                    'client_message_id':message.client_message_id,'external_delivery':False})
            return {'state':'SUBJECT_SEQUENCE_REVIEWED','results':safe,'coalesced':value.get('coalesced') is True,
                'external_delivery':False,'completion_kind':'SUBJECT_REVIEW_NOT_SOCIAL_DELIVERY'}

        return self._call(principal,body,'MESSAGE_SEQUENCE',Role.CONVERSATION,call,
            lambda result:result.get('state')=='SUBJECT_SEQUENCE_REVIEWED',before,
            bind_privacy_before=True)

    @staticmethod
    def message_event_id(principal, client_id):
        return "v2." + hashlib.sha256((principal.principal_id + "\0" + client_id).encode()).hexdigest()[:56]

    def send(self, principal, body, *, surface_binding_id=None, progress=None):
        principal.require(Role.CONVERSATION)
        if body.privacy_class not in self.privacy_for(principal):
            raise ApiError("SCOPE_DENIED", 403)
        if body.approved_summary is not None:
            principal.require(Role.MANAGER)
        parent_key=(principal.principal_id,body.client_request_id)
        context=(principal,surface_binding_id or self.binding.surface_binding_id,body.thread_id,
            body.topic,body.privacy_class,body.run_generation,body.owner_epoch)
        continuation=None
        event_id = self.message_event_id(principal, body.client_request_id)
        observation = {
            "binding_id": surface_binding_id or self.binding.surface_binding_id,
            "event_id": event_id,
            "thread_id": body.thread_id,
            "topic": body.topic,
            "text": body.text,
            "privacy_class": body.privacy_class,
            "retain_shared_life": body.retain_shared_life,
        }
        if (body.retain_shared_life and body.privacy_class == "PROJECT" and Role.MANAGER in principal.roles
                and observation["binding_id"] == self.binding.surface_binding_id):
            # Bind only this retained exchange to the original operation.
            # A repeated client event ID alone does not identify a receipt.
            observation["space_receipt_ref"] = fingerprint(
                [principal.principal_id, body.idempotency_key, fingerprint(self._operation_payload(body, "MESSAGE"))])
        elif (body.approved_summary is not None and body.privacy_class == "PROJECT"
              and observation["binding_id"] == self.binding.surface_binding_id):
            # No hash of unretained chat text in the subject event.
            observation["space_receipt_ref"] = fingerprint(
                ["PROJECT_SUMMARY", principal.principal_id, body.idempotency_key, event_id])
        if body.shared_video_candidate_id:
            observation["shared_video_candidate_id"] = body.shared_video_candidate_id
        if body.approved_summary is not None:
            observation.update(approved_summary=body.approved_summary, summary_authorization=body.summary_authorization,
                               summary_owner_ref=hashlib.sha256(principal.principal_id.encode()).hexdigest(),
                               summary_correction_of=body.summary_correction_of)
        command = {"operation": "surface-stream" if progress is not None else "surface", "observation": observation}
        if len(json.dumps(command).encode()) >= LIMIT:
            raise ApiError("CORE_INPUT_BOUND", 413)

        if body.continuation_of is not None:
            # Receipt reads remain possible after the private admission window
            # closes. This is the same payload/principal fingerprint as _prepare.
            old=self.ledger.prior(body.idempotency_key,principal.principal_id,self._operation_payload(body,'MESSAGE'))
            if old:
                return self.envelope(self._receipt(body.idempotency_key,principal).model_dump(mode='json'),principal=principal)
            status=self.supervisor.status()
            with self.continuation_lock:
                parent=self.inflight_messages.get((principal.principal_id,body.continuation_of))
                if (not parent or not parent['accepting'] or parent['claimed']
                        or body.continuation_of==body.client_request_id or body.retain_shared_life
                        or parent['context']!=context or (body.require_model and not parent['require_model'])
                        or body.run_generation!=self.generation
                        or self.continuation_owner!=(status['owner_epoch'],status.get('source_commit'))
                        or not status.get('process_ready')):
                    # Before ledger reservation/Core dispatch; ordinary input can
                    # still be submitted after the parent finishes, with consent.
                    raise ApiError('CONTINUATION_WINDOW_CLOSED',409)
                parent['claimed']=True;parent['done'].clear();continuation=parent

        def call():
            slot=None
            status=self.supervisor.status()
            if (continuation is None and not body.retain_shared_life and body.approved_summary is None
                    and body.shared_video_candidate_id is None
                    and self.continuation_owner==(status['owner_epoch'],status.get('source_commit'))
                    and status.get('process_ready')):
                slot={'context':context,'require_model':body.require_model,'accepting':True,
                    'claimed':False,'done':threading.Event()}
                slot['done'].set()
                with self.continuation_lock:self.inflight_messages[parent_key]=slot
            try:
                result = (core_request(self.supervisor.home, command, progress=progress) if progress is not None
                    else core_request(self.supervisor.home, command))
            finally:
                if slot is not None:
                    with self.continuation_lock:slot['accepting']=False
                    # Hold the existing ordinary write lane until this admitted
                    # child settles. Priority controls keep their independent lane.
                    from ..config import load_config
                    limit=2*load_config(self.supervisor.home).provider_timeout_ms/1000+35
                    complete=slot['done'].wait(limit)
                    with self.continuation_lock:self.inflight_messages.pop(parent_key,None)
                    if not complete:raise ApiError('CONTINUATION_RESULT_UNKNOWN',503)
            if result.get("ok") is not True:
                raise ApiError("CORE_INPUT_REJECTED", 409)
            row = result["result"]
            silence = _verified_silence(row)
            if row.get('state')=='CORE_INPUT_REVIEWED_NO_REPLY' and not silence:
                raise ApiError('CORE_REPLY_UNVERIFIED',503)
            safe = {
                k: row[k]
                for k in (
                    "state",
                    "text",
                    "provider_state",
                    "render_state",
                    "mode",
                    "judgment",
                    "intention",
                    "message_memory_id",
                    "exchange_record_id",
                    "raw_body_persisted",
                    "route",
                    "respond_to_memory_ids",
                    "reply_response_id",
                )
                if k in row
            }
            safe.update(self._recall_receipt(principal, body, observation["binding_id"], row))
            if body.approved_summary is not None and not row.get("state", "").startswith("ALREADY_REVIEWED"):
                ids = row.get("summary_memory_ids")
                if (type(ids) is not list or len(ids) != 1 or type(ids[0]) is not str
                        or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", ids[0])
                        or row.get("raw_body_persisted") is not body.retain_shared_life):
                    raise ApiError("SURFACE_SUMMARY_UNVERIFIED", 503)
                safe["summary_memory_ids"] = ids
                if body.summary_correction_of is not None:
                    if row.get("summary_correction_of") != body.summary_correction_of:
                        raise ApiError("SURFACE_SUMMARY_UNVERIFIED", 503)
                    safe["summary_correction_of"] = body.summary_correction_of
            if body.shared_video_candidate_id and not row.get("state", "").startswith("ALREADY_REVIEWED"):
                if row.get("shared_video_candidate_id") != body.shared_video_candidate_id:
                    raise ApiError("SHARED_VIDEO_REPLY_UNVERIFIED", 503)
                safe["shared_video_candidate_id"] = body.shared_video_candidate_id
            # Older clients read absence as no reply binding. An empty list on
            # an individual receipt signaled malformed coalesced speech.
            if silence:
                safe.pop('respond_to_memory_ids')
            safe.update(external_delivery=False, completion_kind="SUBJECT_REVIEW_NOT_SOCIAL_DELIVERY")
            return safe

        def before():
            self.supervisor.verify_binding()
            self._check_surface_privacy(observation["binding_id"], body.privacy_class,
                                        retain=body.retain_shared_life or body.approved_summary is not None)
            if not body.require_model:
                return
            if continuation is not None:
                return  # Parent passed local readiness; original Core checks each new cognition.
            from ...continuity.dialogue_shadow.bridge import LiteralSpanInterpreter

            meaning = LiteralSpanInterpreter().interpret(body.text)
            if (
                meaning.kind in {"DECLINE_DEPTH", "DECLINE_DELIVERY", "REOPEN", "REOPEN_DELIVERY"}
                and meaning.basis == "LITERAL_SPAN"
            ):
                return  # Original C still reviews the boundary, without a model bill.
            try:
                ready = core_request(
                    self.supervisor.home, {"operation": "provider-readiness", "privacy": body.privacy_class}, timeout=2
                )
            except (CoreError, OSError):
                raise ApiError("PROVIDER_READINESS_UNAVAILABLE", 503) from None
            state = (
                ready.get("result", {}).get("state") if ready.get("ok") is True else "PROVIDER_READINESS_UNAVAILABLE"
            )
            if state != "READY_LOCAL_GATES":
                raise ApiError(state if isinstance(state, str) else "PROVIDER_READINESS_UNAVAILABLE", 409)

        def verified_review(row):
            if row.get('state') in {'SHADOW_REPLY_CANDIDATE','CORE_INPUT_REVIEWED_NO_REPLY','ALREADY_REVIEWED_NO_REPLAY','ALREADY_REVIEWED_SOURCE_RETIRED'}:
                return True
            return (row.get('state')=='SHADOW_INPUT_REVIEWED_NO_REPLY'
                and row.get('render_state')=='DEFERRED_TO_CONTINUATION' and 'text' in row and row['text'] is None
                and row.get('exchange_record_id') is None and row.get('raw_body_persisted') is False
                and row.get('respond_to_memory_ids')==[] and row.get('reply_response_id') is None
                and type(row.get('message_memory_id')) is str
                and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}',row['message_memory_id']) is not None)

        try:
            return self._call(principal,body,"MESSAGE",Role.CONVERSATION,call,verified_review,before,
                dispatch_lock=self.continuation_dispatch_lock if continuation is not None else None,
                bind_privacy_before=True)
        finally:
            if continuation is not None:continuation['done'].set()

    def command(self, principal, body):
        principal.require(Role.MANAGER)
        op = body.operation
        if op in {"PAUSE", "RESUME", "BUSY", "AVAILABLE", "REVOKE"}:
            command = {"operation": "control", "command": op.lower()}
        elif op == "WITHDRAW" and body.target_id:
            prior = self._withdrawal_source(body.target_id, principal)
            command = {"operation": "forget", "memory_id": body.target_id}
        elif op == "SET_SURFACE" and body.target_id and body.target_revision is not None and body.enabled is not None:
            command = {
                "operation": "surface-enabled",
                "binding_id": body.target_id,
                "enabled": body.enabled,
                "expected_revision": body.target_revision,
            }
        else:
            raise ApiError("COMMAND_ARGUMENT_REQUIRED")

        def call():
            try:
                r = core_request(self.supervisor.home, command, timeout=6)
                if op == "WITHDRAW" and r.get("ok") is True:
                    expected = {"forgotten": body.target_id}
                    if r.get("result") not in (expected, {**expected, "backup_purge": "PENDING_BACKUP_PURGE"}):
                        raise CoreError("WITHDRAWAL_ACK_MISMATCH")
            except (OSError, CoreError):
                if op == "WITHDRAW" and prior == "LIVE_PROJECT":
                    # Inspect only a newly withdrawn root in the original
                    # journal. A cascade, a previous deletion or a missing
                    # source cannot confirm even this limited observation.
                    if self._withdrawal_source(body.target_id, principal) == "WITHDRAWN_PROJECT":
                        raise ApiError(_WITHDRAWAL_OBSERVED, 503) from None
                raise
            if r.get("ok") is not True:
                raise ApiError("CORE_COMMAND_REJECTED", 409)
            result = r["result"]
            if op in {"PAUSE", "RESUME"}:
                after = core_request(self.supervisor.home, {"operation": "view", "view": "status"}, timeout=2)
                expected = "PAUSED" if op == "PAUSE" else "RUNNING"
                if after.get("result", {}).get("autonomy") != expected:
                    raise ApiError("CONTROL_UNVERIFIED", 503)
            return {"operation": op, "core_result": result, "subject_desire_rewritten": False, "grants_created": False}

        return self._call(principal, body, op, Role.MANAGER, call, lambda row: isinstance(row, dict), priority=op in {"PAUSE", "BUSY", "AVAILABLE", "REVOKE"})

    def host_operation(self, principal, body):
        principal.require(Role.HOST_ADMIN)

        def call():
            if body.operation == "START":
                return self.supervisor.start()
            if body.operation == "STOP":
                return self.supervisor.stop()
            if body.operation == "RESTART":
                return self.supervisor.restart()
            if body.operation == "BACKUP":
                name = "host-" + hashlib.sha256(body.idempotency_key.encode()).hexdigest()[:24]
                r = core_request(self.supervisor.home, {"operation": "backup", "name": name}, timeout=10)
                if r.get("ok") is not True:
                    raise ApiError("BACKUP_UNVERIFIED", 503)
                row = r["result"]
                return {"state": row["state"], "identity_id": row["identity_id"], "quarantined_review_copy": True}
            if body.operation in {"UPGRADE", "ROLLBACK"}:
                return self.supervisor.change_release(body.release_id, rollback=body.operation == "ROLLBACK")
            raise ApiError("CAPABILITY_UNAVAILABLE", 409)

        def before():
            if body.operation in {"UPGRADE", "ROLLBACK"} and (
                not body.release_id or body.release_id not in self.supervisor.releases
            ):
                raise ApiError("QUALIFIED_RELEASE_REQUIRED", 409)
            self.auth.consume_confirmation(
                principal, body.confirmation_id, body.operation, body.expected_revision, body.release_id
            )

        return self._call(
            principal, body, body.operation, Role.HOST_ADMIN, call, lambda row: isinstance(row, dict), before, priority=body.operation == "STOP"
        )

    def receipt(self, principal, key, *, client_message_id=None):
        if client_message_id is not None:
            # Selecting one question is an action lookup, never a replay of
            # cached text or a reason to reconcile an unrelated operation.
            receipt = self._scoped_receipt(key, principal).model_copy(update={"result": {}})
            message = receipt.operation == "MESSAGE_SEQUENCE" and Role.CONVERSATION in principal.roles
            note = False
        else:
            receipt = self._receipt(key, principal)
            note = (receipt.operation == "MEMORY_NOTE"
                    and (not receipt.result or receipt.result.get("recall_feedback") == "SAVED_NOT_QUALIFIED"))
            message = (receipt.operation == "MESSAGE" and not receipt.result and Role.CONVERSATION in principal.roles)
        video = (client_message_id is None and receipt.operation == 'LANGUAGE_FEEDBACK'
                 and receipt.result.get('state') != 'BODY_WITHHELD_SOURCE_CHANGED')
        # Even if the reply was lost, a manager may need to withdraw
        # a committed summary. Keep the dispatch state and no-retry flag.
        summary_lookup = (message and client_message_id is None and receipt.dispatch_happened
                          and receipt.state == Completion.UNKNOWN)
        verified_lookup = (note or message or video) and receipt.state == Completion.VERIFIED
        if ((verified_lookup or summary_lookup)
                and Role.MANAGER in principal.roles and "PROJECT" in self.privacy_for(principal)):
            # GET only. Preserve the original write result on idempotent POST.
            from .memory_notes import current_feedback, current_review_handle

            with self.read_lock:
                self.supervisor.verify_binding()
                # Cold terminal receipts have no body or cached watermark.
                # Fence body-free projections against concurrent erasure.
                before = self.receipt_privacy.get(key) if receipt.result else self._privacy_watermark()
                if video:
                    status = self._committed_language_feedback(key, principal, video=True)
                    current = receipt
                    if status:
                        current = receipt.model_copy(update={"result": {
                            **receipt.result, **status, "delivery_proven":False}})
                elif message:
                    current = current_review_handle(self, key, principal, receipt, client_message_id=client_message_id)
                else:
                    current = current_feedback(self, key, principal, receipt)
                if before == self._privacy_watermark():
                    receipt = current
                elif client_message_id is None:
                    receipt = self._receipt(key, principal)
        return self.envelope(receipt.model_dump(mode="json"), principal=principal)

    def _withdrawal_source(self, memory_id, principal):
        import sqlite3
        from ..inspector import _ReadView

        path = self.supervisor.home / "subject/self.db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            view = _ReadView(db, path, self.binding.scope, self.privacy_for(principal))
            row = view.one("memories", memory_id)
            if (not row or row["entity_id"] != self.binding.entity_id
                    or view.identity["identity_id"] != self.binding.subject_id):
                raise ApiError("SCOPE_DENIED", 403)
            if row["privacy_class"] != "PROJECT":
                return None
            if row["lifecycle"] != "DELETED":
                return "LIVE_PROJECT"
            if any(intent["memory_ids"] == [memory_id]
                   and intent["evidence_ids"] == [row["source_evidence_id"]]
                   for intent in view.privacy.read()["intents"]):
                view.ensure_privacy_current()
                return "WITHDRAWN_PROJECT"
            return None

    def search_memories(self, principal, query):
        principal.require(Role.READER)
        with self.read_lock:
            self.supervisor.verify_binding()
            before = self._privacy_watermark()
            rows = self._memories(principal, query=query)
            if before!=self._privacy_watermark():
                raise ApiError('SOURCE_CHANGED_REFRESH_REQUIRED', 409)
            return self.envelope({'memories':rows, 'limit':64,
                'coverage':'LITERAL_TEXT_MATCH_NOT_SEMANTIC', 'privacy_watermark':before}, principal=principal)

    def _memories(self, principal=None, *, query=None):
        import sqlite3
        from ..inspector import _ReadView
        from ...continuity.memory import MemoryService
        from ...continuity.store import has_cold_bodies

        path = self.supervisor.home / "subject/self.db"
        result = []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            view = _ReadView(db, path, self.binding.scope, self.privacy_for(principal))
            memory = MemoryService(view)
            marks = ",".join("?" for _ in self.privacy_for(principal))
            args = (self.binding.entity_id, self.binding.scope, *self.privacy_for(principal))
            base = ("FROM memories WHERE entity_id=? AND scope=? AND privacy_class IN ("
                    + marks + ") AND lifecycle='ACTIVE'")
            statement = "SELECT memory_id " + base
            order = " ORDER BY created_at_us DESC,rowid DESC LIMIT ?"
            cold_error = None
            use_cold_bodies = query is not None and has_cold_bodies(db)
            if query is not None:
                # Explicit manager browse/search only, not a new ContextAssembler
                # retrieval policy. Literal matching works with CJK and does not
                # send the query to a model or create a plaintext cache.
                deadline = time.monotonic()+1
                db.set_progress_handler(lambda: int(time.monotonic()>deadline), 5000)
                current = " AND assessment IN ('CURRENT','UNASSESSED')"
                if use_cold_bodies:
                    def cold_body(artifact_id):
                        nonlocal cold_error
                        try:
                            if time.monotonic() > deadline:
                                raise CoreError('MEMORY_SEARCH_NARROW_QUERY')
                            return view.cold_body(artifact_id)
                        except CoreError as exc:
                            cold_error = exc
                            raise

                    db.create_function('nana_cold_body', 1, cold_body)
                    statement = (
                        "WITH visible AS MATERIALIZED (SELECT memory_id,payload_artifact_id,created_at_us,rowid AS ordinal "
                        + base + current + ") SELECT memory_id FROM visible v JOIN artifacts a "
                        "ON a.artifact_id=v.payload_artifact_id WHERE "
                        "instr(lower(CAST(coalesce(a.payload,nana_cold_body(a.artifact_id)) AS TEXT)),lower(?))>0"
                    )
                    order = " ORDER BY v.created_at_us DESC,v.ordinal DESC LIMIT ?"
                else:
                    statement += current + (" AND EXISTS (SELECT 1 FROM artifacts a "
                        "WHERE a.artifact_id=memories.payload_artifact_id AND instr(lower(CAST(a.payload AS TEXT)),lower(?))>0)")
                args = (*args, query)
            try:
                rows = db.execute(
                    statement + order, (*args, 64 if query is not None else 32),
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if cold_error is not None and cold_error.code != 'MEMORY_SEARCH_NARROW_QUERY':
                    raise ApiError('MEMORY_ARCHIVE_UNAVAILABLE', 409) from None
                if cold_error is not None or (query is not None and 'interrupt' in str(exc).lower()):
                    raise ApiError('MEMORY_SEARCH_NARROW_QUERY', 422) from None
                raise
            finally:
                db.set_progress_handler(None, 0)
                if use_cold_bodies:
                    db.create_function('nana_cold_body', 1, None)
            for row in rows:
                try:
                    current = memory.read(row["memory_id"])
                except CoreError as exc:
                    if exc.code.startswith('COLD_HISTORY_'):
                        raise ApiError('MEMORY_ARCHIVE_UNAVAILABLE', 409) from None
                    continue
                result.append(
                    {
                        k: current[k]
                        for k in (
                            "memory_id",
                            "memory_type",
                            "epistemic_kind",
                            "assessment",
                            "privacy_class",
                            "source_evidence_id",
                            "created_at_us",
                            "text",
                        )
                        if k in current
                    }
                )
                from ..memory_notes import is_user_note
                result[-1]['user_provided_note']=is_user_note(current)
            view.ensure_privacy_current()
        return result
