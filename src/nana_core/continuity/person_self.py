"""Bounded personal continuity in the original Store and original C transaction.

Declarations, adopted social roles and reports of speech are different from world
facts. Nothing here creates an identity, a Grant, or a second decision loop.
"""
import json
import re
import sqlite3
import time
from typing import Literal
from pydantic import Field
from ..contracts import DTO, CoreError
from ..storage import canonical, digest
from .records import RecordService
from .memory import MemoryService
from .contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType


class ConversationProposal(DTO):
    kind: Literal['RELATIONSHIP_ROLE', 'EXPRESSION_PREFERENCE', 'UNFINISHED_TOPIC']
    operation: Literal['PROPOSE', 'CORRECT', 'WITHDRAW', 'PLAY'] = 'PROPOSE'
    value: str = Field(min_length=1, max_length=128)
    quote: str = Field(min_length=1, max_length=256)
    replaces_record_id: str | None = None


class ConversationDecision(DTO):
    choice: Literal['ADOPT', 'KEEP_EXISTING', 'ASK', 'PLAY_ONLY', 'WITHDRAW', 'DECLINE']
    reason: str
    proposal: ConversationProposal
    previous_record_id: str | None = None
    execution_authority: Literal[False] = False


def language_audience_predicate(column, audience):
    payload = f"CASE WHEN json_valid(CAST({column} AS TEXT)) THEN CAST({column} AS TEXT) END"
    storage = f"coalesce(json_extract({payload},'$.sample.body_storage'),'SOURCE_REPORT')"
    if audience is None:
        return f"{storage}='SOURCE_REPORT'", ()
    entity_id, recipient = audience
    bindings = ('review_audience', 'communication_attribution', 'delivery_attribution')
    # Each binding has an entity and an explicit recipient, including null for
    # local dialogue. Resolve one complete binding before comparing it.
    known = 'coalesce(' + ','.join(f"json_extract({payload},'$.{field}')" for field in bindings) + ')'
    return (f"{storage}='DEPENDENT_RECORD' AND json_extract({known},'$.entity_id')=? "
            f"AND json_type({known},'$.recipient_context') IS NOT NULL "
            f"AND coalesce(json_extract({known},'$.recipient_context'),'null')=?",
            (entity_id, canonical(recipient)))


