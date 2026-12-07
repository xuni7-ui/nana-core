"""Renewed, verified gaps can teach the same Subject after an earlier lesson.

All world effects here are explicitly synthetic. The numeric evaluator is the
existing application-owned oracle, not a model or a new learning subsystem.
"""

import json
import pytest

from nana_core.actions import OperatorAuthority
from nana_core.contracts import Verification
from nana_core.continuity import ContinuityStore, IdentityService
from nana_core.continuity.memory import MemoryService
from nana_core.continuity.open_agency.learning import LearningCase, LearningSpec
from nana_core.continuity.records import RecordService
from nana_core.continuity.subject import SubjectInput
from nana_core.continuity.subject.opportunities import ConcernCue, LearningValue
from nana_core.continuity.subject.experience_need import project_need
from nana_core.continuity.world_loop.learning import EpisodeLearning
from nana_core.continuity.contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType
from nana_core.presence import NanaRuntime, RuntimeConfig
from nana_core.presence.authority import VirtualClock
from nana_core.presence.contracts import HOUR, SECOND, LivingRuntimeConfig
from tests.open_autonomy.helpers import configure, objective, cue, send, advance, capture
from tests.open_autonomy.test_learning import number_learning, start_learning


def runtime(path, clock):
    with ContinuityStore(path, clock, schema_target=13) as store:
        IdentityService(store, OperatorAuthority())
        MemoryService(store).entity('synthetic-person', 'PERSON')
    return NanaRuntime(path, RuntimeConfig(schema_target=13, living=LivingRuntimeConfig(),
        scopes=('lab',), entity_id='synthetic-person', idle_recall_us=HOUR), clock=clock)


def jobs(r):
    return r.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING' ORDER BY rowid").fetchall()


def test_new_learning_intent_after_source_suppression_uses_a_new_job(tmp_path):
    path = tmp_path / 'self.db'
    spec = number_learning()
    clock = VirtualClock()
    with runtime(path, clock) as r:
        r.work.configure_open_learning((spec,))
        source = start_learning(r, spec, 'retired-learning-source')
        original, = jobs(r)
        assert original['state'] == 'DONE'
        records = RecordService(r.store)
        lesson = records.read(original['record_id'])['payload']['lesson_id']
        MemoryService(r.store, r.authority).set_lifecycle(source, 'SUPPRESSED', r.authority)
        assert r.store.one('continuity_records', original['record_id'])['lifecycle'] == 'ACTIVE'
        assert not records.current_support(original['record_id'])
        assert r.work.open_learning.strategy('numbers', 'lab') is None
        config, identity = r.config, r.identity_id

    with NanaRuntime(path, config, clock=clock) as r:
        assert r.identity_id == identity
        r.work.configure_open_learning((spec,))
        fresh_source = start_learning(r, spec, 'independent-learning-source')
        prior, fresh = jobs(r)
        assert prior['job_id'] == original['job_id']
        assert fresh['state'] == 'DONE'
        records = RecordService(r.store)
        fresh_body = records.read(fresh['record_id'])['payload']
        assert fresh_body['results']['EVALUATE']['all_passed']
        assert fresh_body['results']['TRANSFER']['all_passed']
        assert fresh_body['lesson_id'] != lesson
        assert fresh_source in records.support(fresh['record_id'])
        assert source not in records.support(fresh['record_id'])
        start_learning(r, spec, 'reuse-current-learning')
        assert [row['job_id'] for row in jobs(r)] == [prior['job_id'], fresh['job_id']]
        assert not r.store.all('cognitive_requests') and not r.store.all('actions')


