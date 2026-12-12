import pytest,json
from nana_core.contracts import CoreError
from nana_core.continuity.open_agency.learning import LearningService,LearningSpec,LearningCase
from nana_core.continuity.subject.opportunities import ConcernCue
from nana_core.continuity.records import RecordService
from nana_core.continuity.learning import ExperienceService
from nana_core.continuity.world_loop.learning import EpisodeLearning
from .helpers import *

def number_learning():
    return LearningSpec(learning_key='learn.numbers',domain='numbers',baseline_method='NAIVE_SUM',hypotheses=('NUMERIC_SUM',),
        practice=(LearningCase(case_id='practice',context='warehouse',data=[1.25,2],expected=3.25),),
        evaluation=(LearningCase(case_id='evaluation',context='warehouse',data=[2.5,3.5],expected=6.),),
        transfer=(LearningCase(case_id='transfer',context='science',data=[.2,.3],expected=.5),))

def language_learning():
    return LearningSpec(learning_key='learn.words',domain='language',baseline_method='SPLIT_SPACE',hypotheses=('UNICODE_WORDS',),
        practice=(LearningCase(case_id='words-practice',context='captions',data='One\tTwo',expected=['One','Two']),),
        evaluation=(LearningCase(case_id='words-eval',context='captions',data='Hello\nworld',expected=['Hello','world']),),
        transfer=(LearningCase(case_id='words-transfer',context='notes',data='Ａ\u3000Ｂ',expected=['A','B']),))

def start_learning(r,spec,key='learn'):
    c=ConcernCue(cue_kind='OPEN_LOOP',motivation_source='CAPABILITY_GAP',topic_key=key,program_id=spec.learning_key,possible_behaviors=('LEARN',))
    mid=capture(r,key,c.model_dump_json(),predicate='concern.'+key)
    send(r,key,(mid,));r.drain(24)
    return mid

