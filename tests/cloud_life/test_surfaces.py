import json
import pytest
from nana_core.contracts import CoreError
from nana_core.life.application import LifeApplication
from nana_core.life.surfaces import SurfaceBinding,SurfaceObservation,recent_sources
from .conftest import initialize

def bindings():return tuple(SurfaceBinding(binding_id=x,platform=x,surface='chat.direct',adapter='shadow.local') for x in ('qq.shadow','bili.shadow','cloud.cli'))
def obs(key,event,text='普通公开项目讨论',**kw):return SurfaceObservation(binding_id=key,event_id=event,text=text,topic='shared',**kw)

def test_cross_surface_restart_preserves_topic_summary_and_deletion(tmp_path):
 home=tmp_path/'life';initialize(home,max_autonomous_materials=0,surface_bindings=bindings())
 with LifeApplication(home) as app:
  app.pause();identity=app.runtime.identity_id
  one=app.surfaces.receive(obs('qq.shadow','a',approved_summary='The approved project topic is source-backed migration.',summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
  mid=one['summary_memory_ids'][0]
  view=app.surfaces.view('bili.shadow');assert view.subject_id==identity and view.surfaces[0].platform=='qq.shadow'
  assert mid in recent_sources(app,'shared','PROJECT')
  app.surfaces.receive(obs('bili.shadow','b',text='这个话题不要深入了'))
 with LifeApplication(home) as app:
  app.pause();three=app.surfaces.receive(obs('cloud.cli','c',text='继续说点普通话'))
  assert three['mode']=='RESPECT_BOUNDARY' and app.runtime.identity_id==identity
  assert app.surfaces.receive(obs('qq.shadow','a'))['state']=='ALREADY_REVIEWED_NO_REPLAY'
  assert mid in recent_sources(app,'shared','PROJECT')
  app.forget(mid)
  assert not recent_sources(app,'shared','PROJECT')
  assert not app.runtime.store.all('cognitive_requests') and not app.runtime.store.all('grants')
  assert not app.runtime.store.db.execute("SELECT 1 FROM artifacts WHERE instr(CAST(payload AS TEXT),'普通公开项目讨论')>0").fetchone()
  tiers=[app.surfaces.view('cloud.cli',tier=k) for k in ('L0_LIVE','L1_RECENT','L2_DURABLE')]
  assert all(t.subject_id==identity for t in tiers)

def test_recent_sources_only_considers_approved_summaries_for_the_topic(tmp_path):
 from nana_core.continuity.person_self import retain_input

 home=tmp_path/'life';initialize(home,max_autonomous_materials=0,surface_bindings=bindings())
 with LifeApplication(home) as app:
  app.pause()
  current=app.surfaces.receive(obs('qq.shadow','approved',approved_summary='Synthetic approved route.',
                                  summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids'][0]
  for i in range(32):
   app.surfaces.receive(SurfaceObservation(binding_id='qq.shadow',event_id=f'unrelated-{i}',
       topic='other',text='Synthetic other topic entry',approved_summary='Unrelated project route.',
       summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
  unapproved=retain_input(app.runtime.store,entity_id='project-user',scope='project-work',
      text=json.dumps({'topic':'shared','summary':'This is a normal retained message'}),
      privacy='PROJECT',message_id='local.chat.normal-json')
  assert recent_sources(app,'shared','PROJECT')==(current,)
  assert unapproved not in recent_sources(app,'shared','PROJECT')
  assert recent_sources(app,'shared','PUBLIC')==()
  app.forget(current)
  assert recent_sources(app,'shared','PROJECT')==()

@pytest.mark.parametrize("budget", [8192, 32768])
def test_private_followup_prefers_the_current_named_summary_over_recent_chatter(tmp_path, budget):
    from nana_core.presence.authority import VirtualClock
    from tests.independent_life.test_dialogue import relay

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=bindings(), provider_context_tokens=budget)
    clock = VirtualClock()
    term = 'MIRROR-HANDOFF'
    old_summary = f'{term} still open. Deliver before the ORCHID deadline.'
    new_summary = f'{term} still open. Correction: deliver before the KESTREL deadline.'

    def save(app, key, summary, *, topic='shared'):
        clock.advance(1_000_000)
        return app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key,
            thread_id='private-work', topic=topic, text=summary, approved_summary=summary,
            summary_authorization='EXPLICIT_PROJECT_SUMMARY'))['summary_memory_ids'][0]

    with LifeApplication(home, clock=clock) as app:
        app.pause()
        old = save(app, 'old', old_summary)
        for i in range(8):
            save(app, f'chatter-{i}', f'Updated a different workspace detail {i}.')
        unrelated = save(app, 'wrong-topic', f'{term} is a public exercise with a different deadline.', topic='exercise')

    def render(call):
        context = call['context_json']
        if 'KESTREL deadline' in context:
            return 'KESTREL'
        if 'ORCHID deadline' in context:
            return 'ORCHID'
        return 'SYNTHETIC no sourced deadline'

    with (relay(home, 'CHAT', recall_query_terms=(term,), renderer=render, context_limit=budget) as (router, requests),
          LifeApplication(home, clock=clock, router=router) as app):
        app.pause()

        def followup(key):
            before = len(requests)
            result = app.surfaces.receive(SurfaceObservation(binding_id='cloud.cli', event_id=key,
                thread_id='private-work', topic='shared', text=f'Back to {term}, what deadline still applies?'))
            assert [call['cognitive_role'] for call in requests[before:]] == ['INTERPRET', 'SOCIAL']
            for call in requests[before:]:
                context = json.loads(call['context_json'])
                assert context['manifest']['input_tokens'] <= context['manifest']['input_limit']
                assert any(block['kind'] == 'PERSON_SELF' for block in context['blocks'])
                visible = {mid for block in context['blocks'] for mid in block['source_memory_ids']}
                assert set(call['source_context_refs']) == visible
            assert not result['external_social_send']
            return result, requests[-1]

        answer, call = followup('followup')
        assert answer['text'] == 'ORCHID' and old in call['source_context_refs']
        assert unrelated not in call['source_context_refs']

        revised = save(app, 'revised', new_summary)
        app.forget(old)
        answer, call = followup('after-correction')
        assert answer['text'] == 'KESTREL' and revised in call['source_context_refs']
        assert old not in call['source_context_refs'] and unrelated not in call['source_context_refs']
        assert 'ORCHID deadline' not in call['context_json']
        assert not app.runtime.store.all('actions')


def test_delayed_surface_summary_keeps_event_time_across_restart_and_withdrawal(tmp_path):
    from nana_core.continuity.memory import MemoryService
    from nana_core.presence.authority import VirtualClock

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=bindings())
    clock = VirtualClock()
    before = clock.utc_now_us()
    clock.advance(2_000_000)
    with LifeApplication(home, clock=clock) as app:
        app.pause()
        identity = app.runtime.identity_id
        current = app.surfaces.receive(obs(
            'qq.shadow', 'recent', approved_summary='Synthetic later decision.',
            summary_authorization='EXPLICIT_PROJECT_SUMMARY', occurred_at_us=before + 1_000_000,
        ))['summary_memory_ids'][0]
        clock.advance(1_000_000)
        delayed = app.surfaces.receive(obs(
            'bili.shadow', 'delayed', approved_summary='Synthetic earlier discussion.',
            summary_authorization='EXPLICIT_PROJECT_SUMMARY', occurred_at_us=before,
        ))['summary_memory_ids'][0]
        assert recent_sources(app, 'shared', 'PROJECT') == (current, delayed)
        record = MemoryService(app.runtime.store).read(delayed)
        assert record['event_time_us'] == before and record['observed_time_us'] == clock.utc_now_us()
    with LifeApplication(home, clock=clock) as app:
        app.pause()
        assert app.runtime.identity_id == identity
        assert recent_sources(app, 'shared', 'PROJECT') == (current, delayed)
        app.forget(current)
        assert recent_sources(app, 'shared', 'PROJECT') == (delayed,)
        assert not recent_sources(app, 'shared', 'PUBLIC')
        assert not app.runtime.store.all('cognitive_requests')


@pytest.mark.parametrize('timestamp_already_recorded', [True, False])
def test_surface_summary_retry_keeps_original_observation_after_interruption(tmp_path, monkeypatch,
                                                                            timestamp_already_recorded):
    from nana_core.continuity.memory import MemoryService
    from nana_core.presence.authority import VirtualClock

    home = tmp_path / 'life'
    initialize(home, max_autonomous_materials=0, surface_bindings=bindings())
    clock = VirtualClock()
    occurred = clock.utc_now_us()
    clock.advance(1_000_000)
    observed = clock.utc_now_us()
    observation = obs('qq.shadow', 'retry', approved_summary='Synthetic interrupted summary.',
                      summary_authorization='EXPLICIT_PROJECT_SUMMARY', occurred_at_us=occurred)
    first = observation if timestamp_already_recorded else observation.model_copy(update={'occurred_at_us': None})

    def stop_after_summary(*args, **kwargs):
        raise RuntimeError('synthetic stop after saving the approved summary')

    with LifeApplication(home, clock=clock) as app:
        app.pause()
        with monkeypatch.context() as patch:
            patch.setattr(app, 'chat', stop_after_summary)
            with pytest.raises(RuntimeError, match='synthetic stop'):
                app.surfaces.receive(first)
        saved, = recent_sources(app, 'shared', 'PROJECT')
        assert not app.runtime.store.db.execute(
            "SELECT 1 FROM subject_events WHERE source_key LIKE 'local.surface.%'"
        ).fetchone()

    clock.advance(1_000_000)
    with LifeApplication(home, clock=clock) as app:
        app.pause()
        reply = app.surfaces.receive(observation)
        assert reply['summary_memory_ids'] == (saved,)
        assert recent_sources(app, 'shared', 'PROJECT') == (saved,)
        record = MemoryService(app.runtime.store).read(saved)
        assert (record['event_time_us'], record['observed_time_us']) == (first.occurred_at_us, observed)
        assert app.surfaces.receive(observation)['state'] == 'ALREADY_REVIEWED_NO_REPLAY'


def test_cross_surface_context_reuses_approved_summary_without_echoing_raw_exchange(tmp_path):
 from tests.independent_life.test_dialogue import relay

 home=tmp_path/'life'
 initialize(home,max_autonomous_materials=0,surface_bindings=bindings(),provider_context_tokens=16384)
 with relay(home,'CHAT',context_limit=16384) as (router,calls), LifeApplication(home,router=router) as app:
  app.pause()
  raw='SYNTHETIC RAW FIRST RECIPIENT CANARY'
  allowed='SYNTHETIC APPROVED CROSS SURFACE SUMMARY'
  first=app.surfaces.receive(obs('qq.shadow','private-origin',text=raw,retain_shared_life=True,
      approved_summary=allowed,summary_authorization='EXPLICIT_PROJECT_SUMMARY'))
  assert first['exchange_record_id']
  app.surfaces.receive(obs('bili.shadow','other-recipient',text='SYNTHETIC different recipient asks about the topic'))
  second=calls[-2:]
  assert len(second)==2 and all(allowed in frame['context_json'] for frame in second)
  assert all(raw not in json.dumps(frame) for frame in second)
  assert all(first['message_memory_id'] not in frame['source_context_refs'] for frame in second)
  app.surfaces.receive(obs('qq.shadow','original-recipient',text='SYNTHETIC original recipient follows up'))
  assert len(calls)==6
  for frame in calls[-2:]:
   assert first['message_memory_id'] in frame['source_context_refs']
   # An exact scoped turn already carries the wording. Count both surfaces
   # of the request so a missing turn or a second retained copy fails.
   assert json.dumps(frame).count(raw)==1

def test_shadow_policy_cannot_create_binding_authority_or_private_ingress(tmp_path):
 home=tmp_path/'life';initialize(home,max_autonomous_materials=0,surface_bindings=bindings())
 with LifeApplication(home) as app:
  with pytest.raises(CoreError,match='SURFACE_DISABLED_OR_UNBOUND'):app.surfaces.receive(obs('qq.other','a'))
  with pytest.raises(CoreError,match='SUMMARY_NOT_AUTHORIZED'):app.surfaces.receive(obs('qq.shadow','b',approved_summary='not authorized'))
  with pytest.raises(ValueError):SurfaceObservation(binding_id='qq.shadow',event_id='c',text='x',privacy_class='SECRET')
  from nana_core.life.control import dispatch
  with pytest.raises(CoreError,match='OPERATION_DENIED'):dispatch(app,{'operation':'grant','resource':'*'})
  with pytest.raises(CoreError):dispatch(app,{'operation':'control','command':'install-plugin'})
  assert not app.runtime.store.all('grants')

def test_surface_cas_disable_survives_restart_without_subject_mutation(tmp_path):
 from nana_core.life.control import dispatch
 home=tmp_path/'life';initialize(home,max_autonomous_materials=0,surface_bindings=bindings())
 with LifeApplication(home) as app:
  before=app.runtime.subject.revision
  r=dispatch(app,{'operation':'surface-enabled','binding_id':'qq.shadow','enabled':False,'expected_revision':1})
  assert r['host_config_revision']==2 and app.runtime.subject.revision==before
  with pytest.raises(CoreError,match='REVISION_CONFLICT'):dispatch(app,{'operation':'surface-enabled','binding_id':'qq.shadow','enabled':True,'expected_revision':1})
  with pytest.raises(CoreError,match='DISABLED'):app.surfaces.receive(obs('qq.shadow','one'))
 with LifeApplication(home) as app:
  with pytest.raises(CoreError,match='DISABLED'):app.surfaces.receive(obs('qq.shadow','two'))
  assert app.config.revision==2

def test_surface_event_metadata_collision_is_rejected(tmp_path):
 home=tmp_path/'life';initialize(home,max_autonomous_materials=0,surface_bindings=bindings())
 with LifeApplication(home) as app:
  app.pause();app.surfaces.receive(obs('qq.shadow','same',thread_id='one'))
  with pytest.raises(CoreError,match='COLLISION'):app.surfaces.receive(obs('qq.shadow','same',thread_id='two'))


def test_switch_other_surface_cannot_restore_revoked_space_class(tmp_path):
    from nana_core.life.config import load_config, update_config
    from nana_core.life.control import dispatch

    home = tmp_path/'life'
    space = SurfaceBinding(binding_id='test.space', platform='nana.space', surface='chat.direct', adapter='shadow.local')
    initialize(home, max_autonomous_materials=0, surface_bindings=(*bindings(), space))
    with LifeApplication(home) as app:
        cfg = load_config(home)
        narrowed = space.model_copy(update={'permitted_privacy':('PUBLIC',)})
        saved = update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,
            'surface_bindings':(*bindings(), narrowed)}), expected_revision=cfg.revision)
        app.platforms.refresh()
        assert app.config.revision == saved.revision
        change = {'operation':'surface-enabled', 'binding_id':'qq.shadow', 'enabled':False,
                  'expected_revision':saved.revision}
        result = dispatch(app, change)
        assert result['host_config_revision'] == saved.revision + 1
        assert load_config(home).surface_bindings[-1] == narrowed
        assert app.surfaces.space_binding_states()[space.binding_id] == 'OWNER_RESTART_REQUIRED'
        with pytest.raises(CoreError, match='SURFACE_BINDING_NOT_CURRENT'):
            dispatch(app, dict(change, binding_id=space.binding_id, enabled=True,
                               expected_revision=result['host_config_revision']))
        assert not load_config(home).surface_bindings[0].enabled
