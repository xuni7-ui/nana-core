import pytest

from nana_core.life.application import LifeApplication
from nana_core.life.surfaces import SurfaceBinding
from nana_core.continuity.hands.host import OwnedApplication
from nana_core.continuity.hands.contracts import ApplicationTask
from tests.cloud_life.conftest import initialize, until


def test_shared_history_changes_c_choice_but_a_boundary_alone_does_not_prompt_sharing(tmp_path):
    from nana_core.continuity.autonomy.contracts import RelationshipDetails
    from nana_core.continuity.extensions import SurfaceEnvelope
    from nana_core.continuity.learning import ExperienceInput, ExperienceService
    from nana_core.continuity.memory import MemoryService
    from nana_core.continuity.project_work.service import capture
    from nana_core.continuity.surfaces import SurfaceIngress
    from nana_core.continuity.subject import PreferenceSignal, SubjectInput
    from nana_core.continuity.subject.context_fit import InteractionSignal
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import SECOND
    from nana_core.storage import digest

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=())
    clock = VirtualClock()
    scope, entity = 'project-work', 'project-user'
    with LifeApplication(home, clock=clock) as app:
        runtime = app.runtime
        store = runtime.store
        experience = ExperienceService(store, runtime.authority)

        def record_result(key):
            clock.advance(6 * SECOND)
            source = capture(runtime, 'context-'+key, {'activity': 'review the same type of outline'})
            result = capture(runtime, 'result-'+key, {'data': 'outline checked', 'origin': 'LOCAL_PROJECT_ACTION'},
                             kind='SYSTEM_VERIFICATION', parents=(source,))
            check = experience.verify_structured_result(result, digest('outline checked'), runtime.authority)
            return experience.record(ExperienceInput(scope=scope, task_class='markdown-outline',
                context_memory_ids=(source,), decision='Check the outline', result_memory_id=result,
                verification_memory_id=check))

        def process(offer):
            for _ in range(8):
                runtime.step()
                queue = store.one('runtime_queue', offer['queue_id'])
                if queue['state'] == 'DONE':
                    return runtime.subject.result(store.one('subject_cycles', queue['cycle_id']))
            pytest.fail('Original C did not process the shared opportunity')

        def next_choice(key, *, before_review=None):
            eid = record_result(key)
            offer = app.shared.opportunity()
            assert offer['shared_experience_opportunity'] == eid
            if before_review:
                before_review()
            return process(offer)

        def feedback(key, text, *, relationship_kind=None, signal=None, actor=entity, surface=None):
            event = SubjectInput(source_key='synthetic.share-feedback.'+key,
                kind='INTERACTION', origin='USER', entity_id=actor, scope=scope, privacy_class='PROJECT',
                observed_at_us=clock.utc_now_us(), text=text, relationship_kind=relationship_kind,
                relationship_details=RelationshipDetails(domain='interaction') if relationship_kind else None,
                interaction_signal=signal)
            return SurfaceIngress(runtime.subject).submit(surface, event) if surface else runtime.subject.run(event)

        assert next_choice('no-feedback').intention.behavior == 'STAY_SILENT'
        feedback('boundary', "Please don't invite me to late calls.", relationship_kind='BOUNDARY')
        assert next_choice('only-boundary').intention.behavior == 'STAY_SILENT'

        shared = feedback('history', 'We checked outlines together today.', relationship_kind='SHARED_HISTORY')
        history = store.one('subject_events', shared.event_id)['memory_id']
        chosen = next_choice('shared-history')
        assert chosen.intention.behavior == 'SOCIALIZE' and history in chosen.intention.source_ids
        app.shared.reconcile()
        item, = app.shared.inbox(privacy=('PROJECT',))['items']
        assert item['cycle_id'] == chosen.cycle_id and item['delivery'] == 'NONE'

        recovery_memories = []

        def observe_recovery_need():
            for n in range(2):
                cycle = runtime.subject.run(SubjectInput(source_key=f'synthetic.share-recovery.{n}',
                    kind='PLAY', origin='ENVIRONMENT', entity_id=entity, scope=scope, privacy_class='PROJECT',
                    observed_at_us=clock.utc_now_us(), text=f'SYNTHETIC needed quiet after activity {n}',
                    preference_signal=PreferenceSignal(topic='social_recovery_needed', direction='SUPPORT',
                        interpretation='SYNTHETIC ongoing need for social recovery')))
                recovery_memories.append(store.one('subject_events', cycle.event_id)['memory_id'])

        resting = next_choice('queued-before-recovery-need', before_review=observe_recovery_need)
        assert any(m.source == 'SOCIAL_QUIET' and m.source_ids for m in resting.motivations)
        assert (resting.intention.kind, resting.intention.behavior) == ('NO_ACTION', 'STAY_SILENT')
        assert app.shared.reconcile() is None

        eid = record_result('declined')
        feedback('decline', "I don't want an update about this result.",
                 signal=InteractionSignal(kind='DECLINE_DELIVERY', topic_key='experience.'+digest(eid)[:24], basis='EXPLICIT'))
        assert app.shared.opportunity() is None

        app.forget(recovery_memories[0])
        ready = next_choice('recovery-support-withdrawn')
        assert ready.intention.behavior == 'SOCIALIZE' and history in ready.intention.source_ids
        assert not any(m.source == 'SOCIAL_QUIET' for m in ready.motivations)
        assert app.shared.reconcile()['not_delivered']

        eid = record_result('changed-after-offer')
        topic = 'experience.'+digest(eid)[:24]
        reopen = InteractionSignal(kind='REOPEN_DELIVERY', topic_key=topic)
        decline = InteractionSignal(kind='DECLINE_DELIVERY', topic_key=topic)
        feedback('initial-permission', "I'm Lin. I'd like an update about this result.", signal=reopen)
        offer = app.shared.opportunity()
        assert offer['shared_experience_opportunity'] == eid
        clock.advance(SECOND)
        latest = feedback('changed-preference', "Correction: please don't share this result with me.", signal=decline)
        clock.advance(SECOND)
        other = MemoryService(store).entity('unrelated-lin', 'PERSON')
        bystander = feedback('same-name', "I'm Lin. I'd like an update about this result.", signal=reopen, actor=other)
        group = SurfaceEnvelope(subject_id=runtime.identity_id, platform='qq.onebot', surface='chat.group',
            adapter='shadow.local', entity_id=entity, conversation_id='qq.group.synthetic',
            session_id='synthetic-group', event_kind='chat.message', observed_at_us=clock.utc_now_us(),
            correlation_id='group-reopen', privacy_class='PROJECT', source_reference='synthetic.group.reopen',
            source_event_key='group-reopen')
        group_reply = feedback('group-reopen', "For this group I would like the update.", signal=reopen, surface=group)
        changed = process(offer)
        assert not changed.context_fit.allow_delivery
        assert (changed.intention.kind, changed.intention.behavior) == ('NO_ACTION', 'STAY_SILENT')
        source = store.one('subject_events', latest.event_id)['memory_id']
        unrelated = {store.one('subject_events', cycle.event_id)['memory_id'] for cycle in (bystander, group_reply)}
        assert source in changed.intention.source_ids and unrelated.isdisjoint(changed.intention.source_ids)
        assert app.shared.reconcile() is None
        assert {item['cycle_id'] for item in app.shared.inbox(privacy=('PROJECT',))['items']} == {
            chosen.cycle_id, ready.cycle_id,
        }

        app.forget(history)
        assert next_choice('withdrawn-history').intention.behavior == 'STAY_SILENT'
        assert app.shared.inbox(privacy=('PROJECT',))['items'] == []
        assert not store.all('actions') and not store.all('grants') and not store.all('cognitive_requests')


def test_same_private_experience_cannot_gain_a_group_review_or_duplicate_hint(tmp_path):
    from nana_core.contracts import CoreError
    from nana_core.continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy
    from nana_core.continuity.subject import SubjectInput
    from nana_core.continuity.subject.context_fit import InteractionSignal
    from nana_core.life.control import dispatch
    from nana_core.life.platform_runtime import QQChannelBinding

    home = tmp_path / 'life'
    scope, entity = 'project-work', 'project-user'
    privacy = ('PUBLIC', 'PROJECT')
    route = 'synthetic://recipient/project-user'
    group = SurfaceBinding(binding_id='qq.legacy-group', platform='qq.onebot',
                           surface='chat.direct', adapter='onebot.http', mode='PLATFORM_ADAPTER_NO_SEND')
    explicit_group = group.model_copy(update={'binding_id':'qq.explicit-group', 'surface':'chat.group'})
    direct = SurfaceBinding(binding_id='cloud.cli', platform='cloud.local',
                            surface='chat.direct', adapter='shadow.local')
    alternate = SurfaceBinding(binding_id='nana.space', platform='nana.space',
                               surface='chat.direct', adapter='shadow.local')
    public_only = alternate.model_copy(update={'binding_id':'nana.public', 'permitted_privacy':('PUBLIC',)})
    group_channel = QQChannelBinding(channel_id='group.legacy', binding_id=group.binding_id,
        endpoint='http://127.0.0.1:1', account_id='42', sender_id='43', target_id='77', target_kind='group')

    def review(app, binding):
        return dispatch(app, {'operation':'review-share', 'cycle_id':cycle_id, 'binding_id':binding.binding_id})

    def hints(app):
        return dispatch(app, {'operation':'notification-inbox', 'privacy':list(privacy),
                              'scope':scope, 'entity_id':entity})['items']

    with OwnedApplication(tmp_path / 'app', tasks=(ApplicationTask(task_id='note', kind='DOCUMENT', wanted='finite'),)) as target:
        initialize(home, owned_application_profile=str(target.profile),
            surface_bindings=(group, explicit_group, direct, alternate, public_only), qq_channels=(group_channel,),
            quiet_start_local_hour=0, quiet_end_local_hour=0)
        with LifeApplication(home, bootstrap_grant=True) as app:
            until(app, lambda: bool(app.shared.candidates()))
            app.pause()
            experience = app.shared.candidates()[0]
            assert experience['privacy_class'] == 'PROJECT'
            app.presence('AVAILABLE', privacy_classes=privacy)
            offered = app.shared.opportunity()
            assert offered['shared_experience_opportunity'] == experience['experience_id']
            app.pause(False)
            runtime = app.runtime
            until(app, lambda: runtime.store.one('runtime_queue', offered['queue_id'])['state'] == 'DONE')
            app.shared.reconcile()
            candidate, = app.shared.inbox(privacy=privacy)['items']
            cycle_id = candidate['cycle_id']
            assert app.shared.inbox(privacy=('PUBLIC',))['items'] == []
            assert len(hints(app)) == 1
            initial = review(app, direct)
            assert initial['decision']['result'] == 'ELIGIBLE'
            existing_review, = runtime.store.db.execute(
                "SELECT record_id FROM continuity_records WHERE record_kind='DELIVERY_DECISION'"
            ).fetchall()
            assert existing_review['record_id'] == initial['decision']['record_id']
            cycle = runtime.subject.result(runtime.store.one('subject_cycles', cycle_id))
            # Exercise the persisted receipt produced by the earlier shadow
            # review shape. It binds only the owner's local synthetic route.
            old_gate = DeliveryAdmission(runtime.store, DeliveryPolicy(recipients=(route,), privacy_classes=privacy,
                quiet_start_utc_hour=0, quiet_end_utc_hour=0), scopes=(scope,), privacy_classes=privacy)
            legacy = old_gate.assess(cycle, route, payload={'cycle_id':cycle_id, 'surface':group.binding_id},
                                     source_memory_ids=cycle.intention.source_ids)
            assert legacy['result'] == 'ELIGIBLE' and not legacy['authority_granted']
            with pytest.raises(CoreError, match='DELIVERY_ADMISSION_STALE'):
                old_gate.require(legacy['record_id'], 'project://qq/group.legacy')
            expected = hints(app)
            identity = runtime.identity_id

        with LifeApplication(home) as app:
            runtime = app.runtime
            assert runtime.identity_id == identity
            app.pause(False)
            assert review(app, direct)['decision']['record_id'] == initial['decision']['record_id']
            assert review(app, alternate)['decision']['result'] == 'ELIGIBLE'
            assert hints(app) == expected
            assert app.shared.opportunity() is None
            assert hints(app) == expected
            receipts_before = runtime.store.db.execute(
                "SELECT count(*) FROM continuity_records WHERE record_kind='DELIVERY_DECISION'"
            ).fetchone()[0]
            for binding in (group, explicit_group):
                with pytest.raises(CoreError, match='SHARED_GROUP_REVIEW_NOT_BOUND'):
                    review(app, binding)
            with pytest.raises(CoreError, match='SHARED_REVIEW_PRIVACY_NOT_BOUND'):
                review(app, public_only)
            assert runtime.store.db.execute(
                "SELECT count(*) FROM continuity_records WHERE record_kind='DELIVERY_DECISION'"
            ).fetchone()[0] == receipts_before
            assert hints(app) == expected
            assert runtime.store.db.execute(
                "SELECT count(*) FROM continuity_records WHERE target_id LIKE 'shared-candidate:%'"
            ).fetchone()[0] == 1
            gate = app.shared._admission(entity, scope, privacy)
            assert gate.require(initial['decision']['record_id'], route)

            def decline(topic, key):
                runtime.subject.run(SubjectInput(source_key=f'synthetic.share-admission.{key}',
                    kind='INTERACTION', origin='USER', entity_id=entity, scope=scope, privacy_class='PROJECT',
                    observed_at_us=runtime.clock.utc_now_us(), text="Please don't share this topic.",
                    interaction_signal=InteractionSignal(kind='DECLINE_DELIVERY', topic_key=topic)))

            decline('unrelated-topic', 'unrelated')
            assert hints(app) == expected
            assert gate.require(initial['decision']['record_id'], route)
            assert review(app, direct)['decision']['result'] == 'ELIGIBLE'

            decline(candidate['topic'], 'current')
            assert hints(app) == []
            item, = app.shared.inbox(privacy=privacy)['items']
            decision = review(app, alternate)['decision']
            try:
                gate.require(initial['decision']['record_id'], route)
            except CoreError as error:
                receipt_status = str(error)
            else:
                receipt_status = 'ELIGIBLE'
            assert (item['state'], decision['result'], receipt_status) == (
                'DEFER_TOPIC_BOUNDARY', 'DEFER_TOPIC_BOUNDARY', 'DELIVERY_ADMISSION_STALE',
            )
            assert item['cycle_id'] == cycle_id and item['delivery'] == 'NONE'
            assert not decision['authority_granted']
            assert not runtime.store.db.execute("SELECT 1 FROM actions WHERE capability='world.contact'").fetchone()
            app.forget(experience['source_memory_ids'][0])
            assert hints(app) == []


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


