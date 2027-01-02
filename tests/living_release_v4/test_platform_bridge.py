"""Actual HTTP against an owned synthetic OneBot counterpart; no QQ account."""

import json
import socket
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nana_core.actions import OperatorAuthority
from nana_core.clock import ManualClock
from nana_core.contracts import CoreError, GrantSpec, Invocation
from nana_core.continuity import ContinuityStore, IdentityService
from nana_core.continuity.autonomy.contracts import RealizationTarget
from nana_core.continuity.autonomy.governance import GovernanceController, ManagerConstraint
from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
from nana_core.continuity.memory import MemoryService
from nana_core.continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy, RecipientState
from nana_core.continuity.subject import SubjectInput, SubjectLoop
from nana_core.continuity.subject.opportunities import ConcernCue
from nana_core.life.application import LifeApplication
from nana_core.life.platform_bridge import OneBotHTTPTransport, QQCapabilityPort, QQGovernedDelivery, QQIngress
from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation, recent_sources
from tests.cloud_life.conftest import initialize


RESOURCE = "project://qq/private/43"
TARGET = RealizationTarget(capability="world.contact", operation="CONTACT", resource=RESOURCE,
                           resource_class="ORDINARY")


@contextmanager
def counterpart():
    """Independent server retains its effect even when its HTTP ACK is lost."""
    state = {"calls": [], "sent": [], "lose_ack": False, "read_peer": "43", "incoming_sender": "43",
             "incoming_kind": "private", "incoming_group": "77", "account": "42", "redirect": False,
             "messages": {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["calls"].append((self.path, body))
            if state["redirect"]:
                self.send_response(307)
                self.send_header("Location", "/send_private_msg")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/get_login_info":
                data = {"user_id": state["account"]}
            elif self.path in {"/send_private_msg", "/send_group_msg"}:
                state["sent"].append(body)
                if state["lose_ack"]:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.connection.close()
                    return
                data = {"message_id": 100 + len(state["sent"])}
            elif self.path == "/get_msg" and body["message_id"] in state["messages"]:
                data = state["messages"][body["message_id"]]
            elif self.path == "/get_msg" and body["message_id"] == 1:
                data = {"message_id": 1, "message_type": state["incoming_kind"],
                        "group_id": state["incoming_group"], "time": 1,
                        "sender": {"user_id": state["incoming_sender"]},
                        "message": [{"type": "text", "data": {"text": "你好，今天只随便聊聊。"}}]}
            elif self.path == "/get_msg":
                sent = state["sent"][body["message_id"] - 101]
                data = {"message_id": body["message_id"], "message_type": "private", "time": 1,
                        "sender": {"user_id": "42"}, "target_id": state["read_peer"],
                        "message": sent["message"]}
            else:
                self.send_error(404)
                return
            raw = json.dumps({"status": "ok", "retcode": 0, "data": data}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port), state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def transport(endpoint, **updates):
    return OneBotHTTPTransport(endpoint, "42", authorized=True, realm="SYNTHETIC_LOOPBACK", **updates)


def candidate(store, authority, *, key="first", target=TARGET):
    IdentityService(store, authority)
    memory = MemoryService(store)
    memory.entity("project-user", "PERSON")
    cue = ConcernCue(cue_kind="OPPORTUNITY", motivation_source="RELATIONSHIP", topic_key="qq-" + key,
                     possible_behaviors=("SOCIALIZE",), availability="AVAILABLE")
    evidence = memory.capture(EvidenceInput(provenance=Provenance(source_namespace="synthetic.qq",
        source_reference=key, source_kind="USER_STATEMENT"), text=cue.model_dump_json(), privacy_class="PROJECT",
        observed_time_us=store.clock.utc_now_us()))
    mid = memory.add(MemoryCandidate(entity_id="project-user", scope="project-work", memory_type=MemoryType.SEMANTIC,
        epistemic_kind="STATEMENT", source_evidence_id=evidence, text=cue.model_dump_json(),
        predicate_key="concern.open.qq-" + key))
    cycle = SubjectLoop(store, scopes=("project-work",), privacy_classes=("PUBLIC", "PROJECT", "PERSONAL")).run(
        SubjectInput(source_key="synthetic.qq." + key, kind="INTERACTION", origin="USER", entity_id="project-user",
            scope="project-work", observed_at_us=store.clock.utc_now_us(), text="Source-backed contact opportunity",
            privacy_class="PROJECT", source_memory_ids=(mid,), realization_target=target))
    assert cycle.intention.kind == "SOCIAL_INTERACTION" and cycle.intention_id
    return cycle, mid


def original_delivery(store):
    return DeliveryAdmission(store, DeliveryPolicy(recipients=(RESOURCE,), privacy_classes=("PROJECT",),
        quiet_start_utc_hour=0, quiet_end_utc_hour=0), scopes=("project-work",), privacy_classes=("PROJECT",))


def equipped(store, authority, connection, *, grant=True, limit=16):
    GovernanceController(store, authority).initialize(authority)
    recipient = RecipientState(resource=RESOURCE, entity_id="project-user", availability="AVAILABLE",
        observed_at_us=store.clock.utc_now_us(), expires_at_us=store.clock.utc_now_us() + 60_000_000,
        permitted_privacy=("PROJECT",))
    memory = MemoryService(store)
    evidence = memory.capture(EvidenceInput(provenance=Provenance(source_namespace="synthetic.qq-presence",
        source_reference="recipient", source_kind="USER_STATEMENT"), text=recipient.model_dump_json(),
        privacy_class="PROJECT", observed_time_us=store.clock.utc_now_us()))
    from nana_core.storage import digest
    memory.add(MemoryCandidate(entity_id="project-user", scope="project-work", memory_type=MemoryType.EPISODIC,
        epistemic_kind="STATEMENT", source_evidence_id=evidence, text=recipient.model_dump_json(),
        predicate_key="recipient." + digest(RESOURCE)[:32]))
    port = QQCapabilityPort(store, connection, {RESOURCE: ("private", "43")}, host_enabled=True,
                            delivery=original_delivery(store))
    service = QQGovernedDelivery(port, authority, host_enabled=True)
    service.kernel.set_budgets({"write_attempts": limit, "external_requests": limit, "cost_micro_units": limit}, authority)
    if grant:
        service.kernel.grant(GrantSpec(capabilities=("world.contact", "world.action.verify"), resources=(RESOURCE,),
            not_before_us=store.clock.utc_now_us(), expires_at_us=store.clock.utc_now_us() + 100_000_000), authority)
    return service, port


def propose(service, port, cycle):
    data = port.bind_candidate("Original C chose this local test reply", cycle.record_id, privacy="PROJECT")
    admission = port.delivery.assess(cycle, RESOURCE, payload=data)
    assert admission["result"] == "ELIGIBLE"
    outcome, action = service.propose(cycle.intention_id, expected_revision=1,
                                   args={"data_privacy": "PROJECT", "data": data, "admission_id": admission["record_id"]})
    assert outcome.result == "PASS" and action
    return action


def test_real_loopback_http_original_c_manager_grant_budget_kernel_and_verify(tmp_path):
    authority = OperatorAuthority()
    with counterpart() as (url, platform), ContinuityStore(tmp_path / "subject/self.db", ManualClock(), schema_target=13) as store:
        cycle, _ = candidate(store, authority)
        connection = transport(url)
        service, port = equipped(store, authority, connection)
        action = propose(service, port, cycle)
        assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "SUCCEEDED"
        assert len(platform["sent"]) == 1 and connection.calls == 3
        assert [x[0] for x in platform["calls"]] == ["/get_login_info", "/send_private_msg", "/get_msg"]
        assert store.one("budgets", "external_requests")["spent"] == 3
        assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "SUCCEEDED"
        assert len(platform["sent"]) == 1
        assert store.one("core_meta", "cloud.shadow_runtime")  # fence was preserved
        assert not store.db.execute("PRAGMA foreign_key_check").fetchall()


def test_lost_ack_restart_remains_unknown_with_zero_resends_or_regeneration(tmp_path):
    path, clock, authority = tmp_path / "subject/self.db", ManualClock(), OperatorAuthority()
    with counterpart() as (url, platform):
        platform["lose_ack"] = True
        with ContinuityStore(path, clock, schema_target=13) as store:
            cycle, _ = candidate(store, authority)
            service, port = equipped(store, authority, transport(url))
            action = propose(service, port, cycle)
            assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "UNKNOWN"
            assert len(platform["sent"]) == 1
            assert not port.candidates
        with ContinuityStore(path, clock, schema_target=13) as store:
            restarted = transport(url)
            port = QQCapabilityPort(store, restarted, {RESOURCE: ("private", "43")}, host_enabled=True,
                                    delivery=original_delivery(store))
            service = QQGovernedDelivery(port, authority, host_enabled=True)
            assert service.kernel.recover()[action] == "UNKNOWN"
            assert service.kernel.run(action) == "UNKNOWN"
            assert restarted.calls == 0 and len(platform["sent"]) == 1


@pytest.mark.parametrize("denial", ["grant", "budget", "manager"])
def test_missing_original_authority_budget_or_late_veto_makes_zero_requests(tmp_path, denial):
    authority = OperatorAuthority()
    with counterpart() as (url, platform), ContinuityStore(tmp_path / "subject/self.db", ManualClock(), schema_target=13) as store:
        cycle, _ = candidate(store, authority)
        service, port = equipped(store, authority, transport(url), grant=denial != "grant", limit=1 if denial == "budget" else 16)
        action = propose(service, port, cycle)
        if denial == "manager":
            GovernanceController(store, authority).install(ManagerConstraint(constraint_id="late-veto", revision=1,
                issuer=authority.principal, source_reference="synthetic-review", identity_id=store.identity["identity_id"],
                scope="project-work", targets=(TARGET,), effective_from_us=store.clock.utc_now_us(),
                expires_at_us=store.clock.utc_now_us() + 10_000_000, reason_code="DO_NOT_CONTACT"), authority)
            assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "INTENTION_BLOCKED_MANAGER"
        else:
            with pytest.raises(CoreError, match="AUTH_REQUIRED" if denial == "grant" else "BUDGET_EXHAUSTED"):
                service.dispatch(cycle.intention_id, action, expected_revision=1)
        assert not platform["calls"] and not platform["sent"]


def test_independent_receipt_peer_mismatch_is_failed_effect_never_success(tmp_path):
    authority = OperatorAuthority()
    with counterpart() as (url, platform), ContinuityStore(tmp_path / "subject/self.db", ManualClock(), schema_target=13) as store:
        cycle, _ = candidate(store, authority)
        platform["read_peer"] = "99"
        service, port = equipped(store, authority, transport(url))
        action = propose(service, port, cycle)
        assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "FAILED_EFFECT"
        assert len(platform["sent"]) == 1


def test_original_delivery_admission_expiry_blocks_send_before_network(tmp_path):
    authority = OperatorAuthority()
    clock = ManualClock()
    with counterpart() as (url, platform), ContinuityStore(tmp_path / "subject/self.db", clock, schema_target=13) as store:
        cycle, _ = candidate(store, authority)
        service, port = equipped(store, authority, transport(url))
        action = propose(service, port, cycle)
        clock.advance(31_000_000)
        assert service.dispatch(cycle.intention_id, action, expected_revision=1) == "UNKNOWN"
        assert not platform["calls"] and not platform["sent"]


def test_transport_never_follows_redirect_or_changed_account_to_send():
    with counterpart() as (url, platform):
        connection = transport(url)
        platform["redirect"] = True
        with pytest.raises(CoreError, match="HTTP_REJECTED_NO_RETRY"):
            connection.account()
        assert len(platform["calls"]) == 1 and not platform["sent"]
        platform["redirect"], platform["account"] = False, "99"
        with pytest.raises(CoreError, match="ACCOUNT_BINDING_CHANGED"):
            connection.send("private", "43", "No inherited account authority", "echo")
        assert len(platform["calls"]) == 2 and not platform["sent"]


def test_source_erasure_and_forged_invocation_cannot_dispatch(tmp_path):
    authority = OperatorAuthority()
    with counterpart() as (url, platform), ContinuityStore(tmp_path / "subject/self.db", ManualClock(), schema_target=13) as store:
        cycle, mid = candidate(store, authority)
        service, port = equipped(store, authority, transport(url))
        with pytest.raises(CoreError, match="PRIVACY_DOWNGRADE"):
            port.bind_candidate("No downgrade", cycle.record_id, privacy="PUBLIC")
        fake = Invocation(action_id="fake", attempt_id="fake", capability="world.contact", resource=RESOURCE,
                          args={}, args_hash="fake", idempotency_key="fake")
        with pytest.raises(CoreError, match="KERNEL_ACTION_REQUIRED"):
            port.execute(fake)
        action = propose(service, port, cycle)
        MemoryService(store, authority).forget(mid, authority)
        with pytest.raises(CoreError, match="RECORD|SUPPORT"):
            service.dispatch(cycle.intention_id, action, expected_revision=1)
        assert not platform["calls"]


def binding(**updates):
    return SurfaceBinding(binding_id="qq.platform", platform="qq.onebot", surface="chat.direct", adapter="onebot.http",
                          mode="PLATFORM_ADAPTER_NO_SEND", **updates)


def test_trusted_onebot_ingress_reaches_same_original_c_no_send_and_deduplicates(tmp_path):
    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with counterpart() as (url, platform), LifeApplication(home) as app:
        app.pause()
        ingress = QQIngress(app, transport(url), "qq.platform", "43")
        result = ingress.receive(1)
        assert result["state"] == "CORE_REPLY_CANDIDATE" and result["cycle_record_id"]
        assert result["platform_origin"] == "SYNTHETIC_LOOPBACK" and result["external_delivery"] is False
        assert len(app.runtime.store.all("subject_cycles")) == 1
        assert ingress.receive(1)["state"] == "ALREADY_REVIEWED_NO_REPLAY"
        assert len(app.runtime.store.all("subject_cycles")) == 1
        assert not app.runtime.store.all("grants") and not app.runtime.store.all("actions") and not platform["sent"]
        platform["incoming_sender"] = "99"
        with pytest.raises(CoreError, match="SENDER_UNBOUND"):
            ingress.receive(1)
        platform["incoming_sender"], platform["incoming_kind"] = "43", "group"
        with pytest.raises(CoreError, match="PEER_UNBOUND"):
            ingress.receive(1)


def test_group_attribution_uses_only_bound_recent_sources(tmp_path):
    from nana_core.continuity.records import RecordService
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))

    def message(mid, group, sender, text, *segments):
        return {"message_id": mid, "message_type": "group", "group_id": group, "time": mid,
                "sender": {"user_id": sender},
                "message": [*segments, {"type": "text", "data": {"text": text}}]}

    def quote(mid):
        return {"type": "reply", "data": {"id": str(mid)}}

    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()
        platform["messages"].update({
            1: message(1, 77, 43, "Friday works for me."),
            2: message(2, 78, 43, "Separate group: unrelated appointment."),
            3: message(3, 77, 44, "I would prefer Saturday.", quote(1),
                       {"type": "at", "data": {"qq": "42"}},
                       {"type": "at", "data": {"qq": "45"}}),
            4: message(4, 77, 44, "A separate issue.", quote(2)),
            5: message(5, 77, 44, "After withdrawal.", quote(1)),
        })
        link = transport(url)
        original = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        other = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="78")
        current = QQIngress(app, link, "qq.platform", "44", target_kind="group", target_id="77")
        first = original.receive(1)
        other.receive(2)
        current.receive(3)
        attributed = calls[-2]["role_input"]["dialogue"]
        own = attributed["group_message"]
        recent = attributed["recent_turns"]
        quoted = next(turn for turn in recent if turn["speaker"] == "USER")
        assert attributed["text"] == "I would prefer Saturday."
        assert quoted["text"] == "Friday works for me."
        assert own["quoted_recent_message_ref"] == quoted["group_message"]["message_ref"]
        assert own["author_ref"] != quoted["group_message"]["author_ref"]
        assert own["mentions_self"] and len(own["mentioned_refs"]) == 2
        assert quoted["group_message"]["author_ref"] not in own["mentioned_refs"]
        assert all(turn["speaker"] == "USER" for turn in recent)
        assert all("unrelated appointment" not in turn["text"] for turn in recent)
        assert calls[-1]["role_input"]["dialogue"]["group_message"] == own

        current.receive(4)
        unresolved = calls[-2]["role_input"]["dialogue"]["group_message"]
        assert unresolved["has_quote"] and "quoted_recent_message_ref" not in unresolved
        records = RecordService(app.runtime.store)
        for row in app.runtime.store.all("cognitive_requests"):
            request = records.read(row["record_id"])["payload"]["request"]
            assert "group_message" not in request["role_input"]["dialogue"]
        app.forget(first["message_memory_id"])
        current.receive(5)
        unresolved = calls[-2]["role_input"]["dialogue"]["group_message"]
        assert unresolved["has_quote"] and "quoted_recent_message_ref" not in unresolved
        assert len(calls) == 10
        assert [body["message_id"] for path, body in platform["calls"] if path == "/get_msg"] == [1, 2, 3, 4, 5]
        assert not platform["sent"] and not app.runtime.store.all("actions")


