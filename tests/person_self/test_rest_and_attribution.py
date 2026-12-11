"""Synthetic dialogue/clock/transport; not a human naturalness qualification."""
import pytest

from nana_core.contracts import CoreError
from nana_core.continuity.dialogue_shadow.bridge import LiteralSpanInterpreter
from nana_core.continuity.open_agency.delivery import DeliveryAdmission, DeliveryPolicy
from nana_core.continuity.project_work.service import capture
from nana_core.continuity.subject import SubjectInput
from nana_core.continuity.subject.context_fit import REST_DELIVERY_TOPIC, depth_boundary
from nana_core.continuity.subject.growth_life import availability
from nana_core.continuity.subject.opportunities import ConcernCue, ShareAssessment
from nana_core.life.application import LifeApplication

from .conftest import initialize
from nana_core.presence.authority import VirtualClock
from tests.independent_life.test_dialogue import relay


@pytest.mark.parametrize('text', [
    '他说先不聊这个了', '小明说他不想聊', '她转述：不要研究这个',
    '别人说不要处理，不是我的要求', '「先不聊」是别人说的',
    '朋友引用『不要研究』', '他说晚安', '她说我回来了',
])
def test_reported_speech_never_installs_a_literal_user_boundary(text):
    meaning=LiteralSpanInterpreter().interpret(text)
    assert meaning.kind=='UNCLEAR' and meaning.basis=='UNREVIEWED_PROPOSAL'


@pytest.mark.parametrize('text,expected', [
    ('我先不聊这个了','DECLINE_DELIVERY'), ('不要研究这个数据','DECLINE_DEPTH'),
    ('晚安！','DECLINE_DELIVERY'), ('我先休息了','DECLINE_DELIVERY'),
    ('我回来了','REOPEN_DELIVERY'), ('我醒了','REOPEN_DELIVERY'),
])
def test_first_person_boundaries_remain_explicit(text,expected):
    meaning=LiteralSpanInterpreter().interpret(text)
    assert meaning.kind==expected and meaning.basis=='LITERAL_SPAN'


def social_cycle(app,key,*,optional=False,privacy="PROJECT"):
    r=app.runtime
    cue=ConcernCue(cue_kind='DISCOVERY',topic_key='independent-interest',
        motivation_source='RELATIONSHIP',availability='AVAILABLE',
        possible_behaviors=('SOCIALIZE','STAY_SILENT') if optional else ('SOCIALIZE',),
        share_assessment=ShareAssessment(relational_relevance='RELEVANT') if optional else None)
    mid=capture(r,key,cue.model_dump_json(),predicate='concern.independent-interest')
    domain, prefix = ('SOURCED_LIFE', 'local.rest.') if privacy=='PERSONAL' else ('DEVELOPMENT_MATERIAL', 'development.rest.')
    return r.subject.run(SubjectInput(domain=domain,source_key=prefix+key,
        kind='WAKE',origin='SELF_WAKE',entity_id=r.config.entity_id,scope=r.config.scopes[0],
        privacy_class=privacy,observed_at_us=r.clock.utc_now_us(),source_memory_ids=(mid,)))


def test_rest_is_delivery_only_survives_restart_and_rechecks_old_admission(tmp_path):
    home=tmp_path/'life'; initialize(home); clock=VirtualClock()
    resource='synthetic://recipient/project-user'
    def gate(app):
        return DeliveryAdmission(app.runtime.store,DeliveryPolicy(recipients=(resource,),
            privacy_classes=('PUBLIC','PROJECT'),quiet_start_utc_hour=0,quiet_end_utc_hour=0),
            scopes=('project-work',),privacy_classes=('PUBLIC','PROJECT'))
    with LifeApplication(home,clock=clock) as app:
        app.pause(); identity=app.runtime.identity_id
        app.presence('AVAILABLE',privacy_classes=('PUBLIC','PROJECT'))
        before=social_cycle(app,'before-rest')
        assert before.intention.kind=='SOCIAL_INTERACTION'
        desire=app.runtime.store.one('subject_intentions',before.intention_id)
        allowed=gate(app).assess(before,resource)
        assert allowed['result']=='ELIGIBLE'
        app.chat('晚安',privacy='PROJECT',message_id='sleep')
        assert depth_boundary(app.runtime.store,'project-user','project-work',REST_DELIVERY_TOPIC,('PROJECT',))[0]
        assert not depth_boundary(app.runtime.store,'project-user','project-work',REST_DELIVERY_TOPIC,('PROJECT',),purpose='COGNITION')[0]
        with pytest.raises(CoreError,match='DELIVERY_ADMISSION_STALE'):
            gate(app).require(allowed['record_id'],resource)
        app.presence('AVAILABLE',privacy_classes=('PUBLIC','PROJECT'))  # does not override rest declaration
        assert app.runtime.store.one('subject_intentions',before.intention_id)==desire
        assert gate(app).assess(before,resource)['result']=='DEFER_RECIPIENT_REST'
        assert app.shared.notification_inbox(privacy=('PROJECT',))['state']=='SILENT_RECIPIENT_REST'
        assert not app.runtime.store.all('actions') and not app.runtime.store.all('grants')
    clock.advance(60_000_000)
    with LifeApplication(home,clock=clock) as app:
        app.pause(); assert app.runtime.identity_id==identity
        assert app.shared.notification_inbox(privacy=('PROJECT',))['state']=='SILENT_RECIPIENT_REST'
        app.chat('我回来了',privacy='PROJECT',message_id='returned')
        assert not depth_boundary(app.runtime.store,'project-user','project-work',REST_DELIVERY_TOPIC,('PROJECT',))[0]
        app.presence('AVAILABLE',privacy_classes=('PUBLIC','PROJECT'))
        previous=app.runtime.subject.result(app.runtime.store.one('subject_cycles',before.cycle_id))
        assert previous.intention.kind=='SOCIAL_INTERACTION'
        assert gate(app).assess(previous,resource)['result']=='ELIGIBLE'
        assert not app.runtime.store.all('actions') and not app.runtime.store.all('grants')