def _study_after_discussion(home, clock, history, surface_id='cloud.cli', qq_miss=None):
    from nana_core.life.memory_notes import save
    from nana_core.life.surfaces import SurfaceObservation
    from nana_core.storage import digest
    from tests.independent_life.test_dialogue import relay
    from tests.independent_life.test_note_recall import render_from_supplied_sources
    from tests.independent_life.test_retrieval_growth import advance

    def interpret(request):
        return {'recall_saved_note':True, 'recall_query_terms':[request['role_input']['dialogue']['text']]}

    def ask(key, topic, text, retain=False):
        # Compare equally active topics by keeping the topic fixed. Only
        # the thread associated with the corrected miss differs.
        if qq_miss and retain and topic == 'night-sky':
            return qq_miss(app, text)
        another = history == 'study-other' or (history in ('clips', 'withdrawn-clip') and topic == 'travel')
        return app.surfaces.receive(SurfaceObservation(binding_id=surface_id, event_id=key,
            topic='night-sky' if qq_miss or history in ('clips', 'withdrawn-clip') else topic, text=text, thread_id='elsewhere' if another else 'daily',
            retain_shared_life=retain))

    with relay(home, 'CHAT', renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls):
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for i, (team, film) in enumerate(zip(('春分','夏至','白露','大寒'), ('北海','西湖','东江','南山'))):
                for topic, cue, note in (('travel', team+'组几点出发', '日程·'+team+'\n上午'),
                                         ('night-sky', '看'+film+'时聊的镜头', film+'·片段\n河面')):
                    if i == 0:
                        reply = ask('miss.'+topic, topic, cue, retain=True)
                        assert reply['judgment'] == 'ASK' and not reply['delivered']
                        feedback = dict(recall_exchange_id=reply['recall_exchange_id'])
                    else:
                        feedback = dict(recall_cue=cue)
                    binding_id = 'qq.primary' if qq_miss and topic == 'night-sky' and i == 0 else surface_id
                    save(app, text=note, privacy='PROJECT', surface_binding_id=binding_id,
                         request_id=f'{topic}.{i}', request_digest=digest(cue), **feedback)
            if history in ('study-recent', 'qq-recent'):
                assert not app.shared.revisited_video_discussions({'night-sky'}, clock.utc_now_us())
            if history == 'study-revoked':
                from nana_core.life.config import update_config
                cfg = app.config
                assert app.shared.revisited_video_discussions({'night-sky'}, clock.utc_now_us())
                cli, space = cfg.surface_bindings
                narrowed = space.model_copy(update={'permitted_privacy': ('PUBLIC',)})
                update_config(home, cfg.model_copy(update={'revision': cfg.revision + 1,
                              'surface_bindings': (cli, narrowed)}), expected_revision=cfg.revision)
                assert not app.shared.revisited_video_discussions({'night-sky'}, clock.utc_now_us())
                item, = app.shared.inbox(privacy=('PROJECT',))['items']
                assert item['shared_video_reply'] == 'NO_RETAINED_REPLY' and item['delivery'] == 'NONE'
                # The pending restart must not privilege the old audience.
                surface_id = cli.binding_id
            app.pause(False)
            assert app.runtime.work.note_retrieval_growth.slice('project-work')['note_retrieval'] == 'OFFERED_TO_C'
            advance(app)
            assert len(app.runtime.store.all('lessons')) == 1
            save(app, text='日程·秋分\n傍晚', privacy='PROJECT', request_id='new.day')
            save(app, text='云海·片段\n窗边', privacy='PROJECT', request_id='new.clip')
        with LifeApplication(home, clock=clock, router=router) as app:
            app.pause()
            for topic, cue, answer in (('night-sky','看云海时聊的镜头','窗边'), ('travel','秋分组几点出发','傍晚')):
                reply = ask('later.'+topic, topic, cue)
                learned = (history in ('study', 'study-long', 'clips', 'qq-return', 'qq-quiet')) == (topic == 'night-sky')
                assert (answer in reply['text']) == learned, reply
                assert (reply['judgment'] == 'ASK') != learned and not reply['delivered']
            assert 'first-review' not in str(calls)


@pytest.mark.parametrize('recovery', [False, True, 'quiet-then-offered', 'quiet-then-withdrawn', 'offered-then-quiet', 'offered-then-withdrawn', 'quiet-return', 'quiet-forgotten', 'quiet-series', 'quiet-series-forgotten', 'quiet-pair', 'quiet-pair-forgotten', 'quiet-pair-return', 'quiet-pair-withdrawn', 'quiet-same-evening', 'quiet-evening-withdrawn', 'quiet-next', 'quiet-next-retracted', 'back-to-first', 'middle-withdrawn', 'quiet-repeat', 'quiet-long', 'quiet-retracted', 'qq-quiet-repeat', 'qq-quiet', 'qq-quiet-forgotten', 'qq-quiet-pause', 'qq-quiet-legacy', 'qq-welcome-after-rest', 'qq-pause-after-rest', 'qq-welcome-rebound', 'space-quiet-http', 'welcome-after-rest', 'pause-after-rest', 'welcome-still-quiet', 'corrected', 'natural', 'pause', 'ordinary', 'welcome', 'welcome-revoked', 'neutral', 'qq', 'reopen', 'forgotten-ocean', 'busy',
                                      'return', 'withdrawn-history', 'forgotten-return', 'other-thread', 'study-long', 'study', 'study-recent', 'study-recent-split', 'study-other', 'study-forgotten', 'study-cli', 'study-revoked',
                                      'pending', 'answered', 'welcome-pending', 'welcome-answered', 'two-clips', 'withdrawn-clip', 'forgotten-topic', 'later-name', 'later-qq', 'pair-name', 'pair-qq', 'multi-name', 'multi-qq', 'split-space', 'split-qq', 'space-http', 'space-clue', 'space-same-title', 'space-same-title-alias', 'space-title-followup', 'space-title-followup-alias', 'space-same-title-unhinted', 'qq-same-title-quoted', 'qq-scene-change', 'space-scene-change', 'space-revised-title', 'qq-revised-title', 'space-title', 'qq-title', 'space-title-alone', 'qq-title-alone', 'space-title-alias', 'qq-title-alias', 'qq-title-return', 'qq-disabled', 'qq-welcome', 'qq-welcome-now', 'qq-pause', 'qq-return', 'qq-recent', 'qq-rebound', 'qq-switched', 'qq-temporary'])