def test_project_qualification_rejects_a_heldout_copy_with_a_new_filename(tmp_path):
    from hashlib import sha256

    from nana_core.continuity.project_work.service import learning_spec

    def source(name, text):
        return {'filename': name, 'source': text, 'sha256': sha256(text.encode()).hexdigest()}

    practice = source('practice.py', 'class Nest:\n    def item(self):\n        return 1\n')
    heldout = {**practice, 'filename': 'heldout.py'}
    transfer = source('transfer.py', 'class Other:\n    def value(self):\n        return 2\n')
    with fresh(tmp_path/'s'/'self.db', schema_target=13) as runtime:
        spec = learning_spec(practice, heldout, transfer)
        runtime.work.configure_open_learning((spec,))
        start_learning(runtime, spec, key='alias-project-learning')
        job, = (job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING')
        assert job['state'] == 'CANCELLED' and job['cursor'] == 0
        assert not runtime.store.all('lessons') and not runtime.store.all('experiences')
        event = runtime.store.db.execute("SELECT data_json FROM events WHERE kind='open.learning_parked'").fetchone()
        assert json.loads(event[0])['data']['reason'] == 'LEARNING_INPUTS_OVERLAP'


def test_owned_qualification_rejects_practice_as_hidden_input_under_a_new_task_id(tmp_path):
    from nana_core.continuity.hands.service import independent_commands, specifications

    spec = next(spec for spec in specifications() if spec.domain == 'owned-document')
    practice = spec.practice[0].data
    alias = {'task': {**practice['task'], 'task_id': 'renamed-practice', 'context': 'other-folder'}, 'revision': 2}
    trial = spec.model_copy(update={'evaluation': (
        LearningCase(case_id='apparent-heldout', context='other-folder', data=alias,
                     expected=independent_commands(alias)),
    )})
    with fresh(tmp_path / 'subject.db', schema_target=13) as runtime:
        runtime.work.configure_open_learning((trial,))
        start_learning(runtime, trial, 'apparent-owned-hidden-input')
        job, = (row for row in runtime.store.all('jobs') if row['work_kind'] == 'LEARNING')
        assert (job['state'], job['cursor']) == ('CANCELLED', 0)
        assert not runtime.store.all('lessons') and not runtime.store.all('actions')
        event, = runtime.store.db.execute("SELECT data_json FROM events WHERE kind='open.learning_parked'").fetchall()
        assert json.loads(event[0])['data']['reason'] == 'LEARNING_INPUTS_OVERLAP'


@pytest.mark.parametrize('aliases', ['qualification', 'later'])
def test_project_revalidation_needs_distinct_contents(tmp_path, aliases):
    from hashlib import sha256

    from nana_core.continuity.project_work.port import expected_material
    from nana_core.continuity.project_work.service import learning_spec

    def source(name, class_name):
        text = f'class {class_name}:\n    def item(self):\n        return 1\n'
        return {'filename': name, 'source': text, 'sha256': sha256(text.encode()).hexdigest()}

    practice = source('practice.py', 'Practice')
    heldout = source('heldout.py', 'Heldout')
    transfer = source('transfer.py', 'Transfer')
    novel = source('new.py', 'Novel')
    with fresh(tmp_path/'s'/'self.db', schema_target=13) as runtime:
        spec = learning_spec(practice, heldout, transfer)
        runtime.work.configure_open_learning((spec,))
        start_learning(runtime, spec, key='distinct-project-revalidation')
        lesson, = runtime.store.all('lessons')
        lesson_id = lesson['lesson_id']
        review = EpisodeLearning(runtime.store, runtime.authority, scopes=('lab',), privacy_classes=('PERSONAL',))

        def assess(key, data, expected):
            case = LearningCase(case_id=key, context=key, data=data, expected=expected)
            episode = {'strategy_episode': {'episode_key': key, 'lesson_id': lesson_id, 'case': case.model_dump(mode='json')}}
            memory_id = capture(runtime, key, json.dumps(episode))
            review.assess(lesson_id, memory_id, authority=runtime.authority)
            return memory_id

        counter = assess('counter', novel, [])
        MemoryService(runtime.store, runtime.authority).set_lifecycle(counter, 'SUPPRESSED', runtime.authority)
        replay = practice if aliases == 'qualification' else novel
        for key, data in (('first-use', novel), ('alias', {**replay, 'filename': 'alias.py'})):
            assess(key, data, expected_material('PYTHON_API', data))
        with pytest.raises(CoreError, match='INDEPENDENT_REVALIDATION_REQUIRED'):
            review.revalidate(lesson_id, authority=runtime.authority)
        assert runtime.store.one('lessons', lesson_id)['state'] == 'SUSPENDED'

        second = source('second.py', 'TrulyDifferent')
        assess('second-use', second, expected_material('PYTHON_API', second))
        if aliases == 'later':
            for index in range(64):
                renamed = {**novel, 'filename': f'renamed-{index}.py'}
                assess(f'old-material-copy-{index}', renamed, expected_material('PYTHON_API', renamed))
        assert review.revalidate(lesson_id, authority=runtime.authority)['state'] == 'ACTIVE'
        event=runtime.store.db.execute("SELECT data_json FROM events WHERE kind='world.strategy_revalidated'").fetchone()
        support=json.loads(event[0])['data']['support_records']
        examples={review.records.read(rid)['payload']['episode']['case']['data']['source'] for rid in support}
        assert examples=={novel['source'],second['source']}


def test_owned_revalidation_requires_two_distinct_unseen_inputs(tmp_path):
    from nana_core.continuity.hands.service import independent_commands, specifications

    spec = next(spec for spec in specifications() if spec.domain == 'owned-document')
    original = spec.transfer[0].data

    def task(name, *, wanted=None, revision=1):
        data = {**original['task'], 'task_id': name, 'context': name}
        if wanted is not None:
            data['wanted'] = wanted
        return {'task': data, 'revision': revision}

    with fresh(tmp_path / 'subject.db', schema_target=13) as runtime:
        runtime.work.configure_open_learning((spec,))
        start_learning(runtime, spec, 'owned-method-qualification')
        lesson, = runtime.store.all('lessons')
        lesson_id = lesson['lesson_id']
        ExperienceService(runtime.store, runtime.authority).suspend(lesson_id, runtime.authority)
        review = EpisodeLearning(runtime.store, runtime.authority, scopes=('lab',), privacy_classes=('PERSONAL',))

        def assess(data):
            name = data['task']['task_id']
            case = LearningCase(case_id=name, context=name, data=data, expected=independent_commands(data))
            episode = {'episode_key': name, 'lesson_id': lesson_id, 'case': case.model_dump(mode='json')}
            source = capture(runtime, name, json.dumps({'strategy_episode': episode}))
            return runtime.store.one('strategy_assessments', review.assess(lesson_id, source,
                                                                          authority=runtime.authority))['record_id']

        assess(task('retitled-trial', revision=2))
        assess(task('new-note', wanted='New note'))
        assess(task('new-note-copy', wanted='New note', revision=3))
        with pytest.raises(CoreError, match='INDEPENDENT_REVALIDATION_REQUIRED'):
            review.revalidate(lesson_id, authority=runtime.authority)

        other = assess(task('other-note', wanted='Other note'))
        assert review.revalidate(lesson_id, authority=runtime.authority)['state'] == 'ACTIVE'
        event, = runtime.store.db.execute("SELECT data_json FROM events WHERE kind='world.strategy_revalidated'").fetchall()
        support = json.loads(event[0])['data']['support_records']
        assert other in support
        assert {review.records.read(record)['payload']['episode']['case']['data']['task']['wanted']
                for record in support} == {'New note', 'Other note'}


def test_learning_heldout_transfer_changes_actual_later_plan_and_judgment(tmp_path):
    with fresh(tmp_path/'s'/'self.db') as r:
        spec=number_learning();ls=LearningService(r.store,r.authority,(spec,),privacy_classes=('PERSONAL',),scopes=('lab',));r.work.open_learning=ls
        start_learning(r,spec)
        assert ls.strategy('numbers','lab')[1]=='NUMERIC_SUM'
        obj=objective(method='NAIVE_SUM');p=configure(r,tmp_path/'w'/'world.fixture.json',(obj,));r.work.agency.learning=ls
        p.seed_observation(obj.operators[0].resource,[1.2,2.3]);mid=cue(r,obj)
        send(r,'after-learning',(mid,),task_class='numbers');result=r.step()
        assert result['cycle'].judgment.selected_method=='NUMERIC_SUM'
        advance(r,6);assert r.store.all('goals')[0]['state']=='COMPLETED'
        work=r.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        data=RecordService(r.store).read(work['record_id'])['payload']
        assert data['results']['BASELINE']['passed']==0 and data['results']['TRANSFER']['all_passed']
        assert ls.monitor(data['lesson_id'],(LearningCase(case_id='regression',context='negative',data=[1,2],expected=99),),authority=r.authority)['all_passed'] is False
        assert ls.strategy('numbers','lab') is None


@pytest.mark.parametrize("background", ["other-domain", "wrong-step", "hidden-lesson"])
def test_old_unrelated_failures_do_not_hide_a_goal_with_fresh_learning(tmp_path, background):
    spec = number_learning()
    earlier = []
    for index in range(16):
        if background == 'wrong-step':
            old = objective(f'archive.old{index}')
            inspect, compute, publish = old.operators
            # This failure comes from publishing the observation, not from
            # the independently successful, learnable compute step.
            publish = publish.model_copy(update={'args': {'input_from': 'inspect'}})
            old = old.model_copy(update={'operators': (inspect, compute, publish)})
        else:
            domain = 'unrelated' if background == 'other-domain' else 'numbers'
            old = objective(f'archive.old{index}', method='NAIVE_SUM', task_domain=domain)
        earlier.append(old)
    actionable = objective('archive.actionable', method='NAIVE_SUM')

    with fresh(tmp_path/'state'/'self.db') as runtime:
        port = configure(runtime, tmp_path/'world'/'pending.fixture.json', (*earlier, actionable))
        runtime.work.configure_open_learning((spec,))
        for obj in (*earlier, actionable):
            port.seed_observation(obj.operators[0].resource, [1.2, 2.3])
            if background == 'hidden-lesson' and obj != actionable:
                cue_body = ConcernCue(cue_kind='OPEN_LOOP', motivation_source=obj.motivation_source,
                    topic_key=obj.objective_id, program_id=obj.objective_id)
                source = capture(runtime, obj.objective_id, cue_body.model_dump_json(),
                    predicate='concern.'+obj.objective_id, privacy='PUBLIC')
                send(runtime, obj.objective_id, (source,), privacy_class='PUBLIC')
            else:
                send(runtime, obj.objective_id, (cue(runtime, obj),))
            runtime.step()
            advance(runtime, 4)
        history = runtime.store.all('goals')
        assert len(history) == 17 and all(goal['state'] == 'FAILED' for goal in history)
        waiting_id, = runtime.store.db.execute(
            'SELECT goal_id FROM actions WHERE resource=?', (actionable.operators[0].resource,),
        ).fetchone()
        untouched = {goal['goal_id']: goal for goal in history if goal['goal_id'] != waiting_id}
        if background == 'hidden-lesson':
            assert all(runtime.store.one('continuity_records', json.loads(goal['body_json'])['plan_record_id'])
                       ['privacy_class'] == 'PUBLIC' for goal in untouched.values())

        start_learning(runtime, spec, 'independent-numbers-course')
        assert runtime.work.open_learning.strategy('numbers', 'lab')[1] == 'NUMERIC_SUM'
        advance(runtime, 6)
        assert runtime.store.one('goals', waiting_id)['state'] == 'COMPLETED'
        assert port._load()['resources'][actionable.operators[2].resource]['data'] == 3.5
        assert all(runtime.store.one('goals', gid) == goal for gid, goal in untouched.items())
        assert len(runtime.store.db.execute(
            "SELECT 1 FROM events WHERE kind='open.goal_replanned'"
        ).fetchall()) == 1


def test_passing_holdouts_cannot_qualify_a_method_with_a_known_practice_failure(tmp_path):
    spec = LearningSpec(learning_key='learn.receipt-words', domain='receipt-words', baseline_method='IDENTITY',
        hypotheses=('SPLIT_SPACE',),
        practice=(LearningCase(case_id='tabbed', context='warehouse', data='one\ttwo', expected=['one', 'two']),),
        evaluation=(LearningCase(case_id='spaced', context='warehouse', data='five six', expected=['five', 'six']),),
        transfer=(LearningCase(case_id='transfer', context='receipts', data='red blue', expected=['red', 'blue']),))
    valid = spec.model_copy(update={'learning_key':'learn.receipt-words-valid', 'hypotheses':('UNICODE_WORDS',)})
    with fresh(tmp_path/'s'/'self.db', schema_target=13) as runtime:
        runtime.work.configure_open_learning((spec, valid))
        start_learning(runtime, spec, 'practice-contradiction')
        failed, = [job for job in runtime.store.all('jobs') if job['work_kind']=='LEARNING']
        results = RecordService(runtime.store).read(failed['record_id'])['payload']['results']
        assert not results['PRACTICE']['all_passed']
        assert results['EVALUATE']['all_passed'] and results['TRANSFER']['all_passed']
        assert failed['state']=='BLOCKED'
        assert runtime.work.open_learning.strategy(spec.domain, 'lab') is None
        assert not runtime.store.all('lessons')

        start_learning(runtime, valid, 'fully-supported-method')
        assert runtime.work.open_learning.strategy(spec.domain, 'lab')[1]=='UNICODE_WORDS'
        assert not runtime.store.all('cognitive_requests') and not runtime.store.all('actions')


@pytest.mark.parametrize('evidence', ['qualification_corpus', 'relabeled_input'])
def test_strategy_revalidation_requires_unseen_distinct_inputs(tmp_path, evidence, monkeypatch):
    spec = number_learning()
    with fresh(tmp_path/'s'/'self.db', schema_target=13) as r:
        r.work.configure_open_learning((spec,))
        start_learning(r, spec)
        lesson_id = r.store.all('lessons')[0]['lesson_id']
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'NUMERIC_SUM'
        review = EpisodeLearning(r.store, r.authority, scopes=('lab',), privacy_classes=('PERSONAL',))

        def assess(key, data, expected):
            case = LearningCase(case_id=key, context=key, data=data, expected=expected)
            body = {'strategy_episode': {
                'episode_key': key, 'lesson_id': lesson_id, 'case': case.model_dump(mode='json'),
            }}
            source = capture(r, key, json.dumps(body))
            return source, review.assess(lesson_id, source, authority=r.authority)

        counter, _ = assess('counterexample', [0.1, 0.2], 0.3)
        MemoryService(r.store, r.authority).set_lifecycle(counter, 'SUPPRESSED', r.authority)
        # Resolving a supplied lesson ID must not open its inaccessible trial.
        restricted = EpisodeLearning(r.store, r.authority, scopes=('lab',), privacy_classes=('PUBLIC',))
        with monkeypatch.context() as patch:
            def reject_artifact_read(artifact_id):
                pytest.fail(f'Opened an inaccessible artifact during revalidation: {artifact_id}')

            patch.setattr(r.store, 'artifact', reject_artifact_read)
            with pytest.raises(CoreError, match='STRATEGY_SOURCE_RETIRED'):
                restricted.revalidate(lesson_id, authority=r.authority)
            with pytest.raises(CoreError, match='STRATEGY_REVIEW_UNAVAILABLE'):
                restricted.view(lesson_id)
            assert restricted.competition('numbers') == ()
        if evidence == 'qualification_corpus':
            for case in (*spec.practice, *spec.evaluation, *spec.transfer):
                assess(f'replay-{case.case_id}', case.data, case.expected)
        else:
            assess('novel-a', [12.5, 13], 25.5)
            _, first = assess('renamed-novel-a', [12.5, 13], 25.5)
        writes = r.store.db.total_changes
        with pytest.raises(CoreError, match='INDEPENDENT_REVALIDATION_REQUIRED'):
            review.revalidate(lesson_id, authority=r.authority)
        assert r.store.db.total_changes == writes
        assert r.work.open_learning.strategy('numbers', 'lab') is None

        if evidence == 'qualification_corpus':
            _, first = assess('novel-a', [12.5, 13], 25.5)
        second_source, second = assess('novel-b', [18, 23.5], 41.5)
        assert review.revalidate(lesson_id, authority=r.authority)['state'] == 'ACTIVE'
        event = r.store.db.execute(
            "SELECT data_json FROM events WHERE kind='world.strategy_revalidated' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        assert set(json.loads(event[0])['data']['support_records']) == {
            r.store.one('strategy_assessments', assessment)['record_id'] for assessment in (first, second)
        }
        assert r.work.open_learning.strategy('numbers', 'lab')[1] == 'NUMERIC_SUM'
        assert not r.store.all('cognitive_requests')

        if evidence == 'relabeled_input':
            obj=objective(method='NAIVE_SUM')
            world=configure(r,tmp_path/'world'/'effects.fixture.json',(obj,))
            world.seed_observation(obj.operators[0].resource,[1.2,2.3])
            send(r,'plans-with-revalidated-method',(cue(r,obj),),task_class='numbers')
            assert r.step()['cycle'].judgment.selected_method=='NUMERIC_SUM'
            goal,=r.store.all('goals')
            assert goal['state']=='ACTIVE' and not r.store.all('actions')
            MemoryService(r.store,r.authority).forget(second_source,r.authority)
            advance(r,5)
            assert r.store.one('goals',goal['goal_id'])['state']=='ABANDONED'
            assert not r.store.all('actions')

def test_private_lessons_do_not_hide_an_earlier_project_strategy(tmp_path):
    with fresh(tmp_path/'s'/'self.db') as r:
        original=number_learning()

        def qualify(spec,key,privacy):
            r.work.configure_open_learning((spec,))
            concern=ConcernCue(cue_kind='OPEN_LOOP',motivation_source='CAPABILITY_GAP',
                topic_key=key,program_id=spec.learning_key,possible_behaviors=('LEARN',))
            mid=capture(r,key,concern.model_dump_json(),predicate='concern.'+key,privacy=privacy)
            send(r,key,(mid,),privacy_class=privacy);r.drain(24)
            lesson=r.store.db.execute("SELECT record_id FROM lessons ORDER BY rowid DESC LIMIT 1").fetchone()
            assert lesson and RecordService(r.store).read(lesson[0])['privacy_class']==privacy
            return lesson[0]

        visible=qualify(original,'original-visible-method','PROJECT')
        reader=LearningService(r.store,r.authority,(),privacy_classes=('PROJECT',),scopes=('lab',))
        assert reader.strategy('numbers','lab')==(visible,'NUMERIC_SUM')
        for index in range(16):
            key=f'personal-method-{index}'
            qualify(original.model_copy(update={'learning_key':f'learn.{key}'}),key,'PERSONAL')
        assert len(r.store.all('lessons'))==17
        assert reader.strategy('numbers','lab')==(visible,'NUMERIC_SUM')
        source=RecordService(r.store).support(visible)[0]
        MemoryService(r.store,r.authority).forget(source,r.authority)
        assert reader.strategy('numbers','lab') is None
        assert not r.store.all('actions') and not r.store.all('grants')


@pytest.mark.parametrize('privacy', ('PROJECT', 'PERSONAL'))
def test_c_and_planner_use_learned_methods_within_the_current_tasks_privacy(tmp_path, privacy):
    with fresh(tmp_path / 's' / 'self.db', schema_target=13) as runtime:
        runtime.work.configure_open_learning((number_learning(),))
        start_learning(runtime, number_learning())
        lesson, = runtime.store.all('lessons')
        records = RecordService(runtime.store)
        assert records.read(lesson['record_id'])['privacy_class'] == 'PERSONAL'

        obj = objective(method='NAIVE_SUM')
        port = configure(runtime, tmp_path / 'w' / 'world.fixture.json', (obj,))
        port.seed_observation(obj.operators[0].resource, [1.2, 2.3])
        reason = ConcernCue(cue_kind='OPEN_LOOP', motivation_source=obj.motivation_source,
                            topic_key='private-method-boundary', program_id=obj.objective_id)
        source = capture(runtime, 'goal-source', reason.model_dump_json(),
                         predicate='concern.goal-source', privacy=privacy)
        send(runtime, 'goal', (source,), task_class='numbers', privacy_class=privacy)
        cycle = runtime.step()['cycle']
        goal, = runtime.store.all('goals')
        plan = records.read(json.loads(goal['body_json'])['plan_record_id'])
        step = next(step for step in plan['payload']['steps'] if step['capability'] == 'world.compute')
        actual = (cycle.judgment.selected_method, step['args']['method'], plan['privacy_class'],
                  lesson['record_id'] in plan['payload']['strategy_ids'])
        expected = (None, 'NAIVE_SUM', 'PROJECT', False) if privacy == 'PROJECT' else (
            'NUMERIC_SUM', 'NUMERIC_SUM', 'PERSONAL', True)
        assert actual == expected

        advance(runtime, 6)
        assert runtime.store.one('goals', goal['goal_id'])['state'] == (
            'FAILED' if privacy == 'PROJECT' else 'COMPLETED'
        )


def test_c_uses_the_independently_qualified_method_allowed_by_the_current_project(tmp_path):
    from hashlib import sha256

    from nana_core.continuity.project_work.documents import document_learning_spec

    def material(name, depth):
        source = '\n'.join(f"{'#' * level} {name} {level}" for level in range(1, depth + 1))
        return {'filename': name + '.md', 'source': source, 'sha256': sha256(source.encode()).hexdigest()}

    with fresh(tmp_path / 's' / 'self.db', schema_target=13) as runtime:
        lessons = {}
        for depth in (3, 2):
            spec = document_learning_spec(*(material(f'depth-{depth}-{split}', depth)
                                            for split in ('practice', 'heldout', 'transfer')))
            method = f'MD_OUTLINE_{depth}'
            spec = spec.model_copy(update={'learning_key': f'learn.outline-depth-{depth}',
                                           'hypotheses': (method,)})
            runtime.work.configure_open_learning((spec,))
            start_learning(runtime, spec, f'qualify-depth-{depth}')
            assert runtime.work.open_learning.strategy('markdown-outline', 'lab')[1] == method
            lessons[method] = runtime.store.all('lessons')[-1]['lesson_id']
        assert len(set(lessons.values())) == 2

        for allowed in ('MD_OUTLINE_3', 'MD_OUTLINE_2', 'MD_OUTLINE_4'):
            key = 'project-' + allowed.lower()
            constraint = capture(runtime, key, json.dumps({'allowed_methods': [allowed]}))
            send(runtime, key, task_class='markdown-outline', proposed_method='MD_OUTLINE_1',
                 constraint_memory_ids=(constraint,))
            cycle = runtime.step()['cycle']
            assert cycle.judgment.stance == 'ALTERNATIVE'
            assert cycle.judgment.selected_method == allowed
            assert cycle.judgment.lesson_ids == ((lessons[allowed],) if allowed in lessons else ())
            assert cycle.intention.kind == 'DISAGREE'
            pending = runtime.store.one('subject_intentions', cycle.intention_id)
            runtime.subject.transition_intention(cycle.intention_id, expected_revision=pending['revision'],
                                                 state='DROPPED')
        assert not runtime.store.all('actions') and not runtime.store.all('cognitive_requests')


def test_different_domain_and_timeout_does_not_advance_learning_cursor(tmp_path):
    with fresh(tmp_path/'s'/'self.db') as r:
        spec=language_learning();ls=LearningService(r.store,r.authority,(spec,),privacy_classes=('PERSONAL',),scopes=('lab',));r.work.open_learning=ls
        start_learning(r,spec,'words')
        assert ls.strategy('language','lab')[1]=='UNICODE_WORDS'
        work=r.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        assert work['state']=='DONE'
        lesson=r.store.all('lessons')[0]
        MemoryService(r.store,r.authority).forget(RecordService(r.store).support(lesson['record_id'])[0],r.authority)
        assert ls.strategy('language','lab') is None
    with fresh(tmp_path/'s2'/'self.db') as r:
        spec=number_learning()
        class Broken:
            def evaluate(self,*a):raise TimeoutError()
        ls=LearningService(r.store,r.authority,(spec,),privacy_classes=('PERSONAL',),scopes=('lab',),evaluator=Broken());r.work.open_learning=ls
        start_learning(r,spec)
        job=r.store.db.execute("SELECT * FROM jobs WHERE work_kind='LEARNING'").fetchone()
        assert job['cursor']==3 and job['state']=='UNKNOWN' and not r.store.all('lessons')

def test_incompatible_baseline_does_not_reserve_the_next_learning_slot(tmp_path):
    numbers = number_learning()
    mixed = numbers.model_copy(update={
        'evaluation': (numbers.evaluation[0].model_copy(update={'data': '2.5 + 3.5'}),),
    })
    words = language_learning()
    with fresh(tmp_path/'self.db', schema_target=13) as r:
        r.work.configure_open_learning((mixed, words), max_pending=1)
        start_learning(r, mixed, 'mixed-totals')
        job, = [j for j in r.store.all('jobs') if j['work_kind'] == 'LEARNING']
        assert job['state'] == 'BLOCKED' and job['cursor'] == 3
        event = r.store.db.execute(
            "SELECT data_json,source_namespace FROM events WHERE kind='open.learning_parked' "
            "AND json_extract(data_json,'$.data.work_id')=?", (job['job_id'],)
        ).fetchone()
        assert json.loads(event['data_json'])['data']['reason'] == 'LEARNING_BASELINE_INPUT_INAPPLICABLE'
        assert not event['source_namespace'] and not r.store.all('lessons')
        start_learning(r, words, 'separate-notes')
        assert r.work.open_learning.strategy('language', 'lab')[1] == 'UNICODE_WORDS'
        assert r.store.one('jobs', job['job_id']) == job
        assert not r.store.all('cognitive_requests')


def test_erased_unknown_learning_does_not_block_independent_course_after_restart(tmp_path):
    from nana_core.continuity.open_agency.learning import IndependentEvaluator

    numbers, words = number_learning(), language_learning()

    class OnlyNumbersTimeOut(IndependentEvaluator):
        def evaluate(self, method, cases):
            if method == 'NUMERIC_SUM' and cases == numbers.evaluation:
                raise TimeoutError()
            return super().evaluate(method, cases)

    db = tmp_path / 'subject' / 'self.db'
    with fresh(db, schema_target=13) as runtime:
        identity = runtime.identity_id
        runtime.work.configure_open_learning((numbers, words), max_pending=1, evaluator=OnlyNumbersTimeOut())
        source = start_learning(runtime, numbers, 'initial-numbers')
        unknown, = [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING']
        assert unknown['state'] == 'UNKNOWN'
        assert RecordService(runtime.store).read(unknown['record_id'])['payload']['stage'] == 'EVALUATE'

        start_learning(runtime, words, 'blocked-while-numbers-unresolved')
        assert [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING'] == [unknown]
        MemoryService(runtime.store, runtime.authority).forget(source, runtime.authority)
        assert runtime.store.one('continuity_records', unknown['record_id'])['lifecycle'] == 'DELETED'

    with fresh(db, schema_target=13) as runtime:
        assert runtime.identity_id == identity
        runtime.work.configure_open_learning((numbers, words), max_pending=1, evaluator=OnlyNumbersTimeOut())
        start_learning(runtime, words, 'new-language-concern')
        jobs = [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING']
        assert len(jobs) == 2
        assert next(job for job in jobs if job['job_id'] == unknown['job_id']) == unknown
        result, = (job for job in jobs if job['job_id'] != unknown['job_id'])
        assert result['state'] == 'DONE'
        qualification = RecordService(runtime.store).read(result['record_id'])['payload']
        assert qualification['spec']['learning_key'] == words.learning_key
        assert qualification['results']['EVALUATE']['all_passed'] and qualification['results']['TRANSFER']['all_passed']
        lesson, = runtime.store.all('lessons')
        assert lesson['task_class'] == 'language' and lesson['state'] == 'ACTIVE'
        assert not runtime.store.all('cognitive_requests') and not runtime.store.all('actions')


@pytest.mark.parametrize('reuse_course', [False, True], ids=['different-course', 'same-course'])
def test_corrected_unknown_source_cannot_block_a_new_learning_choice(tmp_path, reuse_course):
    from nana_core.continuity.open_agency.learning import IndependentEvaluator

    numbers, words = number_learning(), language_learning()

    class FirstEvaluationTimesOut(IndependentEvaluator):
        def __init__(self):
            self.attempts = 0

        def evaluate(self, method, cases):
            if method == 'NUMERIC_SUM' and cases == numbers.evaluation:
                self.attempts += 1
                if self.attempts == 1:
                    raise TimeoutError()
            return super().evaluate(method, cases)

    evaluator = FirstEvaluationTimesOut()
    path = tmp_path / 'subject' / 'self.db'

    def note(runtime, key, text, correction_of=None):
        memory = MemoryService(runtime.store)
        now = runtime.clock.utc_now_us()
        evidence = memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.project-note',
            source_reference=key, source_kind='USER_STATEMENT'), text=text, privacy_class='PERSONAL',
            observed_time_us=now, event_time_us=now))
        return memory.add(MemoryCandidate(entity_id='synthetic-person', scope='lab', memory_type=MemoryType.SEMANTIC,
            epistemic_kind='STATEMENT', source_evidence_id=evidence, text=text,
            predicate_key='synthetic.learning-basis', correction_of=correction_of))

    def learning_jobs(runtime):
        return [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING']

    with fresh(path, schema_target=13) as r:
        identity, clock = r.identity_id, r.clock.source
        r.work.configure_open_learning((numbers, words), max_pending=1, evaluator=evaluator)
        source = note(r, 'old-note', 'SYNTHETIC the total needs a fractional calculation.')
        cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP', topic_key='fractional-total',
                         program_id=numbers.learning_key, possible_behaviors=('LEARN',))
        concern = capture(r, 'initial-fractional-study', cue.model_dump_json(),
                          predicate='concern.fractional-total', derived=(source,))
        send(r, 'select-fractional-study', (concern,))
        r.drain(24)
        unknown, = learning_jobs(r)
        assert unknown['state'] == 'UNKNOWN' and evaluator.attempts == 1
        assert RecordService(r.store).read(unknown['record_id'])['payload']['stage'] == 'EVALUATE'

        start_learning(r, words, 'blocked-by-current-unknown')
        assert learning_jobs(r) == [unknown]
        clock.advance(SECOND)
        revised = note(r, 'corrected-note', 'SYNTHETIC the total was already checked.', correction_of=source)
        assert r.store.one('memories', source)['assessment'] == 'SUPERSEDED'
        assert r.store.one('continuity_records', unknown['record_id'])['lifecycle'] == 'ACTIVE'
        assert not RecordService(r.store).current_support(unknown['record_id'], read_payload=False)
        r.drain(12)
        assert learning_jobs(r) == [unknown] and evaluator.attempts == 1

    with fresh(path, clock, schema_target=13) as r:
        assert r.identity_id == identity
        assert MemoryService(r.store).read(revised)['correction_of'] == source
        r.work.configure_open_learning((numbers, words), max_pending=1, evaluator=evaluator)
        spec = numbers if reuse_course else words
        independent = start_learning(r, spec, 'independent-current-question')
        assert r.store.one('jobs', unknown['job_id']) == unknown
        new, = (job for job in learning_jobs(r) if job['job_id'] != unknown['job_id'])
        assert new['state'] == 'DONE'
        records = RecordService(r.store)
        body = records.read(new['record_id'])['payload']
        assert body['results']['EVALUATE']['all_passed'] and body['results']['TRANSFER']['all_passed']
        assert independent in records.support(new['record_id']) and source not in records.support(new['record_id'])
        lesson, = r.store.all('lessons')
        assert lesson['task_class'] == spec.domain and lesson['state'] == 'ACTIVE'
        assert evaluator.attempts == (2 if reuse_course else 1)
        assert not r.store.all('cognitive_requests') and not r.store.all('actions')


@pytest.mark.parametrize('input_rejected', [False, True], ids=['passing-input', 'unsupported-input'])
def test_correction_during_independent_transfer_does_not_credit_old_question(tmp_path, input_rejected):
    from nana_core.continuity.open_agency.learning import IndependentEvaluator
    from nana_core.continuity.open_life.meta_learning import TRANSFER_COUNTEREXAMPLE_NAMESPACE

    current_spec = number_learning()
    spec = current_spec
    if input_rejected:
        invalid = current_spec.transfer[0].model_copy(update={'data': '0.2 + 0.3'})
        spec = current_spec.model_copy(update={'transfer': (invalid,)})
    with fresh(tmp_path / 'subject' / 'self.db', schema_target=13) as runtime:
        memory = MemoryService(runtime.store)

        def question(key, text, *, correction_of=None):
            evidence = memory.capture(EvidenceInput(provenance=Provenance(source_namespace='synthetic.learning-question',
                source_reference=key, source_kind='USER_STATEMENT'), text=text, privacy_class='PERSONAL',
                observed_time_us=runtime.clock.utc_now_us(), event_time_us=runtime.clock.utc_now_us()))
            return memory.add(MemoryCandidate(entity_id='synthetic-person', scope='lab', memory_type=MemoryType.SEMANTIC,
                epistemic_kind='STATEMENT', source_evidence_id=evidence, text=text,
                predicate_key='synthetic.learning-question', correction_of=correction_of))

        original = question('original', 'SYNTHETIC Please study how this fractional total was calculated.')
        corrections = []

        class CorrectedDuringTransfer(IndependentEvaluator):
            def evaluate(self, method, cases):
                try:
                    return super().evaluate(method, cases)
                finally:
                    if cases == spec.transfer and not corrections:
                        runtime.clock.source.advance(SECOND)
                        try:
                            corrections.append(question('correction', 'SYNTHETIC Correction: the total was resolved. Cancel that study.',
                                                        correction_of=original))
                        except CoreError as error:
                            pytest.fail(f'Correction fixture failed: {error}')

        runtime.work.configure_open_learning((spec,), evaluator=CorrectedDuringTransfer())
        cue = ConcernCue(cue_kind='OPEN_LOOP', motivation_source='CAPABILITY_GAP', topic_key='study-fractional-total',
                         program_id=spec.learning_key, possible_behaviors=('LEARN',))
        source = capture(runtime, 'first-question', cue.model_dump_json(), predicate='concern.study-fractional-total',
                         derived=(original,))
        send(runtime, 'study-fractional-total', (source,))
        runtime.drain(24)
        assert len(corrections) == 1 and memory.read(corrections[0])['correction_of'] == original
        old, = [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING']
        assert old['state'] == 'CANCELLED'
        records = RecordService(runtime.store)
        body = records.read(old['record_id'])['payload']
        assert body['stage'] == 'TRANSFER' and 'TRANSFER' not in body['results']
        assert body['results']['EVALUATE']['all_passed'] and not runtime.store.all('lessons')
        assert not runtime.store.db.execute('SELECT 1 FROM events WHERE source_namespace=?',
                                            (TRANSFER_COUNTEREXAMPLE_NAMESPACE,)).fetchone()

        runtime.work.configure_open_learning((current_spec,))
        start_learning(runtime, current_spec, 'independent-current-study')
        new, = [job for job in runtime.store.all('jobs') if job['work_kind'] == 'LEARNING' and job['job_id'] != old['job_id']]
        assert new['state'] == 'DONE'
        assert records.read(new['record_id'])['payload']['results']['TRANSFER']['all_passed']
        lesson, = runtime.store.all('lessons')
        assert lesson['state'] == 'ACTIVE'
        assert not runtime.store.all('cognitive_requests') and not runtime.store.all('actions')


def test_verified_failure_selects_learning_then_runtime_replans_same_goal(tmp_path):
    with fresh(tmp_path/'s'/'self.db') as r:
        obj=objective(method='NAIVE_SUM');p=configure(r,tmp_path/'w'/'world.fixture.json',(obj,))
        p.seed_observation(obj.operators[0].resource,[1.2,2.3]);r.work.configure_open_learning((number_learning(),))
        mid=cue(r,obj);send(r,'failure-cause',(mid,));r.step();advance(r,4)
        goal=r.store.all('goals')[0];assert goal['state']=='FAILED'
        exp=r.store.all('experiences')[0]
        send(r,'reflect-failure',(mid,),reflection_experience_id=exp['experience_id'],task_class='numbers')
        r.drain(24);advance(r,12)
        goals=r.store.all('goals');assert len(goals)==1 and goals[0]['state']=='COMPLETED'
        assert any(e['kind']=='open.goal_replanned' for e in r.store.all('events'))
        # Old failure is retained even though a reviewed revision now succeeds.
        assert r.store.one('experiences',exp['experience_id'])['outcome']=='FAILURE'


@pytest.mark.parametrize('choice', ['REFLECT', 'REST', 'LEARN', 'UNBOUND'])
def test_verified_failure_preserves_reflection_or_exact_learning_choice(tmp_path, choice):
    from nana_core.continuity.cognition import AnalyticalFixturePort
    from nana_core.continuity.context import ContextPolicy

    first = number_learning()
    selected = first.model_copy(update={
        'learning_key': 'learn.receipt-totals',
        'practice': (LearningCase(case_id='receipt', context='shop', data=[0.75, 1.75], expected=2.5),),
        'evaluation': (LearningCase(case_id='invoice', context='office', data=[2.25, 2.25], expected=4.5),),
        'transfer': (LearningCase(case_id='parts', context='supplies', data=[4.25, 0.125], expected=4.375),),
    })
    distractor = language_learning()
    with fresh(tmp_path / 's' / 'self.db', schema_target=13) as r:
        obj = objective(method='NAIVE_SUM')
        port = configure(r, tmp_path / 'w' / 'world.fixture.json', (obj,))
        r.work.configure_open_learning((first, distractor, selected))
        port.seed_observation(obj.operators[0].resource, [1.2, 2.3])
        mid = cue(r, obj)
        send(r, 'failed-total', (mid,))
        r.step()
        advance(r, 4)
        assert r.store.all('goals')[0]['state'] == 'FAILED'
        failure = r.store.all('experiences')[0]
        assert failure['outcome'] == 'FAILURE'
        event = SubjectInput(source_key='synthetic.open.review-totals', kind='WAKE', origin='SELF_WAKE',
            entity_id='synthetic-person', scope='lab', privacy_class='PERSONAL', observed_at_us=r.clock.utc_now_us(),
            task_class='numbers', reflection_experience_id=failure['experience_id'])
        if choice == 'UNBOUND':
            cycle = r.subject.run(event)
            assert cycle.intention.behavior == 'REFLECT'
        else:
            class Review:
                descriptor = 'synthetic-reflection-choice'

                def propose(self, request):
                    proposal = json.loads(AnalyticalFixturePort().propose(request))
                    frame = next(json.loads(block['data_json']) for block in json.loads(request.context_json)['blocks']
                                 if block['kind'] == 'SUBJECT_APPRAISAL')
                    programs = {item['learning_key']:item for item in frame.get('learning_programs', ())}
                    assert set(programs) == {first.learning_key, selected.learning_key}
                    proposal['preferred_behavior'] = choice
                    proposal['proposed_operations'] = ['WAIT'] if choice == 'REST' else ['DRAFT']
                    if choice == 'LEARN':
                        option = programs[selected.learning_key]
                        proposal['learning_program_ref'] = {k:option[k] for k in ('learning_key','spec_digest')}
                    return json.dumps(proposal)

            policy = ContextPolicy(policy_id='synthetic-reflection', allowed_scopes=('lab',), readable_privacy=('PERSONAL',))
            cycle = r.subject.cognize(event, model=Review(), authority=r.authority, policy=policy)
            assert cycle.intention.behavior == choice
        selection = r.work.after_cycle(cycle, event)
        r.drain(24)
        jobs = [job for job in r.store.all('jobs') if job['work_kind'] == 'LEARNING']
        assert len(jobs) == int(choice == 'LEARN')
        if jobs:
            body = RecordService(r.store).read(jobs[0]['record_id'])['payload']
            assert jobs[0]['state'] == 'DONE' and body['spec']['learning_key'] == selected.learning_key
            assert body['cause'] == 'VERIFIED_FAILURE'
            assert body['results']['EVALUATE']['all_passed'] and body['results']['TRANSFER']['all_passed']
            assert r.work.after_cycle(r.subject.run(event), event) == selection
            assert len([job for job in r.store.all('jobs') if job['work_kind'] == 'LEARNING']) == 1
        assert r.store.one('experiences', failure['experience_id'])['outcome'] == 'FAILURE'


def test_monitored_strategy_suspension_fences_already_compiled_plan_before_action(tmp_path):
    with fresh(tmp_path/'s'/'self.db') as r:
        r.work.configure_open_learning((number_learning(),));start_learning(r,number_learning())
        obj=objective(method='NAIVE_SUM');port=configure(r,tmp_path/'w'/'world.fixture.json',(obj,));r.work.agency.learning=r.work.open_learning
        port.seed_observation(obj.operators[0].resource,[1.2,2.3]);mid=cue(r,obj);send(r,'compiled-before-regression',(mid,));r.step()
        lesson=r.store.all('lessons')[0]
        r.work.open_learning.monitor(lesson['lesson_id'],(LearningCase(case_id='changed-context',context='new-constraint',data=[1,2],expected=999),),authority=r.authority)
        advance(r,2)
        assert r.store.all('goals')[0]['state']=='BLOCKED' and not r.store.all('actions')


def test_subject_reads_lessons_only_for_current_task(tmp_path):
    with fresh(tmp_path / "self.db") as runtime:
        spec = number_learning()
        service = LearningService(
            runtime.store, runtime.authority, (spec,), privacy_classes=("PERSONAL",), scopes=("lab",)
        )
        runtime.work.open_learning = service
        start_learning(runtime, spec, "current-task-study")
        lesson, _ = service.strategy("numbers", "lab")
        everyday = SubjectInput(
            source_key="synthetic.open.everyday",
            kind="WAKE",
            origin="SELF_WAKE",
            entity_id="synthetic-person",
            scope="lab",
            observed_at_us=runtime.clock.utc_now_us(),
        )
        source = runtime.subject.ingress.ingest(everyday)
        statements = []
        runtime.store.db.set_trace_callback(statements.append)
        try:
            situation = runtime.subject.situation(everyday, source)
        finally:
            runtime.store.db.set_trace_callback(None)
        assert lesson not in situation.support_record_ids
        assert not any("FROM lessons" in sql for sql in statements)

        task = everyday.model_copy(update={"source_key": "synthetic.open.numbers", "task_class": "numbers"})
        task_source = runtime.subject.ingress.ingest(task)
        assert lesson in runtime.subject.situation(task, task_source).support_record_ids
