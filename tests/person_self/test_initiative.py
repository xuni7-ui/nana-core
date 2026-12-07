from nana_core.continuity.subject import SubjectInput
from nana_core.life.application import LifeApplication
from nana_core.presence.contracts import Cause, RuntimeEvent, ScheduleSpec

from .test_continuity import propose


def test_unfinished_topic_can_offer_original_c_once_without_delivery(app):
    propose(app,value='bounded project question',kind='UNFINISHED_TOPIC')
    app.presence('AVAILABLE')
    app.pause(False)
    offered=app.shared.opportunity()
    assert offered and offered['not_delivery']
    app.tick()
    store=app.runtime.store
    first=store.one('runtime_queue',offered['queue_id'])
    assert first['state']=='DONE' and first['cycle_id']
    event=store.one('subject_events',first['subject_event_id'])
    assert event['source_key'].startswith('local.unfinished.') and event['origin']=='SELF_WAKE'
    cue_id=app.runtime.queue.input(first).source_memory_ids[0]
    app.clock.advance(6_000_000)
    app.runtime.refresh_attention()
    app.tick()
    cycles=store.db.execute(
        "SELECT count(*) FROM runtime_queue q, json_each(q.cause_json) c "
        "WHERE json_extract(c.value, '$.reference_id')=? AND q.cycle_id IS NOT NULL", (cue_id,),
    ).fetchone()[0]
    assert cycles==1
    assert not store.db.execute(
        'SELECT * FROM runtime_schedules WHERE dedupe_key=?', ('memory-'+cue_id,),
    ).fetchone()
    assert app.shared.opportunity() is None
    assert not store.all('actions') and not store.all('grants')


def test_restored_generic_check_does_not_reconsider_an_offered_topic(app):
    propose(app,value='later project question',kind='UNFINISHED_TOPIC')
    app.presence('AVAILABLE')
    app.pause(False)
    offered=app.shared.opportunity()
    app.tick()
    runtime=app.runtime
    original=runtime.store.one('runtime_queue',offered['queue_id'])
    assert original['state']=='DONE' and original['cycle_id']
    source=runtime.queue.input(original)
    cue_id=source.source_memory_ids[0]
    due_at=app.clock.utc_now_us()+1_000_000
    event=RuntimeEvent(event_type='SELF_EVENT',trigger='SELF_TRIGGER',due_at_us=due_at,
        causes=(Cause(kind='MEMORY',reference_id=cue_id),),
        input=SubjectInput(source_key='synthetic.runtime.attention-template',kind='WAKE',
            origin='SELF_WAKE',entity_id=source.entity_id,scope=source.scope,
            privacy_class='PERSONAL',observed_at_us=app.clock.utc_now_us(),source_memory_ids=(cue_id,)))
    schedule_id=runtime.scheduler.add(ScheduleSpec(dedupe_key='memory-'+cue_id,
        kind='CONDITION',due_at_us=due_at,event=event))
    identity_id=runtime.identity_id
    app.close()

    with LifeApplication(app.home,clock=app.clock) as restored:
        app.clock.advance(6_000_000)
        restored.tick()
        store=restored.runtime.store
        schedule=store.one('runtime_schedules',schedule_id)
        duplicate=store.one('runtime_queue',schedule['last_queue_id'])
        assert duplicate['state']=='IGNORED'
        assert duplicate['outcome_code']=='UNFINISHED_TOPIC_ALREADY_OFFERED'
        assert duplicate['cycle_id'] is None
        assert restored.runtime.identity_id==identity_id
        assert store.one('runtime_queue',original['queue_id'])==original
        assert not store.all('actions') and not store.all('grants')


def test_busy_and_declined_topic_prevent_spontaneous_candidate(app):
    propose(app,value='later question',kind='UNFINISHED_TOPIC')
    app.presence('BUSY')
    assert app.shared.opportunity() is None
    app.clock.advance(6_000_000);app.presence('AVAILABLE')
    app.chat('这个话题先不聊了',privacy='PROJECT',topic='daily')
    assert app.shared.opportunity() is None
