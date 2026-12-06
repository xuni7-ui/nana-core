import json,os
from pathlib import Path
import pytest
from nana_core.contracts import CoreError
from nana_core.continuity.hands.host import OwnedApplication
from nana_core.continuity.hands.contracts import ApplicationTask
from nana_core.life.application import LifeApplication
from nana_core.continuity.records import RecordService
from nana_core.continuity.subject.growth_life import opportunities
from .conftest import initialize,until

def test_real_subject_outcome_learning_transfer_and_bounded_extension(tmp_path):
    with OwnedApplication(tmp_path/'target') as host:
        home=tmp_path/'life';initialize(home,host.profile)
        with LifeApplication(home,bootstrap_grant=True) as app:
            r=app.runtime;identity=r.identity_id;initial_grants=len(r.store.all('grants'))
            until(app,lambda:len(r.store.all('goals'))==8 and all(g['state'] in {'COMPLETED','FAILED'} for g in r.store.all('goals')))
            until(app,lambda:len(r.store.all('strategy_assessments'))>=4)
            events=[json.loads(x[0])['data'] for x in r.store.db.execute("SELECT data_json FROM events WHERE kind='living.goal_step_completed' AND json_extract(data_json,'$.data.operator_id')='apply' ORDER BY seq")]
            assert sum(x['quality'] for x in events)>=6 and sum(not x['quality'] for x in events)>=4
            assert any(e['outcome']=='FAILURE' for e in r.store.all('experiences'))
            assert all(x['state']=='DONE' for x in r.store.db.execute("SELECT state FROM jobs WHERE work_kind='LEARNING'"))
            assert len(r.store.db.execute("SELECT * FROM actions WHERE capability='world.skill' AND state='SUCCEEDED'").fetchall())==2
            lessons=r.store.all('lessons')
            hands_domains={'owned-document','owned-form'}
            hands_lessons=[row for row in lessons if row['task_class'] in hands_domains]
            assert {row['task_class'] for row in hands_lessons}==hands_domains
            assert all(row['state']=='SUSPENDED' for row in hands_lessons)
            # Background C can propose new learning strategies from these
            # outcomes. They have not gone through independent review here.
            assert all(row['task_class']=='learning.strategy' and row['state']=='CANDIDATE'
                       for row in lessons if row['task_class'] not in hands_domains)
            assert (Path(host.target.workspace)/'document-baseline.txt').read_text()=='A verified note'
            assert (Path(host.target.workspace)/'document-transfer.txt').read_text()=='Meeting agenda'
            for key in ['form-baseline','form-transfer','form-batch-gap','form-batch-transfer']:
                state=app.work.port.peek(key)['state'];t=app.work.port.tasks[key]
                assert state['submitted'] and all(state['values'][k]==v for k,v in t.wanted.items())
            assert len(r.store.all('grants'))==initial_grants and r.identity_id==identity
            assert not r.store.all('cognitive_requests') and not list(r.store.db.execute('PRAGMA foreign_key_check'))
            board=app.board();assert board['derived'] and board['external_outcomes'] and board['skills']
            assert board['target_scope']['kind']=='OWNED_DEV_APPLICATION_PROCESS'
            assert len({a['idempotency_key'] for a in r.store.all('actions')})==len(r.store.all('actions'))
            # Withdrawal is causal; neither a projection nor source profile restores support.
            skill=app.work.skills.active_skill();parents=RecordService(r.store).support(skill)
            count=len(r.store.all('actions'));app.forget(parents[0]);assert app.work.skills.active_skill() is None
            import time
            for _ in range(30):app.tick();time.sleep(.02)
            assert len(r.store.all('actions'))==count
            assert not opportunities(r.store,scope='project-work',privacy_classes=r.config.privacy_classes)
        with LifeApplication(home) as reopened:
            assert reopened.runtime.identity_id==identity and len(reopened.runtime.store.all('grants'))==initial_grants
            assert reopened.work.skills.active_skill() is None
            import time
            for _ in range(30):reopened.tick();time.sleep(.02)
            assert len(reopened.runtime.store.all('actions'))==count


