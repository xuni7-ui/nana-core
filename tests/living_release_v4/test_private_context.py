"""Actual original Core + HTTP: explicit device privacy, never implicit authority."""
import pytest
from nana_core.life.config import load_config, update_config
from nana_core.life.live_api.auth import Principal
from nana_core.life.live_api.contracts import ApiError, Role
from tests.first_life_android_v2.test_http_integration import running as running, http, login, base


def private_host(service, *, retention=True):
    service.supervisor.stop()
    cfg=load_config(service.supervisor.home)
    bindings=tuple(b.model_copy(update={'permitted_privacy':('PUBLIC','PROJECT','PERSONAL'),
        'allow_personal_retention':retention,'personal_retention_consent_ref':'TEST_ONLY_NOT_SECRET_SYNTHETIC_CONSENT' if retention else None})
        if b.binding_id==service.binding.surface_binding_id else b for b in cfg.surface_bindings)
    update_config(service.supervisor.home,cfg.model_copy(update={'revision':cfg.revision+1,'surface_bindings':bindings}),expected_revision=cfg.revision)
    service.binding=service.binding.model_copy(update={'privacy':('PUBLIC','PROJECT','PERSONAL')})
    service.supervisor.binding=service.binding
    service.supervisor.start()


def paired(server,service,headers,roles):
    offered=http(server,'devices/offers','POST',{'device_name':'TEST_ONLY_NOT_SECRET_phone','roles':roles},headers)
    assert offered[0]==200,offered
    result=http(server,'device/pairing','POST',{'code':offered[1]['data']['pairing_code'],
        'subject_id':service.binding.subject_id,'device_name':'TEST_ONLY_NOT_SECRET_phone'})[1]
    session=http(server,'session/native','POST',{k:result[k] for k in ('device_id','refresh_token','subject_id')})
    assert session[0]==200,session
    return {'Authorization':'Bearer '+session[1]['access_token']}


def test_personal_actual_core_retention_restart_scoped_read_withdrawal_and_cached_receipt(running):  # noqa: F811
    server,service=running
    headers=login(server,service)
    ordinary=paired(server,service,headers,['READER','CONVERSATION','MANAGER'])
    private_host(service)
    # Host widening cannot widen an already-paired device.
    assert http(server,'bootstrap',headers=ordinary)[1]['privacy_scope']==['PUBLIC','PROJECT']
    assert http(server,'bootstrap',headers=headers)[1]['privacy_scope']==['PUBLIC','PROJECT','PERSONAL']
    msg={**base(service,'personal-one'),'text':'先不聊这个话题','privacy_class':'PERSONAL',
        'retain_shared_life':True,'require_model':True}
    assert http(server,'messages','POST',msg,ordinary)[0]==403
    status,result,_=http(server,'messages','POST',msg,headers)
    assert status==200 and result['data']['state']=='VERIFIED',result
    source=result['data']['result']['message_memory_id']
    private_history=http(server,'conversation/history',headers=headers)[1]
    assert len(private_history['data']['items'])==1
    assert http(server,'conversation/history',headers=ordinary)[1]['data']['items']==[]
    memories=http(server,'views/memories',headers=headers)[1]['data']['memories']
    assert any(m['memory_id']==source and m['privacy_class']=='PERSONAL' for m in memories)
    assert not any(m['memory_id']==source for m in http(server,'views/memories',headers=ordinary)[1]['data']['memories'])
    denied=http(server,'privacy/withdrawal','POST',{**base(service,'private-withdraw-denied'),'operation':'WITHDRAW','target_id':source},ordinary)
    assert denied[0]==403
    service.supervisor.restart()
    assert len(http(server,'conversation/history',headers=headers)[1]['data']['items'])==1
    # A new session under a narrower host role cannot recover cached private text.
    service.auth.roles=tuple(r for r in service.auth.roles if r!=Role.PRIVATE_CONTEXT)
    ordinary_host=login(server,service)
    cached=http(server,'receipts/personal-one',headers=ordinary_host)[1]['data']
    assert cached['result']=={'state':'BODY_WITHHELD_SOURCE_CHANGED'}
    assert http(server,'conversation/history',headers=ordinary_host)[1]['data']['items']==[]
    # Explicit authorization restored for synthetic withdrawal only.
    service.auth.roles=tuple(Role)
    headers=login(server,service)
    forgotten=http(server,'privacy/withdrawal','POST',{**base(service,'personal-withdraw'),'operation':'WITHDRAW','target_id':source},headers)[1]
    assert forgotten['data']['state']=='VERIFIED',forgotten
    assert http(server,'conversation/history',headers=headers)[1]['data']['items']==[]


