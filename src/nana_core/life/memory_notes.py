"""Explicit user notes in the original MemoryService, never lived experience.

Called at the single Runtime owner's safe point. User corrections can replace
only this note family, not observations, identity, lessons or legacy archives.
No model call, Grant, execution permission or new memory authority is created.
"""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..contracts import CoreError
from ..storage import digest
from ..continuity.contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType
from ..continuity.memory import MemoryService, is_user_note
from ..continuity.recurrence import EPOCH
from ..migration.archive import SECRET
from ..migration.source_safety import safe_payload


_CALENDAR_DATE = r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)"
_NOTE_DATE = re.compile(rf"(?<![0-9]){_CALENDAR_DATE}(?![0-9T])")
_DATE_BEFORE_SAVE = re.compile(r"^\s*(?:(?:那天|当天)\s*)?(?:(?:我|你)\s*)?(?:保存|记下|写下|录入|存下)")
_ENGLISH_SAVE = r"\b(?:sav(?:e|ed)|writ(?:e|ten)|wrote|record(?:ed)?|add(?:ed)?)"
_DATE_AFTER_SAVE = re.compile(_ENGLISH_SAVE + r"\s+on\s*$", re.I)
_SPAN_AFTER_SAVE = re.compile(_ENGLISH_SAVE + r"\s+(from|between)\s*$", re.I)
_RELATIVE_DAY_BEFORE_SAVE = re.compile(r"今天|昨天")
_RELATIVE_DAY_AFTER_SAVE = re.compile(_ENGLISH_SAVE + r"\s+(today|yesterday)\b", re.I)
_DAY_WORD = rf"(?:today|yesterday|今天|昨天|{_CALENDAR_DATE})"
_DAY_SEPARATOR = r"\s*[,，:：—-]\s*"
_DAY_NEGATION = r"(?:not\s+|不是\s*)"
_DAY_AFFIRMATION = r"(?:(?:actually|i mean|make that)(?:\s+|[,，:]\s*)|(?:改成|其实是|是)\s*)?"
_DAY_SUFFIX = r"\s*[.!?。！？]?\s*"
_CONTINUED_DAY = re.compile(
    rf"\s*{_DAY_AFFIRMATION}(?P<day>{_DAY_WORD})"
    rf"(?:{_DAY_SEPARATOR}{_DAY_NEGATION}(?P<excluded>{_DAY_WORD}))?{_DAY_SUFFIX}", re.I,
)
_CONTINUED_DAY_NEGATIVE_FIRST = re.compile(
    rf"\s*{_DAY_NEGATION}(?P<excluded>{_DAY_WORD})"
    rf"(?:{_DAY_SEPARATOR}{_DAY_AFFIRMATION}(?P<day>{_DAY_WORD}))?{_DAY_SUFFIX}", re.I,
)


def _continued_day(text):
    return _CONTINUED_DAY.fullmatch(text) or _CONTINUED_DAY_NEGATIVE_FIRST.fullmatch(text)


def _explicit_recording_span(text, first, last):
    prefix = text[max(0, first.start()-32):first.start()]
    connector = text[first.end():last.start()].strip().lower()
    english = _SPAN_AFTER_SAVE.search(prefix)
    if english:
        return (connector == "and" if english.group(1).lower() == "between"
                else connector in {"to", "through"})
    suffix = text[last.end():last.end()+24].lstrip().removeprefix("期间")
    return (connector in {"到", "至"} and prefix.rstrip().endswith(("从", "在"))
            and _DATE_BEFORE_SAVE.match(suffix) is not None)


def _relative_recording_offsets(text):
    offsets = {
        1 if match.group() == "昨天" else 0
        for match in _RELATIVE_DAY_BEFORE_SAVE.finditer(text)
        if _DATE_BEFORE_SAVE.match(text[match.end():match.end()+24])
    }
    offsets.update(1 if match.group(1).lower() == "yesterday" else 0
                   for match in _RELATIVE_DAY_AFTER_SAVE.finditer(text))
    return offsets


def _date_fields(text):
    return tuple(map(int, re.findall(r"[0-9]+", text)))


def _continued_date_fields(word, today):
    if _NOTE_DATE.fullmatch(word):
        return _date_fields(word)
    day = today - timedelta(days=word.lower() in {"yesterday", "昨天"})
    return day.year, day.month, day.day