def test_group_quote_after_sourced_correction_stays_historical(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    old = "SYNTHETIC the MIRROR runner is ORCHID."
    correction = "SYNTHETIC correction: the MIRROR runner is KESTREL."
    question = "Which runner should we list now?"

    def incoming(mid, sender, text, *, quote=None):
        parts = [{"type": "reply", "data": {"id": str(quote)}}] if quote is not None else []
        return {"message_id": mid, "message_type": "group", "group_id": 77, "time": mid,
                "sender": {"user_id": sender},
                "message": [*parts, {"type": "text", "data": {"text": text}}]}

    def meaning(request):
        current = request["role_input"]["dialogue"]["text"]
        return {"kind": "CORRECTION" if current == correction else "CHAT"}

    with (counterpart() as (url, platform), relay(home, "CHAT", meaning_builder=meaning) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        platform["messages"].update({1: incoming(1, 43, old), 2: incoming(2, 43, correction),
                                      3: incoming(3, 44, question, quote=1)})
        link = transport(url)
        author = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        other = QQIngress(app, link, "qq.platform", "44", target_kind="group", target_id="77")
        original = author.receive(1)
        revised = author.receive(2)
        assert revised["mode"] == "CORRECTION"
        quoted = other.receive(3)

        assert len(calls) == 6
        for request in calls[-2:]:
            dialogue = request["role_input"]["dialogue"]
            assert dialogue["text"] == question
            historical, latest = dialogue["recent_turns"]
            assert (historical["text"], latest["text"]) == (old, correction)
            assert (historical["message_memory_id"], latest["message_memory_id"]) == (
                original["message_memory_id"], revised["message_memory_id"])
            frame = dialogue["group_message"]
            assert frame["quoted_recent_message_ref"] == historical["group_message"]["message_ref"]
            assert historical["group_message"]["author_ref"] == latest["group_message"]["author_ref"] != frame["author_ref"]
        assert quoted["external_delivery"] is False
        assert not platform["sent"] and not app.runtime.store.all("actions")
        assert not app.runtime.store.all("world_beliefs")


def test_quoted_group_question_keeps_the_original_authors_correction_in_a_full_window(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, provider_calls_per_day=24, surface_bindings=(binding(),))
    north = "Correction: my MIRROR handoff is with KESTREL."
    south = "Correction: my MIRROR handoff is with WREN."
    foreign = "Correction: the other speaker's MIRROR handoff is with SWIFT."
    question = "After their own correction, who did the quoted speaker name for MIRROR?"

    def incoming(mid, sender, text, quote=None):
        parts = [{"type": "reply", "data": {"id": str(quote)}}] if quote is not None else []
        return {"message_id": mid, "message_type": "group", "group_id": 77, "time": mid,
                "sender": {"user_id": sender, "nickname": "MIRROR"},
                "message": [*parts, {"type": "text", "data": {"text": text}}]}

    def meaning(call):
        text = call["role_input"]["dialogue"]["text"]
        return {"kind": "CORRECTION" if text.startswith("Correction:") else "CHAT"}

    def render(call):
        dialogue = call["role_input"]["dialogue"]
        quote = dialogue["group_message"].get("quoted_recent_message_ref")
        turns = dialogue["recent_turns"]
        cited = next((turn for turn in turns if turn["group_message"]["message_ref"] == quote), None)
        if dialogue["text"] == question and cited:
            for turn in reversed(turns):
                attribution = turn["group_message"]
                if (attribution["author_ref"] == cited["group_message"]["author_ref"]
                        and attribution.get("quoted_recent_message_ref") == quote):
                    return turn["text"]
            return cited["text"]
        return "SYNTHETIC no resolved original statement"

    with (counterpart() as (url, platform), relay(home, "CHAT", meaning_builder=meaning, renderer=render) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url, request_limit=64)
        a = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        b = QQIngress(app, link, "qq.platform", "44", target_kind="group", target_id="77")
        platform["messages"].update({
            1: incoming(1, 43, "My MIRROR handoff is with ORCHID."),
            2: incoming(2, 44, "My MIRROR handoff is with ROBIN."),
            3: incoming(3, 43, north, quote=1),
            4: incoming(4, 44, south, quote=2),
            5: incoming(5, 44, "Which two original statements were corrected?"),
            6: incoming(6, 44, foreign, quote=1),
            11: incoming(11, 44, question, quote=1),
            12: incoming(12, 44, question, quote=1),
        })
        first, second = a.receive(1), b.receive(2)
        revised_a, revised_b = a.receive(3), b.receive(4)
        assert revised_a["mode"] == revised_b["mode"] == "CORRECTION"
        b.receive(5)
        both = calls[-2:]
        b.receive(6)
        for mid in range(7, 11):
            platform["messages"][mid] = incoming(mid, 44, "收到。")
            assert b.receive(mid)["render_state"] == "C_CHOSE_SILENCE"

        answer = b.receive(11)
        assert answer["text"] == north
        for call in calls[-2:]:
            dialogue = call["role_input"]["dialogue"]
            assert dialogue["recent_history_truncated"]
            turns = {turn["message_memory_id"]: turn for turn in dialogue["recent_turns"]}
            old = turns[first["message_memory_id"]]["group_message"]
            current = turns[revised_a["message_memory_id"]]["group_message"]
            assert dialogue["group_message"]["quoted_recent_message_ref"] == old["message_ref"]
            assert current["quoted_recent_message_ref"] == old["message_ref"]
            assert old["author_ref"] == current["author_ref"] != dialogue["group_message"]["author_ref"]
            assert foreign not in {turn["text"] for turn in turns.values()}

        for call in both:
            turns = {turn["message_memory_id"]: turn["group_message"]
                     for turn in call["role_input"]["dialogue"]["recent_turns"]}
            old_a, old_b = turns[first["message_memory_id"]], turns[second["message_memory_id"]]
            for revised, old in ((revised_a, old_a), (revised_b, old_b)):
                update = turns[revised["message_memory_id"]]
                assert update["author_ref"] == old["author_ref"]
                assert update["quoted_recent_message_ref"] == old["message_ref"]
            assert old_a["author_ref"] != old_b["author_ref"]

        app.forget(first["message_memory_id"])
        assert b.receive(12)["text"] == "SYNTHETIC no resolved original statement"
        for call in calls[-2:]:
            dialogue = call["role_input"]["dialogue"]
            assert dialogue["group_message"]["has_quote"] and "quoted_recent_message_ref" not in dialogue["group_message"]
            assert first["message_memory_id"] not in call["source_context_refs"]
            assert "ORCHID" not in json.dumps(call)
        assert answer["external_delivery"] is False
        assert not platform["sent"] and not app.runtime.store.all("actions") and not app.runtime.store.all("world_beliefs")



def test_group_quote_preserves_the_same_authors_second_correction(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, provider_calls_per_day=24, surface_bindings=(binding(),))
    old = "My MIRROR handoff is with ORCHID."
    revised = "Correction: my MIRROR handoff is with KESTREL."
    latest = "Correction: my MIRROR handoff is with WREN."
    foreign = "Correction: the other speaker's MIRROR handoff is with SWIFT."
    question = "What is the quoted speaker's latest MIRROR handoff?"
    history_question = "What did the quoted speaker say before both corrections?"
    unresolved = "SYNTHETIC no attributable original"

    def incoming(mid, sender, text, quote=None):
        parts = [{"type": "reply", "data": {"id": str(quote)}}] if quote is not None else []
        return {"message_id": mid, "message_type": "group", "group_id": 77, "time": mid,
                "sender": {"user_id": sender, "nickname": "MIRROR"},
                "message": [*parts, {"type": "text", "data": {"text": text}}]}

    def original_statement(dialogue):
        turns = {turn["group_message"]["message_ref"]: turn for turn in dialogue["recent_turns"]}
        turn = turns.get(dialogue["group_message"].get("quoted_recent_message_ref"))
        if not turn:
            return None
        author = turn["group_message"]["author_ref"]
        for _ in range(2):
            turn = turns.get(turn["group_message"].get("quoted_recent_message_ref"))
            if not turn or turn["group_message"]["author_ref"] != author:
                return None
        return turn

    def meaning(call):
        dialogue = call["role_input"]["dialogue"]
        text = dialogue["text"]
        if text == history_question:
            return {"kind": "CHAT" if original_statement(dialogue) else "UNCLEAR"}
        return {"kind": "CORRECTION" if text.startswith("Correction:") else "CHAT"}

    def render(call):
        dialogue = call["role_input"]["dialogue"]
        if dialogue["text"] == history_question:
            first = original_statement(dialogue)
            return first["text"] if first else unresolved
        if dialogue["text"] != question:
            return "SYNTHETIC"
        quote = dialogue["group_message"].get("quoted_recent_message_ref")
        origin = next(turn for turn in dialogue["recent_turns"] if turn["group_message"]["message_ref"] == quote)
        answer = "SYNTHETIC no attributable update"
        author = origin["group_message"]["author_ref"]
        reachable = {quote}
        for turn in dialogue["recent_turns"]:
            group = turn["group_message"]
            if group["author_ref"] == author and group.get("quoted_recent_message_ref") in reachable:
                reachable.add(group["message_ref"])
                answer = turn["text"]
        return answer

    with (counterpart() as (url, platform), relay(home, "CHAT", meaning_builder=meaning, renderer=render) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url, request_limit=64)
        author = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        other = QQIngress(app, link, "qq.platform", "44", target_kind="group", target_id="77")
        platform["messages"].update({
            1: incoming(1, 43, old),
            2: incoming(2, 43, revised, quote=1),
            3: incoming(3, 44, foreign, quote=2),
            4: incoming(4, 43, latest, quote=2),
            12: incoming(12, 44, question, quote=1),
            13: incoming(13, 44, history_question, quote=4),
            14: incoming(14, 44, question, quote=1),
            15: incoming(15, 44, history_question, quote=4),
        })
        first = author.receive(1)["message_memory_id"]
        intermediate = author.receive(2)["message_memory_id"]
        other.receive(3)
        final = author.receive(4)
        assert final["mode"] == "CORRECTION"
        for mid in range(5, 12):
            platform["messages"][mid] = incoming(mid, 44, "收到。")
            assert other.receive(mid)["render_state"] == "C_CHOSE_SILENCE"

        answer = other.receive(12)
        assert answer["text"] == latest
        for call in calls[-2:]:
            dialogue = call["role_input"]["dialogue"]
            assert dialogue["recent_history_truncated"]
            linked = [turn["group_message"] for turn in dialogue["recent_turns"]
                      if turn["text"] in {old, revised, latest}]
            assert len(linked) == 3
            assert linked[1]["quoted_recent_message_ref"] == linked[0]["message_ref"]
            assert linked[2]["quoted_recent_message_ref"] == linked[1]["message_ref"]

        before = len(calls)
        historical = other.receive(13)
        assert (historical["judgment"], historical["text"]) == ("WATCH", old)
        assert [call["cognitive_role"] for call in calls[before:]] == ["INTERPRET", "SOCIAL"]
        for call in calls[before:]:
            dialogue = call["role_input"]["dialogue"]
            turns = {turn["message_memory_id"]: turn["group_message"] for turn in dialogue["recent_turns"]}
            assert dialogue["group_message"]["quoted_recent_message_ref"] == turns[final["message_memory_id"]]["message_ref"]
            assert turns[intermediate]["quoted_recent_message_ref"] == turns[first]["message_ref"]
            assert original_statement(dialogue)["message_memory_id"] == first
            assert {first, intermediate, final["message_memory_id"]} <= set(call["source_context_refs"])

        app.forget(intermediate)
        answer = other.receive(14)
        assert answer["text"] == "SYNTHETIC no attributable update" and answer["external_delivery"] is False
        for call in calls[-2:]:
            assert intermediate not in call["source_context_refs"]
            assert revised not in json.dumps(call)
        historical = other.receive(15)
        assert (historical["judgment"], historical["text"]) == ("ASK", unresolved)
        assert not platform["sent"] and not app.runtime.store.all("actions")


@pytest.mark.parametrize('same_second', [False, True, 'quote-older', 'concurrent'])
def test_group_recall_uses_the_newer_correction_when_an_older_one_arrives_late(tmp_path, same_second):
    concurrent = same_second == 'concurrent'
    quote_older = same_second == 'quote-older'
    same_second = same_second is True
    from tests.independent_life.test_dialogue import relay

    home = tmp_path/'life'
    initialize(home, max_autonomous_materials=0, provider_context_tokens=32768, surface_bindings=(binding(),))
    initial = 'The MIRROR handoff is with ORCHID.'
    current = 'Correction: the MIRROR handoff is with WREN.'
    delayed = 'Correction: the MIRROR handoff is with KESTREL.'
    question = 'Who is handling MIRROR now?'
    unclear = '这两次更正以哪次为准？'

    def meaning(call):
        text = call['role_input']['dialogue']['text']
        if text == question and call['role_input']['dialogue']['group_message'].get('correction_order_unresolved'):
            return {'kind': 'UNCLEAR'}
        return {'kind': 'CORRECTION' if text.startswith('Correction:') else 'CHAT'}

    def render(call):
        frame = call['role_input']['dialogue']
        if frame['text'] != question:
            return 'SYNTHETIC'
        quoted = frame['group_message'].get('quoted_recent_message_ref')
        if not quoted and frame['group_message'].get('correction_order_unresolved'):
            return unclear
        original, = (turn for turn in frame['recent_turns'] if turn['group_message']['message_ref'] == quoted)
        chain = {quoted}
        if quote_older:
            chain.add(original['group_message'].get('quoted_recent_message_ref', 'absent'))
        current_text = 'SYNTHETIC no current correction'
        for turn in frame['recent_turns']:
            message = turn['group_message']
            if (message.get('quoted_recent_message_ref') in chain
                    and message['author_ref'] == original['group_message']['author_ref']):
                chain.add(message['message_ref'])
                current_text = turn['text']
        return current_text

    with (counterpart() as (url, platform),
          relay(home, 'CHAT', meaning_builder=meaning, renderer=render, context_limit=32768) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url, request_limit=24)
        author = QQIngress(app, link, 'qq.platform', '43', target_kind='group', target_id='77')
        reader = QQIngress(app, link, 'qq.platform', '44', target_kind='group', target_id='77')

        def incoming(mid, time, user_id, text, *, quote=None):
            parts = [{'type': 'reply', 'data': {'id': str(quote)}}] if quote is not None else []
            platform['messages'][mid] = {'message_id': mid, 'message_type': 'group', 'group_id': 77,
                'time': time, 'sender': {'user_id': user_id}, 'message': [*parts, {'type': 'text', 'data': {'text': text}}]}
            return (author if user_id == 43 else reader).receive(mid)

        root = incoming(1, 1, 43, initial)
        newest = incoming(2, 2 if same_second or concurrent else 3, 43, current, quote=3 if same_second else 1)
        stale = incoming(3, 2, 43, delayed, quote=1)
        assert newest['mode'] == stale['mode'] == 'CORRECTION'
        for mid in range(4, 10 if concurrent else 11):
            assert incoming(mid, mid, 44, '收到。')['render_state'] == 'C_CHOSE_SILENCE'

        answer = incoming(11, 11, 44, question, quote=3 if quote_older else 1)
        if concurrent:
            assert (answer['judgment'], answer['text']) == ('ASK', unclear)
            for call in calls[-2:]:
                assert not any(turn['message_memory_id'] in call['source_context_refs']
                               for turn in (root, stale, newest))
            incoming(12, 12, 43, current, quote=1)
            assert incoming(13, 13, 44, question, quote=1)['text'] == current
            assert not platform['sent']
            return
        assert answer['text'] == current
        assert [call['cognitive_role'] for call in calls[-2:]] == ['INTERPRET', 'SOCIAL']
        for call in calls[-2:]:
            frame = call['role_input']['dialogue']
            turns = {turn['message_memory_id']: turn for turn in frame['recent_turns']}
            target = stale if quote_older else root
            assert frame['group_message']['quoted_recent_message_ref'] == turns[target['message_memory_id']]['group_message']['message_ref']
            assert newest['message_memory_id'] in turns
            if quote_older:
                for revision in (stale, newest):
                    group = turns[revision['message_memory_id']]['group_message']
                    assert group['quoted_recent_message_ref'] == turns[root['message_memory_id']]['group_message']['message_ref']
            elif same_second:
                parent = turns[stale['message_memory_id']]['group_message']
                assert turns[newest['message_memory_id']]['group_message']['quoted_recent_message_ref'] == parent['message_ref']
            else:
                assert stale['message_memory_id'] not in turns
        if quote_older:
            app.forget(newest['message_memory_id'])
            assert current not in incoming(12, 12, 44, question, quote=3)['text']
            for call in calls[-2:]:
                assert newest['message_memory_id'] not in call['source_context_refs']
                assert current not in json.dumps(call)
        assert not platform['sent'] and not app.runtime.store.all('actions')


@pytest.mark.parametrize("context_budget", [5500, 8192, 32768])
def test_long_group_correction_chain_keeps_the_latest_source_without_inventing_a_quote(tmp_path, context_budget):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, provider_calls_per_day=28,
               provider_context_tokens=context_budget, surface_bindings=(binding(),))
    question = "What is the latest handoff in the quoted thread?"
    old = "The handoff is at location 1."
    updates = [f"Correction: the handoff is at location {number}." for number in range(2, 8)]

    def meaning(call):
        text = call["role_input"]["dialogue"]["text"]
        return {"kind": "CORRECTION" if text.startswith("Correction:") else "CHAT"}

    with (counterpart() as (url, platform),
          relay(home, "CHAT", meaning_builder=meaning, context_limit=32768) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url, request_limit=24)
        author = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        reader = QQIngress(app, link, "qq.platform", "44", target_kind="group", target_id="77")
        texts = [old, *updates, question]
        for mid, text in enumerate(texts, 1):
            sender = 44 if text == question else 43
            quote = 1 if text == question else mid - 1
            segments = [{"type": "reply", "data": {"id": str(quote)}}] if quote else []
            platform["messages"][mid] = {"message_id": mid, "message_type": "group", "group_id": 77,
                "time": mid, "sender": {"user_id": sender}, "message": [*segments, {"type": "text", "data": {"text": text}}]}

        root = author.receive(1)
        corrections = [author.receive(mid) for mid in range(2, 8)]
        assert all(entry["mode"] == "CORRECTION" for entry in corrections)
        result = reader.receive(8)
        assert result["render_state"] == "UNVERIFIED_MODEL_WORDING", result
        assert [call["cognitive_role"] for call in calls[-2:]] == ["INTERPRET", "SOCIAL"]
        for call in calls[-2:]:
            dialogue = call["role_input"]["dialogue"]
            turns = dialogue["recent_turns"]
            assert dialogue["recent_history_truncated"]
            # Compact references now fit at 8192. Check shedding at
            # the smaller budget and the full window at the original limits.
            assert len(turns) == (2 if context_budget == 5500 else 6)
            assert json.loads(call['context_json'])['manifest']['input_tokens'] + app.config.provider_output_tokens <= context_budget
            assert turns[0]["message_memory_id"] == root["message_memory_id"]
            assert turns[-1]["message_memory_id"] == corrections[-1]["message_memory_id"]
            assert turns[0]["group_message"]["message_ref"] == dialogue["group_message"]["quoted_recent_message_ref"]
            assert "quoted_recent_message_ref" not in turns[1]["group_message"]
            for parent, child in zip(turns[1:], turns[2:]):
                assert child["group_message"]["quoted_recent_message_ref"] == parent["group_message"]["message_ref"]
        assert not result["external_delivery"] and not platform["sent"] and not app.runtime.store.all("actions")


def test_qq_group_topic_boundary_does_not_leak_to_other_conversations(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls):
        link = transport(url, request_limit=128)

        def receive(app, mid, peer, text):
            platform["messages"][mid] = {"message_id": mid, "message_type": "group", "group_id": peer, "time": mid,
                "sender": {"user_id": 43}, "message": [{"type": "text", "data": {"text": text}}]}
            return QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id=str(peer)).receive(mid)

        with LifeApplication(home, router=router) as app:
            app.pause()
            identity = app.runtime.identity_id
            assert receive(app, 1, 77, "这个话题先别聊")["mode"] == "RESPECT_BOUNDARY"
            assert not calls
        with LifeApplication(home, router=router) as app:
            assert app.runtime.identity_id == identity
            for mid in range(10, 43):
                receive(app, mid, 79, "可以再讨论")
            assert receive(app, 2, 77, "还在聊前一件事")["mode"] == "RESPECT_BOUNDARY"
            assert not calls
            other = receive(app, 3, 78, "另一个群有自己的话题")
            assert other["render_state"] == "UNVERIFIED_MODEL_WORDING", other["provider_state"]
            assert app.chat("继续正常私聊", privacy="PROJECT")["render_state"] == "UNVERIFIED_MODEL_WORDING"
            assert len(calls) == 4

            app.chat("这个话题先别聊", privacy="PROJECT")
            receive(app, 4, 77, "可以再讨论")
            assert app.chat("私聊话题仍暂停", privacy="PROJECT")["mode"] == "RESPECT_BOUNDARY"
            assert receive(app, 5, 77, "群里继续聊自己的话题")["render_state"] == "UNVERIFIED_MODEL_WORDING"
            app.chat("不要处理这个话题", privacy="PROJECT")
            receive(app, 6, 77, "允许读取")
            assert receive(app, 7, 77, "还是刚才的事")["mode"] == "RESPECT_BOUNDARY"
            assert len(calls) == 6 and not platform["sent"]