def rows(store, kind, scope, privacy, *, limit=32, target=None, sample_provenance=None,
         sample_audience=None, exchange_audience=None, exchange_entity=None, exchange_cue=None, rejected_hit=None, linked_questions=False):
    """Indexed bounded headers first; never open a denied payload."""
    if not privacy:
        return ()
    storage={'PERSONAL_ADOPTION':'ASSERTION','CONVERSATION_EXCHANGE':'RELATIONSHIP_EVENT','LIVED_LANGUAGE_SAMPLE':'EXPERIENCE_CANDIDATE'}[kind]
    if sample_provenance is not None and (kind!='LIVED_LANGUAGE_SAMPLE' or sample_provenance not in {'USER_PROVIDED_REVIEW','PROJECT_SYNTHETIC'}):
        raise CoreError('LANGUAGE_SAMPLE_POPULATION_REQUIRED')
    table='continuity_records'
    if kind=='LIVED_LANGUAGE_SAMPLE' or exchange_audience is not None or exchange_entity is not None:
        table+=' JOIN artifacts a ON a.artifact_id=continuity_records.payload_artifact_id'
    sql = 'SELECT continuity_records.* FROM '+table+' WHERE continuity_records.record_kind=? AND scope=?'
    sql += ' AND lifecycle=? AND privacy_class IN ('+','.join('?' for _ in privacy)+')'
    args = [storage, scope, 'ACTIVE', *privacy]
    if target is not None:
        sql += ' AND target_id=?'
        args.append(target)
    if kind=='LIVED_LANGUAGE_SAMPLE':
        predicate, audience_args = language_audience_predicate('a.payload', sample_audience)
        sql += ' AND '+predicate
        args.extend(audience_args)
    if exchange_audience is not None or exchange_entity is not None:
        entity_id = exchange_audience[0] if exchange_audience is not None else exchange_entity
        payload = "CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN CAST(a.payload AS TEXT) END"
        sql += f" AND json_extract({payload},'$.person_kind')='CONVERSATION_EXCHANGE'"
        sql += f" AND json_extract({payload},'$.entity_id')=?"
        args.append(entity_id)
    if exchange_audience is not None:
        recipient = exchange_audience[1]
        # An unbound legacy exchange can serve local dialogue only when the
        # original retained input is anchored to the local chat namespace.
        sql += f"""
            AND CASE WHEN json_type({payload},'$.recipient_context') IS NOT NULL
                THEN coalesce(json_extract({payload},'$.recipient_context'),'null')
                WHEN EXISTS (SELECT 1 FROM memories m
                    JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                    WHERE m.memory_id=json_extract({payload},'$.user_memory_id')
                      AND m.lifecycle='ACTIVE' AND e.source_namespace='recorded.conversation.input'
                      AND e.source_reference GLOB 'local.chat.*') THEN 'null'
            END=?"""
        args.append(canonical(recipient))
        if (recipient and recipient.get('platform') in {'qq.onebot', 'qq.official'}
                and exchange_cue is None and not linked_questions):
            # A topic summary grant cannot replay an earlier clip transcript
            # via PERSON_SELF. prior_video_exchange verifies the private
            # audience separately and supplies only a continuation hint.
            sql += f" AND json_type({payload},'$.shared_candidate_id') IS NULL"
            sql += f" AND json_type({payload},'$.direct_qq_video_reply') IS NULL"
            # Older retained replies have no discussion marker. Check
            # just their rendered sources, without loading any clip text
            # or granting these exchanges a new continuation proof.
            sql += f""" AND NOT EXISTS (
                SELECT 1 FROM json_each({payload},'$.render_memory_refs') ref
                CROSS JOIN memories m ON m.memory_id=ref.value
                JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id
                WHERE e.source_namespace='recorded.project.material'
                  AND e.source_reference LIKE 'open-life:bilibili-model:%')"""
        if exchange_cue is not None:
            # Filter before truncation so later small talk cannot evict a correction.
            sql += f""" AND json_extract({payload},'$.judgment') IN ('ASK','WATCH')
                AND substr(json_extract({payload},'$.user_statement'),
                    json_extract({payload},'$.recall_span[0]')+1,
                    json_extract({payload},'$.recall_span[1]')-json_extract({payload},'$.recall_span[0]'))=?"""
            args.append(exchange_cue)
        if linked_questions:
            sql += f""" AND json_extract({payload},'$.judgment') IN ('ASK','WATCH')
                AND json_type({payload},'$.recall_span')='array'"""
        if linked_questions or exchange_cue is not None:
            # Repetition without feedback is not another correction. Count
            # only questions with a live note receipt towards this window.
            sql += f""" AND EXISTS (
                SELECT 1 FROM record_dependencies d CROSS JOIN continuity_records r ON r.record_id=d.record_id
                WHERE d.parent_kind='MEMORY' AND d.relation_kind='SUPPORT'
                AND d.parent_id=json_extract({payload},'$.user_memory_id')
                AND r.record_kind='RUNTIME_WORK' AND r.lifecycle='ACTIVE' AND r.scope=continuity_records.scope
                AND r.privacy_class='PROJECT' AND r.target_id LIKE 'user-note-request:%')"""
            if rejected_hit is not None:
                # Override a live match only for the same question and the
                # exact source previously offered to this recipient.
                # Titled siblings can veto an ambiguous literal answer but
                # never select a replacement for a different prediction.
                sql += f""" AND ((json_extract({payload},'$.user_statement')=?
                    AND json_extract({payload},'$.recall_prediction_id')=?)
                    OR instr(json_extract({payload},'$.user_statement'),'《')>0)"""
                args.extend(rejected_hit)
    if sample_provenance is not None:
        # Qualification populations are selected before their existing bounded
        # window. Fixture volume must not hide a real opinion by truncation.
        sql += " AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN json_extract(CAST(a.payload AS TEXT),'$.sample.provenance') END=?"
        sql += " AND CASE WHEN json_valid(CAST(a.payload AS TEXT)) THEN json_extract(CAST(a.payload AS TEXT),'$.sample.human_judgment') END!='UNREVIEWED'"
        args.append(sample_provenance)
    sql += ' ORDER BY continuity_records.rowid DESC LIMIT ?'
    args.append(limit)
    records = RecordService(store)
    out = []
    headers = store.db.execute(sql, args)
    if exchange_cue is not None:
        headers = headers.fetchall()
        if len(headers) == limit:
            return None  # Do not resolve a cue from a truncated set of questions.
    for raw in headers:
        h = dict(raw)
        if h['privacy_class'] not in privacy or h['lifecycle'] != 'ACTIVE':
            continue
        if records.current_support(h['record_id']):
            item=records.read(h['record_id'])
            if item['payload'].get('person_kind')==kind:out.append(item)
    return tuple(out)


def slot(entity_id, kind):
    return 'person:' + digest([entity_id, kind])


def adopted(store, scope, entity_id, privacy):
    result = []
    for kind in ('RELATIONSHIP_ROLE', 'EXPRESSION_PREFERENCE', 'UNFINISHED_TOPIC'):
        # The latest revision is authoritative even if its source was withdrawn.
        # Do not fall back to an older role after erasure/correction.
        latest = store.db.execute("SELECT * FROM continuity_records WHERE record_kind='ASSERTION' AND scope=? AND target_id=? ORDER BY rowid DESC LIMIT 1", (scope, slot(entity_id, kind))).fetchone()
        if latest and latest['privacy_class'] in privacy and latest['lifecycle'] == 'ACTIVE':
            visible = rows(store, 'PERSONAL_ADOPTION', scope, privacy, limit=1, target=slot(entity_id, kind))
            if visible and visible[0]['payload']['decision']['choice'] == 'ADOPT':
                result.append(visible[0])
    return tuple(result)


