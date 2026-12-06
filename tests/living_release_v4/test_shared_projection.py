import pytest

from nana_core.life.application import LifeApplication
from nana_core.life.surfaces import SurfaceBinding
from nana_core.continuity.hands.host import OwnedApplication
from nana_core.continuity.hands.contracts import ApplicationTask
from tests.cloud_life.conftest import initialize, until


def test_real_owned_outcome_original_c_candidate_projection_and_withdrawal(tmp_path):
    task = ApplicationTask(task_id='note', kind='DOCUMENT', wanted='finite')
    with OwnedApplication(tmp_path/'app', tasks=(task,)) as target:
        home=tmp_path/'life'
        initialize(home, owned_application_profile=str(target.profile),
            quiet_start_local_hour=0, quiet_end_local_hour=0,
            surface_bindings=(SurfaceBinding(binding_id='cloud.cli', platform='cloud.local',
                surface='chat.direct', adapter='shadow.local'),))
        with LifeApplication(home, bootstrap_grant=True) as app:
            until(app, lambda: bool(app.shared.candidates()))
            app.pause()
            candidate=app.shared.candidates()[0]
            app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
            offered=app.shared.opportunity()
            app.pause(False)
            until(app, lambda: app.runtime.store.one('runtime_queue',offered['queue_id'])['state']=='DONE')
            app.pause()
            app.shared.reconcile()
            view=app.shared.inbox(privacy=('PUBLIC','PROJECT'))
            assert view['coverage']=='ORIGINAL_C_APPROVED_CANDIDATES_ONLY'
            assert not view['external_delivery'] and len(view['items'])==1
            assert view['items'][0]['delivery']=='NONE' and view['items'][0]['source_memory_ids']
            assert app.shared.inbox(privacy=('PUBLIC',))['items']==[]
            assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items']==[]  # paused
            app.pause(False)
            hints=app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))
            assert hints['items']==[{'event_id':view['items'][0]['candidate_record_id'],'page':'home','kind':'SHARED_CANDIDATE_AVAILABLE'}]
            assert not hints['private_body_in_notification']
            assert app.shared.notification_inbox(privacy=('PUBLIC',))['items']==[]
            assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'),scope='other')['items']==[]
            app.presence('BUSY', privacy_classes=('PUBLIC','PROJECT'))
            assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items']==[]
            busy, = app.shared.inbox(privacy=('PUBLIC','PROJECT'))['items']
            assert busy['candidate_record_id']==view['items'][0]['candidate_record_id']
            assert busy['state']=='DEFER_BUSY'
            app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
            assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items']==hints['items']
            resumed, = app.shared.inbox(privacy=('PUBLIC','PROJECT'))['items']
            assert resumed['cycle_id']==busy['cycle_id'] and resumed['state']=='ELIGIBLE'
            app.forget(candidate['source_memory_ids'][0])
            assert app.shared.inbox(privacy=('PUBLIC','PROJECT'))['items']==[]
            assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items']==[]