@pytest.mark.parametrize("by_mention", [False, True])
@pytest.mark.parametrize("edited", [False, True, "later", "rescheduled", "renamed"])
def test_group_reply_can_follow_the_quoted_speakers_own_quote_after_interjections(tmp_path, by_mention, edited):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),), provider_context_tokens=16384)
    renamed = edited == "renamed"
    late = renamed or edited == "later"
    rescheduled = edited == "rescheduled"
    question = ("What did you offer for the KESTREL handoff?" if by_mention
                else "Which handoff did the quoted speaker offer to cover?")

    if renamed and by_mention:
        question = "What about KESTREL?"

    def handoff(request):
        dialogue = request["role_input"]["dialogue"]
        recent = {turn["group_message"]["message_ref"]: turn for turn in dialogue["recent_turns"]}
        quoted = recent.get(dialogue["group_message"].get("quoted_recent_message_ref"))
        if dialogue["group_message"]["mentioned_refs"]:
            quoted = next((turn for turn in recent.values()
                           if turn["group_message"]["author_ref"] in dialogue["group_message"]["mentioned_refs"]), None)
        parent = recent.get(quoted["group_message"].get("quoted_recent_message_ref")) if quoted else None
        if parent and parent["text"].startswith("Correction:"):
            source = recent.get(parent["group_message"].get("quoted_recent_message_ref"))
            if not source or source["group_message"]["author_ref"] != parent["group_message"]["author_ref"]:
                return None
            later = [turn["text"] for turn in recent.values()
                     if turn["group_message"].get("quoted_recent_message_ref") == source["group_message"]["message_ref"]
                     and turn["group_message"]["author_ref"] == source["group_message"]["author_ref"]
                     and turn is not parent and turn["text"].startswith("Correction:")]
            suffix = (" " + later[0] + " Coverage unconfirmed.") if later else ""
            return dict(parent, text=source["text"] + " " + parent["text"] + suffix)
        if parent:
            source = parent["group_message"]
            for turn in recent.values():
                update = turn["group_message"]
                if (update.get("quoted_recent_message_ref") == source["message_ref"]
                        and update["author_ref"] == source["author_ref"] and turn["text"].startswith("Correction:")):
                    return dict(parent, text=parent["text"] + " " + turn["text"] + " Coverage unconfirmed.")
        return parent

    def meaning(request):
        if request["role_input"]["dialogue"]["text"].startswith("Correction:"):
            return {"kind":"CORRECTION"}
        if request["role_input"]["dialogue"]["text"] == question:
            return {"kind": "CHAT" if handoff(request) else "UNCLEAR"}
        return {"kind": "GROUP_OBSERVE"}

    def render(request):
        original = handoff(request)
        return original["text"] if original else "SYNTHETIC unresolved handoff."

    with (counterpart() as (url, platform), relay(home, "CHAT", meaning_builder=meaning, renderer=render,
          context_limit=16384) as (router, calls), LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url)

        def ingress(mid, author, text, quote=None, mention=None):
            parts = [{"type": "reply", "data": {"id": str(quote)}}] if quote is not None else []
            if mention:
                parts.append({"type":"at", "data":{"qq":str(mention)}})
            platform["messages"][mid] = {"message_id": mid, "message_type": "group", "group_id": 77, "time": {11: 5 if late else 3, 12: 5}.get(mid, mid * 2),
                "sender": {"user_id": author}, "message": [*parts, {"type": "text", "data": {"text": text}}]}
            return QQIngress(app, link, "qq.platform", str(author), target_kind="group", target_id="77").receive(mid)

        old_name = "Saturday FALCON" if renamed else "Saturday KESTREL"
        original = ingress(1, 43, f"The {old_name} handoff still needs someone.")
        if edited and not late:
            revision = ingress(11, 43, "Correction: Monday instead.", quote=1)
        available = ingress(2, 44, "I can cover that one.", quote=11 if edited and not late else 1)
        if late:
            revision = ingress(11, 43, "Correction: Monday KESTREL instead." if renamed
                               else "Correction: Monday instead.", quote=1)
        if rescheduled:
            latest = ingress(12, 43, "Correction: Tuesday instead.", quote=1)
        for mid in range(3, 8):
            assert ingress(mid, 43 + mid % 2, "收到。")["render_state"] == "C_CHOSE_SILENCE"
        other = ingress(8, 44 if by_mention else 45, "The Sunday FINCH handoff is a separate job.")
        before = len(calls)
        result = ingress(9, 45, question, mention=44) if by_mention else ingress(9, 45, question, quote=2)

        assert result["judgment"] == "WATCH" and old_name in result["text"]
        assert "KESTREL" in result["text"]
        assert ("Monday" in result["text"]) == bool(edited)
        assert ("Tuesday" in result["text"]) == rescheduled
        assert ("Coverage unconfirmed" in result["text"]) == (late or rescheduled)
        assert [request["cognitive_role"] for request in calls[before:]] == ["INTERPRET", "SOCIAL"]
        for request in calls[before:]:
            dialogue = request["role_input"]["dialogue"]
            turns = {turn["message_memory_id"]: turn for turn in dialogue["recent_turns"]}
            parent = turns[original["message_memory_id"]]["group_message"]
            direct = turns[available["message_memory_id"]]["group_message"]
            if by_mention:
                assert "quoted_recent_message_ref" not in dialogue["group_message"]
                assert direct["author_ref"] in dialogue["group_message"]["mentioned_refs"]
                assert "FINCH" not in str(request)
            else:
                assert direct["message_ref"] == dialogue["group_message"]["quoted_recent_message_ref"]
                assert turns[other["message_memory_id"]]["group_message"]["message_ref"] != parent["message_ref"]
            if edited:
                update = turns[revision["message_memory_id"]]["group_message"]
                assert update["quoted_recent_message_ref"] == parent["message_ref"]
                assert update["author_ref"] == parent["author_ref"]
                if rescheduled:
                    current = turns[latest["message_memory_id"]]["group_message"]
                    assert current["quoted_recent_message_ref"] == parent["message_ref"]
                    assert current["author_ref"] == parent["author_ref"]
                if not late:
                    parent = update
            assert parent["message_ref"] == direct["quoted_recent_message_ref"]
            assert parent["author_ref"] != direct["author_ref"]
            assert dialogue["recent_history_truncated"] and len(turns) <= 6
        reads = [1, 2, 11] if late else [1, 11, 2] if edited else [1, 2]
        if rescheduled:
            reads.append(12)
        assert [body["message_id"] for path, body in platform["calls"] if path == "/get_msg"] == reads + list(range(3, 10))
        if by_mention:
            app.forget(original["message_memory_id"])
            later = ingress(10, 45, question, mention=44)
            assert later['judgment'] == 'ASK'
            for request in calls[-2:]:
                assert 'Saturday' not in str(request)
                assert original["message_memory_id"] not in request['source_context_refs']
        assert not result["external_delivery"] and not platform["sent"] and not app.runtime.store.all("actions")


