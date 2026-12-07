import json,os,signal,subprocess,sys,time
from pathlib import Path
import pytest
from nana_core.continuity.hands.host import OwnedApplication
from nana_core.continuity.hands.contracts import ApplicationTask
from nana_core.life.application import LifeApplication
from tools.nana_controlled_hands.qualification import snapshot
from .conftest import initialize,until,REPO

@pytest.mark.parametrize('mode',['BEFORE_PREPARE','BEFORE_EFFECT','AFTER_EFFECT','DURING_VERIFY','DURING_LEARNING','DURING_SKILL_TEST'])
def test_actual_process_sigkill_preserves_identity_effects_and_original_cursor(tmp_path,mode):
    # This oracle tests baseline -> learned transfer. Concurrently preplanning
    # both forms legitimately needs one more quality-repair write (covered below).
    # Control only fixture input cadence; keep all original effect/count/time bars.
    interval=1_000_000 if mode in {'DURING_LEARNING','DURING_SKILL_TEST'} else None
    tasks=None if mode in {'DURING_LEARNING','DURING_SKILL_TEST'} else (ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='safe content'),)
    with OwnedApplication(tmp_path/'target',tasks=tasks) as host:
        home=tmp_path/'life';initialize(home,host.profile)
        with LifeApplication(home,bootstrap_grant=True) as app:identity=app.runtime.identity_id
        marker=tmp_path/'cut';log=tmp_path/'worker.log'
        with log.open('w') as stream:
            p=subprocess.Popen([sys.executable,'-m','tools.nana_controlled_hands.crash_worker','--home',str(home),'--mode',mode,'--marker',str(marker),*(['--opportunity-interval-us',str(interval)] if interval else [])],cwd=REPO,stdout=stream,stderr=stream)
            try:
                start=time.monotonic()
                while not marker.exists():
                    assert p.poll() is None,log.read_text()
                    assert time.monotonic()-start<40,'cut not reached'
                    time.sleep(.02)
                before=snapshot(home);external=json.loads((Path(host.target.workspace)/'application-state.json').read_text())
                os.kill(p.pid,signal.SIGKILL);p.wait(timeout=4);assert p.returncode==-signal.SIGKILL
            finally:
                if p.poll() is None:p.kill();p.wait(timeout=4)
        with LifeApplication(home) as app:
            if interval:app.work.interval=interval
            r=app.runtime;assert r.identity_id==identity and len(r.store.all('grants'))==1
            if mode=='BEFORE_EFFECT':
                for _ in range(15):app.tick();time.sleep(.025)
                effects=json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']
                assert not effects and not external['effects']
                assert r.store.one('actions',marker.read_text())['state']=='UNKNOWN'
            elif mode in {'AFTER_EFFECT','DURING_VERIFY','BEFORE_PREPARE'}:
                until(app,lambda:bool(r.store.db.execute("SELECT 1 FROM goals WHERE state='COMPLETED'").fetchone()))
                effects=json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']
                assert len(effects)==1
                assert r.store.one('actions',marker.read_text())['state']=='SUCCEEDED'
                assert len(r.store.all('actions'))==len(before['actions'])
            else:
                until(app,lambda:len(r.store.all('goals'))==8 and all(g['state'] in {'COMPLETED','FAILED'} for g in r.store.all('goals')),seconds=40)
                after=json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']
                assert set(external['effects'])<=set(after) and len(after)==10
            assert len({a['idempotency_key'] for a in r.store.all('actions')})==len(r.store.all('actions'))
            assert not list(r.store.db.execute('PRAGMA foreign_key_check'))