def consider(store, event, situation, privacy):
    """Called inside C. A model proposes; current evidence and C decide."""
    p = event.conversation_proposal
    if not p:
        return None
    records = RecordService(store)
    # A quote must be present in an explicitly retained user statement. A receipt
    # or model derivation is not evidence that a user made a relationship request.
    sources = [records.memory.read(mid) for mid in event.source_memory_ids]
    sources = [m for m in sources if m['entity_id'] == event.entity_id and m['scope'] == event.scope
               and m['source_provenance']['source_kind'] == 'USER_STATEMENT'
               and m['source_provenance']['source_namespace'] == 'recorded.conversation.input'
               and p.quote in m['text']]
    if p.value not in p.quote:
        raise CoreError('CONVERSATION_VALUE_OUTSIDE_QUOTE')
    if not sources or event.retention == 'DO_NOT_REMEMBER':
        raise CoreError('CONVERSATION_ADOPTION_SOURCE_REQUIRED')
    existing = next((r for r in adopted(store, event.scope, event.entity_id, privacy)
                     if r['payload']['decision']['proposal']['kind'] == p.kind), None)
    previous = existing['record_id'] if existing else None
    statement='\n'.join(m['text'] for m in sources)
    play=bool(re.search(r'假装|扮演|角色扮演|演一下|\b(?:roleplay|pretend|imagine)\b',statement,re.I))
    negative=bool(re.search(r'不要再叫|别叫|不再是|停止叫|\b(?:do not call|don.t call|no longer)\b',statement,re.I))
    if p.operation == 'PLAY' or (p.kind=='RELATIONSHIP_ROLE' and play):
        choice, reason = 'PLAY_ONLY', 'Temporary play does not change the enduring self or relationship'
    elif p.kind=='RELATIONSHIP_ROLE' and negative and p.operation!='WITHDRAW':
        choice, reason = 'ASK', 'A negative relationship statement must not be adopted as a positive role'
    elif p.operation in {'CORRECT', 'WITHDRAW'} and p.replaces_record_id != previous:
        choice, reason = 'ASK', 'Correction requires the exact currently adopted source'
    elif situation.context_fit and situation.context_fit.mode == 'RESPECT_BOUNDARY':
        choice, reason = 'DECLINE', 'Respect the current sourced conversational boundary'
    elif situation.relationship_influence and situation.relationship_influence.repair_tension.assessment == 'UNRESOLVED':
        choice, reason = 'ASK', 'Consider the unresolved relationship event before adopting a new role'
    elif p.operation == 'WITHDRAW':
        choice, reason = 'WITHDRAW', 'Respect withdrawal without erasing the historical choice'
    elif existing and p.operation == 'PROPOSE' and existing['payload']['decision']['proposal']['value'] != p.value:
        choice, reason = 'KEEP_EXISTING', 'A conflicting statement does not silently overwrite an adopted relationship or preference'
    else:
        choice, reason = 'ADOPT', 'Adopt a bounded social convention or conversational preference; no biological claim or execution authority'
    return ConversationDecision(choice=choice, reason=reason, proposal=p, previous_record_id=previous)


def commit(store, tx, event, decision, cycle_record_id):
    if not decision or decision.choice not in {'ADOPT', 'WITHDRAW'}:
        return
    records = RecordService(store)
    key = slot(event.entity_id, decision.proposal.kind)
    old = store.db.execute("SELECT record_id FROM continuity_records WHERE record_kind='ASSERTION' AND scope=? AND target_id=? ORDER BY rowid DESC LIMIT 1", (event.scope, key)).fetchone()
    records.create(tx, kind='ASSERTION', scope=event.scope, target_id=key,
                   payload={'person_kind':'PERSONAL_ADOPTION','decision': decision.model_dump(mode='json'), 'entity_id': event.entity_id,
                            'as_of_us': store.clock.utc_now_us(), 'confidence': 'SUBJECT_ADOPTED_CONVENTION',
                            'biological_claim': False, 'execution_authority': False},
                   records=(cycle_record_id,), supersedes=old[0] if old and store.one('continuity_records', old[0])['lifecycle'] != 'DELETED' else None)


def is_dialogue_origin(provenance):
    """Direct turns have their own message ID. Keep inherited IDs locally."""
    return (provenance['source_namespace']=='recorded.local.message' or
            (provenance['source_namespace']=='recorded.conversation.input'
             and provenance['source_kind']=='USER_STATEMENT'
             and provenance['source_reference'].startswith(('local.chat.', 'local.surface.'))))


def retain_input(store, *, entity_id, scope, text, privacy, message_id, observed_at_us=None):
    """Explicit per-turn opt-in only; default dialogue remains transient."""
    memory = MemoryService(store)
    now = store.clock.utc_now_us()
    eid = memory.capture(EvidenceInput(provenance=Provenance(domain='CONSENTED_INTERACTION',source_namespace='recorded.conversation.input', source_reference=message_id, source_kind='USER_STATEMENT'), text=text,
        privacy_class=privacy, retention_consent_ref=message_id, observed_time_us=now if observed_at_us is None else observed_at_us))
    return memory.add(MemoryCandidate(entity_id=entity_id, scope=scope, memory_type=MemoryType.EPISODIC,
        epistemic_kind='STATEMENT', source_evidence_id=eid, text=text))


def exchange_memory_use_refs(records, exchange):
    """Find the memory sources eligible for a report on this exchange."""
    data = exchange['payload']
    offered = data.get('render_memory_refs')
    if offered == []:
        return ()
    support = records.support(exchange['record_id'])
    # Older exchanges lack a render selection. Keep their source-bound reader.
    return tuple(mid for mid in (support if offered is None else offered)
                 if mid != data.get('user_memory_id') and mid in support)