def test_group_reply_keeps_verified_quote_when_recent_history_exceeds_budget(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    # Compact references now fit at 8192. Exercise actual budget shedding.
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),), provider_context_tokens=5500)
    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()
        ingress = QQIngress(app, transport(url), "qq.platform", "43", target_kind="group", target_id="77")
        for mid in range(1, 8):
            text = "The meeting is on Saturday." if mid == 1 else "可以再讨论" if mid < 7 else "Which day did we settle on?"
            segments = [{"type": "reply", "data": {"id": "1"}}] if mid == 7 else []
            platform["messages"][mid] = {"message_id": mid, "message_type": "group", "group_id": 77, "time": mid,
                "sender": {"user_id": 43}, "message": [*segments, {"type": "text", "data": {"text": text}}]}
        first = ingress.receive(1)
        assert first["render_state"] == "UNVERIFIED_MODEL_WORDING"
        for mid in range(2, 7):
            ingress.receive(mid)
        before = len(app.runtime.store.all("cognitive_requests"))
        result = ingress.receive(7)
        assert result["render_state"] == "UNVERIFIED_MODEL_WORDING", result["provider_state"]
        assert len(calls) == len(app.runtime.store.all("cognitive_requests")) == before + 2 == 4
        for request in calls[-2:]:
            frame = request["role_input"]["dialogue"]
            assert frame["recent_history_truncated"]
            quote = next(turn for turn in frame["recent_turns"] if turn["message_memory_id"] == first["message_memory_id"])
            assert frame["group_message"]["quoted_recent_message_ref"] == quote["group_message"]["message_ref"]
            assert 1 <= len(frame["recent_turns"]) < 6
        assert not platform["sent"]


