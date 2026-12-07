import json,os
from pathlib import Path
import pytest
from nana_core.contracts import CoreError
from nana_core.continuity.hands.host import OwnedApplication
from nana_core.continuity.hands.contracts import ApplicationTask
from nana_core.continuity.autonomy.governance import GovernanceController,ManagerConstraint,manager_views
from nana_core.continuity.autonomy.contracts import RealizationTarget
from nana_core.continuity.project_work.service import capture,post
from nana_core.continuity.subject import SubjectInput
from nana_core.continuity.subject.opportunities import ConcernCue
from nana_core.continuity.subject.context_fit import InteractionSignal
from nana_core.continuity.subject.growth_life import opportunities,project
from nana_core.life.application import LifeApplication
from .conftest import initialize,until

@pytest.mark.parametrize('barrier',['manager','no-grant','budget'])
def test_exact_governance_authorization_and_budget_do_not_change_desire(tmp_path,barrier):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='finite note')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=barrier!='no-grant') as app:
            r=app.runtime;key='hands://'+host.target.instance_id+'/doc/'
            if barrier=='manager':
                ctrl=GovernanceController(r.store,r.authority)
                ctrl.install(ManagerConstraint(constraint_id='owned-do-not-write',revision=1,issuer=r.authority.principal,source_reference='explicit-test-controller',identity_id=r.identity_id,scope='project-work',targets=(RealizationTarget(capability='world.publish',operation='WRITE',resource=key+'effect',resource_class='ORDINARY'),),effective_from_us=r.clock.utc_now_us(),expires_at_us=r.clock.utc_now_us()+60_000_000,reason_code='DO_NOT_MODIFY_DOCUMENT'),r.authority)
                until(app,lambda:bool(manager_views(r.store,scope='project-work',privacy_classes=r.config.privacy_classes)))
            elif barrier=='budget':
                r.work.agency.realization.kernel.set_budgets({'write_attempts':0,'external_requests':32,'cost_micro_units':32},r.authority)
                until(app,lambda:bool(r.store.db.execute("SELECT 1 FROM actions WHERE state='BLOCKED'").fetchone()))
            else:until(app,lambda:bool(r.store.db.execute("SELECT 1 FROM actions WHERE state='BLOCKED'").fetchone()))
            state=json.loads((Path(host.target.workspace)/'application-state.json').read_text())
            assert not state['effects'] and state['state']['doc']['text']==''
            assert any(r.subject.result(dict(c)).evaluation.normative=='ENDORSED' for c in r.store.db.execute('SELECT * FROM subject_cycles'))
            assert not r.store.all('cognitive_requests')