def note_recording_window(text, timezone, *, observed_at_us=None, continuation=False):
    """Resolve an explicit recording date or inclusive span to a UTC interval."""
    matches = [(match, _date_fields(match.group())) for match in _NOTE_DATE.finditer(text)]
    if len(matches) == 2 and _explicit_recording_span(text, matches[0][0], matches[1][0]):
        first, last = matches[0][1], matches[1][1]
    else:
        dates = {fields for match, fields in matches
                 if _DATE_BEFORE_SAVE.match(text[match.end():match.end()+24])
                 or _DATE_AFTER_SAVE.search(text[max(0, match.start()-32):match.start()])}
        if observed_at_us is not None:
            offsets = _relative_recording_offsets(text)
            fragment = None
            if not dates and not offsets and continuation:
                fragment = _continued_day(text)
            if offsets or fragment:
                try:
                    observed = EPOCH + timedelta(microseconds=observed_at_us)
                    today = observed.astimezone(ZoneInfo(timezone)).date()
                    if fragment:
                        day, excluded = fragment.group("day", "excluded")
                        if day is None:
                            return (0, 0)
                        fields = _continued_date_fields(day, today)
                        if excluded and fields == _continued_date_fields(excluded, today):
                            return (0, 0)
                        dates.add(fields)
                    else:
                        for offset in offsets:
                            recording_day = today - timedelta(days=offset)
                            dates.add((recording_day.year, recording_day.month, recording_day.day))
                except (ValueError, OverflowError):
                    return (0, 0)
        if not dates:
            return None
        if len(dates) > 1:
            return (0, 0)
        first = last = next(iter(dates))
    if first > last:
        return (0, 0)
    try:
        zone = ZoneInfo(timezone)
        start = datetime(*first, tzinfo=zone)
        end = datetime(*last, tzinfo=zone) + timedelta(days=1)
        microsecond = timedelta(microseconds=1)
        return (start - EPOCH) // microsecond, (end - EPOCH) // microsecond
    except (ValueError, OverflowError):
        return (0, 0)


def screen(text):
    if SECRET.search(text.encode()):
        raise CoreError("MEMORY_NOTE_CREDENTIAL_DENIED")
    try:
        safe_payload(text)
    except CoreError:
        raise CoreError("MEMORY_NOTE_CREDENTIAL_DENIED") from None


def general_recall_cue(terms, statement):
    # A date may describe the event OR the recording. Do not guess which
    # one the speaker meant when turning a miss into reusable feedback.
    if (not terms or _NOTE_DATE.search(statement)
            or re.search(r"\b(?:today|yesterday)\b|今天|昨天", statement, re.I)):
        return None
    # Segmentation may vary. Never infer missing words, reorder fragments
    # or join qualifiers from separate parts of a conversation.
    cue = ''.join(terms)
    if len(terms) > 1:
        if cue not in statement or any(statement.find(t) != statement.rfind(t) for t in terms):
            return None
    try:
        _screen_cue(cue)
    except CoreError:
        return None
    return cue


def _recording_question_parts(statement, earlier):
    """Recover an intact question after a separate, already resolved recording day."""
    parts = (*earlier, statement) if earlier else re.split(r"[,，:：]", statement, maxsplit=1)
    if not 2 <= len(parts) <= 4:
        return None
    prefix = parts[0].strip()
    day = re.match(rf"(?:今天|昨天|{_CALENDAR_DATE})", prefix)
    if day:
        if not _DATE_BEFORE_SAVE.fullmatch(prefix[day.end():].removesuffix("的")):
            return None
    elif not re.fullmatch(rf"{_ENGLISH_SAVE}\s+(?:today|yesterday|on\s+{_CALENDAR_DATE})", prefix, re.I):
        return None
    # The recording window was resolved in receipt order. Remove only
    # complete date edits recognized by that same parser, never other turns.
    question = parts[1:]
    while len(question) > 1:
        edit = _continued_day(question[0])
        if not edit or not edit.group("day"):
            break
        question = question[1:]
    return tuple(question) if len(question) > 1 else (question[0].strip(),)


def unhinted_question(statement, earlier, *, dated):
    """Keep only intact wording after the recording window has been resolved."""
    if dated:
        parts = _recording_question_parts(statement, earlier)
        if not parts or (len(parts) == 1 and _continued_day(parts[0])):
            return ()
    else:
        parts = (*earlier, statement)
    joined = ''.join(parts)
    return parts if general_recall_cue((joined,), joined) else ()