@pytest.mark.parametrize('revise_question',[False,True])
def test_private_question_can_start_independent_learning_and_change_unseen_later_plan(tmp_path,monkeypatch,revise_question):
    from nana_core.continuity.autonomy import private_intent
    from nana_core.continuity.cognition import AnalyticalFixturePort
    from nana_core.continuity.context import ContextPolicy
    from nana_core.continuity.open_agency.learning import LearningService
    from nana_core.continuity.subject.opportunities import OpportunityAssessment,PrivateIntentRef
    clock=VirtualClock()
    with runtime(tmp_path/'self.db',clock) as r:
        own=ConcernCue(cue_kind='OPEN_LOOP',topic_key='numbers-play',motivation_source='CREATIVE_INTEREST',possible_behaviors=('CREATE',),resource_class='ORDINARY')
        source=capture(r,'own-numeric-play',own.model_dump_json(),predicate='concern.own-numeric-play')
        event=SubjectInput(source_key='synthetic.private.numeric-play',kind='WAKE',origin='SELF_WAKE',entity_id='synthetic-person',scope='lab',
            observed_at_us=clock.utc_now_us(),source_memory_ids=(source,))
        seed=r.subject.run(event);r.subject.transition_intention(seed.intention_id,expected_revision=1,state='COMPLETED')
        seed_rid,seed_item=private_intent.candidates(r.store,'lab',('PERSONAL',))[0]
        model_calls=[]
        class QuestionFixture:
            descriptor='offline-private-question-learning-fixture'
            def propose(self,request):
                model_calls.append(request);base=json.loads(AnalyticalFixturePort().propose(request))
                base['private_question']={'topic':'numbers-play','question':'SYNTHETIC: How can fractional counts in my numerical play be combined correctly?',
                    'related_private_record_ids':[seed_rid]}
                return json.dumps(base)
        q=r.subject.cognize(SubjectInput(source_key='synthetic.private.numeric-question',kind='WAKE',origin='SELF_WAKE',
            entity_id='synthetic-person',scope='lab',topic='numbers-play',observed_at_us=clock.utc_now_us()),
            model=QuestionFixture(),authority=r.authority,policy=ContextPolicy(policy_id='private-learning',allowed_scopes=('lab',),readable_privacy=('PERSONAL',)))
        assert q.intention.behavior=='REFLECT' and len(model_calls)==1
        assert r.store.one('subject_intentions',q.intention_id)['state']=='COMPLETED'
        abandon=own.model_copy(update={'possible_behaviors':('WITHDRAW',),
            'private_intent_ref':PrivateIntentRef(record_id=seed_rid,intent_id=seed_item.intent_id,revision=seed_item.revision)})
        change=capture(r,'abandon-seed',abandon.model_dump_json(),predicate='concern.abandon-seed')
        r.subject.run(event.model_copy(update={'source_key':'synthetic.private.abandon-seed','source_memory_ids':(change,)}))
        question_rid=next(rid for rid,item in private_intent.candidates(r.store,'lab',('PERSONAL',)) if item.category=='PRIVATE_QUESTION')
        spec=number_learning();learning=LearningService(r.store,r.authority,(spec,),privacy_classes=('PERSONAL',),scopes=('lab',));r.work.open_learning=learning
        opportunity=ConcernCue(cue_kind='OPPORTUNITY',topic_key='numbers-play',motivation_source='CURIOSITY',program_id=spec.learning_key,
            possible_behaviors=('LEARN',),resource_class='ORDINARY',opportunity_assessment=OpportunityAssessment(value='LOW',novelty='REPEATED'),
            learning_value=LearningValue(goal_value='LOW',future_reuse='LOW',interest='LOW',alternative='AVAILABLE'))
        mid=capture(r,'private-learning-opportunity',opportunity.model_dump_json(),predicate='concern.private-learning-opportunity')
        with monkeypatch.context() as patch:
            patch.setattr(private_intent,'decision_support',lambda *args,**kwargs:())
            without=r.subject.run(event.model_copy(update={'source_key':'synthetic.private.learning-disabled','source_memory_ids':(mid,)}))
        assert without.intention.behavior=='IGNORE' and not jobs(r)
        send(r,'private-learning-enabled',(mid,));first=r.step()
        assert first['cycle'].intention.behavior=='LEARN'
        assert next(m for m in first['cycle'].motivations if m.source=='PRIVATE_INTEREST').source_ids==(question_rid,)
        r.drain(24)
        assert learning.strategy('numbers','lab')[1]=='NUMERIC_SUM'
        learned=body(r,jobs(r)[0]);assert learned['results']['BASELINE']['passed']==0
        assert learned['results']['EVALUATE']['all_passed'] and learned['results']['TRANSFER']['all_passed']
        identity=r.identity_id
    with runtime(tmp_path/'self.db',clock) as r:
        assert r.identity_id==identity
        learning=LearningService(r.store,r.authority,(spec,),privacy_classes=('PERSONAL',),scopes=('lab',));r.work.open_learning=learning
        assert learning.strategy('numbers','lab')[1]=='NUMERIC_SUM'
        # Original independent oracle and cases remain unchanged. The later
        # problem is neither the question text nor a held-out answer in a prompt.
        obj=objective(method='NAIVE_SUM');port=configure(r,tmp_path/'world.fixture.json',(obj,));r.work.agency.learning=learning
        port.seed_observation(obj.operators[0].resource,[1.2,2.3]);later=cue(r,obj)
        send(r,'private-question-later-plan',(later,),task_class='numbers');result=r.step()
        assert result['cycle'].judgment.selected_method=='NUMERIC_SUM' and len(model_calls)==1
        question_rid,old_question=next((rid,item) for rid,item in private_intent.candidates(r.store,'lab',('PERSONAL',)) if item.category=='PRIVATE_QUESTION')
        lesson_id=learned['lesson_id'];revised_text='SYNTHETIC: Which other numerical games could use the independently checked summation method?'
        class LearnedQuestionFixture:
            descriptor='offline-verified-learning-private-question-revision'
            def propose(self,request):
                model_calls.append(request);data=json.loads(request.context_json)
                assert any(b['kind']=='LESSON' and json.loads(b['data_json'])['lesson_id']==lesson_id for b in data['blocks'])
                base=json.loads(AnalyticalFixturePort().propose(request))
                base.update(private_question={'topic':'numbers-play','question':revised_text,'revises_record_id':question_rid},lesson_refs=[lesson_id])
                return json.dumps(base)
        with monkeypatch.context() as patch:
            if not revise_question:patch.setattr(private_intent,'consider_question',lambda *args:None)
            reflection=r.subject.cognize(SubjectInput(source_key='synthetic.private.learned-reconsideration',kind='WAKE',origin='SELF_WAKE',
                entity_id='synthetic-person',scope='lab',topic='numbers-play',task_class='numbers',observed_at_us=clock.utc_now_us()),
                model=LearnedQuestionFixture(),authority=r.authority,policy=ContextPolicy(policy_id='learned-private-revision',allowed_scopes=('lab',),readable_privacy=('PERSONAL',)))
        assert reflection.intention.behavior==('REFLECT' if revise_question else None) and reflection.judgment.selected_method=='NUMERIC_SUM'
        assert lesson_id in reflection.judgment.lesson_ids
        new_rid,new_question=next((rid,item) for rid,item in private_intent.candidates(r.store,'lab',('PERSONAL',)) if item.category=='PRIVATE_QUESTION')
        assert new_question.intent_id==old_question.intent_id and new_question.revision==old_question.revision+int(revise_question)
        assert new_question.content_summary==(revised_text if revise_question else old_question.content_summary)
        assert revised_text not in reflection.model_dump_json()
        lesson_record=r.store.one('lessons',lesson_id)['record_id']
        assert r.store.db.execute("SELECT 1 FROM record_dependencies WHERE record_id=? AND parent_id=? AND relation_kind='SUPPORT'",(reflection.record_id,lesson_record)).fetchone()
        assert learning.strategy('numbers','lab')[1]=='NUMERIC_SUM' and len(model_calls)==2
        print('PRIVATE_QUESTION_S8_FIXTURE','baseline_passed',learned['results']['BASELINE']['passed'],
            'evaluation',learned['results']['EVALUATE']['all_passed'],'transfer',learned['results']['TRANSFER']['all_passed'],
            'later_method',result['cycle'].judgment.selected_method,'same_subject_restart',r.identity_id==identity,
            'fixture_cognition_calls',len(model_calls),'revision_enabled',revise_question,'private_question_revision',new_question.revision,
            'input_limits',[json.loads(x.context_json)['manifest']['input_limit'] for x in model_calls],
            'synthetic_actions',len(r.store.all('actions')))