def confirmed_note_link(store, entity_id, scope, topic, recipient, cue, *, question_text, rejected_hit=None,
                        work_hint=None, exact_question=False, role_hint=None, sole_note=None, question_allowed=None):
    """Return a current link, None for none, or (None, None) if unresolved."""
    deadline = time.monotonic() + 0.1
    store.db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
    try:
        result = _confirmed_note_link(store, entity_id, scope, topic, recipient, cue, question_text,
                                      rejected_hit, work_hint, exact_question, question_allowed=question_allowed)
        if result is not None or rejected_hit is not None or work_hint:
            return result
        if cue != question_text:
            if not (exact_question and _inline_question(question_text, cue)):
                return None
            question_text = cue
        # A replay may provide only the complete question. A single
        # marked title can locate its original correction span, never
        # a new literal hit. Require the identical statement and a
        # validated role or heading receipt under the same deadline.
        role_hint = role_hint or _single_work_title(question_text)
        if role_hint and role_hint != cue:
            return _confirmed_note_link(store, entity_id, scope, topic, recipient, role_hint, question_text,
                                        None, None, True, sparse_only=True, sole_note=sole_note, question_allowed=question_allowed)
        return result
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
            return None, None
        raise
    finally:
        store.db.set_progress_handler(None, 0)


def inline_work_replacement(text):
    """Keep qualifiers outside an explicit correction separate from the live title."""
    match = re.fullmatch(
        r'([^《》\n]*?)不是\s*《[^《》\n]{1,64}》\s*[,，]\s*(?:而?是|改成)\s*'
        r'(《[^《》\n]{1,64}》[^《》\n]*)', text)
    if match:
        return (match[1] + match[2]).strip()


def _inline_question(text, cue):
    return text.startswith('不是《') and text.endswith(cue) and inline_work_replacement(text) == cue


def _single_work_title(text):
    # An explicit title qualifies the lookup even if the interpreter
    # extracted only the repeated phrase. Do not split a multi-work query.
    if '《' not in text and '》' not in text:
        return ''
    if text.count('《') == text.count('》') == 1:
        title = re.search(r'《([^《》]+)》', text)
        if title and title[1].strip():
            return title[1].strip()
    return None


def _confirmed_note_link(store, entity_id, scope, topic, recipient, cue, question_text,
                         rejected_hit, work_hint, exact_question, *, sparse_only=False, sole_note=None, question_allowed=None):
    audience = (entity_id, recipient.model_dump(mode='json') if recipient else None)
    matches = rows(store, 'CONVERSATION_EXCHANGE', scope, ('PROJECT',), target=topic,
                   exchange_audience=audience, exchange_cue=cue, rejected_hit=rejected_hit, limit=9)
    if matches is None:
        return None, None
    if question_allowed:
        matches = [row for row in matches if row['payload'].get('qq_recall_ref')
                   and question_allowed(row['payload']['user_memory_id'])]

    # A complete marked question can recur with or without an explicit
    # correction prefix. Rebuttals still require the exact original input.
    inline = exact_question and not sparse_only and _inline_question(question_text, cue)
    def same_request(match):
        data = match['payload']
        prior = data['user_statement']
        if prior == question_text:
            return True
        return (not rejected_hit and not sparse_only and data['judgment'] == 'ASK'
                and (question_text == cue or inline) and (prior == cue or _inline_question(prior, cue)))

    if exact_question:
        exact = [m for m in matches if same_request(m)]
        if sparse_only and sole_note and matches and not exact:
            # One literal title hit cannot establish that the same role
            # belongs to a different person in this recipient's question.
            from .retrieval_growth import conflicts_with_corrected_role
            prior = {m['payload']['user_memory_id']: m['payload'] for m in matches}
            spans = {mid: data['recall_span'] for mid, data in prior.items()}
            links = _current_note_links(store, scope, spans, sparse_only=True)
            if links is None or any(mid == sole_note['memory_id'] and conflicts_with_corrected_role(
                    prior[q]['user_statement'], question_text, sole_note['text']) for q, mid, _ in links):
                return None, None
        matches = exact
    if not matches:
        return None
    if rejected_hit is not None:
        exact = [m for m in matches if (m['payload']['user_statement'],
                 m['payload'].get('recall_prediction_id')) == rejected_hit]
        if not exact:
            known = {name for m in matches if (name := _single_work_title(m['payload']['user_statement']))}
            title = _single_work_title(question_text)
            if title is None or (not title and len(known) > 1) or (title and known and title not in known):
                return None, None
            # Existing literal evidence may refer to another work. Do not
            # present it when this title's explicit link disagrees.
            if title:
                siblings = {m['payload']['user_memory_id']: m['payload']['recall_span'] for m in matches
                            if _single_work_title(m['payload']['user_statement']) == title}
                links = _current_note_links(store, scope, siblings)
                if links is None or any(mid != rejected_hit[1] for _, mid, _ in links):
                    return None, None
            return None
        matches = exact
    elif inline:
        if question_text.count(cue) != 1 or not _single_work_title(cue):
            return None, None
    else:
        title = _single_work_title(question_text)
        if title is None:
            return None, None
        if work_hint:
            # The interpreter can suggest a bare title, but only the current
            # wording and this recipient's explicitly titled corrections bind it.
            known = {_single_work_title(m['payload']['user_statement']) for m in matches}
            if not any(known):
                return None
            mentioned = {name for name in known if name and name in question_text}
            if (mentioned != {work_hint} or title not in ('', work_hint)
                    or question_text.count(work_hint) != 1):
                return None, None
            title = work_hint
        matches = [m for m in matches if _single_work_title(m['payload']['user_statement']) == title
                   or (title and cue == question_text and same_request(m))]
        if not matches:
            return None  # A distinct question can receive its own correction.
    questions = {m['payload']['user_memory_id']: m['payload']['recall_span'] for m in matches}
    links = _current_note_links(store, scope, questions, sparse_only=sparse_only)
    if links is None:
        return None, None
    if not links:
        return None
    found = {}
    for _, mid, ref in links:
        found.setdefault(mid, ref)
    return next(iter(found.items())) if len(found) == 1 else (None, None)