@pytest.mark.parametrize('late_replay', [False, True], ids=['restricted-update', 'older-event-arrives-late'])
def test_new_unreadable_presence_cannot_reuse_older_availability_for_a_hint(tmp_path, monkeypatch, late_replay):
    from nana_core.contracts import CoreError
    from nana_core.continuity.contracts import EvidenceInput, MemoryCandidate, MemoryType, Provenance
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy, RecipientState
    from nana_core.continuity.subject import SubjectInput
    from nana_core.continuity.subject.growth_life import availability
    from nana_core.continuity.subject.opportunities import ConcernCue
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import SECOND
    from nana_core.storage import digest

    home = tmp_path / 'life'
    initialize(home, quiet_start_local_hour=0, quiet_end_local_hour=0)
    clock = VirtualClock()
    resource = 'synthetic://recipient/project-user'
    entity = 'project-user'
    scope = 'project-work'
    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        store = runtime.store
        memory = MemoryService(store, runtime.authority)

        def observe(key, text, predicate, *, event_time_us=None):
            evidence = memory.capture(EvidenceInput(
                provenance=Provenance(source_namespace='synthetic.shared-visibility',
                                      source_reference=key, source_kind='DIRECT_OBSERVATION'),
                text=text, privacy_class='PUBLIC', observed_time_us=clock.utc_now_us(), event_time_us=event_time_us,
            ))
            return memory.add(MemoryCandidate(entity_id=entity, scope=scope,
                memory_type=MemoryType.EPISODIC, epistemic_kind='OBSERVATION',
                source_evidence_id=evidence, text=text, predicate_key=predicate))

        def recipient(key, address, state):
            state = RecipientState(resource=address, entity_id=entity, availability=state,
                observed_at_us=clock.utc_now_us(), expires_at_us=clock.utc_now_us()+60*SECOND)
            return observe(key, state.model_dump_json(), 'recipient.'+digest(address)[:32],
                           event_time_us=state.observed_at_us)

        ready = recipient('visible-available', resource, 'AVAILABLE')
        cue = ConcernCue(cue_kind='DISCOVERY', topic_key='small-update', motivation_source='RELATIONSHIP',
                         possible_behaviors=('SOCIALIZE',), availability='AVAILABLE')
        mid = observe('public-wish', cue.model_dump_json(), 'concern.small-update')
        cycle = runtime.subject.run(SubjectInput(domain='DEVELOPMENT_MATERIAL',
            source_key='development.shared.public-wish', kind='WAKE', origin='SELF_WAKE',
            entity_id=entity, scope=scope, privacy_class='PUBLIC', observed_at_us=clock.utc_now_us(),
            source_memory_ids=(mid,)))
        assert cycle.intention.behavior == 'SOCIALIZE'
        gate = DeliveryAdmission(store, DeliveryPolicy(recipients=(resource,),
            quiet_start_utc_hour=0, quiet_end_utc_hour=0), scopes=(scope,), privacy_classes=('PUBLIC',))
        allowed = gate.assess(cycle, resource)
        assert allowed['recipient_memory_id'] == ready and gate.require(allowed['record_id'], resource)
        app.shared.reconcile()
        app.pause(False)
        expected = app.shared.notification_inbox(privacy=('PUBLIC',))['items']
        assert len(expected) == 1

        # An entity-wide readiness gate would lose this useful, independently
        # available route when another route is busy.
        recipient('other-route-busy', 'synthetic://recipient/other-route', 'BUSY')
        assert availability(store, entity, scope=scope, privacy_classes=('PUBLIC',))[0] == 'UNKNOWN'
        assert app.shared.notification_inbox(privacy=('PUBLIC',))['items'] == expected

        clock.advance(SECOND)
        hidden = app.presence('BUSY', privacy_classes=('PUBLIC','PROJECT'))['source_memory_id']
        assert store.one('memories', hidden)['privacy_class'] == 'PROJECT'
        if late_replay:
            previous = memory.read(ready)
            clock.advance(SECOND)
            delayed = observe('late-old-availability', previous['text'], previous['predicate_key'],
                              event_time_us=previous['event_time_us'])
            assert store.one('memories', delayed)['created_at_us'] > store.one('memories', hidden)['created_at_us']
        assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items'] == []
        withheld_artifact = store.one('memories', hidden)['payload_artifact_id']
        read_artifact = store.artifact

        def visible_artifact(artifact_id):
            assert artifact_id != withheld_artifact
            return read_artifact(artifact_id)

        with monkeypatch.context() as patch:
            patch.setattr(store, 'artifact', visible_artifact)
            projected = app.shared.notification_inbox(privacy=('PUBLIC',))
            assert projected['items'] == []
            assert projected['state'] == 'SILENT_UNAVAILABLE_BUSY_OR_QUIET'
            with pytest.raises(CoreError, match='DELIVERY_ADMISSION_STALE'):
                gate.require(allowed['record_id'], resource)
            blocked = gate.assess(cycle, resource)
            assert (blocked['result'], blocked['recipient_memory_id']) == ('UNKNOWN_AVAILABILITY', None)
        clock.advance(SECOND)
        app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
        assert app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items'] == expected
        assert app.shared.notification_inbox(privacy=('PUBLIC',))['items'] == []
        assert app.shared.inbox(privacy=('PUBLIC',))['items'][0]['cycle_id'] == cycle.cycle_id
        assert not store.all('actions') and not store.all('grants')
