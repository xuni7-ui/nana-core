"""HTTP -> original ledger/UDS/owner/C -> loopback provider, no paid model."""
from contextlib import contextmanager
from types import SimpleNamespace
import shutil,threading
import pytest
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from tests.first_life_android_v2.test_supervisor import owned
from tests.first_life_android_v2.test_continuous_inputs import setup,running_owner
from tests.first_life_android_v2.test_http_integration import http,login,base,ORIGIN,PW
from tests.independent_life.test_dialogue import relay


@contextmanager
def sequence_api(tmp_path,roles=tuple(Role),*,stream_fixture=None,renderer=None,meaning_builder=None,coalesce_continuations=False,total_limit=None):
    home,binding,_=owned(tmp_path);setup(home)
    if total_limit is not None:
        from nana_core.life.config import load_config, update_config
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={"revision": cfg.revision + 1,
            "provider_total_calls_limit": total_limit,
            "provider_calls_per_hour": max(cfg.provider_calls_per_hour, total_limit),
            "provider_calls_per_day": max(cfg.provider_calls_per_day, total_limit),
            "per_provider_calls_per_day": max(cfg.per_provider_calls_per_day, total_limit)}), expected_revision=cfg.revision)
    with bound_api(tmp_path, home, binding, stream_fixture=stream_fixture, renderer=renderer,
                   meaning_builder=meaning_builder, coalesce_continuations=coalesce_continuations,
                   roles=roles) as api:
        yield api


@contextmanager
def bound_api(tmp_path, home, binding, *, roles=tuple(Role), stream_fixture=None, renderer=None,
              meaning_builder=None, coalesce_continuations=False, clock=None):
    with relay(home,'CHAT',stream_fixture=stream_fixture,renderer=renderer,meaning_builder=meaning_builder) as (router,calls),running_owner(home,router,coalesce_continuations=coalesce_continuations,clock=clock) as owner:
        shutil.copyfile(home/'test-providers.json',home/'providers.json')
        supervisor=SimpleNamespace(home=home,binding=binding,provider_live_authorized=False,
            status=lambda:{'owner_epoch':owner['control'].app.runtime.lease.epoch,'process_ready':True,'source_commit':'a'*40},
            verify_binding=lambda:None)
        service=GatewayService(supervisor,AuthService(tmp_path/'auth.json',password=PW,roles=roles),tmp_path/'gateway')
        service.fixture_owner=owner
        server=ApiServer(('127.0.0.1',0),service,public_origin=ORIGIN)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:yield server,service,calls
        finally:server.shutdown();thread.join(3);server.server_close()