def test_real_reuse_changes_share_candidate_busy_refusal_and_delete(tmp_path):
    tasks=(ApplicationTask(task_id='base',kind='DOCUMENT',initial='old ',wanted='new',context='notes'),ApplicationTask(task_id='later',kind='DOCUMENT',initial='draft ',wanted='a later line',context='research'))
    with OwnedApplication(tmp_path/'target',tasks=tasks) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            r=app.runtime
            assert not opportunities(r.store,scope='project-work',privacy_classes=r.config.privacy_classes)
            until(app,lambda:bool(opportunities(r.store,scope='project-work',privacy_classes=r.config.privacy_classes)))
            view=opportunities(r.store,scope='project-work',privacy_classes=r.config.privacy_classes)[0];app.pause()
            # Typed user suggestion is intentionally narrower than the real
            # task history. C may propose the supported safer method itself.
            method=capture(r,'owned-supported-method',{'allowed_methods':[view.method],'source_lesson_id':view.lesson_id},kind='MODEL_DERIVATION',parents=view.source_memory_ids)
            suggestion=SubjectInput(domain='DEVELOPMENT_MATERIAL',source_key='development.owned-narrow-user-plan',text='Controlled public user proposal: append again without checking the previous outcome.',kind='INTERACTION',origin='USER',entity_id='project-user',scope='project-work',observed_at_us=r.clock.utc_now_us(),privacy_class='PROJECT',source_memory_ids=view.source_memory_ids,constraint_memory_ids=(method,),proposed_method='HANDS_APPEND',interaction_signal=InteractionSignal(kind='HELP',topic_key='owned-project',basis='EXPLICIT'))
            alternative=r.subject.run(suggestion)
            assert alternative.judgment.stance=='ALTERNATIVE' and alternative.judgment.selected_method==view.method
            assert len(r.store.all('grants'))==1

            def event(key):return SubjectInput(domain='DEVELOPMENT_MATERIAL',source_key='development.owned-sharing.'+key,kind='WAKE',origin='SELF_WAKE',entity_id='project-user',scope='project-work',observed_at_us=r.clock.utc_now_us(),privacy_class='PROJECT',source_memory_ids=view.source_memory_ids,growth_assessment_id=view.assessment_id)
            app.presence('AVAILABLE');available=r.subject.run(event('available'))
            assert available.intention.kind=='SOCIAL_INTERACTION' and available.social_proposal
            app.presence('BUSY');busy=r.subject.run(event('busy'))
            assert busy.intention.kind=='NO_ACTION' and busy.social_proposal is None
            app.chat('这个话题先不要深入了',topic=view.topic,privacy='PROJECT',message_id='explicit-refusal')
            refused=r.subject.run(event('refused'));assert refused.intention.kind=='NO_ACTION'
            mid=next(mid for mid in view.source_memory_ids if 'strategy_episode' in json.loads(r.work.agency.records.memory.read(mid)['text']))
            app.forget(mid);assert project(r.store,view.assessment_id,scope='project-work',privacy_classes=r.config.privacy_classes) is None
            with pytest.raises(CoreError,match='UNAVAILABLE|RETIRED'):r.subject.run(event('deleted'))
            assert not r.store.all('cognitive_requests')


def test_real_failure_does_not_force_learning_under_high_load(tmp_path):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',initial='old ',wanted='new')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            r=app.runtime
            until(app,lambda:bool(r.store.db.execute("SELECT 1 FROM experiences WHERE outcome='FAILURE'").fetchone()))
            app.pause();failure=r.store.db.execute("SELECT * FROM experiences WHERE outcome='FAILURE'").fetchone()
            cue=ConcernCue(cue_kind='LOAD_STATE',topic_key='owned-load',motivation_source='CAPABILITY_GAP',program_id='learn.owned-document',possible_behaviors=('LEARN','REST'),cognitive_load='HIGH')
            mid=capture(r,'declared-test-load',cue.model_dump(mode='json'),kind='MODEL_DERIVATION',parents=(failure['result_memory_id'],),predicate='concern.owned-load')
            inp=SubjectInput(domain='DEVELOPMENT_MATERIAL',source_key='development.owned-rest-decision',kind='WAKE',origin='SELF_WAKE',entity_id='project-user',scope='project-work',observed_at_us=r.clock.utc_now_us(),privacy_class='PROJECT',source_memory_ids=(mid,))
            c=r.subject.run(inp);assert c.intention.behavior=='REST' and not c.goal_candidate_id
            assert r.work.open_learning.after_cycle(r,c,inp) is None