def standalone_work_title(text):
    return bool(re.fullmatch(r"《[^《》]+》", text))


def revised_note_question(statement, earlier, *, dated=False):
    """Return active wording only. A multi-message join stays read-only."""
    trailing = statement.rstrip().endswith(("?", "？"))
    if not trailing and earlier and not dated:
        from ..continuity.retrieval_growth import role_edit_clause
        from .surfaces import _SCENE_EDIT, edited_work_question, pending_question_change
        if _SCENE_EDIT.fullmatch(statement):
            active, _ = edited_work_question((statement, *reversed(earlier)))
            return active if active and general_recall_cue(active, active[0]) else ()
        if role_edit_clause(statement):
            parts = (*earlier, statement)
            full = ''.join(parts)
            # Keep the actual message break for G. No reconstructed wording
            # can become a literal hint or a new correction receipt.
            return parts if (len(parts) == 2 and pending_question_change(parts[::-1])
                             and general_recall_cue((full,), full)) else ()
    if not trailing and (not earlier or not statement.endswith(('》', '的'))):
        return ()
    if dated:
        parts = _recording_question_parts(statement, earlier)
        if not parts:
            return ()
        earlier = parts[:-1]
    else:
        parts = (*earlier, statement)
    full = ''.join(parts)
    if full.count('《') < 2 and not (len(parts) >= 2 and '《' in full and statement.endswith('的')):
        return ()
    if not general_recall_cue((full,), full):
        return ()
    from .surfaces import _WORK_EDIT, single_work_title, work_request_fragments
    if not trailing:
        from .surfaces import edited_work_question, pending_question_change
        if pending_question_change(parts[::-1]):
            active, _ = edited_work_question(parts[::-1])
            return active if active and general_recall_cue(active, active[0]) else ()
        # An unanswered question may arrive first. The final message must
        # only correct the preceding title. Preserve every role and leave
        # the original question intact for the qualified method to check.
        from ..continuity.retrieval_growth import _OPENING_QUESTION
        edit = _WORK_EDIT.match(statement)
        if (len(parts) < 3 or not _OPENING_QUESTION.fullmatch(parts[0])
                or not edit or not standalone_work_title(statement[edit.end():])):
            return ()
    # Discard an intermediate title only when it is a complete correction
    # of the adjacent work and immediately superseded by another edit.
    if full.count('《') > 2:
        start = next(i for i, part in enumerate(parts) if '《' in part)
        end = start + full.count('《') - 1
        if (end >= len(parts) or not single_work_title((parts[start],))
                or not _WORK_EDIT.match(parts[end]) or not single_work_title((parts[end],))):
            return ()
        for part in parts[start + 1:end]:
            edit = _WORK_EDIT.match(part)
            if not edit or not standalone_work_title(part[edit.end():]) or not single_work_title((part,)):
                return ()
        parts = (*parts[:start + 1], *parts[end:])
        earlier = parts[:-1]
    live = work_request_fragments(parts[::-1])
    if earlier and standalone_work_title(earlier[0]):
        if len(live) != len(parts) - 1:
            return ()
    elif earlier:
        # Replace only the adjacent title. The question may follow the
        # edit in that same message. Preserve the old clause's suffix
        # before any continuation and let the whole-question rule check it.
        index = len(parts) - len(live)
        body = full.rstrip()[:-1] if trailing else full[len(parts[0]):]
        if (not index or not live[-1].startswith('《')
                or not single_work_title((parts[index - 1],))
                or any(mark in body for mark in '？?！!')
                or ('。' in full and (full.count('。') != 1 or index != len(parts) - 1
                                     or '》。' not in live[-1]))):
            return ()
        left, _, rest = parts[index - 1].partition('《')
        title, _, continuation = live[-1].partition('》')
        suffix = rest.partition('》')[2]
        revised = left + title + '》' + suffix
        # A trailing qualifier in the original message must never fuse
        # with a partial name in the new one.
        merged = (continuation, revised) if suffix and continuation else (revised + continuation,)
        live = (*live[:-1], *merged, *reversed(parts[:index - 1]))
    title = single_work_title(live)
    if not title or live == parts[::-1]:
        return ()
    active = live[::-1]
    joined = ''.join(active)
    return active if general_recall_cue((joined,), joined) else ()


