"""Explicit source-bound use preferences, not real human/delivery evidence."""
import json
import pytest

from nana_core.contracts import CoreError
from nana_core.continuity.context import ContextAssembler,ContextPolicy,ContextRequest
from nana_core.continuity.lived_language import LanguageService,LanguageSample,MemoryUseFeedback
from nana_core.continuity.memory import MemoryService
from nana_core.life.application import LifeApplication
from nana_core.life.memory_notes import save
from tests.independent_life.test_dialogue import relay


def package(app):
    request=ContextRequest(entity_id='project-user',scopes=('project-work',),task_class='world.social',
        task='SYNTHETIC ORCHID recall',task_privacy_class='PROJECT',query_terms=('ORCHID',),max_input_tokens=16384)
    policy=ContextPolicy(policy_id='synthetic.memory-use',allowed_scopes=('project-work',),readable_privacy=('PROJECT',))
    assembler=ContextAssembler(app.runtime.store,app.runtime.authority)
    result=assembler.assemble(request,policy,pinned_only=True,conversation_topic='daily')
    assembler.validate(result,request,policy)
    return result


@pytest.mark.parametrize('mode',['EXPLICIT_RECALL','NATURAL_REFERENCE','IMPLICIT_REFERENCE','DO_NOT_MENTION'])
def test_bound_preference_reaches_later_context_restart_and_withdrawal(app,mode):
    home=app.home;clock=app.clock;app.close()
    def render(request):
        blocks=json.loads(request['context_json'])['blocks']
        guidance=next((json.loads(b['data_json'])['memory_use_guidance'] for b in blocks if b['kind']=='MEMORY_USE_GUIDANCE'),None)
        return 'SYNTHETIC '+(guidance[0]['requested_mode'] if guidance else 'BASELINE')
    with relay(home,'CHAT',recall_query_terms=('ORCHID',),renderer=render) as (router,requests):
        with LifeApplication(home,clock=clock,router=router) as current:
            current.pause()
            mid=save(current,text='SYNTHETIC ORCHID meeting is Friday.',privacy='PROJECT',request_id='use-note')['memory_id']
            before=MemoryService(current.runtime.store).read(mid)
            assert not any(b.kind=='MEMORY_USE_GUIDANCE' for b in package(current).blocks)
            turn=current.chat('SYNTHETIC ORCHID question',privacy='PROJECT',retain_shared_life=True,message_id='use-turn')
            sample=LanguageSample(sample_id='memory-use-report',review_target=turn['exchange_record_id'],mode='CASUAL',
                context='SYNTHETIC ORCHID question',candidate_response=turn['text'],human_judgment='PARTIAL',
                provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us(),
                memory_use=MemoryUseFeedback(memory_id=mid,mode=mode))
            service=LanguageService(current.runtime.store,current.runtime.authority)
            unrelated=save(current,text='SYNTHETIC unrelated saved note',privacy='PROJECT',request_id='other-use-note')['memory_id']
            bad=sample.model_copy(update={'sample_id':'wrong-memory-use','memory_use':MemoryUseFeedback(memory_id=unrelated,mode=mode)})
            with pytest.raises(CoreError,match='MEMORY_USE_REVIEW_SOURCE_MISMATCH'):
                service.record(bad,scope='project-work',entity_id='project-user',privacy='PROJECT',
                    authority=current.runtime.authority,exchange_record_id=turn['exchange_record_id'])
            with pytest.raises(CoreError,match='LANGUAGE_REVIEW_TIME_INVALID'):
                service.record(sample.model_copy(update={'sample_id':'predated-use-review','observed_at_us':0}),
                    scope='project-work',entity_id='project-user',privacy='PROJECT',authority=current.runtime.authority,
                    exchange_record_id=turn['exchange_record_id'])
            rid=service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                authority=current.runtime.authority,exchange_record_id=turn['exchange_record_id'])
            saved=service.records.read(rid)['payload']
            assert 'memory_use' not in saved['sample'] and saved['memory_use_feedback']['mode']==mode
            assert service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',
                authority=current.runtime.authority,exchange_record_id=turn['exchange_record_id'])==rid
            if mode=='NATURAL_REFERENCE':
                for n in range(40):
                    noise=sample.model_copy(update={'sample_id':'noise-'+str(n),'review_target':'synthetic-noise-'+str(n),
                        'memory_use':None,'provenance':'PROJECT_SYNTHETIC','human_judgment':'UNREVIEWED','body_storage':'SOURCE_REPORT'})
                    service.record(noise,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=current.runtime.authority)
            identity=current.runtime.identity_id
        clock.advance(3*86400_000_000)
        with LifeApplication(home,clock=clock,router=router) as current:
            current.pause()
            assert current.runtime.identity_id==identity
            blocks=[b for b in package(current).blocks if b.kind=='MEMORY_USE_GUIDANCE']
            assert len(blocks)==1 and rid in blocks[0].source_record_ids
            guidance=json.loads(blocks[0].data_json)['memory_use_guidance'][0]
            assert guidance['memory_id']==mid and guidance['requested_mode']==mode
            assert guidance['fact_assessment_unchanged'] and guidance['advisory_to_subject']
            reply=current.chat('SYNTHETIC different ORCHID follow-up',privacy='PROJECT',message_id='use-later-turn')
            assert reply['text']=='SYNTHETIC '+mode and len(requests)==4
            after=MemoryService(current.runtime.store).read(mid)
            assert (after['assessment'],after['confidence'],after['text'])==(before['assessment'],before['confidence'],before['text'])
            source=current.runtime.store.db.execute("SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id WHERE e.source_namespace='recorded.conversation.feedback' AND e.source_reference='memory-use-report'").fetchone()[0]
            current.forget(source)
            assert not any(b.kind=='MEMORY_USE_GUIDANCE' for b in package(current).blocks)
            assert MemoryService(current.runtime.store).read(mid)['text']==before['text']