def test_learned_form_preparation_repairs_failed_local_submission(tmp_path):
    from nana_core.clock import Clock
    from nana_core.continuity.records import RecordService
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import SECOND

    task = ApplicationTask(task_id='search-filter', kind='FORM', fields=('sort', 'query'),
                           wanted={'query': 'independent filter'}, context='local search')
    with OwnedApplication(tmp_path / 'target', tasks=(task,)) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        clock = VirtualClock(Clock().utc_now_us() + SECOND)
        with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
            runtime = app.runtime

            def goal():
                return app.work.goal_for(task.task_id)

            def tick_until(predicate):
                for _ in range(64):
                    if predicate():
                        return
                    clock.advance(SECOND)
                    app.tick()
                assert predicate(), goal()

            tick_until(lambda: (goal() or {}).get('state') == 'FAILED')
            failed = goal()
            failure, = runtime.store.all('experiences')
            assert failure['outcome'] == 'FAILURE'
            assert app.work.port.peek(task.task_id)['state']['values'] == {
                'sort': 'independent filter', 'query': '',
            }
            effects_path = Path(host.target.workspace) / 'application-state.json'
            before, = json.loads(effects_path.read_text())['effects'].values()

            learning = runtime.work.open_learning
            tick_until(lambda: learning.strategy('owned-form', 'project-work'))
            lesson, method = learning.strategy('owned-form', 'project-work')
            assert method == 'HANDS_NAMED' and goal() == failed
            tick_until(lambda: goal()['state'] == 'COMPLETED')

            completed = goal()
            assert completed['goal_id'] == failed['goal_id']
            plan_id = json.loads(completed['body_json'])['plan_record_id']
            plan = RecordService(runtime.store).read(plan_id)['payload']
            prepare, = (op for op in plan['steps'] if op['operator_id'] == 'prepare')
            assert prepare['args']['method'] == 'HANDS_NAMED' and plan['strategy_ids'] == [lesson]
            state = app.work.port.peek(task.task_id)['state']
            assert state['submitted'] and state['values'] == {'sort': '', 'query': 'independent filter'}
            effects = sorted(json.loads(effects_path.read_text())['effects'].values(), key=lambda x: x['revision'])
            first, repaired = effects
            assert first == before and repaired['action_id'] != before['action_id']
            action = runtime.store.one('actions', repaired['action_id'])
            assert (action['goal_id'], action['state']) == (failed['goal_id'], 'SUCCEEDED')
            assert runtime.store.one('experiences', failure['experience_id'])['outcome'] == 'FAILURE'
            for _ in range(6):
                clock.advance(SECOND)
                app.tick()
            assert len(json.loads(effects_path.read_text())['effects']) == 2
            assert not runtime.store.all('cognitive_requests')


def test_concurrent_prelearning_forms_have_distinct_authorized_repairs(tmp_path):
    tasks=(ApplicationTask(task_id='form-baseline',kind='FORM',fields=('wrong','color'),wanted={'color':'blue'}),
           ApplicationTask(task_id='form-transfer',kind='FORM',fields=('wrong','query'),wanted={'query':'wind'}))
    with OwnedApplication(tmp_path/'target',tasks=tasks) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            app.work.interval=50_000
            r=app.runtime
            until(app,lambda:len(r.store.all('goals'))==2 and all(g['state']=='COMPLETED' for g in r.store.all('goals')))
            effects=json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']
            # Both legitimate schedules are supported: a transfer may prepare
            # before learning (one failed write + repair) or after it (one write).
            # Independently replay actual commands; no duplicate successful
            # write can be excused merely by a fresh Action/idempotency key.
            for task in tasks:
                records=sorted((e for e in effects.values() if e['task_id']==task.task_id),key=lambda e:e['revision'])
                assert 1<=len(records)<=2 and [e['revision'] for e in records]==list(range(2,2+len(records)))
                values=dict.fromkeys(task.fields,'');submitted=False
                for index,effect in enumerate(records):
                    action=r.store.one('actions',effect['action_id'])
                    assert action['state']=='SUCCEEDED' and action['idempotency_key']==effect['idempotency_key']
                    for command in effect['commands']:
                        if command['op']=='SET_FIELD':
                            assert command['field'] in values
                            values[command['field']]=command['value']
                        else:
                            assert command['op']=='SUBMIT';submitted=True
                    matches=submitted and values=={key:task.wanted.get(key,'') for key in task.fields}
                    assert matches==(index==len(records)-1)
                observed=app.work.port.peek(task.task_id)['state']
                assert observed['submitted'] and observed['values']==values
            assert len({e['action_id'] for e in effects.values()})==len(effects)
            for _ in range(10):app.tick();time.sleep(.02)
            assert json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']==effects
            assert len({a['idempotency_key'] for a in r.store.all('actions')})==len(r.store.all('actions'))
            assert not list(r.store.db.execute('PRAGMA foreign_key_check'))


def test_real_file_ipc_disagreement_remains_unknown_without_retry(tmp_path):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='safe content')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            original=app.work.port.execute;calls=[]
            def changed(inv):
                reply=original(inv)
                if inv.capability=='world.publish':
                    calls.append(inv.action_id)
                    (Path(host.target.workspace)/'doc.txt').write_text('Concurrent approved test actor changed actual file')
                return reply
            app.work.port.execute=changed
            until(app,lambda:bool(calls))
            for _ in range(8):app.tick();time.sleep(.03)
            assert len(calls)==1 and app.runtime.store.one('actions',calls[0])['state']=='UNKNOWN'
            identity=app.runtime.identity_id
        with LifeApplication(home) as app:
            for _ in range(8):app.tick();time.sleep(.03)
            assert app.runtime.identity_id==identity and app.runtime.store.one('actions',calls[0])['state']=='UNKNOWN'
            assert len(json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects'])==1