def explicit_note_terms(terms, statement, *, earlier=()):
    """Use whole fields in this pending question, preserving every original hint."""
    if not 1 <= len(terms) <= 2 or len(earlier) > 3 or len(statement) + sum(map(len, earlier)) > 64:
        return terms
    # The interpreter may have kept only a person. One explicitly
    # delimited work in the same question can narrow that search. Keep
    # adjacent topic phrases on their original confirmed-link path.
    if not earlier and len(terms) == 1 and statement.count("《") == statement.count("》") == 1:
        title = re.search(r"《([^《》]+)》", statement)
        hint = terms[0]
        if title and all(re.fullmatch(r"[^\W_]{2,}(?: [^\W_]{2,})*", s) for s in (title[1], hint)):
            values = (title[1], hint)
            clauses = re.split(r"[,，;；、]", statement)
            if (all(any(value in part for value in values) for part in clauses)
                    and (not hint.isascii() or re.search(rf"\b{re.escape(hint)}\b", statement))
                    and segmented_recall_question(values, statement)):
                start = statement.index(hint)
                left, right = sorted(((title.start(), title.end()), (start, start + len(hint))))
                # In title-first wording the closing mark can be the only
                # separator. Require the entire possessive, never a name prefix.
                from .surfaces import work_owner_label
                from ..continuity.open_agency.world import nfkc_casefold
                if title.end() == start and work_owner_label((statement,)) == nfkc_casefold(hint):
                    return values
                if (any(c.isalnum() for c in statement[left[1]:right[0]])
                        and any(c.isalnum() for c in statement[right[1]:])):
                    return values
    # Split each message independently. A break can separate fields or
    # sit next to a pasted comma, but must never complete a word or label.
    parts = []
    for index, fragment in enumerate((*earlier, statement)):
        fields = re.split(r"[,，;；、]", fragment)
        if index and not fields[0]:
            fields.pop(0)
        if index < len(earlier) and fields and not fields[-1]:
            fields.pop()
        if not fields or not all(fields):
            return terms
        parts.extend(fields)
    if not 3 <= len(parts) <= 4 or not parts[-1].strip():
        return terms
    # A speaker can ask first or between two qualifications. Keep
    # the original clause order for G. Only recover the explicit values.
    field_pattern = r" *([^\W_是]+(?: [^\W_是]+)*) *[:：是] *([^\W_是]+(?: [^\W_是]+)*) *"
    qualifiers = parts[:-1]
    if parts[-1].endswith(("?", "？")) and re.fullmatch(field_pattern, parts[-1][:-1]):
        questions = [i for i, part in enumerate(qualifiers) if not re.search("[:：是]", part)]
        if len(questions) == 1 and re.fullmatch(r" *[^\W_]{2,}(?: [^\W_]+)* *", parts[questions[0]]):
            qualifiers = [v for i, v in enumerate(qualifiers) if i != questions[0]] + [parts[-1][:-1]]
        elif re.search("[:：]", parts[-1]):
            return terms
    elif re.search("[:：]", parts[-1]):
        return terms
    fields = {}
    for part in qualifiers:
        match = re.fullmatch(field_pattern, part)
        if not match or match[1].endswith(("不", "非")) or match[1].casefold() in fields:
            return terms
        fields[match[1].casefold()] = match[2]
    values = tuple(fields.values())
    if (not set(terms) < set(values) or len({v.casefold() for v in values}) != len(values)
            or not (role_lookup(values, statement, earlier=earlier, dated=False)[0]
                    if earlier else segmented_recall_question(values, statement))):
        return terms
    return values


def field_question_cue(term, statement):
    """Keep a sparse hint attached to its full, single-message role question."""
    if not general_recall_cue((statement,), statement):
        return None
    clauses = re.split(r"[,，;；、]", statement)
    if statement.count(term) != 1:
        # Two clauses may contain the same hint at different lengths.
        # Only the full question is a unique feedback span. The hint
        # itself cannot assign either role or authorize a prediction.
        if (len(clauses) == 4 and clauses[-1].endswith(('?', '？')) and term not in clauses[-1]
                and len([c for c in clauses[:-1] if re.fullmatch(r"[^\W_]*《[^\W_]+》[^\W_]*", c)
                         and term not in c]) == 1
                and len({c for c in clauses[:-1] if c.isalnum() and c != term and c.count(term) == 1}) == 2):
            return statement
        return None
    if (len(clauses) == 4 and clauses[-1].endswith(('?', '？'))
            and all(part.isalnum() and len(part) >= 3 for part in clauses[:-1])
            and any(part != term and part.endswith(term) for part in clauses[:-1])):
        return statement
    return None


