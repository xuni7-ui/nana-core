import pytest
from nana_core.contracts import CoreError
from nana_core.continuity.autonomy.contracts import RelationshipDetails,SocialExpectationSpec,DisclosureRequest
from nana_core.continuity.autonomy.relationships import relationship_influence
from nana_core.continuity.autonomy.governance import GovernanceController,ManagerConstraintGate
from nana_core.continuity.context import ContextAssembler,ContextPolicy,ContextRequest
from nana_core.continuity.memory import MemoryService
from .conftest import event
from .test_governance import proposed,constraint


def relate(r,key,kind,domain='interaction',**updates):
 details=RelationshipDetails(domain=domain,**updates)
 c=r.subject.run(event(r,key,relationship_kind=kind,relationship_details=details))
 return dict(r.store.db.execute('SELECT * FROM relationship_events WHERE subject_event_id=?',(c.event_id,)).fetchone())

def view(r,privacy=('PERSONAL',)):
 return relationship_influence(r.store,r.config.entity_id,scope='lab',privacy_classes=privacy)

def test_domain_trust_target_repair_boundary_and_deletion(subject):
 r=subject
 relate(r,'shared','SHARED_HISTORY');relate(r,'project','SHARED_PROJECT')
 for domain in ('project','privacy'):
  relate(r,domain+'-1','TRUST',domain);relate(r,domain+'-2','TRUST',domain)
 baseline=view(r);assert baseline.familiarity.assessment=='FAMILIAR'
 assert {x.domain:x.assessment for x in baseline.trust}['project']=='SUPPORTED'
 breach=relate(r,'breach','CONFLICT','project',trust_breach=True)
 conflict=relate(r,'other-conflict','CONFLICT','privacy')
 changed=view(r);assert {x.domain:x.assessment for x in changed.trust}['project']=='CONTESTED'
 assert {x.domain:x.assessment for x in changed.trust}['privacy']=='SUPPORTED'
 relate(r,'repair','REPAIR','project',target_event_id=breach['relationship_event_id'])
 repaired=view(r);assert repaired.repair_tension.assessment=='UNRESOLVED'
 assert {x.domain:x.assessment for x in repaired.trust}['project']=='RECOVERING'
 assert conflict['record_id'] in repaired.repair_tension.counter_refs
 assert breach['record_id'] not in repaired.repair_tension.counter_refs
 src=r.store.one('subject_events',conflict['subject_event_id'])['memory_id']
 MemoryService(r.store,r.authority).forget(src,r.authority)
 after=view(r)
 assert conflict['record_id'] not in after.source_record_ids
 assert r.store.identity['revision']==1


def test_erasing_a_boundary_revision_does_not_restore_old_boundary_or_change_c_back(subject):
 r=subject
 from nana_core.continuity.subject.context_fit import InteractionSignal
 relate(r,'history','SHARED_HISTORY')
 relate(r,'joke','SHARED_JOKE')
 original=relate(r,'original-boundary','BOUNDARY')
 def share(key):
  return r.subject.run(event(r,key,interaction_signal=InteractionSignal(kind='SHARE',topic_key=key)))
 assert share('with-original').social_proposal.act!='TEASE'
 revised=relate(r,'explicit-withdrawal','BOUNDARY',boundary_state='WITHDRAWN',
                supersedes_event_id=original['relationship_event_id'])
 assert share('after-revision').social_proposal.act=='TEASE'
 source=r.store.one('subject_events',revised['subject_event_id'])['memory_id']
 MemoryService(r.store,r.authority).forget(source,r.authority)
 assert view(r).boundary_salience.assessment=='UNKNOWN'
 chosen=share('after-source-withdrawal')
 assert chosen.social_proposal.act=='TEASE' and not r.store.all('actions')
 assert original['record_id'] not in view(r).source_record_ids


def test_live_boundary_survives_later_shared_history_until_its_explicit_withdrawal(subject):
 r=subject
 from nana_core.continuity.records import RecordService
 from nana_core.continuity.subject.context_fit import InteractionSignal
 boundary=relate(r,'still-current','BOUNDARY')
 expired=relate(r,'already-expired','BOUNDARY',valid_until_us=r.clock.utc_now_us())
 relate(r,'early-history','SHARED_HISTORY')
 conflict=relate(r,'still-unresolved','CONFLICT')
 for i in range(95):
  relate(r,'later-history-'+str(i),'SHARED_HISTORY')
 current=view(r)
 assert current.boundary_salience.coverage=='PARTIAL'
 assert current.boundary_salience.assessment=='EXPLICIT'
 assert current.boundary_salience.support_refs==(boundary['record_id'],)
 assert expired['record_id'] not in current.source_record_ids
 assert current.interaction_latitude.assessment=='LIMITED'
 assert current.repair_tension.counter_refs==(conflict['record_id'],)
 assert len(current.source_record_ids)==97
 share=r.subject.run(event(r,'later-share',interaction_signal=InteractionSignal(kind='SHARE',topic_key='later-share')))
 assert boundary['record_id'] in {edge[0] for edge in r.store.db.execute(
  "SELECT parent_id FROM record_dependencies WHERE record_id=? AND parent_kind='RECORD'",(share.record_id,))}
 revision=relate(r,'withdraw-current','BOUNDARY',boundary_state='WITHDRAWN',supersedes_event_id=boundary['relationship_event_id'])
 assert view(r).boundary_salience.assessment=='UNKNOWN'
 memory_id=r.store.one('subject_events',revision['subject_event_id'])['memory_id']
 MemoryService(r.store,r.authority).forget(memory_id,r.authority)
 assert boundary['record_id'] not in view(r).source_record_ids
 assert not r.store.all('actions')


