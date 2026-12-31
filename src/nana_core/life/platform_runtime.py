"""Explicit QQ host binding on the existing owner, not another platform brain.

The inbound transport independently fetches account/message identity. Core alone
interprets/judges/renders; original Manager/Grant/Kernel/Verify deliver at most
once. Lost wording and ambiguous effects are parked, never regenerated/replayed.
No credential discovery, new Subject, Store, scheduler or automatic Grant.
"""

from typing import Literal
from pydantic import Field, model_validator, model_serializer

from ..contracts import CoreError, DTO
from ..storage import digest
from ..continuity.autonomy.contracts import RealizationTarget
from ..continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy, ReplyWindowBinding
from .platform_authority import PlatformActivation
from .platform_bridge import OneBotHTTPTransport, QQIngress, QQCapabilityPort, QQGovernedDelivery


_QQ_READ_REQUESTS = 2  # account identity and message
_HOUR_US = 3_600_000_000


def _qq_hourly_limit(store, channel):
    limit = channel.max_events_per_hour
    if not limit:
        return True, None
    # With a reduced ceiling, more than one old admission may need to expire.
    cutoff = store.clock.utc_now_us() - _HOUR_US
    row = store.db.execute(
        "SELECT recorded_at_us FROM events WHERE kind='platform.qq.ingress_reserved' AND recorded_at_us>=? "
        "AND json_extract(data_json,'$.data.channel_id')=? ORDER BY recorded_at_us DESC LIMIT 1 OFFSET ?",
        (cutoff, channel.channel_id, limit - 1),
    ).fetchone()
    return (True, row[0] + _HOUR_US + 1) if row else (False, None)


def _read_budget(store, dimension, requests):
    budget = store.one("budgets", dimension)
    if budget and budget["spent"] + budget["held"] + requests <= budget["limit_value"]:
        return budget


def reserve_inbound_read(kernel, requests, channel, channel_id, reservation):
    """Spend the original external/cost ceilings before trusted connector I/O.

    Input observation does not invent an action/goal or Grant. Its explicitly
    permitted reads still consume the same resource ledger as the ActionKernel.
    Ambiguous/failed reads retain the conservative reservation, including crash.
    """
    with kernel.store.transaction(
        "platform." + channel + ".ingress_reserved",
        {"channel_id": channel_id, "request_ceiling": requests},
        source_namespace="platform." + channel + ".ingress",
        source_key=reservation,
    ) as tx:
        amounts = {"external_requests": requests, "cost_micro_units": requests}
        # These are source observations, not action attempts. Spend atomically
        # in the original budget rows; do not invent an attempts/FK identity.
        for dimension, amount in amounts.items():
            budget = _read_budget(kernel.store, dimension, amount)
            if not budget:
                raise CoreError("BUDGET_EXHAUSTED")
            tx.update("budgets", dimension, spent=budget["spent"] + amount)


class QQProjectSummary(DTO):
    """Host-supplied shared statement for exactly one verified inbound turn."""
    topic: str = Field(pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    approved_summary: str = Field(min_length=1, max_length=512, repr=False)
    summary_authorization: Literal["EXPLICIT_PROJECT_SUMMARY"]
    summary_correction_of: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._:-]{1,96}$")

    @model_validator(mode='after')
    def validate_statement(self):
        from .memory_notes import screen
        if not self.approved_summary.strip():
            raise ValueError("empty statement")
        screen(self.approved_summary)
        return self


class QQChannelBinding(DTO):
    channel_id: str = Field(pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    binding_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,96}$")
    endpoint: str = Field(min_length=1, max_length=256)
    account_id: str = Field(pattern=r"^[0-9]{1,20}$")
    backend: Literal["onebot", "official"] = "onebot"
    sender_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    target_kind: Literal["private", "group"] = "private"
    target_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    credential_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$")
    enabled: bool = False
    read_authorized: bool = False
    send_authorized: bool = False
    private_read_authorized: bool = False
    # Host approval for this exact private counterpart, independent of reading QQ itself.
    shared_summary_read_authorized: bool = Field(default=False, strict=True)
    shared_summary_topic: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9._-]{0,63}$")
    shared_project_notes_read_authorized: bool = Field(default=False, strict=True)
    privacy_class: Literal["PUBLIC", "PROJECT", "PERSONAL"] = "PROJECT"
    activation: PlatformActivation | None = None
    max_events_per_hour: int = Field(default=24, ge=0, le=128)

    def private_memory_binding(self, config):
        from .platform_bridge import private_memory_channels
        if self.target_kind != "private" or self.sender_id != self.target_id:
            return "NOT_BOUND"
        matches = private_memory_channels(config, binding_id=self.binding_id, account=self.account_id,
            endpoint=self.endpoint, kind=self.target_kind, sender=self.sender_id, peer=self.target_id,
            privacy=self.privacy_class, activation=self.activation, platform="qq." + self.backend)
        if self not in matches:
            return "NOT_BOUND"
        return "UNIQUE_PRIVATE_BINDING" if len(matches) == 1 else "QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS"

    def allows_host_retention(self, binding):
        return (binding.enabled and binding.surface == "chat.direct" and 'PROJECT' in binding.retention_classes()
                and self.enabled and self.read_authorized and not self.send_authorized
                and self.privacy_class == 'PROJECT' and self.target_kind == 'private'
                and self.sender_id == self.target_id)

    def allows_host_summary(self, binding):
        return (self.allows_host_retention(binding) and self.shared_summary_read_authorized
                and self.shared_summary_topic is not None)

    def discussion_audience(self, config, binding, *, reply_only=False):
        """Counting a retained reply does not require or confer note access."""
        if ((not reply_only and not self.shared_project_notes_read_authorized) or not self.allows_host_summary(binding)
                or self.binding_id != binding.binding_id or self.private_memory_binding(config) != "UNIQUE_PRIVATE_BINDING"):
            return None
        purpose = "qq.discussion" if self.shared_project_notes_read_authorized else "qq.reply"
        return digest([purpose, config.revision, self.channel_id, self.binding_id,
                       self.backend, self.account_id, self.endpoint, self.target_id, self.shared_summary_topic])

    @model_validator(mode='after')
    def backend_ids(self):
        if self.shared_summary_topic is not None and (
                not self.shared_summary_read_authorized or self.privacy_class != "PROJECT"):
            raise ValueError("a shared summary topic requires PROJECT summary authorization")
        if self.shared_project_notes_read_authorized and (self.privacy_class != "PROJECT"
                or self.target_kind != "private" or self.target_id != self.sender_id):
            raise ValueError("project notes require a bound private PROJECT counterpart")
        if self.shared_summary_read_authorized and (self.target_kind != "private" or self.target_id != self.sender_id):
            raise ValueError("shared summaries require a bound private counterpart")
        import re
        if self.backend == 'onebot' and any(not re.fullmatch(r'[0-9]{1,20}', value) for value in (self.sender_id, self.target_id)):
            raise ValueError('OneBot numeric IDs required')
        return self

    @model_serializer(mode='wrap')
    def old_config_compatible(self, handler):
        value = handler(self)
        if not self.shared_project_notes_read_authorized:
            value.pop('shared_project_notes_read_authorized', None)
        if self.shared_summary_topic is None:
            value.pop('shared_summary_topic', None)
        if not self.shared_summary_read_authorized:
            value.pop('shared_summary_read_authorized', None)
        if self.backend == 'onebot':
            value.pop('backend', None)
        return value