def body(r, job):
    return RecordService(r.store).read(job['record_id'])['payload']


def ordering_spec():
    return LearningSpec(learning_key='learn.numbers', domain='numbers', baseline_method='NUMERIC_SUM',
        hypotheses=('NUMERIC_SUM', 'SORT'), hypothesis_policy='PRACTICE_COMPARE',
        practice=(LearningCase(case_id='order-practice', context='readings', data=[3, 1], expected=[1, 3]),),
        evaluation=(LearningCase(case_id='order-eval', context='readings', data=[9, 2, 4], expected=[2, 4, 9]),),
        transfer=(LearningCase(case_id='order-transfer', context='inventory', data=[7, 0, 5], expected=[0, 5, 7]),))


def test_c_and_planner_use_the_same_supported_method_after_restart(tmp_path):
    path = tmp_path/'subject.db'
    clock = VirtualClock()
    numeric = number_learning()
    ordering = ordering_spec().model_copy(update={'learning_key':'learn.ordering'})
    with runtime(path, clock) as r:
        r.work.configure_open_learning((numeric, ordering))
        numeric_source = start_learning(r, numeric, 'first-method')
        ordering_source = start_learning(r, ordering, 'second-method')
        first, second = r.store.all('lessons')
        assert first['state'] == second['state'] == 'ACTIVE'
        assert list(r.work.open_learning.strategies('numbers', 'lab')) == [
            (second['record_id'], 'SORT'), (first['record_id'], 'NUMERIC_SUM'),
        ]
        identity = r.identity_id

    with runtime(path, clock) as r:
        assert r.identity_id == identity
        ordering_goal = objective(key='fixture.ordering', method='NUMERIC_SUM', expected=[1, 3])
        total_goal = objective(key='fixture.total', method='NAIVE_SUM', expected=3.75)
        port = configure(r, tmp_path/'world.fixture.json', (ordering_goal, total_goal))
        r.work.configure_open_learning((numeric, ordering))
        port.seed_observation(ordering_goal.operators[0].resource, [3, 1])
        port.seed_observation(total_goal.operators[0].resource, [2.5, 1.25])

        send(r, 'after-restart', (cue(r, ordering_goal),), task_class='numbers')
        chosen = r.step()['cycle']
        assert r.work.open_learning.strategy('numbers', 'lab') == (second['record_id'], 'SORT')
        assert chosen.judgment.selected_method == 'SORT'
        assert chosen.judgment.lesson_ids == (second['lesson_id'],)
        assert numeric_source not in chosen.judgment.source_ids
        advance(r, 8)
        assert r.store.all('goals')[0]['state'] == 'COMPLETED'

        MemoryService(r.store, r.authority).forget(ordering_source, r.authority)
        send(r, 'after-new-method-withdrawn', (cue(r, total_goal),), task_class='numbers')
        fallback = r.step()['cycle']
        assert r.work.open_learning.strategy('numbers', 'lab') == (first['record_id'], 'NUMERIC_SUM')
        assert fallback.judgment.selected_method == 'NUMERIC_SUM'
        assert fallback.judgment.lesson_ids == (first['lesson_id'],)
        advance(r, 8)
        assert [goal['state'] for goal in r.store.all('goals')] == ['COMPLETED', 'COMPLETED']