def test_space_can_locate_summary_committed_before_dialogue(tmp_path, monkeypatch):
    from nana_core.contracts import CoreError
    from nana_core.life.live_api.ledger import OperationLedger

    with sequence_api(tmp_path) as (server, service, calls):
        headers = login(server, service)
        owner = service.fixture_owner
        def interrupted(*args, **kwargs):
            raise CoreError('SYNTHETIC_DIALOGUE_INTERRUPTED')

        monkeypatch.setattr(owner['control'].app, 'chat', interrupted)
        body = dict(client_request_id='same-event', thread_id='reports', topic='visit',
                    text='临时输入不留存', approved_summary='改去南坪看星星', privacy_class='PROJECT',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY')
        for key in ('first', 'second'):
            response = http(server, 'messages', 'POST', {**base(service, key), **body}, headers)[1]['data']
            assert response['state'] == 'UNKNOWN' and response['no_retry']
        service.ledger = OperationLedger(service.ledger.document.path)

        def locate(key):
            receipt = http(server, 'receipts/' + key, headers=headers)[1]['data']
            assert receipt['state'] == 'UNKNOWN' and receipt['no_retry']
            return receipt['result']

        assert not locate('second')
        found = locate('first')
        assert set(found) == {'summary_memory_ids'}
        mid, = found['summary_memory_ids']
        dropped = http(server, 'privacy/withdrawal', 'POST',
                       {**base(service, 'drop'), 'operation':'WITHDRAW', 'target_id':mid}, headers)[1]
        assert dropped['data']['state'] == 'VERIFIED' and not locate('first')
        assert not calls
    assert owner['surface_events'] == owner['actions'] == 0


def test_retained_project_miss_returns_a_correction_handle_only_for_unqualified_lookup(tmp_path, monkeypatch):
    from nana_core.life.live_api.ledger import OperationLedger
    from nana_core.life.control import request
    from .test_memory_notes import note

    def interpret(_):
        return {"recall_saved_note": True, "recall_query_terms": ["ORION"]}

    with sequence_api(tmp_path, meaning_builder=interpret) as (server, service, calls):
        headers = login(server, service)

        def ask(key, question):
            body = {**base(service, key), "text": question, "retain_shared_life": True}
            return http(server, "messages", "POST", body, headers)[1]["data"]["result"]

        dated = ask("dated", "What did I save about ORION on 2026-11-14?")
        assert dated["judgment"] == "ASK" and "recall_exchange_id" not in dated
        row = ask("general", "What did I save about ORION?")
        assert row["recall_exchange_id"] == row["exchange_record_id"]
        def receipt_result(key):
            return http(server, "receipts/" + key, headers=headers)[1]["data"]["result"]

        # A second operation with the same client event only sees no-replay.
        duplicate = {**base(service, "other-key"), "client_request_id":"general",
                     "text":"What did I save about ORION?", "retain_shared_life":True}
        prior = http(server, "messages", "POST", duplicate, headers)[1]["data"]["result"]
        assert prior["state"] == "ALREADY_REVIEWED_NO_REPLAY"
        ledger = OperationLedger(service.ledger.document.path)
        monkeypatch.setattr(service, "ledger", ledger)
        monkeypatch.setattr(service, "receipt_privacy", {})
        monkeypatch.setattr(service, "receipt_scopes", {})
        before = ledger.document.read()
        result = receipt_result("general")
        assert result == {"recall_exchange_id":row["exchange_record_id"]}
        assert receipt_result("dated") == receipt_result("other-key") == {}
        service.auth.roles = (Role.CONVERSATION, Role.READER)
        headers = login(server, service)
        assert receipt_result("general") == {}
        service.auth.roles = tuple(Role)
        headers = login(server, service)
        assert not ledger.volatile and ledger.document.read() == before
        correction = note(service, "link", "排班·星河\n星期二", recall_exchange_id=result["recall_exchange_id"])
        status, receipt, _ = http(server, "memories/notes", "POST", correction, headers)
        assert status == 200 and receipt["data"]["result"]["recall_feedback"] == "SAVED_NOT_QUALIFIED"
        assert receipt_result("general") == {}
        assert request(service.supervisor.home, {"operation":"forget", "memory_id":row["message_memory_id"]})["ok"]
        assert receipt_result("general") == {}
        assert len(calls) == 4


def test_manager_can_correct_a_literal_hit_without_redirecting_the_whole_topic(tmp_path):
    from .test_memory_notes import note
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    def interpret(_):
        return {"recall_saved_note": True, "recall_query_terms": ["青禾"]}

    with sequence_api(tmp_path, renderer=render_from_supplied_sources, meaning_builder=interpret) as (server, service, calls):
        headers = login(server, service)

        def remember(key, value, **options):
            request = note(service, key, value, **options)
            code, receipt, _ = http(server, "memories/notes", "POST", request, headers)
            assert code == 200, receipt
            return receipt["data"]["result"]

        def ask(key, question, *, retain=False):
            request = {**base(service, key), "text": question, "retain_shared_life": retain}
            return http(server, "messages", "POST", request, headers)[1]["data"]["result"]

        remember("old", "青禾排练室\n西楼")
        notice = "临时集合点\n东门"
        target = remember("notice", notice)
        question = "青禾这次在哪里碰头？"
        reply = ask("first", question, retain=True)
        assert "西楼" in reply["text"]
        assert reply["recall_basis"] == "SAVED_NOTE"
        assert reply["recall_review"] == "LINK_DIFFERENT_EXISTING_NOTE"
        assert http(server, "bootstrap", headers=headers)[1]["capabilities"]["recall_existing_note_link"]
        link = {**base(service, "redirect"), "existing_note_id": target["memory_id"],
                "privacy_class": "PROJECT", "consent": True, "recall_exchange_id": reply["exchange_record_id"]}
        for mixed in (dict(text="unexpected edit"), dict(target_id=target["memory_id"]),
                      dict(privacy_class="PUBLIC"), dict(recall_exchange_id=None), dict(consent=False)):
            assert http(server, "memories/notes", "POST", {**link, **mixed}, headers)[0] == 400
        status, receipt, _ = http(server, "memories/notes", "POST", link, headers)
        assert status == 200 and receipt["data"]["state"] == "VERIFIED", receipt
        corrected = receipt["data"]["result"]
        assert corrected["note_unchanged"] and corrected["memory_id"] == target["memory_id"]
        assert "东门" not in str(receipt)
        assert http(server, "memories/notes", "POST", link, headers)[1]["data"]["result"] == corrected
        repeat = ask("repeat", question, retain=True)
        assert "东门" in repeat["text"] and repeat["recall_basis"] == "CONFIRMED_LINK"
        assert "西楼" not in str(calls[-2:])
        room = ask("room", "青禾排练室在哪里？")
        assert "西楼" in room["text"] and "recall_basis" not in room
        alternative = remember("alternative", "备选地点\n北站")
        remember("conflict", "备选地点\n北站", target_id=alternative["memory_id"],
                 recall_exchange_id=reply["exchange_record_id"])
        assert ask("ambiguous", question)["judgment"] == "ASK"
        from tests.independent_life.test_note_recall import supplied_notes
        assert not supplied_notes(calls[-1]) and len(calls) == 8


def body(service,key='sequence'):
    return {**base(service,key),'thread_id':'same-recipient','privacy_class':'PROJECT','require_model':True,
        'messages':[{'client_message_id':'part-'+str(i),'text':'SYNTHETIC sequence input '+str(i)} for i in range(3)]}


@pytest.mark.parametrize("retain", [False, True])
def test_sequence_checks_whole_budget_before_consuming_any_input(tmp_path, retain):
    with sequence_api(tmp_path, total_limit=4) as (server, service, calls):
        headers = login(server, service)
        http(server, "bootstrap", headers=headers)
        request = {**body(service), "retain_shared_life": retain}
        if not retain:
            request["messages"].append({"client_message_id": "part-3", "text": "One last detail"})
        def submit(value):
            return http(server, "messages/sequence", "POST", value, headers)[1]["data"]

        rejected = submit(request)
        assert rejected["state"] == "REJECTED" and rejected["error"] == "PROVIDER_TOTAL_CALL_BUDGET"
        assert not rejected["dispatch_happened"] and not calls
        short = {**request, **base(service, "short"), "messages": request["messages"][:-1]}
        receipt = submit(short)
        assert receipt["state"] == "VERIFIED" and receipt["result"]["coalesced"] is (not retain)
        assert submit(short)["state"] == "VERIFIED" and len(calls) == 4
    assert service.fixture_owner["surface_events"] == len(short["messages"])


@pytest.mark.parametrize("manager", [True, False])
def test_retained_sequence_keeps_each_correction_with_its_own_question(tmp_path, manager, monkeypatch):
    from nana_core.life.live_api.ledger import OperationLedger
    from .test_memory_notes import note
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    def interpret(request):
        text = request["role_input"]["dialogue"]["text"]
        return {"recall_saved_note": True, "recall_query_terms": ["青禾" if "青禾" in text else "ORION"]}

    roles = tuple(Role) if manager else (Role.CONVERSATION, Role.READER)
    with sequence_api(tmp_path, roles, renderer=render_from_supplied_sources,
                      meaning_builder=interpret) as (server, service, calls):
        headers = login(server, service)
        http(server, "bootstrap", headers=headers)
        if manager:
            seed = note(service, "room", "青禾排练室\n西楼")
            assert http(server, "memories/notes", "POST", seed, headers)[0] == 200
        request = {**body(service), "retain_shared_life": True, "messages": [
            {"client_message_id": "room-query", "text": "青禾排练室在哪里？"},
            {"client_message_id": "project-query", "text": "What did I save about ORION?"},
        ]}
        result = http(server, "messages/sequence", "POST", request, headers)[1]["data"]["result"]
        first, second = result["results"]
        assert second["judgment"] == "ASK" and first["exchange_record_id"] != second["exchange_record_id"]
        assert len(calls) == 4 and not result["external_delivery"]
        if not manager:
            assert all(not {"recall_exchange_id", "recall_basis", "recall_review"}.intersection(row)
                       for row in (first, second))
            return
        assert "西楼" in first["text"] and first["recall_basis"] == "SAVED_NOTE"
        assert first["recall_review"] == "LINK_DIFFERENT_EXISTING_NOTE" and "recall_exchange_id" not in first
        assert second["recall_exchange_id"] == second["exchange_record_id"] and "recall_basis" not in second
        def review(message_id, auth=headers):
            path = "receipts/sequence?client_message_id=" + message_id
            code, response, _ = http(server, path, headers=auth)
            assert code == 200, response
            return response["data"]["result"]

        # Explicit message selection always yields just a current action,
        # including when the original receipt still has cached text.
        assert review("project-query") == {"recall_exchange_id":second["exchange_record_id"]}
        correction = note(service, "link", "排班·星河\n星期二", recall_exchange_id=second["recall_exchange_id"])
        saved = http(server, "memories/notes", "POST", correction, headers)[1]["data"]["result"]
        assert saved["recall_feedback"] == "SAVED_NOT_QUALIFIED"
        repeat = {**base(service, "repeat"), "retain_shared_life": True, "text": request["messages"][1]["text"]}
        other = http(server, "messages", "POST", repeat, headers)[1]["data"]["result"]
        assert other["judgment"] == "ASK" and "星期二" not in other["text"]
        same = {**repeat, **base(service, "same-thread"), "thread_id": request["thread_id"]}
        reply = http(server, "messages", "POST", same, headers)[1]["data"]["result"]
        assert "星期二" in reply["text"] and reply["recall_basis"] == "CONFIRMED_LINK"
        count = len(calls)
        service.auth.roles = (Role.CONVERSATION, Role.READER)
        limited = login(server, service)
        recalled = http(server, "receipts/same-thread", headers=limited)[1]["data"]["result"]
        assert recalled["text"] == reply["text"] and "recall_basis" not in recalled
        replay = http(server, "messages/sequence", "POST", request, limited)[1]["data"]["result"]
        assert all(not {"recall_exchange_id", "recall_basis", "recall_review"}.intersection(row)
                   for row in replay["results"])
        service.auth.roles = tuple(Role)
        restored = login(server, service)
        original = http(server, "receipts/sequence", headers=restored)[1]["data"]["result"]
        assert original == result
        assert review("project-query", restored) == {}
        ledger = OperationLedger(service.ledger.document.path)
        monkeypatch.setattr(service, "ledger", ledger)
        monkeypatch.setattr(service, "receipt_privacy", {})
        monkeypatch.setattr(service, "receipt_scopes", {})
        before = ledger.document.read()
        assert review("room-query", restored) == {"exchange_record_id":first["exchange_record_id"],
                                                  "recall_basis":"SAVED_NOTE",
                                                  "recall_review":"LINK_DIFFERENT_EXISTING_NOTE"}
        assert review("project-query", restored) == review("unrelated", restored) == {}
        assert http(server, "receipts/sequence", headers=restored)[1]["data"]["result"] == {}
        service.auth.roles = (Role.CONVERSATION, Role.READER)
        limited = login(server, service)
        assert review("room-query", limited) == {}
        service.auth.roles = tuple(Role)
        headers = login(server, service)
        from nana_core.life.control import request as owner_request
        assert owner_request(service.supervisor.home, {"operation":"forget", "memory_id":first["message_memory_id"]})["ok"]
        assert review("room-query", headers) == {}
        assert not ledger.volatile and ledger.document.read() == before
        assert len(calls) == count


def test_actual_http_sequence_has_original_receipt_sources_and_idempotency(tmp_path):
    with sequence_api(tmp_path) as (server,service,calls):
        headers=login(server,service)
        bootstrap=http(server,'bootstrap',headers=headers)[1]
        assert bootstrap['capabilities']['conversation_sequence'] is True
        request=body(service)
        code,value,_=http(server,'messages/sequence','POST',request,headers)
        assert code==200 and value['data']['state']=='VERIFIED',value
        result=value['data']['result'];assert result['coalesced'] and len(result['results'])==3
        rows=result['results'];assert [r['client_message_id'] for r in rows]==['part-0','part-1','part-2']
        mids=[r['message_memory_id'] for r in rows]
        assert rows[-1]['respond_to_memory_ids']==mids and rows[0]['respond_to_memory_ids']==[]
        assert rows[-1]['text']=='A deliberately synthetic language response'
        assert len(calls)==4 and all(r['external_delivery'] is False for r in rows)
        assert http(server,'messages/sequence','POST',request,headers)[1]['data']['state']=='VERIFIED'
        assert len(calls)==4
        assert http(server,'receipts/sequence',headers=headers)[1]['data']['result']['results'][-1]['text']==rows[-1]['text']
        assert 'SYNTHETIC sequence input' not in service.ledger.document.path.read_text()


def test_lost_sequence_completion_stays_unknown_and_never_redispatches(tmp_path,monkeypatch):
    from nana_core.life.live_api import bridge
    original=bridge.core_request;dispatches=[]
    def lost(home,value,**kwargs):
        result=original(home,value,**kwargs)
        if value.get('operation')=='surface-sequence':dispatches.append(value);raise OSError('SYNTHETIC lost ACK')
        return result
    with sequence_api(tmp_path) as (server,service,calls):
        headers=login(server,service);http(server,'bootstrap',headers=headers)
        monkeypatch.setattr(bridge,'core_request',lost)
        request=body(service)
        assert http(server,'messages/sequence','POST',request,headers)[1]['data']['state']=='UNKNOWN'
        assert http(server,'receipts/sequence',headers=headers)[1]['data']['state']=='UNKNOWN'
        history=http(server,'conversation/history',headers=headers)[1]['data']
        assert history['pending_receipts']==[{'receipt_id':'sequence','state':'UNKNOWN'}]
        assert not history['items']
        assert http(server,'messages/sequence','POST',request,headers)[1]['data']['state']=='UNKNOWN'
        assert len(dispatches)==1 and len(calls)==4


@pytest.mark.parametrize('change,expected',[('private',403),('duplicate',400),('wire-bound',413),('csrf',403)])
def test_sequence_rejects_invalid_admission_without_core_effects(tmp_path,change,expected):
    with sequence_api(tmp_path) as (server,service,calls):
        headers=login(server,service);http(server,'bootstrap',headers=headers);request=body(service)
        if change=='private':request['privacy_class']='PERSONAL'
        elif change=='duplicate':request['messages'][1]['client_message_id']='part-0'
        elif change=='wire-bound':request['messages']=request['messages'][:2];[m.update(text='月'*2048) for m in request['messages']]
        elif change=='csrf':headers.pop('X-Nana-CSRF')
        assert http(server,'messages/sequence','POST',request,headers)[0]==expected
        assert not calls and service.ledger.revision==0


def test_old_core_status_does_not_advertise_or_dispatch_sequences(tmp_path,monkeypatch):
    from nana_core.life.live_api import bridge
    original=bridge.core_request;dispatches=[]
    def old_status(home,value,**kwargs):
        result=original(home,value,**kwargs)
        if value=={'operation':'view','view':'status'}:
            result['result'].pop('conversation_sequence',None)
        if value.get('operation')=='surface-sequence':dispatches.append(value)
        return result
    with sequence_api(tmp_path) as (server,service,calls):
        monkeypatch.setattr(bridge,'core_request',old_status)
        headers=login(server,service)
        assert http(server,'bootstrap',headers=headers)[1]['capabilities']['conversation_sequence'] is False
        code,response,_=http(server,'messages/sequence','POST',body(service),headers)
        assert code==200 and response['data']['state']=='REJECTED'
        assert response['data']['error']=='CONVERSATION_SEQUENCE_UNAVAILABLE'
        assert response['data']['dispatch_happened'] is False and not dispatches and not calls


def test_reader_does_not_acquire_conversation_write_permission(tmp_path):
    with sequence_api(tmp_path,roles=(Role.READER,)) as (server,service,calls):
        headers=login(server,service)
        assert http(server,'messages/sequence','POST',body(service),headers)[0]==403
        assert not calls and service.ledger.revision==0


@pytest.mark.parametrize('before_receipt', [False, True])
def test_withdrawal_withholds_the_whole_multi_source_cached_reply(tmp_path, monkeypatch, before_receipt):
    from nana_core.life.control import request
    from nana_core.life.live_api import bridge

    def withdraw(result):
        mid = result['results'][0]['message_memory_id']
        assert request(service.supervisor.home, {'operation':'forget', 'memory_id':mid})['ok']

    original = bridge.core_request

    def dispatch(home, command, **kwargs):
        response = original(home, command, **kwargs)
        if command['operation'] == 'surface-sequence' and before_receipt:
            withdraw(response['result'])
        return response

    with sequence_api(tmp_path) as (server,service,calls):
        headers=login(server,service);http(server,'bootstrap',headers=headers)
        monkeypatch.setattr(bridge, 'core_request', dispatch)
        saved=http(server,'messages/sequence','POST',body(service),headers)[1]['data']
        assert saved['state']=='VERIFIED'
        if before_receipt:
            assert saved['result'] == {'state':'BODY_WITHHELD_SOURCE_CHANGED'}
        else:
            withdraw(saved['result'])
        receipt=http(server,'receipts/sequence',headers=headers)[1]['data']
        assert receipt['state']=='VERIFIED' and receipt['result']=={'state':'BODY_WITHHELD_SOURCE_CHANGED'}
        assert 'A deliberately synthetic language response' not in str(receipt) and len(calls)==4


def test_project_correction_receipts_follow_current_learning_without_replaying_writes(tmp_path, monkeypatch):
    import time
    from nana_core.life.control import request
    from .test_memory_notes import note
    from tests.independent_life.test_note_recall import render_from_supplied_sources

    def interpret(request):
        query = request["role_input"]["dialogue"]["text"]
        return {"recall_saved_note": True, "recall_query_terms": [query.split("跟")[-1][:2]]}

    with sequence_api(tmp_path, renderer=render_from_supplied_sources, meaning_builder=interpret,
                      total_limit=12) as (server, service, calls):
        headers = login(server, service)
        home = service.supervisor.home
        proofs = []

        def get(key):
            status, receipt, _ = http(server, "receipts/" + key, headers=headers)
            assert status == 200
            return receipt["data"]["result"]

        for show, name, question in (
            ("海棠", "林青", "海棠散场后，林青走哪里？"),
            ("海风", "林夏", "林夏跟海风走哪边"),
            ("立春", "白芷", "立春散场后，白芷走哪里"),
            ("星夜", "云松", "云松跟星夜走哪边？"),
        ):
            key = "label-" + str(len(proofs))
            message = {**base(service, "ask-" + key), "text": question, "retain_shared_life": True}
            reply = http(server, "messages", "POST", message, headers)[1]["data"]["result"]
            assert reply["judgment"] == "ASK", reply
            link = note(service, key, f"剧目·{show}\n场记：{name}\n后台", recall_exchange_id=reply["recall_exchange_id"])
            status, receipt, _ = http(server, "memories/notes", "POST", link, headers)
            assert status == 200, receipt
            original = receipt["data"]["result"]
            assert original["recall_feedback"] == "SAVED_NOT_QUALIFIED" and get(key) == original
            proofs.append((key, link, original))

        assert request(home, {"operation": "control", "command": "resume"})["ok"]
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and get("label-0")["recall_feedback"] == "SAVED_NOT_QUALIFIED":
            time.sleep(.25)
        assert request(home, {"operation": "control", "command": "pause"})["ok"]
        for (key, link, original), stage in zip(proofs, ("PRACTICE", "PRACTICE", "EVALUATION", "TRANSFER"), strict=True):
            assert get(key) == dict(original, recall_feedback="QUALIFIED_" + stage)
            assert http(server, "memories/notes", "POST", link, headers)[1]["data"]["result"] == original
        service.auth.roles = (Role.READER,)
        headers = login(server, service)
        assert get("label-3") == proofs[3][2]
        service.auth.roles = tuple(Role)
        headers = login(server, service)
        for key, body in (("south", "场记：山川\n司机：飞鸟\n南门"), ("north", "场记：飞鸟\n司机：山川\n北门")):
            payload = note(service, key, "剧目·银河\n" + body)
            target = http(server, "memories/notes", "POST", payload, headers)[1]["data"]["result"]["memory_id"]
        query = {**base(service, "new"), "text": "山川跟银河走哪边？", "retain_shared_life": True}
        hit = http(server, "messages", "POST", query, headers)[1]["data"]["result"]
        assert hit.get("recall_basis") == "LEARNED_METHOD" and "南门" in hit["text"]
        from nana_core.life.live_api.ledger import OperationLedger
        with monkeypatch.context() as cold:
            cold.setattr(service, "ledger", OperationLedger(service.ledger.document.path))
            cold.setattr(service, "receipt_privacy", {})
            cold.setattr(service, "receipt_scopes", {})
            assert get("label-0") == {"recall_feedback": "QUALIFIED_PRACTICE",
                                      "recall_reuse": "RETAINED_SPACE_REPLY"}
            service.auth.roles = (Role.READER, Role.MANAGER)
            headers = login(server, service)
            assert get("label-0") == {"recall_feedback": "QUALIFIED_PRACTICE"}
            service.auth.roles = tuple(Role)
            headers = login(server, service)
            handle = get("new")
            assert handle == {"exchange_record_id":hit["exchange_record_id"],
                              "recall_basis":"LEARNED_METHOD",
                              "recall_review":"LINK_DIFFERENT_EXISTING_NOTE"}
        redirect = {**base(service, "redirect"), "existing_note_id": target, "privacy_class": "PROJECT",
                    "consent": True, "recall_exchange_id": handle["exchange_record_id"]}
        original = http(server, "memories/notes", "POST", redirect, headers)[1]["data"]["result"]
        assert original["note_unchanged"] and original["recall_feedback"] == "SAVED_NOT_QUALIFIED"
        assert get("redirect") == dict(original, recall_feedback="LEARNED_PREDICTION_CORRECTED")
        assert http(server, "memories/notes", "POST", redirect, headers)[1]["data"]["result"] == original
        repeat = http(server, "messages", "POST", {**query, **base(service, "fixed")}, headers)[1]["data"]["result"]
        assert repeat["recall_basis"] == "CONFIRMED_LINK" and "北门" in repeat["text"]
        assert "南门" not in str(calls[-1])
        with monkeypatch.context() as cold:
            ledger = OperationLedger(service.ledger.document.path)
            cold.setattr(service, "ledger", ledger)
            cold.setattr(service, "receipt_privacy", {})
            cold.setattr(service, "receipt_scopes", {})
            before = ledger.document.read()
            assert get("redirect") == {"recall_feedback": "LEARNED_PREDICTION_CORRECTED"}
            assert get("label-3") == {"recall_feedback": "QUALIFIED_TRANSFER"}
            assert get("north") == get("new") == {}
            assert get("fixed") == {"recall_basis": "CONFIRMED_LINK"}
            assert http(server, "memories/notes", "POST", redirect, headers)[1]["data"]["result"] == {}
            service.auth.roles = (Role.READER,)
            headers = login(server, service)
            assert get("redirect") == get("fixed") == {}
            service.auth.roles = tuple(Role)
            headers = login(server, service)
            assert not ledger.volatile and before == ledger.document.read()
            assert request(home, {"operation": "control", "command": "resume"})["ok"]
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and get("redirect").get("recall_feedback") != "CORRECTED_METHOD_SUSPENDED":
                time.sleep(.2)
            assert request(home, {"operation": "control", "command": "pause"})["ok"]
            assert get("redirect") == {"recall_feedback": "CORRECTED_METHOD_SUSPENDED"}
            assert get("label-3") == {"recall_feedback": "SAVED_NOT_QUALIFIED"}
            assert not ledger.volatile and before == ledger.document.read()
            assert request(home, {"operation": "forget", "memory_id": proofs[0][2]["memory_id"]})["ok"]
            assert get("label-0") == {}
            assert request(home, {"operation": "forget", "memory_id": target})["ok"]
            assert get("fixed") == {}
        assert get("label-3") == {"state": "BODY_WITHHELD_SOURCE_CHANGED"}
        assert get("redirect") == {"state": "BODY_WITHHELD_SOURCE_CHANGED"}
        assert len(calls) == 12