def test_personal_still_requires_surface_retention_and_provider_privacy(running):  # noqa: F811
    server,service=running
    headers=login(server,service)
    msg={**base(service,'default-denied'),'text':'PROJECT synthetic','privacy_class':'PERSONAL'}
    assert http(server,'messages','POST',msg,headers)[0]==403
    private_host(service,retention=False)
    msg={**base(service,'no-retention'),'text':'先不聊这个话题','privacy_class':'PERSONAL','retain_shared_life':True}
    result=http(server,'messages','POST',msg,headers)[1]['data']
    assert result['state']=='REJECTED' and not result['dispatch_happened']
    assert result['error']=='SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED'
    model={**base(service,'no-live-private'),'text':'synthetic current state','privacy_class':'PERSONAL','require_model':True}
    result=http(server,'messages','POST',model,headers)[1]['data']
    assert result['state']=='REJECTED' and not result['dispatch_happened']
    assert result['error']!='READY_LOCAL_GATES'
    assert http(server,'messages','POST',{**base(service,'secret-no'),'text':'synthetic','privacy_class':'SECRET'},headers)[0]==400
    principal=Principal('ordinary',(Role.READER,Role.CONVERSATION,Role.HOST_ADMIN),'WEB',None,service.auth.generation)
    from nana_core.life.live_api.contracts import PairOffer
    with pytest.raises(ApiError,match='ROLE_ESCALATION_DENIED'):
        service.auth.offer(principal,PairOffer(device_name='test',roles=(Role.PRIVATE_CONTEXT,)))
    assert 'PERSONAL' not in service.envelope({})['privacy_scope']


def test_private_binding_rejects_old_release_before_healthy_owner_stops(tmp_path):
    from tests.first_life_android_v2.test_supervisor import owned,cleanup
    from tests.living_release_v4.test_supervisor_secret_binding_contract import target_release
    from nana_core.life.live_api.supervisor import Supervisor
    home,binding,current=owned(tmp_path)
    binding=binding.model_copy(update={'privacy':('PUBLIC','PROJECT','PERSONAL')})
    supervisor=Supervisor(home,tmp_path/'host',binding,[current],active_release=current.release_id)
    try:
        supervisor.start();pid=supervisor.child.pid
        target=target_release(tmp_path,contract=2);supervisor.releases[target.release_id]=target
        with pytest.raises(ApiError,match='INCOMPATIBLE_PRIVATE_CONTEXT_CONTRACT'):
            supervisor.change_release(target.release_id,rollback=True)
        assert supervisor.child.pid==pid and supervisor.child.poll() is None
    finally:cleanup(supervisor)


def test_space_summary_only_uses_live_retention_and_can_be_withdrawn_after_restart(running):
    server, service = running
    headers = login(server, service)
    private_host(service, retention=False)

    def policy():
        return http(server, 'bootstrap', headers=headers)[1]['data']['provider']['conversation_retention']

    assert 'PERSONAL' not in policy()['explicit_shared_topic_summary']
    message = dict(text='先不聊这个话题', privacy_class='PERSONAL', approved_summary='周末一起看海。',
                   summary_authorization='EXPLICIT_PERSONAL_SUMMARY')
    denied = http(server, 'messages', 'POST', {**base(service, 'deny-summary'), **message}, headers)[1]['data']
    assert denied['error'] == 'SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED' and not denied['dispatch_happened']
    private_host(service)
    assert 'PERSONAL' in policy()['explicit_shared_topic_summary']
    request = {**base(service, 'summary-only'), **message}
    assert http(server, 'messages', 'POST', {**request, 'summary_authorization': None}, headers)[0] == 400
    receipt = http(server, 'messages', 'POST', request, headers)[1]['data']
    assert receipt['state'] == 'VERIFIED', receipt
    result = receipt['result']
    mid, = result['summary_memory_ids']
    assert not result['raw_body_persisted'] and not result['external_delivery']
    assert http(server, 'messages', 'POST', request, headers)[1]['data']['result']['summary_memory_ids'] == [mid]
    service.supervisor.restart()
    assert not http(server, 'conversation/history', headers=headers)[1]['data']['items']
    assert any(m['memory_id'] == mid for m in http(server, 'views/memories', headers=headers)[1]['data']['memories'])
    revision = dict(**message, summary_correction_of=mid)
    revision['approved_summary'] = '改到周一去山里。'
    request = {**base(service, 'summary-correction'), **revision}
    corrected = http(server, 'messages', 'POST', request, headers)[1]['data']
    assert corrected['state'] == 'VERIFIED', corrected
    assert corrected['result']['summary_correction_of'] == mid
    replacement, = corrected['result']['summary_memory_ids']
    assert replacement != mid and not corrected['result']['raw_body_persisted']
    withdrawn = http(server, 'privacy/withdrawal', 'POST',
                     {**base(service, 'forget-summary'), 'operation': 'WITHDRAW', 'target_id': replacement}, headers)[1]
    assert withdrawn['data']['state'] == 'VERIFIED', withdrawn
    assert http(server, 'receipts/summary-only', headers=headers)[1]['data']['result'] == {'state': 'BODY_WITHHELD_SOURCE_CHANGED'}