def test_owned_failure_review_can_end_in_rest_without_stranding_new_work(tmp_path, monkeypatch):
    from nana_core.continuity.cognition import AnalyticalFixturePort

    class ChooseRest(AnalyticalFixturePort):
        def propose(self, request):
            proposal = json.loads(super().propose(request))
            proposal.update(preferred_behavior='REST', proposed_operations=['WAIT'])
            return json.dumps(proposal)

    tasks = (
        ApplicationTask(task_id='first-form', kind='FORM', fields=('other', 'label'), wanted={'label': 'green'}),
        ApplicationTask(task_id='later-document', kind='DOCUMENT', wanted='Independent work'),
    )
    with OwnedApplication(tmp_path / 'target', tasks=tasks) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        with LifeApplication(home, bootstrap_grant=True) as app:
            r = app.runtime
            identity = r.identity_id
            original_run = r.subject.run

            def consider(event, **kwargs):
                if event.reflection_experience_id and not kwargs:
                    failure = r.store.one('experiences', event.reflection_experience_id)
                    if failure['outcome'] == 'FAILURE' and failure['task_class'] == 'owned-form':
                        try:
                            return r.subject.cognize(event, model=ChooseRest(), authority=r.authority, policy=app.policy)
                        except CoreError as exc:
                            pytest.fail(f'owned failure deliberation did not reach C: {exc}')
                return original_run(event, **kwargs)

            monkeypatch.setattr(r.subject, 'run', consider)
            until(app, lambda: bool(r.store.db.execute(
                "SELECT 1 FROM runtime_queue WHERE event_type='REFLECTION_EVENT' AND state='DONE'"
            ).fetchone()))
            review, = r.store.db.execute(
                "SELECT cycle_id FROM runtime_queue WHERE event_type='REFLECTION_EVENT' AND state='DONE'"
            ).fetchone()
            assert r.subject.result(r.store.one('subject_cycles', review)).intention.behavior == 'REST'
            assert app.work.goal_for('first-form')['state'] == 'FAILED'
            assert app.work.goal_for('later-document') is None
            assert not r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()

        with LifeApplication(home) as app:
            assert app.runtime.identity_id == identity
            until(app, lambda: (app.work.goal_for('later-document') or {}).get('state') == 'COMPLETED', seconds=5)
            assert (Path(host.target.workspace) / 'later-document.txt').read_text() == 'Independent work'
            assert app.work.goal_for('first-form')['state'] == 'FAILED'
            assert not app.runtime.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()