def test_expired_topic_boundary_does_not_keep_restraining_a_later_c_cycle(subject):
 from .test_governance import TARGET
 r=subject
 spec=SocialExpectationSpec(topic='restricted-resource',expectation='EXPLICITLY_FORBIDDEN',resource_ref=TARGET.resource)
 original=relate(r,'resource-boundary','BOUNDARY',social_expectation=spec)
 expires=r.clock.utc_now_us()+1_000_000
 revise=relate(r,'bounded-revision','BOUNDARY',social_expectation=spec,valid_until_us=expires,
               supersedes_event_id=original['relationship_event_id'])
 before=proposed(r,'before-expiry')
 assert before.evaluation.normative=='RESTRAINED' and before.evaluation.wanted
 r.clock.advance(1_000_000)
 assert view(r).boundary_salience.assessment=='UNKNOWN'
 after=proposed(r,'at-expiry')
 assert after.evaluation.normative=='ENDORSED'
 assert original['record_id'] not in view(r).source_record_ids and revise['record_id'] not in view(r).source_record_ids
 assert r.subject.result(r.store.one('subject_cycles',before.cycle_id)).evaluation==before.evaluation
 assert not r.store.all('actions') and not r.store.all('grants')


def test_expired_expectations_do_not_hide_a_current_topic_boundary(subject):
 from .test_governance import TARGET
 r=subject
 bound=SocialExpectationSpec(topic='restricted-resource',expectation='EXPLICITLY_FORBIDDEN',resource_ref=TARGET.resource)
 relate(r,'still-restricted','BOUNDARY',social_expectation=bound)
 expires=r.clock.utc_now_us()+1_000_000
 for index in range(65):
  relate(r,'temporary-expectation-'+str(index),'NORM',valid_until_us=expires,
         social_expectation=bound.model_copy(update={'expectation':'OPEN'}))
 r.clock.advance(1_000_000)
 assert proposed(r,'after-temporary-expectations').evaluation.normative=='RESTRAINED'
 assert not r.store.all('actions') and not r.store.all('grants')


def test_social_boundary_is_not_manager_and_secret_never_enters_context(subject):
 r=subject
 spec=SocialExpectationSpec(topic='private-topic',expectation='EXPLICITLY_PRIVATE',timing='ON_REQUEST')
 relate(r,'boundary','BOUNDARY',social_expectation=spec)
 c=proposed(r,'private-topic')
 assert c.evaluation.normative=='RESTRAINED' and c.evaluation.wanted
 assert not r.store.all('actions')
 ctrl=GovernanceController(r.store,r.authority);ctrl.install(constraint(r),r.authority)
 other=proposed(r,'another-topic')
 assert other.evaluation.normative=='ENDORSED'
 assert ManagerConstraintGate(r.store).gate(other.intention_id,expected_revision=1).result=='BLOCK'
 # Secret source is admitted by an explicitly local controller, then must be
 # unavailable to the normal projector and remote ModelPort destination.
 from nana_core.continuity.subject import SubjectLoop
 wide=SubjectLoop(r.store,scopes=('lab',),privacy_classes=('PERSONAL','SECRET'))
 wide.run(event(r,'secret',privacy_class='SECRET',text='SYNTHETIC-PRIVATE-CANARY',relationship_kind='TRUST'))
 visible=view(r)
 assert visible.boundary_salience.coverage=='PARTIAL' and visible.boundary_salience.assessment=='EXPLICIT'
 assert not view(r,('PUBLIC',)).source_record_ids
 req=ContextRequest(entity_id=r.config.entity_id,scopes=('lab',),task_class='subject',task='A public fixture question',task_privacy_class='PUBLIC',destination='DEVELOPMENT_REMOTE',max_input_tokens=32000)
 pol=ContextPolicy(policy_id='public-only',allowed_scopes=('lab',),readable_privacy=('PUBLIC','PERSONAL','SECRET'),remote_privacy=('PUBLIC',))
 ctx=ContextAssembler(r.store,r.authority).assemble(req,pol)
 assert 'SYNTHETIC-PRIVATE-CANARY' not in ctx.model_dump_json()
 assert 'DO_NOT_READ_RESOURCE' not in ctx.model_dump_json()
 with pytest.raises(CoreError,match='CONTEXT_TASK_PRIVACY_DENIED'):
  ContextAssembler(r.store,r.authority).assemble(req.model_copy(update={'task_privacy_class':'SECRET'}),pol)