def test_unbound_or_unrelated_memory_use_report_rejected(app):
    service=LanguageService(app.runtime.store,app.runtime.authority)
    sample=LanguageSample(sample_id='unbound',review_target='no-exchange',mode='CASUAL',context='SYNTHETIC',
        candidate_response='SYNTHETIC',human_judgment='PARTIAL',provenance='USER_PROVIDED_REVIEW',
        observed_at_us=app.clock.utc_now_us(),memory_use=MemoryUseFeedback(memory_id='no-memory',mode='DO_NOT_MENTION'))
    with pytest.raises(CoreError,match='MEMORY_USE_REVIEW_BINDING_REQUIRED'):
        service.record(sample,scope='project-work',entity_id='project-user',privacy='PROJECT',authority=app.runtime.authority)
    assert not app.runtime.store.db.execute("SELECT 1 FROM continuity_evidence WHERE source_reference='unbound'").fetchone()


def test_targeted_recall_adapts_to_same_recipient_feedback_and_undoes_it(app):
    from nana_core.continuity.records import RecordService
    from nana_core.life.config import load_config, update_config
    from nana_core.life.surfaces import SurfaceBinding, SurfaceObservation
    from tests.independent_life.test_note_recall import supplied_notes

    home, clock = app.home, app.clock
    app.close()
    cfg = load_config(home)
    binding = SurfaceBinding(binding_id='recall.second', platform='cloud.local',
                             surface='chat.direct', adapter='shadow.local')
    update_config(home, cfg.model_copy(update={'revision':cfg.revision+1,'surface_bindings':(binding,)}),
                  expected_revision=cfg.revision)

    def render(request):
        choice = request['role_input']['dialogue']['communication_purpose']['choice']['approach']
        notes = [note['text'] for note in supplied_notes(request)]
        return f'SYNTHETIC {choice}: '+(' '.join(notes) or 'no note in context')

    with relay(home,'CHAT',recall_query_terms=('ORCHID',),renderer=render,
               meaning_builder=lambda _: {'recall_saved_note':True}) as (router,calls):
        with LifeApplication(home,clock=clock,router=router) as current:
            current.pause()
            original = 'SYNTHETIC ORCHID meeting is Friday.'
            mid = save(current,text=original,privacy='PROJECT',request_id='recall-pref-note')['memory_id']
            before = MemoryService(current.runtime.store).read(mid)
            records = RecordService(current.runtime.store)
            text = 'What did I save for ORCHID?'
            first = current.chat(text,privacy='PROJECT',message_id='recall-pref-first',retain_shared_life=True)
            assert first['text'] == 'SYNTHETIC EXPLAIN: '+original
            rejected_target = first['message_memory_id']
            initial_time = clock.utc_now_us()
            clock.advance(1_000_000)
            sample = LanguageSample(sample_id='recall-pref-review',review_target=first['exchange_record_id'],
                mode='CASUAL',context=text,candidate_response=first['text'],human_judgment='PARTIAL',
                provenance='USER_PROVIDED_REVIEW',observed_at_us=clock.utc_now_us(),
                memory_use=MemoryUseFeedback(memory_id=mid,mode='NATURAL_REFERENCE'))
            service = LanguageService(current.runtime.store,current.runtime.authority)
            options = dict(scope='project-work',entity_id='project-user',privacy='PROJECT',
                           authority=current.runtime.authority,exchange_record_id=first['exchange_record_id'])
            with pytest.raises(CoreError,match='MEMORY_USE_REVIEW_SOURCE_MISMATCH'):
                service.record(sample.model_copy(update={'sample_id':'review-own-question',
                    'memory_use':MemoryUseFeedback(memory_id=rejected_target,mode='NATURAL_REFERENCE')}),**options)
            review_id = service.record(sample,**options)
            delayed = service.record(sample.model_copy(update={'sample_id': 'earlier-recall-preference',
                'observed_at_us': initial_time,
                'memory_use': MemoryUseFeedback(memory_id=mid,mode='EXPLICIT_RECALL')}), **options)
            adapted = current.chat(text,privacy='PROJECT',message_id='recall-pref-second')
            assert adapted['text'] == 'SYNTHETIC CHAT: '+original
            assert review_id in records.read(adapted['cycle_record_id'])['payload']['context_fit']['source_record_ids']
            assert delayed not in records.read(adapted['cycle_record_id'])['payload']['context_fit']['source_record_ids']
            assert not any(block['kind']=='MEMORY_USE_GUIDANCE' for block in json.loads(calls[-1]['context_json'])['blocks'])
            other = current.surfaces.receive(SurfaceObservation(binding_id=binding.binding_id,event_id='other',
                                                                  text=text,privacy_class='PROJECT'))
            assert other['text'] == 'SYNTHETIC EXPLAIN: '+original
            report_id = next(source for source in records.support(review_id)
                             if records.memory.read(source)['source_provenance']['source_reference']==sample.sample_id)
            current.forget(report_id)
            assert not records.current_support(adapted['cycle_record_id'])
            after = current.chat(text,privacy='PROJECT',message_id='recall-pref-withdrawn')
            assert after['text'] == 'SYNTHETIC EXPLAIN: '+original
            assert len(calls)==8 and [call['cognitive_role'] for call in calls]==['INTERPRET','SOCIAL']*4
            assert sum(row['request_key'].startswith('life.') for row in current.runtime.store.all('cognitive_requests'))==8
            memory = records.memory.read(mid)
            assert (memory['assessment'],memory['confidence'],memory['text']) == (before['assessment'],before['confidence'],original)