def test_c_and_planner_keep_supported_method_behind_retired_training_sources(tmp_path):
    path, clock = tmp_path / 'subject.db', VirtualClock()
    numeric = number_learning()
    newer = tuple(ordering_spec().model_copy(update={'learning_key': f'learn.ordering-{n}'})
                  for n in range(16))

    with runtime(path, clock) as r:
        r.work.configure_open_learning((numeric,))
        start_learning(r, numeric, 'verified-total-method')
        first, = r.store.all('lessons')
        memory = MemoryService(r.store, r.authority)
        records = RecordService(r.store)
        for n, spec in enumerate(newer):
            r.work.configure_open_learning((spec,))
            source = start_learning(r, spec, f'archived-ordering-{n}')
            lesson = r.store.all('lessons')[-1]
            assert lesson['state'] == 'ACTIVE'
            memory.set_lifecycle(source, 'ARCHIVED', r.authority)
            assert not records.current_support(lesson['record_id'])
        assert len(r.store.all('lessons')) == 17
        identity = r.identity_id

    with runtime(path, clock) as r:
        assert r.identity_id == identity
        total = objective(method='NAIVE_SUM', expected=3.75)
        port = configure(r, tmp_path / 'world.fixture.json', (total,))
        r.work.configure_open_learning((numeric,))
        port.seed_observation(total.operators[0].resource, [2.5, 1.25])
        send(r, 'total-after-archived-sources', (cue(r, total),), task_class='numbers')
        cycle = r.step()['cycle']
        goal, = r.store.all('goals')
        plan = RecordService(r.store).read(json.loads(goal['body_json'])['plan_record_id'])['payload']
        compute = next(step for step in plan['steps'] if step['capability'] == 'world.compute')
        advance(r, 8)
        assert (cycle.judgment.selected_method, compute['args']['method'],
                r.store.one('goals', goal['goal_id'])['state']) == ('NUMERIC_SUM', 'NUMERIC_SUM', 'COMPLETED')
        assert cycle.judgment.lesson_ids == (first['lesson_id'],)
        assert plan['strategy_ids'] == [first['record_id']]


def test_new_learning_does_not_change_the_method_of_an_adopted_plan_step(tmp_path):
    with runtime(tmp_path/'subject.db', VirtualClock()) as r:
        numeric = number_learning()
        ordering = ordering_spec().model_copy(update={'learning_key':'learn.ordering'})
        r.work.configure_open_learning((numeric, ordering))
        start_learning(r, numeric, 'adopted-method')
        total = objective(method='NAIVE_SUM', expected=3.75)
        port = configure(r, tmp_path/'world.fixture.json', (total,))
        port.seed_observation(total.operators[0].resource, [2.5, 1.25])
        send(r, 'adopt-total-plan', (cue(r, total),), task_class='numbers')
        assert r.step()['cycle'].judgment.selected_method == 'NUMERIC_SUM'
        r.drain(8)
        plan_job = next(job for job in r.store.all('jobs') if job['work_kind'] == 'GOAL')
        assert plan_job['cursor'] == 1

        new_source = start_learning(r, ordering, 'unrelated-new-method')
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'SORT'
        results = []
        for _ in range(4):
            r.clock.source.advance(SECOND)
            results.extend(r.drain(8))
        compute = next(item['cycle'] for item in results if item.get('cycle') and
                       item['cycle'].realization_target and
                       item['cycle'].realization_target.resource == total.operators[1].resource)
        assert compute.judgment.selected_method == 'NUMERIC_SUM'
        assert new_source not in compute.judgment.source_ids
        assert r.store.all('goals')[0]['state'] == 'COMPLETED'