def test_group_observation_keeps_context_without_creating_a_reply(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))

    def meaning(request):
        text = request["role_input"]["dialogue"]["text"]
        return {"kind": "GROUP_OBSERVE" if "Other participants" in text else "CHAT"}

    with counterpart() as (url, platform), relay(home, "CHAT", meaning_builder=meaning) as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()
        platform["messages"].update({
            1: {"message_id": 1, "message_type": "group", "group_id": 77, "time": 1,
                "sender": {"user_id": 43},
                "message": [{"type": "text", "data": {"text": "Other participants agreed on Saturday."}}]},
            2: {"message_id": 2, "message_type": "group", "group_id": 77, "time": 2,
                "sender": {"user_id": 43},
                "message": [{"type": "reply", "data": {"id": "1"}},
                            {"type": "text", "data": {"text": "Nana, what do you think of that date?"}}]},
        })
        ingress = QQIngress(app, transport(url), "qq.platform", "43", target_kind="group", target_id="77")
        target = RealizationTarget(capability="world.contact", operation="CONTACT",
                                   resource="project://qq/group/77", resource_class="ORDINARY")
        quiet = ingress.receive(1, reply_target=target)
        assert quiet["render_state"] == "C_CHOSE_SILENCE"
        assert quiet["intention"] == "NO_ACTION" and quiet["text"] is None
        assert quiet["reply_response_id"] is None and quiet["respond_to_memory_ids"] == []
        cycle = app.runtime.store.one("subject_cycles", quiet["cycle_id"])
        assert app.runtime.subject.result(cycle).realization_target is None
        assert len(calls) == 1
        reply = ingress.receive(2, reply_target=target)
        assert reply["render_state"] == "UNVERIFIED_MODEL_WORDING"
        assert len(calls) == 3
        context = calls[-1]["role_input"]["dialogue"]
        assert context["group_message"]["quoted_recent_message_ref"] == context["recent_turns"][0]["group_message"]["message_ref"]
        assert all(turn["speaker"] == "USER" for turn in context["recent_turns"])
        direct = app.chat("Other participants in a private message.", privacy="PROJECT")
        assert direct["provider_state"] == "DIALOGUE_GROUP_PARTICIPATION_UNBOUND"
        assert direct["render_state"] != "C_CHOSE_SILENCE"
        assert len(calls) == 4 and not platform["sent"] and not app.runtime.store.all("actions")