def test_legacy_language_sample_serialization_stays_unchanged(app):
    sample=LanguageSample(sample_id='legacy',review_target='turn',mode='CASUAL',context='SYNTHETIC',
        candidate_response='SYNTHETIC',human_judgment='UNREVIEWED',provenance='PROJECT_SYNTHETIC',observed_at_us=app.clock.utc_now_us())
    assert 'memory_use' not in sample.model_dump(mode='json')


@pytest.mark.parametrize('mode', ['EXPLICIT_RECALL', 'NATURAL_REFERENCE', 'IMPLICIT_REFERENCE', 'DO_NOT_MENTION'])
def test_history_memory_choices_are_current_bound_retained_statements(app, mode):
    from types import SimpleNamespace
    from nana_core.life.conversation import history
    from nana_core.continuity.person_self import retain_exchange

    home, clock = app.home, app.clock
    app.close()
    with LifeApplication(home, clock=clock) as current:
        current.pause()
        mid = save(current, text='SYNTHETIC ORCHID meeting is Friday.', privacy='PROJECT',
                   request_id='visible-use-note')['memory_id']
        unrelated = save(current, text='SYNTHETIC unrelated note', privacy='PROJECT',
                         request_id='unrelated-visible-note')['memory_id']
        turn = current.chat('SYNTHETIC ORCHID question', privacy='PROJECT',
                            retain_shared_life=True, message_id='visible-use-turn')
        # Explicit synthetic dependency on the real original C cycle; no
        # model or transport delivery is claimed by this source projection.
        rid = retain_exchange(current.runtime.store, entity_id='project-user', scope='project-work',
            topic='daily', user_memory_id=turn['message_memory_id'], text=turn['text'],
            cycle=SimpleNamespace(record_id=turn['cycle_record_id'],
                                  judgment=SimpleNamespace(stance=turn['judgment'])),
            source_memory_ids=(mid,))
        row = next(r for r in history(current, privacy=('PROJECT',))['items'] if r['exchange_record_id'] == rid)
        choices = row.get('memory_use_sources', [])
        assert {'memory_id': mid, 'excerpt': 'SYNTHETIC ORCHID meeting is Friday.'} in choices
        assert unrelated not in {c['memory_id'] for c in choices}
        assert turn['message_memory_id'] not in {c['memory_id'] for c in choices}
        assert row['memory_use_delivery_proven'] is False
        assert len(choices) <= 8 and all(len(c['excerpt']) <= 160 for c in choices)
        assert history(current, privacy=('PUBLIC',))['items'] == []
        assert history(current, privacy=('PROJECT',), entity_id='another-person')['items'] == []
        before = MemoryService(current.runtime.store).read(mid)
        assert not any(b.kind == 'MEMORY_USE_GUIDANCE' for b in package(current).blocks)
        sample = LanguageSample(sample_id='projected-source-review', review_target=rid, mode='CASUAL',
            context='SYNTHETIC source-choice review', candidate_response=turn['text'], human_judgment='PARTIAL',
            provenance='USER_PROVIDED_REVIEW', observed_at_us=clock.utc_now_us(),
            memory_use=MemoryUseFeedback(memory_id=choices[0]['memory_id'], mode=mode))
        service = LanguageService(current.runtime.store, current.runtime.authority)
        service.record(sample, scope='project-work', entity_id='project-user', privacy='PROJECT',
                       authority=current.runtime.authority, exchange_record_id=rid)
        identity = current.runtime.identity_id
    clock.advance(3 * 86400_000_000)
    with LifeApplication(home, clock=clock) as current:
        assert current.runtime.identity_id == identity
        row = next(r for r in history(current, privacy=('PROJECT',))['items'] if r['exchange_record_id'] == rid)
        assert row['memory_use_sources'] == choices
        guidance = next(b for b in package(current).blocks if b.kind == 'MEMORY_USE_GUIDANCE')
        assert json.loads(guidance.data_json)['memory_use_guidance'][0]['requested_mode'] == mode
        after = MemoryService(current.runtime.store).read(mid)
        assert (after['assessment'], after['confidence'], after['text']) == (before['assessment'], before['confidence'], before['text'])
        current.forget(mid)
        assert rid not in {r['exchange_record_id'] for r in history(current, privacy=('PROJECT',))['items']}
        assert not any(b.kind == 'MEMORY_USE_GUIDANCE' for b in package(current).blocks)
        assert current.runtime.store.db.execute('SELECT COUNT(*) FROM cognitive_requests').fetchone()[0] == 0