def test_suspended_method_preserves_verify_for_already_dispatched_step(tmp_path, monkeypatch):
    with runtime(tmp_path/'subject.db', VirtualClock()) as r:
        numeric = number_learning()
        r.work.configure_open_learning((numeric,))
        start_learning(r, numeric, 'method-awaiting-counterexample')
        total = objective(method='NAIVE_SUM', expected=3.75)
        port = configure(r, tmp_path/'world.fixture.json', (total,))
        port.seed_observation(total.operators[0].resource, [2.5, 1.25])
        send(r, 'adopt-before-counterexample', (cue(r, total),), task_class='numbers')
        r.drain(8)

        original_verify = port.verify
        uncertain = True

        def verify(invocation):
            if uncertain and invocation.resource == total.operators[1].resource:
                return Verification(verdict='INCONCLUSIVE', evidence={})
            return original_verify(invocation)

        monkeypatch.setattr(port, 'verify', verify)
        r.clock.source.advance(SECOND)
        r.drain(8)
        action = next(row for row in r.store.all('actions') if row['capability'] == 'world.compute')
        assert action['state'] == 'UNKNOWN'
        effects = len(json.loads(port.path.read_text())['effects'])

        lesson = r.store.all('lessons')[0]
        counterexample = LearningCase(case_id='counterexample', context='audit', data=[1, 2], expected=10)
        assert not r.work.open_learning.monitor(lesson['lesson_id'], (counterexample,), authority=r.authority)['all_passed']
        assert r.store.one('lessons', lesson['lesson_id'])['state'] == 'SUSPENDED'
        uncertain = False

        advance(r, 5)
        assert r.store.one('actions', action['action_id'])['state'] == 'SUCCEEDED'
        assert len(json.loads(port.path.read_text())['effects']) == effects
        assert r.store.all('goals')[0]['state'] == 'BLOCKED'
        assert not any(row['capability'] == 'world.publish' for row in r.store.all('actions'))


def reconsider(r, key, gap, *, load='LOW'):
    cue_value = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP',
        topic_key=key, program_id='learn.numbers', possible_behaviors=('LEARN', 'WATCH'), cognitive_load=load)
    mid = capture(r, key, cue_value.model_dump_json(), predicate='concern.'+key, derived=(gap,))
    cycle = r.subject.run(SubjectInput(source_key='synthetic.renewal.'+key, kind='WAKE', origin='SELF_WAKE',
        entity_id='synthetic-person', scope='lab', observed_at_us=r.clock.utc_now_us(),
        source_memory_ids=(mid,), task_class='numbers'))
    if cycle.intention_id and r.store.one('subject_intentions', cycle.intention_id)['state']=='PENDING':
        r.subject.transition_intention(cycle.intention_id, expected_revision=1, state='DROPPED')
    return cycle


@pytest.mark.parametrize('load,value,expected', [
    ('HIGH', None, 'REST'),
    ('LOW', LearningValue(goal_value='LOW', future_reuse='LOW'), 'WATCH'),
    ('LOW', LearningValue(goal_value='HIGH', future_reuse='HIGH', alternative='AVAILABLE'), 'WATCH'),
    ('LOW', LearningValue(goal_value='HIGH', future_reuse='HIGH', time_compute_cost='HEAVY'), 'REST'),
])
def test_c_declining_learning_does_not_start_background_practice(tmp_path, load, value, expected):
    with runtime(tmp_path/'subject.db', VirtualClock()) as r:
        r.work.configure_open_learning((number_learning(),))
        c = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP', topic_key='optional-study',
            program_id='learn.numbers', possible_behaviors=('LEARN', 'WATCH'), cognitive_load=load,
            learning_value=value)
        mid = capture(r, 'optional-study', c.model_dump_json(), predicate='concern.optional-study')
        send(r, 'consider-optional-study', (mid,), task_class='numbers')
        result = r.step()
        assert result['cycle'].intention.behavior==expected
        assert jobs(r)==[], 'Runtime must not turn a considered learning program into mandatory learning'
        advance(r, 12)
        assert not r.store.all('lessons') and not r.store.all('cognitive_requests')