def _qq_ingress(app, channel, transport):
    return QQIngress(
        app,
        transport,
        channel.binding_id,
        channel.sender_id,
        privacy=channel.privacy_class,
        private_read_authorized=channel.private_read_authorized,
        target_kind=channel.target_kind,
        target_id=channel.target_id,
        activation=channel.activation,
    )


def _correction_request_id(ref, exchange):
    return "qq.recall." + digest([ref, exchange])


def _prior_qq_cycle(store, binding, transport, message_id):
    from .official_transport import qq_event_id

    event_key = "local.surface." + digest(
        [binding.platform, binding.adapter, binding.surface, digest([binding.binding_id, qq_event_id(transport, message_id)])]
    )
    return store.db.execute(
        "SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id "
        "WHERE e.source_key=?",
        (event_key,),
    ).fetchone()


def _retained_qq_reuse(app, channel, ingress, binding, records, lesson):
    """Follow the lesson through judgment and rendering within this private binding."""
    from .platform_bridge import private_correction_guard
    from .memory_notes import correction_receipts

    current = private_correction_guard(records.store, ingress.summary_owner(channel),
        binding.binding_id, app.config.revision, discussion_ref=channel.discussion_audience(app.config, binding),
        require_receipt=True)
    rows = records.store.db.execute("""
        SELECT h.record_id,json_extract(CAST(a.payload AS TEXT),'$.user_memory_id')
          FROM record_dependencies p
          JOIN record_dependencies d ON d.parent_id=p.record_id
          JOIN continuity_records h ON h.record_id=d.record_id
          JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
         WHERE p.parent_kind='RECORD' AND p.parent_id=? AND p.relation_kind='SUPPORT'
           AND d.parent_kind='RECORD' AND d.relation_kind='SUPPORT'
           AND h.record_kind='RELATIONSHIP_EVENT' AND h.lifecycle='ACTIVE'
           AND h.scope=? AND h.privacy_class='PROJECT'
           AND json_extract(CAST(a.payload AS TEXT),'$.recall_lesson_record_id')=?
           AND json_extract(CAST(a.payload AS TEXT),'$.judgment')='WATCH'
           AND (json_type(CAST(a.payload AS TEXT),'$.qq_recall_ref')='text'
                OR json_type(CAST(a.payload AS TEXT),'$.qq_withdrawal_ref')='text')
         ORDER BY h.rowid DESC LIMIT 32""", (lesson, binding.scope, lesson))
    # retain_exchange sets recall_lesson_record_id only when the renderer
    # saw the note chosen by C. A subsequently disputed reply is not proof.
    return any(current(mid) and records.current_support(rid)
               and not correction_receipts(records.store, binding.scope, mid) for rid, mid in rows)


