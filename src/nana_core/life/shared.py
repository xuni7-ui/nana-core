"""Real experiences can offer attention to C; expression never implies sending.

Every candidate is rebuilt from current original Experience/support. Finite,
idempotent opportunities are not lessons, relationship facts or another will.
"""
import json
import re
from collections import Counter
from itertools import chain
from ..contracts import CoreError
from ..storage import canonical,digest
from ..continuity.records import RecordService
from ..continuity.lived_language import video_sharing_preference
from ..continuity.subject.opportunities import ConcernCue,ShareAssessment
from ..continuity.subject.contracts import SubjectInput
from ..continuity.subject.context_fit import depth_boundary
from ..continuity.subject.growth_life import availability
from ..continuity.project_work.service import capture
from ..continuity.open_agency.delivery import DeliveryAdmission,DeliveryPolicy
from ..presence.contracts import RuntimeEvent,Cause,DAY


_VIDEO_REFERENCE = re.compile(r'(?<![A-Za-z0-9])BV[A-Za-z0-9]{10}(?![A-Za-z0-9])')


def _paired_video_clues(rows, hints, *, work_title=None):
    """Index all distinct clues by a single explicit clip ID, in recall order."""
    from ..continuity.open_agency.world import nfkc_casefold
    from .surfaces import single_work_title
    clips = {}
    for mid, summary in rows:
        ids = set(_VIDEO_REFERENCE.findall(summary))
        if len(ids) != 1:
            continue
        vid, = ids
        wording = nfkc_casefold(_VIDEO_REFERENCE.sub(' ', summary))
        for hint in hints:
            if hint in wording:
                clips.setdefault(vid, {}).setdefault(hint, []).append(mid)
        # A title is a separate requirement. A substring of a longer
        # title or an unmarked recap cannot establish the requested work.
        if work_title and single_work_title((summary,)) == work_title:
            clips.setdefault(vid, {}).setdefault(None, []).append(mid)
    required = len(hints) + bool(work_title)
    return {vid: clues for vid, clues in clips.items() if len(clues) == required}