def _current_note_links(store, scope, questions, *, sparse_only=False):
    """Current correction receipts for a bounded set of visible questions."""
    records = RecordService(store)
    links = []
    receipts = store.db.execute(
        "SELECT d.parent_id,r.record_id FROM record_dependencies d CROSS JOIN continuity_records r "
        "ON r.record_id=d.record_id WHERE d.parent_kind='MEMORY' AND d.relation_kind='SUPPORT' "
        "AND d.parent_id IN (SELECT value FROM json_each(?)) AND r.scope=? "
        "AND r.record_kind='RUNTIME_WORK' AND r.privacy_class='PROJECT' AND r.lifecycle='ACTIVE' "
        "AND r.target_id LIKE 'user-note-request:%' ORDER BY r.rowid DESC LIMIT 9",
        (canonical(tuple(questions)), scope)).fetchall()
    if len(receipts) > 8:
        return None
    for question, ref in receipts:
        if not records.current_support(ref):
            continue
        proof = records.read(ref)['payload']
        if (proof.get('kind') == 'USER_MEMORY_NOTE_RECEIPT'
                and proof.get('recall_question_id') == question
                and proof.get('recall_span') == questions[question]
                and (not sparse_only or proof.get('role_question') is True or proof.get('heading_question') is True)):
            links.append((question, proof['memory_id'], ref))
    return links


def retain_exchange(store, *, entity_id, scope, topic, user_memory_id, text, cycle, source_memory_ids=(),
                    recipient_context=None, render_memory_refs=None, recall_terms=(), shared_candidate_id=None,
                    predicted_note_id=None, recall_lesson_id=None, qq_recall_ref=None, confirmed_link=None, qq_discussion_ref=None, space_receipt_ref=None,
                    qq_withdrawal_ref=None, quiet_video_reply=False, direct_qq_video_reply=False):
    """Speech occurrence, never proof of the contents of the utterance."""
    records = RecordService(store)
    statement = records.memory.read(user_memory_id)['text']
    # Only a literal, unambiguous span from an opted-in question. No model
    # paraphrase, reply text or ordinary dialogue becomes a training label.
    gap = {}
    prediction = (cycle.judgment.stance == 'WATCH' and predicted_note_id
                  and predicted_note_id in (render_memory_refs or ())
                  and predicted_note_id in cycle.context_fit.source_memory_ids)
    if qq_recall_ref and confirmed_link:
        # Recover only the basis of a retained no-send reply. No new
        # question span, prediction, training label or correction handle.
        gap = {'qq_recall_ref': qq_recall_ref, 'qq_confirmed_link': confirmed_link}
    elif len(recall_terms) == 1 and statement.count(recall_terms[0]) == 1:
        miss = cycle.judgment.stance == 'ASK' and cycle.context_fit.saved_note_recall in {'AMBIGUOUS', 'UNCERTAIN'}
        if miss or prediction:
            start = statement.index(recall_terms[0])
            gap['recall_span'] = [start, start + len(recall_terms[0])]
            if qq_recall_ref:
                gap['qq_recall_ref'] = qq_recall_ref
            if prediction:
                gap['recall_prediction_id'] = predicted_note_id
    # A reconstructed correction has no contiguous source span. Preserve
    # the verified basis alone, without a prediction or a correction handle.
    if prediction and recall_lesson_id and recall_lesson_id in cycle.context_fit.source_record_ids:
        gap['recall_lesson_record_id'] = recall_lesson_id
    if qq_withdrawal_ref:
        # Host confirmed this exact raw turn without granting note access.
        gap['qq_withdrawal_ref'] = qq_withdrawal_ref
    elif qq_recall_ref and not shared_candidate_id and 'qq_recall_ref' not in gap:
        # A retained ordinary turn needs a withdrawal locator, never a
        # question span or the authority to submit a note correction.
        gap['qq_withdrawal_ref'] = qq_recall_ref
    if space_receipt_ref and confirmed_link and not shared_candidate_id:
        # A manager can recover why this retained answer was selected.
        # Do not turn it into a second prediction or a new correction handle.
        gap.update(space_receipt_ref=space_receipt_ref, space_confirmed_link=confirmed_link)
    elif space_receipt_ref and (shared_candidate_id or quiet_video_reply or 'recall_span' in gap or 'recall_lesson_record_id' in gap):
        gap['space_receipt_ref'] = space_receipt_ref
    if direct_qq_video_reply and qq_discussion_ref and qq_recall_ref and not shared_candidate_id:
        gap.update(qq_discussion_ref=qq_discussion_ref, direct_qq_video_reply=True)
    elif qq_discussion_ref and (shared_candidate_id or (qq_recall_ref and 'recall_span' in gap)):
        gap['qq_discussion_ref'] = qq_discussion_ref
    with store.transaction('subject.conversation_retained') as tx:
        return records.create(tx, kind='RELATIONSHIP_EVENT', scope=scope, target_id=topic,
            payload={'person_kind':'CONVERSATION_EXCHANGE','entity_id': entity_id, 'topic': topic, 'user_memory_id': user_memory_id,
                     'recipient_context': recipient_context.model_dump(mode='json') if recipient_context is not None else None,
                     'user_statement': statement, **gap,
                     **({'shared_candidate_id': shared_candidate_id} if shared_candidate_id else {}),
                     **({'quiet_video_reply': True} if quiet_video_reply else {}),
                     'assistant_utterance': text, 'epistemic_status': 'REPORTED_SPEECH_NOT_WORLD_TRUTH',
                     'judgment': cycle.judgment.stance, 'as_of_us': store.clock.utc_now_us(),
                     **({'render_memory_refs': render_memory_refs} if render_memory_refs is not None else {})},
            memories=tuple(dict.fromkeys((user_memory_id, *source_memory_ids))),
            records=(cycle.record_id, shared_candidate_id) if shared_candidate_id else (cycle.record_id,))