def test_next_optional_share_reconsiders_a_recipient_rest_request(tmp_path):
    home=tmp_path/'life';initialize(home);clock=VirtualClock()
    with LifeApplication(home,clock=clock) as app:
        app.pause()
        runtime=app.runtime
        app.chat('这个话题可以再讨论',topic='independent-interest',privacy='PROJECT',message_id='welcome')
        welcome=social_cycle(app,'welcome',optional=True)
        assert welcome.intention.behavior=='SOCIALIZE'
        runtime.subject.transition_intention(welcome.intention_id,expected_revision=1,state='COMPLETED')

        clock.advance(1_000_000)
        rest=app.chat('我先休息了',privacy='PROJECT',message_id='recipient-rest')
        quiet=social_cycle(app,'during-rest',optional=True)
        assert (quiet.intention.kind,quiet.intention.behavior)==('NO_ACTION','STAY_SILENT')
        assert quiet.context_fit.allow_deepening and not quiet.context_fit.allow_delivery
        assert rest['message_memory_id'] in quiet.intention.source_ids
        assert any(m.source=='RELATIONSHIP' for m in quiet.motivations)

        clock.advance(1_000_000)
        app.chat('我回来了',privacy='PROJECT',message_id='recipient-returned')
        assert social_cycle(app,'after-rest',optional=True).intention.behavior=='SOCIALIZE'
        assert not runtime.store.all('actions') and not runtime.store.all('cognitive_requests')


@pytest.mark.parametrize("rest_privacy", ["PROJECT", "PERSONAL"])
def test_delayed_return_does_not_override_more_recent_rest_across_surfaces(tmp_path, rest_privacy):
    from nana_core.life.config import load_config, update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation

    home = tmp_path/'life'
    initialize(home)
    config = load_config(home)
    bindings = tuple(SurfaceBinding(binding_id=key, platform='cloud.local', surface='chat.direct', adapter='shadow.local',
                                    permitted_privacy=('PUBLIC','PROJECT','PERSONAL'))
                     for key in ('nana.space', 'nana.mobile'))
    update_config(home, config.model_copy(update={'revision':config.revision+1, 'surface_bindings':bindings}),
                  expected_revision=config.revision)
    clock = VirtualClock()
    clock.advance(60_000_000)
    with LifeApplication(home, clock=clock) as app:
        app.pause()
        rest_time = clock.utc_now_us()
        sleep = app.surfaces.receive(SurfaceObservation(binding_id='nana.space', event_id='sleep-recent',
            text='我先休息了', occurred_at_us=rest_time, privacy_class=rest_privacy))
        clock.advance(2_000_000)
        delayed_return = app.surfaces.receive(SurfaceObservation(binding_id='nana.mobile', event_id='return-older',
            text='我回来了', occurred_at_us=rest_time-1_000_000))
        assert delayed_return['text'] is None

        cycle = social_cycle(app, 'between-live-boundaries', optional=True)
        assert cycle.intention.behavior == 'STAY_SILENT'
        assert (sleep['message_memory_id'] in cycle.intention.source_ids) == (rest_privacy=='PROJECT')

        clock.advance(2_000_000)
        current_return = app.surfaces.receive(SurfaceObservation(binding_id='nana.mobile', event_id='return-recent',
            text='我回来了', occurred_at_us=clock.utc_now_us()))
        assert current_return['text'] == '欢迎回来。'
        delayed_rest = app.surfaces.receive(SurfaceObservation(binding_id='nana.space', event_id='sleep-delayed',
            text='我先休息了', occurred_at_us=rest_time))
        assert delayed_rest['text'] is None
        assert social_cycle(app, 'after-live-return', optional=True).intention.behavior == 'SOCIALIZE'
        assert not app.runtime.store.all('actions') and not app.runtime.store.all('cognitive_requests')