def test_untargeted_group_ack_stays_available_for_later_quoted_cognition_without_model_call(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()
        platform["messages"].update({
            1: {"message_id": 1, "message_type": "group", "group_id": 77, "time": 1,
                "sender": {"user_id": 43}, "message": [{"type": "text", "data": {"text": "收到。"}}]},
            2: {"message_id": 2, "message_type": "group", "group_id": 77, "time": 2,
                "sender": {"user_id": 43}, "message": [{"type": "reply", "data": {"id": "1"}},
                    {"type": "text", "data": {"text": "收到。"}}]},
        })
        ingress = QQIngress(app, transport(url), "qq.platform", "43", target_kind="group", target_id="77")
        quiet = ingress.receive(1)
        assert quiet["render_state"] == "C_CHOSE_SILENCE" and quiet["text"] is None
        assert quiet["intention"] == "NO_ACTION" and quiet["respond_to_memory_ids"] == []
        assert len(calls) == 0 and app.runtime.store.all("cognitive_requests") == []
        assert ingress.receive(1)["state"] == "ALREADY_REVIEWED_NO_REPLAY"
        assert ingress.receive(2)["render_state"] == "UNVERIFIED_MODEL_WORDING"
        assert [call["cognitive_role"] for call in calls] == ["INTERPRET", "SOCIAL"]
        for request in calls:
            dialogue = request["role_input"]["dialogue"]
            previous = dialogue["recent_turns"][0]
            assert previous["group_message"]["message_ref"] == dialogue["group_message"]["quoted_recent_message_ref"]
            assert previous["speaker"] == "USER"
        assert not platform["sent"]


@pytest.mark.parametrize("corrected", [False, True, 'mixed', 'two-topics', 'immediate', 'revised', 'ambiguous'])
def test_group_mentions_focus_current_speakers_without_claiming_quotes(tmp_path, corrected):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),),
               provider_calls_per_day=18 if corrected in ('revised','ambiguous') else 16 if corrected in ('two-topics','immediate') else 12)

    def render(request):
        dialogue = request['role_input']['dialogue']
        if dialogue['group_message'].get('correction_order_unresolved'):
            conflict = dialogue['group_message']['unresolved_mention_refs']
            known = [t['text'] for t in dialogue['recent_turns']
                     if t['group_message']['author_ref'] in dialogue['group_message']['mentioned_refs']
                     and t['group_message']['author_ref'] not in conflict]
            return ' / '.join(known + ['更正的先后还不清楚，以哪次为准？'])
        names = dialogue['group_message']['mentioned_refs']
        turns = {t['group_message']['message_ref']: t for t in dialogue['recent_turns']}
        if corrected and len(names) >= 2:
            result = []
            corrections = {}
            for t in turns.values():
                msg = t['group_message']
                ref = msg.get('quoted_recent_message_ref')
                if (t['text'].startswith('更正') and ref in turns
                        and turns[ref]['group_message']['author_ref'] == msg['author_ref']):
                    corrections[msg['message_ref']] = ref
            for turn in turns.values():
                msg = turn['group_message']
                if msg['author_ref'] not in names:
                    continue
                if msg['has_quote']:
                    if msg['message_ref'] in corrections:
                        parent = turns[corrections[msg['message_ref']]]
                        result.append(parent['text'] + turn['text'])
                elif msg["message_ref"] not in corrections.values():
                    result.append(turn['text'])
            return ' / '.join(result) or '还缺线索'
        return ' / '.join(t['text'] for t in dialogue['recent_turns']
                          if t['group_message']['author_ref'] in names) or '还缺线索'

    def meaning(request):
        if request['role_input']['dialogue']['group_message'].get('correction_order_unresolved'):
            return {'kind': 'UNCLEAR'}
        return {"kind": "CORRECTION"} if request["role_input"]["dialogue"]["text"].startswith("更正") else {}

    with (counterpart() as (url, platform), relay(home, 'CHAT', renderer=render, meaning_builder=meaning) as (router, calls),
          LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url, request_limit=64)

        def say(mid, sender, text, *, group=77, mentions=(), quote=None, when=None):
            parts = [dict(type='at', data={'qq':str(peer)}) for peer in mentions]
            if quote:
                parts.insert(0, dict(type='reply', data={'id':str(quote)}))
            platform['messages'][mid] = dict(message_id=mid, message_type='group', group_id=group, time=when or mid,
                sender={'user_id':sender}, message=[*parts, {'type':'text','data':{'text':text}}])
            return QQIngress(app, link, 'qq.platform', str(sender), target_kind='group', target_id=str(group)).receive(mid)

        focus = '短片组' if corrected in ('two-topics','immediate','revised','ambiguous') else ''
        a = say(1, 43, focus + '我负责剪辑。')
        b = say(2, 44, focus + '我负责收音。')
        say(3, 43, '别组的字幕。', group=78)
        if corrected:
            assert say(4, 43, '更正，改成配音。', quote=1)['mode'] == 'CORRECTION'
        else:
            say(4, 43, '收到。')
        if corrected == 'ambiguous':
            assert say(14, 43, '更正，改成字幕。', quote=1, when=4)['mode'] == 'CORRECTION'
        if corrected == 'revised':
            # A delayed older edit repeats the question more closely than the latest.
            assert say(14, 43, '更正，刚才这两位各自负责什么，我改成字幕。', quote=1, when=3)['mode'] == 'CORRECTION'
        if focus:
            say(5, 43, '晚会我负责灯光。')
            say(6, 44, '晚会我负责主持。')
        for mid in range(7 if focus else 5, 7 if corrected in ('immediate', 'revised') else 12):
            say(mid, 45, '收到。')
        def ask(mid):
            return say(mid, 46, focus + '刚才这两位各自负责什么？', mentions=(42, 43, 44),
                       quote=2 if corrected == 'mixed' else None)
        if corrected == 'ambiguous':
            result = ask(12)
            assert result['text'] == '短片组我负责收音。 / 更正的先后还不清楚，以哪次为准？'
            for call in calls[-2:]:
                frame = call['role_input']['dialogue']
                assert frame['group_message']['correction_order_unresolved']
                assert list(frame['group_message']['unresolved_mention_refs']) == [frame['group_message']['mentioned_refs'][1]]
                assert 'quoted_recent_message_ref' not in frame['group_message']
                assert b['message_memory_id'] in call['source_context_refs']
                assert all(word not in str(call) for word in ('配音', '字幕', '剪辑', '晚会'))
            assert not platform['sent']
            return
        expected = '我负责收音。 / 我负责剪辑。更正，改成配音。' if corrected else '我负责剪辑。 / 我负责收音。'
        if focus:
            expected = '短片组我负责收音。 / 短片组我负责剪辑。更正，改成配音。'
        assert ask(12)['text'] == expected
        for request in calls[-2:]:
            dialogue = request['role_input']['dialogue']
            assert len(dialogue['recent_turns']) <= 6 and dialogue['recent_history_truncated']
            if corrected == 'mixed':
                quoted = [t['text'] for t in dialogue['recent_turns'] if t['group_message']['message_ref']
                          == dialogue['group_message']['quoted_recent_message_ref']]
                assert quoted == ['我负责收音。']
            else:
                assert 'quoted_recent_message_ref' not in dialogue['group_message']
            assert {a['message_memory_id'], b['message_memory_id']} <= set(request['source_context_refs'])
            assert '别组' not in str(request)
            assert '我改成字幕' not in str(request)
            if focus:
                assert '晚会' not in str(request)
        app.forget(a['message_memory_id'])
        assert ask(13)['text'] == focus + '我负责收音。'
        assert '剪辑' not in str(calls[-2:]) and not platform['sent']
        if corrected == 'revised':
            assert '改成字幕' not in str(calls[-2:]) and '改成配音' not in str(calls[-2:])