def test_successful_owned_write_only_credits_unseen_learning_input(tmp_path):
    from nana_core.continuity.hands.service import specifications
    from nana_core.continuity.subject.growth_life import project

    document_spec = next(spec for spec in specifications() if spec.domain == 'owned-document')
    known = ApplicationTask.model_validate_json(json.dumps(document_spec.transfer[0].data['task']))
    repeated = known.model_copy(update={'task_id': 'meeting-copy', 'context': 'new-folder'})
    later = known.model_copy(update={'task_id': 'new-note', 'wanted': 'New archive note', 'context': 'archive'})
    first = ApplicationTask(task_id='first-note', kind='DOCUMENT', initial='Stale: ',
                            wanted='Fix this note', context='notes')

    with OwnedApplication(tmp_path / 'target', tasks=(first, repeated, later)) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        with LifeApplication(home, bootstrap_grant=True) as app:
            runtime = app.runtime
            until(app, lambda: runtime.work.open_learning.strategy('owned-document', 'project-work') is not None)
            identity = runtime.identity_id
        with LifeApplication(home) as app:
            runtime = app.runtime
            assert runtime.identity_id == identity
            until(app, lambda: (goal := app.work.goal_for(later.task_id)) and goal['state'] == 'COMPLETED')
            until(app, lambda: bool(runtime.store.all('strategy_assessments')))
            assert app.work.goal_for(repeated.task_id)['state'] == 'COMPLETED'
            for task in (repeated, later):
                assert (Path(host.target.workspace) / (task.task_id + '.txt')).read_text() == task.wanted
            records = RecordService(runtime.store)
            assessments = runtime.store.all('strategy_assessments')
            cases = [records.read(row['record_id'])['payload']['episode']['case']['data']['task']['task_id']
                     for row in assessments]
            assert cases == [later.task_id]
            assert project(runtime.store, assessments[0]['assessment_id'], scope='project-work',
                           privacy_classes=('PROJECT',))
            assert app.work.assess_later_use() is None
            assert not runtime.store.all('cognitive_requests')


def test_owned_document_lesson_survives_unrelated_form_training_withdrawal(tmp_path):
    from nana_core.continuity.hands.service import specifications
    from nana_core.storage import digest

    tasks = (
        ApplicationTask(task_id='doc-first', kind='DOCUMENT', initial='Obsolete: ', wanted='New note', context='notes'),
        ApplicationTask(task_id='form-first', kind='FORM', fields=('other', 'label'), wanted={'label': 'green'},
                        context='settings'),
        ApplicationTask(task_id='doc-later', kind='DOCUMENT', initial='Draft: ', wanted='Method persists',
                        context='research'),
    )
    with OwnedApplication(tmp_path / 'target', tasks=tasks) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        with LifeApplication(home, bootstrap_grant=True) as app:
            r = app.runtime
            identity = r.identity_id
            until(app, lambda: all(r.work.open_learning.strategy(domain, 'project-work')
                                   for domain in ('owned-document', 'owned-form')))
            document_lesson = r.work.open_learning.strategy('owned-document', 'project-work')
            assert document_lesson[1] == 'HANDS_REPLACE'
            form_spec = next(spec for spec in specifications() if spec.domain == 'owned-form')
            key = 'owned-learning-input:' + digest(form_spec.practice[0].data)
            source, = r.store.db.execute(
                "SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
                "WHERE e.source_namespace='recorded.project.material' AND e.source_reference=? AND m.lifecycle='ACTIVE'",
                (key,),
            ).fetchone()
            app.forget(source)
            assert r.work.open_learning.strategy('owned-form', 'project-work') is None
            assert r.work.open_learning.strategy('owned-document', 'project-work') == document_lesson
            assert app.work.goal_for('doc-later') is None

        with LifeApplication(home) as app:
            r = app.runtime
            assert r.identity_id == identity
            assert r.store.one('memories', source)['lifecycle'] == 'DELETED'
            assert r.work.open_learning.strategy('owned-document', 'project-work') == document_lesson
            assert [option.domain for option in r.work.open_learning.program_options(
                scope='project-work', privacy_classes=('PROJECT',)
            )] == ['owned-document']
            until(app, lambda: (goal := app.work.goal_for('doc-later')) and goal['state'] == 'COMPLETED')
            assert (Path(host.target.workspace) / 'doc-later.txt').read_text() == 'Method persists'
            assert not r.store.all('cognitive_requests')


def test_owned_failure_without_a_course_does_not_hold_up_an_independent_task(tmp_path):
    from nana_core.continuity.hands.service import specifications
    from nana_core.storage import digest

    tasks = (
        ApplicationTask(task_id='wrong-form', kind='FORM', fields=('other', 'label'), wanted={'label': 'green'}),
        ApplicationTask(task_id='standalone-doc', kind='DOCUMENT', wanted='Independent work'),
    )
    with OwnedApplication(tmp_path / 'target', tasks=tasks) as host:
        home = tmp_path / 'life'
        initialize(home, host.profile, skills=False)
        with LifeApplication(home, bootstrap_grant=True) as app:
            spec = next(s for s in specifications() if s.domain == 'owned-form')
            source, = app.runtime.store.db.execute(
                "SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
                "WHERE e.source_namespace='recorded.project.material' AND e.source_reference=? AND m.lifecycle='ACTIVE'",
                ('owned-learning-input:' + digest(spec.practice[0].data),),
            ).fetchone()
            app.forget(source)
        with LifeApplication(home) as app:
            until(app, lambda: (goal := app.work.goal_for('wrong-form')) and goal['state'] == 'FAILED')
            until(app, lambda: (goal := app.work.goal_for('standalone-doc')) and goal['state'] == 'COMPLETED',
                  seconds=8)
            assert (Path(host.target.workspace) / 'standalone-doc.txt').read_text() == 'Independent work'
            assert not app.runtime.store.all('cognitive_requests')