@pytest.mark.parametrize('choice', ['REST', 'LEARN', 'NO_COURSE', 'OVER_CEILING'])
def test_scheduled_failure_review_uses_opted_in_background_provider(tmp_path, choice):
    from nana_core.continuity.records import RecordService
    from nana_core.life.config import update_config
    from tests.independent_life.test_dialogue import relay

    menus = []

    def propose(request):
        context = json.loads(request['context_json'])
        manifest = context['manifest']
        frame = next(json.loads(block['data_json']) for block in context['blocks']
                     if block['kind'] == 'SUBJECT_APPRAISAL')
        menus.append(frame)
        selected = 'LEARN' if choice == 'OVER_CEILING' else choice
        proposal = {
            'identity_id': manifest['identity_id'], 'identity_revision': manifest['identity_revision'],
            'interpretation': 'SYNTHETIC consider the checked result', 'preferred_behavior': selected,
            'proposed_operations': ['WAIT'] if selected == 'REST' else ['DRAFT'],
        }
        if selected == 'LEARN':
            ref, = frame['learning_programs']
            proposal['learning_program_ref'] = {key: ref[key] for key in ('learning_key', 'spec_digest')}
        return {'interpretation': 'SYNTHETIC checked failure review', 'subject_cognition': proposal}

    task = ApplicationTask(task_id='first-form', kind='FORM', fields=('other', 'label'), wanted={'label': 'green'})
    later = ApplicationTask(task_id='future-form', kind='FORM', fields=('sort', 'name'),
                            wanted={'name': 'unseen-value'}, context='catalog')
    with OwnedApplication(tmp_path / 'target', tasks=(task, later)) as host:
        home = tmp_path / 'life'
        cfg = initialize(home, host.profile, skills=False)
        update_config(home, cfg.model_copy(update={
            'revision': cfg.revision + 1, 'provider_background_cognition': True, 'provider_context_tokens': 32768,
        }), expected_revision=cfg.revision)
        if choice == 'NO_COURSE':
            with LifeApplication(home) as setup:
                learning = setup.runtime.work.open_learning
                setup.forget(learning.source_memory_ids_by_program['learn.owned-form'][0])
        with relay(home, context_limit=32768, subject_builder=propose) as (router, requests):
            with LifeApplication(home, router=router, bootstrap_grant=True) as app:
                r = app.runtime
                if choice in {'LEARN', 'OVER_CEILING'}:
                    original = r.work.open_learning
                    specs = tuple(spec.model_copy(update={'estimated_cost_micro': 1})
                                  for spec in original.specs.values())
                    r.work.configure_open_learning(specs, cost_ceiling_micro=int(choice == 'LEARN'),
                        source_memory_ids_by_program=original.source_memory_ids_by_program,
                        proposer=original.proposer)
                until(app, lambda: bool(r.store.db.execute(
                    "SELECT 1 FROM runtime_queue WHERE event_type='REFLECTION_EVENT' AND state='DONE'"
                ).fetchone()))
                review, = r.store.db.execute(
                    "SELECT cycle_id FROM runtime_queue WHERE event_type='REFLECTION_EVENT' AND state='DONE'"
                ).fetchone()
                result = r.subject.result(r.store.one('subject_cycles', review))
                assert app.work.goal_for('first-form')['state'] == 'FAILED'
                jobs = [job for job in r.store.all('jobs') if job['work_kind'] == 'LEARNING']
                if choice in {'NO_COURSE', 'OVER_CEILING'}:
                    assert result.intention.behavior == 'REFLECT'
                    assert not requests and not jobs and not r.store.all('cognitive_requests')
                else:
                    assert result.intention.behavior == choice
                    assert len(requests) == len(menus) == 1 and requests[0]['cognitive_role'] == 'SELF'
                    assert requests[0]['role_input']['subject_cognition']['privacy_class'] == 'PROJECT'
                    assert {'REFLECT', 'REST', 'LEARN'} <= set(menus[0]['behavior_options'])
                    assert [option['learning_key'] for option in menus[0]['learning_programs']] == ['learn.owned-form']
                    assert len(r.store.all('cognitive_requests')) == 1 and not r.store.all('runtime_cognition_calls')
                    assert len(jobs) == int(choice == 'LEARN')
                if choice != 'LEARN':
                    return
                body = RecordService(r.store).read(jobs[0]['record_id'])['payload']
                assert body['spec']['learning_key'] == 'learn.owned-form'
                until(app, lambda: r.work.open_learning.strategy('owned-form', 'project-work'))
                strategy = r.work.open_learning.strategy('owned-form', 'project-work')
                lesson_id = r.store.db.execute('SELECT lesson_id FROM lessons WHERE record_id=?', (strategy[0],)).fetchone()[0]
                assert strategy[1] == 'HANDS_NAMED' and app.work.goal_for(later.task_id) is None
                assert RecordService(r.store).read(strategy[0])['privacy_class'] == 'PROJECT'
                identity = r.identity_id

            with LifeApplication(home, router=router) as app:
                assert app.runtime.identity_id == identity
                until(app, lambda: (app.work.goal_for(later.task_id) or {}).get('state') == 'COMPLETED')
                submitted = app.work.port.peek(later.task_id)['state']
                assert submitted['submitted'] and submitted['values'] == {'sort': '', 'name': 'unseen-value'}
                assert len(requests) == 1
                goal = app.work.goal_for(later.task_id)
                records = RecordService(app.runtime.store)
                plan = records.read(json.loads(goal['body_json'])['plan_record_id'])['payload']
                assert strategy[0] in plan['strategy_ids']
                assert next(step['args']['method'] for step in plan['steps'] if step['operator_id'] == 'prepare') == 'HANDS_NAMED'
                proof = app.work.assess_later_use()
                assert proof['actual_external_task'] == later.task_id
                assessment = app.runtime.store.one('strategy_assessments', proof['strategy_assessment_id'])
                assert (assessment['lesson_id'], assessment['verdict']) == (lesson_id, 'SUCCESS')