def test_settled_delayed_review_does_not_enroll_but_independent_recurrence_can(tmp_path):
    from nana_core.continuity.learning import ExperienceInput, ExperienceService
    from nana_core.continuity.subject.context_fit import InteractionSignal
    from nana_core.presence.contracts import Cause, RuntimeEvent
    from nana_core.storage import digest

    clock = VirtualClock()
    first = number_learning()
    next_course = first.model_copy(update={'learning_key': 'learn.shop-totals',
        'practice': (LearningCase(case_id='shop-practice', context='shop', data=[2.25, 4], expected=6.25),)})
    with runtime(tmp_path / 'self.db', clock) as r:
        r.work.configure_open_learning((first,))
        start_learning(r, first)
        original, = jobs(r)
        records = RecordService(r.store)
        lesson_id = body(r, original)['lesson_id']
        experience = ExperienceService(r.store, r.authority)
        description = 'SYNTHETIC the total dropped the fractional amount.'

        def record_failure(key, actual, expected):
            source = capture(r, key + '-request', description)
            result = capture(r, key + '-result', json.dumps({'data': actual}), derived=(source,))
            proof = experience.verify_structured_result(result, digest(expected), r.authority)
            eid = experience.record(ExperienceInput(scope='lab', task_class='numbers', decision=description,
                context_memory_ids=(source,), result_memory_id=result, verification_memory_id=proof))
            assert r.store.one('experiences', eid)['outcome'] == 'FAILURE'
            return eid, result

        def review(key, eid):
            failure = r.store.one('experiences', eid)
            event = SubjectInput(source_key='synthetic.delayed-review.' + key, kind='WAKE', origin='SELF_WAKE',
                entity_id='synthetic-person', scope='lab', privacy_class='PERSONAL', task_class='numbers',
                observed_at_us=clock.utc_now_us(), reflection_experience_id=eid,
                source_memory_ids=records.support(failure['record_id']))
            queue_id = r.submit(RuntimeEvent(event_type='REFLECTION_EVENT', trigger='REFLECTION_TRIGGER', input=event,
                due_at_us=clock.utc_now_us(), causes=(Cause(kind='EXPERIENCE', reference_id=eid),)))
            results = r.drain(24)
            return next(result for result in results if result['queue_id'] == queue_id)

        old_gap, old_result = record_failure('earlier-total', 4, 4.75)
        later = LearningCase(case_id='approved-later-use', context='actual-receipt', data=[1.25, 3.5], expected=4.75)
        text = json.dumps({'strategy_episode': {'episode_key': 'settled-earlier-total', 'lesson_id': lesson_id,
                                                'case': later.model_dump(mode='json')}})
        memory = MemoryService(r.store)
        source = memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.settled-transfer',
            source_reference='checked-receipt', source_kind='SYSTEM_VERIFICATION'),
            text=text, privacy_class='PERSONAL', observed_time_us=clock.utc_now_us()))
        reuse = memory.add(MemoryCandidate(entity_id='synthetic-person', scope='lab', memory_type=MemoryType.EPISODIC,
            epistemic_kind='OBSERVATION', source_evidence_id=source, text=text, derived_from=(old_result,)))
        review_service = EpisodeLearning(r.store, r.authority, scopes=('lab',), privacy_classes=('PERSONAL',))
        assessment = review_service.assess(lesson_id, reuse, authority=r.authority)
        assert r.store.one('strategy_assessments', assessment)['verdict'] == 'SUCCESS'
        assert project_need(r.store, 'numbers', scope='lab', privacy_classes=('PERSONAL',),
                            source_memory_ids=(old_result,)).state == 'SETTLED'

        r.work.configure_open_learning((next_course,))
        ordinary_event = SubjectInput(source_key='synthetic.relating-past-total', kind='INTERACTION', origin='USER',
            entity_id='synthetic-person', scope='lab', privacy_class='PERSONAL', observed_at_us=clock.utc_now_us(),
            text=description, interaction_signal=InteractionSignal(kind='VENT', topic_key='old-receipt', basis='EXPLICIT'))
        ordinary = r.subject.run(ordinary_event)
        assert ordinary.intention.kind == 'SOCIAL_INTERACTION' and ordinary.context_fit.mode == 'VENT'
        assert r.work.after_cycle(ordinary, ordinary_event) is None
        delayed = review('already-solved', old_gap)
        assert delayed['cycle'].intention.behavior == 'REFLECT'
        assert [dict(job) for job in jobs(r)] == [dict(original)]
        assert delayed['cycle'].experience_need.state == 'SETTLED'

        clock.advance(SECOND)
        new_gap, _ = record_failure('independent-budget-total', 8, 8.875)
        recurrence = review('new-failure', new_gap)
        assert recurrence['cycle'].experience_need.state == 'OPEN'
        old_work, new_work = jobs(r)
        assert old_work == original and new_work['state'] == 'DONE'
        learned = body(r, new_work)
        assert learned['spec']['learning_key'] == next_course.learning_key
        assert learned['results']['EVALUATE']['all_passed'] and learned['results']['TRANSFER']['all_passed']
        assert r.store.one('experiences', old_gap)['outcome'] == r.store.one('experiences', new_gap)['outcome'] == 'FAILURE'
        assert not r.store.all('cognitive_requests') and not r.store.all('actions')