def test_video_discussion_needs_matching_shared_context_without_claiming_delivery(tmp_path, recovery):
    budget = 32768 if recovery is False else 8192
    same_day = recovery if recovery in ('two-clips', 'withdrawn-clip', 'forgotten-topic') else None
    if same_day:
        recovery = 'ordinary'
    reconsider = recovery if recovery in ('welcome-after-rest', 'pause-after-rest', 'welcome-still-quiet') else None
    qq_reconsider = recovery in ('qq-welcome-after-rest', 'qq-pause-after-rest', 'qq-welcome-rebound')
    quiet_http = bool(reconsider) or recovery == 'space-quiet-http'
    space_http = quiet_http or recovery == 'space-http'
    title_return = recovery == 'qq-title-return'
    title_alias = title_return or recovery in ('space-title-alias', 'qq-title-alias')
    if title_alias:
        recovery = 'space-title-alone' if recovery == 'space-title-alias' else 'qq-title'
    title_alone = recovery in ('space-title-alone', 'qq-title-alone')
    if title_alone:
        recovery = recovery.removesuffix('-alone')
    scene_change = recovery in ('qq-scene-change', 'space-scene-change')
    followup = recovery in ('space-title-followup', 'space-title-followup-alias', 'space-scene-change')
    revised = recovery in ('space-revised-title', 'qq-revised-title')
    split_alias = recovery in ('space-same-title-alias', 'space-title-followup-alias')
    unhinted = followup or split_alias or recovery in ('space-same-title-unhinted', 'space-revised-title')
    quoted = recovery in ('qq-same-title-quoted', 'qq-revised-title', 'qq-scene-change')
    same_title = unhinted or quoted or recovery == 'space-same-title'
    titled = same_title or recovery in ('space-title', 'qq-title')
    title_question = '《银河》那段还记得吗？' if title_alone else '《银河》里那道光划过时呢？'
    if title_alias:
        title_question = title_question.replace('银河', '星汉')
    if quoted:
        title_question = ('不是《银河漫游》，是' if revised else '') + '《银河》里“字幕”那一段呢？'
    spaced = recovery == 'space-clue'
    busy = spaced or recovery == 'busy'
    split = recovery in ('split-space', 'split-qq')
    multi = split or recovery in ('multi-name', 'multi-qq')
    pair_name = multi or recovery in ('pair-name', 'pair-qq')
    later_name = pair_name or recovery in ('later-name', 'later-qq')
    forget_ocean = recovery == 'forgotten-ocean'
    split_return = recovery == 'study-recent-split'
    study = recovery if str(recovery).startswith('study') else None
    if split_return:
        study = 'study-recent'
    revisit = recovery if recovery in ('return', 'withdrawn-history', 'forgotten-return', 'other-thread') else None
    revoke_welcome = recovery == 'welcome-revoked'
    welcomed = revoke_welcome or recovery in ('welcome-pending', 'welcome-answered')
    if welcomed:
        recovery = recovery.removeprefix('welcome-')
    compare_pending = recovery if recovery in ('pending', 'answered') else None
    if welcomed:
        recovery = 'welcome'
    elif compare_pending:
        revisit = 'return'
    if study:
        revisit = 'forgotten-return' if study == 'study-forgotten' else 'return'
    if forget_ocean or revisit:
        recovery = 'neutral'
    reopen = recovery == 'reopen'
    opinion = 'pause' if reopen else recovery if recovery in ('pause','ordinary','welcome','neutral') else None
    natural = recovery == 'natural' or opinion is not None
    qq_choice = {'qq-welcome':'WELCOME', 'qq-welcome-now':'WELCOME', 'qq-pause':'PAUSE'}.get(recovery)
    qq_direct = qq_reconsider or recovery in ('qq-quiet-repeat', 'qq-quiet', 'qq-quiet-forgotten', 'qq-quiet-pause', 'qq-quiet-legacy')
    if qq_reconsider:
        qq_choice = 'PAUSE' if recovery == 'qq-pause-after-rest' else 'WELCOME'
    if recovery == 'qq-quiet-pause':
        qq_choice = 'PAUSE'
    qq_history = recovery if qq_direct or qq_choice or recovery in ('qq-return', 'qq-recent', 'qq-rebound', 'qq-switched', 'qq-temporary') else None
    disable_qq = recovery == 'qq-disabled'
    mixed_qq = qq_history or disable_qq or quoted or recovery in ('qq', 'later-qq', 'pair-qq', 'multi-qq', 'split-qq', 'qq-title')
    corrected = recovery == 'corrected'
    next_clip = recovery in ('quiet-next', 'quiet-next-retracted')
    same_evening = recovery in ('quiet-same-evening', 'quiet-evening-withdrawn')
    pair_return = same_evening or recovery in ('quiet-pair-return', 'quiet-pair-withdrawn')
    back_to_first = pair_return or recovery in ('back-to-first', 'middle-withdrawn')
    long_visit = recovery == 'quiet-long'
    repeated = back_to_first or next_clip or long_visit or recovery in ('quiet-repeat', 'quiet-retracted')
    retract_return = recovery in ('quiet-retracted', 'quiet-next-retracted', 'middle-withdrawn', 'quiet-pair-withdrawn', 'quiet-evening-withdrawn')
    mixed_visits = recovery in ('offered-then-quiet', 'offered-then-withdrawn')
    recovered = recovery in ('quiet-then-offered', 'quiet-then-withdrawn')
    quiet_pair = pair_return or recovery in ('quiet-pair', 'quiet-pair-forgotten')
    series = quiet_pair or back_to_first or mixed_visits or recovered or recovery in ('quiet-series', 'quiet-series-forgotten')
    quiet_return = series or repeated or recovery in ('quiet-return', 'quiet-forgotten')
    quiet_forgotten = recovery in ('quiet-then-withdrawn', 'quiet-forgotten', 'quiet-series-forgotten',
                                    'quiet-pair-forgotten', 'offered-then-withdrawn')
    recovery = recovery is True or (quiet_return and not mixed_visits) or qq_direct or quiet_http
    from nana_core.continuity.world_loop.cognition import CognitionSession, InterestProposal, StructuredProposal
    from nana_core.continuity.world_loop.harness import provider_harness
    from nana_core.life.bilibili import BilibiliSourceAdapter, PublicReading
    from nana_core.life.surfaces import SurfaceObservation
    from nana_core.presence.authority import VirtualClock
    from nana_core.presence.contracts import SECOND

    home = tmp_path / 'life'
    clock = VirtualClock()
    space = SurfaceBinding(binding_id='cloud.cli', platform='cloud.local', surface='chat.direct', adapter='shadow.local')
    # Portable installations register the local CLI ahead of Space.
    bindings = (space,)
    if quiet_return or study or space_http or spaced or revoke_welcome or ((split or titled) and not mixed_qq):
        bindings = (space.model_copy(update={'platform':'cloud.cli'}),
                    space.model_copy(update={'platform':'nana.space', 'binding_id':'nana.space'}))
    surface_id = bindings[-1].binding_id
    initialize(home, max_autonomous_materials=0, shared_presence=True, surface_bindings=bindings, provider_context_tokens=budget,
               **({'provider_calls_per_day':48, 'per_provider_calls_per_day':48, 'provider_calls_per_hour':48} if study == 'study-long' or long_visit
                  else {'provider_calls_per_day':24} if same_day or quiet_pair or pair_name or revised or study == 'study-recent' or qq_history == 'qq-recent' else {}),
               quiet_start_local_hour=0, quiet_end_local_hour=0)
    bvid = 'BV1t55v6DE2v'

    def need_rest(r, direction='SUPPORT'):
        from nana_core.continuity.subject import PreferenceSignal, SubjectInput
        for n in range(2):
            r.subject.run(SubjectInput(source_key=f'synthetic.video-rest.{direction}.{n}',
                kind='PLAY', origin='ENVIRONMENT', entity_id=r.config.entity_id, scope=r.config.scopes[0],
                privacy_class='PROJECT', observed_at_us=clock.utc_now_us(), text='SYNTHETIC rest after activity',
                preference_signal=PreferenceSignal(topic='social_recovery_needed', direction=direction,
                    interpretation='SYNTHETIC ongoing need for social recovery' if direction == 'SUPPORT'
                    else 'SYNTHETIC recovered after rest')))

    def propose(request):
        return StructuredProposal(interpretation='Compare the observed subtitles only.',
            source_refs=request.primary_source_refs, interests=(InterestProposal(topic=topic,
            motivation_source='SOCIAL_CONNECTION', source_memory_ids=request.primary_source_refs,
            interpretation='I wonder whether to discuss that passage.', expected_value='HIGH',
            possible_behaviors=('SOCIALIZE', 'STAY_SILENT')),))

    with LifeApplication(home, clock=clock) as app, provider_harness(proposer=propose) as (transport, _):
        r = app.runtime
        adapter = BilibiliSourceAdapter(app)
        session = CognitionSession(r, transport, app.policy)
        mid = adapter.ingest(PublicReading(bvid, 'VIDEO_READING', clock.utc_now_us(),
            {'bvid': bvid, 'subtitle_segments': [{'text': 'Observed passage'}],
             'coverage': 'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
        app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='another-topic',
            topic='other', text='别的话题', approved_summary=f'在别处讨论过 {bvid}。',
            summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
        topic = 'night-sky'
        req = session.prepare('video.' + topic, 'INTERPRET', (mid,), pinned_only=True)
        proposal = session.execute(req)['record_id']
        applied = adapter.apply_proposal(mid, session, proposal, enqueue=natural)
        assert applied['concern_ids'] and applied['queue_id'] is None
        interpreted = applied['derived_memory_id']

        for choice in (('SOCIALIZE',) if reconsider or qq_reconsider else ('STAY_SILENT', 'SOCIALIZE')):
            if choice == 'SOCIALIZE':
                clock.advance(6 * SECOND)
                if not reconsider and not qq_reconsider:
                    assert not list(app.shared._video_topics(clock.utc_now_us()))
                shared, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='together',
                    topic=topic, text='我们一起看了片段', summary_owner_ref='1'*64,
                    approved_summary=f'我们讨论了 {bvid} 里流星轨迹的字幕。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
            clock.advance(6 * SECOND)
            offer = app.shared.opportunity()
            assert offer['video_discussion_opportunity'] == topic and not offer['watched']
            if recovery and choice == 'SOCIALIZE':
                need_rest(r)
            for _ in range(8):
                r.step()
                q = r.store.one('runtime_queue', offer['queue_id'])
                if q['state'] == 'DONE':
                    break
            cycle = r.subject.result(r.store.one('subject_cycles', q['cycle_id']))
            assert cycle.intention.behavior == ('STAY_SILENT' if recovery else choice)
            app.shared.reconcile()
        if recovery:
            assert any(m.source == 'SOCIAL_QUIET' for m in cycle.motivations)
            assert not app.shared.inbox(privacy=('PROJECT',))['items']
        else:
            item, = app.shared.inbox(privacy=('PROJECT',))['items']
            assert item['topic'] == 'night-sky' and item['delivery'] == 'NONE'
            assert item['shared_video_reply'] == 'NO_RETAINED_REPLY'
        if corrected:
            previous = shared
            shared, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='clarify',
                topic=topic, text='我说错了', summary_owner_ref='1'*64, summary_correction_of=previous,
                approved_summary=f'我们聊的是 {bvid} 中卫星过境的字幕。',
                summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
            app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='again',
                topic=topic, text='记下这个话题', approved_summary=f'下次还想聊 {bvid} 的卫星过境。',
                summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
        if split:
            def name_event(key, word, thread='daily'):
                return app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key, thread_id=thread,
                    topic=topic, text='补充片段称呼', summary_owner_ref='1'*64,
                    approved_summary=f'把 {bvid} 那段叫作{word}。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids'][0]
            alias = name_event('nickname', '光尾')
            series = name_event('series', '夜航')
            other_thread = name_event('elsewhere', '夜航', 'other')
        elif later_name:
            alias, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='nickname',
                topic=topic, text='后来我们换了个叫法', approved_summary=f'把 {bvid} 那段叫作光尾。' + ('属于夜航系列。' if multi else ''),
                summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
        if titled:
            another = ('《银河》' if same_title else '') + 'BV1t55v6DE2x 也有流星轨迹。'
            for key, summary in (('other', another), ('title', f'《银河》指的是 {bvid}。')):
                title_id, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key,
                    topic=topic, text='补充片名', approved_summary=summary, summary_owner_ref='1'*64,
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
                if key == 'other':
                    competing = title_id
            if title_alias or split_alias:
                alias_id, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='title-alias',
                    topic=topic, text='补充别名', approved_summary='《银河》又名《星汉》。', summary_owner_ref='1'*64,
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
        if busy:
            def mention(i, clip):
                clock.advance(SECOND)
                return app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=f'recap-{i}',
                    topic=topic, text='再补充一句', approved_summary=f'{clip} 的流星轨迹，第 {i} 处。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids'][0]

            other_clip = mention(0, 'BV1t55v6DE2x')
            recaps = {mention(i, bvid) for i in range(1, 9)}
        assert not r.store.all('actions') and not r.store.all('grants')
        identity = r.identity_id

    from tests.independent_life.test_dialogue import relay

    def render(request):
        if request['role_input']['dialogue'].get('video_reference') == 'MULTIPLE_MATCHES_CLARIFY':
            return '你指哪一部？'
        if 'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING' in request['context_json']:
            assert interpreted in request['source_context_refs']
            sharing = request['role_input']['dialogue'].get('video_topic_sharing')
            if sharing == 'PAUSE':
                return '这次只聊你问的字幕。'
            if sharing == 'WELCOME':
                return '记得你愿意再聊这个话题。'
            if request['role_input']['dialogue'].get('video_discussion_history') == 'REPEATED_EXCHANGE':
                return '这次再聊那道光，你最在意的是字幕里的哪一句？'
            if request['role_input']['dialogue'].get('video_discussion_history') == 'REPEATED_TOPIC_EXCHANGE':
                return '几次聊到夜空，这段字幕里有什么让你停下来的地方？'
            if request['role_input']['dialogue'].get('video_discussion_history') == 'PRIOR_TOPIC_EXCHANGE':
                return '接着聊夜空吧。这次我想说的是片尾那段字幕。'
            if (quiet_return or revisit or qq_history or title_alias) and request['role_input']['dialogue'].get('video_discussion_history'):
                if 'SYNTHETIC_NEW_ROUTE' in request['context_json']:
                    return '沿着上回的字幕解读，留意光尾。'
                return '接着上次的字幕聊，这次可以看看那道光的轨迹。'
            if '当时' in request['role_input']['dialogue']['text']:
                choice = request['role_input']['dialogue'].get('video_reference')
                if choice == 'CHOSE_SILENCE':
                    return '我当时想先安静一下。'
                if choice == 'SHARE_INTENT_DELIVERY_UNVERIFIED':
                    return '我当时有想聊这段字幕。'
            return '这是先前字幕片段的解读。'
        return '还需要一些线索。'

    def terms(request):
        if scene_change and request['role_input']['dialogue']['text'].startswith('说错了'):
            return {'recall_query_terms':['流星轨迹']}
        if followup and not split_alias and request['role_input']['dialogue'].get('unanswered_memory_ids'):
            return {'recall_query_terms':['银河漫游']}
        if multi:
            return {'recall_query_terms': ['光尾', '流星轨迹', '夜航', '字幕']}
        if pair_name:
            return {'recall_query_terms': ['光尾', '流星轨迹']}
        if later_name:
            return {'recall_query_terms': ['光尾']}
        return {'recall_query_terms': ['卫星过境' if corrected else '流星轨迹']} if '划过' in request['role_input']['dialogue']['text'] else {}

    if space_http:
        from nana_core.life.live_api.contracts import Binding
        from nana_core.life.live_api.supervisor import existing_identity
        from tests.first_life_android_v2.test_message_sequence_http import bound_api, base, http, login
        from nana_core.life.config import load_config, update_config

        # The subtitle interpretation above already used one fixture call.
        cfg = load_config(home)
        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'provider_calls_per_day':9,
            'provider_calls_per_hour':9, 'per_provider_calls_per_day':9, 'provider_total_calls_limit':9}),
            expected_revision=cfg.revision)
        subject, lineage, _ = existing_identity(home)
        assert subject == identity
        binding = Binding(subject_id=subject, lineage_binding=lineage)
        if reconsider:
            preference = 'PAUSE' if reconsider == 'pause-after-rest' else 'WELCOME'
            with (pytest.MonkeyPatch.context() as patch,
                  bound_api(tmp_path, home, binding, renderer=render, meaning_builder=terms,
                            clock=clock) as (server, service, calls)):
                patch.setattr('nana_core.presence.cli.Clock', lambda: clock)
                headers = login(server, service)
                question = {**base(service, 'visit'), 'topic':topic, 'text':'之前那道光划过，你怎么看？',
                            'retain_shared_life':True}
                decision = http(server, 'messages', 'POST', question, headers)[1]['data']
                assert decision['state'] == 'VERIFIED', decision
                reply = decision['result']
                assert not reply['external_delivery'] and 'shared_video_candidate_id' not in reply
                assert calls[-1]['role_input']['dialogue']['video_reference'] == 'CHOSE_SILENCE'
                exchange = reply['exchange_record_id']
                sample = dict(sample_id='quiet-review', review_target=exchange, mode='CASUAL', context='SYNTHETIC',
                              candidate_response=reply['text'], human_judgment='PARTIAL', provenance='USER_PROVIDED_REVIEW',
                              observed_at_us=clock.utc_now_us(), video_topic_sharing=preference)
                feedback = {**base(service, 'review'), 'exchange_record_id':exchange, 'sample':sample, 'consent':True}
                saved = http(server, 'conversation/feedback', 'POST', feedback, headers)[1]['data']
                assert saved['state'] == 'VERIFIED' and not saved['result']['delivery_proven']
            clock.advance(6 * SECOND)
            with LifeApplication(home, clock=clock) as app:
                r = app.runtime
                assert r.identity_id == identity
                if reconsider != 'welcome-still-quiet':
                    need_rest(r, 'COUNTER')
                app.pause(False)
                offer = app.shared.opportunity()
                if preference == 'PAUSE':
                    assert not offer and not app.shared.inbox(privacy=('PROJECT',))['items']
                    return
                assert offer and offer['video_discussion_opportunity'] == topic and offer['not_delivery']
                for _ in range(8):
                    r.step()
                    q = r.store.one('runtime_queue', offer['queue_id'])
                    if q['state'] == 'DONE':
                        break
                app.shared.reconcile()
                cycle = r.subject.result(r.store.one('subject_cycles', q['cycle_id']))
                items = app.shared.inbox(privacy=('PROJECT',))['items']
                if reconsider == 'welcome-still-quiet':
                    assert cycle.intention.behavior == 'STAY_SILENT' and not items
                else:
                    assert cycle.intention.behavior == 'SOCIALIZE'
                    item, = items
                    assert item['delivery'] == 'NONE' and item['shared_video_reply'] == 'NO_RETAINED_REPLY'
                    assert item['video_topic_sharing'] == 'WELCOME'
                    app.forget(reply['message_memory_id'])
                    assert not app.shared.inbox(privacy=('PROJECT',))['items']
                assert not r.store.all('actions') and not r.store.all('grants')
                assert not list(app.shared._video_topics(clock.utc_now_us()))
            return
        with (pytest.MonkeyPatch.context() as patch,
              bound_api(tmp_path, home, binding, renderer=render, meaning_builder=terms,
                        clock=clock) as (server, service, calls)):
            patch.setattr('nana_core.presence.cli.Clock', lambda: clock)
            headers = login(server, service)
            def ask(key, retain=False):
                body = {**base(service, key), 'topic':topic, 'text':'之前那道光划过，你怎么看？',
                        'retain_shared_life':retain}
                status, envelope, _ = http(server, 'messages', 'POST', body, headers)
                assert status == 200 and envelope['data']['state'] == 'VERIFIED', envelope
                return envelope['data']['result']

            assert 'shared_video_reply' not in ask('transient')
            reply = ask('video-review', True)
            assert reply['text'] == '这是先前字幕片段的解读。'
            assert reply.get('shared_video_reply') == 'RETAINED_REPLY'
            assert 'shared_video_candidate_id' not in reply and not reply['external_delivery']
            exchange = reply['exchange_record_id']
            sample = dict(sample_id='share-review', review_target=exchange, mode='CASUAL', context='SYNTHETIC',
                candidate_response=reply['text'], human_judgment='PARTIAL', provenance='USER_PROVIDED_REVIEW',
                observed_at_us=clock.utc_now_us(), video_topic_sharing='PAUSE')
            feedback = {**base(service, 'review-pause'), 'exchange_record_id':exchange, 'sample':sample,
                        'consent':True}
            status, saved, _ = http(server, 'conversation/feedback', 'POST', feedback, headers)
            assert status == 200 and saved['data']['state'] == 'VERIFIED', saved
            assert not saved['data']['result']['delivery_proven']
            assert ask('follow-up')['text'] == '这次只聊你问的字幕。'
            from nana_core.life.control import request
            from nana_core.life.live_api.contracts import Role
            service.auth.roles = (Role.CONVERSATION, Role.READER)
            limited = login(server, service)
            path = 'receipts/video-review'
            view = http(server, path, headers=limited)[1]['data']['result']
            assert 'shared_video_reply' not in view and view['text'] == reply['text']
            service.auth.roles = tuple(Role)
            headers = login(server, service)
            assert http(server, path, headers=headers)[1]['data']['result'] == reply
            from nana_core.life.live_api.ledger import OperationLedger
            with pytest.MonkeyPatch.context() as cold:
                ledger = OperationLedger(service.ledger.document.path)
                cold.setattr(service, 'ledger', ledger)
                cold.setattr(service, 'receipt_privacy', {})
                cold.setattr(service, 'receipt_scopes', {})
                assert http(server, path, headers=headers)[1]['data']['result'] == {
                    'shared_video_reply':'RETAINED_REPLY', 'exchange_record_id':exchange}
                assert http(server, 'receipts/transient', headers=headers)[1]['data']['result'] == {}
                review_path = 'receipts/review-pause'
                def choice():
                    return http(server, review_path, headers=headers)[1]['data']['result']
                assert choice() == {'video_topic_sharing':'PAUSE', 'delivery_proven':False}
                assert http(server, review_path, headers=limited)[1]['data']['result'] == {}
                changed = {**feedback, **base(service, 'review-welcome'),
                           'sample':dict(sample, video_topic_sharing='WELCOME')}
                assert http(server, 'conversation/feedback', 'POST', changed, headers)[0] == 200
                assert choice() == {'video_feedback':'NO_LONGER_CURRENT', 'delivery_proven':False}
                assert http(server, 'receipts/review-welcome', headers=headers)[1]['data']['result'][
                    'video_topic_sharing'] == 'WELCOME'
                ledger.volatile.clear()
                assert request(home, {'operation':'forget', 'memory_id':reply['message_memory_id']})['ok']
                assert http(server, path, headers=headers)[1]['data']['result'] == {}
                assert choice() == {} and not ledger.volatile
            assert http(server, path, headers=headers)[1]['data']['result'] == {
                'state':'BODY_WITHHELD_SOURCE_CHANGED'}
            assert ask('after-withdrawal')['text'] == '这是先前字幕片段的解读。'
            assert len(calls) == 8
        return

    def check_alias(private=None):
        def turn(n):
            if not private:
                return app.surfaces.receive(SurfaceObservation(binding_id=surface_id, event_id=f'alias-{n}',
                    topic=topic, text=title_question, retain_shared_life=True))
            from tests.living_release_v4.test_platform_runtime import equip
            platform['messages'][n] = dict(message_id=n, time=n, sender={'user_id':'43'},
                                           message_type='private', message=title_question)
            return equip(app, private, url, with_grant=False).ingress.receive(n, retain_shared_life=True)

        with relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls):
            for n in (51, 52):
                with LifeApplication(home, clock=clock, router=router) as app:
                    app.pause()
                    result = turn(n)
                    resumed = n == 52 and (not private or title_return)
                    expected = '接着上次的字幕聊，这次可以看看那道光的轨迹。' if resumed else '这是先前字幕片段的解读。'
                    assert result['text'] == expected and not result.get('delivered')
                    assert {shared, interpreted, title_id, alias_id} <= set(calls[-1]['source_context_refs'])
                    assert competing not in calls[-1]['source_context_refs']
                    item, = app.shared.inbox(privacy=('PROJECT',))['items']
                    assert item['shared_video_reply'] == 'RETAINED_REPLY' and item['delivery'] == 'NONE'
                    if n == 52:
                        app.forget(alias_id)
                        assert turn(53)['text'] == ('你指哪一部？' if private else '还需要一些线索。')
                        assert not {alias_id, interpreted, title_id}.intersection(calls[-1]['source_context_refs'])
                        item, = app.shared.inbox(privacy=('PROJECT',))['items']
                        assert item['shared_video_reply'] == 'NO_RETAINED_REPLY'
                if n == 51:
                    clock.advance(86401 * SECOND)
            if private:
                assert not platform['sent']

    if title_alias and not mixed_qq:
        return check_alias()

    def check_title(app, calls, turn):
        result = turn(51, True)
        assert result['text'] == '这是先前字幕片段的解读。' and not result.get('delivered')
        assert {shared, interpreted, title_id} <= set(calls[-1]['source_context_refs'])
        assert 'BV1t55v6DE2x' not in str(calls[-1])
        assert app.shared.inbox(privacy=('PROJECT',))['items'][0]['shared_video_reply'] == 'RETAINED_REPLY'
        if not mixed_qq:
            app.forget(competing)  # One unmarked video still cannot prove a title.
        app.forget(title_id)
        after = turn(52, False)
        assert after['text'] == ('还需要一些线索。' if title_alone else '你指哪一部？')
        assert not {interpreted, title_id}.intersection(calls[-1]['source_context_refs'])
        if quoted:
            assert competing not in calls[-1]['source_context_refs']
        if scene_change:
            assert not platform['sent'] and not {shared, interpreted, competing}.intersection(calls[-1]['source_context_refs'])
        item, = app.shared.inbox(privacy=('PROJECT',))['items']
        assert item['shared_video_reply'] == 'NO_RETAINED_REPLY'
        assert item['delivery'] == 'NONE' and item['video_topic_sharing'] == 'DEFAULT'

    if mixed_qq:
        from nana_core.life.config import load_config, update_config
        from nana_core.life.platform_runtime import QQChannelBinding, QQReplyWorkflow
        from tests.living_release_v4.test_platform_bridge import counterpart, transport

        with counterpart() as (url, platform):
            cfg = load_config(home)
            qq = SurfaceBinding(binding_id='qq.primary', platform='qq.onebot', adapter='qq.onebot',
                surface='chat.direct', mode='PLATFORM_ADAPTER_NO_SEND', permitted_privacy=('PUBLIC','PROJECT'))
            common = dict(binding_id=qq.binding_id, endpoint=url, account_id='42', sender_id='43',
                          enabled=True, read_authorized=True, send_authorized=False)
            private = QQChannelBinding(**common, channel_id='direct', target_id='43',
                shared_summary_read_authorized=True, shared_summary_topic=topic,
                shared_project_notes_read_authorized=bool(qq_history or title_return))
            group = QQChannelBinding(**common, channel_id='group', target_id='77', target_kind='group')
            update_config(home, cfg.model_copy(update={'revision': cfg.revision+1,
                'surface_bindings': (space,qq), 'qq_channels': (private,group)}), expected_revision=cfg.revision)
            if title_alias:
                return check_alias(private)
            if qq_history:
                from tests.living_release_v4.test_platform_runtime import equip
                from nana_core.life.control import dispatch
                from nana_core.life.presentation import private_qq_receipt

                message_ids = {}

                def receipt(number, retained):
                    counts = len(calls), len(platform['calls']), app.runtime.store.db.total_changes
                    with pytest.MonkeyPatch.context() as patch:
                        patch.setattr('nana_core.life.platform_runtime.OneBotHTTPTransport',
                                      lambda endpoint, account, **kw: transport(endpoint))
                        request = dict(operation='qq-private-project-receipt',
                            channel_id=app.config.qq_channels[0].channel_id, message_id=str(number),
                            configuration_revision=app.config.revision)
                        status = dispatch(app, request)
                        target = dispatch(app, dict(request, purpose='LOCATE_FOR_WITHDRAWAL'))
                        if retained:
                            assert target == dict(receipt='CURRENT', external_delivery=False,
                                                  message_memory_id=message_ids[number])
                        else:
                            assert target == status
                    assert counts == (len(calls), len(platform['calls']), app.runtime.store.db.total_changes)
                    if retained and not (number == 41 and qq_history == 'qq-quiet-legacy'):
                        assert status == dict(receipt='CURRENT', shared_video_reply='RETAINED_REPLY',
                                              external_delivery=False)
                        assert '共同观影' in private_qq_receipt(status)
                    else:
                        assert status == dict(receipt='UNAVAILABLE', external_delivery=False)

                def private_turn(app, n, text, retain):
                    platform['messages'][n] = {'message_id':n, 'time':n, 'sender':{'user_id':'43'},
                        'message_type':'private', 'message':text}
                    flow = QQReplyWorkflow(app, app.config.qq_channels[0], transport(url))
                    if n == 41 and qq_history == 'qq-quiet-legacy':
                        # Store a real exchange in the pre-marker format.
                        from nana_core.continuity import person_self
                        original = person_self.retain_exchange
                        def legacy(*args, **kwargs):
                            assert kwargs.pop('direct_qq_video_reply')
                            return original(*args, **kwargs)
                        with pytest.MonkeyPatch.context() as patch:
                            patch.setattr(person_self, 'retain_exchange', legacy)
                            return flow.ingress.receive(n, retain_shared_life=retain)
                    return flow.ingress.receive(n, retain_shared_life=retain)

                for n in (41, 42):
                    with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                          LifeApplication(home, clock=clock, router=router) as app):
                        app.pause()
                        if n == 41:
                            equip(app, private, url, with_grant=False)
                        if n == 42 and qq_reconsider:
                            r = app.runtime
                            need_rest(r, 'COUNTER')
                            app.pause(False)
                            assert not app.shared.inbox(privacy=('PROJECT',))['items']
                            offer = app.shared.opportunity()
                            if qq_history != 'qq-welcome-after-rest':
                                assert not offer
                                return
                            assert offer and offer['video_discussion_opportunity'] == topic and offer['not_delivery']
                            for _ in range(8):
                                r.step()
                                q = r.store.one('runtime_queue', offer['queue_id'])
                                if q['state'] == 'DONE':
                                    break
                            app.shared.reconcile()
                            assert r.subject.result(r.store.one('subject_cycles', q['cycle_id'])).intention.behavior == 'SOCIALIZE'
                            item, = app.shared.inbox(privacy=('PROJECT',))['items']
                            assert item['delivery'] == 'NONE' and item['shared_video_reply'] == 'NO_RETAINED_REPLY'
                            assert item['video_topic_sharing'] == 'WELCOME'
                            assert not r.store.all('actions') and not platform['sent']
                            assert not list(app.shared._video_topics(clock.utc_now_us()))
                            app.forget(message_ids[41])
                            assert not app.shared.inbox(privacy=('PROJECT',))['items']
                            return
                        if n == 42 and not qq_direct:
                            before, = app.shared.inbox(privacy=('PROJECT',))['items']
                            assert before['shared_video_reply'] == (
                                'NO_RETAINED_REPLY' if qq_history == 'qq-switched' else 'RETAINED_REPLY')
                            assert before['delivery'] == 'NONE' and before['video_topic_sharing'] == (qq_choice or 'DEFAULT')
                        question = ('那道光划过时还有别的细节吗？' if n == 42 and qq_history == 'qq-recent'
                                    else '之前那道光划过，你怎么看？')
                        result = private_turn(app, n, question, n == 41 or qq_history != 'qq-temporary')
                        message_ids[n] = result['message_memory_id']
                        if n == 42:
                            receipt(41, qq_history not in ('qq-switched', 'qq-quiet-forgotten'))
                        kept = n == 41 or qq_history != 'qq-temporary'
                        receipt(n, kept)
                        assert result.get('shared_video_reply') == ('RETAINED_REPLY' if kept else None)
                        continuing = n == 42 and qq_history in ('qq-quiet-repeat', 'qq-quiet', 'qq-return', 'qq-recent', 'qq-rebound', 'qq-welcome')
                        choice = qq_choice if n == 42 else None
                        assert calls[-1]['role_input']['dialogue'].get('video_topic_sharing') == choice
                        assert 'video_topic_sharing' not in calls[0]['role_input']['dialogue']
                        expected = {'PAUSE':'这次只聊你问的字幕。', 'WELCOME':'记得你愿意再聊这个话题。'}
                        assert result['text'] == (expected[choice] if choice else '接着上次的字幕聊，这次可以看看那道光的轨迹。'
                                                  if continuing else '这是先前字幕片段的解读。')
                        assert len(calls) == 2
                        assert calls[-1]['role_input']['dialogue'].get('video_discussion_history') == (
                            'PRIOR_EXCHANGE' if continuing else None)
                        assert 'video_discussion_history' not in calls[0]['role_input']['dialogue']
                        assert all('video_reference' not in c['role_input']['dialogue'] for c in calls)
                        assert '这是先前字幕片段的解读。' not in str(calls)
                        if qq_direct:
                            assert not app.shared.inbox(privacy=('PROJECT',))['items']
                            assert not app.runtime.store.all('actions') and not platform['sent']
                            assert not app.shared.revisited_video_discussions({topic}, clock.utc_now_us())
                            if n == 42:
                                if qq_history == 'qq-quiet-repeat':
                                    app.close()
                                    clock.advance(86401 * SECOND)
                                    with LifeApplication(home, clock=clock, router=router) as app:
                                        app.pause()
                                        third = private_turn(app, 43, '再说说那道光划过的片段？', True)
                                        assert third['text'] == '这次再聊那道光，你最在意的是字幕里的哪一句？'
                                        assert not third['delivered'] and not platform['sent']
                                        assert len(calls) == 4 and result['text'] not in str(calls[-2:])
                                        assert '这是先前字幕片段的解读。' not in str(calls[-2:])
                                        assert not calls[-1]['role_input']['dialogue'].get('video_topic_sharing')
                                if qq_history in ('qq-quiet', 'qq-quiet-forgotten'):
                                    app.close()
                                    _study_after_discussion(home, clock, qq_history,
                                        qq_miss=lambda app, text: private_turn(app, 43, text, True))
                                    assert not platform['sent']
                                return
                            if qq_choice:
                                exchange = result['exchange_record_id']
                                dispatch(app, dict(operation='language-feedback', exchange_record_id=exchange,
                                    sample=dict(sample_id='direct-review', review_target=exchange, mode='CASUAL',
                                        context='SYNTHETIC', candidate_response=result['text'],
                                        provenance='USER_PROVIDED_REVIEW', human_judgment='PARTIAL',
                                        observed_at_us=clock.utc_now_us(), video_topic_sharing=qq_choice)))
                            if qq_history == 'qq-welcome-rebound':
                                cfg = load_config(home)
                                update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                                    'qq_channels':(private.model_copy(update={'sender_id':'45', 'target_id':'45'}),)}),
                                    expected_revision=cfg.revision)
                            if qq_history == 'qq-quiet-forgotten':
                                app.forget(message_ids[n])
                            clock.advance((3601 if qq_choice else 86401) * SECOND)
                            continue
                        if n == 42 and (qq_choice or qq_history == 'qq-switched'):
                            assert 'qq-feedback' not in str(calls)
                            assert 'SYNTHETIC_OLD_ROUTE' not in str(calls)
                        current, = app.shared.inbox(privacy=('PROJECT',))['items']
                        assert current['delivery'] == 'NONE' and current['video_topic_sharing'] == (choice or 'DEFAULT')
                        assert current['shared_video_reply'] == 'RETAINED_REPLY'
                        if n == 41:
                            first_question = result['message_memory_id']
                            if qq_choice or qq_history == 'qq-switched':
                                exchange = result['exchange_record_id']
                                sample = dict(sample_id='qq-feedback', review_target=exchange, mode='CASUAL',
                                    context='SYNTHETIC_OLD_ROUTE', candidate_response=result['text'],
                                    provenance='USER_PROVIDED_REVIEW', human_judgment='ACCEPTED',
                                    observed_at_us=clock.utc_now_us(), video_topic_sharing=qq_choice or 'WELCOME')
                                dispatch(app, dict(operation='language-feedback', exchange_record_id=exchange, sample=sample))
                                invited, = app.shared.inbox(privacy=('PROJECT',))['items']
                                assert invited['video_topic_sharing'] == (qq_choice or 'WELCOME') and invited['delivery'] == 'NONE'
                        elif qq_history == 'qq-switched':
                            exchange = result['exchange_record_id']
                            dispatch(app, dict(operation='language-feedback', exchange_record_id=exchange, sample=dict(
                                sample_id='current-route', review_target=exchange, mode='CASUAL',
                                context='SYNTHETIC_NEW_ROUTE', candidate_response=result['text'],
                                provenance='USER_PROVIDED_REVIEW', human_judgment='ACCEPTED',
                                observed_at_us=clock.utc_now_us())))
                        elif qq_history == 'qq-temporary':
                            app.forget(first_question)
                            receipt(41, False)
                    if n == 41 and qq_history not in ('qq-pause', 'qq-welcome-now'):
                        clock.advance((3601 if qq_history == 'qq-recent' else 86401) * SECOND)
                    if (n == 41 and qq_history == 'qq-switched') or (n == 42 and qq_history == 'qq-rebound'):
                        cfg = load_config(home)
                        other = private.model_copy(update={'channel_id':'replacement'})
                        update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                            'qq_channels':(other,group)}), expected_revision=cfg.revision)
                if qq_choice:
                    with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                          LifeApplication(home, clock=clock, router=router) as app):
                        app.pause()
                        app.forget(first_question)
                        again = private_turn(app, 43, '之前那道光划过，你怎么看？', True)
                        assert again['text'] == '这是先前字幕片段的解读。'
                        assert all('video_topic_sharing' not in c['role_input']['dialogue'] for c in calls)
                        assert not platform['sent']
                    return
                _study_after_discussion(home, clock, qq_history,
                                        qq_miss=lambda app, text: private_turn(app, 43, text, True))
                if qq_history == 'qq-switched':
                    clock.advance(86401 * SECOND)
                    with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                          LifeApplication(home, clock=clock, router=router) as app):
                        app.pause()
                        reviewed = private_turn(app, 44, '那道光划过时还有别的细节吗？', True)
                        assert reviewed['text'] == '沿着上回的字幕解读，留意光尾。'
                        assert len(calls) == 2 and all('SYNTHETIC_NEW_ROUTE' in c['context_json'] for c in calls)
                        assert 'video_topic_sharing' not in calls[-1]['role_input']['dialogue']
                        assert 'SYNTHETIC_OLD_ROUTE' not in str(calls)
                assert not platform['sent']
                return
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.pause()
                from tests.living_release_v4.test_platform_runtime import equip
                direct = equip(app, private, url, with_grant=False)
                public = QQReplyWorkflow(app, group, transport(url))
                if titled:
                    def turn(n, retain):
                        platform['messages'][n] = dict(message_id=n, time=n, sender={'user_id':'43'},
                            message_type='private', message=title_question)
                        if scene_change:
                            platform['messages'][n]['message'] = '《银河》里“流星轨迹”那一段呢？'
                            assert direct.ingress.receive(n)['text'] == '你指哪一部？'
                            platform['messages'][n+10] = dict(platform['messages'][n], message_id=n+10,
                                message=[{'type':'reply', 'data':{'id':str(n)}},
                                         {'type':'text', 'data':{'text':'说错了，改成“字幕”'}}])
                            n += 10
                        return direct.ingress.receive(n, retain_shared_life=retain)
                    return check_title(app, calls, turn)
                for n, flow in enumerate((direct, public, direct, direct), 41):
                    platform['messages'][n] = {'message_id':n, 'time':n, 'sender':{'user_id':'43'},
                        'message_type':flow.channel.target_kind, 'group_id':77,
                        'message': f'怎么看 {bvid}？' if flow is public else '之前那道光划过，你怎么看？'}
                    if n == 43:
                        result = direct.ingress.receive(n, retain_shared_life=True)
                        assert result['exchange_record_id']
                        assert 'shared_video_reply' not in result  # No project note receipt grant.
                        assert not app.shared.revisited_video_discussions({topic}, clock.utc_now_us())
                        current, = app.shared.inbox(privacy=('PROJECT',))['items']
                        assert current['delivery'] == 'NONE' and current['shared_video_reply'] == 'RETAINED_REPLY'
                        if disable_qq:
                            cfg = load_config(home)
                            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'shared_presence':False}),
                                          expected_revision=cfg.revision)
                            app.platforms.refresh()
                            item, = app.shared.inbox(privacy=('PROJECT',))['items']
                            assert 'shared_video_reply' not in item and 'video_topic_sharing' not in item
                        else:
                            app.forget(alias if later_name else shared)
                        continue
                    result = flow.ingress.receive(n, topic=topic) if flow is public else flow.receive(n)
                    if n == 41:
                        assert result['text'] == '这是先前字幕片段的解读。'
                        assert {shared,interpreted} <= set(calls[-1]['source_context_refs'])
                        if later_name:
                            assert alias in calls[-1]['source_context_refs']
                        if split:
                            assert series in calls[-1]['source_context_refs']
                            assert other_thread not in calls[-1]['source_context_refs']
                    else:
                        if later_name:
                            assert all(alias not in c['source_context_refs'] for c in calls[-2:])
                        if (later_name or disable_qq) and flow is direct:
                            # Withdrawing the later name leaves the earlier
                            # summary available, but no longer locates the clip.
                            assert result['text'] == '还需要一些线索。'
                            assert all(interpreted not in c['source_context_refs'] for c in calls[-2:])
                        else:
                            assert all(not {shared,interpreted}.intersection(c['source_context_refs']) for c in calls[-2:])
                            assert '流星轨迹的字幕' not in str(calls[-2:])
                    assert not result.get('exchange_record_id')
                assert all('video_reference' not in call['role_input']['dialogue'] for call in calls)
                assert all('video_discussion_history' not in call['role_input']['dialogue'] for call in calls)
                assert len(calls) == 8 and not platform['sent'] and not app.runtime.store.all('actions')
                return

    with (relay(home, 'CHAT', renderer=render, meaning_builder=terms, context_limit=budget) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        assert identity == app.runtime.identity_id
        assert not list(app.shared._video_topics(clock.utc_now_us()))
        def follow(key, retain=False):
            return app.surfaces.receive(SurfaceObservation(binding_id=surface_id, event_id=key,
                topic='night-sky', retain_shared_life=retain, text=f'上次的 {bvid} 你怎么理解那一段？'))

        def paraphrase(key, retain=False):
            return app.surfaces.receive(SurfaceObservation(binding_id=surface_id, event_id=key,
                topic='night-sky', retain_shared_life=retain, text='之前说那道光划过天际的片段，你怎么看？'))

        if same_title:
            def scene(key, *details):
                names = ('《银河漫游》', '更正一下，改成《银河》') if revised else ('《银河》',)
                if split_alias:
                    names = ('《星汉》',)
                parts = (*names, *details, '那一段还记得吗？' if unhinted else '那道光划过时呢？')
                if followup:
                    clue = f'“{details[0]}”' if details else ''
                    parts = (f'《银河漫游》里{clue}那一段还记得吗？', '更正一下，改成' + names[0])
                if scene_change:
                    parts = ('《银河》里“流星轨迹”那一段呢？',)
                    if details:
                        parts += (f'说错了，改成「{details[0]}」',)
                    else:
                        parts = ('《银河》', '里“流星轨迹”那一段呢？')
                seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(
                    binding_id=surface_id, event_id=f'{key}.{i}', topic=topic, text=fragment)
                    for i, fragment in enumerate(parts)))
                assert seq['coalesced'] and not seq['delivered']
                return seq['results'][-1]['text']

            assert scene('ambiguous') == '你指哪一部？'
            assert scene('target', '字幕') == '这是先前字幕片段的解读。'
            assert {shared, interpreted, title_id} <= set(calls[-1]['source_context_refs'])
            assert competing not in calls[-1]['source_context_refs']
            item, = app.shared.inbox(privacy=('PROJECT',))['items']
            assert item['shared_video_reply'] == 'NO_RETAINED_REPLY' and item['delivery'] == 'NONE'
            app.forget(title_id)
            import json
            blocks = json.loads(calls[-1]['context_json'])['blocks']
            assert any(block['kind'] == 'PERSON_SELF' for block in blocks)
            proof = {shared, title_id, alias_id} if split_alias else {shared, title_id}
            assert any(set(block['source_memory_ids']) == proof
                       and 'individual_summaries' in block['data_json'] for block in blocks)
            if split_alias or scene_change:
                grouped, = (b for b in blocks if set(b['source_memory_ids']) == proof)
                data = json.loads(grouped['data_json'])
                assert data['shared_summary_metadata'] == {
                    'binding_id': 'cloud.cli', 'topic': topic, 'epistemic': 'EXPLICIT_USER_STATEMENT_NOT_WORLD_TRUTH'}
                rows = data['individual_summaries']
                assert [row['memory_id'] for row in rows] == grouped['source_memory_ids']
                assert {row['event_id'] for row in rows} == ({'title', 'together'} | ({'title-alias'} if split_alias else set()))
                if split_alias:
                    assert {row['memory_id']: row['text'] for row in rows}[alias_id] == '《银河》又名《星汉》。'
            if revised or (split_alias and not followup):
                from nana_core.continuity.memory import MemoryService
                key = 'local_receipt_times_in_source_memory_order'
                receipts, = (block for block in blocks if key in block['data_json'])
                sources = receipts['source_memory_ids']
                assert len(sources) == len(set(sources)) == (3 if split_alias else 4)
                memory = MemoryService(app.runtime.store)
                times = json.loads(receipts['data_json'])[key]
                assert times == {field:[memory.read(mid)[field] for mid in sources]
                                 for field in ('event_time_us', 'observed_time_us', 'ingested_time_us')}
            assert scene('withdrawn', '字幕') == '你指哪一部？'
            assert not {interpreted, shared, competing, title_id}.intersection(calls[-1]['source_context_refs'])
            return
        if titled:
            def turn(n, retain):
                return app.surfaces.receive(SurfaceObservation(binding_id=surface_id, event_id=f'title-{n}',
                    topic=topic, text=title_question, retain_shared_life=retain))
            return check_title(app, calls, turn)
        if spaced:
            def sequence(key, clue):
                seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(binding_id=surface_id,
                    event_id=f'{key}-{i}', topic=topic, text=fragment)
                    for i, fragment in enumerate((clue, '那道光划过天际的片段呢？'))))
                assert seq['coalesced'] and not seq['delivered']
                return seq['results'][-1]['text']
            assert paraphrase('alone')['text'] == '你指哪一部？'
            assert sequence('together', '字幕') == '这是先前字幕片段的解读。'
            assert {shared, interpreted} <= set(calls[-1]['source_context_refs'])
            assert other_clip not in calls[-1]['source_context_refs']
            assert sequence('unknown', '配乐') == '你指哪一部？'
            app.forget(shared)
            assert sequence('withdrawn', '字幕') == '你指哪一部？'
            assert all(interpreted not in c['source_context_refs'] for c in calls[-2:])
            return
        if busy:
            assert paraphrase('two-clips')['text'] == '你指哪一部？'
            assert not {shared, interpreted, other_clip}.intersection(calls[-1]['source_context_refs'])
            assert recaps.isdisjoint(calls[-1]["source_context_refs"])
            assert bvid not in str(calls[-1])
            app.forget(other_clip)
            assert paraphrase('one-clip')['text'] == '这是先前字幕片段的解读。'
            assert {shared, interpreted} <= set(calls[-1]['source_context_refs'])
            assert shared not in calls[-2]['source_context_refs']
            app.forget(shared)
            assert paraphrase('no-discussion')['text'] == '还需要一些线索。'
            assert not {shared, interpreted, other_clip}.intersection(calls[-1]['source_context_refs'])
            assert len(calls) == 6 and not app.runtime.store.all('actions')
            return
        if later_name:
            def status():
                current, = app.shared.inbox(privacy=('PROJECT',))['items']
                return current['shared_video_reply'], current['delivery'], current['video_topic_sharing']
            assert status() == ('NO_RETAINED_REPLY', 'NONE', 'DEFAULT')
            reply = paraphrase('later', retain=True)
            assert reply['text'] == '这是先前字幕片段的解读。' and not reply['delivered']
            assert {interpreted, shared, alias} <= set(calls[-1]['source_context_refs'])
            assert status() == ('RETAINED_REPLY', 'NONE', 'DEFAULT')
            if split:
                import json
                blocks = json.loads(calls[-1]['context_json'])['blocks']
                assert any(block['kind'] == 'PERSON_SELF' for block in blocks)
                grouped, = (block for block in blocks if block['kind'] == 'MEMORY'
                            and series in block['source_memory_ids'])
                rows = json.loads(grouped['data_json'])['individual_summaries']
                assert [row['memory_id'] for row in rows] == grouped['source_memory_ids']
                assert len(grouped['source_evidence_ids']) == len(grouped['source_event_ids']) == len(rows) == 3
                actual = {row['memory_id']: row['text'] for row in rows}
                assert '光尾' in actual[alias] and '夜航' in actual[series] and '流星轨迹' in actual[shared]
                assert series in calls[-1]['source_context_refs']
                assert other_thread not in calls[-1]['source_context_refs']
                app.forget(series)
                assert status() == ('NO_RETAINED_REPLY', 'NONE', 'DEFAULT')
                assert paraphrase('other-thread')['text'] == '还需要一些线索。'
                assert interpreted not in calls[-1]['source_context_refs']
                return
            if pair_name:
                clues = ('光尾与夜航', '流星轨迹与字幕') if multi else ('光尾', '流星轨迹')
                for i, keyword in enumerate(clues):
                    other, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=f'other-name-{i}',
                        topic=topic, text='另一部也这样叫', approved_summary=f'BV1t55v6DE2x 里的{keyword}。',
                        summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
                    if not i:
                        other_alias = other
                        assert paraphrase('specific')['text'] == '这是先前字幕片段的解读。'
                    else:
                        assert paraphrase('uncertain')['text'] == '你指哪一部？'
                        assert not {interpreted, shared, alias}.intersection(calls[-1]['source_context_refs'])
                        assert bvid not in str(calls[-1])
                app.forget(other_alias)
            app.forget(alias)
            assert status() == ('NO_RETAINED_REPLY', 'NONE', 'DEFAULT')
            assert paraphrase('withdrawn')['text'] == '还需要一些线索。'
            assert interpreted not in calls[-1]['source_context_refs'] and '光尾' not in calls[-1]['context_json']
            if multi:
                for i, word in enumerate(('夜航', '光尾')):
                    app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=f'split-name-{i}',
                        topic=topic, text='后续补充', approved_summary=f'{bvid} 的{word}。',
                        summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
                assert paraphrase('separate-mentions')['text'] == '还需要一些线索。'
                assert interpreted not in calls[-1]['source_context_refs']
            assert follow('still-explicit')['text'] == '这是先前字幕片段的解读。'
            assert not app.runtime.store.all('actions')
            return
        first = paraphrase('indirect', retain=natural or quiet_return)
        assert first['text'] == '这是先前字幕片段的解读。'
        assert len(calls) == 2 and {shared, interpreted} <= set(calls[-1]['source_context_refs'])
        assert interpreted not in calls[0]['source_context_refs']
        if quiet_return:
            assert first['exchange_record_id'] and not first['delivered']
            expected = 'SHARE_INTENT_DELIVERY_UNVERIFIED' if mixed_visits else 'CHOSE_SILENCE'
            assert calls[-1]['role_input']['dialogue']['video_reference'] == expected
            if quiet_forgotten:
                app.forget(first['message_memory_id'])
            def add_clip():
                nonlocal bvid, interpreted
                # A different reading with its own summary and decision by C.
                bvid = 'BV1t55v6DE3a'
                clock.advance(6 * SECOND)
                adapter = BilibiliSourceAdapter(app)
                mid2 = adapter.ingest(PublicReading(bvid, 'VIDEO_READING', clock.utc_now_us(),
                    {'bvid':bvid, 'subtitle_segments':[{'text':'Another passage'}],
                     'coverage':'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
                with provider_harness(proposer=propose) as (transport, _):
                    session = CognitionSession(app.runtime, transport, app.policy)
                    proposal = session.execute(session.prepare('video.series', 'INTERPRET', (mid2,), pinned_only=True))
                    interpreted = adapter.apply_proposal(mid2, session, proposal['record_id'])['derived_memory_id']
                app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='series-clip',
                    topic=topic, text='另一段', approved_summary=f'我们讨论了 {bvid} 的片尾字幕。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
                clock.advance(6 * SECOND)
                offer = app.shared.opportunity()
                for _ in range(8):
                    app.runtime.step()
                    if app.runtime.store.one('runtime_queue', offer['queue_id'])['state'] == 'DONE':
                        break
                app.shared.reconcile()
            if mixed_visits:
                need_rest(app.runtime)
            if recovered:
                need_rest(app.runtime, 'COUNTER')
            if series:
                initial = bvid, interpreted
                add_clip()
            app.close()
            clock.advance((3601 if quiet_pair else 86401) * SECOND)
            with LifeApplication(home, clock=clock, router=router) as app:
                app.pause()
                reply = follow('returned', retain=True)
                assert reply['text'] == ('这是先前字幕片段的解读。' if quiet_forgotten
                                         else '接着聊夜空吧。这次我想说的是片尾那段字幕。' if series
                                         else '接着上次的字幕聊，这次可以看看那道光的轨迹。')
                dialogue = calls[-1]['role_input']['dialogue']
                assert dialogue['video_reference'] == ('SHARE_INTENT_DELIVERY_UNVERIFIED' if recovered else 'CHOSE_SILENCE')
                assert not dialogue.get('video_topic_sharing') and not reply['delivered']
                items = app.shared.inbox(privacy=('PROJECT',))['items']
                if mixed_visits or recovered:
                    assert len(items) == 1 and items[0]['delivery'] == 'NONE'
                    assert items[0]['shared_video_reply'] == (
                        'NO_RETAINED_REPLY' if mixed_visits and quiet_forgotten else 'RETAINED_REPLY')
                else:
                    assert not items
                assert not app.runtime.store.all('actions')
                assert not app.shared.revisited_video_discussions({topic}, clock.utc_now_us())
                if quiet_pair:
                    assert initial[1] not in calls[-1]['source_context_refs']
                    assert bool(app.shared.study_discussions({topic}, clock.utc_now_us())) != quiet_forgotten
                if long_visit:
                    for n in range(15):
                        clock.advance(SECOND)
                        turn = follow(f'continued-{n}', retain=True)
                        assert turn['exchange_record_id'] and not turn['delivered']
                if retract_return:
                    app.forget(reply['message_memory_id'])
                if next_clip:
                    app.pause(False)
                    add_clip()
            if repeated:
                clock.advance((3601 if same_evening else 86401) * SECOND)
                with LifeApplication(home, clock=clock, router=router) as app:
                    app.pause()
                    if back_to_first:
                        middle = interpreted
                        if pair_return:
                            assert bool(app.shared.study_discussions({topic}, clock.utc_now_us())) != retract_return
                        bvid, interpreted = initial
                        returned = follow('third', retain=True)
                        assert returned['text'] == ('接着上次的字幕聊，这次可以看看那道光的轨迹。' if retract_return
                                                    else '几次聊到夜空，这段字幕里有什么让你停下来的地方？')
                        assert middle not in calls[-1]['source_context_refs']
                    elif next_clip:
                        returned = follow('third', retain=True)
                        assert returned['text'] == ('接着聊夜空吧。这次我想说的是片尾那段字幕。' if retract_return
                                                    else '几次聊到夜空，这段字幕里有什么让你停下来的地方？')
                    else:
                        returned = paraphrase('third', retain=True)
                        assert returned['text'] == ('接着上次的字幕聊，这次可以看看那道光的轨迹。' if retract_return
                                                    else '这次再聊那道光，你最在意的是字幕里的哪一句？')
                    dialogue = calls[-1]['role_input']['dialogue']
                    assert not dialogue.get('video_topic_sharing') and not returned['delivered']
                    assert not app.shared.inbox(privacy=('PROJECT',))['items']
                    assert not app.runtime.store.all('actions')
                    # Explicitly retained Space speech remains eligible for
                    # normal personal recall until withdrawn. The history
                    # signal itself contains no earlier wording.
                    assert reply['text'] not in str(dialogue)
                    if retract_return:
                        assert reply['text'] not in str(calls[-1])
                    if long_visit:
                        app.forget(returned['message_memory_id'])
                        app.forget(first['message_memory_id'])
                if long_visit:
                    with LifeApplication(home, clock=clock, router=router) as app:
                        app.pause()
                        again = paraphrase('without-first', retain=True)
                        # The continuation depended on the first visit too.
                        assert 'video_discussion_history' not in calls[-1]['role_input']['dialogue']
                        assert again['text'] == '这是先前字幕片段的解读。'
                        assert not again['delivered']
                return
            # Two self-initiated visits can influence study without
            # implying a share. Hold topic fixed across the two gaps.
            _study_after_discussion(home, clock, 'withdrawn-clip' if quiet_forgotten else 'clips', surface_id)
            return
        if not natural:
            prior = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='prior',
                topic=topic, text=f'那段 {bvid}，当时你想跟我聊吗？'))
            expected = ('这是先前字幕片段的解读。' if corrected else
                        '我当时想先安静一下。' if recovery else '我当时有想聊这段字幕。')
            assert prior['text'] == expected and not prior['delivered']
            assert calls[-1]['role_input']['dialogue'].get('video_reference') == calls[1]['role_input']['dialogue'].get('video_reference')
            assert 'video_reference' not in calls[-2]['role_input']['dialogue']
        if corrected:
            assert previous not in calls[-1]['source_context_refs'] and '流星轨迹' not in str(calls)
            assert not app.shared.inbox(privacy=('PROJECT',))['items']
            assert not list(app.shared._video_topics(clock.utc_now_us()))
            assert not app.runtime.store.all('actions')
            assert follow('revised')['text'] == '这是先前字幕片段的解读。'
            assert {shared, interpreted} <= set(calls[-2]['source_context_refs'])
            app.forget(shared)
            assert follow('retired')['text'] == '还需要一些线索。'
            return
        if recovery:
            assert not app.shared.inbox(privacy=('PROJECT',))['items']
            assert not app.runtime.store.all('actions')
            app.forget(shared)
            assert follow('retired')['text'] == '还需要一些线索。'
            return
        app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='another', topic='night-sky',
            text='另一部也提到这事', approved_summary='BV1t55v6DE2x 也拍了流星轨迹。',
            summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
        assert paraphrase('ambiguous', retain=not natural)['text'] == '你指哪一部？'
        assert bvid not in str(calls[-1]) and '这是先前字幕片段的解读。' not in str(calls[-1])
        assert 'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING' not in calls[-1]['context_json']

        from nana_core.contracts import CoreError
        app.presence('AVAILABLE', privacy_classes=('PUBLIC', 'PROJECT'))
        def hints():
            return app.shared.notification_inbox(privacy=('PUBLIC','PROJECT'))['items']

        candidate_id = item['candidate_record_id']
        assert [h['event_id'] for h in hints()] == ([] if natural else [candidate_id])
        def respond(key, topic='night-sky', retain=False):
            return app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key,
                topic=topic, text='你刚刚想聊哪一段？', shared_video_candidate_id=candidate_id,
                retain_shared_life=retain))

        with pytest.raises(CoreError, match='SHARED_VIDEO_REPLY_UNAVAILABLE'):
            respond('wrong-topic', topic='other')
        assert respond('transient')['text'] == '这是先前字幕片段的解读。'
        assert 'BV1t55v6DE2x' not in str(calls[-2:])
        assert calls[-1]['role_input']['dialogue']['video_reference'] == 'SHARE_INTENT_DELIVERY_UNVERIFIED'
        assert bool(hints()) == (not natural)
        noted = first if natural else respond('remember-response', retain=True)
        assert noted['exchange_record_id'] and not noted['delivered'] and not hints()
        current, = app.shared.inbox(privacy=('PROJECT',))['items']
        assert current['delivery'] == 'NONE' and current['shared_video_reply'] == 'RETAINED_REPLY'
        def review(key, preference=None, *, observed=None):
            from nana_core.life.control import dispatch
            exchange = noted['exchange_record_id']
            sample = dict(sample_id=key, review_target=exchange, mode='CASUAL', context='SYNTHETIC',
                          candidate_response=noted['text'], provenance='USER_PROVIDED_REVIEW',
                          human_judgment='REJECTED', observed_at_us=clock.utc_now_us() if observed is None else observed)
            if preference:
                sample['video_topic_sharing'] = preference
            return dispatch(app, {'operation':'language-feedback', 'exchange_record_id':exchange, 'sample':sample})

        if opinion:
            previous = clock.utc_now_us()
            if opinion == 'pause':
                clock.advance(SECOND)
            review('first-review', {'pause':'PAUSE', 'welcome':'WELCOME'}.get(opinion))
    clock.advance((3601 if same_day or study == 'study-recent' else 86401) * SECOND)
    if opinion:
        with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
              LifeApplication(home, clock=clock, router=router) as app):
            app.pause()
            expected = {'pause':'这次只聊你问的字幕。', 'welcome':'记得你愿意再聊这个话题。'}
            if revisit == 'withdrawn-history':
                app.forget(noted['message_memory_id'])
            if split_return:
                seq = app.surfaces.receive_sequence(tuple(SurfaceObservation(binding_id=surface_id,
                    event_id=f'revisit-{i}', topic='night-sky', text=part, retain_shared_life=True)
                    for i, part in enumerate(('今晚天气不错。', f'上次的 {bvid} 你怎么理解那一段？'))))
                assert not seq['coalesced'] and not seq['delivered']
                first_part, result = seq['results']
                assert first_part['exchange_record_id'] != result['exchange_record_id']
                assert first_part['message_memory_id'] in calls[-1]['source_context_refs']
            else:
                result = follow('revisit', retain=revisit in ('return', 'forgotten-return'))
            if revisit == 'withdrawn-history':
                assert 'video_discussion_history' not in calls[-1]['role_input']['dialogue']
                assert result['text'] == '这是先前字幕片段的解读。' and not result['delivered']
                return
            if revisit:
                assert calls[-1]['role_input']['dialogue'].get('video_discussion_history') == 'PRIOR_EXCHANGE'
                assert 'video_discussion_history' not in calls[-2]['role_input']['dialogue']
                assert 'video_topic_sharing' not in calls[-1]['role_input']['dialogue']
                assert result['text'] == '接着上次的字幕聊，这次可以看看那道光的轨迹。'
                assert noted['message_memory_id'] not in calls[-1]['primary_source_refs']
            else:
                assert result['text'] == expected.get(opinion, '这是先前字幕片段的解读。'), result
            assert not result['delivered'] and 'video_topic_sharing' not in calls[0]['role_input']['dialogue']
            assert 'first-review' not in str(calls)
            other = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='other-thread',
                topic='night-sky', thread_id='elsewhere', text=f'还记得 {bvid} 吗？',
                retain_shared_life=revisit == 'other-thread'))
            assert other['text'] == '这是先前字幕片段的解读。'
            assert 'video_discussion_history' not in calls[-1]['role_input']['dialogue']
            assert 'video_topic_sharing' not in calls[-1]['role_input']['dialogue']
            if study == 'study-long':
                for n in range(15):
                    clock.advance(SECOND)
                    repeated = follow(f'continued-{n}', retain=True)
                    assert repeated.get('shared_video_reply') == 'RETAINED_REPLY' and not repeated['delivered'], repeated
                assert app.shared.revisited_video_discussions({'night-sky'}, clock.utc_now_us())
            if revoke_welcome:
                from nana_core.life.config import update_config
                cfg = app.config
                cli, space = cfg.surface_bindings
                narrowed = space.model_copy(update={'permitted_privacy': ('PUBLIC',)})
                update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
                    'surface_bindings':(cli, narrowed)}), expected_revision=cfg.revision)
                item, = app.shared.inbox(privacy=('PROJECT',))['items']
                assert item['shared_video_reply'] == 'NO_RETAINED_REPLY'
                assert item['video_topic_sharing'] == 'DEFAULT' and item['delivery'] == 'NONE'
            if revisit == 'forgotten-return':
                app.forget(result['message_memory_id'])
            app.pause(False)
        if study:
            return _study_after_discussion(home, clock, study, 'cloud.cli' if study == 'study-cli' else surface_id)
        with LifeApplication(home, clock=clock) as app, provider_harness(proposer=propose) as (transport, _):
            r = app.runtime
            assert r.identity_id == identity
            second = 'BV1t55v6DE3a'
            adapter = BilibiliSourceAdapter(app)
            mid2 = adapter.ingest(PublicReading(second, 'VIDEO_READING', clock.utc_now_us(),
                {'bvid':second, 'subtitle_segments':[{'text':'Another passage'}],
                 'coverage':'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
            session = CognitionSession(r, transport, app.policy)
            proposal = session.execute(session.prepare('video.second', 'INTERPRET', (mid2,), pinned_only=True))['record_id']
            second_interpretation = adapter.apply_proposal(mid2, session, proposal)['derived_memory_id']
            app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='second-clip',
                topic=topic, text='另一段', approved_summary=f'我们讨论了 {second} 的片尾字幕。',
                summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
            if opinion in ('welcome', 'neutral'):
                clock.advance(SECOND)
                topic = 'ocean'
                third = 'BV1t55v6DE4b'
                mid3 = adapter.ingest(PublicReading(third, 'VIDEO_READING', clock.utc_now_us(),
                    {'bvid':third, 'subtitle_segments':[{'text':'Waves'}],
                     'coverage':'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
                proposal = session.execute(session.prepare('video.third', 'INTERPRET', (mid3,), pinned_only=True))['record_id']
                adapter.apply_proposal(mid3, session, proposal)
                ocean, = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id='third-clip',
                    topic=topic, text='后来又聊了海浪', approved_summary=f'讨论了 {third} 的海浪。',
                    summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids']
                if forget_ocean:
                    app.forget(ocean)
            app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
            offer = app.shared.opportunity()
            chosen = 'ocean' if (revoke_welcome or (opinion == 'neutral' and not forget_ocean and revisit != 'return')) else 'night-sky'
            assert offer['video_discussion_opportunity'] == chosen
            for _ in range(8):
                r.step()
                q = r.store.one('runtime_queue', offer['queue_id'])
                if q['state'] == 'DONE':
                    break
            cycle = r.subject.result(r.store.one('subject_cycles', q['cycle_id']))
            app.shared.reconcile()
            assert cycle.intention.behavior == ('STAY_SILENT' if opinion == 'pause' else 'SOCIALIZE')
            assert bool(hints()) == (opinion != 'pause')
            if opinion in ('welcome', 'neutral'):
                latest = app.shared.inbox(privacy=('PROJECT',))['items'][0]
                assert latest['topic'] == chosen
                assert latest['delivery'] == 'NONE' and latest['shared_video_reply'] == 'NO_RETAINED_REPLY'
                if revoke_welcome:
                    assert latest['video_topic_sharing'] == 'DEFAULT' and not app.runtime.store.all('actions')
                    return
                assert latest['video_topic_sharing'] == ('WELCOME' if opinion == 'welcome' else 'DEFAULT')
            if opinion == 'ordinary' or compare_pending:
                # Two different clips, one topic still waiting for a reply.
                topic = 'night-sky'
                first_hint, = hints()
                clock.advance(6 * SECOND)
                def new_clip(key, another):
                    mid4 = adapter.ingest(PublicReading(another, 'VIDEO_READING', clock.utc_now_us(),
                        {'bvid':another, 'subtitle_segments':[{'text':'Further passage'}],
                         'coverage':'SUBTITLE_EXCERPT_NOT_VISUAL_VIEWING'}, 'SYNTHETIC_FIXTURE'))
                    proposal = session.execute(session.prepare('video.'+key, 'INTERPRET', (mid4,), pinned_only=True))['record_id']
                    adapter.apply_proposal(mid4, session, proposal)
                    app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key+'-clip',
                        topic=topic, text='还有一段', approved_summary=f'我们讨论了 {another} 的开头字幕。',
                        summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
                new_clip('more', 'BV1t55v6DE5c')
            if opinion == 'ordinary':
                more = app.shared.opportunity()
                assert more['video_discussion_opportunity'] == topic
                for _ in range(8):
                    r.step()
                    if r.store.one('runtime_queue', more['queue_id'])['state'] == 'DONE':
                        break
                app.shared.reconcile()
                pending = [c for c in app.shared.inbox(privacy=('PROJECT',))['items']
                           if c['shared_video_reply'] == 'NO_RETAINED_REPLY']
                assert len(pending) == 2 and all(c['delivery'] == 'NONE' for c in pending)
                clock.advance(6 * SECOND)
                new_clip('later', 'BV1t55v6DE6d')
                # A short inbox page is not a response to the older clip.
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(app.shared, '_INBOX_PAGE_ITEMS', 1)
                    assert len(app.shared.inbox(privacy=('PROJECT',))['items']) == 1
                    assert not list(app.shared._video_topics(clock.utc_now_us()))
                assert not list(app.shared._video_topics(clock.utc_now_us()))
                assert hints() == [first_hint]
                review('later-pause', 'PAUSE')
                assert not hints()
                assert all(item['video_topic_sharing'] == 'PAUSE'
                           for item in app.shared.inbox(privacy=('PROJECT',))['items'])
                review('restore-default', 'DEFAULT')
                assert hints() == [first_hint]
                assert all(item['video_topic_sharing'] == 'DEFAULT'
                           for item in app.shared.inbox(privacy=('PROJECT',))['items'])
            if reopen:
                clock.advance(6 * SECOND)
                assert not list(app.shared._video_topics(clock.utc_now_us()))
                review('restore', 'DEFAULT')
                assert not list(app.shared._video_topics(clock.utc_now_us()))
                review('reopen', 'WELCOME')
                renewed = app.shared.opportunity()
                assert renewed and renewed['video_discussion_opportunity'] == 'night-sky'
                for _ in range(8):
                    r.step()
                    q = r.store.one('runtime_queue', renewed['queue_id'])
                    if q['state'] == 'DONE':
                        break
                renewed_cycle = r.subject.result(r.store.one('subject_cycles', q['cycle_id']))
                assert renewed_cycle.cycle_id != cycle.cycle_id
                assert renewed_cycle.intention.behavior == 'SOCIALIZE'
                app.shared.reconcile()
                assert len(hints()) == 1
                assert app.shared.inbox(privacy=('PROJECT',))['items'][0]['delivery'] == 'NONE'
            assert not r.store.all('actions') and not r.store.all('grants')
        if compare_pending:
            # Identical new clips and the same question. Only an opted-in
            # reply can resolve the outstanding candidate after a restart.
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.pause()
                candidate_id = first_hint['event_id']
                interpreted = second_interpretation
                reply = respond('second-passage', retain=compare_pending == 'answered')
                continued = not welcomed and compare_pending == 'answered'
                assert reply['text'] == (expected['welcome'] if welcomed else
                    '接着聊夜空吧。这次我想说的是片尾那段字幕。' if continued else '这是先前字幕片段的解读。')
                assert calls[-1]['role_input']['dialogue'].get('video_discussion_history') == (
                    'PRIOR_TOPIC_EXCHANGE' if continued else None)
                assert not reply['delivered']
                app.pause(False)
            with LifeApplication(home, clock=clock) as app:
                app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
                more = app.shared.opportunity()
                wanted = 'ocean' if compare_pending == 'pending' else 'night-sky'
                assert more['video_discussion_opportunity'] == wanted
                for _ in range(8):
                    app.runtime.step()
                    if app.runtime.store.one('runtime_queue', more['queue_id'])['state'] == 'DONE':
                        break
                app.shared.reconcile()
                newest = app.shared.inbox(privacy=('PROJECT',))['items'][0]
                assert newest['topic'] == wanted and newest['delivery'] == 'NONE'
                assert newest['video_topic_sharing'] == ('WELCOME' if welcomed and wanted == 'night-sky' else 'DEFAULT')
                assert not app.runtime.store.all('actions')
            return
        if reopen:
            with LifeApplication(home, clock=clock) as app:
                assert not list(app.shared._video_topics(clock.utc_now_us()))
        elif opinion == 'ordinary':
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
                assert hints() == [first_hint]
                candidate_id = first_hint['event_id']
                interpreted = second_interpretation
                assert not list(app.shared._video_topics(clock.utc_now_us()))
                if same_day:
                    assert not app.shared.revisited_video_discussions({'night-sky'}, clock.utc_now_us())
                if same_day == 'forgotten-topic':
                    app.forget(noted['message_memory_id'])
                    reply = respond('follow-waiting', retain=True)
                    assert reply['text'] == '这是先前字幕片段的解读。'
                    assert 'video_discussion_history' not in calls[-1]['role_input']['dialogue']
                    assert not reply['delivered'] and second_interpretation in calls[-1]['source_context_refs']
                    return
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(app.shared, '_INBOX_PAGE_ITEMS', 1)
                    newest, = app.shared.inbox(privacy=('PROJECT',))['items']
                    assert newest['candidate_record_id'] != candidate_id
                    # A shorter page must not promote another hint. A hidden
                    # item cannot be opened from a new home-page notification.
                    assert hints() == []
                    reply = respond('follow-waiting', retain=True)
                    assert [h['event_id'] for h in hints()] == [newest['candidate_record_id']]
                assert reply['text'] == '接着聊夜空吧。这次我想说的是片尾那段字幕。'
                assert 'video_discussion_history' not in calls[-2]['role_input']['dialogue']
                assert noted['message_memory_id'] not in calls[-1]['primary_source_refs']
                assert 'video_topic_sharing' not in calls[-1]['role_input']['dialogue']
                assert second_interpretation in calls[-1]['source_context_refs']
                assert reply['exchange_record_id'] and not reply['delivered']
                next_hint, = hints()
                assert next_hint['event_id'] == pending[0]['candidate_record_id']
                waiting, = app.shared._video_topics(clock.utc_now_us())
                assert waiting['topic'] == 'night-sky' and waiting['user_preference'] == 'UNKNOWN'
                assert not app.runtime.store.all('actions')
                if same_day == 'withdrawn-clip':
                    app.forget(reply['message_memory_id'])
            # The second retained reply was about another clip in
            # this conversation. Follow its effect through C/G and restart.
            clock.advance(86401 * SECOND)
            _study_after_discussion(home, clock, 'withdrawn-clip' if same_day == 'withdrawn-clip' else 'clips')
        elif opinion == 'welcome':
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.pause()
                invited = follow('invited', retain=True)
                assert invited['text'] == expected['welcome'] and invited['exchange_record_id']
                review('changed-mind', 'PAUSE')
                quiet = follow('now-quiet', retain=True)
                assert quiet['text'] == expected['pause'] and quiet['exchange_record_id']
                assert expected['welcome'] not in str(calls[-2:])
                review('clear-preference', 'DEFAULT')
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.pause()
                assert follow('no-preference')['text'] == '这是先前字幕片段的解读。'
                assert all(old not in str(calls[-2:]) for old in expected.values())
                assert all(item['delivery'] == 'NONE' for item in app.shared.inbox(privacy=('PROJECT',))['items'])
            from nana_core.life.config import load_config, update_config
            cfg = load_config(home)
            update_config(home, cfg.model_copy(update={'revision':cfg.revision+1, 'shared_presence':False,
                                                       'provider_calls_per_day':16}),
                          expected_revision=cfg.revision)
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.presence('AVAILABLE', privacy_classes=('PUBLIC','PROJECT'))
                assert not hints()
                app.pause()
                disabled = follow('sharing-disabled')
                assert len(calls) == 2, disabled
                assert all(old not in str(calls) for old in expected.values())
                assert not app.runtime.store.all('actions')
        elif opinion == 'pause':
            from nana_core.continuity.lived_language import video_sharing_preference
            with (relay(home, 'CHAT', renderer=render, meaning_builder=terms) as (router, calls),
                  LifeApplication(home, clock=clock, router=router) as app):
                app.pause()
                choice, evidence = video_sharing_preference(app.runtime.store, 'project-work', 'project-user', topic)
                assert choice == 'PAUSE'
                assert follow('pending')['text'] == expected['pause']
                app.forget(evidence)
                review('late-welcome', 'WELCOME', observed=previous)
                assert follow('withdraw-review')['text'] == '这是先前字幕片段的解读。'
                assert expected['pause'] not in str(calls[-2:])
                assert 'video_topic_sharing' not in calls[-1]['role_input']['dialogue']
                review('new-welcome', 'WELCOME')
                assert follow('welcomed-again')['text'] == expected['welcome']
        return
    with (relay(home, 'CHAT', renderer=render, meaning_builder=terms, context_limit=budget) as (router, calls),
          LifeApplication(home, clock=clock, router=router) as app):
        assert app.runtime.identity_id == identity
        app.presence('AVAILABLE', privacy_classes=('PUBLIC', 'PROJECT'))
        assert not hints()
        reply = follow('follow')
        assert reply['text'] == '这是先前字幕片段的解读。'
        assert len(calls) == 2 and all({shared, interpreted} <= set(c['source_context_refs']) for c in calls)
        assert all(mid not in c['source_context_refs'] for c in calls) and not reply['delivered']
        assert 'BV1t55v6DE2x' not in str(calls)
        app.forget(shared)
        assert not app.shared.inbox(privacy=('PROJECT',))['items']
        with pytest.raises(CoreError, match='SHARED_VIDEO_REPLY_UNAVAILABLE'):
            respond('no-longer-current')
        assert follow('withdrawn')['text'] == '还需要一些线索。'
        assert len(calls) == 4 and all('字幕片段的解读' not in c['context_json'] for c in calls[-2:])
        assert not app.runtime.store.all('actions')
