import json,signal,subprocess,sys,time
import pytest
from tests.open_autonomy.helpers import fresh,configure,advance
from tests.open_autonomy.test_learning import number_learning
from tools.nana_precision.recovery_worker import described
from tests.open_autonomy.helpers import capture,cue,send
from nana_core.contracts import CoreError


@pytest.mark.parametrize('cut',('BEFORE_PLAN_COMMIT','AFTER_PLAN_COMMIT'))
def test_actual_sigkill_checkpoint_commit_replays_without_duplicate_prefix(tmp_path,cut):
    with (tmp_path/'worker.txt').open('w') as log:
        process=subprocess.Popen([sys.executable,'-m','tools.nana_precision.recovery_worker',str(tmp_path),cut],stdout=log,stderr=log)
        try:
            deadline=time.monotonic()+20
            while not (tmp_path/'cut.json').exists():
                assert process.poll() is None,(tmp_path/'worker.txt').read_text()
                assert time.monotonic()<deadline,'exact cut absent'
                time.sleep(.025)
            process.kill();process.wait(4);assert process.returncode==-signal.SIGKILL
        finally:
            if process.poll() is None:process.kill();process.wait(4)
    snapshot=json.loads((tmp_path/'cut.json').read_text());obj=described()
    with fresh(tmp_path/'state'/'self.db') as r:
        port=configure(r,tmp_path/'world'/'effect.fixture.json',(obj,),grant=False)
        r.work.configure_open_learning((number_learning(),))
        assert r.identity_id==snapshot['identity_id']
        advance(r,20)
        assert r.store.one('goals',snapshot['goal_id'])['state']=='COMPLETED'
        prefix=[a for a in r.store.all('actions') if a['resource']=='synthetic://output/precision.prefix']
        assert len(prefix)==1 and prefix[0]['state']=='SUCCEEDED'
        # Three prefix steps + failed read/compute (no bad write) + three repair
        # steps. The independently rejected compute must never publish.
        assert len(r.store.all('actions'))==8
        assert len(port._load()['effects'])==8
        assert r.store.db.execute("SELECT count(*) FROM events WHERE kind='open.goal_replanned'").fetchone()[0]==1
        assert not r.store.db.execute('PRAGMA foreign_key_check').fetchall()


def test_changed_checkpoint_is_not_reused_and_old_success_is_not_rewritten(tmp_path):
    obj=described()
    with fresh(tmp_path/'state'/'self.db') as r:
        port=configure(r,tmp_path/'world'/'changed.fixture.json',(obj,))
        for op in obj.operators:
            if op.capability=='world.observe':port.seed_observation(op.resource,[1.2,2.3])
        send(r,'initial',(cue(r,obj),));r.step();advance(r,8)
        goal=r.store.all('goals')[0];assert goal['state']=='FAILED'
        prefix=next(a for a in r.store.all('actions') if a['resource']=='synthetic://output/precision.prefix')
        body=port._load();body['resources'][prefix['resource']]={'data':'externally changed'};port._save(body)
        cause=capture(r,'change','A current independent source reports changed environment.')
        before=len(r.store.all('actions'))
        with pytest.raises(CoreError,match='CHECKPOINT_CURRENT_EFFECT_UNCERTAIN'):
            r.work.agency.revise(goal['goal_id'],expected_version=goal['version'],cause_memory_id=cause,authority=r.authority)
        assert r.store.one('actions',prefix['action_id'])['state']=='SUCCEEDED'
        assert len(r.store.all('actions'))==before
        with pytest.raises(CoreError,match='UNAUTHENTICATED_OPERATOR'):
            r.work.agency.realization.kernel.reobserve(prefix['action_id'],object())
        # Actual original C review must park the uncertain checkpoint without
        # crashing its owner or changing the committed judgment.
        from nana_core.continuity.agency_contracts import GoalReviewRef
        from nana_core.continuity.subject import SubjectInput
        event=SubjectInput(source_key='synthetic.precision.changed-review',kind='WAKE',origin='SELF_WAKE',entity_id='synthetic-person',scope='lab',observed_at_us=r.clock.utc_now_us(),source_memory_ids=(cause,),goal_review=GoalReviewRef(goal_id=goal['goal_id'],version=goal['version'],cause_memory_id=cause))
        cycle=r.subject.run(event);assert cycle.evaluation.normative=='ENDORSED'
        assert r.work.after_cycle(cycle,event)['replan']=='CURRENT_STATE_REVIEW_REQUIRED'
        observed=r.store.db.execute("SELECT count(*) FROM events WHERE kind='action.reobserved'").fetchone()[0]
        assert r.work.after_cycle(cycle,event)['replan']=='CURRENT_STATE_REVIEW_REQUIRED'
        assert r.store.db.execute("SELECT count(*) FROM events WHERE kind='action.reobserved'").fetchone()[0]==observed
        assert r.store.one('subject_intentions',cycle.intention_id)['state']=='DEFERRED'
        assert r.subject.result(r.store.one('subject_cycles',cycle.cycle_id)).evaluation.normative=='ENDORSED'