def test_replayed_pre_learning_failure_cannot_renew_a_suspended_course(tmp_path):
    from nana_core.continuity.learning import ExperienceInput, ExperienceService
    from nana_core.storage import digest

    clock = VirtualClock()
    initial, renewed = number_learning(), ordering_spec()
    with runtime(tmp_path / 'self.db', clock) as r:
        memory = MemoryService(r.store)
        service = ExperienceService(r.store, r.authority)
        text = json.dumps({'data': 15})

        def record_failure(result_id, label):
            proof = service.verify_structured_result(result_id, digest([2, 4, 9]), r.authority)
            return service.record(ExperienceInput(scope='lab', task_class='numbers',
                decision=label, context_memory_ids=(result_id,), result_memory_id=result_id,
                verification_memory_id=proof))

        def reflect(key, eid, result_id):
            send(r, key, (result_id,), reflection_experience_id=eid, task_class='numbers')
            r.drain(24)

        old_result = capture(r, 'earlier-actual-result', text)
        old_gap = record_failure(old_result, 'First independent check of the result')
        r.work.configure_open_learning((initial,))
        start_learning(r, initial)
        first, = jobs(r)
        assert first['state'] == 'DONE'
        old_lesson_id = body(r, first)['lesson_id']
        verdict = r.work.open_learning.monitor(old_lesson_id, renewed.practice, authority=r.authority)
        assert not verdict['all_passed']
        assert r.store.one('lessons', old_lesson_id)['state'] == 'SUSPENDED'
        r.work.configure_open_learning((renewed,))

        clock.advance(SECOND)
        original = memory.read(old_result)
        alias = memory.add(MemoryCandidate(entity_id='synthetic-person', scope='lab', memory_type=MemoryType.EPISODIC,
            epistemic_kind='OBSERVATION', source_evidence_id=original['source_evidence_id'], text=text,
            predicate_key='replayed.result'))
        replay = record_failure(alias, 'Same observed result, refiled under another label')
        assert alias != old_result and replay != old_gap
        assert memory.read(alias)['source_evidence_id'] == original['source_evidence_id']
        reflect('replayed-gap', replay, alias)
        assert jobs(r) == [first]
        assert r.work.open_learning.strategy('numbers', 'lab') is None

        clock.advance(SECOND)
        new_result = capture(r, 'new-actual-result', text)
        assert memory.read(new_result)['source_evidence_id'] != original['source_evidence_id']
        new_gap = record_failure(new_result, 'Independent later check of an equal result')
        reflect('independent-gap', new_gap, new_result)
        retained, learned = jobs(r)
        assert retained == first and learned['state'] == 'DONE'
        completed = body(r, learned)
        assert completed['reconsidered_experience_id'] == new_gap
        assert completed['results']['EVALUATE']['all_passed'] and completed['results']['TRANSFER']['all_passed']
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'SORT'
        assert r.store.one('experiences', old_gap)['outcome'] == 'FAILURE'
        assert not r.store.all('cognitive_requests') and not r.store.all('actions')