def _recall_receipt(app, channel, ingress, binding, cycle_record_id, message_id, *, locate=False):
    """Return current local status or a correction handle, never retained speech."""
    from ..continuity.records import RecordService
    from .memory_notes import _note_receipt, correction_receipts

    if (not channel.allows_host_retention(binding) or (not locate and not channel.shared_project_notes_read_authorized)
            or channel.private_memory_binding(app.config) != "UNIQUE_PRIVATE_BINDING"):
        return {}
    ref = ingress.recall_receipt_ref(channel, message_id)
    records = RecordService(app.runtime.store)
    for rid, in app.runtime.store.db.execute(
            "SELECT r.record_id FROM record_dependencies d JOIN continuity_records r ON r.record_id=d.record_id "
            "WHERE d.parent_kind='RECORD' AND d.parent_id=? AND d.relation_kind='SUPPORT' "
            "AND r.record_kind='RELATIONSHIP_EVENT' AND r.scope=? AND r.lifecycle='ACTIVE' "
            "AND r.privacy_class='PROJECT'", (cycle_record_id, binding.scope)):
        if not records.current_support(rid):
            continue
        data = records.read(rid)['payload']
        if data.get('person_kind') != 'CONVERSATION_EXCHANGE' or data.get('entity_id') != binding.entity_id:
            continue
        # The exact platform message selected this cycle. Video discussions
        # carry a private audience proof, not a note correction handle.
        if locate:
            from .config import load_config
            if app.config != load_config(app.home):
                return {}
            if not channel.shared_project_notes_read_authorized and ref != data.get('qq_withdrawal_ref'):
                continue
            if ref not in (data.get('qq_recall_ref'), data.get('qq_withdrawal_ref')) and not (
                    app.config.shared_presence and data.get('shared_candidate_id')
                    and data.get('topic') == channel.shared_summary_topic and data.get('qq_discussion_ref')
                    and data['qq_discussion_ref'] == channel.discussion_audience(app.config, binding)):
                continue
            # A conversation may cite many notes. Only its own input,
            # backed by the original event, can be this withdrawal target.
            mid = data['user_memory_id']
            if mid in records.support(rid) and app.runtime.store.db.execute(
                    "SELECT 1 FROM memories m JOIN continuity_evidence v ON v.evidence_id=m.source_evidence_id "
                    "JOIN subject_events e ON e.source_key=v.source_reference "
                    "JOIN subject_cycles c ON c.subject_event_id=e.subject_event_id "
                    "WHERE c.record_id=? AND m.memory_id=? AND m.scope=? AND m.entity_id=? "
                    "AND m.privacy_class='PROJECT' AND v.source_namespace='recorded.conversation.input'",
                    (cycle_record_id, mid, binding.scope, binding.entity_id)).fetchone():
                return {'message_memory_id': mid}
            return {}
        direct_reply = data.get('direct_qq_video_reply') and data.get('qq_withdrawal_ref') == ref
        if (data.get('shared_candidate_id') or direct_reply) and data.get('qq_discussion_ref'):
            from .config import load_config
            if (app.config.shared_presence and data.get('topic') == channel.shared_summary_topic
                    and data['qq_discussion_ref'] == channel.discussion_audience(app.config, binding)
                    and app.config == load_config(app.home)):
                return {'shared_video_reply': 'RETAINED_REPLY'}
            continue
        if data.get('qq_recall_ref') != ref:
            lesson = data.get('recall_lesson_record_id')
            if (data.get('qq_withdrawal_ref') == ref and data.get('judgment') == 'WATCH'
                    and not data.get('recall_span') and lesson and records.current_support(lesson)):
                return {'recall_basis': 'LEARNED_METHOD'}
            continue
        if link := data.get('qq_confirmed_link'):
            if data.get('judgment') == 'WATCH' and records.current_support(link):
                return {'recall_basis': 'CONFIRMED_LINK'}
            continue
        if not data.get('recall_span'):
            continue
        # A private correction is single-use. Replaying the original
        # message cannot authorize another write, even after erasure.
        linked = correction_receipts(app.runtime.store, binding.scope, data['user_memory_id'])
        if len(linked) > 1:
            return {}
        proof = linked[0] if linked else _note_receipt(app.runtime, _correction_request_id(ref, rid))
        if proof:
            if records.current_support(proof[0]):
                saved = records.read(proof[0])['payload']
                if (saved.get('kind') == 'USER_MEMORY_NOTE_RECEIPT'
                        and saved.get('recall_question_id') == data['user_memory_id']
                        and saved.get('recall_span') == data['recall_span']):
                    from ..continuity.retrieval_growth import correction_evidence
                    stage, lesson = correction_evidence(
                        records, app.runtime.config.entity_id, binding.scope, saved, rid, data)
                    result = {'recall_feedback': stage}
                    if lesson and _retained_qq_reuse(app, channel, ingress, binding, records, lesson):
                        result['recall_reuse'] = 'RETAINED_QQ_REPLY'
                    return result
            return {}
        if data.get('judgment') == 'ASK':
            return {'recall_exchange_id': rid}
        if data.get('judgment') == 'WATCH' and data.get('recall_prediction_id'):
            return {'exchange_record_id': rid, 'recall_review': 'LINK_DIFFERENT_EXISTING_NOTE',
                    'recall_basis': 'LEARNED_METHOD' if data.get('recall_lesson_record_id') else 'SAVED_NOTE'}
    return {}

def _retained_qq_binding(app, channel, *, summary=False, locate=False):
    from .official_transport import OfficialQQHTTPTransport

    binding = app.surfaces._binding(channel.binding_id)
    authorized = (channel.allows_host_summary(binding) if summary else
                  channel.allows_host_retention(binding) and (locate or channel.shared_project_notes_read_authorized))
    if not authorized or channel.private_memory_binding(app.config) != "UNIQUE_PRIVATE_BINDING":
        raise CoreError("QQ_PRIVATE_PROJECT_CONFIRMATION_REQUIRED")
    factory = OfficialQQHTTPTransport if channel.backend == "official" else OneBotHTTPTransport
    transport = factory(channel.endpoint, channel.account_id, authorized=True,
                        request_limit=0, realm="AUTHENTICATED_PLATFORM")
    ingress = _qq_ingress(app, channel, transport)
    ingress.require_current_binding()
    return binding, ingress


def _qq_admitted(store, reservation):
    return store.db.execute(
        "SELECT 1 FROM events WHERE source_namespace='platform.qq.ingress' AND source_key=?", (reservation,)
    ).fetchone() is not None


def retained_qq_receipt(app, channel, message_id, *, purpose=None):
    """Lookup only. An absent or withdrawn turn must never start an ingress."""
    from .official_transport import qq_event_id

    summary = purpose == "LOCATE_SUMMARY"
    locate = purpose == "LOCATE_FOR_WITHDRAWAL"
    binding, ingress = _retained_qq_binding(app, channel, summary=summary, locate=locate)
    prior = _prior_qq_cycle(app.runtime.store, binding, ingress.transport, message_id)
    info = {}
    # The approved summary can commit before the dialogue cycle starts.
    # Admission permits only a lookup under the exact owner, topic and event.
    # No inference about the reply or authority to replay the input.
    if summary and (prior or _qq_admitted(app.runtime.store, digest([channel.channel_id, str(message_id)]))):
        mid = app.surfaces.locate_project_summary(
            binding, ingress.summary_owner(channel), ingress.thread_id(),
            qq_event_id(ingress.transport, message_id), channel.shared_summary_topic)
        if mid:
            info["summary_memory_id"] = mid
    elif prior:
        info = _recall_receipt(app, channel, ingress, binding, prior["record_id"], message_id,
                               locate=locate)
    return {"receipt": "CURRENT" if info else "UNAVAILABLE", "external_delivery": False, **info}


def correct_qq_recall(app, channel, request):
    """Bind feedback to an already retained private turn without fetching QQ."""
    from ..continuity.records import RecordService
    from .memory_notes import save

    binding, ingress = _retained_qq_binding(app, channel)
    ref = ingress.recall_receipt_ref(channel, request["message_id"])
    missed = "recall_exchange_id" in request
    exchange = request["recall_exchange_id" if missed else "exchange_record_id"]
    records = RecordService(app.runtime.store)
    if type(exchange) is not str or not 1 <= len(exchange) <= 128:
        raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    head = app.runtime.store.one("continuity_records", exchange)
    if (not head or head["record_kind"] != "RELATIONSHIP_EVENT" or head["lifecycle"] != "ACTIVE"
            or head["privacy_class"] != "PROJECT" or head["scope"] != binding.scope):
        raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    # save() rechecks the original user statement, current support and
    # prediction before writing either a note or a corrective link.
    data = records.read(exchange)["payload"]
    if data.get("qq_recall_ref") != ref or data.get("judgment") != ("ASK" if missed else "WATCH"):
        raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    target = None
    if "approved_note" in request:
        if not missed:
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        text = request["approved_note"]
        if type(text) is not str:
            raise CoreError("MEMORY_NOTE_TEXT_BOUND")
    else:
        # Resolve an ambiguity or rebut a prediction without rewriting the note.
        target = request["existing_note_id"]
        if type(target) is not str or not 1 <= len(target) <= 96:
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        head = app.runtime.store.one("memories", target)
        if (not head or head["scope"] != binding.scope or head["entity_id"] != binding.entity_id
                or head["privacy_class"] != "PROJECT"):
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        text = records.memory.read(target)["text"]
    return save(app, text=text, privacy="PROJECT", surface_binding_id=binding.binding_id,
                request_id=_correction_request_id(ref, exchange), request_digest=digest(request),
                target_id=target, recall_exchange_id=exchange)