def test_project_summary_cold_receipt_is_bound_to_original_operation(running, monkeypatch):
    from nana_core.life.live_api.ledger import OperationLedger

    server, service = running
    headers = login(server, service)

    def send(key, **extra):
        body = {**base(service, key), 'text':'先不聊这个话题', 'privacy_class':'PROJECT',
                'approved_summary':'周末约在南门。', 'summary_authorization':'EXPLICIT_PROJECT_SUMMARY', **extra}
        response = http(server, 'messages', 'POST', body, headers)[1]['data']
        assert response['state'] == 'VERIFIED', response
        return response['result']

    def cold():
        service.supervisor.restart()
        ledger = OperationLedger(service.ledger.document.path)
        monkeypatch.setattr(service, 'ledger', ledger)
        monkeypatch.setattr(service, 'receipt_privacy', {})
        monkeypatch.setattr(service, 'receipt_scopes', {})

    def receipt(key):
        return http(server, 'receipts/' + key, headers=headers)[1]['data']['result']

    result = send('summary-project')
    assert not result['raw_body_persisted']
    original, = result['summary_memory_ids']
    send('summary-duplicate', client_request_id='summary-project')
    cold()
    assert receipt('summary-project') == {'summary_memory_ids':[original]}
    assert receipt('summary-duplicate') == {}
    assert not service.ledger.volatile
    revised, = send('summary-revised', summary_correction_of=original,
                    approved_summary='改到北门。', retain_shared_life=True)['summary_memory_ids']
    cold()
    assert receipt('summary-project') == {}
    assert receipt('summary-revised') == {'summary_memory_ids':[revised]}
    withdrawn = http(server, 'privacy/withdrawal', 'POST',
                     {**base(service, 'forget-revised'), 'operation':'WITHDRAW', 'target_id':revised}, headers)[1]
    assert withdrawn['data']['state'] == 'VERIFIED', withdrawn
    cold()
    assert receipt('summary-revised') == {} and receipt('summary-project') == {}


def test_lost_message_ack_exposes_only_its_live_project_summary(running, monkeypatch):
    from nana_core.life.live_api import bridge
    from nana_core.life.live_api.ledger import OperationLedger

    server, service = running
    headers = login(server, service)
    request = dict(text='先不聊这个话题', privacy_class='PROJECT',
                   approved_summary='周末约在南门。', summary_authorization='EXPLICIT_PROJECT_SUMMARY')
    first = http(server, 'messages', 'POST', {**base(service, 'first'), **request}, headers)[1]['data']
    old, = first['result']['summary_memory_ids']
    original, stored = bridge.core_request, []

    def disconnect(home, command, **kwargs):
        result = original(home, command, **kwargs)
        if command.get('operation') == 'surface':
            stored.append(result['result'].get('summary_memory_ids', []))
            raise TimeoutError('lost response after Core commit')
        return result

    monkeypatch.setattr(bridge, 'core_request', disconnect)
    body = {**base(service, 'lost'), **request, 'summary_correction_of':old,
            'approved_summary':'改到北门。', 'retain_shared_life':True}
    for _ in range(2):
        response = http(server, 'messages', 'POST', body, headers)[1]['data']
        assert response['state'] == 'UNKNOWN' and not response['result']
    [mid], = stored
    duplicate = {**body, **base(service, 'another-key'), 'client_request_id':'lost'}
    assert http(server, 'messages', 'POST', duplicate, headers)[1]['data']['state'] == 'UNKNOWN'
    service.supervisor.restart()
    service.ledger = OperationLedger(service.ledger.document.path)

    def lookup(key):
        result = http(server, 'receipts/' + key, headers=headers)[1]['data']
        assert result['state'] == 'UNKNOWN' and result['no_retry']
        return result['result']

    assert not lookup('another-key')
    assert lookup('lost') == {'summary_memory_ids':[mid]}
    removed = http(server, 'privacy/withdrawal', 'POST',
                   {**base(service, 'remove'), 'operation':'WITHDRAW', 'target_id':mid}, headers)[1]
    assert removed['data']['state'] == 'VERIFIED'
    assert not lookup('lost') and not service.ledger.volatile.get('lost')
    assert len(stored) == 2