def test_renewed_failure_relearns_once_then_transfers_after_restart(tmp_path, record_property):
    path = tmp_path/'subject.db'
    clock = VirtualClock()
    with runtime(path, clock) as r:
        r.work.configure_open_learning((number_learning(),))
        start_learning(r, number_learning())
        original = dict(jobs(r)[0])
        old_lesson = body(r, original)['lesson_id']
        identity = r.identity_id
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'NUMERIC_SUM'
    # A new resource/proposer instance on restart does not own the learned state.
    with runtime(path, clock) as r:
        spec = ordering_spec()
        r.work.configure_open_learning((spec,))
        assert r.identity_id == identity
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'NUMERIC_SUM'
        obj = objective('changed.ordering', method='NUMERIC_SUM', expected=[2, 4, 9])
        port = configure(r, tmp_path/'world'/'state.fixture.json', (obj,))
        port.seed_observation(obj.operators[0].resource, [9, 2, 4])
        source = cue(r, obj)
        send(r, 'new-task', (source,), task_class='numbers'); r.step(); advance(r, 4)
        failure = r.store.db.execute("SELECT * FROM experiences WHERE task_class='numbers' AND outcome='FAILURE' ORDER BY rowid DESC LIMIT 1").fetchone()
        assert failure is not None
        before = reconsider(r, 'reopened-gap', failure['result_memory_id'])
        assert before.experience_need.state=='OPEN' and before.intention.behavior=='LEARN'
        resting = reconsider(r, 'rest-before-learning', failure['result_memory_id'], load='HIGH')
        assert resting.intention.behavior=='REST'
        # An ordinary wake alone cannot restart completed learning.
        start_learning(r, spec, 'ordinary-wake')
        assert len(jobs(r)) == 1
        # Counterexample runs the old method; failure suspends it before adoption.
        check = r.work.open_learning.monitor(old_lesson, spec.practice, authority=r.authority)
        assert not check['all_passed'] and r.work.open_learning.strategy('numbers', 'lab') is None
        assert not r.work.open_learning._new_verified_gap(original, failure, number_learning(), 'lab')
        heldout_only = number_learning().model_copy(update={'evaluation':(
            number_learning().evaluation[0].model_copy(update={'expected':99}),)})
        assert not r.work.open_learning._new_verified_gap(original, failure, heldout_only, 'lab')
        for parked in ('WAITING', 'RUNNING', 'UNKNOWN', 'CANCELLED'):
            assert not r.work.open_learning._new_verified_gap(
                {**original, 'state':parked}, failure, spec, 'lab')
        # The actual recovery entry should not reinstate a suspended method on
        # the old evidence just because practice labels or duplicate rows change.
        initial = number_learning()
        renamed = initial.practice[0].model_copy(update={'case_id':'renamed-practice', 'context':'relabeled'})
        duplicate = renamed.model_copy(update={'case_id':'duplicate-practice'})
        r.work.configure_open_learning((initial.model_copy(update={'practice':(renamed, duplicate)}),))
        send(r, 'check-relabeled-practice', (source,), reflection_experience_id=failure['experience_id'], task_class='numbers')
        r.drain(32)
        assert len(jobs(r)) == 1 and r.work.open_learning.strategy('numbers', 'lab') is None
        r.work.configure_open_learning((spec,))
        # Self-originated reflection: no user command or provider call.
        send(r, 'checked-new-failure', (source,), reflection_experience_id=failure['experience_id'], task_class='numbers')
        r.drain(32)
        assert len(jobs(r)) == 2, 'A finished old learning job must not swallow a later checked gap'
        renewed = dict(jobs(r)[-1]); learned = body(r, renewed)
        assert renewed['state'] == 'DONE'
        assert not r.work.open_learning._new_verified_gap(renewed, failure, spec, 'lab')
        assert learned['previous_work_id'] == original['job_id']
        assert learned['reconsidered_experience_id'] == failure['experience_id']
        assert learned['selected_method'] == 'SORT'
        assert learned['results']['BASELINE']['passed'] == 0
        assert learned['results']['EVALUATE']['all_passed'] and learned['results']['TRANSFER']['all_passed']
        assert r.store.one('lessons', old_lesson)['state'] == 'SUSPENDED'
        # Repeated reflection and replay do not re-run a learning experiment.
        send(r, 'repeat-gap-review', (source,), reflection_experience_id=failure['experience_id'], task_class='numbers')
        r.drain(24)
        assert len(jobs(r)) == 2
        current_lesson = learned['lesson_id']
        # Qualification is not yet evidence that a later real task reused it.
        assert project_need(r.store, 'numbers', scope='lab', privacy_classes=('PERSONAL',)).state=='OPEN'
    with runtime(path, clock) as r:
        r.work.configure_open_learning((ordering_spec(),))
        assert r.identity_id == identity
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'SORT'
        later = objective('unseen.later', method='NUMERIC_SUM', expected=[-2, 8, 11])
        port = configure(r, tmp_path/'later-world'/'state.fixture.json', (later,))
        port.seed_observation(later.operators[0].resource, [11, -2, 8])
        send(r, 'independent-later-task', (cue(r, later),), task_class='numbers'); result = r.step()
        assert result['cycle'].judgment.selected_method == 'SORT'
        advance(r, 6)
        assert port._load()['resources'][later.operators[-1].resource]['data'] == [-2, 8, 11]
        assert r.store.one('lessons', current_lesson)['state'] == 'ACTIVE'
        assert len(jobs(r)) == 2 and not r.store.all('cognitive_requests')
        latest = json.loads(r.store.db.execute("SELECT data_json FROM events WHERE kind='living.goal_step_completed' ORDER BY seq DESC LIMIT 1").fetchone()[0])['data']
        case = LearningCase(case_id='later-realization', context='different-sensor', data=[11, -2, 8], expected=[-2, 8, 11])
        text = json.dumps({'strategy_episode': {'episode_key':'later-realization', 'lesson_id':current_lesson,
            'case':case.model_dump(mode='json')}})
        memory = MemoryService(r.store)
        eid = memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.renewal',
            source_reference='verified-later-effect', source_kind='SYSTEM_VERIFICATION'), text=text,
            privacy_class='PERSONAL', observed_time_us=r.clock.utc_now_us()))
        observation = memory.add(MemoryCandidate(entity_id='synthetic-person', scope='lab',
            memory_type=MemoryType.EPISODIC, epistemic_kind='OBSERVATION', source_evidence_id=eid,
            text=text, derived_from=(latest['memory_id'],)))
        EpisodeLearning(r.store, r.authority, scopes=('lab',), privacy_classes=('PERSONAL',)).assess(
            current_lesson, observation, authority=r.authority)
        after = reconsider(r, 'settled-after-later-use', failure['result_memory_id'])
        assert after.experience_need.state=='SETTLED' and after.intention.behavior=='WATCH'
        # Privacy withdrawal removes support on restart as well as immediately.
        MemoryService(r.store, r.authority).forget(failure['result_memory_id'], r.authority)
        assert r.work.open_learning.strategy('numbers', 'lab') is None
    with runtime(path, clock) as r:
        r.work.configure_open_learning((ordering_spec(),))
        assert r.work.open_learning.strategy('numbers', 'lab') is None
        assert len(jobs(r)) == 2 and r.identity_id == identity
    record_property('growth_evidence', json.dumps({'before': 'sum cannot produce ordered readings',
        'experience': 'independently checked new task failure', 'after': 'heldout/transfer and new task sorted correctly',
        'restart_preserved': True, 'real_model_swap': 'NOT_RUN', 'provider_calls': 0,
        'scope': 'SYNTHETIC_WORLD_NOT_LIVE_COMPANIONSHIP', 'withdrawal': 'INVALIDATES_LESSON'}))