def dialogue_fragments(text):
    return {part for word in re.findall(r'[^\W_]+', text.casefold())
            for part in ([word] if word.isascii() and len(word) > 2 else
                         [word[i:i+2] for i in range(len(word)-1)])}


def _related_questions(store, scope, topic, audience, focus, recent, allowed):
    """Recover only a user's own supported correction hints outside recent speech."""
    known = {r['record_id'] for r in recent}
    candidates = rows(store, 'CONVERSATION_EXCHANGE', scope, ('PROJECT',), target=topic,
                      exchange_audience=audience, linked_questions=True, limit=8)
    related = {r['payload']['user_memory_id']: r for r in candidates
               if r['record_id'] not in known and focus & dialogue_fragments(r['payload']['user_statement'])}
    if not related:
        return ()
    questions = {mid: r['payload']['recall_span'] for mid, r in related.items()}
    links = _current_note_links(store, scope, questions) or ()
    supported = {q for q, note, _ in links if allowed is None or allowed(note)}
    return tuple(r for mid, r in related.items() if mid in supported)


def project(store, *, entity_id, scope, privacy, topic=None, query_terms=(), exchange_audience=None, dialogue_support=None, dialogue_focus=None, dialogue_source_allowed=None):
    """Rebuild the self from existing authority; no serialized second self."""
    from .subject.projections import project_self
    from .relational.projections import self_narrative
    from .relational.bootstrap import anchor_view
    from .revision import state_token
    token = state_token(store)
    living, personality, relationship = project_self(store, entity_id=entity_id, scope=scope, privacy_classes=privacy)
    anchor = anchor_view(store, entity_id, scope=scope, privacy_classes=privacy)
    adoption = adopted(store, scope, entity_id, privacy)
    # Significant adopted records are selected independently of dialogue recency.
    terms=tuple(t for t in query_terms if type(t) is str and 2<=len(t)<=64)[:8]
    recent_floor=store.clock.utc_now_us()-48*3_600_000_000
    limit = 96 if terms else 16
    available=rows(store,'CONVERSATION_EXCHANGE',scope,privacy,limit=limit,
                   target=topic,exchange_audience=exchange_audience) if topic else ()
    focus = dialogue_fragments(dialogue_focus) if dialogue_focus else set()
    if (focus and len(available) == limit and 'PROJECT' in privacy and exchange_audience
            and exchange_audience[0] == entity_id and dialogue_support is not None):
        available += _related_questions(store, scope, topic, exchange_audience, focus, available,
                                        dialogue_source_allowed)
    available=tuple(r for r in available if r['payload']['entity_id']==entity_id)
    if dialogue_source_allowed is not None:
        records = RecordService(store)
        available = tuple(r for r in available if all(dialogue_source_allowed(mid)
                          for mid in records.support(r['record_id'])))
    # Only rerank already readable exchanges. The new turn and its fragments
    # never become durable search terms or additional model-visible evidence.
    overlap = {}
    if focus and any(r['payload'].get('recall_span') for r in available):
        shared = {r['record_id']: dialogue_fragments(r['payload']['user_statement']) & focus for r in available}
        # Distinctive shared fragments count more than common question wording.
        from collections import Counter
        frequency = Counter(part for parts in shared.values() for part in parts)
        overlap = {rid: sum(1 / frequency[part] for part in sorted(parts)) for rid, parts in shared.items()}

    def rank(record):
        data=record['payload'];reported=data['user_statement']+'\n'+data['assistant_utterance']
        hits=sum(bool(re.search(re.escape(t),reported,re.IGNORECASE)) for t in terms)
        return (hits,overlap.get(record['record_id'],0),data['as_of_us']>=recent_floor,data['as_of_us'])
    # 48h is a soft relevance feature, never deletion or a hard history cutoff.
    # Matching older speech can outrank unrelated recent chatter. Stable self,
    # relationship and commitment sources still have independent priority.
    exchanges=tuple(sorted(available,key=rank,reverse=True)[:4])
    narrative = self_narrative(store, scope=scope, privacy_classes=privacy, entity_id=entity_id)
    episodes=[]
    for raw in store.db.execute('SELECT e.* FROM experiences e JOIN continuity_records r ON r.record_id=e.record_id WHERE r.scope=? ORDER BY e.created_at_us DESC LIMIT 8',(scope,)):
        head=store.one('continuity_records',raw['record_id'])
        if head['privacy_class'] not in privacy or head['lifecycle']!='ACTIVE' or not RecordService(store).current_support(head['record_id']):continue
        source=RecordService(store).memory.read(raw['result_memory_id'])
        if source['source_provenance']['source_namespace'].startswith('synthetic'):continue
        try:body=json.loads(source['text'])
        except ValueError:body={}
        if body.get('provenance')=='PROJECT_SYNTHETIC':continue
        if source['source_provenance']['source_namespace']=='recorded.conversation.feedback' and body.get('body_storage')!='DEPENDENT_RECORD':continue
        episodes.append({'task_class':raw['task_class'],'outcome':raw['outcome'],'record_id':raw['record_id'],
                         'meaning':'VERIFIED_RECORD_NOT_UNIVERSAL_CAPABILITY','as_of_us':raw['created_at_us']})
    recall={}
    for kind in ('RELATIONSHIP_ROLE','EXPRESSION_PREFERENCE','UNFINISHED_TOPIC'):
        latest=store.db.execute("SELECT * FROM continuity_records WHERE record_kind='ASSERTION' AND scope=? AND target_id=? ORDER BY rowid DESC LIMIT 1",(scope,slot(entity_id,kind))).fetchone()
        status='NOT_RETRIEVED_CAUSE_UNDETERMINED'
        if latest and latest['privacy_class'] in privacy:
            if latest['lifecycle']=='DELETED':status='SOURCE_WITHDRAWN'
            elif not RecordService(store).current_support(latest['record_id']):status='SUPPORT_NOT_CURRENT'
            elif latest['lifecycle']=='ACTIVE':
                decision=RecordService(store).read(latest['record_id'])['payload']['decision']['choice']
                status='REMEMBERED_ADOPTED_CONVENTION' if decision=='ADOPT' else 'EXPLICITLY_WITHDRAWN'
        recall[kind]=status
    records=RecordService(store)
    stable=tuple(dict.fromkeys((*(r['record_id'] for r in adoption),*((anchor.source_record_id,) if anchor else ()))))
    refs=list(stable);mids={m for rid in stable for m in records.support(rid)};omitted=[]
    if len(mids)>32:raise CoreError('STABLE_SELF_SUPPORT_REQUIRES_REVIEW')
    # Keep the complete parent record for withdrawal. A conversation ancestor
    # already bound through it need not consume a separate model citation.
    # Unlinked sources and the statement being quoted always stay explicit.
    lineage=set(dialogue_support or ())
    visible=dict(dialogue_support or ())
    def include(record_ids, direct=(), *, inherited=()):
        linked={mid for rid in record_ids for mid in records.support(rid)}
        exposed=set(direct)|(set(inherited)-linked)
        if dialogue_source_allowed is not None and not all(map(dialogue_source_allowed, linked | exposed)):
            return False
        if dialogue_support is None:
            exposed.update(linked)
        else:
            if len(lineage|linked|exposed)>64:
                return False
            for mid in linked:
                if mid not in visible:
                    source=records.memory.metadata(mid)
                    visible[mid]=(source['privacy_class'] not in privacy or
                                  not is_dialogue_origin(source['source_provenance']))
                if visible[mid]:
                    exposed.add(mid)
        if len(mids|exposed)>32:
            return False
        lineage.update(linked|exposed)
        mids.update(exposed)
        refs.extend(record_ids)
        return True

    keep_current=include(living.source_record_ids,inherited=living.source_memory_ids)
    if not keep_current:omitted.append('CURRENT_SELF_PERSONALITY_NARRATIVE_SOURCE_HORIZON')
    kept_episodes=[]
    for episode in episodes:
        if include((episode['record_id'],)):
            kept_episodes.append(episode)
        else:omitted.append('LIVED_EPISODE_SOURCE_HORIZON')
    kept_exchanges=[]
    for exchange in exchanges:
        if include((exchange['record_id'],),(exchange['payload']['user_memory_id'],)):
            kept_exchanges.append(exchange)
        else:omitted.append('RECENT_EXCHANGE_SOURCE_HORIZON')
    episodes=kept_episodes;exchanges=tuple(kept_exchanges)
    if dialogue_support is not None and 'PROJECT' in privacy:
        questions = {e['payload']['user_memory_id']: e['payload']['recall_span']
                     for e in exchanges if e['payload'].get('recall_prediction_id')}
        if questions:
            links = _current_note_links(store, scope, questions)
            # Never present a rebutted answer as prior evidence. Keep the user's
            # original wording, and leave the historical record intact.
            withheld = set(questions) if links is None else {question for question, _, _ in links}
            exchanges = tuple({**e, 'payload': {**e['payload'], 'assistant_utterance': ''}}
                              if e['payload']['user_memory_id'] in withheld else e for e in exchanges)
    living_body=living.model_dump(mode='json');personality_body=personality.model_dump(mode='json');narrative_body=narrative.model_dump(mode='json')
    if not keep_current:
        living_body={'presence':'DEGRADED','current_activity':'SOURCE_HORIZON_OMITTED','internal':{'confidence':'UNKNOWN'}}
        personality_body={'expression_tendencies':{}}
        relationship={'familiarity':'UNKNOWN','interaction_style':'SOURCE_HORIZON_OMITTED'}
        narrative_body={'entries':[],'coverage':'SOURCE_HORIZON_OMITTED'}
    refs=tuple(dict.fromkeys(refs));mids=tuple(sorted(mids))
    if state_token(store) != token:
        raise CoreError('STALE_PERSON_SELF')
    return {'identity_id': store.identity['identity_id'], 'identity': json.loads(store.identity['body_json']),
            'model_is_resource_not_self': True, 'living': living_body,
            'personality': personality_body, 'relationship': relationship,
            'relationship_anchor': anchor.model_dump(mode='json') if anchor else None,
            'adopted_conventions': [r['payload'] for r in adoption],
            'recent_exchanges': [r['payload'] for r in sorted(exchanges,key=lambda r:(r['payload']['as_of_us'],store.event(r['event_id'])['seq']))],
            'preferred_exchange_memory_ids':tuple(r['payload']['user_memory_id'] for r in exchanges),
            'lookup_hint_ids':tuple(r['payload']['user_memory_id'] for r in exchanges if
                dialogue_focus and r['payload'].get('recall_span') and r['privacy_class']=='PROJECT'),
            'exchange_source_records':{r['payload']['user_memory_id']:r['record_id'] for r in exchanges},
            'recent_selection':{'candidate_window_hours':48,'window_is_hard_limit':False,
                'visible_candidates':len(available),'selected_count':len(exchanges),'query_term_count':len(terms),
                'scope':'EXPLICITLY_RETAINED_REPORTED_SPEECH_NOT_NEW_FACT'},
            'narrative': narrative_body, 'source_record_ids': refs, 'source_memory_ids': mids,
            'stable_source_record_ids':stable,'omitted_sections':tuple(dict.fromkeys(omitted)),
            'recall_status':recall,
            'lived_episodes':episodes,
            'learning_capability':{'mechanism':'BOUNDED_EXPERIENCE_LEARNING','basis':'INSTALLED_SERVICE_NOT_PERSONAL_ACHIEVEMENT','execution_permission':False},
            'memory_access': 'BOUNDED_VISIBLE_SOURCES_ONLY', 'absence_is_not_proof_of_forgetting': True,
            'as_of_us': store.clock.utc_now_us(), 'state_token': token, 'execution_authority': False}