def role_lookup(terms, statement, *, earlier, dated, field_hint=False):
    """A join with an unhinted clause needs independent proof of every boundary."""
    if dated:
        parts = _recording_question_parts(statement, earlier)
        if not parts:
            return None, False, ()
        *earlier, statement = parts
        if not earlier and len(terms) > 1:
            return segmented_recall_question(terms, statement), False, ()
    fragments = (*earlier, statement) if earlier else ()
    whole = role_recall_question(terms, statement, earlier=earlier)
    if not whole and field_hint and len(terms) == 1 and 2 <= len(fragments) <= 4:
        joined = ''.join(fragments)
        if len(joined) <= 64 and joined.count(terms[0]) > 1 and any(terms[0] in p for p in fragments):
            # Only a qualified frame with intact boundaries can use this
            # read-only hint. Keep the ordinary unique-span rule for feedback.
            return general_recall_cue((joined,), joined), True, fragments
    if whole or not earlier or len(earlier) > 3 or len(terms) < 2:
        return whole, False, fragments
    # The number of ranked words can exceed the number of fields.
    # Require G to verify each break and each complete field below.
    if any(not any(t in part for part in fragments) for t in terms):
        return None, False, ()
    return segmented_recall_question(terms, ''.join(fragments)), True, fragments


def role_recall_question(terms, statement, *, earlier):
    """Read-only lookup across unanswered messages. Never turn a join into a label."""
    if not earlier:
        return general_recall_cue((statement,), statement)
    fragments = (*earlier, statement)
    # Only the final question may stand alone. G must still match the
    # complete learned ending, including any punctuation the speaker kept.
    if len(fragments) > 4 or sum(map(len, fragments)) > 64:
        return None
    if len(terms) == 1:
        # Preserve one intact hint. The qualified rule must establish
        # its role and the missing field boundaries.
        whole = ''.join(fragments)
        hint, = terms
        if whole.count(hint) != 1 or not any(hint in part for part in fragments):
            return None
        return general_recall_cue((whole,), whole)
    if any(not any(t in part for t in terms) for part in earlier):
        return None
    if any(not any(re.sub(r"[^\w]+$", "", left).endswith(t) or right.startswith(t) for t in terms)
           for left, right in zip(fragments, fragments[1:])):
        return None
    return segmented_recall_question(terms, ''.join(fragments))


def segmented_recall_question(terms, statement):
    """Use the intact question when separate field hints lose the relation."""
    if not 2 <= len(terms) <= 8 or not general_recall_cue((statement,), statement):
        return None
    spans = []
    for term in terms:
        start = statement.find(term)
        if len(term) < 2 or start < 0 or start != statement.rfind(term):
            return None
        spans.append((start, start + len(term)))
    spans.sort()
    # A learned role form also requires a literal anchor between fields.
    if any(left[1] >= right[0] for left, right in zip(spans, spans[1:])):
        return None
    return statement


def _screen_cue(cue):
    if (type(cue) is not str or not 2 <= len(cue) <= 64
            or not cue.isprintable() or cue != cue.strip()):
        raise CoreError("MEMORY_NOTE_RECALL_CUE_INVALID")
    screen(cue)


def validate_recall_cue(cue, text, privacy):
    title, _, body = text.partition("\n")
    if privacy != "PROJECT" or not body.strip() or not 2 <= len(title.strip()) <= 64:
        raise CoreError("MEMORY_NOTE_RECALL_CUE_INVALID")
    _screen_cue(cue)


def correction_receipts(store, scope, question_id):
    """Both owner paths support their receipt with the same retained input."""
    # Include retired rows. Erasure must never reopen a single-use correction.
    return store.db.execute(
        "SELECT r.record_id, r.target_id FROM record_dependencies d "
        "JOIN continuity_records r ON r.record_id=d.record_id "
        "WHERE d.parent_kind='MEMORY' AND d.parent_id=? AND d.relation_kind='SUPPORT' "
        "AND r.scope=? AND r.privacy_class='PROJECT' AND r.record_kind='RUNTIME_WORK' "
        "AND r.target_id LIKE 'user-note-request:%' LIMIT 2", (question_id, scope)).fetchall()


