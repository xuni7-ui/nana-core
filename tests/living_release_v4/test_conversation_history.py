import pytest
from nana_core.life.application import LifeApplication
from nana_core.life.conversation import history
from nana_core.presence.authority import VirtualClock
from tests.independent_life.test_dialogue import relay
from tests.person_self.conftest import initialize
from tests.first_life_android_v2.test_http_integration import running as running, http, login, base


def test_source_supported_history_survives_restart_but_not_withdrawal(tmp_path):
    home = tmp_path / "home"
    initialize(home)
    clock = VirtualClock()
    with relay(home, "CHAT") as (router, _):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            turn = app.chat("PROJECT retained common experience", privacy="PROJECT", retain_shared_life=True)
            app.chat("PROJECT unretained transient wording", privacy="PROJECT")
            first = history(app, privacy=("PUBLIC", "PROJECT"))
            assert len(first["items"]) == 1
            assert first["items"][0]["exchange_record_id"] == turn["exchange_record_id"]
            assert first["items"][0]["user_text"] == "PROJECT retained common experience"
            assert history(app, privacy=("PUBLIC",))["items"] == []
        with LifeApplication(home, clock=clock, router=router) as app:
            assert history(app, privacy=("PROJECT",))["items"] == first["items"]
            app.forget(turn["message_memory_id"])
            assert history(app, privacy=("PROJECT",))["items"] == []


def test_history_window_is_taken_after_matching_bound_entity_and_exchange_kind(tmp_path):
    from nana_core.continuity.person_self import retain_input
    from nana_core.continuity.records import RecordService

    home = tmp_path / "home"
    initialize(home)
    with LifeApplication(home, clock=VirtualClock()) as app:
        app.pause()
        kept = app.chat("先不聊这个话题", privacy="PROJECT", retain_shared_life=True)
        runtime = app.runtime
        records = RecordService(runtime.store)
        scope = runtime.config.scopes[0]
        owner = runtime.config.entity_id
        other = records.memory.entity("synthetic.other-person", "PERSON")
        unrelated = retain_input(runtime.store, entity_id=other, scope=scope,
            text="SYNTHETIC unrelated statement", privacy="PROJECT", message_id="fixture.other-person")
        exchange = records.read(kept["exchange_record_id"])["payload"]
        with runtime.store.transaction("test.populate_history") as tx:
            for index in range(96):
                body = {**exchange, "entity_id": other, "user_memory_id": unrelated,
                        "user_statement": "SYNTHETIC unrelated statement", "assistant_utterance": str(index)}
                records.create(tx, kind="RELATIONSHIP_EVENT", scope=scope, payload=body, memories=(unrelated,))
            for _ in range(96):
                records.create(tx, kind="RELATIONSHIP_EVENT", scope=scope,
                    payload={"person_kind": "OTHER_RELATIONSHIP_EVENT", "entity_id": owner},
                    memories=(kept["message_memory_id"],))

        view = history(app, privacy=("PROJECT",), scope=scope, entity_id=owner)
        item, = view["items"]
        assert item["exchange_record_id"] == kept["exchange_record_id"]
        assert view["omitted_count"] == 0
        assert history(app, privacy=("PUBLIC",), scope=scope, entity_id=owner)["items"] == []
        app.forget(kept["message_memory_id"])
        assert history(app, privacy=("PROJECT",), scope=scope, entity_id=owner)["items"] == []


def test_actual_bff_history_is_role_scoped_and_receipts_never_replay(running):  # noqa:F811
    from nana_core.life.live_api.contracts import Completion, Role
    from nana_core.life.live_api.auth import Principal
    from nana_core.life.live_api.server import COOKIE
    server, service = running
    headers = login(server, service)
    receipt = http(server, "messages", "POST", {**base(service, "retained-turn"),
        "text": "先不聊这个话题", "retain_shared_life": True, "require_model": True}, headers)[1]
    assert receipt["data"]["state"] == "VERIFIED"
    source = receipt["data"]["result"]["message_memory_id"]
    first = http(server, "conversation/history", headers=headers)[1]
    assert len(first["data"]["items"]) == 1
    assert first["data"]["items"][0]["exchange_record_id"] == receipt["data"]["result"]["exchange_record_id"]
    bound = service.binding
    for field in ("scope", "entity_id"):
        service.binding = bound.model_copy(update={field: "another-bound-coordinate"})
        assert http(server, "conversation/history", headers=headers)[1]["data"]["items"] == []
    service.binding = bound
    assert http(server, "life/shares", headers=headers)[1]["data"]["external_delivery"] is False
    assert http(server, "platform/bilibili", headers=headers)[1]["data"]["items"] == []
    principal = Principal("reader.test", (Role.READER,), "WEB", None, service.auth.generation)
    token, _ = service.auth._session(principal)
    assert http(server, "conversation/history", headers={"Cookie": COOKIE+"="+token})[0] == 403
    service.ledger.reserve("pending-one", "host.web", {}, "MESSAGE", service.ledger.revision, "pending-one")
    service.ledger.transition("pending-one", Completion.UNKNOWN, dispatched=True)
    later = http(server, "conversation/history", headers=headers)[1]
    assert later["data"]["pending_receipts"] == [{"receipt_id": "pending-one", "state": "UNKNOWN"}]
    withdrawn = http(server, "privacy/withdrawal", "POST", {
        **base(service, "withdraw-source"), "operation": "WITHDRAW", "target_id": source}, headers)[1]
    assert withdrawn["data"]["state"] == "VERIFIED"
    assert http(server, "conversation/history", headers=headers)[1]["data"]["items"] == []


@pytest.mark.parametrize('text', ['SYNTHETIC '+('complete explanation. '*600), '🌙'*10000], ids=['ascii-long','unicode-long'])
def test_complete_long_retained_speech_survives_restart_and_withdrawal(tmp_path,text):
    home=tmp_path/'home';initialize(home);clock=VirtualClock()
    with relay(home,'CHAT',renderer=lambda _:text,stream_fixture={}) as (router,requests):
        with LifeApplication(home,clock=clock,router=router) as app:
            app.pause();app.response_sink=lambda _:None
            turn=app.chat('SYNTHETIC long discussion',privacy='PROJECT',retain_shared_life=True)
            assert turn['text']==text and turn['render_state']=='UNVERIFIED_MODEL_WORDING'
            first=history(app,privacy=('PROJECT',))
            assert first['items'][-1]['reply_text']==text and first['omitted_count']==0
            assert history(app,privacy=('PUBLIC',))['items']==[]
            identity=app.runtime.identity_id;assert len(requests)==2
        with LifeApplication(home,clock=clock) as app:
            app.pause();assert app.runtime.identity_id==identity
            assert history(app,privacy=('PROJECT',))==first
            app.forget(turn['message_memory_id'])
            assert history(app,privacy=('PROJECT',))['items']==[]