@pytest.mark.parametrize('mention', (False, True))
def test_group_reply_chain_keeps_each_speaker_and_later_change(tmp_path, mention):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),), provider_context_tokens=16384)
    question = '星河放映的安排后来有变吗？'

    def follow(request):
        frame = request['role_input']['dialogue']
        recent = {t['group_message']['message_ref']: t for t in frame['recent_turns']}
        current = frame['group_message']
        if mention:
            current = next((t['group_message'] for t in reversed(list(recent.values()))
                            if t['group_message']['author_ref'] in current['mentioned_refs']), {})
            current = {'quoted_recent_message_ref': current.get('message_ref')}
        authors = set()
        for _ in range(3):
            parent = recent.get(current.get('quoted_recent_message_ref'))
            if not parent:
                return None
            current = parent['group_message']
            authors.add(current['author_ref'])
        if len(authors) != 3:
            return None
        return next((t['text'] for t in recent.values()
                     if t['group_message'].get('quoted_recent_message_ref') == current['message_ref']
                     and t['group_message']['author_ref'] == current['author_ref']), None)

    def meaning(request):
        text = request['role_input']['dialogue']['text']
        if text == question:
            return {'kind':'CHAT' if follow(request) else 'UNCLEAR'}
        return {'kind':'CORRECTION' if text.startswith('更正') else 'GROUP_OBSERVE'}

    with (counterpart() as (url, platform), relay(home, 'CHAT', meaning_builder=meaning,
            renderer=lambda req: follow(req) or '请再说一下？', context_limit=16384) as (router, calls),
            LifeApplication(home, router=router) as app):
        app.pause()
        link = transport(url)

        def send(n, author, text, quote=None, at=None):
            parts = [{'type':'reply', 'data':{'id':str(quote)}}] if quote else []
            if at:
                parts.append({'type':'at','data':{'qq':str(at)}})
            platform['messages'][n] = dict(message_id=n, message_type='group', group_id=77, time=n,
                sender={'user_id':author}, message=[*parts, {'type':'text','data':{'text':text}}])
            return QQIngress(app, link, 'qq.platform', str(author), target_kind='group', target_id='77').receive(n)

        send(1, 43, '星河放映计划周六在北厅。')
        middle = send(2, 44, '我来拿票。', 1)
        send(3, 45, '那我等你。', 2)
        send(4, 43, '更正，周日南厅。', 1)
        for n in range(5, 11):
            send(n, 46, '收到。')
        send(11, 45, '通勤班车改到西站。')
        route = dict(at=45) if mention else dict(quote=3)
        answer = send(12, 47, question, **route)
        assert answer['judgment'] == 'WATCH' and '周日南厅' in answer['text']
        assert all(follow(req) == '更正，周日南厅。' for req in calls[-2:])
        app.forget(middle['message_memory_id'])
        assert send(13, 47, question, **route)['judgment'] == 'ASK'
        assert all(middle['message_memory_id'] not in req['source_context_refs'] for req in calls[-2:])
        assert not platform['sent'] and not app.runtime.store.all('actions')


def test_exact_group_quote_survives_unrelated_live_turns_without_broadcasting_their_context(tmp_path):
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()

        def incoming(mid, group, text, quote=None):
            parts = [{"type": "reply", "data": {"id": str(quote)}}] if quote is not None else []
            platform["messages"][mid] = {"message_id": mid, "message_type": "group", "group_id": group, "time": mid,
                "sender": {"user_id": 43}, "message": [*parts, {"type": "text", "data": {"text": text}}]}

        link = transport(url)
        mine = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="77")
        other = QQIngress(app, link, "qq.platform", "43", target_kind="group", target_id="78")
        incoming(1, 77, "A Saturday handoff was considered.")
        first = mine.receive(1)
        for mid in range(2, 9):
            incoming(mid, 78, "收到。")
            assert other.receive(mid)["render_state"] == "C_CHOSE_SILENCE"
        incoming(9, 77, "Does that handoff still work?", quote=1)
        assert mine.receive(9)["render_state"] == "UNVERIFIED_MODEL_WORDING"
        assert len(calls) == 4
        for request in calls[-2:]:
            frame = request["role_input"]["dialogue"]
            prior, = frame["recent_turns"]
            assert prior["message_memory_id"] == first["message_memory_id"]
            assert prior["group_message"]["message_ref"] == frame["group_message"]["quoted_recent_message_ref"]
            assert frame["recent_history_truncated"] is False
        assert not platform["sent"]


def test_unbound_group_uses_own_personality_without_inheriting_private_relationship(tmp_path):
    from nana_core.continuity.relational.bootstrap import SubjectBootstrapAuthority, SubjectBootstrapService
    from nana_core.continuity.relational.contracts import RelationalAnchorSpec, SubjectPersonalitySeed
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(permitted_privacy=("PERSONAL",)),))
    with counterpart() as (url, platform), relay(home, "CHAT") as (router, calls), LifeApplication(home, router=router) as app:
        app.pause()
        runtime = app.runtime
        authority = SubjectBootstrapAuthority()
        bootstrap = SubjectBootstrapService(runtime.store, authority)
        bootstrap.install(SubjectPersonalitySeed(identity_id=runtime.identity_id, scope="project-work",
            revision=1, conviction_persistence="HIGH"), authority)
        bootstrap.install(RelationalAnchorSpec(identity_id=runtime.identity_id, scope="project-work",
            anchor_id="fixture-main-user", entity_id="project-user", role_kind="PRIMARY_USER",
            role_label="synthetic primary companion", revision=1, effective_from_us=runtime.clock.utc_now_us()), authority)

        def person(request):
            return next(json.loads(block["data_json"]) for block in json.loads(request["context_json"])["blocks"]
                        if block["kind"] == "PERSON_SELF")

        app.chat("SYNTHETIC direct conversation", privacy="PERSONAL", retain_shared_life=True)
        assert person(calls[-1])["primary_user"]
        platform["incoming_kind"] = "group"
        QQIngress(app, transport(url), "qq.platform", "43", privacy="PERSONAL", private_read_authorized=True,
                  target_kind="group", target_id="77").receive(1)
        assert len(calls) == 4
        for frame in calls[2:]:
            view = person(frame)
            assert view["identity_id"] == runtime.identity_id
            assert view["primary_user"] is False
            assert not view.get("recent_exchanges")
            assert view["traits"]["conviction_persistence"] == "HIGH"
            assert "synthetic primary companion" not in frame["context_json"]
        assert not platform["sent"]


def test_personal_ingress_read_and_retention_are_separate_explicit_bindings(tmp_path):
    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(permitted_privacy=("PERSONAL",)),))
    with counterpart() as (url, _), LifeApplication(home) as app:
        app.pause()
        with pytest.raises(CoreError, match="PRIVATE_INGRESS_NOT_AUTHORIZED"):
            QQIngress(app, transport(url), "qq.platform", "43", privacy="PERSONAL")
        ingress = QQIngress(app, transport(url), "qq.platform", "43", privacy="PERSONAL", private_read_authorized=True)
        assert ingress.receive(1)["raw_body_persisted"] is False
        with pytest.raises(CoreError, match="RETENTION_NOT_AUTHORIZED"):
            app.surfaces.receive(SurfaceObservation(binding_id="qq.platform", event_id="retain", text="private text",
                privacy_class="PERSONAL", approved_summary="Explicit summary", summary_authorization="EXPLICIT_PERSONAL_SUMMARY"))

    allowed = tmp_path / "allowed"
    initialize(allowed, max_autonomous_materials=0, surface_bindings=(binding(permitted_privacy=("PERSONAL",),
        allow_personal_retention=True, personal_retention_consent_ref="operator.summary-consent.1"),))
    with LifeApplication(allowed) as app:
        app.pause()
        result = app.surfaces.receive(SurfaceObservation(binding_id="qq.platform", event_id="retain", topic="qq-private",
            text="private text", privacy_class="PERSONAL", approved_summary="Explicit summary",
            summary_authorization="EXPLICIT_PERSONAL_SUMMARY"))
        mid = result["summary_memory_ids"][0]
        source = MemoryService(app.runtime.store).read(mid)["source_provenance"]
        assert source["domain"] == "CONSENTED_INTERACTION" and source["source_namespace"] == "recorded.conversation.input"
        assert recent_sources(app, "qq-private", "PERSONAL") == (mid,)
        assert not recent_sources(app, "qq-private", "PROJECT")
        app.forget(mid)
        assert not recent_sources(app, "qq-private", "PERSONAL")