class QQReplyWorkflow:
    def __init__(self, app, channel, transport, *, media_cache=None):
        self.app, self.runtime, self.channel, self.transport = app, app.runtime, channel, transport
        self.store = app.runtime.store
        self._registered = channel in app.config.qq_channels
        from .platform_bridge import qq_platform
        if qq_platform(transport) != 'qq.' + channel.backend:
            raise CoreError('QQ_BACKEND_TRANSPORT_MISMATCH')
        self.resource = "project://qq/" + channel.channel_id
        self.target = RealizationTarget(
            capability="world.contact", resource=self.resource, operation="CONTACT", resource_class="ORDINARY"
        )
        self.ingress = _qq_ingress(app, channel, transport)
        delivery = DeliveryAdmission(
            self.store,
            DeliveryPolicy(
                recipients=(self.resource,),
                privacy_classes=(channel.privacy_class,),
                direct_reply_bindings=(
                    ReplyWindowBinding(
                        resource=self.resource,
                        binding_id=channel.binding_id,
                        platform=qq_platform(transport),
                        thread_id="qq." + channel.target_kind + "." + (digest(channel.target_id)[:32] if channel.backend=="official" else channel.target_id),
                    ),
                ),
            ),
            scopes=app.runtime.config.scopes,
            privacy_classes=(channel.privacy_class,),
        )
        self.port = QQCapabilityPort(
            self.store,
            transport,
            {self.resource: (channel.target_kind, channel.target_id)},
            host_enabled=True,
            app=app,
            activation=channel.activation,
            delivery=delivery,
            media_cache=media_cache,
        )
        self.realization = QQGovernedDelivery(self.port, app.runtime.authority, host_enabled=True)

    def _require_current(self):
        if self._registered and self.channel not in self.app.config.qq_channels:
            raise CoreError("QQ_BINDING_REFRESH_REQUIRED")
        self.ingress.require_current_binding()

    def receive(self, message_id, *, retain_shared_life=False, summary=None):
        if not self.channel.enabled or not self.channel.read_authorized:
            raise CoreError("QQ_CHANNEL_DISABLED_OR_NOT_AUTHORIZED")
        self._require_current()
        binding = self.app.surfaces._binding(self.channel.binding_id)
        if summary is not None and (type(summary) is not QQProjectSummary or retain_shared_life
                or not self.channel.allows_host_summary(binding) or summary.topic != self.channel.shared_summary_topic):
            raise CoreError("QQ_PRIVATE_PROJECT_CONFIRMATION_REQUIRED")
        from .official_transport import qq_event_id
        prior = _prior_qq_cycle(self.store, binding, self.transport, message_id)
        if prior:
            if (retain_shared_life or summary is not None) and not self.channel.send_authorized:
                # A prior turn may have used a different dispatch policy.
                # Consent cannot retroactively retain or dispatch that turn.
                receipt = {"platform":"qq", "delivery":"NO_SOCIAL_DISPATCH_REPLY_NOT_REPLAYED",
                           "external_delivery":False, "retention":"ALREADY_REVIEWED_NO_REPLAY"}
                if (summary is not None and
                        self.channel.private_memory_binding(self.app.config) == "UNIQUE_PRIVATE_BINDING"):
                    mid = self.app.surfaces.project_summary_receipt(binding, self.ingress.summary_owner(self.channel),
                        self.ingress.thread_id(), qq_event_id(self.transport, message_id), summary)
                    if mid:
                        receipt["summary_memory_ids"] = [mid]
                elif retain_shared_life:
                    receipt.update(_recall_receipt(self.app, self.channel, self.ingress, binding,
                                                   prior['record_id'], message_id))
                return receipt
            cycle = self.runtime.subject.result(dict(prior))
            action = self.store.db.execute(
                "SELECT action_id FROM actions WHERE effect_slot=?", ("subject:" + cycle.intention_id,)
            ).fetchone()
            if not action:
                return {
                    "platform": "qq",
                    "delivery": "NO_SOCIAL_DISPATCH_REPLY_NOT_REPLAYED",
                    "external_delivery": False,
                }
            state = self.realization.dispatch(cycle.intention_id, action[0], expected_revision=1)
            return {
                "platform": "qq",
                "action_id": action[0],
                "delivery": state,
                "replayed_semantics": False,
                "resent": False,
                "external_delivery": state == "SUCCEEDED",
            }
        if retain_shared_life or summary is not None:
            memory_binding = self.channel.private_memory_binding(self.app.config)
            if memory_binding == "QQ_PRIVATE_MEMORY_BINDING_AMBIGUOUS":
                raise CoreError(memory_binding)
            if memory_binding != "UNIQUE_PRIVATE_BINDING":
                raise CoreError("QQ_RETENTION_REQUIRES_BOUND_PRIVATE_PROJECT")
        # Body-free original admission journal survives source erasure; deletion
        # is not a quota refund and a crash is not permission to replay input.
        reservation = digest([self.channel.channel_id, str(message_id)])
        if _qq_admitted(self.store, reservation):
            return {"platform": "qq", "delivery": "UNKNOWN_INPUT_ADMISSION_NO_AUTORETRY", "external_delivery": False}
        if summary is not None and summary.summary_correction_of:
            self.app.surfaces.current_project_summary(binding, self.ingress.summary_owner(self.channel),
                self.ingress.thread_id(), summary.topic, summary.summary_correction_of)
        if _qq_hourly_limit(self.store, self.channel)[0]:
            raise CoreError("QQ_INBOUND_HOURLY_CEILING")
        reserve_inbound_read(self.realization.kernel, _QQ_READ_REQUESTS, "qq", self.channel.channel_id, reservation)
        self.transport.calls = 0
        options = {"summary": summary} if summary is not None else {}
        result = self.ingress.receive(message_id, reply_target=self.target if self.channel.send_authorized else None,
                                      retain_shared_life=retain_shared_life, **options)
        self._require_current()
        return self._reply(result, message_id)

    def _reply(self, result, message_id):
        """C-approved wording is necessary, never sufficient to dispatch."""
        rid = result.get("cycle_record_id")
        if not rid:
            return {**result, "delivery": "NO_ORIGINAL_C_CYCLE"}
        row = self.store.db.execute("SELECT * FROM subject_cycles WHERE record_id=?", (rid,)).fetchone()
        if not row:
            raise CoreError("QQ_ORIGINAL_C_CANDIDATE_REQUIRED")
        cycle = self.runtime.subject.result(dict(row))
        if cycle.intention_id is None:
            return {**result, "delivery": "NOT_AUTHORIZED_OR_NO_MODEL_WORDING", "external_delivery": False}
        action = self.store.db.execute(
            "SELECT action_id,state FROM actions WHERE effect_slot=?", ("subject:" + cycle.intention_id,)
        ).fetchone()
        if action:
            state = self.realization.dispatch(cycle.intention_id, action["action_id"], expected_revision=1)
            return {
                "platform": "qq",
                "platform_message_id": str(message_id),
                "action_id": action["action_id"],
                "delivery": state,
                "replayed_semantics": False,
                "resent": False,
                "external_delivery": state == "SUCCEEDED",
            }
        eligible = (
            cycle.evaluation
            and cycle.evaluation.normative == "ENDORSED"
            and cycle.intention.kind in {"SOCIAL_INTERACTION", "DISAGREE", "ACTION_PROPOSAL"}
        )
        if not self.channel.send_authorized or result.get("render_state") != "UNVERIFIED_MODEL_WORDING" or not eligible:
            intention = self.store.one("subject_intentions", cycle.intention_id)
            if intention and intention["state"] == "PENDING":
                self.runtime.subject.transition_intention(
                    cycle.intention_id, expected_revision=intention["revision"], state="DEFERRED"
                )
            return {**result, "delivery": "NOT_AUTHORIZED_OR_NO_MODEL_WORDING", "external_delivery": False}
        # Never silently drop a C-selected attachment and send text alone.
        media = cycle.realization_target.media if cycle.realization_target else None
        if media is not None and (media.kind != 'image' or self.port.media_cache is None
                                  or type(self.transport) is not OneBotHTTPTransport):
            return {**result, "delivery":"MEDIA_ACTION_UNSUPPORTED", "external_delivery":False}
        candidate = self.port.bind_candidate(result["text"], rid, privacy=self.channel.privacy_class)
        sources = tuple(dict.fromkeys((result["message_memory_id"],) + ((media.source_memory_id,) if media else ())))
        admission = self.port.delivery.assess_reply(
            cycle, self.resource, payload=candidate, source_memory_ids=sources
        )
        intention = self.store.one("subject_intentions", cycle.intention_id)
        _, action_id = self.realization.propose(
            cycle.intention_id,
            expected_revision=intention["revision"],
            args={
                "data": candidate,
                "data_privacy": self.channel.privacy_class,
                "admission_id": admission["record_id"],
            },
            input_memory_ids=sources,
        )
        if action_id is None:
            return {**result, "delivery": "BLOCKED_MANAGER", "external_delivery": False}
        state = self.realization.dispatch(cycle.intention_id, action_id, expected_revision=intention["revision"])
        if state == "SUCCEEDED":
            current = self.store.one("subject_intentions", cycle.intention_id)
            if current["state"] == "PENDING":
                self.runtime.subject.transition_intention(
                    cycle.intention_id, expected_revision=current["revision"], state="COMPLETED"
                )
        return {**result, "action_id": action_id, "delivery": state, "external_delivery": state == "SUCCEEDED"}