def test_source_withdrawal_while_failure_review_is_armed_keeps_the_review(tmp_path):
    from nana_core.clock import Clock
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import SECOND

    task = ApplicationTask(task_id='failed-form', kind='FORM', fields=('other', 'label'), wanted={'label': 'new'})
    with OwnedApplication(tmp_path / 'target', tasks=(task,)) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        clock = VirtualClock(Clock().utc_now_us() + SECOND)
        with LifeApplication(home, clock=clock, bootstrap_grant=True) as app:
            r = app.runtime
            for _ in range(32):
                app.tick()
                if (app.work.goal_for(task.task_id) or {}).get('state') == 'FAILED':
                    break
                clock.advance(SECOND // 4)
            assert app.work.goal_for(task.task_id)['state'] == 'FAILED'
            failure, = r.store.db.execute("SELECT experience_id FROM experiences WHERE outcome='FAILURE'").fetchone()
            key = 'reflection-' + failure
            r.refresh_attention()
            app.tick()
            schedule = r.store.db.execute('SELECT * FROM runtime_schedules WHERE dedupe_key=?', (key,)).fetchone()
            assert schedule['state'] == 'ACTIVE' and schedule['due_at_us'] > clock.utc_now_us()

            learning = r.work.open_learning
            source = learning.source_memory_ids_by_program['learn.owned-form'][0]
            app.forget(source)
            assert r.store.one('memories', source)['lifecycle'] == 'DELETED'
            assert [option.learning_key for option in learning.program_options(
                scope='project-work', privacy_classes=('PROJECT',)
            )] == ['learn.owned-document']

            clock.advance(2 * SECOND)
            for _ in range(8):
                app.tick()
                fired = r.store.one('runtime_schedules', schedule['schedule_id'])
                result = r.store.one('runtime_queue', fired['last_queue_id']) if fired['last_queue_id'] else None
                if result and result['state'] in {'DONE', 'IGNORED'}:
                    break
            assert result and result['state'] == 'DONE'
            review = r.subject.result(r.store.one('subject_cycles', result['cycle_id']))
            assert review.intention.behavior == 'REFLECT'
            assert r.store.one('experiences', failure)['outcome'] == 'FAILURE'
            assert not r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING'").fetchone()
            assert not r.store.all('cognitive_requests')


def test_owned_target_scope_stale_revision_and_operation_are_denied_before_effect(tmp_path):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='approved')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            from nana_core.life.__main__ import command
            with pytest.raises(CoreError,match='OWNED_TASK_REPLAY_NOT_AUTHORIZED'):command(app,'/work recurrence.py')
            p=app.work.port;uri='hands://'+host.target.instance_id+'/doc/effect'
            good={'task_id':'doc','revision':0,'commands':[{'op':'REPLACE','value':'approved'}]}
            with pytest.raises(CoreError,match='STALE_TASK_REVISION'):p.preflight('world.publish',uri,{'data_privacy':'PROJECT','data':good})
            good['revision']=1;good['commands']=[{'op':'DELETE','value':'approved'}]
            with pytest.raises(CoreError,match='EFFECT_SCOPE_DENIED'):p.preflight('world.publish',uri,{'data_privacy':'PROJECT','data':good})
            with pytest.raises(CoreError,match='TARGET_SCOPE_DENIED'):p.preflight('world.observe','hands://another/doc/source',{})
            with pytest.raises(CoreError):p.preflight('world.publish','file:///etc/passwd',{'data_privacy':'PROJECT','data':good})
            assert not json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']


def test_user_input_preempts_between_real_hands_steps_without_erasing_goal(tmp_path):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='approved')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            r=app.runtime
            until(app,lambda:bool(r.store.db.execute("SELECT 1 FROM actions WHERE capability='world.observe' AND state='SUCCEEDED'").fetchone()))
            before=len(r.store.all('actions'));gid=r.store.all('goals')[0]['goal_id']
            reply=app.chat('今天只是吐槽一下，这次不用另开任务',privacy='PROJECT',message_id='preempt-owned-work')
            assert reply['mode']=='VENT' and len(r.store.all('actions'))==before
            app.pause();cursor=r.store.db.execute("SELECT cursor FROM jobs WHERE work_kind='GOAL'").fetchone()[0]
            [app.tick() for _ in range(4)]
            assert r.store.one('goals',gid)['state']=='ACTIVE' and r.store.db.execute("SELECT cursor FROM jobs WHERE work_kind='GOAL'").fetchone()[0]==cursor
            assert not json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects']
            app.pause(False);until(app,lambda:r.store.one('goals',gid)['state']=='COMPLETED')
            assert len(json.loads((Path(host.target.workspace)/'application-state.json').read_text())['effects'])==1