def test_many_reviews_for_one_memory_do_not_hide_another(monkeypatch):
    """Repeated reviews for one selected memory cannot starve another."""
    import sqlite3
    from types import SimpleNamespace
    import nana_core.continuity.lived_language as language

    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    db.executescript('''
        CREATE TABLE continuity_records (record_id TEXT, record_kind TEXT, scope TEXT, lifecycle TEXT,
            target_id TEXT, privacy_class TEXT, payload_artifact_id TEXT);
        CREATE TABLE record_dependencies (record_id TEXT, parent_id TEXT, parent_kind TEXT, relation_kind TEXT);
        CREATE TABLE artifacts (artifact_id TEXT, payload BLOB);
        CREATE TABLE memories (memory_id TEXT, source_evidence_id TEXT, lifecycle TEXT);
        CREATE TABLE continuity_evidence (evidence_id TEXT, source_namespace TEXT, source_reference TEXT);
    ''')
    bodies={}
    def stored(record_id, kind, target=None):
        db.execute('INSERT INTO continuity_records VALUES (?, ?, ?, ?, ?, ?, ?)',
            (record_id,kind,'scope','ACTIVE',target,'PROJECT',record_id))
        db.execute('INSERT INTO artifacts VALUES (?, ?)',(record_id,json.dumps(bodies[record_id]['payload']).encode()))
    for index in range(34):
        mid='memory-b' if index==0 else 'memory-a'
        rid=f'review-{index}';ref=f'ref-{index}';exchange=f'exchange-{mid}'
        sample=LanguageSample(sample_id=f'sample-{index}',review_target=exchange,mode='CASUAL',context='synthetic',
            candidate_response='synthetic',human_judgment='PARTIAL',provenance='USER_PROVIDED_REVIEW',
            body_storage='DEPENDENT_RECORD',observed_at_us=index)
        bodies[ref]={'payload':{'person_kind':'MEMORY_USE_FEEDBACK_REFERENCE','review_record_id':rid}}
        bodies[rid]={'record_id':rid,'payload':{'sample':sample.model_dump(mode='json'),
            'memory_use_feedback':{'memory_id':mid,'mode':'DO_NOT_MENTION'}}}
        if exchange not in bodies:
            address={'recipient_context':None}
            if mid=='memory-b':
                # A retained exchange predating the explicit recipient field.
                address={'user_memory_id':'legacy-local-input'}
                db.execute("INSERT INTO memories VALUES ('legacy-local-input', 'legacy-evidence', 'ACTIVE')")
                db.execute("INSERT INTO continuity_evidence VALUES ('legacy-evidence', 'recorded.conversation.input', 'local.chat.old')")
            bodies[exchange]={'record_id':exchange,'scope':'scope','payload':{'entity_id':'person',**address}}
            stored(exchange,'RELATIONSHIP_EVENT')
        stored(rid,'EXPERIENCE_CANDIDATE')
        stored(ref,'ASSERTION','memory-use.'+mid)
        db.execute("INSERT INTO record_dependencies VALUES (?, ?, 'RECORD', 'SUPPORT')",(ref,rid))
    withdrawn=set()
    class Records:
        def __init__(self,store):
            self.memory=SimpleNamespace(read=lambda mid:{'entity_id':'person','scope':'scope','privacy_class':'PROJECT',
                'source_provenance':{'source_namespace':'recorded.conversation.input','source_reference':'local.chat.old'}})
        def current_support(self,rid):return rid not in withdrawn
        def read(self,rid):return bodies[rid]
        def support(self,rid):return (rid.removeprefix('exchange-'),)
    monkeypatch.setattr(language,'RecordService',Records)
    result=language.memory_use_guidance(SimpleNamespace(db=db),entity_id='person',scope='scope',privacy=('PROJECT',),memory_ids=('memory-a','memory-b'))
    assert {item['memory_id'] for item in result['items']} == {'memory-a','memory-b'}
    withdrawn.add('ref-33')
    result=language.memory_use_guidance(SimpleNamespace(db=db),entity_id='person',scope='scope',privacy=('PROJECT',),memory_ids=('memory-a','memory-b'))
    assert {item['memory_id'] for item in result['items']} == {'memory-a','memory-b'}
    assert 'review-33' not in result['source_record_ids']
