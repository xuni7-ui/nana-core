"""One independent application coordinates original Runtime safe points.

No parallel semantic loop: activity source only offers allowed materials; original
C judges, D queues, F executes, G learns. No automatic social delivery.
"""
import json,time
from graphlib import CycleError, TopologicalSorter
from itertools import groupby
from pathlib import Path
from ..clock import Clock
from ..contracts import CoreError
from ..storage import canonical,digest,uid
from ..actions import OperatorAuthority
from ..continuity import ContinuityStore,IdentityService
from ..continuity.memory import MemoryService
from ..continuity.project_work.service import ProjectWork,learning_spec,capture
from ..continuity.project_work.port import read_material
from ..continuity.subject import SubjectInput
from ..continuity.subject.context_fit import InteractionSignal
from ..continuity.dialogue_shadow.bridge import LiteralSpanInterpreter
from ..continuity.context import ContextPolicy
from ..continuity.records import RecordService
from ..continuity.provider_routing import RouteRequest
from ..continuity.world_loop.cognition import CognitionBudget
from ..presence.runtime import NanaRuntime
from ..presence.contracts import RuntimeConfig,LivingRuntimeConfig,RuntimeEvent,Cause,SECOND,HOUR
from ..presence.projections import runtime_projection
from .config import home_path,load_config
from .dialogue_contracts import DialogueContext,CommunicationPurpose,DialogueRecipient
from ..continuity.person_self import dialogue_fragments, is_dialogue_origin

_BOUNDARY_SIGNALS = {'DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY'}
_GROUP_ACKNOWLEDGEMENTS = {'好','好的','收到','明白','明白了','了解','了解了','ok','okay','got it','noted','ack'}
_QUIET_BEHAVIORS = {'STAY_SILENT','REST','WATCH','DO_NOTHING','DEFER','WITHDRAW','IGNORE'}
_RECENT_DIALOGUE_BYTES = 48 * 1024
_OPTIONAL_DIALOGUE_WINDOW = 6


def _group_revision_exclusions(candidates, times, current_turn):
    """Keep the latest attributable branch for each speaker's original remark."""
    roots = {}
    authors = {}
    branches = {}
    excluded = set()
    for _, turn in candidates:
        message = turn.group_message
        key = message.author_ref, message.message_ref
        authors[message.message_ref] = message.author_ref
        if (not message.is_correction or not message.has_quote
                or authors.get(message.quote_candidate_ref, message.author_ref) != message.author_ref):
            roots[key] = key
            continue
        parent = message.author_ref, message.quote_candidate_ref
        root = roots.get(parent)
        if root is None:
            # A dangling edit cannot supply a topic for an @ mention.
            excluded.add(turn.message_memory_id)
            continue
        roots[key] = root
        branches.setdefault(root, {})[key] = (parent, turn)
    ambiguous = set()
    revisions = {}
    for root, edits in branches.items():
        live = {key: times.get(turn.message_memory_id, 0)
                for key, (_, turn) in edits.items() if current_turn(turn)}
        if not live:
            continue
        # Equal platform timestamps alone cannot settle competing edits.
        latest = max(live.values())
        tips = {key for key, when in live.items() if when == latest}
        tips.difference_update(edits[key][0] for key in live)
        if len(tips) > 1:
            # Two edits of one statement have no verified order. A
            # bounded window could otherwise make either appear definitive.
            ambiguous.add(root[1])
            ambiguous.update(key[1] for key in edits)
            continue
        keep = set()
        for key, when in live.items():
            if when == latest:
                while key in live and key not in keep:
                    keep.add(key)
                    key = edits[key][0]
        excluded.update(edits[key][1].message_memory_id for key in live.keys() - keep)
        # A different speaker may have replied before the author edited
        # the topic. Supply only a complete, live path back to that topic.
        if tips and any(edits[k][0] == root for k in keep):
            revisions[root[1]] = {edits[k][1].message_memory_id for k in keep}
    return excluded, ambiguous, revisions


def _quoted_context(index, message, by_ref, current_turn, *, limit=_OPTIONAL_DIALOGUE_WINDOW - 1):
    """Follow explicit, earlier replies without attributing an edit to another speaker."""
    chain = []
    complete = 0
    while message.quote_candidate_ref and len(chain) < limit:
        parent = by_ref.get(message.quote_candidate_ref)
        if not parent or parent[0] >= index:
            break
        index, turn = parent
        if message.is_correction and turn.group_message.author_ref != message.author_ref:
            break
        if not current_turn(turn):
            break
        chain.append(turn)
        message = turn.group_message
        # An ordinary reply has its own speaker. A correction requires
        # its intact same-author path, even at the edge of the window.
        if not message.is_correction:
            complete = len(chain)
    return tuple(chain[:complete])


def _mentioned_turns(candidates, wanted, text, current_turn, ambiguous, excluded, revisions):
    """Rank live remarks by topic within the mentioned speakers' scoped window."""
    focus = dialogue_fragments(text)
    matched = {}
    ranked = []
    earlier = {}
    topic_parents = {}
    by_id = {turn.message_memory_id: turn for _, turn in candidates}
    for index, turn in candidates:
        message = turn.group_message
        if message.message_ref not in ambiguous:
            earlier[message.message_ref] = (index, turn)
        # A superseded edit is not the author's current answer. It can
        # still be the exact parent another participant replied to.
        if turn.message_memory_id in excluded:
            continue
        if message.author_ref not in wanted or _plain_group_acknowledgement(message, turn.text):
            continue
        if not current_turn(turn):
            continue
        overlap = focus & dialogue_fragments(turn.text)
        if message.is_correction:
            # A correction may omit the topic. Only the same author's
            # verified, earlier quote can carry that context forward.
            overlap |= matched.get((message.author_ref, message.quote_candidate_ref), set())
        elif parents := _quoted_context(index, message, earlier, current_turn):
            # An edit may omit the question the speaker is answering.
            # Keep the original and its edit linked, with separate authors.
            context = focus & set().union(*(dialogue_fragments(t.text) for t in parents))
            parent_ids = {t.message_memory_id for t in parents}
            if len(context) <= 1 and not any(len(word) >= 4 for word in context):
                # A name introduced by the original speaker's later edit
                # may be the only clue. Require room for both the literal
                # quote and the current branch. Never retarget the reply.
                for parent in parents:
                    edits = revisions.get(parent.group_message.message_ref)
                    if edits and len(parent_ids | edits) < _OPTIONAL_DIALOGUE_WINDOW:
                        parent_ids.update(edits)
                        for mid in edits:
                            context |= focus & dialogue_fragments(by_id[mid].text)
            if len(context) > 1 or any(len(word) >= 4 for word in context):
                overlap |= context
                topic_parents[turn.message_memory_id] = parent_ids
        matched[message.author_ref, message.message_ref] = overlap
        # One common bigram seldom warrants displacing the latest remark.
        score = len(overlap) if len(overlap) > 1 or any(len(word) >= 4 for word in overlap) else 0
        ranked.append((score, index, turn))
    # With a specific topic, a recent remark matching only a generic
    # fragment must not re-enter as filler once the speakers are covered.
    focused = any(score for score, _, _ in ranked)
    unrelated = {turn.message_memory_id for score, _, turn in ranked if not score} if focused else set()
    selected = []
    quoted_focus = {}
    seen = set()
    for score, index, turn in sorted(ranked, key=lambda item: item[:2], reverse=True):
        if focused and not score:
            break
        author = turn.group_message.author_ref
        if author not in seen:
            seen.add(author)
            selected.append((index, turn))
            if turn.message_memory_id in topic_parents:
                quoted_focus[author] = score
        elif (score < quoted_focus.get(author, 0) and not turn.group_message.has_quote
              and not turn.group_message.is_correction):
            unrelated.add(turn.message_memory_id)
    return selected, unrelated, topic_parents


def _plain_group_acknowledgement(message, text):
    # Restrict the local path to whole, plain, unaddressed acknowledgements.
    # Quotes, mentions, rich segments and substantive messages remain open to C.
    return bool(message and message.plain_text_only and not (message.has_quote or message.mentioned_refs
        or message.mentions_self or message.mentions_everyone)
        and text.strip().rstrip('.。').strip().casefold() in _GROUP_ACKNOWLEDGEMENTS)


def runtime_config(config):
    return RuntimeConfig(schema_target=13,scopes=('project-work',),entity_id='project-user',privacy_classes=('PUBLIC','PROJECT','PERSONAL'),model=None,
        heartbeat_us=SECOND,lease_us=30*SECOND,review_interval_us=config.idle_review_seconds*SECOND,idle_recall_us=SECOND,queue_capacity=64,schedule_capacity=128,poll_seconds=.2,
        max_calls_per_day=config.provider_calls_per_day,provider_unknown_calls_per_day=config.provider_unknown_calls_per_day,living=LivingRuntimeConfig(note_retrieval_notes_limit=config.note_retrieval_notes_limit,maintenance_interval_us=60*SECOND,step_interval_us=200_000,max_idle_seconds=2,background_fraction_percent=50,max_model_bytes_per_day=config.provider_wire_bytes_per_day,max_estimated_cost_micro_per_day=max(1,config.provider_cost_ceiling_micro*config.provider_calls_per_day)))

class PortfolioOpportunities:
    """Finite host-approved material availability, not a wish/adoption engine."""
    def __init__(self,app):self.app=app;self.next_at=0
    def opportunity(self):
        a=self.app;r=a.runtime;now=r.clock.utc_now_us()
        if now<self.next_at:return None
        self.next_at=now+int(a.config.activity_interval_seconds*SECOND)
        hour=now//HOUR%24;start,end=a.config.active_start_utc,a.config.active_end_utc
        if start!=end and not (start<=hour<end if start<end else hour>=start or hour<end):return None
        checked=a.work.assess_later_use()
        if checked:return checked
        # Do not bypass an unresolved failure/unknown effect to manufacture activity.
        if r.store.db.execute("SELECT 1 FROM goals WHERE state IN ('FAILED','BLOCKED','ACTIVE','SUSPENDED') LIMIT 1").fetchone():return None
        if r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='LEARNING' AND state NOT IN ('DONE','CANCELLED') LIMIT 1").fetchone():return None
        extension=r.work.skill_development
        if extension:
            pending=extension.opportunity()
            if pending:return pending
            if r.store.db.execute("SELECT 1 FROM jobs WHERE work_kind='CODE_DEVELOPMENT' AND state NOT IN ('DONE','CANCELLED') LIMIT 1").fetchone():return None
        for material in a.config.materials[:a.config.max_autonomous_materials]:
            if a.work.goal_for(material.material_id):continue
            # Source erasure tombstones remain authoritative after process restart.
            input_key = ('private-input:' if material.private_analysis else 'input:') + material.material_id
            if r.store.db.execute("SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.project.material' AND source_reference=? AND state='DELETED'",(input_key,)).fetchone():continue
            try:
                source=a.work.request(material.material_id)
                return {'source':'APPROVED_PROJECT_MATERIAL_OPPORTUNITY','source_memory_id':source}
            except CoreError:return None
        return None

def _confirmed_joint_note(runtime, mid, terms):
    """Recheck a linked note beyond the recent literal window before using it."""
    from ..continuity.memory import is_user_note
    memory = MemoryService(runtime.store)
    try:
        head = memory.metadata(mid)
        if (head['privacy_class'] != 'PROJECT' or head['scope'] != runtime.config.scopes[0]
                or head['entity_id'] != runtime.config.entity_id or head['assessment'] != 'CURRENT'
                or not is_user_note(head)):
            return False
        text = memory.read(mid)['text']
    except CoreError:
        return False
    return all(term in text for term in terms)