def retained_lesson_reply(records, binding, lesson, allowed):
    """Require a current reply from this surface and its own audience proof."""
    rows = records.store.db.execute("""
        SELECT h.record_id,json_extract(CAST(a.payload AS TEXT),'$.user_memory_id'),
               json_extract(CAST(a.payload AS TEXT),'$.space_receipt_ref')
          FROM record_dependencies p
          JOIN record_dependencies d ON d.parent_id=p.record_id
          JOIN continuity_records h ON h.record_id=d.record_id
          JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
         WHERE p.parent_kind='RECORD' AND p.parent_id=? AND p.relation_kind='SUPPORT'
           AND d.parent_kind='RECORD' AND d.relation_kind='SUPPORT'
           AND h.record_kind='RELATIONSHIP_EVENT' AND h.lifecycle='ACTIVE'
           AND h.scope=? AND h.privacy_class='PROJECT'
           AND json_extract(CAST(a.payload AS TEXT),'$.recall_lesson_record_id')=?
           AND json_extract(CAST(a.payload AS TEXT),'$.judgment')='WATCH'
           AND json_extract(CAST(a.payload AS TEXT),'$.recipient_context.binding_id')=?
           AND (json_type(CAST(a.payload AS TEXT),'$.space_receipt_ref')='text'
                OR json_type(CAST(a.payload AS TEXT),'$.qq_recall_ref')='text'
                OR json_type(CAST(a.payload AS TEXT),'$.qq_withdrawal_ref')='text')
         ORDER BY h.rowid DESC LIMIT 32""", (lesson, binding.scope, lesson, binding.binding_id))
    # retain_exchange binds the lesson only when the renderer saw C's choice.
    # A subsequent dispute invalidates this proof even before the next review.
    return any(allowed(mid, proof) and records.current_support(rid)
               and not correction_receipts(records.store, binding.scope, mid) for rid, mid, proof in rows)


def _recall_source(runtime, exchange_id, scope, binding, text, target_id, request_id):
    from ..continuity.records import RecordService

    records = RecordService(runtime.store)
    row = records.read(exchange_id)
    data = row["payload"]
    recipient = data.get("recipient_context") or {}
    if (row["record_kind"] != "RELATIONSHIP_EVENT" or row["scope"] != scope
            or row["privacy_class"] != "PROJECT" or data.get("entity_id") != runtime.config.entity_id
            or data.get("person_kind") != "CONVERSATION_EXCHANGE" or data.get("judgment") not in {"ASK", "WATCH"}
            or recipient.get("binding_id") != (binding.binding_id if binding else None)
            or (binding and "PROJECT" not in binding.retention_classes())
            or not data.get("recall_span") or not records.current_support(exchange_id)):
        raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    if data.get("judgment") == "WATCH":
        # A successful-looking transfer can be wrong. Only an explicit pointer
        # to a different existing note can rebut it, never an echo or new text.
        prediction = data.get("recall_prediction_id")
        if (not prediction or prediction not in data.get("render_memory_refs", ())
                or prediction not in records.support(exchange_id) or not target_id or target_id == prediction):
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        head = runtime.store.one("memories", target_id)
        if (not head or head["scope"] != scope or head["privacy_class"] != "PROJECT"
                or head["entity_id"] != runtime.config.entity_id):
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        target = records.memory.read(target_id)
        if not is_user_note(target) or target["text"] != text:
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    mid = data["user_memory_id"]
    source = records.memory.read(mid)
    if (source["entity_id"] != runtime.config.entity_id or source["privacy_class"] != "PROJECT"
            or source["scope"] != scope or source["text"] != data["user_statement"]
            or source["source_provenance"]["source_namespace"] != "recorded.conversation.input"
            or mid not in records.support(exchange_id)):
        raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
    if data.get("qq_recall_ref"):
        prior = correction_receipts(runtime.store, scope, mid)
        if prior and (len(prior) != 1 or prior[0][1] != "user-note-request:" + digest(request_id)
                      or not records.current_support(prior[0][0])):
            raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
    start, end = data["recall_span"]
    statement = source["text"]
    hint = statement[start:end]
    validate_recall_cue(hint, text, "PROJECT")
    proof = {"recall_question_id": mid, "recall_span": [start, end]}
    # Keep the original link span. Only a new explicit correction can
    # qualify an already retained, single question as role practice.
    if data["judgment"] == "ASK" and general_recall_cue((statement,), statement):
        from ..continuity.retrieval_growth import corrected_heading_question, corrected_role_question
        if corrected_role_question(statement, hint, text):
            proof["role_question"] = True
        elif corrected_heading_question(statement, hint, text):
            proof["heading_question"] = True
    return proof