def test_verified_withdrawal_hides_result_if_privacy_read_fails_after_commit(running, monkeypatch):
    from nana_core.life.live_api import bridge

    server, service = running
    headers = login(server, service)
    message = {**base(service, 'summary'), 'text':'只留摘要', 'privacy_class':'PROJECT',
               'approved_summary':'相约剧院。', 'summary_authorization':'EXPLICIT_PROJECT_SUMMARY'}
    mid, = http(server, 'messages', 'POST', message, headers)[1]['data']['result']['summary_memory_ids']
    original, attempts = bridge.core_request, []

    def unavailable():
        raise ApiError('PLATFORM_SOURCE_FENCE_UNAVAILABLE', 503)

    def forget(home, command, **kwargs):
        result = original(home, command, **kwargs)
        if command.get('operation') == 'forget':
            attempts.append(result['ok'])
            monkeypatch.setattr(service, '_privacy_watermark', unavailable)
        return result

    monkeypatch.setattr(bridge, 'core_request', forget)
    body = {**base(service, 'erase'), 'operation':'WITHDRAW', 'target_id':mid}
    for _ in range(2):
        status, result, _ = http(server, 'privacy/withdrawal', 'POST', body, headers)
        assert status == 200, result
        assert result['data']['state'] == 'VERIFIED'
        assert result['data']['result'] == {'state':'BODY_WITHHELD_SOURCE_CHANGED'}
        assert 'erase' not in service.ledger.volatile
    assert attempts == [True]


