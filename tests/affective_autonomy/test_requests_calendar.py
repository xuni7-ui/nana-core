from datetime import datetime,timezone
import json
import pytest
from nana_core.contracts import CoreError
from nana_core.clock import parse_utc
from nana_core.continuity.autonomy.contracts import PositiveRequest
from nana_core.continuity.autonomy.requests import RequestCommitmentService
from nana_core.continuity.recurrence import RecurrenceSpec
from nana_core.continuity.commitments import CommitmentService
from nana_core.presence import NanaRuntime,RuntimeConfig
from nana_core.presence.contracts import HOUR,DAY
from .conftest import event


def test_background_checks_are_not_displaced_by_undated_commitments_or_unblocked_projects(subject):
    from nana_core.continuity.commitments import CommitmentCandidate
    from nana_core.continuity.projects import ProjectContent, ProjectService
    from nana_core.presence.fixtures import memory

    original = subject
    path, clock = original.store.path, original.clock
    original.store.close()
    original.store.close = lambda: None
    config = RuntimeConfig(schema_target=9, scopes=('lab',), entity_id='person-a')
    with NanaRuntime(path, config, clock=clock) as runtime:
        source = memory(runtime, 'attention-scale', 'Synthetic agreed work and supported project state')
        commitments = CommitmentService(runtime.store, runtime.authority)
        projects = ProjectService(runtime.store, runtime.authority)

        def adopt(description, **timing):
            item = commitments.propose(CommitmentCandidate(
                entity_id='person-a', scope='lab', description=description,
                support_memory_ids=(source,), **timing,
            ))
            commitments.transition(item, 'ADOPTED', expected_revision=1, authority=runtime.authority)
            return item

        def project(item, blockers=()):
            projects.save(
                project_id=item, entity_id='person-a', scope='lab',
                content=ProjectContent(goal='Synthetic scope', current_state='Work in progress',
                                       blockers=blockers),
                source_memory_ids=(source,), expected_revision=0, authority=runtime.authority,
            )

        project('synthetic-blocked', blockers=('Awaiting a source',))
        clock.advance(1_000_000)
        for index in range(65):
            adopt(f'Synthetic undated commitment {index}')
            project(f'synthetic-ready-{index}')
        due = adopt('Synthetic one-time review', due_at_us=runtime.clock.utc_now_us())
        daily = adopt('Synthetic daily review', recurrence=RecurrenceSpec(timezone='UTC', hour=1, minute=0))

        runtime.refresh_attention()
        runtime.step()
        sources = {}
        for row in runtime.store.all('runtime_schedules'):
            payload = json.loads(row['template_json'])
            event = payload.get('event', payload)
            cause = event['causes'][0]
            if cause['kind'] in {'COMMITMENT', 'PROJECT'}:
                sources[cause['reference_id']] = row['schedule_kind']
        assert sources == {due: 'CONDITION', daily: 'CALENDAR', 'synthetic-blocked': 'CONDITION'}
        assert not runtime.store.all('actions')
        assert commitments.get(due).state == 'ADOPTED'
        identity = runtime.identity_id
        schedule_ids = {row['schedule_id'] for row in runtime.store.all('runtime_schedules')}

    with NanaRuntime(path, config, clock=clock) as reopened:
        assert reopened.identity_id == identity
        reopened.refresh_attention()
        reopened.step()
        assert {row['schedule_id'] for row in reopened.store.all('runtime_schedules')} == schedule_ids
        assert not reopened.store.all('actions')


@pytest.mark.parametrize("kind", ["deadline", "calendar", "project"])
def test_existing_schedules_leave_attention_slots_for_later_sources(subject, kind):
    from nana_core.continuity.commitments import CommitmentCandidate
    from nana_core.continuity.projects import ProjectContent, ProjectService
    from nana_core.presence.fixtures import memory

    path, clock = subject.store.path, subject.clock
    subject.store.close()
    subject.store.close = lambda: None
    config = RuntimeConfig(schema_target=9, scopes=("lab",), entity_id="person-a")

    def scheduled(runtime):
        result = {}
        for row in runtime.store.all("runtime_schedules"):
            payload = json.loads(row["template_json"])
            cause = payload.get("event", payload)["causes"][0]
            if cause["kind"] in {"COMMITMENT", "PROJECT"}:
                result[cause["reference_id"]] = row["schedule_id"]
        return result

    with NanaRuntime(path, config, clock=clock) as runtime:
        source = memory(runtime, "scheduling-cap", "Synthetic support for the checks")
        promises = CommitmentService(runtime.store, runtime.authority)
        projects = ProjectService(runtime.store, runtime.authority)
        source_ids = []
        for index in range(65):
            if kind == "project":
                item = f"synthetic-blocked-{index}"
                projects.save(project_id=item, entity_id="person-a", scope="lab",
                              content=ProjectContent(goal="Synthetic goal", current_state="Started",
                                                     blockers=("Waiting on evidence",)),
                              source_memory_ids=(source,), expected_revision=0, authority=runtime.authority)
            else:
                timing = ({"recurrence": RecurrenceSpec(timezone="UTC", hour=1, minute=0)}
                          if kind == "calendar" else {"due_at_us": runtime.clock.utc_now_us() + HOUR})
                item = promises.propose(CommitmentCandidate(entity_id="person-a", scope="lab",
                            description=f"Synthetic {kind} {index}", support_memory_ids=(source,), **timing))
                promises.transition(item, "ADOPTED", expected_revision=1, authority=runtime.authority)
            source_ids.append(item)

        runtime.refresh_attention()
        runtime.step()
        first = scheduled(runtime)
        assert len(first) == 64
        identity = runtime.identity_id

    with NanaRuntime(path, config, clock=clock) as reopened:
        assert reopened.identity_id == identity
        reopened.refresh_attention()
        reopened.step()
        second = scheduled(reopened)
        assert set(second) == set(source_ids)
        assert all(second[ref] == key for ref, key in first.items())
        assert not reopened.store.all("actions")