def test_restarted_learning_result_requires_a_changed_checkpoint_input_guard(tmp_path):
    from nana_core.continuity.agency_contracts import GoalReviewRef
    from nana_core.continuity.open_agency.contracts import InputStateGuard
    from nana_core.continuity.records import RecordService
    from nana_core.continuity.subject import SubjectInput
    from nana_core.presence import NanaRuntime
    from nana_core.storage import digest
    from tests.open_autonomy.test_learning import start_learning

    obj = described()
    spec = number_learning()
    state = tmp_path/'state'/'self.db'
    world = tmp_path/'world'/'versioned.fixture.json'
    original_input = [1.2, 2.3]
    with fresh(state) as r:
        port = configure(r, world, (obj,))
        r.work.configure_open_learning((spec,))
        start_learning(r, spec, 'qualify-before-version-change')
        lesson, method = r.work.open_learning.strategy('numbers', 'lab')
        assert method == 'NUMERIC_SUM'
        for op in obj.operators:
            if op.capability == 'world.observe':
                port.seed_observation(op.resource, original_input)
        send(r, 'original-project', (cue(r, obj),))
        r.step()
        advance(r, 3)
        goal, = r.store.all('goals')
        prior = json.loads(goal['body_json'])['plan_record_id']
        assert lesson in RecordService(r.store).read(prior)['payload']['strategy_ids']
        gid = goal['goal_id']
        actions = r.store.all('actions')
        assert goal['state'] == 'ACTIVE' and len(actions) == 3
        published, = (a for a in actions if a['capability'] == 'world.publish')
        assert published['state'] == 'SUCCEEDED'
        identity, clock, config = r.identity_id, r.clock.source, r.config

    def revised_objective(required_input):
        guard = InputStateGuard(observation_operator_id='a.inspect', max_age_us=60_000_000,
                                expected_revision=digest(required_input))
        return obj.model_copy(update={'operators': tuple(op.model_copy(update={'input_guard': guard})
                                   if op.operator_id == 'a.publish' else op for op in obj.operators)})

    with NanaRuntime(state, config, clock=clock) as r:
        assert r.identity_id == identity
        r.work.configure_open_learning((spec,))

        def reconsider(key, required_input):
            configure(r, world, (revised_objective(required_input),), grant=False)
            cause = capture(r, key, 'A new project description supplies the required input revision.')
            event = SubjectInput(source_key='synthetic.precision.'+key, kind='WAKE', origin='SELF_WAKE',
                entity_id='synthetic-person', scope='lab', observed_at_us=r.clock.utc_now_us(),
                source_memory_ids=(cause,), goal_review=GoalReviewRef(goal_id=gid, version=goal['version'], cause_memory_id=cause))
            cycle = r.subject.run(event)
            assert cycle.evaluation.normative == 'ENDORSED'
            return r.work.after_cycle(cycle, event)

        # Same numeric output, different required observation in the new version.
        deferred = reconsider('different-input-same-total', [2, 1.5])
        assert deferred and deferred['replan'] == 'CURRENT_STATE_REVIEW_REQUIRED'
        assert deferred['reason'] == 'CHECKPOINT_INPUT_REVIEW_REQUIRED'
        assert r.store.one('goals', gid) == goal and r.store.all('actions') == actions
        assert not r.store.db.execute("SELECT 1 FROM events WHERE kind='action.reobserved'").fetchone()

        reconsider('matching-input-version', original_input)
        revised = json.loads(r.store.one('goals', gid)['body_json'])['plan_record_id']
        checkpoint = RecordService(r.store).read(revised)['payload']['checkpoint']
        assert checkpoint['completed_operator_ids'] == ['a.inspect', 'a.compute', 'a.publish']
        assert [check['action_id'] for check in checkpoint['checks']] == [published['action_id']]
        advance(r, 7)
        assert r.store.one('goals', gid)['state'] == 'COMPLETED'
        assert len(r.store.all('actions')) == 6
        assert r.store.one('actions', published['action_id']) == published
        assert r.work.open_learning.strategy('numbers', 'lab') == (lesson, method)
        assert len(r.store.all('lessons')) == 1 and not r.store.all('runtime_cognition_calls')