def test_withdrawal_distinguishes_a_locked_backup_from_current_erasure(running):
    import fcntl
    import sqlite3
    from contextlib import closing
    from nana_core.life.control import request

    server, service = running
    headers = login(server, service)
    home = service.supervisor.home
    message = {**base(service, 'project'), 'text':'只留摘要', 'privacy_class':'PROJECT',
               'approved_summary':'改在北门见。', 'summary_authorization':'EXPLICIT_PROJECT_SUMMARY'}
    mid, = http(server, 'messages', 'POST', message, headers)[1]['data']['result']['summary_memory_ids']
    assert request(home, {'operation':'backup', 'name':'offline'})['ok']
    body = {**base(service, 'withdraw'), 'operation':'WITHDRAW', 'target_id':mid}
    with (home / 'backups/offline.db.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = http(server, 'privacy/withdrawal', 'POST', body, headers)[1]['data']
        assert result['state'] == 'VERIFIED'
        assert result['result']['core_result'] == {'forgotten':mid, 'backup_purge':'PENDING_BACKUP_PURGE'}
        assert 'offline' not in str(result)
        assert http(server, 'receipts/project', headers=headers)[1]['data']['result'] == {
            'state':'BODY_WITHHELD_SOURCE_CHANGED'}
        assert 'offline' not in str(service.ledger.document.read())
    service.supervisor.restart()
    with closing(sqlite3.connect((home / 'backups/offline.db').as_uri() + '?mode=ro', uri=True)) as db:
        assert db.execute("SELECT lifecycle FROM memories WHERE memory_id=?", (mid,)).fetchone() == ('DELETED',)
    assert not http(server, 'receipts/project', headers=headers)[1]['data']['result'].get('summary_memory_ids')


def test_unknown_withdrawal_distinguishes_observed_erasure_without_replay(running, monkeypatch):
    from nana_core.life.live_api import bridge
    from nana_core.life.live_api.ledger import OperationLedger

    server, service = running
    headers = login(server, service)
    message = {**base(service, 'project'), 'text':'留摘要', 'privacy_class':'PROJECT',
               'approved_summary':'约在南门。', 'summary_authorization':'EXPLICIT_PROJECT_SUMMARY'}
    mid, = http(server, 'messages', 'POST', message, headers)[1]['data']['result']['summary_memory_ids']
    original, attempts = bridge.core_request, []

    def disconnect(home, command, **kwargs):
        if command.get('operation') != 'forget':
            return original(home, command, **kwargs)
        attempts.append(command["memory_id"])
        if len(attempts) == 2:
            return {'ok':True, 'result':{'forgotten':'unrelated'}}
        if len(attempts) == 3:
            assert original(home, command, **kwargs)['ok']
        raise TimeoutError()

    monkeypatch.setattr(bridge, 'core_request', disconnect)
    unknown = 'UNKNOWN_NEEDS_RECONCILIATION'
    observed = 'WITHDRAWAL_OBSERVED_ACK_UNKNOWN'
    for key, expected in (('no-confirmation', unknown), ('wrong-target', unknown),
                          ('lost-confirmation', observed), ('already-deleted', unknown)):
        body = {**base(service, key), 'operation':'WITHDRAW', 'target_id':mid}
        for _ in range(2):
            result = http(server, 'privacy/withdrawal', 'POST', body, headers)[1]['data']
            assert result['state'] == 'UNKNOWN' and result['no_retry'] and not result['result']
            assert result['error'] == expected
    service.ledger = OperationLedger(service.ledger.document.path)
    assert attempts == [mid] * 4
    assert mid not in str(service.ledger.document.read())
    owner = service.ledger.entry('lost-confirmation')['principal']
    reader = Principal(owner, (Role.READER,), 'WEB', None, service.auth.generation)
    for selection in (None, 'other-message'):
        projected = service.receipt(reader, 'lost-confirmation', client_message_id=selection)
        assert projected['data']['error'] == unknown
    for key, expected in (('no-confirmation', unknown), ('lost-confirmation', observed)):
        receipt = http(server, 'receipts/' + key, headers=headers)[1]['data']
        assert receipt['error'] == expected and receipt['state'] == 'UNKNOWN'
        assert mid not in str(receipt) and '南门' not in str(receipt)


def test_space_stale_project_binding_stops_summary_and_raw_retention(running):
    server, service = running
    headers = login(server, service)
    reader = paired(server, service, headers, ['READER', 'CONVERSATION'])

    def policy(auth):
        return http(server, 'bootstrap', headers=auth)[1]['data']['provider']['conversation_retention']

    assert policy(headers)['recoverable_summary_ids'] == ['PROJECT']
    assert not policy(reader)['recoverable_summary_ids']
    cfg = load_config(service.supervisor.home)
    bindings = tuple(b.model_copy(update={'permitted_privacy':('PUBLIC',)})
                     if b.binding_id == service.binding.surface_binding_id else b for b in cfg.surface_bindings)
    update_config(service.supervisor.home, cfg.model_copy(update={'revision':cfg.revision+1, 'surface_bindings':bindings}),
                  expected_revision=cfg.revision)
    stale = policy(headers)
    assert 'PROJECT' not in stale['explicit_raw'] and not stale['explicit_shared_topic_summary'], stale
    assert stale['binding_state'] == 'OWNER_RESTART_REQUIRED' and not stale['recoverable_summary_ids']
    message = dict(text='先不聊这个话题', privacy_class='PROJECT')
    for key, flags in (('raw', dict(retain_shared_life=True)),
                       ('summary', dict(approved_summary='合成摘要', summary_authorization='EXPLICIT_PROJECT_SUMMARY'))):
        result = http(server, 'messages', 'POST', {**base(service, 'stale-'+key), **message, **flags}, headers)[1]['data']
        assert result['error'] == 'SURFACE_PRIVACY_NOT_BOUND' and not result['dispatch_happened'], result
    note = http(server, 'memories/notes', 'POST', {**base(service, 'stale-note'), **message,
                                                  'consent':True}, headers)[1]['data']
    assert note['error'] == 'SURFACE_PRIVACY_NOT_BOUND' and not note['dispatch_happened']
    from nana_core.life.control import request
    direct = request(service.supervisor.home, {'operation':'surface', 'observation':{
        **message, 'binding_id':service.binding.surface_binding_id, 'event_id':'direct', 'retain_shared_life':True}})
    assert direct == {'ok':False, 'code':'SURFACE_BINDING_NOT_CURRENT'}
    service.supervisor.restart()
    assert policy(headers)['binding_state'] == 'CURRENT'
    assert policy(reader)['explicit_raw'] == ['PUBLIC'] and not policy(reader)['recoverable_summary_ids']