def save(app, *, text, privacy, request_id, target_id=None, surface_binding_id=None, request_digest=None,
         recall_cue=None, recall_exchange_id=None):
    r = app.runtime
    r.lease.assert_current()
    memory = MemoryService(r.store)
    if type(text) is not str or not 1 <= len(text.strip()) <= 2048 or len(text) > 2048:
        raise CoreError("MEMORY_NOTE_TEXT_BOUND")
    if privacy not in r.config.privacy_classes or privacy not in {"PUBLIC", "PROJECT", "PERSONAL"}:
        raise CoreError("MEMORY_NOTE_PRIVACY_DENIED")
    binding = app.surfaces._binding(surface_binding_id) if surface_binding_id is not None else None
    if binding and privacy not in binding.permitted_privacy:
        raise CoreError("MEMORY_NOTE_PRIVACY_DENIED")
    entity_id = r.config.entity_id
    scope = binding.scope if binding else r.config.scopes[0]
    if privacy == "PERSONAL":
        if (
            binding is None
            or "PERSONAL" not in binding.permitted_privacy
            or not binding.allow_personal_retention
            or not binding.personal_retention_consent_ref
        ):
            raise CoreError("SURFACE_PERSONAL_RETENTION_NOT_AUTHORIZED")
    if type(request_id) is not str or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", request_id):
        raise CoreError("MEMORY_NOTE_REQUEST_REQUIRED")
    if request_digest is not None and (
        type(request_digest) is not str or not re.fullmatch(r"[a-f0-9]{64}", request_digest)
    ):
        raise CoreError("MEMORY_NOTE_REQUEST_REQUIRED")
    if target_id is not None and (type(target_id) is not str or not 1 <= len(target_id) <= 96):
        raise CoreError("MEMORY_NOTE_CORRECTION_TARGET_DENIED")
    screen(text)
    feedback = {}
    if recall_exchange_id is not None:
        if (type(recall_exchange_id) is not str or not request_digest or privacy != "PROJECT"
                or recall_cue is not None):
            raise CoreError("MEMORY_NOTE_RECALL_SOURCE_INVALID")
        feedback = _recall_source(r, recall_exchange_id, scope, binding, text, target_id, request_id)
    if recall_cue is not None:
        feedback = {"recall_cue": recall_cue}
        validate_recall_cue(recall_cue, text, privacy)
        if not request_digest:
            raise CoreError("MEMORY_NOTE_REQUEST_REQUIRED")
    reference = "note:" + digest(request_id)
    old = r.store.db.execute(
        "SELECT * FROM continuity_evidence WHERE source_namespace='recorded.conversation.input' AND source_reference=?",
        (reference,),
    ).fetchone()
    if old:
        if old["state"] == "DELETED":
            raise CoreError("SOURCE_DELETED")
        prior = r.store.db.execute(
            "SELECT memory_id FROM memories WHERE source_evidence_id=? ORDER BY rowid DESC LIMIT 1",
            (old["evidence_id"],),
        ).fetchone()
        if prior:
            header = r.store.one("memories", prior[0])
            if (header["entity_id"], header["scope"], header["privacy_class"]) != (entity_id, scope, privacy):
                raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
            existing = memory.read(prior[0], include_inactive=True)
            if not is_user_note(existing) or (
                existing["entity_id"],
                existing["scope"],
                existing["text"],
                existing["privacy_class"],
                existing["correction_of"],
            ) != (entity_id, scope, text, privacy, target_id):
                raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
            # Do not recreate a superseded/withdrawn result on a duplicate.
            if existing["lifecycle"] != "ACTIVE" or existing["assessment"] != "CURRENT":
                raise CoreError("MEMORY_NOTE_SOURCE_RETIRED")
            return _finish(r, existing["memory_id"], target_id, request_id, request_digest, feedback)
    predicate = "user-note." + digest(reference)
    if target_id is not None:
        header = r.store.one("memories", target_id)
        if not header or (header["entity_id"], header["scope"]) != (entity_id, scope):
            raise CoreError("MEMORY_NOTE_CORRECTION_TARGET_DENIED")
        from ..continuity.memory import PRIVACY_RANK

        if PRIVACY_RANK[privacy] < PRIVACY_RANK[header["privacy_class"]]:
            raise CoreError("MEMORY_NOTE_PRIVACY_DOWNGRADE_DENIED")
        previous = memory.read(target_id)
        if not is_user_note(previous):
            raise CoreError("MEMORY_NOTE_CORRECTION_TARGET_DENIED")
        if feedback and previous["privacy_class"] == privacy and previous["text"] == text:
            # The correction is to our lookup, not the source statement.
            # Rewriting the note would also move it to today's recording window.
            receipt = _finish(r, target_id, previous["correction_of"], request_id, request_digest,
                              {**feedback, "note_unchanged": True})
            if "recall_question_id" in feedback:
                app._omit_corrected_reply(feedback["recall_question_id"])
            return receipt
        predicate = previous["predicate_key"]
    # Linking an existing note issues a receipt without creating note
    # evidence. A retry changed to "create" must fail before capture().
    if request_digest and _note_receipt(r, request_id):
        raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
    now = r.clock.utc_now_us()
    eid = memory.capture(
        EvidenceInput(
            provenance=Provenance(
                domain="CONSENTED_INTERACTION",
                source_namespace="recorded.conversation.input",
                source_reference=reference,
                source_kind="USER_STATEMENT",
            ),
            text=text,
            privacy_class=privacy,
            retention_consent_ref=reference,
            observed_time_us=old["observed_time_us"] if old else now,
            event_time_us=old["event_time_us"] if old else now,
        )
    )
    mid = memory.add(
        MemoryCandidate(
            entity_id=entity_id,
            scope=scope,
            memory_type=MemoryType.SEMANTIC,
            epistemic_kind="STATEMENT",
            source_evidence_id=eid,
            text=text,
            predicate_key=predicate,
            correction_of=target_id,
        )
    )
    return _finish(r, mid, target_id, request_id, request_digest, feedback)