class LifeApplication:
    def __init__(self,home,*,clock=None,router=None,bootstrap_grant=False,platform_resolver=None):
        self.home=home_path(home);self.config=load_config(home);self.router=router;self.session=None;self.response_sink=None;self._chat={};self._recent=[];self.closed=False
        self._group_alias_salt=uid()
        self._qq_recent_tags = {}
        self._qq_question_refs = {}
        from ..continuity.current_state import ProjectStateSource
        self.current_project_state=ProjectStateSource(self.config.project_root,self.config.current_project_state) if self.config.current_project_state else None
        self.clock=clock or Clock()
        with ContinuityStore(self.home/'subject/self.db',self.clock,schema_target=13) as s:
            IdentityService(s,OperatorAuthority());MemoryService(s).entity('project-user','PERSON')
        self.runtime=NanaRuntime(self.home/'subject/self.db',runtime_config(self.config),clock=self.clock)
        try:
            # Upgrade only this application's machine-local review timer. Source,
            # goal, commitment and reactive opportunities retain their own cadence.
            schedule=self.runtime.store.db.execute('SELECT * FROM runtime_schedules WHERE dedupe_key=?',('runtime-review-'+digest('project-work')[:24],)).fetchone()
            interval=self.config.idle_review_seconds*SECOND
            if schedule and schedule['interval_us']!=interval:
                self.runtime.scheduler.reschedule_periodic(schedule['schedule_id'],expected_interval_us=schedule['interval_us'],interval_us=interval)
            if self.config.owned_application_profile:
                from ..continuity.hands.service import HandsWork
                self.work=HandsWork(self.runtime,self.config.owned_application_profile,grant=bootstrap_grant,allow_skills=self.config.allow_local_skills,browser_endpoint=self.config.owned_browser_endpoint)
            else:
                spec=learning_spec(*(read_material(self.config.project_root,m) for m in (self.config.practice,self.config.heldout,self.config.transfer)))
                specs=[spec]
                if self.config.document_learning:
                    if len(self.config.document_learning)!=3:raise CoreError('DOCUMENT_THREE_SPLITS_REQUIRED')
                    from ..continuity.project_work.documents import document_learning_spec
                    specs.append(document_learning_spec(*(read_material(self.config.project_root,m) for m in self.config.document_learning)))
                self.work=ProjectWork(self.runtime,self.config.project_root,self.config.materials,self.home/'reports',tuple(specs),grant=bootstrap_grant,allow_skills=self.config.allow_local_skills,motivation_source='CREATIVE_INTEREST')
                if self.config.allow_local_skills and self.config.document_learning:
                    from .skills import DocumentSkills
                    self.runtime.work.skill_development=DocumentSkills(self, specs[-1])
                self.runtime.work.activity_source=PortfolioOpportunities(self)
            old=self.runtime.store.one('core_meta','runtime.life_control');self.control=json.loads(old['value_json']) if old else {'paused':False,'messages':0}
            self.runtime.work.paused=self.control['paused']
            self.policy=ContextPolicy(policy_id='independent-life',allowed_scopes=('project-work',),readable_privacy=('PUBLIC','PROJECT','PERSONAL'),remote_privacy=self.config.remote_privacy)
            from .surfaces import SurfaceSession
            self.surfaces=SurfaceSession(self,self.config.surface_bindings)
            from .ingress import SurfaceIngress
            self.ingress=SurfaceIngress(self)
            from .shared import SharedPresence,LifeOpportunities
            self.shared=SharedPresence(self)
            from ..continuity.retrieval_growth import NoteRetrievalGrowth
            self.runtime.work.note_retrieval_growth=NoteRetrievalGrowth(
                self.runtime, revisited_discussions=self.shared.study_discussions)
            if self.config.shared_presence:self.runtime.work.activity_source=LifeOpportunities(self.runtime.work.activity_source,self.shared)
            self.advanced=None
            if self.config.advanced_life:
                from .advanced import AdvancedLife
                self.advanced=AdvancedLife(self,self.runtime.work.activity_source)
                self.runtime.work.activity_source=self.advanced
            self.bilibili_life = None
            if self.config.bilibili_life and self.config.bilibili_life.enabled:
                from .bilibili_life import BilibiliLife
                self.bilibili_life = BilibiliLife(self, self.runtime.work.activity_source, self.config.bilibili_life)
                self.runtime.work.activity_source = self.bilibili_life
            from ..migration.archive_ingress import ArchiveImportService
            self.legacy_imports = ArchiveImportService(self)
            self.legacy_imports.reconcile()
            self._legacy_review_at = 0
            from .platform_runtime import PlatformRuntime
            self.platforms=PlatformRuntime(self,platform_resolver)
            if self.config.provider_background_cognition and self.router is not None:
                self.bind_provider_cognition()
        except BaseException:self.runtime.stop();raise

    def _save_control(self):
        r=self.runtime;r.lease.assert_current();r.store._put('core_meta',{'key':'runtime.life_control','value_json':canonical(self.control)})
    def pause(self,paused=True):
        self.control['paused']=paused;self.runtime.work.paused=paused;self._save_control();return {'autonomy':'PAUSED' if paused else 'RUNNING'}
    def tick(self):
        now = self.runtime.clock.utc_now_us()
        if now >= self._legacy_review_at:
            self.legacy_imports.reconcile()
            self._legacy_review_at = now + 10_000_000
        incoming=self.ingress.drain()
        return {'surface_ingress':incoming} if incoming else self.runtime.step()
    def sources(self):
        r=self.runtime;out=[]
        if self.config.owned_application_profile:return {'owned_target':self.work.port.target.binding,'tasks':list(self.work.port.tasks),'scope':'OWNED_DEV_APPLICATION_ONLY'}
        for material in self.config.materials:
            row=r.store.db.execute("SELECT m.memory_id,m.lifecycle FROM memories m JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id WHERE e.source_namespace='recorded.project.material' AND e.source_reference=? ORDER BY m.rowid DESC LIMIT 1",('input:'+material.material_id,)).fetchone()
            out.append({'filename':material.relative_path,'material_id':material.material_id,'source_memory_id':row[0] if row else None,'support_state':row[1] if row else 'NOT_YET_OFFERED'})
        return {'approved_sources':out}
    def board(self):
        from .view import life_board
        if self.config.owned_application_profile:
            from ..continuity.hands.view import hands_board
            view=hands_board(self)
        else:view=life_board(self)
        view['shared_experiences']=self.shared.candidates()
        view['surfaces']=[{'binding_id':b.binding_id,'enabled':b.enabled,'mode':b.mode} for b in self.config.surface_bindings]
        view['human_review']='NOT_RUN'
        if self.advanced:view['advanced_life']=self.advanced.view()
        if self.bilibili_life:view['bilibili_life']=self.bilibili_life.view()
        view['platform_runtime']=self.platforms.view()
        return view
    def status(self):
        r=self.runtime
        configured = any(c.send_authorized for c in (*self.config.qq_channels, *self.config.bilibili_channels))
        space = self.surfaces.space_binding_states()
        return {'identity_id':r.identity_id,'autonomy':'PAUSED' if r.work.paused else 'RUNNING','provider':'OFFLINE_NO_PROVIDER' if self.router is None else 'CONFIGURED_NOT_QUALITY_QUALIFIED',
            'space_binding_states':space,
            'retention_classes':{b.binding_id:b.retention_classes() if space.get(b.binding_id,'CURRENT')=='CURRENT'
                                 else () for b in self.config.surface_bindings
                                 if b.mode=='DEVELOPMENT_SHADOW_NO_SEND'},
            'conversation_sequence':{'schema_version':1,'max_inputs':4,'ipc_bytes':16384,'retained_coalescing':False},
            'conversation_continuation':{'schema_version':1,'max_pending':1,'retained_coalescing':False,
                'enabled':callable(getattr(self,'dialogue_continuation_pending',None))},
            'provider_candidate_readiness':1,
            'provider_readiness':self.provider_readiness(),
            'background_cognition':{'startup_enabled':self.config.provider_background_cognition,
                'provider_resource_bound':self.runtime.cognition.provider_factory is not None,
                'provider_configured':self.router is not None,'configuration_scope':'HOST_ONLY'},
            'view':runtime_projection(r,'LIVING_RUNTIME',self.policy,scopes=('project-work',),entity_id='project-user'),
            'learning':[{'state':x['state'],'cursor':x['cursor']} for x in r.store.db.execute("SELECT state,cursor FROM jobs WHERE work_kind='LEARNING' ORDER BY rowid DESC LIMIT 4")],
            'reports':[p.name for p in (self.home/'reports').glob('*.md')], 'pending_authorization':['REAL_PROVIDER_BUDGET_AND_EXPLICIT_SECRET_RESOLVER'] if self.router is None else [],'external_social_delivery':
                'CONFIGURED_REQUIRES_RUNTIME_AUTHORITY' if configured else 'DISABLED'}
    def provider_readiness(self, *, privacy='PROJECT', operation='COGNITION'):
        from .readiness import provider_readiness
        return provider_readiness(self, privacy=privacy, operation=operation)
    def presence(self,state,*,privacy_classes=('PUBLIC',)):
        from ..continuity.open_agency.delivery import RecipientState
        if state not in {'BUSY','AVAILABLE','UNKNOWN'}:raise CoreError('LOCAL_PRESENCE_INVALID')
        r=self.runtime
        value=RecipientState(resource='synthetic://recipient/project-user',entity_id='project-user',availability=state,observed_at_us=r.clock.utc_now_us(),expires_at_us=r.clock.utc_now_us()+60*SECOND,permitted_privacy=privacy_classes)
        # Point-in-time declarations supersede earlier declarations through the
        # existing correction contract. They are not contradictory timeless
        # claims. A separate suffix preserves legacy undated/disputed evidence;
        # no past provenance is rewritten to invent an event time.
        predicate='recipient.'+digest(value.resource)[:32]+'.presence'
        previous=MemoryService(r.store).family('project-user','project-work',predicate)
        current=next((m for m in previous if m['assessment']=='CURRENT' and m['event_time_us'] is not None),None)
        mid=capture(r,'local-presence:'+uid(),value.model_dump(mode='json'),kind='USER_STATEMENT',predicate=predicate,
            event_time_us=value.observed_at_us,correction_of=current['memory_id'] if current else None)
        r.refresh_attention();return {'declared_availability':state,'source_memory_id':mid,'not_inferred_from_contact_frequency':True}
    def _fact_sources(self,privacy=None):
        r=self.runtime;out=[]
        for row in r.store.db.execute("SELECT m.memory_id FROM actions a JOIN continuity_evidence e ON e.source_reference=a.action_id JOIN memories m ON m.source_evidence_id=e.evidence_id WHERE a.capability='world.publish' AND a.state='SUCCEEDED' AND e.source_namespace IN ('recorded.project.local-action','recorded.project.owned-application-action') AND m.lifecycle='ACTIVE' ORDER BY a.rowid DESC LIMIT 3"):
            try:
                memory=MemoryService(r.store).read(row[0])
                from ..continuity.memory import PRIVACY_RANK
                if privacy is not None and PRIVACY_RANK[memory['privacy_class']]>PRIVACY_RANK[privacy]:continue
                out.append(row[0])
            except CoreError:continue
        return tuple(out)
    def _session(self,privacy):
        if self.router is None:raise CoreError('LIVE_PROVIDER_NOT_RUN_OFFLINE_MODE')
        from ..presence.resources import resource_state
        if resource_state(self.runtime.store,self.runtime.config).unresolved_live_calls:raise CoreError('UNRESOLVED_PROVIDER_CALL_NO_RETRY')
        target=self.router.resolve(RouteRequest(operation='COGNITION',privacy_class=privacy,timeout_ms=self.config.provider_timeout_ms,cost_ceiling=self.config.provider_cost_ceiling_micro,context_limit=self.config.provider_context_tokens,output_limit=self.config.provider_output_tokens),self.policy)
        # Additional host ceilings intersect the original Runtime reservations.
        # PREPARED/UNKNOWN attempts count too; absence of a bill is not a refund.
        from .readiness import budget
        budget(self,target.snapshot)
        if self.session is None or self.session.route_snapshot!=target.snapshot:
            if self.session and any(w.is_alive() for w in self.session._workers):raise CoreError('PROVIDER_WORKER_UNRESOLVED')
            self.session=target.cognition_session(self.runtime,project_state_source=self.current_project_state)
            self.session.recover()
        if resource_state(self.runtime.store,self.runtime.config).unresolved_live_calls:raise CoreError('UNRESOLVED_PROVIDER_CALL_NO_RETRY')
        self.session.draft_sink=self.response_sink
        return self.session

    def bind_provider_cognition(self,enabled=True):
        """Explicit owner/startup choice, using the configured route and budget.

        Binding dispatches nothing. Existing applications keep their prior mode
        until their host opts in, and rebind on restart without changing identity.
        """
        self.runtime.cadence.assert_owner()
        if type(enabled) is not bool:raise CoreError('PROVIDER_RESOURCE_BINDING_REQUIRED')
        if not enabled:
            self.runtime.cognition.set_model(self.runtime.config.model)
            return {'enabled':False,'dispatch_happened':False}
        def limits():
            return CognitionBudget(input_tokens=self.config.provider_context_tokens,output_tokens=self.config.provider_output_tokens,
                timeout_ms=self.config.provider_timeout_ms,cost_ceiling_micro=self.config.provider_cost_ceiling_micro)
        def factory(event):
            return self._session(event.privacy_class).subject_port(privacy_class=event.privacy_class,budget=limits())
        def preview(event,frame):
            if self.router is None:raise CoreError('LIVE_PROVIDER_NOT_RUN_OFFLINE_MODE')
            request=RouteRequest(operation='COGNITION',privacy_class=event.privacy_class,timeout_ms=self.config.provider_timeout_ms,
                cost_ceiling=self.config.provider_cost_ceiling_micro,context_limit=self.config.provider_context_tokens,output_limit=self.config.provider_output_tokens)
            snapshot=self.router.inspect(request,self.policy)
            from .readiness import budget
            budget(self,snapshot)
            if frame is None or not (frame.source_memory_ids or frame.source_record_ids):return
            # Constructing an estimator performs no recovery, reservation or
            # provider dispatch (configuration/credential binding remains local).
            # Dispatch uses _session again, including its original recovery gate.
            session=self.session if self.session and self.session.route_snapshot==snapshot else self.router.resolve(request,self.policy).cognition_session(self.runtime,project_state_source=self.current_project_state)
            from ..continuity.world_loop.cognition import subject_focus_inputs
            return session.preview('subject-cognition.'+frame.subject_event_id,'SELF',frame.source_memory_ids,subject_frame=frame,
                **subject_focus_inputs(frame.subject_event_id,event.privacy_class,event.text or 'Assess current concerns; silence is allowed',event.task_class or 'subject_deliberation'),budget=limits())
        self.runtime.cognition.bind_provider(factory,preview)
        return {'enabled':True,'dispatch_happened':False,'owner_startup_rebind_required':True}
    def _question_window(self, revision, recipient, topic, privacy, allowed, proof):
        # QQIngress has verified this exact question, topic and current
        # receipt. Rehydrate only the root input for this call, never the
        # reply, and never add historical text to ordinary recent speech.
        from .dialogue_contracts import DialogueTurn
        records = RecordService(self.runtime.store)
        if not records.current_support(proof) or not allowed(revision[0]):
            return self._recent
        data = records.read(proof)['payload']
        if (data.get('user_memory_id') != revision[0] or data.get('topic') != topic
                or data.get('recipient_context') != recipient.model_dump(mode='json')):
            return self._recent
        source = records.memory.read(revision[0])
        question = DialogueTurn(recipient_context=recipient, message_memory_id=revision[0],
            topic=topic, privacy_class=privacy, speaker='USER', text=source['text'])
        return [question, *self._recent]

    def _pending_fragments(self, pending, recipient_context, topic, privacy, turns=None):
        """Current, same-thread fragments in receipt order, excluding ordinary history."""
        r=self.runtime
        memory=MemoryService(r.store)
        earlier={}
        if pending and recipient_context is not None:
            for turn in (self._recent if turns is None else turns):
                if (turn.message_memory_id not in pending or turn.speaker != 'USER'
                        or turn.recipient_context != recipient_context or turn.topic != topic
                        or turn.privacy_class != privacy or turn.group_message is not None):
                    continue
                try:
                    source=memory.read(turn.message_memory_id)
                except CoreError as exc:
                    if exc.code not in {'MEMORY_UNAVAILABLE','MEMORY_NOT_CURRENT','EVIDENCE_UNAVAILABLE'}:
                        raise
                    continue
                if (source['entity_id']==r.config.entity_id and source['scope']==r.config.scopes[0]
                        and source['privacy_class']==privacy):
                    stated_at=source['event_time_us']
                    earlier[turn.message_memory_id]=(turn.text,source['observed_time_us'] if stated_at is None else stated_at)
        return earlier

    def _model(self,key,phase,mid,text,topic,privacy,cycle=None,retain_shared_life=False,recall_query_terms=(),recipient_context=None,group_message=None,saved_note_selection=None,*,project_status_query=None,unanswered=(),qq_shared_summary=False,allow_notes=True,private_observations=False,discussion=(),video_reference=None,role_note_ids=None,qq_discussion_ref=None,question_allowed=None,revision_context=None,window_turns=None):
        if cycle and cycle.record_id:
            from ..continuity.memory import PRIVACY_RANK
            classification=self.runtime.store.one('continuity_records',cycle.record_id)['privacy_class']
            if PRIVACY_RANK[classification]>PRIVACY_RANK[privacy]:raise CoreError('DIALOGUE_JUDGMENT_PRIVACY_DENIED')
        reply_sources=(*unanswered,mid)
        if cycle:
            event=self.runtime.store.one('subject_events',cycle.event_id)
            if event['record_id']:
                original=RecordService(self.runtime.store).read(event['record_id'])['payload']['input']
                reply_sources=tuple(original['source_memory_ids'])
        # None is ordinary dialogue. An empty revision is an admitted
        # sequence waiting for its correction, with no lookup yet.
        scoped_revision = revision_context is not None
        pending_edit = revision_context == ()
        if scoped_revision and phase == 'INTERPRET':
            # Retained exchanges are projected separately from recent turns.
            # Keep the question, without its old note-backed answer.
            role_note_ids = ()
        revision_context = revision_context or ()
        context_sources=(*reply_sources,*revision_context)
        session=self._session(privacy)
        from .surfaces import corrected_summary_label, recent_summaries, single_work_title, work_request_fragments
        continuity=()
        linked=None
        work_title=corrected_label=None
        edited = ()
        invalid_change = False
        qq = recipient_context and recipient_context.platform in {'qq.onebot', 'qq.official'}
        allow_summaries = not pending_edit and group_message is None and (not qq or qq_shared_summary)
        if window_turns is None:
            window_turns = self._recent
        if allow_summaries:
            pending=tuple(source for source in context_sources if source!=mid)
            earlier=self._pending_fragments(pending,recipient_context,topic,privacy,window_turns)
            fragments=(text,*(fragment for fragment,_ in reversed(earlier.values())))
            if len(earlier) == len(pending):
                private_project = (privacy == 'PROJECT' and recipient_context
                                   and (qq or recipient_context.platform == 'nana.space')
                                   and self.surfaces._binding(recipient_context.binding_id).surface == 'chat.direct')
                from .surfaces import edited_work_question, pending_question_change
                if private_project and pending and pending_question_change(fragments):
                    from ..continuity.open_agency.world import nfkc_casefold
                    edited, previous = edited_work_question(fragments)
                    invalid_change = not edited
                    # Preserve unrelated qualifiers and any label restored by the final edit.
                    recall_query_terms = tuple(term for term in recall_query_terms
                                               if nfkc_casefold(term.strip()) not in previous)
                fragments = edited or work_request_fragments(fragments)
                work_title = single_work_title(fragments)
                corrected_label = corrected_summary_label(fragments)
                if work_title and not corrected_label and private_project:
                    from .surfaces import work_owner_label
                    corrected_label = work_owner_label(fragments)
            summary_query=dict(query_fragments=fragments, corrected_label=corrected_label,
                               related_terms=recall_query_terms if phase=='RENDER' else ())
            summaries=() if invalid_change else recent_summaries(self,topic,privacy,work_title=work_title,**summary_query)
            if (work_title and privacy=='PROJECT' and not discussion and recipient_context
                    and (qq or recipient_context.platform=='nana.space') and (edited or text.rstrip().endswith(('？','?')))
                    and self.surfaces._binding(recipient_context.binding_id).surface=='chat.direct'
                    and not any(single_work_title((s,))==work_title for _,s in summaries)):
                from .surfaces import linked_work_summaries
                linked=linked_work_summaries(self,topic,privacy,work_title,**summary_query)
                if linked is not None:
                    summaries=linked
            continuity=tuple(source for source, _ in summaries)
            if (not invalid_change and not discussion and phase=='RENDER' and cycle.context_fit.mode in {'CHAT','SHARE','HELP'}
                    and not project_status_query and not cycle.context_fit.saved_note_recall
                    and 'bv' not in text.casefold()):
                # An explicit work title can identify a previous discussion
                # without model keywords. Do not turn it into a general search.
                video_terms=recall_query_terms
                if (linked is None and not video_terms and work_title and privacy=='PROJECT'
                        and (edited or text.rstrip().endswith(('？','?')))
                        and self.config.shared_presence and (edited or '《' in text or
                            (2 <= len(fragments) <= 4 and any(
                                part.strip().startswith('《') and part.strip().endswith('》')
                                for part in fragments[1:])))):
                    video_terms=(work_title,)
                    continuity=tuple(source for source,summary in summaries
                                     if single_work_title((summary,))==work_title)
                if linked and self.config.shared_presence and len(earlier)==len(pending):
                    discussion,video_reference=self.shared.aliased_discussion(
                        linked,work_title,recall_query_terms,topic,privacy,recipient_context,
                        qq_shared_summary=qq_shared_summary,corrected_label=corrected_label,
                        question_text=fragments[0],pending_clues=fragments[1:])
                elif linked is None and video_terms:
                    discussion,video_reference=self.shared.related_discussion(summaries,video_terms,topic,privacy,
                        recipient_context,qq_shared_summary=qq_shared_summary,work_title=work_title,
                        corrected_label=corrected_label,question_text=fragments[0], pending_clues=fragments[1:] if len(earlier)==len(pending) else ())
        clarify_video = video_reference == 'MULTIPLE_MATCHES_CLARIFY'
        if clarify_video:
            # Keep all pending questions, but don't answer the ambiguity by
            # reintroducing one clip through summaries, notes or old replies.
            continuity = ()
            recall_query_terms = ()
        facts=self._fact_sources(privacy)[:1] if not discussion and not clarify_video and phase=='RENDER' and cycle.context_fit.mode in {'CHAT','SHARE','HELP'} else ()
        if discussion:
            # The current video parents already include their approved summary.
            # Spare capacity must not restore the alternatives just ruled out.
            continuity = ()
        from ..continuity.memory import PRIVACY_RANK
        candidates=[]
        for index,turn in enumerate(window_turns):
            if turn.recipient_context!=recipient_context or turn.topic!=topic or PRIVACY_RANK[turn.privacy_class]>PRIVACY_RANK[privacy]:continue
            if qq and scoped_revision and (turn.speaker != 'USER' or turn.message_memory_id not in revision_context):
                continue
            if (turn.group_message is None)!=(group_message is None):
                continue
            if group_message is not None and turn.group_message.scope_ref!=group_message.scope_ref:
                continue
            candidates.append((index,turn))
        if group_message is not None and candidates:
            # Group attribution follows when statements happened. The local
            # receipt history can contain a delayed copy of an older turn.
            times = dict(self.runtime.store.db.execute(
                "SELECT memory_id,coalesce(event_time_us,observed_time_us) FROM memories "
                "WHERE memory_id IN (SELECT value FROM json_each(?))",
                (canonical([turn.message_memory_id for _,turn in candidates]),),
            ))
            def occurrence(item):
                return times.get(item[1].message_memory_id, 0)

            candidates.sort(key=occurrence)
            ordered = []
            for _, same_time in groupby(candidates, key=occurrence):
                batch = dict(same_time)
                if len(batch) > 1:
                    # OneBot times have second precision. A same-author
                    # correction gives a stronger ordering than arrival.
                    refs = {turn.group_message.message_ref: (index, turn.group_message.author_ref)
                            for index, turn in batch.items()}
                    dependencies = {}
                    for index, turn in batch.items():
                        message = turn.group_message
                        parent = refs.get(message.quote_candidate_ref)
                        dependencies[index] = (parent[0],) if (message.is_correction and parent
                            and parent[0] != index and parent[1] == message.author_ref) else ()
                    if any(parent > index for index, parents in dependencies.items() for parent in parents):
                        try:
                            order = tuple(TopologicalSorter(dependencies).static_order())
                        except CycleError:
                            order = tuple(batch)
                        batch = {index: batch[index] for index in order}
                ordered.extend(batch.items())
            candidates = [(sequence,turn) for sequence,(_,turn) in enumerate(ordered)]
        memory=MemoryService(self.runtime.store)
        checked={}
        dialogue_origins=set()
        from ..continuity.lived_language import current_video_feedback, has_video_feedback
        # Turning off shared presence also closes the history path for
        # replies grounded in an earlier sharing preference.
        video_reviews = privacy != 'PUBLIC' and (not self.config.shared_presence or has_video_feedback(
            self.runtime.store, self.runtime.config.scopes[0], self.runtime.config.entity_id, topic))
        def current_source(source):
            if clarify_video and source != mid and source not in context_sources:
                return False
            if source not in checked:
                try:
                    m=memory.metadata(source)
                    provenance=m['source_provenance']
                    checked[source]=(PRIVACY_RANK[m['privacy_class']]<=PRIVACY_RANK[privacy]
                        and (not provenance.get('source_reference', '').startswith('note:')
                             or (allow_notes and (role_note_ids is None or source in role_note_ids)))
                        and (provenance.get('coverage') != 'SUMMARY'
                             or (allow_summaries and (not discussion or source in discussion))))
                    # Previous answers also depend on their supporting
                    # summaries matching the current title and corrected label.
                    if ((work_title or corrected_label) and provenance.get('coverage')=='SUMMARY'
                            and source not in continuity and source not in discussion):
                        checked[source]=False
                    # A prior answer may carry the clip interpretation even
                    # when no sharing preference has ever been recorded.
                    if (not self.config.shared_presence and provenance.get('source_namespace')=='recorded.project.material'
                            and provenance.get('source_reference','').startswith('open-life:bilibili-model:')):
                        checked[source]=False
                    if (video_reviews and checked[source] and m['privacy_class']=='PROJECT'
                            and provenance.get('source_namespace')=='recorded.conversation.feedback'):
                        checked[source]=current_video_feedback(self.runtime.store, m, topic,
                            recipient_context if self.config.shared_presence else None)
                    if is_dialogue_origin(provenance):
                        if (question_allowed and checked[source] and source != mid
                                and provenance['source_namespace']=='recorded.conversation.input'):
                            checked[source]=question_allowed(source)
                        dialogue_origins.add(source)
                except CoreError:
                    checked[source]=False
            return checked[source]

        def current_turn(turn):
            return all(current_source(source) for source in (turn.message_memory_id,*turn.support_memory_ids))

        quote_path=()
        related_turn_ids=set()
        if group_message is not None and (quote:=group_message.quote_candidate_ref) is not None:
            target=next(((index,turn) for index,turn in reversed(candidates)
                         if turn.group_message.message_ref==quote and current_turn(turn)),None)
            if target is not None:
                quoted_index,quoted=target
                quote_path=(quoted,)
                paths={quote:quote_path}
                # Follow explicit corrections by the original author within
                # the same scoped window. Each retained edge needs its parent.
                for _,turn in candidates:
                    message=turn.group_message
                    parent=paths.get(message.quote_candidate_ref)
                    if (not message.is_correction or message.author_ref!=quoted.group_message.author_ref
                            or not parent or not current_turn(turn)):
                        continue
                    if len(parent) == _OPTIONAL_DIALOGUE_WINDOW:
                        # Keep the directly quoted turn and the newest end of
                        # the verified chain. Missing links remain unresolved.
                        parent = (parent[0], *parent[2:])
                    quote_path=(*parent,turn)
                    paths[message.message_ref]=quote_path
                # Follow the explicit reply chain. For a correction,
                # make room for the earlier same-author chain in the same window.
                child_index,child=quoted_index,quoted
                ancestors = {}
                while len(quote_path)+len(related_turn_ids)<_OPTIONAL_DIALOGUE_WINDOW:
                    parent_ref=child.group_message.quote_candidate_ref
                    if not parent_ref:break
                    if not child.group_message.is_correction:
                        by_ref = {t.group_message.message_ref: (i, t) for i, t in candidates}
                        chain = _quoted_context(child_index, child.group_message, by_ref, current_turn,
                            limit=_OPTIONAL_DIALOGUE_WINDOW - len(quote_path) - len(related_turn_ids))
                        related_turn_ids.update(t.message_memory_id for t in chain)
                        break
                    parent=next(((index,turn) for index,turn in reversed(candidates)
                                 if index<child_index and turn.group_message.message_ref==parent_ref
                                 and current_turn(turn)),None)
                    if parent is None:break
                    index,turn=parent
                    related_turn_ids.add(turn.message_memory_id)
                    if turn.group_message.author_ref!=child.group_message.author_ref:
                        break
                    ancestors[parent_ref] = turn
                    child_index,child=index,turn
                if ancestors:
                    # The speaker may correct the original twice, not
                    # quote their last edit. Keep the real common parent
                    # visible rather than linking the two edits to each other.
                    latest = times.get(quote_path[-1].message_memory_id, 0)
                    branch = {ref: (parent,) for ref, parent in ancestors.items()}
                    newest = ()
                    for index, turn in candidates:
                        message = turn.group_message
                        if (index <= quoted_index or not message.is_correction
                                or message.author_ref != quoted.group_message.author_ref):
                            continue
                        ref = message.quote_candidate_ref
                        if ref not in branch or not current_turn(turn):
                            continue
                        newest = branch[message.message_ref] = (*branch[ref], turn)
                    if (newest and times.get(newest[-1].message_memory_id, 0) > latest
                            and len(quote_path) + len(related_turn_ids) + len(newest) - 1 <= _OPTIONAL_DIALOGUE_WINDOW):
                        related_turn_ids.discard(newest[0].message_memory_id)
                        quote_path = (*quote_path, *newest)
        unrelated = set()
        ambiguous = set()
        revisions = {}
        if candidates and group_message is not None and (quote_path or group_message.mentioned_refs):
            # Explicitly quoted history is pinned below, including old edits.
            unrelated, ambiguous, revisions = _group_revision_exclusions(candidates, times, current_turn)
            if group_message.quote_candidate_ref in ambiguous:
                group_message = group_message.model_copy(update={'correction_order_unresolved': True})
                quote_path = ()
                related_turn_ids.clear()
        remaining = _OPTIONAL_DIALOGUE_WINDOW - len(quote_path)
        if (group_message is not None and (not group_message.has_quote or quote_path)
                and group_message.mentioned_refs and not group_message.mentions_everyone
                and len(related_turn_ids) < remaining):
            # An @ mention identifies a speaker, never a quoted statement.
            # Give each named participant a turn before filling the remaining
            # window by recency. Do not promote routine acknowledgements.
            # A verified quote stays pinned. An additional named speaker
            # can still supply their own correction in the remaining slots.
            wanted = set(group_message.mentioned_refs) - {t.group_message.author_ref for t in quote_path}
            links = []
            mentioned, off_topic, topic_parents = _mentioned_turns(
                candidates, wanted, text, current_turn, ambiguous, unrelated, revisions)
            unrelated.update(off_topic)
            # Rank before hiding tied branches. Otherwise an @ mention
            # can silently switch to a different topic by this speaker.
            unresolved = {turn.group_message.author_ref for _,turn in mentioned
                          if turn.group_message.message_ref in ambiguous}
            if unresolved:
                group_message = group_message.model_copy(update={
                    'correction_order_unresolved': True,
                    'unresolved_mention_refs': tuple(ref for ref in group_message.mentioned_refs if ref in unresolved),
                })
                unrelated.update(turn.message_memory_id for _,turn in candidates
                                 if turn.group_message.author_ref in unresolved)
            for index, turn in mentioned:
                if turn.group_message.author_ref in unresolved:
                    continue
                related_turn_ids.add(turn.message_memory_id)
                if turn.group_message.is_correction or turn.message_memory_id in topic_parents:
                    links.append((index, turn))
                if len(related_turn_ids) >= remaining:
                    break
            # Walk one verified edge per speaker per round. Only an
            # explicit same-author correction can continue past its parent.
            if links:
                by_ref = {t.group_message.message_ref: (i, t) for i, t in candidates}
                while links and len(related_turn_ids) < remaining:
                    index, turn = links.pop(0)
                    if turn.message_memory_id in topic_parents:
                        chain_ids = topic_parents[turn.message_memory_id]
                        if len(related_turn_ids | chain_ids) <= remaining:
                            related_turn_ids.update(chain_ids)
                        continue
                    parent = by_ref.get(turn.group_message.quote_candidate_ref)
                    if (not parent or parent[0] >= index
                            or parent[1].group_message.author_ref != turn.group_message.author_ref
                            or not current_turn(parent[1])):
                        continue
                    related_turn_ids.add(parent[1].message_memory_id)
                    if parent[1].group_message.is_correction or parent[1].message_memory_id in topic_parents:
                        links.append(parent)
        if revisions and related_turn_ids:
            # Preserve the respondent's actual quote. A later revision is
            # another edge from its author, never a replacement target.
            for _, turn in candidates:
                if turn.message_memory_id not in related_turn_ids:
                    continue
                updates = revisions.get(turn.group_message.message_ref)
                if updates and len(related_turn_ids | updates) <= remaining:
                    related_turn_ids.update(updates)
        if ambiguous:
            candidates = [(i, turn) for i, turn in candidates
                          if turn.group_message.message_ref not in ambiguous]
        quote_sources={turn.message_memory_id for turn in quote_path}

        def pinned(turn):
            return (turn.message_memory_id in reply_sources or turn.message_memory_id in quote_sources
                    or (turn.speaker=='USER' and turn.message_memory_id in revision_context))

        picked=[];history_sources=set();truncated=False
        for index,turn in sorted(candidates,key=lambda item:(not pinned(item[1]),
                item[1].message_memory_id not in related_turn_ids,-item[0])):
            if len(picked)>=_OPTIONAL_DIALOGUE_WINDOW:
                truncated=True
                break
            if (turn.message_memory_id in unrelated and turn.message_memory_id not in related_turn_ids
                    and not pinned(turn)):
                truncated=True
                continue
            sources={turn.message_memory_id,*turn.support_memory_ids}
            if not current_turn(turn):continue
            # The local withdrawal closure is distinct from visible evidence.
            combined=history_sources|sources
            if len(combined|{mid})>64 or len(combined-dialogue_origins)>16:
                truncated=True
                continue
            history_sources.update(sources)
            picked.append((index,turn))
        recent=[turn for _,turn in sorted(picked)]
        pending=set(context_sources)-{mid}
        if not pending<={turn.message_memory_id for turn in recent if turn.speaker=='USER'}:
            raise CoreError('DIALOGUE_CONTINUATION_CONTEXT_UNAVAILABLE')
        if cycle and cycle.context_fit.mode=='PROJECT_STATUS':
            project_status_query=True
        elif project_status_query is None:
            project_status_query=LiteralSpanInterpreter().interpret(text).kind=='PROJECT_STATUS'
        sharing=None
        if (phase=='RENDER' and discussion and recipient_context and not qq and privacy=='PROJECT'
                and video_reference in {'CHOSE_SILENCE','SHARE_INTENT_DELIVERY_UNVERIFIED'}
                and cycle.context_fit.mode in {'CHAT','SHARE','HELP'} and not cycle.context_fit.saved_note_recall):
            from ..continuity.lived_language import video_sharing_preference
            choice,proof=video_sharing_preference(self.runtime.store,self.runtime.config.scopes[0],
                self.runtime.config.entity_id,topic,recipient_context=recipient_context.model_dump(mode='json'))
            if proof:
                sharing=choice
        descriptor=DialogueContext(recent_history_truncated=truncated or any(t.text_truncated for t in recent),retain_shared_life=retain_shared_life,conversation_decision=cycle.conversation_decision if cycle else None,project_status_query=project_status_query,message_memory_id=mid,topic=topic,privacy_class=privacy,phase=phase,
            recipient_context=recipient_context,
            video_reference=video_reference,video_topic_sharing=sharing,
            reply_character_limit=2048 if cycle and cycle.realization_target else 16384,
            communication_purpose=CommunicationPurpose(cycle_id=cycle.cycle_id,respond_to_memory_ids=reply_sources,purpose=cycle.intention.purpose,choice=cycle.communication_choice) if cycle else None,
            judgment=cycle.judgment.stance if cycle else None,intention=cycle.intention.kind if cycle else None,context_mode=cycle.context_fit.mode if cycle else None,effect_status='VERIFIED_EFFECT' if facts else 'NONE')
        budget=CognitionBudget(input_tokens=self.config.provider_context_tokens,output_tokens=self.config.provider_output_tokens,timeout_ms=self.config.provider_timeout_ms,cost_ceiling_micro=self.config.provider_cost_ceiling_micro)
        def prepare(turns, *, require_recall_note=False):
            window=descriptor.model_copy(update={'recent_history_truncated':descriptor.recent_history_truncated or len(turns)<len(recent)})
            data={'dialogue':window.model_dump(mode='json')}
            outgoing_group=group_message
            if group_message is not None:
                # Resolve links only against sources still present after budgeting.
                shown={turn.group_message.message_ref for turn in turns}
                def bind_quote(message):
                    ref=message.quote_candidate_ref
                    return message.model_copy(update={'quoted_recent_message_ref':ref if ref in shown else None})
                outgoing_group=bind_quote(group_message)
                turns=[turn.model_copy(update={'group_message':bind_quote(turn.group_message)}) for turn in turns]
            volatile={'dialogue':window.model_copy(update={'text':text,'recent_turns':tuple(turns),'group_message':outgoing_group,
                'unanswered_memory_ids':unanswered}).model_dump(mode='json')}
            # Keep the focused (otherwise newest) approved summary and all
            # pending turns. Other summaries compete for remaining context.
            # An indirect fact cannot survive without the approved alias.
            focused = () if discussion else continuity[:2 if linked else 1]
            sources=tuple(dict.fromkeys((mid,*context_sources,*discussion,*facts,*focused,*(t.message_memory_id for t in turns))))
            optional = continuity[len(focused):][:max(0,16-len(sources))]
            return session.prepare(key,'INTERPRET' if phase=='INTERPRET' else 'SOCIAL',sources,
                role_input=data,volatile_input=volatile,query_terms=recall_query_terms if phase=='RENDER' and allow_notes else (),
                saved_note_selection=saved_note_selection,require_recall_note=require_recall_note,budget=budget,
                summary_candidates=optional,include_prior_speech=not scoped_revision,
                qq_discussion_ref=(qq_discussion_ref if qq and discussion and retain_shared_life
                    and allow_summaries and allow_notes and not project_status_query
                    and not cycle.context_fit.saved_note_recall else None),
                dialogue_source_allowed=current_source if (not allow_notes or question_allowed or work_title or corrected_label or discussion or clarify_video or role_note_ids is not None or video_reviews
                    or (qq and not (allow_notes and allow_summaries))) else None,
                platform_query_terms=recall_query_terms if private_observations and phase=='RENDER' else ())
        focused_recall=saved_note_selection is not None and len(saved_note_selection[0])==1
        required=[turn for turn in recent if pinned(turn)]
        windows=[recent]
        # Shed interjections before giving up a resolvable history. The
        # original required-only fallback still applies if the chain is large.
        if related_turn_ids:
            linked=[turn for turn in recent if pinned(turn) or turn.message_memory_id in related_turn_ids]
            if len(required)<len(linked)<len(recent):windows.append(linked)
        if group_message is None and not focused_recall and recent:
            latest=recent[-1].message_memory_id
            exchange=[turn for turn in recent if pinned(turn) or turn.message_memory_id==latest]
            if len(required)<len(exchange)<len(recent):windows.append(exchange)
        if len(required)<len(recent):windows.append(required)
        if len(quote_path)>2:
            # A long correction can exhaust the budget even after removing
            # unrelated history. Retain both ends without inventing an edge.
            endpoints = {quote_path[0].message_memory_id, quote_path[-1].message_memory_id}
            focused = [turn for turn in recent if turn.message_memory_id in endpoints or turn.message_memory_id in reply_sources]
            if len(focused)<len(required) and endpoints<={turn.message_memory_id for turn in focused}:
                windows.append(focused)
        for index,turns in enumerate(windows):
            try:
                request=prepare(turns, require_recall_note=focused_recall and index==0 and len(windows)>1)
                break
            except CoreError as exc:
                if (index+1==len(windows)
                        or exc.code not in {
                            'INSUFFICIENT_CONTEXT_BUDGET','PERSON_SELF_CONTEXT_BUDGET',
                            'COGNITION_SOURCE_OUTSIDE_CONTEXT_BUDGET','MODEL_REQUEST_TOKEN_BUDGET',
                            'DIALOGUE_RECALL_SOURCE_OUTSIDE_CONTEXT_BUDGET','DIALOGUE_HISTORY_SUPPORT_BOUND',
                        }):
                    raise
        result=session.execute(request)
        if result['state']!='PROPOSED':raise CoreError(result.get('error_code','DIALOGUE_NOT_PROPOSED'))
        return session,result['record_id'],discussion,video_reference

    def _expire_qq_turns(self, audience, tags, *, live_tags=None):
        # A recall suppresses volatile context only. Erasing an approved
        # record still requires the original owner's withdrawal operation.
        expired = set(tags)
        removed = {mid for mid, (owner, tag) in self._qq_recent_tags.items()
                   if owner == audience and (tag in expired or (live_tags is not None and tag not in live_tags))}
        if removed:
            self._recent = [turn for turn in self._recent if turn.message_memory_id not in removed
                            and removed.isdisjoint(turn.support_memory_ids)]
        # The input can roll out before an answer based on it. Retain its
        # opaque recall tag only while the bounded window still depends on it.
        live = {mid for turn in self._recent for mid in (turn.message_memory_id, *turn.support_memory_ids)}
        for mid in removed:
            self._qq_question_refs.pop(mid, None)
        self._qq_recent_tags = {mid: token for mid, token in self._qq_recent_tags.items() if mid in live}

    def _remember_recent(self,*turns):
        # More than one recipient may be active. Bound temporary storage by
        # bytes, then select a small scoped window before every model call.
        self._recent.extend(turns)
        remaining=_RECENT_DIALOGUE_BYTES
        first=len(self._recent)
        for turn in reversed(self._recent):
            remaining-=len(turn.model_dump_json().encode('utf-8'))
            if remaining<0:break
            first-=1
        del self._recent[:first]
        if self._qq_question_refs:
            self._qq_question_refs = {turn.message_memory_id: self._qq_question_refs[turn.message_memory_id]
                                      for turn in self._recent if turn.speaker == 'USER'
                                      and turn.message_memory_id in self._qq_question_refs}

    def chat(self,text,*,topic='daily',privacy='PERSONAL',message_id=None,surface=None,support_memory_ids=(),source_key=None,retain_shared_life=False,reply_target=None,_defer_render=False,_respond_to=(),_group_message=None,_qq_shared_summary=False,_qq_shared_notes=False,_qq_private_observations=False,_shared_video=(None,()),_qq_recall_ref=None,_qq_discussion_ref=None,_qq_note_owner=None,_space_receipt_ref=None,_revision_context=None,_qq_question_record=None):
        if type(_defer_render) is not bool or type(_respond_to) is not tuple or len(_respond_to)>3 or (reply_target is not None and (_defer_render or _respond_to)):
            raise CoreError('DIALOGUE_SEQUENCE_BOUND')
        if type(text) is not str or not 1<=len(text)<=2048:raise CoreError('LOCAL_MESSAGE_BOUND')
        if type(retain_shared_life) is not bool:raise CoreError('CONVERSATION_RETENTION_INVALID')
        # An explicit whole rest/return declaration has a delivery-only scope.
        # Do not promote a model interpretation or third-party quotation to it.
        from ..continuity.dialogue_shadow.bridge import rest_delivery_signal
        rest=rest_delivery_signal(text)
        if rest:
            from ..continuity.subject.context_fit import REST_DELIVERY_TOPIC
            if topic != REST_DELIVERY_TOPIC:
                _qq_shared_summary=False
            topic=REST_DELIVERY_TOPIC
        r=self.runtime;key=message_id or uid();event_key=source_key or 'local.chat.'+key
        if key in self._chat:return {'message_id':key,'state':'ALREADY_REVIEWED_NO_REPLAY'}
        if r.store.db.execute('SELECT 1 FROM subject_events WHERE source_key=?',(event_key,)).fetchone():return {'message_id':key,'state':'ALREADY_REVIEWED_NO_REPLAY'}
        # Metadata has the same classification as its source, and optional
        # approved summary parents participate in normal privacy/deletion closure.
        from ..continuity.contracts import EvidenceInput,Provenance,MemoryCandidate,MemoryType
        memory=MemoryService(r.store);reference='message:'+digest(event_key)
        from ..continuity.contracts import PENDING_LOCAL_RECEIPT
        body=PENDING_LOCAL_RECEIPT
        old=r.store.db.execute("SELECT observed_time_us,event_time_us FROM continuity_evidence WHERE source_namespace='recorded.local.message' AND source_reference=?",(reference,)).fetchone()
        observed_at_us=old['observed_time_us'] if old else surface.observed_at_us if surface else r.clock.utc_now_us()
        occurred_at_us=old['event_time_us'] if old else surface.occurred_at_us if surface else None
        eid=memory.capture(EvidenceInput(provenance=Provenance(domain='LOCAL_INTERACTION_METADATA',source_namespace='recorded.local.message',source_reference=reference,source_kind='DIRECT_OBSERVATION'),text=body,privacy_class=privacy,observed_time_us=observed_at_us,event_time_us=occurred_at_us))
        mid=memory.add(MemoryCandidate(entity_id=r.config.entity_id,scope=r.config.scopes[0],memory_type=MemoryType.EPISODIC,epistemic_kind='OBSERVATION',source_evidence_id=eid,text=body,derived_from=tuple(support_memory_ids)))
        if retain_shared_life:
            from ..continuity.person_self import retain_input
            mid=retain_input(r.store,entity_id=r.config.entity_id,scope=r.config.scopes[0],text=text,privacy=privacy,message_id=event_key,observed_at_us=surface.observed_at_us if surface else None)
        discussion=()
        video_reference=None
        proposal=None;recall_query_terms=();saved_note_selection=None
        feedback_terms=()
        feedback_ref=None
        role_candidates=frozenset()
        recipient_context=DialogueRecipient(platform=surface.platform,binding_id=surface.session_id,conversation_id=surface.conversation_id) if surface is not None else None
        allow_notes=(not recipient_context or recipient_context.platform not in {'qq.onebot','qq.official'}
                     or (_qq_shared_notes and _group_message is None and privacy=='PROJECT'))
        question_allowed = None
        if (recipient_context and recipient_context.platform in {'qq.onebot','qq.official'}
                and _group_message is None and privacy == 'PROJECT'):
            from .platform_bridge import private_correction_guard
            question_allowed = private_correction_guard(r.store, _qq_note_owner, recipient_context.binding_id,
                                                        self.config.revision, discussion_ref=_qq_discussion_ref)
        revision_context=_revision_context or ()
        quoted_edit = (_revision_context is not None and recipient_context is not None
                       and recipient_context.platform in {'qq.onebot','qq.official'})
        window_turns = self._recent
        if quoted_edit:
            from .memory_notes import revised_note_question
            if (privacy != 'PROJECT' or _respond_to or _group_message or surface.surface != 'chat.direct'
                    or not (_qq_shared_summary or _qq_shared_notes)):
                raise CoreError('DIALOGUE_SEQUENCE_BOUND')
            if _qq_shared_notes and revision_context and _qq_question_record:
                from .platform_bridge import private_correction_guard
                allowed = private_correction_guard(r.store, _qq_note_owner, recipient_context.binding_id,
                                                    self.config.revision, require_receipt=True)
                window_turns = self._question_window(revision_context, recipient_context, topic, privacy, allowed, _qq_question_record)
            current = self._pending_fragments(revision_context,recipient_context,topic,privacy,window_turns)
            if (not current or tuple(current) != revision_context or not all(map(question_allowed, current))
                    or not revised_note_question(text, tuple(part for part,_ in current.values()))):
                _revision_context = revision_context = ()
                allow_notes = False
        elif _revision_context is not None:
            if (not retain_shared_life or not recipient_context or recipient_context.platform!='nana.space'
                    or _respond_to or _group_message or privacy!='PROJECT' or len(revision_context)>3):
                raise CoreError('DIALOGUE_SEQUENCE_BOUND')
            # Never search on an intermediate hint that has already been corrected.
            allow_notes=False
            if revision_context:
                from .surfaces import corrected_summary_label
                current=self._pending_fragments(revision_context,recipient_context,topic,privacy)
                if tuple(current)!=revision_context:
                    raise CoreError('SURFACE_SEQUENCE_INTERRUPTED_NO_REPLAY')
                # An owner correction narrows approved summaries only. Do
                # not use the old person's name as a saved-note search cue.
                fragments=(text, *(part for part,_ in reversed(current.values())))
                allow_notes=not corrected_summary_label(fragments)
        literal=LiteralSpanInterpreter().interpret(text);kind=literal.kind if literal.basis=='LITERAL_SPAN' else 'UNCLEAR';basis='EXPLICIT' if literal.basis=='LITERAL_SPAN' else 'INTERPRETED';rid=None;provider_state='LIVE_PROVIDER_NOT_RUN'
        project_status_query=literal.kind=='PROJECT_STATUS'
        explicit_boundary=kind in _BOUNDARY_SIGNALS and basis=='EXPLICIT'
        try:
            from ..continuity.subject.context_fit import depth_boundary
            closed,_,_=depth_boundary(r.store,'project-user','project-work',topic,r.config.privacy_classes,surface=surface)
            if closed or explicit_boundary:raise CoreError('TOPIC_BOUNDARY_NO_MODEL_CALL')
            if kind=='UNCLEAR' and _plain_group_acknowledgement(_group_message,text):
                kind='CHAT'
                raise CoreError('LOCAL_GROUP_ACKNOWLEDGEMENT')
            if _group_message is None and not project_status_query and not quoted_edit:
                if _shared_video[1]:
                    discussion=_shared_video[1]
                    if (surface and surface.surface == 'chat.direct'
                            and recipient_context.platform not in {'qq.onebot','qq.official'}):
                        video_reference='SHARE_INTENT_DELIVERY_UNVERIFIED'
                else:
                    discussion,video_reference=self.shared.discussion_context(text,topic,privacy,recipient_context,
                        qq_shared_summary=_qq_shared_summary)
            session,rid,_,_=self._model('life.interpret.'+key,'INTERPRET',mid,text,topic,privacy,retain_shared_life=retain_shared_life,recipient_context=recipient_context,group_message=_group_message,project_status_query=project_status_query,unanswered=_respond_to,qq_shared_summary=_qq_shared_summary,allow_notes=allow_notes,discussion=discussion,question_allowed=question_allowed,revision_context=_revision_context,window_turns=window_turns)
            meaning=session.proposal(rid).proposal.dialogue
            recall_query_terms=session.take_recall_terms(rid)
            proposal=meaning.conversation_proposal if retain_shared_life else None
            # Literal user boundary beats contradictory model interpretation.
            if kind not in {'DECLINE_DEPTH','DECLINE_DELIVERY','REOPEN','REOPEN_DELIVERY','PROJECT_STATUS'}:

                kind=meaning.kind if meaning.confidence in {'RELEVANT','HIGH'} else 'UNCLEAR'
                basis='MODEL_PROPOSAL' if meaning.confidence in {'RELEVANT','HIGH'} else 'INTERPRETED'
            provider_state='MODEL_PROPOSAL_ACCEPTED_NOT_QUALITY_QUALIFIED'
        except CoreError as exc:provider_state=exc.code
        if (allow_notes and basis=='MODEL_PROPOSAL' and kind=='CHAT' and rid
                and RecordService(r.store).read(rid)['payload'].get('saved_note_recall') is True):
            from ..continuity.context import search_saved_notes
            from ..continuity.world_loop.cognition import allowed_for_request
            from .memory_notes import (note_recording_window, general_recall_cue, unhinted_question,
                                       segmented_recall_question, role_lookup, explicit_note_terms, field_question_cue,
                                       revised_note_question, standalone_work_title)
            allowed=allowed_for_request(session.transport,session.policy,{'dialogue':{'privacy_class':privacy}})
            lookup_context=revision_context or _respond_to
            earlier=self._pending_fragments(lookup_context,recipient_context,topic,privacy,window_turns)
            stated_at=observed_at_us if occurred_at_us is None else occurred_at_us
            window=note_recording_window(text,self.config.timezone,observed_at_us=stated_at)
            if window is None and earlier:
                # Apply date edits in receipt order within the pending reply.
                # Resolve relative days using the time of each statement.
                for fragment,fragment_time in earlier.values():
                    revision=note_recording_window(fragment,self.config.timezone,
                        observed_at_us=fragment_time,continuation=window is not None)
                    if revision is not None:
                        window=revision
                if window is not None:
                    revision=note_recording_window(text,self.config.timezone,observed_at_us=stated_at,continuation=True)
                    if revision is not None:
                        window=revision
            # A qualifier can occur in another part of this input. Ordinary
            # history and inferred hints cannot promote a joint literal match.
            # Keep model hints for other reads unless superseded by the speaker.
            note_terms=recall_query_terms
            pending_text=tuple(t for t,_ in earlier.values())
            own_project=(privacy=='PROJECT' and privacy in allowed and not _group_message
                         and tuple(earlier)==lookup_context)
            revised_question = unhinted = ()
            unresolved_edit = False
            if own_project:
                revised_question = revised_note_question(text, pending_text, dated=window is not None)
                if revised_question:
                    from .surfaces import single_work_title
                    current_title = single_work_title(revised_question)
                if revised_question and (window is not None or len(note_terms) != 1
                        or note_terms[0].casefold() != current_title
                        or (pending_text and not standalone_work_title(pending_text[0]))
                        or (not pending_text and not text.endswith(revised_question[0]))):
                    # The interpreter may have kept the retracted title.
                    # Only a qualified whole-question method can answer.
                    recall_query_terms = ()
                    unhinted = revised_question
                    note_terms = (''.join(revised_question),)
                if not revised_question and pending_text and '《' in ''.join(pending_text):
                    # A rejected join must not fall back to a retracted title,
                    # even if the interpreter saw it in the pending messages.
                    from .surfaces import pending_work_edit, work_request_fragments
                    fragments = (text, *reversed(pending_text))
                    unresolved_edit = pending_work_edit(pending_text, text) or work_request_fragments(fragments) != fragments
                if not unhinted and not unresolved_edit and window is None:
                    note_terms=explicit_note_terms(note_terms,text,earlier=pending_text)
            # A verified note request can arrive without search words.
            # Use only the complete current question, never the last topic
            # or an inferred keyword. Pending fragments stay read-only.
            if not recall_query_terms and not note_terms and own_project:
                unhinted=unhinted_question(text,pending_text,dated=window is not None)
                if unhinted:
                    note_terms=(''.join(unhinted),)
            literal_terms={term.casefold() for term in note_terms}
            input_fragments=(text.casefold(),*(fragment.casefold() for fragment,_ in earlier.values()))
            grounded_terms={term for term in literal_terms if any(term in part for part in input_fragments)}
            prefer_joint_terms=len(literal_terms)>1 and grounded_terms==literal_terms
            # A recording day narrows the scope. It does not ground an
            # unrelated name in the clauses following that day.
            dated_parts=()
            if window is not None and literal_terms and not unhinted and own_project:
                dated_parts=unhinted_question(text,pending_text,dated=True)
            unsupported_join=unresolved_edit or bool(_respond_to and not unhinted and privacy=='PROJECT'
                                  and (window is None or len(dated_parts)>1)
                                  and literal_terms and not grounded_terms)
            if unsupported_join:
                note_terms=recall_query_terms=()
            named_link=None
            if (privacy=='PROJECT' and privacy in allowed and not _group_message and not _respond_to
                    and window is None and len(note_terms)==2 and not prefer_joint_terms):
                # Avoid an OR match on the title alone when the other term
                # names a previous corrected lookup for this same audience.
                named=[t for t in note_terms if t in text]
                inferred=tuple(t for t in note_terms if t not in text)
                if len(named)==1 and (cue:=general_recall_cue(inferred,text)):
                    from ..continuity.person_self import confirmed_note_link
                    named_link=confirmed_note_link(r.store,r.config.entity_id,r.config.scopes[0],topic,
                        recipient_context,cue,question_text=text,work_hint=named[0],question_allowed=question_allowed)
            notes,lesson_refs,gap=search_saved_notes(r.store,r.authority,r.config.entity_id,
                (r.config.scopes[0],),allowed,note_terms,event_window_us=None if unsupported_join else window,
                prefer_joint_terms=prefer_joint_terms or named_link is not None, unhinted=unhinted)
            saved_note_selection=(tuple(note['memory_id'] for note in notes),lesson_refs,gap)
            if named_link is not None and gap is None:
                note_id,proof=named_link
                if not note_id or any(n['memory_id'] != note_id for n in notes):
                    # Conflicting current evidence or multiple named works.
                    saved_note_selection=((),(),None)
                elif not notes:
                    feedback_ref=proof
                    saved_note_selection=((note_id,),(),None)
            # A second entry point can extract only the title and names.
            # Keep the exact statement for role matching, never concatenate
            # disjoint hints or introduce a note outside the joint matches.
            # A client may extract just the common title. Never infer
            # additional fields from history or from the candidate notes.
            title_only=(privacy in allowed and len(note_terms)==1 and notes
                        and sum(part.count(note_terms[0].casefold()) for part in input_fragments)==1
                        and any(note_terms[0] in n['text'].partition('\n')[0] for n in notes))
            whole = None
            tail_hint=field_hint=False
            if len(note_terms)==1 and notes and not title_only and own_project:
                from ..continuity.retrieval_growth import named_role_hint
                # A recording day scopes the search but is not a role.
                # Punctuation here only recognizes a possible question.
                # G still checks the original breaks in role_lookup below.
                parts=dated_parts if window is not None else (*pending_text,text)
                if parts:
                    hint,=note_terms
                    tail_hint=2<=len(parts)<=3 and parts[-1].count(hint)==1
                    question='，'.join(parts)
                    field_hint=(field_question_cue(hint,question) is not None
                                or named_role_hint(hint,question,notes))
            if ((prefer_joint_terms or title_only or tail_hint or field_hint) and notes and not lesson_refs and not gap
                    and own_project and all(n['privacy_class']=='PROJECT' for n in notes)):
                question_parts = revised_question or (*pending_text, text)
                whole, needs_frame, role_fragments = role_lookup(note_terms, question_parts[-1],
                    earlier=question_parts[:-1], dated=window is not None, field_hint=field_hint)
            # A short title can also match longer titles. A lone hint
            # must agree with the exact heading in G's qualified frame.
            mixed_titles=whole and len({n['text'].partition('\n')[0].strip() for n in notes})>1
            if whole and (not mixed_titles or title_only or tail_hint or field_hint or segmented_recall_question(note_terms,whole)):
                from ..continuity.person_self import confirmed_note_link
                from ..continuity.retrieval_growth import recall_with_qualified_method
                role_candidates=frozenset(saved_note_selection[0])
                # An undated direct correction cannot override the requested
                # recording day or become feedback about another day.
                # With overlapping titles a confirmed correction belongs
                # to the same full question, never a bare title or fragment.
                exact=bool(mixed_titles and title_only)
                bare=exact and not any(ch.isalnum() for ch in whole.replace(note_terms[0], ''))
                link=None if window is not None or _respond_to or revised_question or bare else confirmed_note_link(
                    r.store,r.config.entity_id,r.config.scopes[0],topic,recipient_context,whole,
                    question_text=text,exact_question=exact,question_allowed=question_allowed,
                    role_hint=note_terms[0] if title_only or field_hint else None,
                    sole_note=notes[0] if title_only and len(notes)==1 else None)
                if link is not None:
                    if (link[0] in role_candidates or (len(notes)==4 and link[0]
                            and _confirmed_joint_note(r,link[0],note_terms))):
                        feedback_ref=link[1]
                        saved_note_selection=((link[0],),(),None)
                    else:
                        saved_note_selection=((),(),None)
                else:
                    try:
                        hits,proof=recall_with_qualified_method(r.store,r.authority,r.config.entity_id,
                            (r.config.scopes[0],),allowed,(whole,),role_terms=note_terms,
                            joint_literal=notes,event_window_us=window, needs_frame=needs_frame,
                            role_fragments=role_fragments)
                    except CoreError as exc:
                        if exc.code not in {'NOTE_RECALL_TIME_BOUND','NOTE_STRATEGY_SCOPE_BOUND'}:
                            raise
                        if len(notes)==1:
                            saved_note_selection=((),(),exc.code+'_NO_ABSENCE_CLAIM')
                    else:
                        # At the literal limit a newer title can crowd out
                        # the only exact title and role. G already read the
                        # qualified snapshot under this scope and privacy.
                        if field_hint and not proof:
                            # A lone name hit cannot settle a multi-role request.
                            saved_note_selection=((),(),None)
                        elif title_only and len(hits)==1 and not proof:
                            # No qualified frame applied. Keep the ordinary
                            # title lookup and its original feedback span.
                            role_candidates=frozenset()
                        elif (len(hits)==1 and (hits[0]['memory_id'] in role_candidates
                                or (len(notes)==4 and proof and hits[0]['privacy_class']=='PROJECT'
                                    and all(t in hits[0]['text'] for t in note_terms)))):
                            notes=hits
                            saved_note_selection=((hits[0]['memory_id'],),proof,None)
                        elif len(notes)==1:
                            saved_note_selection=((),(),None)
                if role_candidates and window is None and not revised_question and not _respond_to and retain_shared_life and not saved_note_selection[2]:
                    feedback_terms=(whole,)
            # A self-correction in one retained turn has a verifiable
            # contiguous suffix. Never offer feedback on a reconstructed join.
            if (revised_question and window is None and not lookup_context and not saved_note_selection[2]
                    and text.endswith(revised_question[0]) and text.count(revised_question[0]) == 1):
                from ..continuity.person_self import confirmed_note_link
                cue = revised_question[0]
                ids = saved_note_selection[0]
                link = confirmed_note_link(r.store, r.config.entity_id, r.config.scopes[0], topic,
                    recipient_context, cue, question_text=text, exact_question=True,
                    rejected_hit=(text, ids[0]) if len(ids) == 1 else None, question_allowed=question_allowed)
                if link:
                    note_id, feedback_ref = link
                    saved_note_selection = ((note_id,) if note_id else (), (), None)
                if retain_shared_life and (not link or feedback_ref):
                    feedback_terms = (cue,)
            # Only a complete, unqualified lookup can teach a general wording.
            # A date-limited miss or an unavailable index says nothing about it.
            if (privacy=='PROJECT' and privacy in allowed and not _group_message
                    and not _respond_to and gap is None and window is None
                    and not revised_question and not role_candidates
                    and (len(note_terms)==1 or (prefer_joint_terms and not notes))
                    and (cue:=general_recall_cue(note_terms,text)
                              or segmented_recall_question(note_terms,text))):
                if not notes and len(note_terms)==1:
                    cue=field_question_cue(cue,text) or cue
                if retain_shared_life:
                    feedback_terms=(cue,)
                if not notes or (len(notes)==1 and notes[0]['privacy_class']=='PROJECT'):
                    from ..continuity.person_self import confirmed_note_link
                    link=confirmed_note_link(r.store,r.config.entity_id,r.config.scopes[0],topic,
                                             recipient_context,cue,question_text=text,question_allowed=question_allowed,
                                             rejected_hit=(text,notes[0]['memory_id']) if notes else None)
                    if link:
                        note_id,feedback_ref=link
                        if note_id:
                            saved_note_selection=((note_id,),(),None)
                        else:
                            saved_note_selection=((),(),None)
                            feedback_terms=()
                    elif len(note_terms)>1 or (notes and cue in notes[0]['text'].partition('\n')[0]):
                        # A complete joint miss also excludes the contiguous literal.
                        # Only G's qualified method may supply a new prediction.
                        from ..continuity.retrieval_growth import recall_with_qualified_method
                        try:
                            revised,proof=recall_with_qualified_method(
                                r.store,r.authority,r.config.entity_id,(r.config.scopes[0],),allowed,
                                (cue,),literal=notes,question=text,
                                role_terms=note_terms if cue!=''.join(note_terms) else ())
                        except CoreError as exc:
                            if exc.code not in {'NOTE_RECALL_TIME_BOUND','NOTE_STRATEGY_SCOPE_BOUND'}:
                                raise
                            if not notes:
                                saved_note_selection=((),(),exc.code+'_NO_ABSENCE_CLAIM')
                                feedback_terms=()
                        else:
                            if revised:
                                if not notes:
                                    notes=revised
                                saved_note_selection=((revised[0]['memory_id'],),proof,None)
        event=SubjectInput(realization_target=reply_target,conversation_proposal=proposal,domain='LOCAL_INTERACTION',source_key=event_key,kind='INTERACTION',origin='USER',entity_id='project-user',scope='project-work',observed_at_us=surface.observed_at_us if surface else r.clock.utc_now_us(),occurred_at_us=surface.occurred_at_us if surface else None,privacy_class=privacy,surface=surface,
            text='Local input reviewed meaning: '+kind,source_memory_ids=(*_respond_to,mid),interaction_signal=InteractionSignal(kind=kind,topic_key=topic,basis=basis,proposal_record_id=rid,
                recalled_note_ids=saved_note_selection[0] if saved_note_selection is not None else (),
                recalled_note_feedback_ref=feedback_ref,
                recalled_note_lesson_refs=saved_note_selection[1] if saved_note_selection is not None else ()))
        qid=r.submit(RuntimeEvent(event_type='USER_EVENT',trigger='INCOMING_EVENT',input=event,causes=(Cause(kind='MEMORY',reference_id=mid),),due_at_us=r.clock.utc_now_us(),priority=3))
        outcome=r.step();queue=r.store.one('runtime_queue',qid)
        if not outcome or not outcome.get('cycle') or queue['state']!='DONE':raise CoreError('LOCAL_INTERACTION_PENDING')
        cycle=outcome['cycle'];draft=None;render_state='NOT_RUN';render_rid=None;wording_generated=False
        observed_only=(cycle.intention.kind=='NO_ACTION' and cycle.intention.behavior in _QUIET_BEHAVIORS
            and not explicit_boundary)
        if rest:
            opposite_boundary = ('EXPLICIT_TOPIC_REOPEN_DELIVERY' if rest=='DECLINE_DELIVERY'
                                 else 'EXPLICIT_TOPIC_DECLINE_DELIVERY')
            # Keep the input receipt even when the current rest state is
            # different or unavailable at this interaction's privacy level.
            observed_only |= cycle.context_fit.reason in {opposite_boundary, 'BOUNDARY_COVERAGE_UNKNOWN'}
        if observed_only:
            render_state='C_CHOSE_SILENCE'
        def deferred_result():
            # This input has its own original C judgment, but no assistant speech
            # is reported. A completed private model draft can be discarded;
            # its original usage/result remain auditable. This owner's next input may
            # carry it forward as an unanswered source; no detached model work.
            from .dialogue_contracts import DialogueTurn
            self._remember_recent(DialogueTurn(recipient_context=recipient_context,group_message=_group_message,message_memory_id=mid,
                topic=topic,privacy_class=privacy,speaker='USER',text=text))
            if cycle.intention_id:
                current=r.store.one('subject_intentions',cycle.intention_id)
                if current['state']=='PENDING':r.subject.transition_intention(cycle.intention_id,expected_revision=current['revision'],state='DROPPED')
            self._reviewed_chat(key)
            return {'message_id':key,'message_memory_id':mid,'provider_state':provider_state,
                'render_state':'DEFERRED_TO_CONTINUATION','mode':cycle.context_fit.mode,
                'judgment':cycle.judgment.stance,'intention':cycle.intention.kind,'text':None,
                'raw_body_persisted':retain_shared_life,'exchange_record_id':None,
                'respond_to_memory_ids':[],'reply_response_id':None,
                'external_social_send':False,'cycle_id':cycle.cycle_id,'cycle_record_id':cycle.record_id,
                'intention_id':cycle.intention_id}
        can_defer=(cycle.intention.kind=='SOCIAL_INTERACTION' and cycle.context_fit.mode!='RESPECT_BOUNDARY'
                   and provider_state=='MODEL_PROPOSAL_ACCEPTED_NOT_QUALITY_QUALIFIED')
        def continuation_waiting():
            hook=getattr(self,'dialogue_continuation_pending',None)
            return bool(hook and len(_respond_to)<3 and not r.stop_requested
                        and hook(surface,topic,privacy,retain_shared_life))
        if can_defer and (_defer_render or continuation_waiting()):return deferred_result()
        if not observed_only and cycle.context_fit.mode!='RESPECT_BOUNDARY' and self.router is not None and provider_state=='MODEL_PROPOSAL_ACCEPTED_NOT_QUALITY_QUALIFIED':
            try:
                role_note_ids=None
                if quoted_edit:
                    # A stale hint alone cannot reintroduce a note via the
                    # generic render search. Only C's qualified lookup can.
                    recall_query_terms=()
                    role_note_ids=()
                if saved_note_selection is not None and cycle.context_fit.saved_note_recall:
                    note_ids,lesson_refs,gap=saved_note_selection
                    selected=tuple(mid for mid in note_ids if mid in cycle.context_fit.source_memory_ids)
                    if selected != note_ids:
                        feedback_terms=()  # Sources changed while C was deciding.
                    if cycle.judgment.stance=='ASK':
                        # C retains its competing evidence. SOCIAL must not
                        # choose a winner or reuse a prior answer based on it.
                        selected=role_note_ids=()
                    elif role_candidates or window is not None or unsupported_join or unhinted:
                        # A previous answer can depend on a note older
                        # than the literal window. Admit only C's selection.
                        role_note_ids=selected
                    source_refs=(feedback_ref,) if feedback_ref else lesson_refs
                    saved_note_selection=(selected,source_refs if selected else (),gap)
                session,render_rid,discussion,video_reference=self._model('life.render.'+key,'RENDER',mid,text,topic,privacy,cycle,retain_shared_life=retain_shared_life,recall_query_terms=recall_query_terms,recipient_context=recipient_context,group_message=_group_message,
                    saved_note_selection=saved_note_selection if cycle.context_fit.saved_note_recall else None,
                    project_status_query=project_status_query,qq_shared_summary=_qq_shared_summary,allow_notes=allow_notes,
                    private_observations=_qq_private_observations,discussion=discussion,video_reference=video_reference,
                    role_note_ids=role_note_ids,qq_discussion_ref=_qq_discussion_ref,question_allowed=question_allowed,
                    revision_context=_revision_context,window_turns=window_turns)
                draft=session.take_dialogue_draft(render_rid)
                wording_generated=isinstance(draft,str) and bool(draft.strip())
                render_state='UNVERIFIED_MODEL_WORDING' if wording_generated else 'PROVIDER_EMPTY_DRAFT'
            except CoreError as exc:render_state=exc.code
        # Before committing any reply, including a fallback after an empty or
        # failed render, let an admitted correction keep the input unanswered.
        if can_defer and continuation_waiting():
            return deferred_result()
        if not observed_only and not draft:
            draft={'VENT':'离线模式：我在听；这次不把倾诉变成研究。','HELP':'离线语义受限：可用 /work 选择已批准的源码材料。','SHARE':'离线模式：收到你的分享；没有另开任务。','CHAT':'离线模式：可以闲聊，真实语言模型尚未配置。',
                   'PROJECT_STATUS':'已识别为项目状态询问；当前未生成模型措辞。','RESPECT_BOUNDARY':'这个话题先停在这里。','CORRECTION':'我会先澄清更正的内容，不直接改写历史。'}.get(cycle.context_fit.mode,'离线语义受限：你希望我听你说，还是一起处理具体问题？')
        if not observed_only and self.router is not None and not render_state=='UNVERIFIED_MODEL_WORDING' and cycle.context_fit.mode!='RESPECT_BOUNDARY':
            # A configured provider can be budget-blocked after valid interpretation.
            # Do not falsely report that no model is configured or pretend this is generated speech.
            from .presentation import provider_notice
            draft=provider_notice(render_state if render_state!='NOT_RUN' else provider_state)
        if rest and not observed_only and render_state!='UNVERIFIED_MODEL_WORDING':
            draft='好，先休息吧。想聊时再来。' if rest=='DECLINE_DELIVERY' else '欢迎回来。'
            render_state='LOCAL_DELIVERY_BOUNDARY_ACKNOWLEDGEMENT'
        if cycle.intention_id and reply_target is None:
            current=r.store.one('subject_intentions',cycle.intention_id)
            if current['state']=='PENDING':r.subject.transition_intention(cycle.intention_id,expected_revision=current['revision'],state='DROPPED')
        from .dialogue_contracts import DialogueTurn
        # Both sides are transient by default, and every assistant turn retains
        # all source dependencies so forgetting cannot resurrect old wording.
        supports=RecordService(r.store).support(render_rid) if render_rid else ()
        exchange_id=None
        recall_feedback={}
        # Commit an opted-in exchange before shortening or replacing volatile
        # history. Generated wording is retained speech, never proof of delivery
        # or of the truth of its contents; default dialogue remains transient.
        if not observed_only and retain_shared_life and len(supports)<=64:
            from ..continuity.person_self import retain_exchange
            visible_memory_refs=session.dialogue_memory_refs(render_rid) if wording_generated else ()
            candidate_id=_shared_video[0] if discussion else None
            quiet_reply=direct_qq_reply=False
            if (not candidate_id and discussion and wording_generated and privacy=='PROJECT'
                    and _group_message is None and not support_memory_ids and not _respond_to
                    and cycle.context_fit.mode in {'CHAT','SHARE','HELP'}
                    and not project_status_query and not cycle.context_fit.saved_note_recall
                    and set(discussion).issubset(visible_memory_refs)):
                if video_reference == 'CHOSE_SILENCE':
                    # A later direct answer does not create a sharing candidate.
                    quiet_reply=True
                else:
                    candidate_id=self.shared.discussed_candidate(recipient_context,topic,discussion,
                        qq_shared_summary=_qq_shared_summary)
                    # A direct question may follow a clip with no inbox item.
                    # Bind only the reply, never the prior private decision.
                    direct_qq_reply=bool(not candidate_id and self.config.shared_presence
                        and _qq_shared_summary and _qq_shared_notes and _qq_discussion_ref and _qq_recall_ref
                        and video_reference is None and recipient_context
                        and recipient_context.platform in {'qq.onebot','qq.official'})
            predicted_note=None
            recall_lesson=None
            if (wording_generated and saved_note_selection and not feedback_ref
                    and (feedback_terms or (revised_question and saved_note_selection[1]))
                    and len(saved_note_selection[0])==1 and len(notes)==1
                    and notes[0]['privacy_class']=='PROJECT'):
                # A literal hit can be as misleading as a learned association.
                # retain_exchange also requires C and the renderer to have used it.
                predicted_note=saved_note_selection[0][0]
                if saved_note_selection[1]:
                    recall_lesson,=saved_note_selection[1]
            confirmed_link=None
            if (feedback_terms and wording_generated and feedback_ref
                    and feedback_ref in cycle.context_fit.source_record_ids
                    and cycle.judgment.stance=='WATCH' and len(saved_note_selection[0])==1
                    and saved_note_selection[0][0] in visible_memory_refs):
                confirmed_link=feedback_ref
            exchange_id=retain_exchange(r.store,entity_id=r.config.entity_id,scope=r.config.scopes[0],topic=topic,
                user_memory_id=mid,text=draft,cycle=cycle,source_memory_ids=supports,
                recipient_context=recipient_context,render_memory_refs=visible_memory_refs,
                shared_candidate_id=candidate_id,space_receipt_ref=_space_receipt_ref,quiet_video_reply=quiet_reply,
                direct_qq_video_reply=direct_qq_reply,
                recall_terms=feedback_terms if wording_generated else (),predicted_note_id=predicted_note,
                recall_lesson_id=recall_lesson,confirmed_link=confirmed_link,
                qq_recall_ref=_qq_recall_ref if _qq_shared_notes else None,
                qq_withdrawal_ref=_qq_recall_ref if not _qq_shared_notes else None,
                qq_discussion_ref=_qq_discussion_ref if _qq_shared_summary and (candidate_id or _qq_shared_notes) else None)
            if ((candidate_id or direct_qq_reply or (quiet_reply and _space_receipt_ref))
                    and wording_generated and recipient_context
                    and (recipient_context.platform == 'nana.space'
                         or (_qq_discussion_ref and _qq_recall_ref and _qq_shared_summary and _qq_shared_notes))):
                recall_feedback={'shared_video_reply':'RETAINED_REPLY'}
            elif (feedback_terms or recall_lesson) and wording_generated:
                retained=RecordService(r.store).read(exchange_id)['payload']
                if retained.get('recall_prediction_id'):
                    recall_feedback={'recall_review':'LINK_DIFFERENT_EXISTING_NOTE',
                        'recall_basis':'LEARNED_METHOD' if retained.get('recall_lesson_record_id') else 'SAVED_NOTE'}
                elif retained.get('recall_lesson_record_id'):
                    recall_feedback={'recall_basis':'LEARNED_METHOD'}
                elif confirmed_link:
                    recall_feedback={'recall_basis':'CONFIRMED_LINK'}
                elif retained.get('recall_span'):
                    recall_feedback={'recall_exchange_id':exchange_id}
        if _group_message is not None or (render_state=='UNVERIFIED_MODEL_WORDING' and len(supports)<=64):
            # Keep full unanswered details through this render, then restore the
            # existing bounded history excerpts after committing its candidate.
            self._recent=[turn.model_copy(update={'text':turn.text[:1024],
                'text_truncated':turn.text_truncated or len(turn.text)>1024})
                if turn.speaker=='USER' and turn.message_memory_id in _respond_to else turn for turn in self._recent]
            if _group_message is not None and _group_message.quote_candidate_ref and cycle.context_fit.mode=='CORRECTION':
                _group_message=_group_message.model_copy(update={'is_correction':True})
            user_turn=DialogueTurn(recipient_context=recipient_context,group_message=_group_message,message_memory_id=mid,topic=topic,privacy_class=privacy,speaker='USER',text=text[:1024],text_truncated=len(text)>1024)
            # Group ingress only observes received messages. A candidate
            # returned to Delivery has yet to be independently sent there.
            if _group_message is None:
                assistant_turn=DialogueTurn(recipient_context=recipient_context,message_memory_id=mid,topic=topic,privacy_class=privacy,speaker='ASSISTANT',text=draft[:1024],support_memory_ids=supports,text_truncated=len(draft)>1024)
                self._remember_recent(user_turn,assistant_turn)
            else:
                self._remember_recent(user_turn)
        self._reviewed_chat(key)
        route=None
        if render_rid and render_state=='UNVERIFIED_MODEL_WORDING' and self.session.route_snapshot:
            route=self.session.route_snapshot.model_dump(mode='json')
            route['returned_model_id']=self.session.proposal(render_rid).model_id
        return {'message_id':key,'message_memory_id':mid,'provider_state':provider_state,'render_state':render_state,'route':route,'mode':cycle.context_fit.mode,'judgment':cycle.judgment.stance,'intention':cycle.intention.kind,'text':draft,'raw_body_persisted':retain_shared_life,'exchange_record_id':exchange_id,**recall_feedback,'conversation_decision':cycle.conversation_decision.model_dump(mode='json') if cycle.conversation_decision else None,'external_social_send':False,
            'reply_response_id':cycle.cycle_id if wording_generated else None,
            'respond_to_memory_ids':[] if observed_only else list((*_respond_to,mid)) if wording_generated else [mid],
            'cycle_id':cycle.cycle_id,'cycle_record_id':cycle.record_id,'intention_id':cycle.intention_id}

    def _reviewed_chat(self,key):
        self.control['messages']+=1;self._save_control();self._chat[key]=True
        if len(self._chat)>64:self._chat.pop(next(iter(self._chat)))

    def _omit_corrected_reply(self, question_id):
        self._recent = [turn for turn in self._recent if not (
            turn.speaker == 'ASSISTANT' and turn.message_memory_id == question_id)]

    def forget(self,mid):
        report = MemoryService(self.runtime.store,self.runtime.authority).forget(mid,self.runtime.authority)
        self._recent=[t for t in self._recent if t.message_memory_id!=mid]
        self._qq_question_refs.pop(mid, None)
        result = {'forgotten':mid}
        if report['state'] == 'PENDING_BACKUP_PURGE':
            result['backup_purge'] = report['state']
        return result
    def revoke(self):
        k=self.runtime.work.agency.realization.kernel
        for row in self.runtime.store.all('grants'):
            if not row['revoked']:k.revoke(row['grant_id'],self.runtime.authority)
        return {'local_execution':'REVOKED_NO_REGRANT_ON_RESTART'}
    def close(self):
        if not self.closed:
            self.closed=True;self._recent.clear();self._qq_recent_tags.clear();self._qq_question_refs.clear();self.ingress.close()
            try:
                self.platforms.close()
            finally:
                if self.session:
                    self.session._volatile_inputs.clear();self.session._volatile_dialogue.clear()
                    self.session._volatile_recall.clear()
                    if hasattr(self.session.transport,'_credential'):self.session.transport._credential=None
                self.runtime.stop()
    def __enter__(self):return self
    def __exit__(self,*unused):self.close()