def test_positive_request_propose_not_adopt_and_negotiate(subject):
 r=subject
 recurrence=RecurrenceSpec(timezone='UTC',hour=23,minute=0)
 c=r.subject.run(event(r,'request',positive_request=PositiveRequest(task_class='REMINDER',description='A fictional daily reminder',recurrence=recurrence)))
 assert c.request_decision.decision=='ACCEPT' and not r.store.all('commitments')
 app=RequestCommitmentService(r.store,r.authority)
 cid=app.materialize(c.cycle_id)
 assert app.materialize(c.cycle_id)==cid
 assert len(r.store.all('commitments'))==1 and app.commitments.get(cid).state=='PROPOSED'
 assert not r.store.all('runtime_schedules') and not r.store.all('grants')
 n=r.subject.run(event(r,'negotiate',positive_request=PositiveRequest(task_class='CONTACT',description='A fictional contact request')))
 assert n.request_decision.decision=='NEGOTIATE' and n.social_proposal
 assert app.materialize(n.cycle_id) is None


def test_daily_calendar_dst_gap_fold_and_coalescing(subject):
 gap=RecurrenceSpec(timezone='America/New_York',hour=2,minute=30)
 assert gap.next_after(parse_utc('2026-03-08T00:00:00Z'))==parse_utc('2026-03-08T07:00:00Z')
 early=RecurrenceSpec(timezone='America/New_York',hour=1,minute=30)
 late=early.model_copy(update={'fold':'LATEST'})
 assert early.next_after(parse_utc('2026-11-01T00:00:00Z'))==parse_utc('2026-11-01T05:30:00Z')
 assert late.next_after(parse_utc('2026-11-01T00:00:00Z'))==parse_utc('2026-11-01T06:30:00Z')
 assert early.next_after(parse_utc('2026-11-01T05:30:00Z'))==parse_utc('2026-11-02T06:30:00Z')
 r=subject;rec=RecurrenceSpec(timezone='UTC',hour=1,minute=0)
 c=r.subject.run(event(r,'daily',positive_request=PositiveRequest(task_class='REMINDER',description='Fictional check',recurrence=rec)))
 app=RequestCommitmentService(r.store,r.authority);cid=app.materialize(c.cycle_id)
 app.commitments.transition(cid,'ADOPTED',expected_revision=1,authority=r.authority)
 path=r.store.path;clock=r.clock;r.store.close()
 cfg=RuntimeConfig(schema_target=9,scopes=('lab',),entity_id='person-a',lease_us=3*HOUR,heartbeat_us=HOUR)
 try:
  with NanaRuntime(path,cfg,clock=clock) as rt:
   rt.drain()
   sid=next(x['schedule_id'] for x in rt.store.all('runtime_schedules') if x['schedule_kind']=='CALENDAR')
   # A 10-day absence coalesces to one occurrence in today's valid window.
   for _ in range(10*24+1):clock.advance(HOUR);rt.lease.heartbeat(force=True)
   rt.drain()
   calendar=rt.store.one('runtime_schedules',sid)
   assert calendar['occurrence']==1
   assert rt.store.one('runtime_queue',calendar['last_queue_id'])['state']=='DONE'
   assert not rt.store.all('actions') and not rt.store.all('grants')
   count=len(rt.store.all('subject_cycles'));rt.drain();assert len(rt.store.all('subject_cycles'))==count
  with NanaRuntime(path,cfg,clock=clock) as reopened:
   reopened.drain();assert reopened.store.one('runtime_schedules',sid)['occurrence']==1
 finally:
  # Fixture context owns its Store close; reopening this same object is not used.
  r.store.close=lambda:None