class SharedPresence:
    _INBOX_PAGE_ITEMS = 16

    def __init__(self,app):self.app=app;self.next_at=0
    def _group_binding(self, binding):
        # Older QQ bindings used chat.direct even for a configured group.
        return binding.surface == 'chat.group' or any(
            channel.binding_id == binding.binding_id and channel.target_kind == 'group'
            for channel in self.app.config.qq_channels
        )

    def _private_discussion(self, binding, recipient, qq_shared_summary):
        if binding.platform != recipient.platform or 'PROJECT' not in binding.permitted_privacy:
            return False
        if binding.platform in {'qq.onebot', 'qq.official'} and binding.mode == 'PLATFORM_ADAPTER_NO_SEND':
            # QQIngress verified this sender, channel and summary topic. A
            # sibling group on the same adapter says nothing about this turn.
            return (qq_shared_summary and binding.surface == 'chat.direct'
                    and recipient.conversation_id.startswith('qq.private.'))
        return binding.mode != 'PLATFORM_ADAPTER_NO_SEND' and not self._group_binding(binding)

    def _current_bindings(self):
        states = self.app.surfaces.space_binding_states()
        return tuple(b for b in self.app.config.surface_bindings
                     if states.get(b.binding_id, 'CURRENT') == 'CURRENT')

    def _private_binding(self, scope, entity_id, privacy_class, *, bindings=None):
        if bindings is None:
            bindings = self._current_bindings()
        return next((binding for binding in bindings
                     if binding.enabled and binding.scope == scope and binding.entity_id == entity_id
                     and privacy_class in binding.permitted_privacy and not self._group_binding(binding)), None)

    def _topic_preference(self, scope, entity_id, topic, *, bindings=None, audiences=None, quiet_reading=None):
        """A previous audience cannot invite more sharing on a replacement route."""
        store = self.app.runtime.store

        def current(review):
            recipient = (review.get('review_audience') or {}).get('recipient_context') or {}
            platform = recipient.get('platform')
            binding_id = recipient.get('binding_id')
            qq = platform in {'qq.onebot', 'qq.official'}
            if quiet_reading or qq:
                exchange = RecordService(store).read(review['sample']['review_target'])['payload']
            if quiet_reading:
                # A topic invitation alone cannot reopen an earlier silence.
                # Require feedback on the user's own return to this reading.
                # QQ sees only the direct answer, never the private decision.
                from ..continuity.lived_language import reviewable_video_reply
                if (exchange.get('topic') != topic or exchange.get('shared_candidate_id')
                        or exchange.get('recipient_context') != recipient
                        or not reviewable_video_reply(exchange)):
                    return False
                readings = store.db.execute(
                    "SELECT DISTINCT m.memory_id FROM json_each(?) s JOIN memories m ON m.memory_id=s.value "
                    "JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
                    "WHERE e.source_namespace='recorded.project.material' "
                    "AND e.source_reference LIKE 'open-life:bilibili-model:%' LIMIT 2",
                    (canonical(exchange.get('render_memory_refs', ())),))
                if [row[0] for row in readings] != [quiet_reading]:
                    return False
            if platform == 'nana.space':
                routes = self._current_bindings() if bindings is None else bindings
                return any(b.platform == platform and b.binding_id == binding_id and b.scope == scope
                           and b.entity_id == entity_id and not self._group_binding(b)
                           and 'PROJECT' in b.retention_classes() for b in routes)
            if qq:
                routes = (self._qq_discussion_audiences(scope, entity_id, reply_only=True)
                          if audiences is None else audiences)
                return routes.get(exchange.get('qq_discussion_ref')) == [binding_id, topic]
            return True

        return video_sharing_preference(store, scope, entity_id, topic, welcome_allowed=current)

    def _admission(self, entity_id, scope, privacy):
        return DeliveryAdmission(self.app.runtime.store,DeliveryPolicy(recipients=('synthetic://recipient/'+entity_id,),
            privacy_classes=tuple(p for p in privacy if p in {'PUBLIC','PROJECT'}),quiet_timezone=self.app.config.timezone,
            quiet_start_local_hour=self.app.config.quiet_start_local_hour,quiet_end_local_hour=self.app.config.quiet_end_local_hour),
            scopes=(scope,),privacy_classes=tuple(privacy))

    def inbox(self, *, privacy, scope=None, entity_id=None, _include_reception=True):
        """Current original-C candidates, not notifications or delivered speech."""
        out = []
        candidates = self._current_candidates(privacy, scope, entity_id, _include_reception)
        for visible, item in self._page_entries(candidates):
            if not visible:
                break
            out.append(item)
            if len(out) == self._INBOX_PAGE_ITEMS:
                break
        return {'items':out,'coverage':'ORIGINAL_C_APPROVED_CANDIDATES_ONLY','external_delivery':False}

    def _page_entries(self, candidates):
        # canonical() serializes lists with two brackets and one comma per gap.
        size = 2
        for index, item in enumerate(candidates):
            if index < self._INBOX_PAGE_ITEMS and size <= 8000:
                size += len(canonical(item).encode()) + int(index > 0)
            yield index < self._INBOX_PAGE_ITEMS and size <= 8000, item

    def _current_candidates(self, privacy, scope=None, entity_id=None, _include_reception=True,
                            *, topics=None, window=None, candidate_id=None):
        """Share the bounded source checks without depending on the inbox page size."""
        app=self.app;s=app.runtime.store;records=RecordService(s)
        allowed=set(privacy)&set(app.policy.readable_privacy)&{'PUBLIC','PROJECT'}
        scope=app.runtime.config.scopes[0] if scope is None else scope
        entity_id=app.runtime.config.entity_id if entity_id is None else entity_id
        states = {}
        audiences = bindings = space_replies = None
        for row in s.db.execute("SELECT * FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id LIKE 'shared-candidate:%' ORDER BY created_at_us DESC,rowid DESC LIMIT 64"):
            if row['scope']!=scope or row['scope'] not in app.policy.allowed_scopes or row['privacy_class'] not in allowed or row['lifecycle']!='ACTIVE':continue
            if candidate_id is not None and row['record_id'] != candidate_id:
                continue
            if window and not window[0] <= row['created_at_us'] <= window[1]:
                continue
            try:
                current=records.read(row['record_id']);body=current['payload']
                if topics is not None and body.get('topic') not in topics:
                    continue
                if body.get('kind')!='SHARED_LIFE_CANDIDATE' or not records.current_support(row['record_id']):continue
                raw=s.one('subject_cycles',body['cycle_id'])
                if not raw or app.runtime.subject.result(raw).intention.kind!='SOCIAL_INTERACTION':continue
                event=s.one('subject_events',raw['subject_event_id'])
                if not event or event['entity_id']!=entity_id:continue
                state = body['state']
                topic = body.get('topic')
                if _include_reception:
                    classification = row['privacy_class']
                    if classification not in states:
                        if bindings is None:
                            bindings = self._current_bindings()
                        binding = self._private_binding(scope, entity_id, classification, bindings=bindings)
                        if binding:
                            readable = tuple(p for p in privacy if p in allowed and p in binding.permitted_privacy)
                            admission = self._admission(entity_id, scope, readable)
                            reception = admission._reception(
                                'synthetic://recipient/'+entity_id, scope, classification, s.clock.utc_now_us()
                            )[0]
                        else:
                            readable = ()
                            available, _ = availability(s, entity_id, scope=scope, privacy_classes=tuple(allowed))
                            reception = {'BUSY':'DEFER_BUSY',
                                'UNKNOWN':'SAVE_FOR_LATER_UNKNOWN_AVAILABILITY'}.get(available, 'SAVE_FOR_LATER_NO_SURFACE')
                        states[classification] = reception, readable
                    state, readable = states[classification]
                    if state=='ELIGIBLE' and topic and depth_boundary(s,entity_id,scope,topic,readable)[0]:
                        state = 'DEFER_TOPIC_BOUNDARY'
                item = {'candidate_record_id':row['record_id'],'cycle_id':body['cycle_id'],
                    'topic':topic,'state':state,'delivery':'NONE',
                    'source_record_ids':[raw['record_id']],
                    'source_memory_ids':list(records.support(row['record_id']))}
                if _include_reception and classification == 'PROJECT' and 'PROJECT' in readable and app.config.shared_presence:
                    cue = self._video_cue(item, scope, entity_id)
                    if cue:
                        if audiences is None:
                            audiences = self._qq_discussion_audiences(scope, entity_id, reply_only=True)
                            space_replies = {b.binding_id for b in bindings if b.platform == 'nana.space'
                                             and b.scope == scope and b.entity_id == entity_id
                                             and 'PROJECT' in b.retention_classes() and not self._group_binding(b)}
                        choice, _ = self._topic_preference(scope, entity_id, topic, bindings=bindings, audiences=audiences)
                        item['video_topic_sharing'] = choice
                        if state == 'ELIGIBLE' and choice == 'PAUSE':
                            item['state'] = 'DEFER_VIDEO_TOPIC_PAUSED'
                        item['shared_video_reply'] = ('RETAINED_REPLY' if self._has_retained_reply(
                            row['record_id'], scope, readable, audiences=audiences,
                            space_replies=space_replies) else 'NO_RETAINED_REPLY')
                yield item
            except CoreError:continue

    def _has_retained_reply(self, candidate_id, scope, privacy, *, audiences=None, space_replies=None):
        # A retained exchange selected this item or used its exact video sources.
        # This is neither a delivery receipt nor evidence that they liked it.
        records = RecordService(self.app.runtime.store)
        for rid, classification in self.app.runtime.store.db.execute(
                "SELECT r.record_id,r.privacy_class FROM record_dependencies d "
                "JOIN continuity_records r ON r.record_id=d.record_id "
                "WHERE d.parent_kind='RECORD' AND d.parent_id=? AND d.relation_kind='SUPPORT' "
                "AND r.record_kind='RELATIONSHIP_EVENT' AND r.scope=? AND r.lifecycle='ACTIVE'",
                (candidate_id, scope)):
            if classification not in privacy:
                continue
            body = records.read(rid)['payload']
            if (body.get('person_kind') == 'CONVERSATION_EXCHANGE'
                    and body.get('shared_candidate_id') == candidate_id and records.current_support(rid)):
                # A past exchange still suppresses duplicate notifications.
                # Only a current audience can mark the clip answered for C.
                recipient = body.get('recipient_context') or {}
                if (space_replies is not None and recipient.get('platform') == 'nana.space'
                        and recipient.get('binding_id') not in space_replies):
                    continue
                if audiences is not None and recipient.get('platform') in {'qq.onebot', 'qq.official'}:
                    if audiences.get(body.get('qq_discussion_ref')) != [recipient.get('binding_id'), body.get('topic')]:
                        continue
                return True
        return False

    def notification_inbox(self, *, privacy, scope=None, entity_id=None):
        """Read-only, body-free subscription hints, not delivered Nana speech.

        The paired device explicitly subscribes. Original C must have chosen
        sharing; current busy/quiet/refusal/source state can suppress the hint.
        This projection does not execute a social intention or mint a Grant.
        """
        app=self.app;r=app.runtime;s=r.store
        scope=r.config.scopes[0] if scope is None else scope
        entity_id=r.config.entity_id if entity_id is None else entity_id
        admission=self._admission(entity_id,scope,privacy)
        _,recipient=admission._recipient('synthetic://recipient/'+entity_id,scope)
        now=r.clock.utc_now_us()
        if admission._recipient_resting(entity_id,scope):
            return {'items':[],'state':'SILENT_RECIPIENT_REST','private_body_in_notification':False}
        if (r.work.paused or admission._quiet() or not recipient or recipient.availability!='AVAILABLE'
                or not recipient.observed_at_us<=now<recipient.expires_at_us):
            return {'items':[],'state':'SILENT_UNAVAILABLE_BUSY_OR_QUIET','private_body_in_notification':False}
        items=[]
        waiting = {}
        candidates = self._current_candidates(privacy, scope, entity_id)
        for visible, candidate in self._page_entries(candidates):
            # Off-page clips may hold back a newer notification, never
            # create one. Keep checking only topics still on this page.
            if not visible:
                if not any(waiting.values()):
                    break
                if not waiting.get(candidate['topic']):
                    continue
            row=s.one('continuity_records',candidate['candidate_record_id'])
            if row['privacy_class'] not in recipient.permitted_privacy or now-row['created_at_us']>7*DAY:continue
            if candidate['topic'] and depth_boundary(s,entity_id,scope,candidate['topic'],privacy)[0]:continue
            cycle=r.subject.result(s.one('subject_cycles',candidate['cycle_id']))
            if not cycle.evaluation or cycle.evaluation.normative!='ENDORSED':continue
            if self._has_retained_reply(candidate['candidate_record_id'], scope, privacy):
                continue
            video_topic = None
            if row['privacy_class'] == 'PROJECT' and self._video_cue(candidate, scope, entity_id):
                video_topic = candidate['topic']
                if not app.config.shared_presence or video_sharing_preference(s, scope, entity_id, video_topic)[0] == 'PAUSE':
                    continue
                # Newest first. Keep the oldest still eligible hint stable
                # while another clip on the same topic waits in the inbox.
                waiting[video_topic] = candidate['candidate_record_id'] if visible else None
            if visible:
                items.append((video_topic, candidate['candidate_record_id']))
        items = [{'event_id':rid, 'page':'home', 'kind':'SHARED_CANDIDATE_AVAILABLE'}
                 for topic, rid in items if topic is None or waiting[topic] == rid][:8]
        return {'items':items,'state':'SUBSCRIPTION_HINTS_NOT_SOCIAL_DELIVERY','private_body_in_notification':False}
    def candidates(self):
        app=self.app;s=app.runtime.store;records=RecordService(s);out=[]
        for row in s.db.execute('SELECT * FROM experiences ORDER BY created_at_us DESC,rowid DESC LIMIT 32'):
            head=s.one('continuity_records',row['record_id'])
            if not head or head['scope'] not in app.policy.allowed_scopes or head['privacy_class'] not in app.policy.readable_privacy or head['lifecycle']!='ACTIVE' or not records.current_support(row['record_id']):continue
            try:
                m=records.memory.read(row['result_memory_id']);records.memory.read(row['verification_memory_id'])
                value=json.loads(m['text'])
            except (CoreError,ValueError):continue
            if m['source_provenance']['source_kind']!='SYSTEM_VERIFICATION' or value.get('origin') not in {'REAL_OS_CONTROLLED_INDEPENDENT_VERIFICATION','LOCAL_PROJECT_ACTION'}:continue
            topic='experience.'+digest(row['experience_id'])[:24]
            if depth_boundary(s,app.runtime.config.entity_id,head['scope'],topic,app.policy.readable_privacy)[0]:continue
            out.append({'experience_id':row['experience_id'],'record_id':row['record_id'],
                'scope':head['scope'],'privacy_class':head['privacy_class'],'outcome':row['outcome'],
                'task_class':row['task_class'],'topic':topic,
                'source_memory_ids':(row['result_memory_id'],row['verification_memory_id']),
                'status':'VERIFIED_EXPERIENCE_NOT_DELIVERED'})
            if len(out)>=16:break
        return out
    def reconcile(self):
        """Complete internal candidate formation, never claim a delivered message.

        A social intention must not occupy a global cognitive-load slot forever
        merely because a dev surface has no sending authorization. Its original
        desire/judgment persists, and the separate sourced candidate can be saved.
        """
        app=self.app;r=app.runtime;s=r.store;records=RecordService(s)
        for row in s.db.execute("SELECT c.*,i.intention_id FROM subject_cycles c JOIN subject_events e ON c.subject_event_id=e.subject_event_id JOIN subject_intentions i ON i.subject_event_id=e.subject_event_id WHERE e.source_key LIKE 'development.shared.%' AND i.kind='SOCIAL_INTERACTION' AND i.state='PENDING' ORDER BY c.rowid LIMIT 16"):
            head=s.one('continuity_records',row['record_id'])
            if not head or head['scope'] not in r.config.scopes or head['privacy_class'] not in r.config.privacy_classes or not records.current_support(row['record_id']):continue
            cycle=r.subject.result(row);key='shared-candidate:'+cycle.cycle_id
            old=s.db.execute("SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=?",(key,)).fetchone()
            if not old:
                binding = self._private_binding(head['scope'], r.config.entity_id, head['privacy_class'])
                if binding:
                    self.review(cycle.cycle_id, binding.binding_id)
                topic=cycle.context_fit.topic_key if cycle.context_fit else None
                body={'kind':'SHARED_LIFE_CANDIDATE','cycle_id':cycle.cycle_id,'intention_id':row['intention_id'],'state':'SAVE_FOR_LATER_NO_SURFACE','topic':topic,'delivery':'NONE','internal_candidate_complete':True,'external_action':False,'authority_granted':False}
                with s.transaction('life.share_candidate_formed',{'cycle_id':cycle.cycle_id,'delivery':'NONE'}) as tx:
                    rid=records.create(tx,kind='RUNTIME_WORK',scope=head['scope'],payload=body,records=(cycle.record_id,),target_id=key)
            else:rid=old[0]
            intention=s.one('subject_intentions',row['intention_id'])
            if intention['state']=='PENDING':r.subject.transition_intention(row['intention_id'],expected_revision=intention['revision'],state='COMPLETED')
            return {'shared_candidate_record_id':rid,'not_delivered':True,'original_judgment_preserved':True}
        return None

    @staticmethod
    def video_interest(idea):
        return (idea["motivation_source"] == "SOCIAL_CONNECTION" and not idea["objective"]
                and not idea["skill_task"] and "SOCIALIZE" in idea["possible_behaviors"]
                and idea["expected_value"] != "LOW")

    def _qq_discussion_audiences(self, scope, entity, topics=None, *, reply_only=False):
        """Only current private bindings can contribute discussion history."""
        from .config import load_config

        if not self.app.config.qq_channels:
            return {}
        try:
            current = load_config(self.app.home)
        except CoreError:
            return {}
        if current != self.app.config:
            return {}
        bindings = {b.binding_id: b for b in current.surface_bindings
                    if b.enabled and b.scope == scope and b.entity_id == entity}
        private = {}
        for channel in current.qq_channels:
            binding = bindings.get(channel.binding_id)
            if not binding or not channel.enabled or (topics is not None and channel.shared_summary_topic not in topics):
                continue
            ref = channel.discussion_audience(current, binding, reply_only=reply_only)
            if ref:
                private[ref] = [binding.binding_id, channel.shared_summary_topic]
        return private

    def study_discussions(self, topics, now):
        # A return initiated by the same person can prioritize a learning
        # gap without advertising willingness to share or changing delivery.
        return self.revisited_video_discussions(topics, now, include_direct=True)

    def revisited_video_discussions(self, topics, now, *, include_direct=False):
        """Break attention ties using current returns to one private discussion."""
        r = self.app.runtime
        scope, entity = r.config.scopes[0], r.config.entity_id
        if (not topics or not self.app.config.shared_presence or 'PROJECT' not in r.config.privacy_classes
                or 'PROJECT' not in self.app.policy.readable_privacy):
            return set()
        # Each eligible local surface has its own audience. Registration
        # order (typically CLI before Space) cannot choose whose return counts.
        bindings = {b.binding_id: b.platform for b in self._current_bindings()
                    if b.enabled and b.scope == scope and b.entity_id == entity
                    and b.mode != 'PLATFORM_ADAPTER_NO_SEND' and b.surface == 'chat.direct'
                    and 'PROJECT' in b.retention_classes() and not self._group_binding(b)}
        private = self._qq_discussion_audiences(scope, entity, topics)
        for binding_id, _ in private.values():
            bindings[binding_id] = self.app.surfaces._binding(binding_id).platform
        if not bindings:
            return set()
        # Select only linked reply metadata, before applying the local window.
        # No transcript, candidate wording or personal exchange enters ranking.
        records = RecordService(r.store)
        # Keep the 16 support checks for up to eight distinct conversations.
        # A burst of questions on one clip cannot displace an earlier visit.
        pairs = r.store.db.execute("""
            WITH replies AS (
            SELECT h.record_id AS rid,h.target_id AS topic,h.created_at_us AS at,h.rowid AS ordinal,
                   b.key AS binding,b.value AS platform,
                   json_extract(CAST(a.payload AS TEXT),'$.shared_candidate_id') AS candidate,
                   CASE WHEN ? AND (
                       json_type(CAST(a.payload AS TEXT),'$.shared_candidate_id')='text' OR
                       json_extract(CAST(a.payload AS TEXT),'$.quiet_video_reply')=1 OR
                       json_extract(CAST(a.payload AS TEXT),'$.direct_qq_video_reply')=1)
                       THEN json_extract(CAST(a.payload AS TEXT),'$.render_memory_refs') END AS sources,
                   json_extract(CAST(a.payload AS TEXT),'$.recipient_context.conversation_id') AS thread,
                   json_extract(CAST(a.payload AS TEXT),'$.qq_discussion_ref') AS audience_ref
              FROM continuity_records h JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
              JOIN json_each(?) b ON b.key=json_extract(CAST(a.payload AS TEXT),'$.recipient_context.binding_id')
                                AND b.value=json_extract(CAST(a.payload AS TEXT),'$.recipient_context.platform')
             WHERE h.scope=? AND h.privacy_class='PROJECT' AND h.lifecycle='ACTIVE'
               AND h.record_kind='RELATIONSHIP_EVENT' AND h.created_at_us BETWEEN ? AND ?
               AND h.target_id IN (SELECT value FROM json_each(?))
               AND json_extract(CAST(a.payload AS TEXT),'$.person_kind')='CONVERSATION_EXCHANGE'
               AND json_extract(CAST(a.payload AS TEXT),'$.entity_id')=?
               AND (candidate IS NOT NULL OR sources IS NOT NULL)
               AND (b.value NOT IN ('qq.onebot','qq.official') OR EXISTS (
                   SELECT 1 FROM json_each(?) p WHERE p.key=audience_ref
                     AND json_extract(p.value,'$[0]')=b.key AND json_extract(p.value,'$[1]')=h.target_id))
            ), direct AS (
                SELECT r.rid,m.memory_id,e.source_namespace AS kind
                  FROM replies r JOIN json_each(r.sources) src
                  JOIN memories m ON m.memory_id=src.value
                  JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                  JOIN record_dependencies d ON d.record_id=r.rid AND d.parent_id=m.memory_id
                 WHERE d.parent_kind='MEMORY' AND d.relation_kind='SUPPORT'
                   AND m.scope=? AND m.entity_id=? AND m.lifecycle='ACTIVE' AND e.state='AVAILABLE'
                   AND ((e.source_namespace='recorded.project.material'
                         AND e.source_reference LIKE 'open-life:bilibili-model:%')
                     OR (e.source_namespace='recorded.project.surface-summary' AND m.privacy_class='PROJECT'))
            ), readings AS (
                SELECT rid,min(memory_id) AS reading FROM direct
                 WHERE kind='recorded.project.material'
                 GROUP BY rid HAVING count(DISTINCT memory_id)=1
            ), eligible AS (
                SELECT r.*,r.candidate AS clip,NULL AS reading,NULL AS summary
                  FROM replies r JOIN record_dependencies d ON d.record_id=r.rid AND d.parent_id=r.candidate
                 WHERE d.parent_kind='RECORD' AND d.relation_kind='SUPPORT'
                UNION ALL
                -- Only the study path sees reading-backed visits. A reply
                -- to an offer can pair with a later direct question here,
                -- without making that question a reply to a share.
                SELECT r.*,NULL,v.reading,s.memory_id
                  FROM replies r JOIN readings v ON v.rid=r.rid JOIN direct s ON s.rid=r.rid
                 WHERE s.kind='recorded.project.surface-summary'
                   AND (r.candidate IS NULL OR EXISTS (
                       SELECT 1 FROM record_dependencies d WHERE d.record_id=r.rid
                         AND d.parent_id=r.candidate AND d.parent_kind='RECORD' AND d.relation_kind='SUPPORT'))
            ), visits AS (
                SELECT *,first_value(rid) OVER recent AS last_id,
                       first_value(clip) OVER recent AS last_clip,
                       first_value(reading) OVER recent AS last_reading,
                       first_value(at) OVER recent AS last_at
                  FROM eligible WHERE thread IS NOT NULL AND thread!=''
                WINDOW recent AS (PARTITION BY topic,binding,platform,thread,audience_ref,reading IS NULL
                                  ORDER BY at DESC,ordinal DESC)
            )
            SELECT last_id,rid,topic,binding,platform,thread,audience_ref,max(ordinal)
              FROM visits WHERE clip!=last_clip OR (
                -- Two user-led discussions can be independent on the same
                -- day. Require different readings and disjoint approved
                -- summaries. This branch exists only for study.
                reading!=last_reading AND NOT EXISTS (
                    SELECT 1 FROM direct a JOIN direct b ON a.memory_id=b.memory_id
                     WHERE a.rid=visits.rid AND b.rid=visits.last_id
                       AND a.kind='recorded.project.surface-summary')
              ) OR (last_at-at>=? AND (
                -- For a later visit to the same reading require a common
                -- summary as before.
                clip IS NOT NULL OR reading!=last_reading OR EXISTS (
                    SELECT 1 FROM direct WHERE rid=visits.last_id AND memory_id=visits.summary)))
             GROUP BY last_id ORDER BY last_at DESC,max(ordinal) DESC LIMIT 8""",
            (include_direct, canonical(bindings), scope, now-3*DAY, now,
             canonical(sorted(topics)), entity, canonical(private), scope, entity, DAY))
        # SQLite's single max selects the matching prior row (unique rowid).
        # Both replies must still be supported. Neither implies willingness.
        return {(topic, binding_id, platform, thread, ref)
                for last, previous, topic, binding_id, platform, thread, ref, _ in pairs
                if records.current_support(last, read_payload=False)
                and records.current_support(previous, read_payload=False)}

    def _video_topics(self, now):
        """A current wish to discuss interpreted material, not a viewing or delivery claim."""
        from .surfaces import recent_summaries
        from ..continuity.world_loop.concern_source import binding

        app = self.app
        r = app.runtime
        if not app.config.shared_presence or r.work.world or "PROJECT" not in app.policy.readable_privacy:
            return  # WorldLoop, when present, already owns concern admission.
        records = RecordService(r.store)
        # Within the original 16 interests, prioritize current shared
        # experiences. Unshared readings can still reach C for quiet review.
        reviewed = None
        joint, other = [], []
        rows = r.store.db.execute(
            "SELECT c.* FROM open_concerns c JOIN continuity_records h ON h.record_id=c.record_id "
            "WHERE c.state='INTEREST' AND c.next_review_us<=? AND c.updated_at_us>=? "
            "AND h.scope=? AND h.lifecycle='ACTIVE' AND h.privacy_class IN ('PUBLIC','PROJECT') "
            "ORDER BY c.updated_at_us DESC LIMIT 16", (now, now-3*DAY, r.config.scopes[0]))
        for row in rows:
            try:
                head = records.read(row["record_id"])
                idea = head["payload"]
                if head["privacy_class"] not in app.policy.readable_privacy or not self.video_interest(idea):
                    continue
                derived = r.store.db.execute(
                    "SELECT m.memory_id FROM memories m JOIN continuity_evidence e ON m.source_evidence_id=e.evidence_id "
                    "WHERE e.source_namespace='recorded.project.material' AND e.source_reference=? "
                    "AND m.lifecycle='ACTIVE' AND m.assessment IN ('CURRENT','UNASSESSED')",
                    ("open-life:bilibili-model:" + idea["proposal_record_id"],)).fetchone()
                if not derived:
                    continue
                readings = r.store.db.execute(
                    "SELECT m.memory_id FROM memory_dependencies d JOIN memories m ON m.memory_id=d.parent_id "
                    "JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
                    "WHERE d.memory_id=? AND d.parent_kind='MEMORY' "
                    "AND d.parent_id IN (SELECT value FROM json_each(?)) "
                    "AND e.source_namespace IN ('recorded.project.bilibili','recorded.bilibili.public')",
                    (derived[0], canonical(idea["source_memory_ids"]))).fetchall()
                if len(readings) != 1:
                    continue
                video = json.loads(records.memory.read(readings[0][0])["text"])
                data = video["data"]
                bvid = data.get("bvid", "")
                if (video["kind"] != "VIDEO_READING" or type(bvid) is not str or not re.fullmatch(r"BV[A-Za-z0-9]{10}", bvid)
                        or not (data.get("subtitle_segments") or data.get("visual_frames"))):
                    continue
                topic = idea["topic"]
                occurrence = "video." + digest([bvid, topic])
                # At most one reconsideration, after a discussion begins,
                # a pause is lifted or the user welcomes a quiet reading.
                previous = r.store.db.execute(
                    "SELECT m.rowid,m.memory_id,e.observed_time_us FROM continuity_evidence e "
                    "LEFT JOIN memories m ON m.source_evidence_id=e.evidence_id "
                    "WHERE e.source_namespace='recorded.project.material' AND e.source_reference=?",
                    ('shared-experience:' + occurrence,)).fetchone()
                resume = False
                quiet_reading = None
                if previous:
                    if not previous[0] or self._considered(occurrence + '.joint'):
                        continue
                    prior = json.loads(records.memory.read(previous[1])['text'])
                    assessment = prior['share_assessment']
                    if assessment['relational_relevance'] != 'LOW':
                        if assessment['user_preference'] == 'UNKNOWN':
                            quiet_reading = derived[0]
                        elif assessment['user_preference'] != 'DECLINED':
                            continue
                        resume = True
                if not records.current_support(row["record_id"]):
                    continue
                # A direct interpretation may already have admitted this concern.
                key = binding(r.store, row)[0]
                if r.store.db.execute("SELECT 1 FROM subject_events WHERE source_key=?", (key,)).fetchone():
                    continue
                if depth_boundary(r.store, r.config.entity_id, head["scope"], topic, app.policy.readable_privacy)[0]:
                    continue
                if reviewed is None:
                    reviewed = bool(r.store.db.execute(
                        "SELECT 1 FROM continuity_records WHERE record_kind='ASSERTION' AND scope=? "
                        "AND target_id GLOB 'video-sharing.*' AND lifecycle='ACTIVE' LIMIT 1",
                        (r.config.scopes[0],)).fetchone())
                choice, review = (self._topic_preference(head["scope"], r.config.entity_id, topic,
                                                        quiet_reading=quiet_reading)
                                  if reviewed else ("DEFAULT", None))
                if resume and (choice != 'WELCOME' or not r.store.db.execute(
                        "SELECT 1 FROM memories WHERE memory_id=? AND rowid>?", (review, previous[0])).fetchone()):
                    continue
                # The same video in a consented discussion supplies relevance only.
                # A title, a different topic or the existence of a phone binding cannot.
                summaries = recent_summaries(app, topic, "PROJECT", literal_focus=bvid,
                                             after_ordinal=previous[0] if previous and not resume else 0)
                discussion = next((mid for mid, summary in summaries if bvid in _VIDEO_REFERENCE.findall(summary)), None)
                if previous:
                    if not discussion:
                        continue
                    prior_key = 'development.shared.' + str(previous[2] // DAY) + '.' + digest(occurrence)
                    prior_cycle = r.store.db.execute(
                        "SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id "
                        "WHERE e.source_key=?", (prior_key,)).fetchone()
                    if not prior_cycle or r.subject.result(prior_cycle).intention.behavior != 'STAY_SILENT':
                        continue
                    if quiet_reading and not records.current_support(prior_cycle['record_id']):
                        continue
                    occurrence += '.joint'
                # A welcome can prioritize an independently shared clip. It
                # cannot supply missing joint experience or authorize sending.
                preferred = choice == "WELCOME" and discussion is not None
                declined = choice == "PAUSE"
                sources = (derived[0], discussion, review if preferred or declined else None)
                candidate = {"video_occurrence": occurrence, "topic": topic, "scope": head["scope"],
                             "privacy_class": "PROJECT", "source_memory_ids": tuple(mid for mid in sources if mid),
                             "user_preference": "DECLINED" if declined else "ALLOW" if preferred else "UNKNOWN",
                             "relational_relevance": "RELEVANT" if discussion else "LOW"}
                if discussion and not declined:
                    joint.append(candidate)
                else:
                    other.append(candidate)
            except (CoreError, ValueError):
                continue
        # A return changes only which already eligible topic reaches C first.
        # It grants no preference, delivery or access to the previous dialogue.
        topics = {c['topic'] for c in joint}
        if topics:
            # One stable hint and one follow-up per topic. Defer
            # further clips without consuming their occurrence. A missing
            # reply says nothing about delivery, rejection or preference.
            waiting = Counter()
            for item in self._current_candidates(('PROJECT',), topics=topics, window=(now - 7 * DAY, now)):
                if item.get('shared_video_reply') == 'NO_RETAINED_REPLY':
                    waiting[item['topic']] += 1
                    if all(waiting[topic] >= 2 for topic in topics):
                        break
            joint = [c for c in joint if waiting[c['topic']] < 2]
            if len(joint) > 1:
                revisited = {key[0] for key in self.revisited_video_discussions(topics, now)}
                # A welcome breaks ties but cannot stand in for a reply
                # to the previous clip or crowd out other shared interests.
                joint.sort(key=lambda c: (waiting[c['topic']], c['user_preference'] != 'ALLOW',
                                          c['topic'] not in revisited))
        yield from joint
        yield from other

    def aliased_discussion(self, linked, title, terms, topic, privacy, recipient, *,
                           qq_shared_summary, corrected_label, question_text, pending_clues):
        """Resolve only an approved name pointing to an explicit clip summary."""
        from .surfaces import recent_summaries, single_work_title
        from ..continuity.open_agency.world import nfkc_casefold
        from .memory_notes import standalone_work_title
        if pending_clues and (not any(standalone_work_title(t.strip()) for t in pending_clues)
                              or any('bv' in nfkc_casefold(t) for t in pending_clues)):
            return (), None
        (alias_id, _), (_, summary) = linked
        target = single_work_title((summary,))
        if not target or len(set(_VIDEO_REFERENCE.findall(summary))) != 1:
            return (), None
        clues = tuple(target if nfkc_casefold(t.strip()) == title else t for t in terms) or (target,)
        # Re-select by canonical title before adjudicating namesakes. Looking
        # only at the highest ranked mention could hide a competing clip.
        rows = recent_summaries(self.app, topic, privacy, work_title=target,
                                related_terms=clues, corrected_label=corrected_label)
        sources, reference = self.related_discussion(
            rows, clues, topic, privacy, recipient, qq_shared_summary=qq_shared_summary,
            work_title=target, corrected_label=corrected_label, question_text=question_text,
            pending_clues=pending_clues, supplied_title=title)
        if sources and not any(mid in sources and single_work_title((text,)) == target for mid, text in rows):
            return (), 'MULTIPLE_MATCHES_CLARIFY'
        return ((*sources, alias_id) if sources else ()), reference

    def related_discussion(self, summaries, terms, topic, privacy, recipient, *, qq_shared_summary=False,
                           pending_clues=(), work_title=None, corrected_label=None, question_text='', supplied_title=None):
        """Interpretation may locate a source, never manufacture a video reference."""
        if not self.app.config.shared_presence or not terms or not recipient:
            return (), None
        from ..continuity.open_agency.world import nfkc_casefold
        hints = tuple(nfkc_casefold(term.strip()) for term in terms)
        if any(len(term) < 2 or 'bv' in term for term in hints):
            return (), None
        binding = self.app.surfaces._binding(recipient.binding_id)
        if not self._private_discussion(binding, recipient, qq_shared_summary):
            return (), None

        def matching(rows):
            matches = []
            for mid, summary in rows:
                folded = nfkc_casefold(summary)
                if all(term in folded for term in hints):
                    matches.append((mid, summary))
            return matches

        from .surfaces import SUMMARY_WINDOW, recent_summaries

        # Keep a standalone title as an exact requirement, separate
        # from other unanswered clues in this same request.
        extra = tuple(nfkc_casefold(s.strip()) for s in pending_clues
                      if not (work_title and s.strip().startswith('《') and s.strip().endswith('》')
                              and nfkc_casefold(s.strip()[1:-1].strip()) == (supplied_title or work_title)))

        title_supplied = len(extra) < len(pending_clues)
        if (work_title and privacy == 'PROJECT' and question_text.rstrip().endswith(('？', '?'))
                and question_text.count('《') <= 1 and any(_VIDEO_REFERENCE.search(s) for _, s in summaries)):
            # A clue explicitly quoted outside the work title is a constraint
            # even after one of two namesakes loses its title evidence.
            question = re.sub(r'《[^《》]+》', '《》', question_text)
            quoted = re.findall(r'“([^“”]+)”|「([^「」]+)」|"([^"]+)"', question)
            if quoted:
                extra += tuple(nfkc_casefold(''.join(group).strip()) for group in quoted)
                title_supplied = True

        def expand(limit, terms):
            return recent_summaries(self.app, topic, privacy, limit, related_terms=terms,
                                    work_title=work_title, corrected_label=corrected_label)

        def clarify():
            if privacy == 'PROJECT' and extra:
                combined = tuple(dict.fromkeys((*hints, *extra)))
                if (len(hints) < len(combined) <= 8
                        and all(2 <= len(s) <= 32 and s.isalnum() and 'bv' not in s for s in extra)
                        and not any(a in b for a in combined for b in combined if a != b)):
                    rows = expand(33, combined)
                    if len(rows) <= 32 or not any(h in nfkc_casefold(rows[-1][1]) for h in combined):
                        sources, reference = self.related_discussion(rows, combined, topic, privacy, recipient,
                                                                     qq_shared_summary=qq_shared_summary, work_title=work_title,
                                                                     corrected_label=corrected_label)
                        if sources:
                            return sources, reference
            return (), 'MULTIPLE_MATCHES_CLARIFY'

        # If one title link is withdrawn, its surviving namesake must
        # not win by default when the speaker supplied a separate clue.
        if (privacy == 'PROJECT' and work_title and title_supplied
                and any(s not in hints for s in extra)):
            return clarify()

        matches = matching(summaries)
        if len(matches) == SUMMARY_WINDOW and any(_VIDEO_REFERENCE.search(s) for _, s in matches):
            # A full window of mentions can hide both the original joint
            # discussion and a competing clip. Keep this wider check local.
            limit = 32
            matches = matching(expand(limit + 1, terms))
            if len(matches) > limit:
                return (), 'MULTIPLE_MATCHES_CLARIFY'
        clues = None
        distinct = not any(a in b for i, a in enumerate(hints) for j, b in enumerate(hints) if i != j)
        if (privacy == 'PROJECT' and len(hints) <= 8 and (work_title or (len(hints) >= 2 and distinct))
                and any(_VIDEO_REFERENCE.search(s) for _, s in summaries)):
            rows = summaries
            if len(rows) == SUMMARY_WINDOW:
                rows = expand(33, terms)
            pairs = _paired_video_clues(rows, hints, work_title=work_title)
            # A topic can contain many unrelated recaps. The wider
            # query orders every hit ahead of all unrelated summaries.
            overflow = len(rows) > 32 and (bool(work_title) or any(h in nfkc_casefold(rows[-1][1]) for h in hints))
            if work_title and not pairs and any(_VIDEO_REFERENCE.search(s) for _, s in matches):
                return clarify()
            if pairs and overflow:
                return (), 'MULTIPLE_MATCHES_CLARIFY'
            if len(pairs) > 1:
                return clarify()
            if pairs and (work_title or not matches):
                (video, clues), = pairs.items()
                if work_title:
                    # Preserve a complete, single-summary match if present.
                    matches = [(mid, text) for mid, text in matches if mid in clues[None]]
                    if matches:
                        clues = None
        if not clues:
            videos = {vid for _, summary in matches for vid in _VIDEO_REFERENCE.findall(summary)}
            if len(videos) != 1 or any(not _VIDEO_REFERENCE.search(summary) for _, summary in matches):
                return clarify() if len(videos) > 1 else ((), None)
            video, = videos
        sources, reference = self.discussion_context(video, topic, privacy, recipient,
                                                    qq_shared_summary=qq_shared_summary)
        if not sources:
            return (), None
        if work_title:
            from .surfaces import single_work_title
            original = RecordService(self.app.runtime.store).memory.read(sources[1])
            summary = json.loads(original['text'])['summary']
            if ('《' in summary or '》' in summary) and single_work_title((summary,)) != work_title:
                return (), 'MULTIPLE_MATCHES_CLARIFY'
        if clues:
            # The discussion must supply at least one clue. Prefer a single
            # later summary that corroborates all remaining clues.
            missing = [mids for mids in clues.values() if sources[1] not in mids]
            if not missing or len(missing) == len(clues):
                return (), None
            mention = next((mid for mid in missing[0] if all(mid in ids for ids in missing[1:])), None)
            if not mention:
                extra = self._linked_video_summaries(sources[1], missing)
                return ((*sources, *extra), reference) if extra else ((), None)
        elif any(mid in sources for mid, _ in matches):
            return sources, reference
        else:
            mention = matches[0][0]
        # A later approved name can identify the same clip, but cannot
        # replace the original discussion or revive a superseded summary.
        # Pin all three sources so withdrawing the name also retires this reply.
        if self.app.runtime.store.db.execute(
                "SELECT 1 FROM memories n JOIN memories p ON p.memory_id=? "
                "JOIN continuity_evidence e ON e.evidence_id=n.source_evidence_id "
                "WHERE n.memory_id=? AND n.rowid>p.rowid AND n.privacy_class='PROJECT' "
                "AND e.source_namespace='recorded.project.surface-summary'",
                (sources[1], mention)).fetchone():
            return (*sources, mention), reference
        return (), None

    def _linked_video_summaries(self, original, missing):
        """Two later names need the original summary's owner, binding and thread."""
        # recent_summaries already checked access, current support and topic.
        # _paired_video_clues requires one identical explicit clip ID per row.
        candidates = sorted(set().union(*missing))
        keys = dict(self.app.runtime.store.db.execute(
            "SELECT n.memory_id,n.predicate_key FROM memories n JOIN memories p ON p.memory_id=? "
            "WHERE n.memory_id IN (SELECT value FROM json_each(?)) AND n.rowid>=p.rowid "
            "AND n.privacy_class='PROJECT' AND n.lifecycle='ACTIVE' AND n.assessment='CURRENT'",
            (original, canonical([original, *candidates]))))
        prefix = (keys.get(original) or '').rpartition('.')[0]
        if not re.fullmatch(r'surface-summary\.[a-f0-9]{32}', prefix):
            return ()
        linked = {mid for mid in candidates if (keys.get(mid) or '').startswith(prefix + '.')}
        evidence = []
        for ids in missing:
            matches = linked.intersection(ids)
            if len(matches) != 1:
                return ()
            evidence.append(matches.pop())
        return tuple(dict.fromkeys(evidence)) if len(set(evidence)) == 2 else ()

    def discussion_context(self, text, topic, privacy, recipient, *, qq_shared_summary=False):
        """Answer a new private question from the shared experience, without reviving a prompt."""
        if not self.app.config.shared_presence or 'BV' not in text or not recipient or privacy not in {'PROJECT','PERSONAL'}:
            return (), None
        videos = set(_VIDEO_REFERENCE.findall(text))
        if len(videos) != 1:
            return (), None
        binding = self.app.surfaces._binding(recipient.binding_id)
        if not self._private_discussion(binding, recipient, qq_shared_summary):
            return (), None
        r = self.app.runtime
        allowed = tuple(p for p in ('PUBLIC','PROJECT') if p in binding.permitted_privacy
                        and p in self.app.policy.readable_privacy)
        if depth_boundary(r.store, binding.entity_id, binding.scope, topic, allowed)[0]:
            return (), None
        bvid = videos.pop()
        occurrence = 'video.' + digest([bvid, topic])
        ref = 'shared-experience:' + occurrence
        cue = r.store.db.execute(
            "SELECT m.memory_id,e.source_reference,e.observed_time_us,m.assessment FROM continuity_evidence e "
            "JOIN memories m ON e.evidence_id=m.source_evidence_id "
            "WHERE e.source_namespace='recorded.project.material' AND e.source_reference IN (?,?) "
            "AND e.state='AVAILABLE' AND m.lifecycle='ACTIVE' AND m.assessment IN ('CURRENT','UNASSESSED','WITHDRAWN') "
            "AND m.scope=? AND m.entity_id=? AND m.privacy_class='PROJECT' ORDER BY m.rowid DESC LIMIT 1",
            (ref, ref + '.joint', binding.scope, binding.entity_id)).fetchone()
        if not cue:
            return (), None
        # Choosing quiet affects spontaneous delivery, not the existence of
        # the discussion. Bind to the exact C input, independent of inbox size.
        key = 'development.shared.' + str(cue[2] // DAY) + '.' + digest(cue[1].removeprefix('shared-experience:'))
        cycle = r.store.db.execute(
            "SELECT c.* FROM subject_cycles c JOIN subject_events e ON e.subject_event_id=c.subject_event_id "
            "JOIN continuity_records h ON h.record_id=c.record_id WHERE e.source_key=? AND e.entity_id=? "
            "AND h.scope=? AND h.privacy_class IN (SELECT value FROM json_each(?)) AND h.lifecycle='ACTIVE'",
            (key, binding.entity_id, binding.scope, canonical(allowed))).fetchone()
        records = RecordService(r.store)
        if not cycle:
            return (), None
        if cue[3] == 'WITHDRAWN':
            # A correction retires the old wish. Its event can locate the
            # independent reading, never authorize a reply or a new prompt.
            event = r.store.one('subject_events', cycle['subject_event_id'])
            if cue[0] not in records.support(event['record_id']):
                return (), None
            return self._corrected_discussion(cue[0], binding, allowed, bvid, topic), None
        if not records.current_support(cycle['record_id']):
            return (), None
        decision = r.subject.result(cycle)
        if (decision.intention.behavior not in {'SOCIALIZE','STAY_SILENT'}
                or not decision.context_fit or decision.context_fit.topic_key != topic):
            return (), None
        event = r.store.one('subject_events', cycle['subject_event_id'])
        if cue[0] not in records.read(event['record_id'])['payload']['input']['source_memory_ids']:
            return (), None
        parents = self._video_parents(cue[0], binding, allowed)
        # A QQ summary grant does not include a past private decision.
        # Expose neither motives nor a receipt inferred from a wish to talk.
        reference = None
        if (parents and privacy == 'PROJECT' and binding.mode == 'DEVELOPMENT_SHADOW_NO_SEND'
                and binding.surface == 'chat.direct' and binding.platform not in {'qq.onebot','qq.official'}
                and decision.evaluation):
            if decision.intention.behavior == 'SOCIALIZE' and decision.evaluation.normative == 'ENDORSED':
                reference = 'SHARE_INTENT_DELIVERY_UNVERIFIED'
            # C represents voluntary quiet as deferred NO_ACTION. A blocked
            # delivery or an unavailable recipient alone is not this choice.
            elif (decision.intention.behavior == 'STAY_SILENT' and decision.context_fit.allow_delivery
                  and decision.evaluation.disposition == 'SUBJECT_DEFERRED'
                  and any(m.source == 'SOCIAL_QUIET' for m in decision.motivations)):
                reference = 'CHOSE_SILENCE'
        return parents, reference

    def _corrected_discussion(self, cue_id, binding, allowed, bvid, topic):
        """Use only a current, explicitly revised summary of this same video."""
        store = self.app.runtime.store
        parents = self._video_parents(cue_id, binding, allowed, superseded=True)
        if not parents:
            return ()
        interpretation, original = parents
        # Follow correction links, not similar wording, recency or a new
        # discussion of the same title. Never open superseded summary text.
        memory = RecordService(store).memory
        try:
            prev = memory.metadata(original, include_inactive=True)
            for _ in range(32):
                if prev['assessment'] != 'SUPERSEDED' or not prev['superseded_by']:
                    return ()
                row = memory.metadata(prev['superseded_by'], include_inactive=True)
                provenance = row['source_provenance']
                if (row['correction_of'] != prev['memory_id'] or row['lifecycle'] != 'ACTIVE'
                        or not row['predicate_key'] or row['predicate_key'] != prev['predicate_key']
                        or row['entity_id'] != binding.entity_id or row['scope'] != binding.scope
                        or row['privacy_class'] != prev['privacy_class'] or row['authority'] != 'DIRECT'
                        or provenance['source_namespace'] != 'recorded.project.surface-summary'
                        or provenance.get('coverage') != 'SUMMARY' or provenance['source_kind'] != 'USER_STATEMENT'):
                    return ()
                if row['assessment'] == 'CURRENT':
                    current = json.loads(memory.read(row['memory_id'])['text'])
                    if current['topic'] == topic and set(_VIDEO_REFERENCE.findall(current['summary'])) == {bvid}:
                        return interpretation, row['memory_id']
                    return ()
                prev = row
        except (CoreError, ValueError, KeyError):
            return ()
        return ()

    def _candidate_inputs(self, item):
        # A cycle can depend on earlier, unrelated sharing choices. Only
        # its own triggering observation identifies what C chose to share.
        store = self.app.runtime.store
        cycle = store.one('subject_cycles', item['cycle_id'])
        event = store.one('subject_events', cycle['subject_event_id'])
        inputs = RecordService(store).read(event['record_id'])['payload']['input']['source_memory_ids']
        return tuple(mid for mid in inputs if mid in item['source_memory_ids'])

    def discussed_candidate(self, recipient, topic, discussion, *, qq_shared_summary=False):
        """Only a unique, current C choice with both rendered parents counts."""
        if not recipient or not self.app.config.shared_presence:
            return None
        binding = self.app.surfaces._binding(recipient.binding_id)
        if not self._private_discussion(binding, recipient, qq_shared_summary):
            return None
        allowed = tuple(p for p in ('PUBLIC','PROJECT') if p in binding.permitted_privacy
                        and p in self.app.policy.readable_privacy)
        inbox = self.inbox(privacy=('PROJECT',), scope=binding.scope, entity_id=binding.entity_id,
                           _include_reception=False)
        matches = []
        for item in inbox['items']:
            if item['topic'] != topic:
                continue
            cue = self._video_cue(item, binding.scope, binding.entity_id)
            # The optional third source is a newer name for the same
            # video. Only the two original parents identify C's candidate.
            if cue and self._video_parents(cue[0], binding, allowed) == discussion[:2]:
                matches.append(item['candidate_record_id'])
        return matches[0] if len(matches) == 1 else None

    def video_reply_sources(self, binding, topic, candidate_id, text):
        """Follow an explicit private inbox choice, even without a title or BV number."""
        r = self.app.runtime
        allowed = tuple(p for p in ('PUBLIC','PROJECT') if p in binding.permitted_privacy
                        and p in self.app.policy.readable_privacy)
        if (not self.app.config.shared_presence or 'PROJECT' not in allowed or self._group_binding(binding)
                or depth_boundary(r.store, binding.entity_id, binding.scope, topic, allowed)[0]):
            raise CoreError('SHARED_VIDEO_REPLY_UNAVAILABLE')
        # A user can be replying to the item they already opened when
        # newer items fill the page. Revalidate that exact ID in the same
        # bounded source window. Never substitute another clip on the topic.
        selected = self._current_candidates(allowed, binding.scope, binding.entity_id, False,
                                            topics={topic}, candidate_id=candidate_id)
        item = next(selected, None) if candidate_id else None
        cue = self._video_cue(item, binding.scope, binding.entity_id) if item else None
        if cue and all(cue[1].removesuffix('.joint') == 'shared-experience:video.' + digest([vid, topic])
                       for vid in _VIDEO_REFERENCE.findall(text)):
            parents = self._video_parents(cue[0], binding, allowed)
            if parents:
                return parents
        raise CoreError('SHARED_VIDEO_REPLY_UNAVAILABLE')

    def _video_cue(self, item, scope, entity_id):
        cues = self.app.runtime.store.db.execute(
            "SELECT m.memory_id,e.source_reference FROM memories m JOIN continuity_evidence e "
            "ON e.evidence_id=m.source_evidence_id WHERE m.memory_id IN (SELECT value FROM json_each(?)) "
            "AND e.source_namespace='recorded.project.material' AND e.source_reference LIKE 'shared-experience:video.%' "
            "AND m.scope=? AND m.entity_id=?",
            (canonical(self._candidate_inputs(item)), scope, entity_id)).fetchall()
        return cues[0] if len(cues) == 1 else None

    def _video_parents(self, cue_id, binding, allowed, *, superseded=False):
        parents = self.app.runtime.store.db.execute(
            "SELECT m.memory_id,e.source_namespace,m.privacy_class FROM memory_dependencies d "
            "JOIN memories m ON m.memory_id=d.parent_id JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id "
            "WHERE d.memory_id=? AND d.parent_kind='MEMORY' AND m.scope=? AND m.entity_id=? "
            "AND m.lifecycle='ACTIVE' AND e.state='AVAILABLE' "
            "AND ((e.source_namespace='recorded.project.material' AND e.source_reference LIKE 'open-life:bilibili-model:%' "
            "AND m.assessment IN ('CURRENT','UNASSESSED')) "
            "OR (e.source_namespace='recorded.project.surface-summary' AND e.source_kind='USER_STATEMENT' "
            "AND m.assessment IN (SELECT value FROM json_each(?)))) ORDER BY e.source_namespace",
            (cue_id, binding.scope, binding.entity_id,
             canonical(['SUPERSEDED'] if superseded else ['CURRENT','UNASSESSED']))).fetchall()
        # Pin the discussion with its coverage-limited interpretation. Withdrawal
        # must invalidate the answer even when the summary falls out of recency.
        if ([p[1] for p in parents] == ['recorded.project.material', 'recorded.project.surface-summary']
                and all(p[2] in allowed for p in parents)):
            return tuple(p[0] for p in parents)
        return ()

    def _considered(self, occurrence):
        return self.app.runtime.store.db.execute(
            "SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.project.material' "
            "AND source_reference=?", ('shared-experience:' + occurrence,)).fetchone() is not None

    def opportunity(self):
        app=self.app;r=app.runtime;s=r.store;now=r.clock.utc_now_us()
        reconciled=self.reconcile()
        if reconciled:return reconciled
        if now<self.next_at:return None
        self.next_at=now+5_000_000
        # Pending reviews are finite, and user events/goals retain priority.
        if s.db.execute("SELECT count(*) FROM subject_intentions WHERE state='PENDING'").fetchone()[0]>=4:return None
        if s.db.execute("SELECT 1 FROM goals WHERE state='ACTIVE' LIMIT 1").fetchone():return None
        day=now//DAY;prefix='development.shared.'+str(day)+'.'
        if s.db.execute('SELECT count(*) FROM subject_events WHERE source_key LIKE ?',(prefix+'%',)).fetchone()[0]>=8:return None
        for c in chain(self.candidates(), self._video_topics(now)):
            if c['privacy_class'] not in {'PUBLIC','PROJECT'}:continue
            video = c.get("video_occurrence")
            occurrence = video or c["experience_id"]
            if not video and self._considered(occurrence):continue
            ref='shared-experience:'+occurrence
            cue=ConcernCue(cue_kind='DISCOVERY',topic_key=c['topic'],motivation_source='SOCIAL_CONNECTION',
                possible_behaviors=('SOCIALIZE','STAY_SILENT'),resource_class='ORDINARY',
                behavior_domain='COMPANIONSHIP')
            # Relevance is sourced from this outcome/relationship support, not a
            # permanent sentiment score or delivery authority. Quiet/busy remains
            # an independent delivery condition; C may still want to share.
            from ..continuity.autonomy.relationships import relationship_influence
            from ..continuity.memory import PRIVACY_RANK
            visible=tuple(p for p in r.config.privacy_classes if PRIVACY_RANK[p]<=PRIVACY_RANK[c['privacy_class']])
            influence=None if video else relationship_influence(s,r.config.entity_id,scope=c['scope'],privacy_classes=visible)
            # A boundary or conflict is relationship evidence, but on its own
            # it cannot make this otherwise routine outcome worth sharing.
            shared_refs=tuple(dict.fromkeys((*influence.familiarity.support_refs,
                                             *influence.shared_commitment_relevance.support_refs))) if influence else ()
            records=RecordService(s)
            relationship_sources=tuple(m for rid in shared_refs for m in records.support(rid))
            # Temporary recipient readiness is checked separately for delivery.
            support=tuple(dict.fromkeys((*c['source_memory_ids'],*relationship_sources)))
            if len(support)>32:continue
            designated=self._private_binding(c['scope'], r.config.entity_id, 'PROJECT') is not None
            share=ShareAssessment(relational_relevance=c.get('relational_relevance','RELEVANT' if shared_refs or designated else 'LOW'),
                                  user_preference=c.get('user_preference','UNKNOWN'),
                                  affect_relevance='RELEVANT' if c.get('outcome')=='FAILURE' else 'LOW')
            cue=cue.model_copy(update={'share_assessment':share})
            mid=capture(r,ref,cue.model_dump(mode='json'),kind='MODEL_DERIVATION',
                parents=support,predicate='concern.'+c['topic'])
            event=SubjectInput(domain='DEVELOPMENT_MATERIAL',source_key=prefix+digest(occurrence),kind='WAKE',origin='SELF_WAKE',entity_id=r.config.entity_id,scope=c['scope'],privacy_class='PROJECT',observed_at_us=now,source_memory_ids=(mid,))
            qid=r.submit(RuntimeEvent(event_type='RELATIONSHIP_EVENT',trigger='RELATIONSHIP_TRIGGER',input=event,causes=(Cause(kind='MEMORY',reference_id=mid),),due_at_us=now))
            if video:
                return {'video_discussion_opportunity':c['topic'],'queue_id':qid,'not_delivery':True,'watched':False}
            return {'shared_experience_opportunity':occurrence,'queue_id':qid,'not_delivery':True}
        from .conversation_opportunity import opportunity
        return opportunity(app)
    def review(self,cycle_id,binding_id):
        app=self.app;r=app.runtime;s=r.store;binding=app.surfaces._binding(binding_id)
        if self._group_binding(binding):
            raise CoreError('SHARED_GROUP_REVIEW_NOT_BOUND')
        raw=s.one('subject_cycles',cycle_id)
        if not raw:raise CoreError('SHARED_CYCLE_UNAVAILABLE')
        event=s.one('subject_events',raw['subject_event_id'])
        if not event or (event['scope'], event['entity_id']) != (binding.scope, binding.entity_id):
            raise CoreError('SHARED_REVIEW_RECIPIENT_NOT_BOUND')
        privacy=tuple(p for p in app.policy.readable_privacy if p in binding.permitted_privacy and p in {'PUBLIC','PROJECT'})
        head=s.one('continuity_records',raw['record_id'])
        if not head or head['privacy_class'] not in privacy:
            raise CoreError('SHARED_REVIEW_PRIVACY_NOT_BOUND')
        cycle=r.subject.result(raw)
        if cycle.intention.kind!='SOCIAL_INTERACTION':raise CoreError('SUBJECT_DID_NOT_CHOOSE_SHARING')
        resource='synthetic://recipient/'+binding.entity_id
        admission=self._admission(binding.entity_id,binding.scope,privacy)
        decision=admission.assess(cycle,resource,payload={'cycle_id':cycle_id,'surface':binding_id},source_memory_ids=cycle.intention.source_ids)
        return {'cycle_id':cycle_id,'surface':binding_id,'decision':decision,'delivered':False,
            'state':'SHADOW_ONLY_NO_SOCIAL_AUTHORIZATION','execution_authority':False}


class LifeOpportunities:
    """One D opportunity source composes services; neither chooses an intention."""
    def __init__(self,work,shared):self.work,self.shared=work,shared
    def opportunity(self):
        result=self.work.opportunity()
        if result is not None or not self.shared.app.config.shared_presence:
            return result
        return self.shared.opportunity()