def _note_receipt(runtime, request_id):
    return runtime.store.db.execute(
        "SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' AND target_id=?",
        ("user-note-request:" + digest(request_id),),
    ).fetchone()


def _finish(runtime, mid, target, request_id, request_digest, feedback):
    """A sourced commit proof, not a second ledger or an invented experience.

    It can independently reconcile a lost transport reply. If a crash happens
    before this proof commits, the caller must keep UNKNOWN rather than resend.
    Privacy erases its support/payload, including the request digest, as usual.
    """
    if request_digest is not None:
        from ..continuity.records import RecordService

        records = RecordService(runtime.store)
        key = "user-note-request:" + digest(request_id)
        old = _note_receipt(runtime, request_id)
        payload = {
            "kind": "USER_MEMORY_NOTE_RECEIPT",
            **feedback,
            "request_id": request_id,
            "request_digest": request_digest,
            "memory_id": mid,
            "correction_of": target,
        }
        if old:
            if not records.current_support(old[0]):
                raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
            prior = records.read(old[0])["payload"]
            # An idempotent replay never upgrades an older span-only receipt.
            for flag in ("role_question", "heading_question"):
                if flag not in prior:
                    payload.pop(flag, None)
            if prior != payload:
                raise CoreError("MEMORY_NOTE_REQUEST_CONFLICT")
        else:
            note = records.memory.read(mid)
            with runtime.store.transaction("life.user_note_commit_proof", {"memory_id": mid}) as tx:
                records.create(
                    tx, kind="RUNTIME_WORK", scope=note["scope"], payload=payload, target_id=key,
                    memories=(mid, feedback["recall_question_id"]) if "recall_question_id" in feedback else (mid,),
                )
            if feedback and (growth := getattr(runtime.work, "note_retrieval_growth", None)):
                growth.feedback_saved(note["scope"])
    return _receipt(mid, target, bool(feedback), unchanged=feedback.get("note_unchanged", False))


def _receipt(mid, target, recall_cue=None, *, unchanged=False):
    return {
        "state": "USER_NOTE_SAVED",
        **({"note_unchanged": True} if unchanged else {}),
        **({"recall_feedback": "SAVED_NOT_QUALIFIED"} if recall_cue else {}),
        "memory_id": mid,
        "correction_of": target,
        "provenance": "USER_PROVIDED_NOT_VERIFIED_FACT",
        "nana_lived_experience": False,
        "model_calls": 0,
        "execution_authority": False,
    }