@pytest.mark.parametrize(('phrase','reason','may_think'), [
    ('我先不聊这个了', 'EXPLICIT_TOPIC_DECLINE_DELIVERY', True),
    ('不要研究这个数据', 'EXPLICIT_TOPIC_DECLINE_DEPTH', False),
])
def test_project_choice_respects_restricted_topic_boundaries_without_using_their_sources(
        tmp_path, phrase, reason, may_think):
    home = tmp_path/'life'
    initialize(home)
    with LifeApplication(home, clock=VirtualClock()) as app:
        app.pause()
        restricted = app.chat(phrase, topic='independent-interest', privacy='PERSONAL', message_id='restricted-topic')
        current = social_cycle(app, 'project-current', optional=True)
        assert current.intention.behavior == 'STAY_SILENT'
        assert not current.context_fit.allow_delivery and current.context_fit.allow_deepening == may_think
        assert restricted['message_memory_id'] not in current.context_fit.source_memory_ids
        assert restricted['message_memory_id'] not in current.intention.source_ids
        assert current.context_fit.reason == 'BOUNDARY_COVERAGE_UNKNOWN'

        owned = social_cycle(app, 'private-current', optional=True, privacy='PERSONAL')
        assert owned.intention.behavior == 'STAY_SILENT'
        assert owned.context_fit.reason == reason
        assert restricted['message_memory_id'] in owned.context_fit.source_memory_ids
        assert not app.runtime.store.all('actions') and not app.runtime.store.all('cognitive_requests')


def test_optional_share_preserves_uncertainty_when_recipient_boundary_is_unreadable(tmp_path):
    home=tmp_path/'life';initialize(home)
    with LifeApplication(home,clock=VirtualClock()) as app:
        app.pause()
        rest=app.chat('我先休息了',privacy='PERSONAL',message_id='private-rest')
        cycle=social_cycle(app,'project-share',optional=True)
        assert cycle.intention.behavior=='STAY_SILENT' and not cycle.context_fit.allow_delivery
        assert cycle.context_fit.reason=='BOUNDARY_COVERAGE_UNKNOWN'
        assert rest['message_memory_id'] not in cycle.context_fit.source_memory_ids
        assert rest['message_memory_id'] not in cycle.intention.source_ids
        assert not app.runtime.store.all('cognitive_requests') and not app.runtime.store.all('actions')


def test_model_cannot_close_global_rest_and_new_direct_dialogue_still_works(tmp_path):
    home=tmp_path/'life'; initialize(home)
    with relay(home,'DECLINE_DELIVERY') as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
        app.pause(); app.chat('小明说他不想聊',privacy='PROJECT',message_id='reported')
        assert len(requests)==1
        assert not depth_boundary(app.runtime.store,'project-user','project-work','daily',('PROJECT',))[0]
        assert not depth_boundary(app.runtime.store,'project-user','project-work',REST_DELIVERY_TOPIC,('PROJECT',))[0]
    home=tmp_path/'second-life'; initialize(home)
    with relay(home,'CHAT') as (router,requests), LifeApplication(home,clock=VirtualClock(),router=router) as app:
        app.pause(); app.chat('我先睡了',privacy='PROJECT',message_id='sleep')
        assert requests==[]
        answer=app.chat('SYNTHETIC 还有一个项目问题',privacy='PROJECT',message_id='independent-new-turn')
        assert answer['render_state']=='UNVERIFIED_MODEL_WORDING' and len(requests)==2
        assert depth_boundary(app.runtime.store,'project-user','project-work',REST_DELIVERY_TOPIC,('PROJECT',))[0]
        assert not app.runtime.store.all('relationship_events')


def test_repeated_presence_is_temporal_correction_not_conflict_or_growing_attention(app):
    r=app.runtime; first=None
    for n in range(35):
        result=app.presence('BUSY' if n%2==0 else 'AVAILABLE',privacy_classes=('PUBLIC','PROJECT'))
        if first is None:first=result['source_memory_id']
    result=app.presence('AVAILABLE',privacy_classes=('PUBLIC','PROJECT'))
    state,parents=availability(r.store,'project-user',scope='project-work',privacy_classes=('PUBLIC','PROJECT'))
    assert state=='AVAILABLE' and parents==(result['source_memory_id'],)
    assert r.store.one('memories',first)['assessment']=='SUPERSEDED'
    assert r.store.db.execute("SELECT count(*) FROM memories WHERE predicate_key LIKE 'recipient.%' AND assessment='CURRENT'").fetchone()[0]==1
    app.forget(result['source_memory_id'])
    assert availability(r.store,'project-user',scope='project-work',privacy_classes=('PUBLIC','PROJECT'))[0]=='UNKNOWN'
    assert not r.store.all('actions') and not r.store.all('grants')