def test_pause_revoke_and_target_identity_are_real_fences(tmp_path):
    task=ApplicationTask(task_id='only',kind='DOCUMENT',wanted='approved')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home,bootstrap_grant=True) as app:
            app.pause();before=app.work.port.peek('only')['state'];[app.tick() for _ in range(3)]
            assert app.work.port.peek('only')['state']==before and not app.runtime.store.all('actions')
            app.pause(False);app.revoke()
            until(app,lambda:bool(app.runtime.store.db.execute("SELECT 1 FROM actions WHERE state='BLOCKED'").fetchone()))
            assert app.work.port.peek('only')['state']==before
            assert any(i['state']=='PENDING' for i in app.runtime.store.all('subject_intentions'))
            with pytest.raises(CoreError):
                app.work.port.target=app.work.port.target.model_copy(update={'process_start':'invalid'})
                app.work.port.assert_owned()


def test_overlapping_task_names_keep_opportunity_source_bound_to_exact_task(tmp_path):
    tasks=(ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='first'),
           ApplicationTask(task_id='doc-next',kind='DOCUMENT',wanted='second'))
    with OwnedApplication(tmp_path/'target',tasks=tasks) as host:
        home=tmp_path/'life';initialize(home,host.profile,skills=False)
        with LifeApplication(home) as app:
            offered=app.work.offer(app.work.objects['doc-next'])
            source=RecordService(app.runtime.store).memory.read(offered['source_memory_id'])
            assert json.loads(source['text'])['task']['task_id']=='doc-next'
            assert not app.runtime.store.all('actions')


def test_failed_owned_effect_does_not_credit_a_successful_method_replay(tmp_path, monkeypatch):
    from nana_core.continuity.hands import port

    tasks = (
        ApplicationTask(task_id='base', kind='DOCUMENT', initial='Old: ', wanted='Learn to replace', context='notes'),
        ApplicationTask(task_id='wrong', kind='DOCUMENT', initial='Draft: ', wanted='Agenda', context='calendar'),
        ApplicationTask(task_id='later', kind='DOCUMENT', initial='Obsolete: ', wanted='Outline', context='research'),
    )
    prepare = port.transform

    def wrong_preparation(method, source):
        if method == 'HANDS_REPLACE' and source['task']['task_id'] == 'wrong':
            return prepare('HANDS_APPEND', source)
        return prepare(method, source)

    monkeypatch.setattr(port, 'transform', wrong_preparation)
    with OwnedApplication(tmp_path/'target', tasks=tasks) as host:
        home = tmp_path/'life'
        initialize(home, host.profile, skills=False)
        with LifeApplication(home, bootstrap_grant=True) as app:
            r = app.runtime
            until(app, lambda: (app.work.goal_for('later') or {}).get('state') == 'COMPLETED')
            until(app, lambda: bool(r.store.db.execute(
                "SELECT 1 FROM strategy_assessments s JOIN continuity_records c ON c.record_id=s.record_id "
                "JOIN artifacts a ON a.artifact_id=c.payload_artifact_id "
                "WHERE json_extract(CAST(a.payload AS TEXT),'$.episode.case.data.task.task_id')='later'"
            ).fetchone()))
            assert (Path(host.target.workspace)/'wrong.txt').read_text() == 'Draft: Agenda'
            assert app.work.goal_for('wrong')['state'] == 'FAILED'
            assert (Path(host.target.workspace)/'later.txt').read_text() == 'Outline'
            assessed = [RecordService(r.store).read(row['record_id'])['payload']['episode']['case']['data']['task']['task_id']
                        for row in r.store.all('strategy_assessments')]
            assert assessed == ['later']
            assert next(row for row in r.store.all('lessons') if row['task_class'] == 'owned-document')['state'] == 'ACTIVE'
            assert app.work.assess_later_use() is None
            mismatches = r.store.db.execute("SELECT source_key FROM events WHERE source_namespace='world.execution-mismatch'").fetchall()
            assert len(mismatches) == 1
            assert r.store.one('actions', mismatches[0][0])['goal_id'] == app.work.goal_for('wrong')['goal_id']


def test_target_rejects_reserved_derived_objective_name_collision(tmp_path):
    task=ApplicationTask(task_id='doc',kind='DOCUMENT',wanted='finite')
    with OwnedApplication(tmp_path/'target',tasks=(task,)) as host:
        from nana_core.continuity.hands.contracts import OwnedTarget
        data=host.target.model_dump(mode='json')
        data['tasks'].append(ApplicationTask(task_id='doc-batch',kind='DOCUMENT',wanted='other').model_dump(mode='json'))
        with pytest.raises(ValueError,match='derived objective collision'):
            OwnedTarget.model_validate_json(json.dumps(data))