def compact(view, *, query_terms=(), shown=None):
    """Small stable self first; the full read-only view remains inspectable."""
    conventions = [{'kind': item['decision']['proposal']['kind'], 'value': item['decision']['proposal']['value'],
                    'basis': item['confidence'], 'as_of_us': item['as_of_us']} for item in view['adopted_conventions']]
    living=view['living']
    preferred=view.get('preferred_exchange_memory_ids',())[:2]
    selected=[r for r in view['recent_exchanges'] if r['user_memory_id'] in preferred] if preferred else view['recent_exchanges'][-2:]
    terms=tuple(t for t in query_terms if type(t) is str and 2<=len(t)<=64)[:8]
    excerpts=[]
    for record in selected:
        item={k:record[k] for k in ('epistemic_status','as_of_us')};spans={}
        cue_span = record.get('recall_span') if record['user_memory_id'] in view.get('lookup_hint_ids', ()) else None
        if cue_span:
            start, end = cue_span
            item['prior_lookup_cue'] = record['user_statement'][start:end]
        # Only reference the same exchange when both sides are present in full.
        if (shown and shown.get((record['user_memory_id'],'USER'))==record['user_statement']
                and shown.get((record['user_memory_id'],'ASSISTANT'))==record['assistant_utterance']):
            excerpts.append({**item,'user_memory_id':record['user_memory_id'],'in_recent_turns':True})
            continue
        for key in ('user_statement','assistant_utterance'):
            original=record[key];start=0
            matches=[m for t in terms if (m:=re.search(re.escape(t),original,re.IGNORECASE))]
            if matches:start=max(0,min(m.start() for m in matches)-96)
            if key == 'user_statement' and cue_span:
                # Keep the exact phrase inside its own verbatim excerpt.
                start = max(cue_span[1] - 384, min(start, cue_span[0]))
            item[key]=original[start:start+384];spans[key]={'start':start,'end':start+len(item[key]),'full_characters':len(original)}
        item['excerpt_ranges']=spans;item['user_memory_id']=record['user_memory_id'];excerpts.append(item)
    return {'identity_id':view['identity_id'],'name':view['identity']['name'],'aliases':view['identity'].get('aliases',()),
            'model_is_resource_not_self':True,'adopted_conventions':conventions,
            'relationship':{k:view['relationship'].get(k) for k in ('familiarity','interaction_style')},
            'primary_user':bool(view['relationship_anchor'] and view['relationship_anchor']['spec']['role_kind']=='PRIMARY_USER'),
            'current_self':{k:living[k] for k in ('presence','current_activity','internal')},
            'traits':{k:v for k,v in view['personality']['expression_tendencies'].items() if v not in {'UNKNOWN','UNESTABLISHED'}},
            'recent_exchanges':excerpts,
            'recent_selection':view.get('recent_selection',{}),
            'memory_access':view['memory_access'],'absence_is_not_proof_of_forgetting':True,
            'recall_status':view['recall_status'],
            'omitted_sections':view['omitted_sections'],
            'learning_capability':view['learning_capability'],
            'lived_episodes':view['lived_episodes'][:2],
            'as_of_us':view['as_of_us'],'execution_authority':False}


def stable_core(view):
    value=compact(view)
    keys=('identity_id','name','aliases','model_is_resource_not_self','adopted_conventions','primary_user','recall_status','learning_capability','memory_access','absence_is_not_proof_of_forgetting','execution_authority')
    return {**{k:value[k] for k in keys},'additional_self_context':'OMITTED_FOR_BUDGET_NOT_ABSENT'}


def recall_core(view, *, query_terms=(), shown=None):
    """Retain one relevant verbatim excerpt before optional current-state prose."""
    result=stable_core(view)
    preferred=view.get('preferred_exchange_memory_ids',())[:1]
    detail=compact(view,query_terms=query_terms,shown=shown)
    result['recent_exchanges']=[r for r in detail['recent_exchanges'] if r['user_memory_id'] in preferred]
    result['as_of_us']=view['as_of_us']
    return result