def test_real_ingress_requires_original_canonical_channel_binding_before_network(tmp_path):
    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with LifeApplication(home) as app:
        connection = OneBotHTTPTransport("https://example.invalid", "42", authorized=True)
        with pytest.raises(CoreError, match="CANONICAL_ACTIVATION_REQUIRED"):
            QQIngress(app, connection, "qq.platform", "43")
        assert connection.calls == 0


def test_queued_surface_privacy_rejection_keeps_original_owner_running(tmp_path):
    home = tmp_path / "life"
    initialize(home, max_autonomous_materials=0, surface_bindings=(binding(),))
    with LifeApplication(home) as app:
        app.pause()
        app.ingress.offer(SurfaceObservation(binding_id="qq.platform", event_id="forbidden", text="Private input",
            privacy_class="PERSONAL", origin="SYNTHETIC_LOOPBACK"))
        result = app.tick()["surface_ingress"]["result"]
        assert result["error"] == "SURFACE_PRIVACY_NOT_BOUND" and result["judged"] is False
        assert not app.runtime.store.all("subject_cycles")
        app.ingress.offer(SurfaceObservation(binding_id="qq.platform", event_id="allowed", text="Project input",
            privacy_class="PROJECT", origin="SYNTHETIC_LOOPBACK"))
        assert app.tick()["surface_ingress"]["result"]["state"] == "CORE_REPLY_CANDIDATE"
        assert len(app.runtime.store.all("subject_cycles")) == 1


def test_transport_endpoint_and_real_account_shadow_fence(tmp_path):
    for endpoint in ("http://example.com", "https://u:p@example.com", "https://example.com/path", "https://example.com?token=x"):
        with pytest.raises(CoreError, match="SAFE_ENDPOINT_REQUIRED"):
            OneBotHTTPTransport(endpoint, "42", authorized=True)
    authority = OperatorAuthority()
    with ContinuityStore(tmp_path / "subject/self.db", ManualClock(), schema_target=13) as store:
        candidate(store, authority)
        connection = OneBotHTTPTransport("https://example.invalid", "42", authorized=True, realm="AUTHENTICATED_PLATFORM")
        port = QQCapabilityPort(store, connection, {RESOURCE: ("private", "43")}, host_enabled=True)
        service = QQGovernedDelivery(port, authority, host_enabled=True)
        with pytest.raises(CoreError, match="CANONICAL_ACTIVATION_REQUIRED|SHADOW_BLOCKED"):
            service.kernel.set_budgets({"write_attempts": 1, "external_requests": 2, "cost_micro_units": 2}, authority)
        assert connection.calls == 0


def test_owned_image_readback_only_confirms_exact_independent_bytes():
    import base64, hashlib
    with counterpart() as (url, platform):
        connection = transport(url)
        data = b'owned fixture image'
        receipt = connection.send_image('private', '43', 'picture', data, hashlib.sha256(data).hexdigest(), 'key')
        verified = connection.verify_receipt(receipt)
        assert verified.verdict == 'MATCH' and verified.evidence['independent_readback'] is True
        platform['sent'][0]['message'][1]['data']['file'] = 'https://example.invalid/never-fetch'
        assert connection.verify_receipt(receipt).verdict == 'INCONCLUSIVE'
        platform['sent'][0]['message'][1]['data']['file'] = 'base64://d3Jvbmc='
        assert connection.verify_receipt(receipt).verdict == 'INCONCLUSIVE'
        platform['read_peer'] = '99'
        platform['sent'][0]['message'][1]['data']['file'] = 'base64://' + base64.b64encode(data).decode()
        assert connection.verify_receipt(receipt).verdict == 'INCONCLUSIVE'
        assert len(platform['sent']) == 1 and data.decode() not in json.dumps(verified.evidence)


def test_onebot_private_rephrase_after_restart_requires_shared_summary_peer_and_live_source(tmp_path):
    from nana_core.life.control import dispatch
    from nana_core.life.platform_runtime import QQChannelBinding
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / 'life'
    with counterpart() as (url, platform):
        channel = QQChannelBinding(channel_id='peer', binding_id='qq.platform', endpoint=url, account_id='42',
            sender_id='43', target_id='43', enabled=True, read_authorized=True, shared_summary_read_authorized=True)
        space = SurfaceBinding(binding_id='cloud.cli', platform='cloud.cli', surface='chat.direct', adapter='space.live')
        notes_peer = QQChannelBinding(channel_id='notes', binding_id='qq.platform', endpoint=url, account_id='42',
            sender_id='45', target_id='45', enabled=True, read_authorized=True, shared_project_notes_read_authorized=True)
        initialize(home, max_autonomous_materials=0, surface_bindings=(space, binding()), qq_channels=(channel, notes_peer))
        with LifeApplication(home) as app:
            app.pause()
            subject = app.runtime.identity_id
            from nana_core.life.memory_notes import save
            note = save(app, text='观星私人装备寄放在西仓', privacy='PROJECT', request_id='equipment')['memory_id']
            first = dict(binding_id='cloud.cli', event_id='v2.earlier', text='不要存这句原文',
                         approved_summary='观星集合地点是南坡。', summary_owner_ref='1'*64,
                         summary_authorization='EXPLICIT_PROJECT_SUMMARY')
            old, = dispatch(app, {'operation':'surface','observation':first})['summary_memory_ids']
            with pytest.raises(CoreError, match='SURFACE_SUMMARY_TARGET_DENIED'):
                dispatch(app, {'operation':'surface','observation':dict(first, event_id='v2.unrelated',
                         thread_id='different', summary_correction_of=old)})
            for i in range(9):
                saved = dispatch(app, {'operation': 'surface', 'observation': {
                    'binding_id': 'cloud.cli', 'event_id': f'v2.summary{i}', 'text': '不要存这句原文',
                    'summary_owner_ref': '1'*64, 'summary_correction_of': old if not i else None,
                    'approved_summary': '阿音观星集合地点是北坡。' if not i else (
                        f'听歌那位阿音讨论了器材 {i}' if i % 2 else f'别人的观星集合安排 {i}'),
                    'summary_authorization': 'EXPLICIT_PROJECT_SUMMARY'}})
                if not i:
                    source, = saved['summary_memory_ids']

        def render(call):
            if '西仓' in call['context_json']:
                return '西仓'
            return '北坡' if '北坡' in call['context_json'] else '能再给个线索吗？'

        def intent(request):
            equipment = '装备' in request['role_input']['dialogue']['text']
            return {'recall_saved_note': equipment,
                    'recall_query_terms': ['观星'] if equipment else ['观星', '阿音', '集合']}

        with (relay(home, 'CHAT', recall_query_terms=('观星',), renderer=render, meaning_builder=intent) as (router, calls),
              LifeApplication(home, router=router) as app):
            app.pause()
            assert app.runtime.identity_id == subject

            def ask(mid, sender='43', kind='private', endpoint=url, remote=platform, *, equipment=False):
                remote['messages'][mid] = {'message_id': mid, 'message_type': kind, 'time': mid,
                    'sender': {'user_id': sender}, 'group_id': '77', 'message': '笔记里观星装备在哪？' if equipment else '上次说听歌那位看星星在哪儿碰头？'}
                before = len(calls)
                reply = QQIngress(app, transport(endpoint), 'qq.platform', sender, target_kind=kind,
                                  target_id='77' if kind == 'group' else sender).receive(mid)
                assert not reply['external_delivery'] and not platform['sent']
                assert not reply['raw_body_persisted'] and not reply['exchange_record_id']
                turns = calls[before:]
                assert [c['cognitive_role'] for c in turns] == ['INTERPRET', 'SOCIAL']
                assert all('不要存这句原文' not in c['context_json'] for c in turns)
                assert all('南坡' not in c['context_json'] and old not in c['source_context_refs'] for c in turns)
                if sender == '45' and endpoint == url:
                    assert note in turns[-1]['source_context_refs'] and reply['judgment'] == 'WATCH'
                else:
                    assert all('西仓' not in c['context_json'] and note not in c['source_context_refs'] for c in turns)
                    if equipment:
                        assert reply['judgment'] == 'ASK'
                return reply['text'], source in turns[-1]['source_context_refs']

            assert ask(11) == ('北坡', True)
            assert ask(12, '44', equipment=True) == ('能再给个线索吗？', False)
            with pytest.raises(CoreError, match='QQ_RETENTION_REQUIRES_BOUND_PRIVATE_PROJECT'):
                QQIngress(app, transport(url), 'qq.platform', '44').receive(12, retain_shared_life=True)
            assert ask(16, '45', equipment=True) == ('西仓', False)
            assert ask(13, kind='group') == ('能再给个线索吗？', False)
            with counterpart() as (second_url, other):
                assert ask(15, '45', endpoint=second_url, remote=other) == ('能再给个线索吗？', False)
                assert '西仓' not in str(calls[-1]['role_input'])
            app.forget(source)
            assert ask(14) == ('能再给个线索吗？', False)