class PlatformRuntime:
    def __init__(self, app, resolver=None):
        self.app, self.resolver = app, resolver
        self.health = {}
        self._pending_surfaces = set()
        self._pending_presence = False
        self._qq_media_caches = {}
        self._owned_qq_media_caches = {}
        self._nanalink_bili_sources = {}
        from ..nanalink.private_source import reconcile_revoked_sources
        reconcile_revoked_sources(app,app.config)
        self._source_guard_busy = False
        self._source_config_version = self._config_version()
        app.runtime.store._nanalink_source_guard = self._guard_platform_sources

    def _config_version(self):
        try:
            st = (self.app.home / 'life.json').stat()
            return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
        except OSError:
            raise CoreError('PLATFORM_SOURCE_CONFIG_UNAVAILABLE') from None

    def _guard_platform_sources(self):
        if self._source_guard_busy or self._config_version() == self._source_config_version:
            return
        if self.app.runtime.store.db.in_transaction:
            raise CoreError('PLATFORM_SOURCE_REVOCATION_PENDING_SAFE_POINT')
        from .config import load_config
        from ..nanalink.private_source import reconcile_revoked_sources
        self._source_guard_busy = True
        try:
            for _ in range(3):
                before = self._config_version()
                current = load_config(self.app.home)
                reconcile_revoked_sources(self.app, current)
                self._retire_stale_notification_sources(current)
                after = self._config_version()
                if before == after:
                    self._source_config_version = after
                    return
            raise CoreError('PLATFORM_SOURCE_CONFIG_CHANGED_RETRY_READ')
        finally:
            self._source_guard_busy = False

    def _retire_stale_notification_sources(self, config):
        channels = {item.channel_id: item for item in config.bilibili_channels}
        bindings = {item.binding_id: item for item in config.surface_bindings}
        for channel_id, (_, adapter) in tuple(self._nanalink_bili_sources.items()):
            old = adapter.workflow.channel
            try:
                old_binding = self.app.surfaces._binding(old.binding_id)
            except CoreError:
                old_binding = None
            if channels.get(channel_id) != old or bindings.get(old.binding_id) != old_binding:
                adapter.pending.clear()
                adapter.enabled = False
                self._nanalink_bili_sources.pop(channel_id, None)

    def _discard_qq_media_cache(self, channel_id):
        self._qq_media_caches.pop(channel_id, None)
        owned = self._owned_qq_media_caches.pop(channel_id, None)
        if owned is not None:
            try:
                owned[0].close()
            finally:
                owned[1].cleanup()

    def bind_qq_media_cache(self, channel_id, cache):
        """Bind a caller-owned volatile cache to one exact configured account.

        This owner-only adapter hook neither reads bytes nor grants any action.
        The caller retains cache lifecycle; bindings disappear on restart.
        """
        from ..nanalink.media import MediaCache
        self.app.runtime.cadence.assert_owner()
        channels = [c for c in self.app.config.qq_channels if c.channel_id == channel_id]
        if len(channels) != 1 or channels[0].backend != 'onebot':
            raise CoreError('QQ_CHANNEL_UNBOUND')
        if cache is None:
            self._discard_qq_media_cache(channel_id)
            return
        owned = self._owned_qq_media_caches.get(channel_id)
        if owned is not None and owned[0] is not cache:
            raise CoreError('QQ_MEDIA_CACHE_ALREADY_BOUND')
        if type(cache) is not MediaCache or any(k != channel_id and v[1] is cache for k, v in self._qq_media_caches.items()):
            raise CoreError('QQ_MEDIA_ACCOUNT_ISOLATION_REQUIRED')
        channel = channels[0]
        binding = (channel.binding_id, channel.backend, channel.account_id, channel.endpoint)
        owner = (channel_id, *binding)
        if getattr(cache, '_nanalink_qq_owner', owner) != owner:
            raise CoreError('QQ_MEDIA_ACCOUNT_ISOLATION_REQUIRED')
        cache._nanalink_qq_owner = owner
        self._qq_media_caches[channel_id] = (binding, cache)

    def open_qq_media_cache(self, channel_id):
        """Create an explicitly requested, session-scoped private cache."""
        import tempfile
        from ..continuity.memory import MemoryService
        from ..nanalink.media import MediaCache
        self.app.runtime.cadence.assert_owner()
        if channel_id in self._qq_media_caches or channel_id in self._owned_qq_media_caches:
            raise CoreError('QQ_MEDIA_CACHE_ALREADY_BOUND')
        directory = tempfile.TemporaryDirectory(prefix='nanalink-media-')
        def current(memory_id):
            try:
                MemoryService(self.app.runtime.store).read(memory_id)
                return True
            except CoreError:
                return False
        try:
            cache = MediaCache(directory.name, source_current=current,
                               max_bytes=8 * 1024 * 1024, item_bytes=8192, max_items=64)
            self.bind_qq_media_cache(channel_id, cache)
        except BaseException:
            directory.cleanup()
            raise
        self._owned_qq_media_caches[channel_id] = (cache, directory)
        return {'state': 'CACHE_BOUND_NO_AUTHORITY', 'persistent': False}

    def close(self):
        """Dispose only caches this owner created; external caches stay caller-owned."""
        for channel_id in tuple(self._owned_qq_media_caches):
            self._discard_qq_media_cache(channel_id)
        self._qq_media_caches.clear()
        for _, adapter in self._nanalink_bili_sources.values():
            adapter.pending.clear()
            adapter.enabled = False
        self._nanalink_bili_sources.clear()

    def cache_qq_observed_image(self, channel_id, source_memory_id, data):
        """Cache bytes of an existing original public perception; no fetch or Grant."""
        import hashlib
        from ..continuity.memory import MemoryService
        from ..continuity.records import RecordService
        from ..nanalink.media_candidates import candidate, resolve_image
        self.app.runtime.cadence.assert_owner()
        channels = [c for c in self.app.config.qq_channels if c.channel_id == channel_id]
        if len(channels) != 1:
            raise CoreError('QQ_CHANNEL_UNBOUND')
        channel = channels[0]
        entry = self._qq_media_caches.get(channel_id)
        binding = (channel.binding_id, channel.backend, channel.account_id, channel.endpoint)
        if not entry or entry[0] != binding:
            self._discard_qq_media_cache(channel_id)
            raise CoreError('QQ_MEDIA_CACHE_UNBOUND')
        surface = self.app.surfaces._binding(channel.binding_id)
        row = MemoryService(self.app.runtime.store).read(source_memory_id)
        selection = candidate(row)
        observation = self.app.runtime.store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='MEDIA_OBSERVATION' AND target_id=?", (source_memory_id,)).fetchone()
        if (selection is None or row['scope'] != surface.scope
                or row['entity_id'] not in {surface.entity_id, self.app.runtime.identity_id}
                or not observation or not RecordService(self.app.runtime.store).current_support(observation[0])):
            raise CoreError('QQ_MEDIA_ORIGINAL_SOURCE_REQUIRED')
        if type(data) is not bytes or not 1 <= len(data) <= 8192 or hashlib.sha256(data).hexdigest() != selection.content_sha256:
            raise CoreError('QQ_MEDIA_SOURCE_BYTES_MISMATCH')
        entry[1].put((data,), source_ref=source_memory_id, media_type='image')
        resolve_image(self.app.runtime.store, entry[1], selection)
        return {'source_memory_id': source_memory_id, 'content_sha256': selection.content_sha256,
                'bytes_cached': len(data), 'execution_authority': False}

    def qq(self, channel_id, message_id, *, retain_shared_life=False, summary=None):
        channels = [c for c in self.app.config.qq_channels if c.channel_id == channel_id]
        if len(channels) != 1:
            raise CoreError("QQ_CHANNEL_UNBOUND")
        channel = channels[0]
        if not channel.enabled or not channel.read_authorized:
            raise CoreError("QQ_CHANNEL_DISABLED_OR_NOT_AUTHORIZED")
        credential = None
        if channel.credential_ref:
            if self.resolver is None or not self.resolver.available(channel.credential_ref):
                raise CoreError("QQ_CREDENTIAL_UNAVAILABLE")
            credential = SecretReference(self.resolver, channel.credential_ref)
        try:
            from .official_transport import OfficialQQHTTPTransport
            transport_type = OfficialQQHTTPTransport if channel.backend == "official" else OneBotHTTPTransport
            transport = transport_type(
                channel.endpoint,
                channel.account_id,
                credential=credential,
                authorized=channel.read_authorized,
                request_limit=8,
                realm="AUTHENTICATED_PLATFORM",
            )
            binding = (channel.binding_id, channel.backend, channel.account_id, channel.endpoint)
            entry = self._qq_media_caches.get(channel_id)
            if entry and entry[0] != binding:
                self._discard_qq_media_cache(channel_id)
                entry = None
            flow = QQReplyWorkflow(self.app, channel, transport, media_cache=entry[1] if entry else None)
            options = {"summary": summary} if summary is not None else {}
            result = flow.receive(message_id, retain_shared_life=retain_shared_life, **options)
            self.health["qq." + channel_id] = result.get("delivery", result.get("state", "UNKNOWN"))
            return result
        finally:
            if credential is not None:
                credential.clear()

    def _qq_binding_check(self, channel, pending, surface_ready):
        """Inspect the actual reader binding without fetching a message or reserving a call."""
        import sqlite3
        from .live_api.contracts import ApiError
        from .official_transport import OfficialQQHTTPTransport

        if pending:
            return "SURFACE_RESTART_REQUIRED"
        if not channel.enabled or not channel.read_authorized:
            return "QQ_CHANNEL_DISABLED_OR_NOT_AUTHORIZED"
        if not surface_ready:
            return "SURFACE_PRIVACY_NOT_BOUND"
        if not channel.activation:
            return "QQ_CANONICAL_ACTIVATION_REQUIRED"
        try:
            factory = OfficialQQHTTPTransport if channel.backend == "official" else OneBotHTTPTransport
            transport = factory(channel.endpoint, channel.account_id, authorized=True,
                                request_limit=0, realm="AUTHENTICATED_PLATFORM")
            _qq_ingress(self.app, channel, transport).require_current_binding()
        except (CoreError, ApiError) as exc:
            return exc.code
        except (OSError, sqlite3.Error, ValueError):
            return "QQ_BINDING_UNVERIFIED"
        return "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED"

    def _qq_read_status(self, channel, pending, surface_ready, present, saved):
        from .platform_bridge import qq_route_snapshot
        # A correction rechecks the binding and the retained exchange but
        # never resolves a platform secret or reserves an inbound read.
        if not pending and saved is None:
            binding = "QQ_BINDING_UNVERIFIED"
        elif not pending and qq_route_snapshot(self.app.config, channel) != qq_route_snapshot(saved, channel):
            binding = "QQ_BINDING_REFRESH_REQUIRED"
        else:
            binding = self._qq_binding_check(channel, pending, surface_ready)
        read_gate = binding
        if (not present and not pending and surface_ready and channel.enabled and channel.read_authorized
                and binding not in {"QQ_BINDING_REFRESH_REQUIRED", "QQ_BINDING_UNVERIFIED"}):
            read_gate = "QQ_CREDENTIAL_UNAVAILABLE"
        store = self.app.runtime.store
        limited, release = _qq_hourly_limit(store, channel)
        capacity = "LOCAL_CAPACITY_AVAILABLE"
        if limited:
            capacity = "QQ_INBOUND_HOURLY_CEILING"
        elif not all(_read_budget(store, key, _QQ_READ_REQUESTS) for key in ("external_requests", "cost_micro_units")):
            capacity = "BUDGET_EXHAUSTED"
        return {"qq_binding_check": binding, "qq_read_capacity": capacity,
                "qq_hourly_release_at_us": release,
                "qq_next_read_check": (read_gate if read_gate != "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED"
                                       or capacity == "LOCAL_CAPACITY_AVAILABLE" else capacity)}

    def view(self):
        from .config import load_config
        try:
            saved = load_config(self.app.home) if self.app.config.qq_channels else None
        except (CoreError, OSError, ValueError):
            saved = None
        channels = []
        bindings = {b.binding_id: b for b in self.app.config.surface_bindings}
        for platform, items in (("qq", self.app.config.qq_channels), ("bilibili", self.app.config.bilibili_channels)):
            for c in items:
                pending = c.binding_id in self._pending_surfaces
                binding = bindings.get(c.binding_id)
                privacy = c.privacy_class if platform == "qq" else ("PERSONAL" if c.kind == "dm" else "PUBLIC")
                surface_ready = bool(not pending and binding and binding.enabled and privacy in binding.permitted_privacy)
                references = (c.credential_ref,) if platform == "qq" else (c.cookie_ref, c.csrf_ref)
                present = all(
                    not ref or self.resolver is not None and self.resolver.available(ref) for ref in references
                )
                if platform == "qq":
                    memory_binding = c.private_memory_binding(self.app.config)
                    checks = self._qq_read_status(c, pending, surface_ready, present, saved)
                    host_ready = (present and surface_ready and memory_binding == "UNIQUE_PRIVATE_BINDING"
                                  and checks["qq_binding_check"] not in {"QQ_BINDING_REFRESH_REQUIRED", "QQ_BINDING_UNVERIFIED"})
                    local_receipt = (surface_ready and memory_binding == "UNIQUE_PRIVATE_BINDING"
                                     and checks["qq_binding_check"] == "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED"
                                     and c.allows_host_retention(binding))
                    can_correct = local_receipt and c.shared_project_notes_read_authorized
                    video_status = "UNAVAILABLE"
                    if local_receipt:
                        if self._pending_presence:
                            video_status = "OWNER_RESTART_REQUIRED"
                        elif not self.app.config.shared_presence:
                            video_status = "SHARED_PRESENCE_DISABLED"
                        elif not c.allows_host_summary(binding):
                            video_status = "TOPIC_SUMMARY_REQUIRED"
                        else:
                            video_status = "INBOX_AND_MESSAGE_RECEIPT" if can_correct else "INBOX_ONLY"
                    # Local eligibility for a new inbound message. A configured
                    # grant alone says nothing about account reachability.
                    eligible = []
                    if host_ready and checks["qq_next_read_check"] == "LOCAL_BINDING_VERIFIED_ACCOUNT_NOT_PROBED":
                        if c.shared_summary_read_authorized:
                            eligible.append("READ_SHARED_SUMMARY")
                        if c.shared_project_notes_read_authorized:
                            eligible.append("READ_PROJECT_NOTES")
                        if c.allows_host_summary(binding):
                            eligible.append("CONFIRM_SUMMARY")
                        if c.allows_host_retention(binding):
                            eligible.append("CONFIRM_RAW_TEXT")
                channels.append(
                    {
                        "platform": platform,
                        "channel_id": c.channel_id,
                        "enabled": c.enabled,
                        "surface_ready": surface_ready,
                        "surface_restart_required": pending,
                        "read_authorized": c.read_authorized,
                        "send_configured": c.send_authorized,
                        **({**checks, "qq_next_message_memory": eligible,
                            "qq_retained_correction": ("CURRENT_RECEIPT_REQUIRED" if can_correct else "UNAVAILABLE"),
                            "qq_video_reply_status": video_status,
                            "qq_withdrawal_receipt": "LOCAL_LOOKUP" if local_receipt else "UNAVAILABLE",
                            "qq_summary_receipt": ("LOCAL_LOOKUP" if local_receipt and c.allows_host_summary(binding)
                                                   else "UNAVAILABLE"),
                            "shared_summary_read_authorized": c.shared_summary_read_authorized,
                            "shared_summary_topic_configured": c.shared_summary_topic is not None,
                            "shared_project_notes_read_authorized": c.shared_project_notes_read_authorized,
                            "incoming_text_retention": "TRANSIENT_TEXT",
                            "qq_private_memory_binding": memory_binding,
                            "host_shared_project_summary": ("EXPLICIT_TOPIC_SUMMARY_REQUIRED"
                                if host_ready and c.allows_host_summary(binding) else "UNAVAILABLE"),
                            "host_single_message_retention": ("EXPLICIT_PROJECT_CONFIRMATION_REQUIRED"
                                if host_ready and c.allows_host_retention(binding)
                                else "UNAVAILABLE")} if platform == "qq" else {}),
                        "secret_state": "AVAILABLE" if present else "MISSING",
                        "activation_configured": c.activation is not None,
                        "state": self.health.get(platform + "." + c.channel_id, "NOT_OBSERVED"),
                        "grants_created": False,
                    }
                )
        return {
            "configuration_revision": self.app.config.revision,
            "channels": channels,
            "second_runtime": False,
            "social_qualification": "NOT_ATTESTED_BY_CONFIGURATION",
        }

    def refresh(self):
        from .config import load_config

        current = load_config(self.app.home)
        from ..nanalink.private_source import reconcile_revoked_sources
        reconcile_revoked_sources(self.app,current)
        self._nanalink_bili_sources.clear()
        # The opportunity source is composed at owner startup. Honor
        # revocation now, but never enable sharing on a channel refresh.
        self._pending_presence = current.shared_presence and not self.app.config.shared_presence
        # The current SurfaceSession and its
        # privacy bindings belong to the owner that started this process.
        active = {b.binding_id: b for b in self.app.config.surface_bindings}
        self._pending_surfaces = {b.binding_id for b in current.surface_bindings if active.get(b.binding_id) != b}

        def refreshed(platform):
            field = platform + "_channels"
            previous = {c.channel_id: c for c in getattr(self.app.config, field)}
            channels = []
            for channel in getattr(current, field):
                if channel.binding_id in self._pending_surfaces:
                    channel = channel.model_copy(update={"enabled": False})
                if previous.pop(channel.channel_id, None) != channel:
                    self.health.pop(platform + "." + channel.channel_id, None)
                channels.append(channel)
            for removed in previous:
                self.health.pop(platform + "." + removed, None)
            return tuple(channels)

        self.app.config = self.app.config.model_copy(
            update={
                "revision": current.revision,
                "shared_presence": self.app.config.shared_presence and current.shared_presence,
                "qq_channels": refreshed("qq"),
                "bilibili_channels": refreshed("bilibili"),
            }
        )
        return self.view()

    def bilibili_dynamics(self, channel_id):
        from .bilibili_runtime import account_workflow
        from ..nanalink.private_source import poll_dynamics
        return poll_dynamics(account_workflow(self.app,self.resolver,channel_id))

    def bilibili_notifications(self, channel_id):
        """Explicit infrastructure poll on the ORIGINAL owner; defaults deny.

        Reuses original account policy/credentials, C.4 normalization and the
        same reply workflow. No new Runtime, timer, Store, model or Grant.
        """
        import asyncio
        from .bilibili_runtime import account_workflow
        from ..nanalink.adapters import BilibiliEventsAdapter
        self._guard_platform_sources()
        workflow = account_workflow(self.app, self.resolver, channel_id)
        revision = digest(workflow.channel.model_dump(mode='json'))
        previous = self._nanalink_bili_sources.get(channel_id)
        if previous is None or previous[0] != revision:
            adapter = BilibiliEventsAdapter(workflow)
            asyncio.run(adapter.connect())
            self._nanalink_bili_sources[channel_id] = (revision, adapter)
        else:
            adapter = previous[1]
            # Use the current resolver/channel/activation, never stale rights.
            adapter.workflow = workflow
        event = asyncio.run(adapter.receive())
        if event is None:
            return {'platform': 'bilibili', 'delivery': 'NO_NEW_BOUND_NOTIFICATION',
                    'external_delivery': False, 'pending_notifications': 0}
        receipt = adapter.receive_event(event)
        delivery = 'SUCCEEDED' if receipt.external_delivery else receipt.reason
        self.health['bilibili.' + channel_id] = delivery
        return {'platform': 'bilibili', 'delivery': delivery,
                'outcome': receipt.outcome.value, 'action_id': receipt.action_id,
                'external_delivery': receipt.external_delivery, 'no_retry': True,
                'pending_notifications': len(adapter.pending)}

    def bilibili(self, channel_id, message_id):
        from .bilibili_runtime import account_message

        result = account_message(self.app, self.resolver, channel_id, message_id)
        self.health["bilibili." + channel_id] = result.get("delivery", "UNKNOWN")
        return result


class SecretReference:
    """Resolve/clear only at each Authorization header, including revocation."""

    def __init__(self, resolver, reference):
        self.resolver, self.reference = resolver, reference

    def available(self):
        return self.resolver.available(self.reference)

    def reveal_for_header(self):
        if not self.available():
            raise CoreError("QQ_CREDENTIAL_UNAVAILABLE")
        value = self.resolver.resolve(self.reference)
        try:
            return value.reveal_for_header()
        finally:
            value.clear()

    def clear(self):
        pass

    def __repr__(self):
        return "<SecretReference redacted>"
