"""Bounded note-retrieval practice through original MemoryService and G.

No new memory, planner, grant or runtime. The corpus is retained PROJECT/PUBLIC
user statements; a successful lookup does not verify their content as truth.
Core primitives use an independent normalized-substring oracle. Explicit
retrieval corrections can also teach a query-to-title mapping. The original
LearningProblem keeps heldouts out.
"""

import json
import re
import sqlite3
import time
import unicodedata
from difflib import SequenceMatcher

from ..contracts import CoreError
from ..storage import canonical, digest
from .memory import MemoryService, is_user_note, USER_NOTE_QUALIFICATION
from .records import RecordService
from .open_agency.learning import IndependentEvaluator, LearningCase, LearningService, qualification_spec
from .open_agency.world import transform, nfkc_casefold

DOMAIN = "retrieval.notes"
EVALUATOR = "CORE_NOTE_RETRIEVAL_V1"
MAX_NOTES = 16
METHODS = ("IDENTITY", "CASEFOLD", "UNICODE_WORDS", "JOIN")
SCOPE = {"max_notes": MAX_NOTES, "query_shape": "WORDLIKE", "read_only": True}
EXPANDED_MAX_NOTES = 32
EXPANDED_EVALUATOR = "CORE_NOTE_RETRIEVAL_V2"
EXPANDED_SCOPE = {**SCOPE, "max_notes": EXPANDED_MAX_NOTES}
TEXT_EVALUATORS = {16: "CORE_NOTE_RETRIEVAL_TEXT_V1_16", 32: "CORE_NOTE_RETRIEVAL_TEXT_V1_32"}
# Preserve the exact old candidate sets/order for pending and published V1/V2.
# The frozen diverse comparison supplies a preferred candidate, never a lesson.
TEXT_METHODS = ("IDENTITY", "NFKC_CASEFOLD", *METHODS[1:])
CUE_EVALUATORS = {n: f"CORE_NOTE_CUE_V1_{n}" for n in TEXT_EVALUATORS}
QUALIFICATION_SCOPES = {
    **{profile: {"max_notes": limit, "query_shape": "EXPLICIT_CUE", "read_only": True}
       for limit, profile in CUE_EVALUATORS.items()},
    EVALUATOR: SCOPE, EXPANDED_EVALUATOR: EXPANDED_SCOPE,
    **{profile: {"max_notes": limit, "query_shape": "TEXT_2_64", "read_only": True}
       for limit, profile in TEXT_EVALUATORS.items()}}
QUALIFICATION_METHODS = {EVALUATOR: METHODS, EXPANDED_EVALUATOR: METHODS,
    **{profile: TEXT_METHODS for profile in TEXT_EVALUATORS.values()}}
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def snapshot_evaluator(snapshot):
    return snapshot.get('profile') or (EXPANDED_EVALUATOR if snapshot.get('max_notes', MAX_NOTES) == EXPANDED_MAX_NOTES else EVALUATOR)


def word_queries(terms):
    return (
        type(terms) in (list, tuple)
        and 1 <= len(terms) <= 8
        and all(type(t) is str and re.fullmatch(r"\w{2,64}", t) for t in terms)
    )


def query_allowed(profile, terms):
    if type(profile) is not str or profile not in QUALIFICATION_SCOPES:
        return False
    if profile in CUE_EVALUATORS.values() and (not isinstance(terms, (tuple, list)) or len(terms) != 1):
        return False
    if QUALIFICATION_SCOPES[profile]['query_shape'] == 'WORDLIKE':
        return word_queries(terms)
    return (type(terms) in (list, tuple) and 1 <= len(terms) <= 8
            and all(type(term) is str and 2 <= len(term) <= 64 for term in terms))


def _feedback_cue(receipt, statement):
    if receipt.get("role_question") is True or receipt.get("heading_question") is True:
        return statement
    start, end = receipt["recall_span"]
    return statement[start:end]


def _cue_snapshot(store, snapshot):
    """Join only current PROJECT notes to their own explicit, revocable feedback."""
    refs = tuple(n["memory_id"] for n in snapshot["notes"] if n["privacy_class"] == "PROJECT")
    if not refs:
        return None
    records = RecordService(store)
    # Two different questions can name the same note. Freeze the first
    # surviving proof of each association, not the latest alias of the note.
    cues = {}
    # Join on the note itself. A later correction to the lookup can refer to
    # an older note. It has its own request ID, not a new recording date.
    for mid, rid in store.db.execute(
        "SELECT d.parent_id,r.record_id FROM record_dependencies d CROSS JOIN continuity_records r "
        "ON r.record_id=d.record_id JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
        "WHERE d.parent_kind='MEMORY' AND d.parent_id IN (SELECT value FROM json_each(?)) "
        "AND r.record_kind='RUNTIME_WORK' AND r.lifecycle='ACTIVE' AND r.scope=? AND r.privacy_class='PROJECT' "
        "AND r.target_id LIKE 'user-note-request:%' AND "
        "(json_type(CAST(a.payload AS TEXT),'$.recall_cue')='text' OR "
        "json_type(CAST(a.payload AS TEXT),'$.recall_question_id')='text') ORDER BY r.rowid",
        (canonical(refs), snapshot["scope"]),
    ):
        if not records.current_support(rid):
            continue
        body = records.read(rid)["payload"]
        if body.get("kind") == "USER_MEMORY_NOTE_RECEIPT" and body["memory_id"] == mid:
            question = body.get("recall_question_id")
            if question:
                cue = _feedback_cue(body, records.memory.read(question)["text"])
            else:
                cue = body["recall_cue"]
            # An annotation fixes the association and its order, but cannot
            # stand in for a subsequent, explicitly corrected conversation.
            if not cues.get((mid, cue)):
                cues[mid, cue] = question
            # Bound induction work. Never train on a truncated set of corrections.
            if len(cues) > 2 * EXPANDED_MAX_NOTES:
                raise CoreError("NOTE_STRATEGY_SCOPE_BOUND")
    if not cues:
        return None
    titles = {n["memory_id"]: n["text"].partition("\n")[0].strip() for n in snapshot["notes"]}
    # Keep practice bodies available even when a date filter narrows answer
    # candidates. Only the original authorized snapshot owns these strings.
    bodies = {n["memory_id"]: n["text"].partition("\n")[2] for n in snapshot["notes"]
              if n["privacy_class"] == "PROJECT"}
    examples = [(mid, cue, titles[mid]) for mid, cue in cues]
    questions = {key: q for key, q in cues.items() if q}
    rejected, discussions = _question_context(store, records, snapshot["scope"], questions, titles, bodies)
    stamp = digest([snapshot["stamp"], examples, *([rejected] if rejected else [])])
    return {**snapshot, "cues": examples, "cue_bodies": bodies, "questions": questions,
            "rejected": rejected, "question_discussions": discussions, "stamp": stamp,
            "profile": CUE_EVALUATORS[snapshot["max_notes"]]}


def _question_context(store, records, scope, questions, titles, bodies):
    """Recover topics and actual mistaken predictions from the retained exchange."""
    if not questions:
        return {}, {}
    sources = {question: cue for (_, cue), question in questions.items()}
    hits, discussions = {}, {}
    for question, rid in store.db.execute(
        "SELECT d.parent_id,r.record_id FROM record_dependencies d CROSS JOIN continuity_records r "
        "ON r.record_id=d.record_id WHERE d.parent_kind='MEMORY' AND d.relation_kind='SUPPORT' "
        "AND d.parent_id IN (SELECT value FROM json_each(?)) AND r.scope=? AND r.lifecycle='ACTIVE' "
        "AND r.privacy_class='PROJECT' AND r.record_kind='RELATIONSHIP_EVENT'",
        (canonical(tuple(sources)), scope),
    ):
        if not records.current_support(rid):
            continue
        exchange = records.read(rid)["payload"]
        if exchange.get("user_memory_id") != question:
            continue
        if exchange.get("person_kind") == "CONVERSATION_EXCHANGE" and exchange.get("topic"):
            recipient = exchange.get("recipient_context") or {}
            discussions[question] = (exchange["topic"], recipient.get("binding_id"),
                                     recipient.get("platform"), recipient.get("conversation_id"),
                                     exchange.get("qq_discussion_ref"))
        mid = exchange.get("recall_prediction_id")
        if mid in bodies:
            hits[sources[question]] = (mid, titles[mid], exchange["user_statement"])
    return hits, discussions


def _frame(text, cue):
    before, _, after = text.partition(cue)
    return before, after


def _corrected_pair(practice, snapshot):
    return len(practice) == 2 and any(item[:2] in snapshot.get("questions", {}) for item in practice)


def _paired_wording(practice, snapshot):
    """A correction can use a second explicit wording in either order."""
    if (not _corrected_pair(practice, snapshot)
            or any(cue in snapshot.get("rejected", {}) for _, cue, _ in practice)):
        return None
    parts = [_title_part(cue, title, corrected=True) for _, cue, title in practice]
    if not all(parts):
        return None
    (first, a), (second, b) = parts
    if a == b or first == second or first[2:4] != second[2:4]:
        return None
    rule = {"forms": (first, second)}
    if first[4:] != second[4:]:
        # Exchange only observed lengths of complete headings. The legacy
        # four-part encoding can also describe a substring of a heading.
        if (first[:2] == second[:2] or a.count(" ") == b.count(" ")
                or any(_role_heading(title) != value
                       for (_, _, title), (_, value) in zip(practice, parts))):
            return None
        first = (*first[:4], a.count(" ") + 1)
        second = (*second[:4], b.count(" ") + 1)
        rule = {"forms": (first, second, (*first[:4], second[4]), (*second[:4], first[4])),
                "crossed_headings": True}
    if all(_mapped_title(rule, cue) == title for _, cue, title in practice):
        return rule


def _title_delimiters(before, after):
    left, right = before[-1:], after[:1]
    if not (left and unicodedata.category(left) == "Ps"
            or right and unicodedata.category(right) == "Pe"):
        return "", ""
    name = unicodedata.name(left, "") if left else ""
    if name.startswith("LEFT ") and right and unicodedata.name(right, "") == "RIGHT " + name[5:]:
        return left, right


def _wording_candidates(rule, practice):
    """Only cross complete observed phrases around a single grounded heading."""
    if not rule:
        return
    yield rule
    first, second = rule["forms"][:2]
    for (_, cue, title), form in zip(practice, (first, second)):
        value = _role_heading(title)
        if not value or cue != form[0] + value + form[1]:
            return
    styles = [_title_delimiters(*form[:2]) for form in (first, second)]
    if None in styles:
        return
    bare = [(form[0].removesuffix(left), form[1].removeprefix(right))
            for form, (left, right) in zip((first, second), styles)]
    if styles[0] != styles[1]:
        # Keep both marks together, even when one surface omits them.
        if any(sum(ch.isalnum() for ch in left + right) < 2 for left, right in bare):
            return
        swapped = [(left + opening, closing + right)
                   for (left, right), (opening, closing) in zip(bare, reversed(styles))]
        yield from _cross_wording(first, second, swapped, rule, practice)
    if (bare[0][0] == bare[1][0] or bare[0][1] == bare[1][1]
            or not all(any(c.isalnum() for c in phrase) for pair in bare for phrase in pair)):
        return
    # Exchange the question and its context independently. A surface may
    # consistently use one of the two observed title styles for both new
    # phrasings. Freeze each assignment separately before seeing holdouts.
    assignments = [styles]
    if styles[0] != styles[1]:
        assignments.append(styles[::-1])
        assignments.extend((style, style) for style in styles)
    for marks in assignments:
        phrases = [(left + opening, closing + right)
                   for (left, _), (_, right), (opening, closing) in zip(bare, reversed(bare), marks)]
        yield from _cross_wording(first, second, phrases, rule, practice)


def _cross_wording(first, second, phrases, rule, practice):
    # When practice also differed in title length, learn the two new
    # phrasings at observed widths only. Hold out opposite corners of
    # this grid so neither wording nor width alone can qualify it.
    widths = (first, second) if rule.get("crossed_headings") else (first,)
    alternatives = tuple((*phrase, *form[2:]) for phrase in phrases for form in widths)
    crossed = {"forms": (first, second, *alternatives), "crossed_headings": True}
    if len(widths) > 1:
        crossed["role_mixes"] = len(phrases)
    if all(_mapped_title(crossed, cue) == title for _, cue, title in practice):
        yield crossed


_FIELD_WORDS = re.compile(r"[^\W_]{2,}(?: [^\W_]{2,})*")
_NAMED_FIELD = re.compile(rf"({_FIELD_WORDS.pattern})[^\w\s]+ *({_FIELD_WORDS.pattern})")


def _role_heading(title):
    """A complete first line may name the work without a field label."""
    heading = _NAMED_FIELD.fullmatch(title)
    if heading:
        return heading[2]
    return title if _FIELD_WORDS.fullmatch(title) else None


_CLAUSE_MARK = re.compile(r"[,，;；、。] ?")
_OPENING_QUESTION = re.compile(r"[^\W_]+(?: [^\W_]+)*[？?] ?")


def named_role_hint(hint, statement, notes):
    """A named body field alone cannot identify a work in another clause."""
    opening = _OPENING_QUESTION.match(statement)
    if opening:
        if hint in opening[0]:
            return False
        statement = statement[opening.end():]
    clauses = _CLAUSE_MARK.split(statement)
    if len(clauses) >= 4 and not opening:
        # Without an opening, wide layouts need a final question. Its words
        # cannot count as a field or as the interpreter's one hint.
        if not clauses[-1].endswith(('?', '？')) or hint in clauses[-1]:
            return False
        clauses.pop()
    if hint not in statement or not 2 <= len(clauses) <= 8:
        return False
    for note in notes:
        title, _, body = note["text"].partition("\n")
        if not _role_heading(title.strip()):
            continue
        names = [field[2] for line in body.splitlines()
                 if (field := _NAMED_FIELD.fullmatch(line.strip()))]
        if hint not in names:
            continue
        if statement.count(hint) == 1:
            return True
        # This only requests a full layout check. A short name must
        # occur separately from the longer names in this same question.
        longer = [name for name in names if name != hint and hint in name and name in statement]
        if longer and _whole_name_offsets(statement, [hint, *longer]):
            return True
    return False


def corrected_heading_question(statement, hint, note):
    """Use a complete, marked heading in an explicitly corrected ASK."""
    title, _, body = note.partition("\n")
    if _role_heading(title.strip()) != hint or statement.count(hint) != 1:
        return False
    # A single uninterrupted question, not an aside or another named
    # role. The original span remains authoritative for direct recall.
    before, mark, after = statement.partition(f"《{hint}》")
    if not mark or not after.endswith(("?", "？")):
        return False
    # A complete question can end at the title. The bare title and a
    # question mark contain no transferable retrieval wording.
    if not after[:-1] and sum(ch.isalnum() for ch in before) < 2:
        return False
    if not all(word.isalnum() for part in (before, after[:-1]) if part for word in part.split(" ")):
        return False
    return not any(_NAMED_FIELD.fullmatch(line.strip()) for line in body.splitlines())


def corrected_role_question(statement, hint, note):
    """Does the correction itself ground a title, a named role and the retained hint?"""
    title, _, body = note.partition("\n")
    work = _role_heading(title.strip())
    if not work:
        return False
    # Only the confirmed heading may carry a pair of work-title marks.
    # Validate the prose separately and retain both marks in the actual frame.
    marked = statement.endswith(("?", "？"))
    # A final question mark belongs to the full utterance. Strip an
    # opening question only when there are role clauses after it.
    opening = None if marked else _OPENING_QUESTION.match(statement)
    prose = statement[opening.end():] if opening else statement[:-1] if marked else statement
    prose = prose.replace(f"《{work}》", work, 1)
    clauses = _CLAUSE_MARK.split(prose)
    if '。' in prose and (not marked or len(clauses) < 4 or prose.count('。') != 1
                           or clauses[-1] != prose.partition('。')[2].lstrip(' ')):
        return False
    if not all(word.isalnum() for part in clauses for word in part.split(" ")):
        return False
    bound = _role_fields(statement, title.strip(), body, named_only=True, max_fields=8, nested=True)
    if not bound:
        return False
    # Keep the original punctuation. A separate aside cannot become
    # part of the learned wording merely by preceding a real question.
    form, values = bound
    if opening or len(values) > 3 or hint != work or '。' in prose:
        if opening:
            if (len(clauses) < 3 or hint not in values.values()
                    or any(v in opening[0] for v in values.values())):
                return False
        elif len(clauses) >= 4 and marked and not any(v in clauses[-1] for v in values.values()):
            # Ignore only for counting. The original question stays in
            # the practice frame and must also match on later turns.
            clauses.pop()
        elif len(values) > 3:
            return False
        if hint != work and (hint not in values.values() or len(clauses) < 2
                or not any(work in part and hint not in part for part in clauses)):
            return False
        if len(clauses) >= 3 or len(values) > 3:
            # No aside, doubled role, or unnamed value can complete a frame.
            if len(set(values.values())) != len(clauses):
                return False
            for part in clauses:
                # Count only complete fields. _role_fields already required
                # the shorter name to appear independently elsewhere.
                present = [v for v in values.values() if v in part]
                if sum(not any(v != w and v in w for w in present) for v in present) != 1:
                    return False
    # The retained ASK and explicit correction establish the intent. In
    # plain chat without a question mark, require words between the fields
    # and after the last one. A list of names is not a reusable wording.
    if not (marked or opening) and not all(any(ch.isalnum() for ch in part) for part in form["anchors"][1:]):
        return False
    for value in values.values():
        if value.isascii() and not re.search(rf"\b{re.escape(value)}\b", statement):
            return False
    return all(any(value in part for value in values.values()) for part in clauses)


def conflicts_with_corrected_role(original, question, note):
    """A single correction can rule out its answer, never teach a new one."""
    title, _, body = note.partition("\n")
    bound = _role_fields(original, title.strip(), body, named_only=True, max_fields=8)
    if not bound:
        return False
    form, _ = bound
    return (_mapped_title(form, question) == title.strip()
            and not _matches_body(form, question, body))


def _role_form(example, snapshot):
    """Bind complete named fields to their spans in a corrected question."""
    mid, cue, title = example
    if cue in snapshot.get("rejected", {}):
        return None
    body = snapshot["cue_bodies"][mid]
    original = _role_fields(cue, title, body)
    if original or len(_CLAUSE_MARK.findall(cue)) < (3 if _OPENING_QUESTION.match(cue) else 4):
        return original
    # Wider layouts require explicit field names in the corrected note.
    wider = _role_fields(cue, title, body, named_only=True, max_fields=8)
    return wider if wider and len(wider[1]) > 3 else None


def _whole_name_offsets(cue, names):
    """A shorter value needs its own span outside every longer value."""
    if len(set(map(nfkc_casefold, names))) != len(names):
        return None
    offsets, occupied = {}, []
    for value in sorted(names, key=len, reverse=True):
        # Include overlapping occurrences, even inside one word.
        positions = [m.start() for m in re.finditer(r'(?=' + re.escape(value) + ')', cue)
                     if not any(left <= m.start() and m.start() + len(value) <= right
                                for left, right in occupied)]
        if len(positions) != 1:
            return None
        start, = positions
        end = start + len(value)
        if any(start < right and end > left for left, right in occupied):
            return None
        offsets[value] = start
        occupied.append((start, end))
    return offsets


def _role_fields(cue, title, body, *, named_only=False, max_fields=3, nested=False):
    spans = []
    bare_heading = bool(_FIELD_WORDS.fullmatch(title) and title in cue)
    for index, line in enumerate((title, *body.splitlines())):
        line = line.strip()
        # Keep a spoken label in the question frame. A postposed
        # label must belong to the same clause as its complete value.
        offset = 0
        named = _NAMED_FIELD.fullmatch(line)
        if named and named[1] in cue and named[2] in cue:
            label, start = cue.index(named[1]), cue.index(named[2])
            if label != cue.rfind(named[1]):
                return None
            if label >= start:
                end = start + len(named[2])
                if label < end or _CLAUSE_MARK.search(cue, end, label):
                    return None
            offset = named.start(2)
        # Never learn a surname or title fragment as a second role.
        for match in _FIELD_WORDS.finditer(line, offset):
            value = match.group()
            if value == line and value not in cue:
                # An unpunctuated field may use one leading label. It
                # must recur across examples with different whole values.
                label, space, rest = line.partition(" ")
                if space and label not in cue:
                    value = rest
            start = cue.find(value)
            if start < 0:
                continue
            # A plain heading is positional. Its companions must still be
            # exact named body fields, never standalone or unlabeled lines.
            if start != cue.rfind(value) and not (nested and named_only and named and index):
                return None
            if value == line:
                if index != 0 or not bare_heading:
                    return None
            elif (named_only or bare_heading) and (not named or named[2] != value):
                return None
            spans.append((start, index == 0, _frame(line, value), value))
            if len(spans) > max_fields:
                return None
    if len(spans) < 2 or sum(is_title for _, is_title, _, _ in spans) != 1:
        return None
    if nested and any(cue.find(v) != cue.rfind(v) for _, _, _, v in spans):
        offsets = _whole_name_offsets(cue, [v for _, heading, _, v in spans if not heading])
        if not offsets:
            return None
        spans = [(pos if heading else offsets[v], heading, frame, v) for pos, heading, frame, v in spans]
    anchors, labels, values = [], [], {}
    end = 0
    for i, (start, is_title, frame, value) in enumerate(sorted(spans)):
        if (i and start <= end) or (is_title, frame) in values:
            return None  # overlapping, adjacent or repeated fields
        anchors.append(cue[end:start])
        end = start + len(value)
        values[is_title, frame] = value
        if is_title:
            heading = (i, *frame)
        else:
            labels.append((i, *frame))
    anchors.append(cue[end:])
    form = {"anchors": anchors, "heading": heading, "labels": labels}
    widths = tuple(value.count(' ') + 1 for value in values.values())
    if any(width > 1 for width in widths):
        form["word_counts"] = widths
    if _mapped_title(form, cue) == title and _matches_body(form, cue, body):
        return form, values


def _paired_roles(first, second):
    if first and second:
        a, left = first
        b, right = second
        if left.keys() != right.keys():
            return None
        repeated = tuple(i for i, key in enumerate(left) if left[key] == right[key])
        if repeated:
            # A stable name can be a real field, not literal wording. Only
            # accept complete, named roles with a changing work. If the
            # entire team returns, require two independent new teams below.
            if (a['heading'][0] in repeated
                    or any(not heading and (suffix or not (field := _NAMED_FIELD.fullmatch(prefix + value))
                                               or field[2] != value)
                           for (heading, (prefix, suffix)), value in left.items())):
                return None
            return {'forms': (a, b), 'repeated_roles': repeated}
        # Two complete bindings can agree even when both titles and
        # names share characters. A string diff would freeze the common
        # parts as wording. Keep one form, so it has only one reading.
        return a if a == b else {"forms": (a, b)}


def _question_variants(rule, *, edge):
    """Recombine one observed phrase without moving a role or title binding."""
    if not rule:
        return None
    first, second = rule["forms"]
    def phrase(form):
        if edge == "prefix":
            return form["anchors"][0]
        tail = form["anchors"][-1]
        if edge == "tail":
            return tail
        return tail[-1:] if tail.endswith(("?", "？")) else ""

    left, right = phrase(first), phrase(second)
    if left == right:
        return None
    if edge != "mark" and (not all(any(c.isalnum() for c in t) for t in (left, right))
                           or left.rstrip("?？") == right.rstrip("?？")):
        return None

    def swap(form, old, new):
        anchors = list(form["anchors"])
        if edge == "prefix":
            anchors[0] = new
        else:
            anchors[-1] = anchors[-1].removesuffix(old) + new
        return {**form, "anchors": anchors}

    a, b = swap(first, left, right), swap(second, right, left)
    if a["anchors"] == second["anchors"] or b["anchors"] == first["anchors"]:
        return None
    marker = "swapped_prefixes" if edge == "prefix" else "swapped_endings"
    return {"forms": (first, second, a, b), marker: True}


def _reversed_clauses(first, second):
    """Move each whole clause with its binding. Keep the final question mark."""
    def reverse(form):
        if len(form["labels"]) != 1:
            return None
        start, middle, end = form["anchors"]
        split = re.fullmatch(r"([^,，?？]*)([,，] ?)([^,，?？]*)", middle)
        mark = end[-1:] if end.endswith(("?", "？")) else ""
        tail = end.removesuffix(mark)
        if not split or re.search(r"[,，?？]", start + tail):
            return None
        left, separator, right = split.groups()
        if not all(any(c.isalnum() for c in phrase) for phrase in (start + left, right + tail)):
            return None
        heading = form["heading"]
        label, = form["labels"]
        moved = {"anchors": [right, tail + separator + start, left + mark],
                 "heading": (1 - heading[0], *heading[1:]), "labels": [(1 - label[0], *label[1:])]}
        if "word_counts" in form:
            moved["word_counts"] = form["word_counts"][::-1]
        return moved

    a, b = reverse(first), reverse(second)
    if a and b and len({tuple(f["anchors"]) for f in (first, second, a, b)}) == 4:
        return {"forms": (first, second, a, b), "reversed_clauses": True}


def _title_style_variant(first, second):
    """Move an observed pair of delimiters with the title across field orders."""
    def style(form):
        slot = form["heading"][0]
        return _title_delimiters(form["anchors"][slot], form["anchors"][slot + 1])

    def replace(form, old, new):
        slot = form["heading"][0]
        anchors = list(form["anchors"])
        anchors[slot] = anchors[slot].removesuffix(old[0]) + new[0]
        anchors[slot + 1] = new[1] + anchors[slot + 1].removeprefix(old[1])
        # Removing punctuation cannot fuse two fields into a single token.
        if all(anchors[1:-1]):
            return {**form, "anchors": anchors}

    left, right = style(first), style(second)
    if left is None or right is None or left == right:
        return None
    a, b = replace(first, left, right), replace(second, right, left)
    if a and b and a["anchors"] != second["anchors"] and b["anchors"] != first["anchors"]:
        return {"forms": (first, second, a, b), "swapped_title_marks": True}


def _role_width_variant(first, second):
    """Carry complete observed field lengths across word orders, by role."""
    if first["anchors"] == second["anchors"]:
        return None

    def align(form, other):
        # _paired_roles has verified identical heading and label frames.
        sizes = other.get("word_counts", (1,) * (len(other["anchors"]) - 1))
        labels = {(before, after): sizes[i] for i, before, after in other["labels"]}
        fields = {i: labels[before, after] for i, before, after in form["labels"]}
        fields[form["heading"][0]] = sizes[other["heading"][0]]
        return tuple(fields[i] for i in range(len(fields)))

    left, right = align(first, second), align(second, first)
    if left != first.get("word_counts", (1,) * len(left)):
        a = {**first, "word_counts": left}
        b = {**second, "word_counts": right}
        return {"forms": (first, second, a, b),
                "swapped_widths": True}


def _movable_field_rules(first, second):
    """Discover independently named clauses from two differently ordered corrections."""
    from itertools import permutations

    # Keep enumeration limited to one heading and one or two body fields.
    size = 1 + len(first["labels"])
    if size not in (2, 3):
        return None
    anchors = first["anchors"]
    separator = re.match(r"[^\w]+", anchors[1])
    if not separator or any(not a.startswith(separator.group()) for a in anchors[2:-1]):
        return None
    joiner = separator.group()
    names = [anchors[0], *(part[len(joiner):] for part in anchors[1:-1])]
    if any(joiner in name or not re.fullmatch(r"[^\W_]+[^\w]*", name) for name in names):
        return None
    if any(names[i].startswith(names[j]) for i, j in permutations(range(size), 2)):
        return None

    # Keep punctuation with the whole observed question. Never cross
    # one example's field separator with the other example's ending.
    other_separator = re.match(r"[^\w]+", second["anchors"][1])
    if not other_separator:
        return
    styles = tuple(dict.fromkeys(((joiner, anchors[-1]), (other_separator.group(), second["anchors"][-1]))))
    if len(styles) > 1 and any(not s.startswith(j) or not any(c.isalnum() for c in s) for j, s in styles):
        return

    def arrange(order, markers=names, style=styles[0], widths=first.get("word_counts")):
        delimiter, ending = style
        def move(field):
            i, before, after = field
            return order.index(i), before, after

        form = {"anchors": [markers[order[0]], *(delimiter + markers[i] for i in order[1:]), ending],
                "heading": move(first["heading"]), "labels": sorted(map(move, first["labels"]))}
        if widths:
            form["word_counts"] = tuple(widths[i] for i in order)
        return form

    orders = tuple(permutations(range(size)))
    for order in orders[1:]:
        # Align the second example's whole field lengths by role. Do not
        # combine this change with a second vocabulary or punctuation style.
        counts = second.get("word_counts")
        aligned = tuple(counts[order.index(i)] for i in range(size)) if counts else None
        changed = aligned != first.get("word_counts")
        if changed and len(styles) != 1:
            continue
        if arrange(order, style=styles[-1], widths=aligned) != second:
            continue
        unseen = [p for p in orders if p not in (orders[0], order)]
        if not unseen:
            return  # Two fields already exhausted both orders.
        # Move a complete observed question with its punctuation. Each
        # phrasing needs a separate check in a different unseen order.
        variants = [arrange(p, style=s) for s in styles for p in unseen]
        if changed:
            variants.extend(arrange(p, widths=aligned) for p in unseen)
        rule = {"forms": (first, second, *variants), "movable_fields": True}
        if changed:
            # The two unseen checks must cover both observed sets of
            # lengths, in different orders. No per-field hybrids.
            rule["role_mixes"] = 2
        if len(styles) > 1:
            rule["paired_questions"] = True
        # A swap leaves one clause in place. The two independent checks
        # must then move that clause to both remaining positions.
        for i, field in enumerate(order):
            if i == field:
                rule["held_positions"] = tuple(p.index(field) for p in unseen)
        yield rule
        return

    if len(styles) > 1:
        return  # Do not infer independent vocabulary changes at the same time.

    # Align by the corrected note's fields, independent of question order.
    # Compare alternative names separately from changes in punctuation.
    from os.path import commonprefix
    other = second["anchors"]
    if any(not part.startswith(joiner) for part in other[1:-1]):
        return None
    observed = [other[0], *(part[len(joiner):] for part in other[1:-1])]
    if any(joiner in name or not re.fullmatch(r"[^\W_]+[^\w]*", name) for name in observed):
        return None
    for order in orders:
        if any(i == field for i, field in enumerate(order)):
            continue
        aligned = [observed[order.index(i)] for i in range(size)]
        if arrange(order, aligned) != second:
            continue
        # The notes can identify equivalent role names even when the
        # question labels share no stem. Only complete, distinct markers
        # can vary independently. Leave changes of syntax to paired styles.
        alternatives = [tuple(dict.fromkeys(pair)) for pair in zip(names, aligned)]
        markers = [marker for pair in alternatives for marker in pair]
        if (len(markers) > size and all(len(m) >= 2 for m in markers)
                and len({re.search(r"[^\w]*$", m).group() for m in markers}) == 1
                and not any(a.startswith(b) for a, b in permutations(markers, 2))
                and all(not commonprefix(pair) for pair in alternatives if len(pair) == 2)):
            from itertools import product

            # At most six mixed vocabularies and four unseen orders.
            # Product order pairs each mix with its complement in reverse.
            mixes = list(product(*alternatives))[1:-1]
            # For two fields the new evidence is the combination of
            # independently named roles. G still needs complementary
            # mixtures in opposite orders, on different unseen inputs.
            others = [arrange(p, mix) for mix in mixes for p in orders
                      if size == 2 or p not in (orders[0], order)]
            # With one renamed field and two slots, each vocabulary has
            # exactly one unseen order. Both must occur in the holdouts.
            if size == 2 and not mixes:
                crossed = arrange(order, names), arrange(orders[0], aligned)
                yield {"forms": (first, second, *crossed), "movable_fields": True}
                return
            if mixes:
                yield {"forms": (first, second, *others), "movable_fields": True, "role_mixes": len(mixes)}

            if size == 2:
                return

            # Two speakers may each use one vocabulary consistently.
            # Test this narrower rule separately. Its checks cannot license
            # mixing the names, or borrow credit from the mixed trial.
            intact = [arrange(p, style) for style in (names, aligned) for p in orders
                      if p not in (orders[0], order)]
            yield {"forms": (first, second, *intact), "movable_fields": True, "role_mixes": 2}
            return

        if size == 2:
            return
        stems = [commonprefix(pair) for pair in zip(names, aligned)]
        if (any(len(stem) < 2 or not stem.isalnum() for stem in stems)
                or any(stems[i].startswith(stems[j]) for i, j in permutations(range(size), 2))):
            return None
        changes = {(a[len(stem):], b[len(stem):]) for a, b, stem in zip(names, aligned, stems)}
        if len(changes) != 1:
            return None
        # A style is a unit. Never mix markers within an unseen question.
        others = [arrange(p, style) for style in (names, aligned) for p in orders
                  if p not in (orders[0], order)]
        yield {"forms": (first, second, *others), "movable_fields": True, "paired_markers": True}
        return


def _question_edges(separator, question):
    # An initial question is fixed outside all movable roles. Existing
    # trailing questions keep their original string representation.
    if isinstance(question, tuple):
        return question
    # A sentence boundary belongs to the question. Keep it verbatim,
    # without changing the encoding of existing comma-only methods.
    return '', question if question.startswith('。') else separator + question


def _layout_parts(cue, separator, question):
    head, tail = _question_edges(separator, question)
    if not cue.startswith(head) or not cue.endswith(tail):
        return []
    return cue.removeprefix(head).removesuffix(tail).split(separator)


def _clause_separator(anchors):
    marks = [_CLAUSE_MARK.findall(a) for a in anchors]
    opening = _OPENING_QUESTION.match(anchors[0])
    if marks[0] or len(marks[1]) != 1 or len(marks[-1]) != (0 if opening else 1):
        return None
    separator, = marks[1]
    if separator.startswith('。') or any(m != marks[1] for m in marks[2:-1]):
        return None
    if opening or marks[-1] == marks[1] or marks[-1][0].startswith('。'):
        return separator


def _arrange(first, order, separator, before, after, question):
    def move(field):
        return (order.index(field[0]), *field[1:])

    head, tail = _question_edges(separator, question)
    parts = [head + before[order[0]]]
    parts.extend(after[i] + separator + before[j] for i, j in zip(order, order[1:]))
    parts.append(after[order[-1]] + tail)
    form = dict(anchors=parts, heading=move(first['heading']), labels=sorted(map(move, first['labels'])))
    if 'word_counts' in first:
        form['word_counts'] = tuple(first['word_counts'][i] for i in order)
    return form


def _read_layout(rule, cue):
    """Resolve only the presented order. Every field must have one reading."""
    separator = rule['clause_separator']
    before, after, question = rule['layout']
    # Two vocabularies may end in the very same question. A separately
    # tested composition may exchange whole roles, never part of a label.
    matches = []
    styles = [(separator, before, after, question)]
    if 'alternate_style' in rule:
        separator, question = rule['alternate_style']
        before, after = rule.get('alternate_clauses', (before, after))
        styles.append((separator, before, after, question))
    for style, args in enumerate(styles):
        if hit := _layout_match(rule, cue, *args):
            order, form, variant = hit
            matches.append((order, form, (style, variant) if variant else style))
    return matches[0] if len(matches) == 1 else None


def _layout_match(rule, cue, separator, before, after, question):
    parts = _layout_parts(cue, separator, question)
    if len(parts) != len(before):
        return None
    widths = rule['forms'][0].get('word_counts')
    roles = rule.get('combine_roles') or tuple((pair,) for pair in zip(before, after))
    selected = {}
    for part in parts:
        choices = [(i, j) for i, alternatives in enumerate(roles) for j, pair in enumerate(alternatives)
                   if _cue_fields(pair, part, (widths[i],) if widths else None)]
        if len(choices) != 1 or choices[0][0] in selected:
            return None
        i, j = choices[0]
        selected[i] = j
    order = tuple(selected)
    variant = ()
    if rule.get('combine_roles'):
        # Reconstruct anchors in canonical role order before moving them.
        before, after = zip(*(options[selected[i]] for i, options in enumerate(roles)))
        variant = tuple(selected[i] for i, options in enumerate(roles) if len(options) > 1)
    form = _arrange(rule['forms'][0], order, separator, before, after, question)
    values = _cue_fields(form['anchors'], cue, form.get('word_counts'))
    if not values:
        return None
    if rule.get('nested_roles'):
        heading = values[form['heading'][0]]
        names = [values[i] for i, _, _ in form['labels']]
        if (cue.count(heading) != 1 or not _whole_name_offsets(cue, names)
                or not any(a != b and a in b for a in names for b in names)):
            return None
    elif any(cue.count(value) != 1 for value in values):
        return None
    return order, form, variant


def _resolved_forms(rule, cue):
    if 'layout' not in rule:
        return rule['forms']
    resolved = _read_layout(rule, cue)
    return (resolved[1],) if resolved else ()


def _clause_parts(anchors, separator):
    before = [anchors[0]]
    after = []
    for anchor in anchors[1:]:
        if '。' in anchor:
            end, mark, start = anchor.partition('。')
            start = mark + start
        else:
            end, _, start = anchor.partition(separator)
        after.append(end)
        before.append(start)
    question = before.pop()
    if opening := _OPENING_QUESTION.match(before[0]):
        before[0] = before[0][opening.end():]
        question = (opening[0], '')
    return before, after, question


def _aligned_clauses(first, second, observed, separator, before, after, question):
    """Align complete spoken clauses by field identity in the two approved notes."""
    if _clause_separator(second['anchors']) != separator:
        return None
    left, right, ending = _clause_parts(second['anchors'], separator)
    if ending != question:
        return None
    left = [left[observed.index(i)] for i in range(len(before))]
    right = [right[observed.index(i)] for i in range(len(before))]
    title = first['heading'][0]
    if ((before[title], after[title]) != (left[title], right[title])
            or _arrange(first, observed, separator, left, right, question) != second):
        return None
    return left, right


def _opposite_roles(first, second, observed, separator, before, after, question):
    """Match both spoken directions of the same named roles as two intact styles."""
    aligned = _aligned_clauses(first, second, observed, separator, before, after, question)
    if not aligned:
        return None
    left, right = aligned
    for prefix, suffix, other_prefix, other_suffix in ((before, after, left, right),
                                                        (left, right, before, after)):
        if all((name := _FIELD_WORDS.match(label)) and not tail
               and prefix[i].startswith(name[0]) and not suffix[i]
               and not other_prefix[i] and other_suffix[i].endswith(name[0])
               for i, label, tail in first['labels']):
            return left, right


def _bound_clauses(first, second=None):
    """Induce the words on both sides of each role, preserving whole clauses."""
    from itertools import permutations

    size = len(first['labels']) + 1
    if size < 3 and second is not None:
        return None
    anchors = first['anchors']
    # Infer a common clause boundary, including any following space.
    # The question must be separate from the qualifications.
    separator = _clause_separator(anchors)
    if not separator:
        return None
    before, after, question = _clause_parts(anchors, separator)
    head, tail = _question_edges(separator, question)
    if not any(c.isalnum() for c in head + tail):
        return None
    clauses = set(zip(before, after))
    if len(clauses) != size or ('', '') in clauses:
        return None

    def arrange(order):
        return _arrange(first, order, separator, before, after, question)

    if second is None:
        # With just two clauses there is exactly one unseen order.
        # Freeze it now and require independent new values in both orders.
        if size == 2:
            return {"forms": (first, arrange((1, 0))), "fronted_heading": True}
        second = first

    def fields(form):
        labels = [(i, False, left, right) for i, left, right in form['labels']]
        i, left, right = form['heading']
        return [f[1:] for f in sorted([*labels, (i, True, left, right)])]

    original = fields(first)
    observed = tuple(original.index(f) for f in fields(second))
    same_order = observed == tuple(range(size))
    if same_order:
        # The speakers may use different wording without moving fields.
        # Require named roles and let independent rotations check both
        # complete styles before they can guide a future lookup.
        if not all(_FIELD_WORDS.match(label) and not tail for _, label, tail in first['labels']):
            return None
    elif size == 3 and not any(after):
        # Keep the established prefix-only encoding unless the question
        # itself moved. In that case validate both complete frames below.
        if bool(head) == bool(_OPENING_QUESTION.match(second['anchors'][0])):
            return None

    # Preserve the original three-field encoding for an unchanged style.
    # A different ending must travel with its own separator, including
    # when the role is expressed after the name instead of before it.
    same_ending = second['anchors'][0].startswith(head) and second['anchors'][-1].endswith(tail)
    if (head or same_order or size > 3 or not same_ending or (arrange(observed) != second and
            not _opposite_roles(first, second, observed, separator, before, after, question))):
        # Store the two practice frames, never a factorial list of orders.
        # Each named note field must move together with its own wording.
        forms = (first,) if first == second else (first, second)
        rule = dict(forms=forms, movable_fields=True, clause_separator=separator,
                    layout=(before, after, question), observed_order=observed)
        if arrange(observed) == second:
            return rule
        # Reconstruct every anchor from practice before admitting a second
        # style. The later independent examples cannot contribute wording.
        delimiter = _clause_separator(second['anchors'])
        if not delimiter:
            return None
        ending = _clause_parts(second['anchors'], delimiter)[2]
        other_head, other_tail = _question_edges(delimiter, ending)
        if not any(c.isalnum() for c in other_head + other_tail):
            return None
        if _arrange(first, observed, delimiter, before, after, ending) == second:
            return dict(rule, alternate_style=(delimiter, ending))
        # A repeated question requires the role wording itself to
        # distinguish the two complete readings. Partial suffixes do not.
        # Opposite question positions have no shared tail to trim.
        # Require the entire other frame, including all its role markers.
        moved_question = bool(head) != bool(other_head)
        if not moved_question and other_tail != tail and (same_ending or tail.endswith(other_tail)):
            return None
        aligned = _aligned_clauses(first, second, observed, delimiter, before, after, ending)
        if not aligned or len(set(zip(*aligned))) != size:
            return None
        for i, label, suffix in first['labels']:
            if (suffix or not _FIELD_WORDS.match(label)
                    or any(sum(c.isalnum() for c in l[i] + r[i]) < 2
                           for l, r in ((before, after), aligned))):
                return None
        if same_ending or moved_question:
            # A marker cannot describe different people in the two frames.
            owners = dict(zip(zip(before, after), range(size)))
            if any(owners.get(pair, i) != i for i, pair in enumerate(zip(*aligned))):
                return None
        return dict(rule, alternate_style=(delimiter, ending), alternate_clauses=aligned)

    # Preserve whole role clauses in each observed style. Later examples
    # can check the two directions but cannot supply new wording.
    alternatives = [p for p in permutations(range(3)) if p not in ((0, 1, 2), observed)]
    forms = [first, second, *map(arrange, alternatives)]
    rule = dict(movable_fields=True, clause_separator=separator)
    if arrange(observed) != second:
        other = _opposite_roles(first, second, observed, separator, before, after, question)
        if not other:
            return None
        forms.extend(_arrange(first, p, separator, *other, question) for p in alternatives)
        rule['paired_markers'] = True
    rule['forms'] = tuple(forms)
    for i, position in enumerate(observed):
        if i == position:
            rule['held_positions'] = tuple(p.index(i) for p in alternatives)
    return rule


def _role_layout_candidates(layout):
    yield layout
    if 'alternate_clauses' not in layout:
        return
    if isinstance(layout['layout'][2], tuple) != isinstance(layout['alternate_style'][1], tuple):
        # A change of question position is evidence for two intact styles,
        # not for interchanging their individual role phrases.
        return
    base = zip(*layout['layout'][:2])
    alternate = zip(*layout['alternate_clauses'])
    roles = tuple((a,) if a == b else (a, b) for a, b in zip(base, alternate))
    # Each expression must have a unique owner in both practice frames.
    markers = [pair for options in roles for pair in options]
    if len(markers) >= len(roles) + 2 and len(set(markers)) == len(markers):
        yield dict(layout, combine_roles=roles)


def _role_candidates(rule):
    # Keep the older encodings first so already qualified trials replay
    # identically. Only the two practice examples contribute text.
    if rule:
        if rule.get("repeated_roles"):
            layout = _bound_clauses(*rule["forms"])
            if layout and 'layout' in layout:
                yield from _role_layout_candidates(dict(layout, repeated_roles=rule["repeated_roles"]))
            return
        if "forms" not in rule:
            if len(rule["labels"]) <= 2:
                yield rule
            if layout := _bound_clauses(rule, rule):
                yield layout
            return
        if len(rule["forms"][0]["labels"]) > 2:
            if layout := _bound_clauses(*rule["forms"]):
                yield from _role_layout_candidates(layout)
            return
        yield rule
        for edge in ("mark", "tail", "prefix"):
            candidate = _question_variants(rule, edge=edge)
            if candidate:
                yield candidate
        # A speaker's opening and ending may move together. Transfer the
        # pair as a unit around the other example's field order. Keep the
        # intermediate forms out of this hypothesis and its live matches.
        prefix = _question_variants(rule, edge="prefix")
        if prefix:
            outer = _question_variants({"forms": prefix["forms"][2:]}, edge="tail")
            if outer:
                yield {"forms": (*rule["forms"], *outer["forms"][2:]),
                       "swapped_prefixes": True, "swapped_endings": True}

        widths = _role_width_variant(*rule["forms"])
        if widths:
            yield widths
        yield from _movable_field_rules(*rule["forms"])
        clauses = _bound_clauses(*rule["forms"])
        if clauses:
            yield from _role_layout_candidates(clauses)
        marked = _title_style_variant(*rule["forms"])
        if marked:
            yield marked
        reversed_pair = _reversed_clauses(*rule["forms"])
        if reversed_pair:
            yield reversed_pair


def _paired_rules(snapshot):
    # Freeze the first two examples per output shape. A subsequent label
    # can check or refute them, never substitute for one of the pair.
    if not snapshot.get("questions"):
        return
    pairs = {}
    annotations = {}
    for index, example in enumerate(snapshot["cues"]):
        corrected = example[:2] in snapshot["questions"]
        part = _title_part(example[1], example[2], corrected=True)
        role = _role_form(example, snapshot)
        shapes = []
        if role:
            shapes.append(frozenset(role[1]))
        if part:
            shapes.append(part[0][2:])
            if len(part[0]) == 5 and part[0][4] >= 2:
                shapes.append(("multiword", *part[0][2:4]))
            # Preserve existing same-width and multiword practice pairs.
            if _role_heading(example[2]) == part[1]:
                shapes.append((None, *part[0][2:4]))
        for shape in shapes:
            # Keep the first prior annotation per shape. It can seed practice
            # only with a real correction. Other matching labels remain checks.
            if not corrected and shape not in pairs:
                annotations.setdefault(shape, example)
                continue
            pair = pairs.setdefault(shape, [])
            if len(pair) >= 2:
                continue
            pair.append(example)
            if len(pair) == 1 and shape in annotations:
                # Consider the earlier label separately. Keep the original
                # correction-first family reproducible for existing lessons.
                pair = [annotations[shape], example]
            if len(pair) == 2:
                if (isinstance(shape, tuple) and shape[0] is None
                        and sum(" " in _role_heading(item[2]) for item in pair) != 1):
                    continue
                rule = (_paired_roles(_role_form(pair[0], snapshot), role)
                        if isinstance(shape, frozenset) else _paired_wording(pair, snapshot))
                variants = _role_candidates(rule) if isinstance(shape, frozenset) else _wording_candidates(rule, pair)
                for candidate in variants:
                    if (candidate and all(_mapped_title(candidate, item[1]) == item[2] for item in pair)
                            and not any(item is not pair[0] and _mapped_title(candidate, item[1])
                                        for item in snapshot["cues"][:index])):
                        yield _cue_method(candidate), candidate


def _fronted_heading(example, snapshot):
    """Infer both frames from one corrected, delimited heading, before any checks."""
    mid, cue, title = example
    if (mid, cue) not in snapshot.get("questions", {}) or cue in snapshot.get("rejected", {}):
        return None
    value = _role_heading(title)
    body = snapshot.get("cue_bodies", {}).get(mid, "")
    if not value or cue.count(value) != 1 or not cue.endswith(("?", "？")):
        return None
    before, _, after = cue.partition(f"《{value}》")
    # Move only a complete, explicitly marked field. Neither clause can
    # disappear, and the new wording must be independently demonstrated.
    if not after[:-1].isalnum() or title.count(value) != 1:
        return None
    if before and not before.isalnum():
        return None
    if not corrected_heading_question(cue, value, title + "\n" + body):
        # Keep the same named field bound in either order. Both forms
        # are derived exclusively from the retained corrected question.
        first = _role_fields(cue, title, body, named_only=True, max_fields=2)
        heading_index = 1 if before else 0
        if not first or first[0]["heading"][0] != heading_index:
            return None
        if before:
            reordered = f"《{value}》" + before + after
        else:
            # A possessive marks the end of the complete named field.
            # Never guess an insertion point in otherwise free prose.
            owner, marker, tail = after.partition("的")
            if (not marker or "的" in tail or not tail[:-1] or not 2 <= len(owner) <= 8
                    or not owner.isalpha() or first[0]["anchors"] != ["《", "》", marker + tail]):
                return None
            reordered = owner + marker + f"《{value}》" + tail
        other = _role_fields(reordered, title, body, named_only=True, max_fields=2)
        if not other or other[0]["heading"][0] == heading_index or first[1] != other[1]:
            return None
        return {"forms": (first[0], other[0]), "fronted_heading": True}
    if not before:
        return None
    output = (*_frame(title, value), value.count(" ") + 1)
    original = (before + "《", "》" + after, *output)
    moved = ("《", "》" + before + after, *output)
    if _mapped_title(original, cue) == title:
        return {"forms": (original, moved), "fronted_heading": True}


def _fronted_holdouts(forms, gaps, split):
    """Check the input order and novelty without consulting target notes."""
    original, moved = forms
    if not isinstance(original, dict):
        return (_mapped_title(original, gaps[1][1][0]) and
                any(_mapped_title(moved, row[1][0]) for row in gaps[split:]))

    def novel_pair(form, row):
        values = _cue_fields(form["anchors"], row[1][0], form.get("word_counts"))
        pair = set(map(nfkc_casefold, values or ()))
        return pair if len(pair) == 2 and seen.isdisjoint(pair) else None

    seen = set()
    for row in gaps[:split]:
        pair = novel_pair(original, row)
        if not pair:
            return False
        seen.update(pair)
    return any(novel_pair(moved, row) for row in gaps[split:])


def _corrected_layout(example, snapshot):
    """Freeze each spoken clause against one explicitly corrected note."""
    mid, cue, title = example
    if (mid, cue) not in snapshot.get("questions", {}) or cue in snapshot.get("rejected", {}):
        return None
    body = snapshot.get("cue_bodies", {}).get(mid, "")
    bound = _role_fields(cue, title, body, named_only=True, max_fields=8, nested=True)
    if not bound:
        return None
    form, _ = bound
    # The existing layout reader binds whole clauses in the presented
    # order. No later names, field markers or answers enter this frame.
    layout = _bound_clauses(form)
    if layout and layout.get("fronted_heading"):
        if (all(cue.count(value) == 1 for value in bound[1].values())
                and _mapped_title(layout, cue) == title):
            return layout
        return None
    if layout and "layout" in layout and any(cue.find(v) != cue.rfind(v) for v in bound[1].values()):
        # Keep this reader distinct from previously qualified layouts.
        layout = dict(layout, nested_roles=True)
    if layout and "layout" in layout and _mapped_title(layout, cue) == title:
        return dict(layout, single_layout=True)


def _independent_rotations(rule, gaps):
    """Check only input spans. Each position must change in both holdouts."""
    seen = set()
    orders = set()
    for _, terms, *_ in gaps:
        cue, = terms
        reading = _read_layout(rule, cue)
        if not reading:
            return False
        order, form, _ = reading
        values = _cue_fields(form["anchors"], cue, form.get("word_counts"))
        names = set(map(nfkc_casefold, values or ()))
        if len(names) != len(order) or not seen.isdisjoint(names) or order in orders:
            return False
        if len(orders) < 3 and any(a == b for earlier in orders for a, b in zip(earlier, order)):
            return False
        seen.update(names)
        orders.add(order)
    return len(orders) >= 3


def _practice_count(rule):
    return 1 if isinstance(rule, dict) and (rule.get("fronted_heading") or rule.get("single_layout")) else 2


def _practice_rule(practice, snapshot):
    if len(practice) == 1:
        return _fronted_heading(practice[0], snapshot) or _corrected_layout(practice[0], snapshot)
    mapping = induce_title_map(practice, snapshot.get("cue_bodies"))
    if not mapping:
        return None
    frames = []
    for _, cue, _ in practice:
        rejected = snapshot.get("rejected", {}).get(cue)
        if not rejected:
            return mapping
        _, title, question = rejected
        if title.count(cue) != 1 or title == cue:
            return mapping
        frames.append((_frame(title, cue), _frame(question, cue)))
    if len(frames) == 2 and frames[0][0] == frames[1][0]:
        rule = {"instead_of": frames[0], "target": mapping}
        if frames[0][1] != frames[1][1]:
            # Learn only the two observed sides of the cue. G still has
            # to replay the actual held-out questions against their labels.
            rule["alternate_frame"] = frames[1][1]
        return rule
    return mapping


def _matches_rejection(rule, cue, title, question):
    (prefix, suffix), (left, right) = rule["instead_of"]
    if title != prefix + cue + suffix:
        return False
    if "alternate_frame" not in rule:
        return question == left + cue + right
    if not question or question.count(cue) != 1:
        return False
    other_left, other_right = rule["alternate_frame"]
    before, after = _frame(question, cue)
    return before in (left, other_left) and after in (right, other_right)


def _replaces(rule, cue, literal, question):
    return (isinstance(rule, dict) and "instead_of" in rule and len(literal) == 1
            and literal[0]["privacy_class"] == "PROJECT"
            and _matches_rejection(rule, cue, literal[0]["text"].partition("\n")[0].strip(), question))


def _cue_rules(snapshot):
    """Freeze practice pairs chronologically, before looking at later titles."""
    if "cue_rules" not in snapshot:
        rules = {}
        pending = []
        for index, example in enumerate(snapshot["cues"]):
            cue = example[1]
            # Even contradictory later labels are holdouts for the first
            # applicable pattern. Never fit a second rule to those answers.
            if any(_mapped_title(rule, cue) for rule in rules.values()):
                continue
            for i, prior in enumerate(pending):
                rule = _practice_rule((prior, example), snapshot)
                if rule and not any(item is not prior and _mapped_title(rule, item[1])
                                    for item in snapshot["cues"][:index]):
                    rules[_cue_method(rule)] = rule
                    pending.pop(i)
                    break
            else:
                pending.append(example)
        rules.update(_paired_rules(snapshot))
        for index, example in enumerate(snapshot["cues"]):
            rule = _practice_rule((example,), snapshot)
            if rule and not any(_mapped_title(rule, cue) for _, cue, _ in snapshot["cues"][:index]):
                rules[_cue_method(rule)] = rule
        snapshot["cue_rules"] = rules
    return snapshot["cue_rules"]


def _align_examples(first, second):
    """Factor two practice strings into identical anchors and varying fields."""
    anchors = ['']
    fields = []
    for tag, a, b, c, d in SequenceMatcher(None, first, second, autojunk=False).get_opcodes():
        if tag == 'equal':
            anchors[-1] += first[a:b]
        elif tag == 'replace':
            pair = first[a:b], second[c:d]
            if any(len(value) < 2 or not value.isalnum() for value in pair):
                return None
            fields.append(pair)
            anchors.append('')
        else:
            return None
    if 2 <= len(fields) <= 3 and len(set(fields)) == len(fields):
        return anchors, fields


def induce_title_map(practice, bodies=None):
    """Discover field correspondence using only the two practice associations."""
    if len(practice) != 2:
        return None
    simple = _single_title_map(practice)
    if simple:
        return simple
    prompt = _align_examples(practice[0][1], practice[1][1])
    title = _align_examples(practice[0][2], practice[1][2])
    if prompt and title and set(prompt[1]) == set(title[1]):
        positions = tuple(prompt[1].index(pair) for pair in title[1])
        rule = (prompt[0], title[0], positions)
        if all(_mapped_title(rule, cue) == name for _, cue, name in practice):
            return rule


    if not prompt or not bodies:
        return None
    # A question can identify the project in the title and a participant
    # by their role in the body. Infer both from the same practice pair.
    anchors, pairs = prompt
    heading, labels = None, []
    for index, pair in enumerate(pairs):
        contexts = []
        for (mid, _, name), value in zip(practice, pair):
            lines = [name, *bodies.get(mid, "").splitlines()]
            matches = set()
            for i, line in enumerate(lines):
                if line.count(value) == 1:
                    prefix, _, suffix = line.strip().partition(value)
                    if prefix or suffix:
                        matches.add((i == 0, prefix, suffix))
            contexts.append(matches)
        common = contexts[0] & contexts[1]
        if len(common) != 1:
            return None
        is_title, prefix, suffix = common.pop()
        if is_title:
            if heading is not None:
                return None
            heading = (index, prefix, suffix)
        else:
            labels.append((index, prefix, suffix))
    if heading and labels:
        rule = {"anchors": anchors, "heading": heading, "labels": labels}
        if all(_mapped_title(rule, cue) == name and _matches_body(rule, cue, bodies[mid])
               for mid, cue, name in practice):
            return rule


def _title_part(cue, title, *, corrected=False):
    # A named multiword value is one field. A longest substring can
    # otherwise capture a shared space or only the first word of a title.
    heading = _NAMED_FIELD.fullmatch(title)
    # Only the paired path with a real corrected miss may strip prose
    # down to an unlabelled heading. Never promote a fragment of that line.
    bare = corrected and _FIELD_WORDS.fullmatch(title) and title in cue
    if bare or (heading and " " in heading[2]):
        value = title if bare else heading[2]
        if cue.count(value) != 1 or title.count(value) != 1:
            return None
        left, right = _frame(cue, value)
        before, after = _frame(title, value)
        if (not (left or right) or (left, right) == (before, after)
                or re.search(r"[a-zA-Z0-9]$", left) or re.match(r"[a-zA-Z0-9]", right)):
            return None
        if bare and sum(ch.isalnum() for ch in left + right) < 2:
            return None
        return (left, right, before, after, value.count(" ") + 1), value
    match = SequenceMatcher(None, cue, title, autojunk=False).find_longest_match()
    variable = cue[match.a:match.a + match.size]
    if match.size < 2 or not variable.isalnum() or cue.count(variable) != 1 or title.count(variable) != 1:
        return None
    left, _, right = cue.partition(variable)
    before, _, after = title.partition(variable)
    if not (left or right) or not (before or after) or (left, right) == (before, after):
        return None
    return (left, right, before, after), variable


def _single_title_map(practice):
    # Retain the exact original encoding and digest for single-field lessons.
    rules, variables = set(), set()
    for _, cue, title in practice:
        part = _title_part(cue, title)
        if not part:
            return None
        rules.add(part[0])
        variables.add(part[1])
    return rules.pop() if len(rules) == 1 and len(variables) == 2 else None


def _cue_method(rule):
    return "NOTE_MAP_" + digest(rule)[:48] if rule else None


def _cue_fields(anchors, cue, word_counts=None):
    if len(anchors) >= 5 or (len(anchors) == 4 and _CLAUSE_MARK.fullmatch(anchors[1])
                             and anchors[1] in anchors[2]):
        # A prefix-only clause followed by a suffix-only clause has
        # just a comma between the two values. Split the *whole* layout
        # first so that later commas cannot be mistaken for that one.
        separator = _clause_separator(anchors)
        if not separator:
            return None
        before, after, question = _clause_parts(anchors, separator)
        parts = _layout_parts(cue, separator, question)
        if len(parts) != len(before):
            return None
        values = []
        for i, (part, pair) in enumerate(zip(parts, zip(before, after))):
            field = _cue_fields(pair, part, (word_counts[i],) if word_counts else None)
            if not field:
                return None
            values.extend(field)
        return values
    if not cue.startswith(anchors[0]) or not cue.endswith(anchors[-1]):
        return None
    remaining = cue[len(anchors[0]):len(cue)-len(anchors[-1])]
    fields = []
    for anchor in anchors[1:-1]:
        # Multiple splits could exchange two people's roles. Abstain.
        if not anchor or anchor not in remaining or remaining.find(anchor) != remaining.rfind(anchor):
            return None
        value, _, remaining = remaining.partition(anchor)
        fields.append(value)
    fields.append(remaining)
    if word_counts and tuple(v.count(' ') + 1 for v in fields) != tuple(word_counts):
        return None
    if any(len(word) < 2 or not word.isalnum()
           for v in fields for word in (v.split(' ') if word_counts else (v,))):
        return None
    return fields


def _matches_body(rule, cue, body):
    if isinstance(rule, dict) and "instead_of" in rule:
        rule = rule["target"]
    if not isinstance(rule, dict):
        return True
    if "forms" in rule:
        matching = [form for form in _resolved_forms(rule, cue) if _mapped_title(form, cue)]
        return len(matching) == 1 and _matches_body(matching[0], cue, body)
    fields = _cue_fields(rule["anchors"], cue, rule.get("word_counts"))
    if not fields:
        return False
    lines = [line.strip() for line in body.splitlines()]
    for index, prefix, suffix in rule["labels"]:
        hits = [line for line in lines if line.startswith(prefix) and line.endswith(suffix)]
        if hits != [prefix + fields[index] + suffix]:
            return False
    return True


def _mapped_title(rule, cue):
    if isinstance(rule, dict) and "instead_of" in rule:
        rule = rule["target"]
    if isinstance(rule, dict) and "forms" in rule:
        hits = [title for form in _resolved_forms(rule, cue) if (title := _mapped_title(form, cue))]
        return hits[0] if len(hits) == 1 else None
    if isinstance(rule, dict):
        fields = _cue_fields(rule["anchors"], cue, rule.get("word_counts"))
        index, prefix, suffix = rule["heading"]
        return prefix + fields[index] + suffix if fields else None
    if len(rule) == 3:
        anchors, output, positions = rule
        fields = _cue_fields(anchors, cue)
        if not fields:
            return None
        return output[0] + ''.join(fields[p] + suffix for p, suffix in zip(positions, output[1:]))
    if len(rule) == 5:
        left, right, before, after, width = rule
        fields = _cue_fields((left, right), cue, (width,))
        return before + fields[0] + after if fields else None
    left, right, before, after = rule
    if cue.startswith(left) and cue.endswith(right):
        variable = cue[len(left):len(cue)-len(right)]
        if len(variable) >= 2 and variable.isalnum():
            return before + variable + after
    return None


def _allowed_method(profile, method):
    if profile in CUE_EVALUATORS.values():
        return method == "IDENTITY" or bool(re.fullmatch(r"NOTE_MAP_[0-9a-f]{48}", method))
    return method in QUALIFICATION_METHODS.get(profile, ())


def _valid_hypotheses(profile, hypotheses):
    if profile in CUE_EVALUATORS.values():
        return len(hypotheses) == 1 and hypotheses[0] != "IDENTITY" and _allowed_method(profile, hypotheses[0])
    return hypotheses == QUALIFICATION_METHODS[profile][1:]


def _order_holdout_split(rule, candidates):
    """Keep practice frozen and all later inputs chronological, including repeats of a form."""
    if 'layout' in rule:
        first = tuple(range(len(rule['observed_order'])))
        second = rule['observed_order']
        repeated = rule.get('repeated_roles', ())
        same_team = len(repeated) == len(first) - 1
        practice_names = set()
        orders = []
        for index, (_, terms) in enumerate(candidates):
            if index < 2 and not repeated:
                continue
            reading = _read_layout(rule, terms[0])
            if not reading:
                return None
            order, form, style = reading
            names = ()
            if repeated:
                # Only the question spans are visible here. Each recurring
                # role needs a new occupant in both independent partitions.
                fields = _cue_fields(form['anchors'], terms[0], form.get('word_counts'))
                if index < 2:
                    practice_names.update(map(nfkc_casefold, fields))
                    continue
                names = tuple(nfkc_casefold(fields[order.index(role)]) for role in repeated)
                if (not practice_names.isdisjoint(names)
                        or (same_team and len(set(names)) != len(names))):
                    continue
            if order not in (first, second):
                orders.append((index, order, style, names))
        def covers_roles(left, right):
            if len(first) == 3 or first == second:
                # As in held_positions, a role fixed in both practice
                # orders has to move to two different unseen positions.
                return all(len({order.index(role) for order in (first, second, left, right)}) == 3
                           for role in first if first[role] == second[role])
            return all(len(set(column)) > 1 for column in zip(first, second, left, right))

        def covers_wording(style, other):
            if rule.get('combine_roles'):
                # Both held-out questions must mix the two vocabularies.
                # Every varying role must change wording between them.
                return (style[0] != other[0] and len(set(style[1])) > 1
                        and all(a != b for a, b in zip(style[1], other[1])))
            return 'alternate_style' not in rule or style != other

        for i, (index, left, style, names) in enumerate(orders):
            # An unchanged practice position needs independent evidence
            # it can move. Never inspect the answer to choose the split.
            if index < 10 and any(right != left and covers_wording(style, other)
                                  and (set(names).isdisjoint(later_names) if same_team else
                                       all(a != b for a, b in zip(names, later_names)))
                                  and covers_roles(left, right)
                                  for _, right, other, later_names in orders[i + 1:]):
                return index + 1
        return None
    forms = rule["forms"][2:]
    paired = rule.get("paired_markers") or rule.get("paired_questions")
    families = rule.get("role_mixes", 2 if paired else 1)
    width = len(forms) // families
    # Only question shapes are visible here. No note, answer or execution result.
    positions = rule.get("held_positions")
    def shape_of(cue):
        for i, form in enumerate(forms):
            if _mapped_title(form, cue):
                family, order = divmod(i, width)
                return family, positions[order] if positions else order

    orders = [shape_of(terms[0]) for _, terms in candidates[2:]]
    for index, shape in enumerate(orders[:8]):
        if shape is None:
            continue
        style, order = shape
        # Both checks together must cover each role under both names,
        # in different orders, without using any answer to choose a split.
        if any(other and other[1] != order and other[0] == families - 1 - style
               for other in orders[index + 1:]):
            return 3 + index
    return None


def role_edit_clause(text):
    """An explicit correction introduces a possible clause, never a role by itself."""
    match = re.fullmatch(r'(?:我?说错了|更正一下)\s*[,，:：]\s*(?:改成)?([^《》？?]+)', text)
    return match[1] if match and not text.endswith('的') else None


def _editable_layout(rule, cue):
    if not isinstance(rule, dict):
        return None
    if 'layout' in rule:
        return _read_layout(rule, cue)
    if rule.get('fronted_heading'):
        matches = [form for form in rule['forms'] if isinstance(form, dict) and _mapped_title(form, cue)]
        if len(matches) == 1:
            form, = matches
            values = _cue_fields(form['anchors'], cue, form.get('word_counts'))
            if all(cue.count(value) == 1 for value in values):
                return (form['heading'][0], form, 0)


def _revised_role(rule, original, clause):
    resolved = _editable_layout(rule, original)
    if not resolved:
        return ''
    _, form, _ = resolved
    separator = _clause_separator(form['anchors'])
    if not separator or separator in clause:
        return ''
    before, after, question = _clause_parts(form['anchors'], separator)
    parts = _layout_parts(original, separator, question)
    # Use only the qualified anchors and the original role order. Never
    # choose a role by looking at which replacement would return a note.
    widths = form.get('word_counts')
    matches = [i for i, pair in enumerate(zip(before, after))
               if _cue_fields(pair, clause, (widths[i],) if widths else None)]
    if len(matches) != 1 or matches[0] == form['heading'][0] or len(parts) != len(before):
        return ''
    index, = matches
    if parts[index] == clause:
        return ''
    parts[index] = clause
    head, tail = _question_edges(separator, question)
    active = head + separator.join(parts) + tail
    return active if _editable_layout(rule, active) == resolved else ''


def _framed_question(rule, cue, fragments, *, require_boundaries=False):
    """A message break can stand for the learned separator between whole fields."""
    fallback = "" if require_boundaries else cue
    if fragments and len(fragments) == 2 and ''.join(fragments) == cue and fragments[0].endswith(('?', '？')):
        if clause := role_edit_clause(fragments[1]):
            return _revised_role(rule, fragments[0], clause)
    if (not fragments or not 2 <= len(fragments) <= 4 or ''.join(fragments) != cue
            or (not require_boundaries and _mapped_title(rule, cue))):
        return fallback
    if not isinstance(rule, dict):
        return cue if _intact_role_fields(rule, cue, fragments) else fallback
    if not rule.get('movable_fields'):
        if _mapped_title(rule, cue):
            return cue if _intact_role_fields(rule, cue, fragments) else fallback
        # A question clause may precede or separate two qualifications.
        # Restore only a separator learned by this form at each exact break.
        # _cue_fields excludes punctuation from values, so every inserted
        # comma must match an anchor, including its position and spacing.
        matches = set()
        for form in rule.get("forms", (rule,)):
            if not isinstance(form, dict) or not form.get("labels"):
                continue
            anchors = form["anchors"]
            marks = [mark for anchor in anchors for mark in re.findall(r"[,，] ?", anchor)]
            if len(marks) < len(fragments) - 1:
                continue
            for mark in set(marks):
                question = fragments[0]
                for part in fragments[1:]:
                    if not question.endswith(mark) and not part.startswith(mark):
                        question += mark
                    question += part
                if len(question) <= 64 and _cue_fields(anchors, question, form.get("word_counts")):
                    matches.add(question)
        if len(matches) == 1:
            question, = matches
            if _mapped_title(rule, question):
                return question
        return fallback
    if separator := rule.get('clause_separator'):
        separators = {separator}
        if 'alternate_style' in rule:
            separators.add(rule['alternate_style'][0])
        matches = {q for mark in separators if (q := _join_clauses((), mark, fragments, bound_rule=rule))}
        # Only join an entire learned question to its adjacent clause.
        # Still check the full layout and every other message break.
        for form in rule["forms"]:
            if opening := _OPENING_QUESTION.match(form["anchors"][0]):
                if fragments[0] == opening[0].rstrip():
                    parts = (opening[0] + fragments[1], *fragments[2:])
                    mark = _clause_separator(form['anchors'])
                    if mark and (q := _join_clauses((), mark, parts, bound_rule=rule)):
                        matches.add(q)
                continue
            suffix = form["anchors"][-1]
            mark = _CLAUSE_MARK.search(suffix)
            if not mark or not mark[0].startswith('。'):
                continue
            tail = suffix[mark.start():]
            if fragments[-1] not in (tail, suffix[mark.end():]):
                continue
            separator = _clause_separator(form["anchors"])
            parts = (*fragments[:-2], fragments[-2] + tail)
            if separator and (q := _join_clauses((), separator, parts, bound_rule=rule)):
                matches.add(q)
        return matches.pop() if len(matches) == 1 else fallback
    families = {}
    for form in rule["forms"]:
        joiner = re.match(r"[^\w]+", form["anchors"][1]).group()
        families.setdefault(joiner, []).append(form)
    matches = {question for joiner, forms in families.items()
               if (question := _join_clauses(forms, joiner, fragments))}
    # Without explicit punctuation, more than one reading may survive.
    return matches.pop() if len(matches) == 1 else fallback


def _title_fields(form, cue):
    # Recombined fields store their anchors together. A single title
    # has two anchors and only multiword titles carry width.
    anchors = form[0] if len(form) == 3 else form[:2]
    fields = _cue_fields(anchors, cue, (form[-1],) if len(form) == 5 else None)
    return anchors, fields


def _intact_role_fields(rule, cue, fragments):
    """Preserve literal wording and allow breaks only beside a whole learned value."""
    if ''.join(fragments) != cue or not all(fragments):
        return False
    matches = []
    forms = rule.get("forms", (rule,)) if isinstance(rule, dict) else (rule,)
    for form in forms:
        if isinstance(form, tuple) and len(form) in (3, 4, 5):
            anchors, fields = _title_fields(form, cue)
            if fields:
                matches.append((anchors, fields))
        elif isinstance(form, dict) and form.get("labels"):
            fields = _cue_fields(form["anchors"], cue, form.get("word_counts"))
            if fields:
                matches.append((form["anchors"], fields))
    if len(matches) != 1:
        return False
    (anchors, fields), = matches
    edges = {edge for mark in re.finditer(r"[,，] ?", cue) for edge in mark.span()}
    end = 0
    for anchor, field in zip(anchors, fields):
        start = end + len(anchor)
        end = start + len(field)
        edges.update((start, end))
        # A speaker can pause alongside a complete marked title. Both
        # delimiters must be literals in the unique learned question form.
        if start and cue[start - 1] == '《' and cue[end:end + 1] == '》':
            edges.update((start - 1, end + 1))
    offset = 0
    for part in fragments[:-1]:
        offset += len(part)
        if offset not in edges:
            return False
    return True


def _join_clauses(forms, joiner, fragments, *, bound_rule=None):
    # Record the end of each complete clause before its separator. A copied
    # separator on either side of a break must remain exactly as typed.
    framed = fragments[0]
    breaks = set()
    for part in fragments[1:]:
        breaks.add(len(framed.removesuffix(joiner)))
        if not framed.endswith(joiner) and not part.startswith(joiner):
            framed += joiner
        framed += part
    if len(framed) > 64:
        return None
    if bound_rule:
        forms = [form for form in _resolved_forms(bound_rule, framed)
                 if all(joiner in part for part in form['anchors'][1:-1])]
    for form in forms:
        anchors = form["anchors"]
        fields = _cue_fields(anchors, framed, form.get("word_counts"))
        if fields:
            ends = set()
            offset = 0
            for anchor, field, following in zip(anchors, fields, anchors[1:]):
                offset += len(anchor) + len(field)
                if not bound_rule:
                    ends.add(offset)
                elif joiner in following:
                    ends.add(offset + following.index(joiner))
            # A question-only final message must account for the entire
            # learned suffix. Never use a break to add a new question.
            if not bound_rule and not anchors[-1].startswith(joiner):
                ends.discard(offset)
            if breaks <= ends:
                return framed
    return None


class NoteRetrievalEvaluator:
    """App-owned real Store reads, plus original evaluator for other domains."""

    def __init__(self, store, entity_id, scopes, privacy_classes, *, fallback=None):
        self.store, self.entity_id = store, entity_id
        self.scopes = tuple(scopes)
        self.privacy = tuple(p for p in privacy_classes if p in {"PUBLIC", "PROJECT"})
        self.fallback = fallback or IndependentEvaluator()

    def snapshot(self, scope, *, timeout_ms=100, max_notes=MAX_NOTES, profile=None, event_window_us=None, cue_terms=(), role_fragments=()):
        if scope not in self.scopes or not self.privacy or type(max_notes) is not int or max_notes not in {MAX_NOTES, EXPANDED_MAX_NOTES}:
            raise CoreError("NOTE_STRATEGY_SCOPE_BOUND")
        if profile is not None and (profile not in QUALIFICATION_SCOPES
                or QUALIFICATION_SCOPES[profile]['max_notes'] != max_notes):
            raise CoreError("NOTE_STRATEGY_SCOPE_BOUND")
        memory = MemoryService(self.store)
        memory._fresh()
        db = self.store.db
        if db.in_transaction:
            raise CoreError("NOTE_RECALL_SAFE_POINT_REQUIRED")
        deadline = time.monotonic() + timeout_ms / 1000
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        try:
            where, args = memory._query_filter((self.entity_id,), (scope,), self.privacy, False, ("SEMANTIC",))
            if event_window_us is not None:
                where += ' AND m.event_time_us>=? AND m.event_time_us<?'
                args.extend(event_window_us)

            def headers(condition="", parameters=()):
                return db.execute(
                    "SELECT m.memory_id,m.rowid AS lookup_ordinal FROM memories m "
                    "JOIN continuity_evidence e ON e.evidence_id=m.source_evidence_id WHERE "
                    + where + USER_NOTE_QUALIFICATION + condition + " ORDER BY m.rowid DESC LIMIT ?",
                    (*args, *parameters, max_notes + 1),
                ).fetchall()

            rows = headers()
            if len(rows) <= max_notes or profile not in CUE_EVALUATORS.values():
                return self._read_snapshot(memory, scope, rows, max_notes, profile, deadline)

            # In a large journal only explicit cue methods can enumerate their
            # answer space before reading it. Never sample the latest N notes.
            # First recover ALL correction labels, including later rebuttals.
            evidence = headers("""
                AND m.privacy_class='PROJECT' AND EXISTS (
                    SELECT 1 FROM record_dependencies d
                    JOIN continuity_records r ON r.record_id=d.record_id
                    JOIN artifacts a ON a.artifact_id=r.payload_artifact_id
                    WHERE d.parent_kind='MEMORY' AND d.parent_id=m.memory_id
                    AND r.record_kind='RUNTIME_WORK' AND r.lifecycle='ACTIVE'
                    AND r.scope=m.scope AND r.privacy_class='PROJECT'
                    AND r.target_id LIKE 'user-note-request:%'
                    AND (json_type(CAST(a.payload AS TEXT),'$.recall_cue')='text'
                         OR json_type(CAST(a.payload AS TEXT),'$.recall_question_id')='text'))""")
            labels = self._read_snapshot(memory, scope, evidence, max_notes, profile, deadline)
            if not labels['cues']:
                return labels
            # The rejected-literal guard can restrict a rule but never changes
            # its target. Include both possible old answers and every predicted
            # title, even if a later correction names a different title.
            cues = {cue for _, cue, _ in labels['cues']}
            titles = {title for rule in _cue_rules(labels).values() for cue in cues.union(cue_terms)
                      if (title := _mapped_title(rule, _framed_question(rule, cue, role_fragments)))}
            rows = headers("""
                AND m.privacy_class='PROJECT' AND (
                    m.memory_id IN (SELECT value FROM json_each(?))
                    OR EXISTS (SELECT 1 FROM artifacts a, json_each(?) term
                        WHERE a.artifact_id=m.payload_artifact_id
                        AND instr(CAST(a.payload AS TEXT), term.value)>0))""",
                (canonical([r['memory_id'] for r in evidence]), canonical(sorted(cues | titles))))
            snapshot = labels if rows == evidence else self._read_snapshot(
                memory, scope, rows, max_notes, profile, deadline, known=labels['notes'])
            return {**snapshot, 'covered_titles': titles}
        except sqlite3.OperationalError as exc:
            if "interrupt" in str(exc).lower():
                raise CoreError("NOTE_RECALL_TIME_BOUND") from None
            raise
        finally:
            db.set_progress_handler(None, 0)

    def _read_snapshot(self, memory, scope, rows, max_notes, profile, deadline, *, known=()):
        if len(rows) > max_notes:
            raise CoreError("NOTE_STRATEGY_SCOPE_BOUND")
        checked = {row['memory_id']: row for row in known}
        notes = []
        for header in rows:
            if time.monotonic() > deadline:
                raise CoreError("NOTE_RECALL_TIME_BOUND")
            row = checked.get(header['memory_id']) or memory.read(header['memory_id'])
            if is_user_note(row):
                notes.append({**row, "lookup_ordinal": header['lookup_ordinal']})
        notes.sort(key=lambda row: row["lookup_ordinal"])
        stamp = digest(
            [
                (
                    r["memory_id"],
                    r["source_evidence_id"],
                    r["updated_at_us"],
                    digest(r["text"]),
                    r["privacy_class"],
                    r["lookup_ordinal"],
                )
                for r in notes
            ]
        )
        snapshot = {"scope": scope, "stamp": stamp, "notes": notes, "max_notes": max_notes}
        if profile in CUE_EVALUATORS.values():
            return _cue_snapshot(self.store, snapshot) or {**snapshot, "profile": profile, "cues": []}
        return {**snapshot, **({'profile': profile} if profile in TEXT_EVALUATORS.values() else {})}

    @staticmethod
    def oracle(snapshot, terms):
        """Independent spec: old literal matches first, then NFKC substring."""
        if "cues" in snapshot:
            # Read the intended note from the independent human label, never from the rewrite.
            return sorted(mid for mid, cue, _ in snapshot["cues"] if tuple(terms) == (cue,))
        literal = [
            r
            for r in reversed(snapshot["notes"])
            if any(t.translate(ASCII_LOWER) in r["text"].translate(ASCII_LOWER) for t in terms)
        ]
        if literal:
            return sorted(r["memory_id"] for r in literal[:4])
        normalized = [unicodedata.normalize("NFKC", t).casefold() for t in terms]
        matches = [
            r
            for r in reversed(snapshot["notes"])
            if any(t in unicodedata.normalize("NFKC", r["text"]).casefold() for t in normalized)
        ]
        return sorted(r["memory_id"] for r in matches[:4])

    def lookup(self, method, terms, snapshot):
        if not _allowed_method(snapshot_evaluator(snapshot), method) or not query_allowed(snapshot_evaluator(snapshot), terms):
            raise CoreError("NOTE_STRATEGY_INPUT_BOUND")
        rows = MemoryService(self.store).literal_notes(
            entity_ids=(self.entity_id,), scopes=(snapshot["scope"],), privacy_classes=self.privacy, terms=tuple(terms)
        )
        return self.after_literal(method, terms, snapshot, rows)

    def after_literal(self, method, terms, snapshot, rows):
        if method == "IDENTITY":
            return rows
        if rows:
            if "cues" not in snapshot:
                return rows
            rejected = snapshot.get("rejected", {}).get(terms[0])
            rule = _cue_rules(snapshot).get(method)
            # Replay the question, not the rejected ID. Later feedback
            # may reject the replacement itself, and G must see that failure.
            if not rejected or not _replaces(rule, terms[0], rows, rejected[2]):
                return rows
            return self._normalized_lookup(method, terms, snapshot) or rows
        if "cues" in snapshot:
            rule = _cue_rules(snapshot).get(method)
            if isinstance(rule, dict) and "instead_of" in rule:
                return []
        return self._normalized_lookup(method, terms, snapshot)

    def _normalized_lookup(self, method, terms, snapshot, *, require_all_terms=False):
        """Trusted caller already checked literal priority at this safe point.

        No cached miss, user flag or persisted result; ordinary evaluator entry
        still runs the original literal query before invoking this primitive.
        """
        if not _allowed_method(snapshot_evaluator(snapshot), method) or not query_allowed(snapshot_evaluator(snapshot), terms):
            raise CoreError("NOTE_STRATEGY_INPUT_BOUND")
        if method == "IDENTITY":return []
        if "cues" in snapshot:
            rule = _cue_rules(snapshot).get(method)
            if not rule:
                return []
            title = _mapped_title(rule, terms[0])
            if title and 'covered_titles' in snapshot and title not in snapshot['covered_titles']:
                raise CoreError("NOTE_STRATEGY_SCOPE_BOUND")
            hits = [n for n in snapshot["notes"] if n["privacy_class"] == "PROJECT"
                    and n["text"].partition("\n")[0].strip() == title
                    and _matches_body(rule, terms[0], n["text"].partition("\n")[2])]
            return hits if len(hits) == 1 else []
        folded = [t.casefold() if method == "CASEFOLD" else unicodedata.normalize("NFKC", t).casefold() for t in terms]
        match = all if require_all_terms else any
        result = []
        for row in reversed(snapshot["notes"]):
            if method == "CASEFOLD":
                searchable = transform("CASEFOLD", row["text"])
            elif method == 'NFKC_CASEFOLD':
                # Notes already have their own exact text bound; do not apply
                # world.compute's JSON-envelope byte bound to a source read.
                searchable = nfkc_casefold(row['text'])
            else:
                words = [word.casefold() for word in transform("UNICODE_WORDS", row["text"])]
                searchable = words if method == "UNICODE_WORDS" else transform("JOIN", words)
            if match(term in searchable for term in folded):
                result.append(row)
            if len(result) == 4:
                break
        return result

    def practice_evaluate(self, method, cases):
        return self.evaluate(method, cases)

    def evaluate(self, method, cases):
        note_cases = [type(c.data) is dict and type(c.data.get("kind")) is str
                      and c.data["kind"] in QUALIFICATION_SCOPES for c in cases]
        if not any(note_cases):
            return self.fallback.evaluate(method, cases)
        if not all(note_cases) or len({c.data['kind'] for c in cases}) != 1:
            raise CoreError("NOTE_STRATEGY_MIXED_EVALUATION")
        evaluator = cases[0].data['kind']
        qualification = QUALIFICATION_SCOPES[evaluator]
        self.store.ensure_privacy_current()
        source_changes = self.store.db.total_changes
        snapshot = None
        results = []
        for case in cases:
            data = case.data
            if set(data) != {"kind", "scope", "source_stamp", "terms"} or not query_allowed(evaluator, data["terms"]):
                raise CoreError("NOTE_STRATEGY_INPUT_BOUND")
            if snapshot is None or snapshot['scope'] != data['scope']:
                snapshot = self.snapshot(data['scope'], max_notes=qualification['max_notes'], profile=evaluator)
            if snapshot["stamp"] != data["source_stamp"]:
                raise CoreError("NOTE_STRATEGY_SOURCE_CHANGED")
            if case.expected != self.oracle(snapshot, data["terms"]):
                raise CoreError("NOTE_STRATEGY_ORACLE_MISMATCH")
            actual = sorted(r["memory_id"] for r in self.lookup(method, data["terms"], snapshot))
            # The original Store holds its writer lock. Reconcile external
            # withdrawals before accepting this case or reusing the snapshot.
            self.store.ensure_privacy_current()
            if self.store.db.total_changes != source_changes:
                raise CoreError('NOTE_STRATEGY_SOURCE_CHANGED')
            results.append(
                {
                    "case_id": case.case_id,
                    "context": case.context,
                    "input_digest": digest(data),
                    "actual": actual,
                    "expected_digest": digest(case.expected),
                    "passed": actual == case.expected,
                }
            )
        return {
            "checked": len(results),
            "passed": sum(r["passed"] for r in results),
            "cases": results,
            "all_passed": all(r["passed"] for r in results),
            "evaluator": evaluator,
            "entity_id": self.entity_id,
            "qualification_scope": qualification,
        }


def qualified_method(store, authority, entity_id, scope, privacy_classes, *, profile=None, method_id=None):
    for lesson, method, checked_profile, _ in _qualified_methods(store, authority, entity_id, scope, privacy_classes):
        if (profile is None or checked_profile == profile) and (method_id is None or method_id == method):
            return lesson, method
    return None


def _qualified_methods(store, authority, entity_id, scope, privacy_classes):
    """Read original G only; a provider/user statement cannot mint a lesson."""
    if store.schema_target < 13:
        return
    reader = LearningService(store, authority, (), scopes=(scope,), privacy_classes=privacy_classes)
    records = RecordService(store)
    yield from _verified_methods(records, entity_id, reader.strategies(DOMAIN, scope))


def _verified_methods(records, entity_id, strategies):
    for lesson, method in strategies:
        rule = records.read(lesson)["payload"]["rule"]
        trial = records.read(rule["trial_record_id"])
        if trial["record_kind"] != "LEARNING_TRIAL" or trial["payload"].get("domain") != DOMAIN:
            continue
        results = trial["payload"]["results"]
        evaluated, transferred = (results.get(stage, {}) for stage in ("EVALUATE", "TRANSFER"))
        profile = evaluated.get('evaluator')
        if (
            type(profile) is not str or profile not in QUALIFICATION_SCOPES
            or not _allowed_method(profile, method)
        ):
            continue
        if all(
            result.get('evaluator') == profile and result.get('entity_id') == entity_id
            and result.get('qualification_scope') == QUALIFICATION_SCOPES[profile]
            and result.get('all_passed') is True
            for result in (evaluated, transferred)
        ):
            yield lesson, method, profile, rule["trial_record_id"]


def qualified_correction_stage(records, entity_id, scope, receipt, exchange_id, exchange):
    return correction_evidence(records, entity_id, scope, receipt, exchange_id, exchange)[0]


def correction_evidence(records, entity_id, scope, receipt, exchange_id, exchange):
    """Return the verified stage and its supporting lesson, if any."""
    from .open_agency.learning import method_strategies

    store = records.store
    if store.schema_target < 13:
        return "SAVED_NOT_QUALIFIED", None
    statement = exchange["user_statement"]
    cue = _feedback_cue(receipt, statement)
    strategies = method_strategies(records, DOMAIN, scope, ("PROJECT",))
    for lesson, method, profile, trial in _verified_methods(
            records, entity_id, ((rid, method) for _, rid, method in strategies)):
        if profile not in CUE_EVALUATORS.values():
            continue
        # A note can support many trials. The particular question must
        # itself be a parent of this lesson's observed retrieval failure.
        if not store.db.execute(
                "SELECT 1 FROM lessons l JOIN experiences e USING(experience_id) "
                "JOIN memory_dependencies p ON p.memory_id=e.result_memory_id AND p.parent_kind='MEMORY' "
                "JOIN memories m ON m.memory_id=p.parent_id "
                "JOIN continuity_evidence v ON v.evidence_id=m.source_evidence_id "
                "JOIN memory_dependencies d ON d.memory_id=m.memory_id "
                "WHERE l.record_id=? AND d.parent_kind='MEMORY' AND d.parent_id=? "
                "AND v.source_namespace='recorded.project.note-retrieval' AND v.source_reference GLOB 'gap.*'",
                (lesson, receipt["recall_question_id"])).fetchone():
            continue
        spec = qualification_spec(records, trial)
        if not spec or spec.domain != DOMAIN or method not in spec.hypotheses:
            continue
        for stage, cases in (("QUALIFIED_PRACTICE", spec.practice), ("QUALIFIED_EVALUATION", spec.evaluation),
                             ("QUALIFIED_TRANSFER", spec.transfer)):
            if any(case.data["terms"] == [cue] and case.expected == [receipt["memory_id"]] for case in cases):
                return stage, lesson
    # The write path checked both sources. Show historical use only while
    # the rendered prediction and the explicit alternate link are supported.
    prediction = exchange.get("recall_prediction_id")
    if (receipt.get("note_unchanged") and exchange.get("judgment") == "WATCH"
            and exchange.get("recall_lesson_record_id") and prediction and prediction != receipt["memory_id"]
            and prediction in exchange.get("render_memory_refs", ()) and prediction in records.support(exchange_id)):
        if _suspended_after_prediction(records, scope, exchange["recall_lesson_record_id"], receipt,
                                       cue, prediction):
            return "CORRECTED_METHOD_SUSPENDED", None
        return "LEARNED_PREDICTION_CORRECTED", None
    return "SAVED_NOT_QUALIFIED", None


def _suspended_after_prediction(records, scope, lesson, receipt, cue, prediction):
    """A different episode or a stale suspension cannot close this correction."""
    for rid, in records.store.db.execute(
        "SELECT a.record_id FROM lessons l JOIN strategy_assessments a USING(lesson_id) "
        "JOIN continuity_records r ON r.record_id=a.record_id "
        "JOIN record_dependencies d ON d.record_id=r.record_id AND d.parent_kind='MEMORY' "
        "JOIN memory_dependencies p ON p.memory_id=d.parent_id AND p.parent_kind='MEMORY' "
        "WHERE l.record_id=? AND l.state='SUSPENDED' AND a.verdict='COUNTEREXAMPLE' "
        "AND p.parent_id=? AND r.record_kind='STRATEGY_REVIEW' AND r.lifecycle='ACTIVE' "
        "AND r.scope=? AND r.privacy_class='PROJECT' AND d.relation_kind='SUPPORT' LIMIT 2",
        (lesson, receipt["recall_question_id"], scope),
    ):
        if not records.current_support(rid):
            continue
        episode = records.read(rid)["payload"]["episode"]
        case = episode["case"]
        if (case["data"].get("terms") == [cue] and case["expected"] == [receipt["memory_id"]]
                and episode.get("actual_result_digest") == digest([prediction])):
            return True
    return False


def _current_cue_rule(store, trial_id, method, snapshot, *, question, cue_term):
    """Restore G's practice pair. Later feedback can veto, never fit this rule."""
    spec = qualification_spec(RecordService(store), trial_id)
    if not spec or spec.domain != DOMAIN or method not in spec.hypotheses:
        return None
    examples = {(mid, cue): (mid, cue, title) for mid, cue, title in snapshot["cues"]}
    verified = []
    for case in (*spec.practice, *spec.evaluation, *spec.transfer):
        if len(case.expected) != 1 or len(case.data["terms"]) != 1:
            return None
        example = examples.get((case.expected[0], case.data["terms"][0]))
        if not example:
            return None
        verified.append(example)
    practice = verified[:len(spec.practice)]
    rule = _practice_rule(practice, snapshot)
    if _cue_method(rule) != method:
        options = _wording_candidates(_paired_wording(practice, snapshot), practice)
        rule = next((item for item in options if _cue_method(item) == method), None)
    if _cue_method(rule) != method and _corrected_pair(practice, snapshot):
        rule = _paired_roles(*(_role_form(example, snapshot) for example in practice))
        rule = next((item for item in _role_candidates(rule) if _cue_method(item) == method), None)
    if not rule or _cue_method(rule) != method:
        return None
    if isinstance(rule, dict) and "instead_of" in rule:
        checked_frames = set()
        for _, cue, _ in verified:
            rejected = snapshot["rejected"].get(cue)
            if not rejected or not _matches_rejection(rule, cue, rejected[1], rejected[2]):
                return None
            checked_frames.add(_frame(rejected[2], cue))
        # Never extrapolate a new combination of qualifiers at answer time.
        if "alternate_frame" in rule and (not question or _frame(question, cue_term) not in checked_frames):
            return None
    # A later correction may arrive before the next maintenance slice.
    # Abstain immediately, leaving suspension and credit to the original G.
    seen = set()
    for mid, cue, title in snapshot["cues"]:
        prediction = _mapped_title(rule, cue)
        if prediction is not None:
            if (prediction != title or cue in seen
                    or not _matches_body(rule, cue, snapshot["cue_bodies"][mid])):
                return None
            seen.add(cue)
    return rule


def _matches_role_terms(rule, question, terms, *, movable=False, fragments=()):
    """Only a learned complete question can disambiguate a joint literal hit."""
    if isinstance(rule, tuple) and len(rule) in (3, 4, 5):
        # Ranked terms may arrive out of order. The learned frame, never
        # their ranking, supplies the title and the exact word boundaries.
        _, fields = _title_fields(rule, question)
        if not fields or any(question.count(value) != 1 for value in fields):
            return False
        if fragments and not _intact_role_fields(rule, question, fragments):
            return False
        return (sorted(terms) == sorted(fields)
                or (len(rule) == 5 and sorted(terms) == sorted(fields[0].split(' '))))
    if not isinstance(rule, dict) or 'instead_of' in rule:
        return False
    if 'forms' in rule:
        forms = [form for form in _resolved_forms(rule, question) if _mapped_title(form, question)]
        if len(forms) == 1 and rule.get('nested_roles') and len(terms) == 1:
            # _read_layout has already checked the non-overlapping
            # spans. A ranked short name must be one complete value.
            form, = forms
            fields = _cue_fields(form['anchors'], question, form.get('word_counts'))
            return terms[0] in fields and (question.count(terms[0]) == 1 or 'layout' in rule)
        return len(forms) == 1 and _matches_role_terms(
            forms[0], question, terms, movable=rule.get('movable_fields', False), fragments=fragments)
    fields = _cue_fields(rule['anchors'], question, rule.get("word_counts"))
    if not fields or not rule['labels']:
        return False
    if len(terms) == 1:
        title = fields[rule['heading'][0]]
        if len(set(fields)) != len(fields):
            return False
        if title == terms[0]:
            return True
        # A verified permutation binds each field independently
        # of which one the interpreter retained. _framed_question has
        # already checked each message break against the learned anchors.
        if movable and len(fields) >= 3:
            return terms[0] in fields and all(question.count(value) == 1 for value in fields)
        if not fragments and len(fields) == 2 and terms[0] in fields:
            parts = re.split(r"[,，]", question)
            return len(parts) == 2 and all(value in part and question.count(value) == 1
                                           for value, part in zip(fields, parts))
        # Either turn may supply the only ranked word. G has already
        # checked the learned break. Require a distinct intact value in
        # each turn, in the order specified by this question.
        return (len(fragments) == len(fields) == 2 and terms[0] in fields
                and all(value in part and question.count(value) == 1
                        for value, part in zip(fields, fragments)))
    if movable and len(fields) >= 3 and len(set(fields)) == len(fields) and len(set(terms)) == len(terms):
        # Hints may be ranked words from only some of the roles. Omit
        # a field only as a whole, never part of a multiword value.
        if (all(question.count(v) == 1 for v in (*fields, *terms))
                and all(not fragments or any(v in part for part in fragments) for v in fields)):
            covered = []
            for value in fields:
                if value in terms:
                    covered.append(value)
                elif rule.get('word_counts') and all(word in terms for word in value.split(' ')):
                    covered.extend(value.split(' '))
            if sorted(covered) == sorted(terms):
                return True
    if sorted(fields) == sorted(terms):
        return True
    if not rule.get('word_counts'):
        return False
    # A second entry point may return individual words in relevance order.
    # Preserve field boundaries and require one unambiguous, complete cover.
    remaining = list(terms)
    for field in fields:
        while field:
            choices = [term for term in remaining if field == term or field.startswith(term + ' ')]
            if len(choices) != 1:
                return False
            term, = choices
            remaining.remove(term)
            field = field[len(term) + 1:]
    return not remaining


def recall_with_qualified_method(store, authority, entity_id, scopes, privacy_classes, terms, *,
                                 event_window_us=None, require_all_terms=False, literal=(), question=None,
                                 role_terms=(), joint_literal=(), role_fragments=(), needs_frame=False,
                                 whole_question=False):
    """The owner has already tested literal recall at this safe point."""
    role_applies = False
    evaluator = NoteRetrievalEvaluator(store, entity_id, scopes, privacy_classes)
    bound_hit = False
    for scope in scopes:
        exceeded = 0
        normalized_checked = False
        cue_snapshots = {}
        cue_result = None
        for lesson, method, profile, trial_id in _qualified_methods(store, authority, entity_id, scope, privacy_classes):
            is_cue = profile in CUE_EVALUATORS.values()
            if (whole_question or role_terms or literal or normalized_checked or cue_result) and not is_cue:
                continue
            capacity = QUALIFICATION_SCOPES[profile]['max_notes']
            if (not is_cue and capacity <= exceeded) or not query_allowed(profile, terms):
                continue
            try:
                # The original literal lookup has already applied and validated
                # this recording window. The lesson's capacity applies to the
                # same requested candidates used by its normalized fallback.
                # Recording dates constrain the result, not when the method was
                # learned. Keep practice evidence and later corrections available
                # to the checker, never as extra candidate answers.
                dated_cue = event_window_us is not None and is_cue
                if profile in cue_snapshots:
                    snapshot = cue_snapshots[profile]
                else:
                    snapshot = evaluator.snapshot(scope, max_notes=capacity, profile=profile,
                                                  event_window_us=None if dated_cue else event_window_us,
                                                  cue_terms=terms if is_cue else (), role_fragments=role_fragments)
                    if dated_cue:
                        start, end = event_window_us
                        snapshot['notes'] = [n for n in snapshot['notes']
                                             if n['event_time_us'] is not None and start <= n['event_time_us'] < end]
                    if is_cue:
                        cue_snapshots[profile] = snapshot
            except CoreError as exc:
                if exc.code != 'NOTE_STRATEGY_SCOPE_BOUND':
                    raise
                if is_cue:
                    bound_hit = True  # A narrower ordinary lookup may still fit.
                else:
                    exceeded = capacity
                continue
            lookup_terms = terms
            if is_cue:
                rule = _current_cue_rule(store, trial_id, method, snapshot, question=question, cue_term=terms[0])
                if not rule:
                    continue
                if whole_question and role_fragments:
                    framed = _framed_question(rule, terms[0], role_fragments, require_boundaries=True)
                    if not framed:
                        continue
                    lookup_terms = (framed,)
                elif role_terms:
                    sparse = len(role_terms) == 1 or (isinstance(rule, dict) and rule.get('movable_fields'))
                    framed = _framed_question(rule, terms[0], role_fragments,
                                              require_boundaries=needs_frame or bool(role_fragments and sparse))
                    if not framed or not _matches_role_terms(rule, framed, role_terms, fragments=role_fragments):
                        continue
                    role_applies = True
                    lookup_terms = (framed,)
                if not literal and isinstance(rule, dict) and "instead_of" in rule:
                    continue
                if literal and not _replaces(rule, terms[0], literal, question):
                    continue
                snapshot = {**snapshot, "cue_rules": {method: rule}}
            rows = evaluator._normalized_lookup(method, lookup_terms, snapshot,
                                                require_all_terms=require_all_terms)
            if is_cue:
                if not rows:
                    continue
                # A direct correction outranks the method. Two different
                # qualified answers cannot be resolved by lesson recency.
                declared = evaluator.oracle(snapshot, terms)
                if lookup_terms != tuple(terms):
                    declared += evaluator.oracle(snapshot, lookup_terms)
                if not declared or set(declared) == {rows[0]["memory_id"]}:
                    if cue_result and cue_result[0][0]["memory_id"] != rows[0]["memory_id"]:
                        return [], ()
                    cue_result = cue_result or (rows, (lesson,))
                continue
            if rows:
                return rows, (lesson,)
            # One checked normalizer is sufficient. A learned cue is a distinct
            # retrieval purpose and must not be shadowed by the normalizer.
            normalized_checked = True
        if cue_result:
            return cue_result
        bound_hit = bound_hit or bool(exceeded and not normalized_checked)
    if bound_hit:
        raise CoreError('NOTE_STRATEGY_SCOPE_BOUND')
    # A sole literal containing both names can put them in the wrong
    # roles. Keep the literal only when no current lesson binds the roles.
    if role_terms and not role_applies and len(joint_literal) == 1:
        return joint_literal, ()
    return [], ()


def qualified_query_profile(store, selected):
    """Read the independently checked query shape, not a host/model preference."""
    records = RecordService(store)
    rule = records.read(selected[0])['payload']['rule']
    trial = records.read(rule['trial_record_id'])['payload']
    profile = trial['results']['EVALUATE']['evaluator']
    if profile not in QUALIFICATION_SCOPES:
        raise CoreError('NOTE_STRATEGY_SCOPE_BOUND')
    return profile


def qualified_note_limit(store, selected):
    """Old lessons inherit neither a wider corpus nor broader query shapes."""
    return QUALIFICATION_SCOPES[qualified_query_profile(store, selected)]['max_notes']


def case_for(snapshot, terms, label):
    return LearningCase(
        case_id=label,
        context="retained-notes-" + label,
        data={"kind": snapshot_evaluator(snapshot), "scope": snapshot["scope"], "source_stamp": snapshot["stamp"], "terms": list(terms)},
        expected=NoteRetrievalEvaluator.oracle(snapshot, terms),
    )


def probes(snapshot, *, partial=False, whole_tokens=False):
    """Source-derived probes, never a model/user assertion of the expected answer."""
    seen = set()
    for row in snapshot["notes"]:
        text = unicodedata.normalize("NFKC", row["text"])
        words = text.split() if whole_tokens else re.findall(r"[^\W_]{2,64}", text)
        for word in words:
            terms = (word[:-1] if partial and len(word) >= 5 else word,)
            if terms in seen or not word_queries(terms):
                continue
            seen.add(terms)
            if len(seen) > 64:
                return
            yield row["memory_id"], terms


def text_probes(snapshot):
    """Retained-source shape gaps only, never transient ordinary chat content."""
    for row in snapshot['notes']:
        normalized = unicodedata.normalize('NFKC', row['text']).casefold()
        spans = list(re.finditer(r'\S+', normalized))
        candidates = []
        for left, right in zip(spans, spans[1:]):
            separator = normalized[left.end():right.start()]
            if len(separator) > 1:
                candidates.append(normalized[left.start():right.end()])
        for span in spans:
            term = span.group().rstrip('.,;:!?')
            if re.search(r'\w[+/:.-]|[+/]\w', term) and not word_queries((term,)):
                candidates.append(term)
        seen = set()
        for term in candidates:
            if query_allowed(TEXT_EVALUATORS[snapshot['max_notes']], (term,)) and term not in seen:
                seen.add(term)
                yield row['memory_id'], (term,)


def study_cases(snapshot, terms, label):
    positive = case_for(snapshot, terms, label)
    result = [positive]
    if snapshot_evaluator(snapshot) in TEXT_EVALUATORS.values():
        collapsed = tuple(re.sub(r'\s+', ' ', term) for term in terms)
        if collapsed != terms and not NoteRetrievalEvaluator.oracle(snapshot, collapsed):
            result.append(case_for(snapshot, collapsed, label+'-spacing-near-miss'))
    return tuple(result)


class NoteRetrievalGrowth:
    """A due-maintenance adapter to existing C/G, not an autonomous scheduler.

    Inspects only a small explicitly retained corpus. No external call, generated
    code, new grant or user-query retention. C may rest or decline. Study state,
    independent trials, lessons and source invalidation stay in original G.
    """

    def __init__(self, runtime, *, revisited_discussions=None):
        self.runtime = runtime
        self.revisited_discussions = revisited_discussions
        self.max_notes = runtime.config.living.note_retrieval_notes_limit if runtime.config.living else MAX_NOTES
        self.evaluator = NoteRetrievalEvaluator(
            runtime.store, runtime.config.entity_id, runtime.config.scopes, runtime.config.privacy_classes
        )
        self.restore()
        # A cold owner may have taken over immediately after confirmation.
        # This is only a wake hint. Receipts and C/G remain authoritative.
        self._feedback_due = {}
        for scope in runtime.config.scopes:
            self.feedback_saved(scope)

    def feedback_saved(self, scope):
        if scope in self.runtime.config.scopes and "PROJECT" in self.runtime.config.privacy_classes:
            self._feedback_due.setdefault(scope, self.runtime.clock.utc_now_us() + 1_000_000)

    def pending_feedback(self):
        """Consume one idle hint without scheduling or advancing a normal scan."""
        if not self._feedback_due:
            return None
        r = self.runtime
        now = r.clock.utc_now_us()
        for scope, due in tuple(self._feedback_due.items()):
            if now < due:
                continue
            del self._feedback_due[scope]
            # A fresh correction can complete a set or refute a lesson
            # even if all other labels predate this window. Only slice can
            # count independent examples against current note support.
            # Bound the indexed scan by the maintenance interval, not by
            # how many unrelated jobs happened to finish since the receipt.
            latest = r.store.db.execute("""
                SELECT 1
                  FROM continuity_records h INDEXED BY autonomy_record_lookup
                  CROSS JOIN artifacts a ON a.artifact_id=h.payload_artifact_id
                 WHERE h.record_kind='RUNTIME_WORK' AND h.scope=? AND h.created_at_us BETWEEN ? AND ?
                   AND h.lifecycle='ACTIVE' AND h.privacy_class='PROJECT'
                   AND h.target_id GLOB 'user-note-request:*'
                   AND CASE WHEN a.completeness='COMPLETE' AND json_valid(CAST(a.payload AS TEXT))
                       THEN json_type(CAST(a.payload AS TEXT),'$.recall_question_id')='text'
                         OR json_type(CAST(a.payload AS TEXT),'$.recall_cue')='text' END
                 LIMIT 1""", (scope, now - r.config.living.maintenance_interval_us, now)).fetchone()
            if latest:
                return scope
        return None

    def service(self):
        work = self.runtime.work
        if work.open_learning is None:
            work.configure_open_learning(())
        learning = work.open_learning
        if learning.evaluator is not self.evaluator:
            self.evaluator.fallback = learning.evaluator
            learning.evaluator = self.evaluator
        return learning

    def restore(self):
        """Recover trusted pending specs only after rechecking current sources."""
        r = self.runtime
        self.restored_specs = {}
        scopes, privacy = r.config.scopes, r.config.privacy_classes
        if not scopes or not privacy:
            return
        scope_slots = ','.join('?' for _ in scopes)
        privacy_slots = ','.join('?' for _ in privacy)
        profile_slots = ','.join('?' for _ in QUALIFICATION_SCOPES)
        pending_args = (r.clock.utc_now_us(), r.config.entity_id, *privacy)
        # RUNTIME_WORK preserves the proposed spec before queued C runs.
        # Filter other entities and unsupported evaluators before the bound.
        # OPEN_LEARNING remains G's authoritative job/trial state.
        # Restore unfinished jobs first, then proposals queued for C and
        # committed choices that are still waiting for G to create the job.
        # Count only supported, usable courses toward the registry limit.
        rows = r.store.db.execute(
            "WITH pending_note_studies AS MATERIALIZED ("
            "SELECT e.scope, CASE WHEN json_valid(CAST(cue.payload AS TEXT)) "
            "THEN json_extract(CAST(cue.payload AS TEXT), '$.program_id') END AS target_id "
            "FROM runtime_queue q CROSS JOIN subject_events e ON e.subject_event_id=q.subject_event_id "
            "CROSS JOIN memories m ON m.memory_id=json_extract(q.cause_json, '$[0].reference_id') "
            "CROSS JOIN artifacts cue ON cue.artifact_id=m.payload_artifact_id "
            "WHERE q.state IN ('READY','DEFERRED') AND q.source_key LIKE 'local.note-retrieval.%' "
            "AND (q.expires_at_us IS NULL OR q.expires_at_us>?) AND e.entity_id=? "
            "AND m.scope=e.scope AND m.entity_id=e.entity_id AND m.lifecycle='ACTIVE' "
            f"AND m.assessment IN ('CURRENT','UNASSESSED') AND m.privacy_class IN ({privacy_slots}) "
            "UNION ALL SELECT i.scope, json_extract(CAST(choice.payload AS TEXT), '$.proposed_program_id') "
            "FROM subject_intentions i CROSS JOIN subject_events e ON e.subject_event_id=i.subject_event_id "
            "CROSS JOIN subject_cycles c ON c.subject_event_id=e.subject_event_id "
            "CROSS JOIN continuity_records cycle ON cycle.record_id=c.record_id "
            "CROSS JOIN artifacts choice ON choice.artifact_id=cycle.payload_artifact_id "
            "WHERE i.state='PENDING' AND i.expires_at_us>? AND e.entity_id=? "
            "AND e.source_key LIKE 'local.note-retrieval.%' AND i.scope=e.scope AND cycle.scope=i.scope "
            f"AND cycle.lifecycle='ACTIVE' AND cycle.privacy_class IN ({privacy_slots}) "
            "AND json_extract(CAST(choice.payload AS TEXT), '$.intention_id')=i.intention_id "
            "AND json_extract(CAST(choice.payload AS TEXT), '$.intention.behavior')='LEARN') "
            "SELECT r.* FROM continuity_records r CROSS JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
            "WHERE r.record_kind='RUNTIME_WORK' AND r.lifecycle='ACTIVE' AND r.target_id LIKE 'learn.note-retrieval.%' "
            f"AND r.scope IN ({scope_slots}) AND r.privacy_class IN ({privacy_slots}) "
            "AND json_extract(CAST(a.payload AS TEXT), '$.entity_id')=? "
            f"AND json_extract(CAST(a.payload AS TEXT), '$.kind') IN ({profile_slots}) "
            "ORDER BY EXISTS (SELECT 1 FROM jobs j JOIN continuity_records work ON work.record_id=j.record_id "
            "WHERE j.work_kind='LEARNING' AND j.state IN ('WAITING','RUNNING','UNKNOWN') "
            "AND work.scope=r.scope AND work.target_id=r.target_id AND work.lifecycle='ACTIVE' "
            f"AND work.privacy_class IN ({privacy_slots})) DESC, "
            "EXISTS (SELECT 1 FROM pending_note_studies q WHERE q.scope=r.scope AND q.target_id=r.target_id) DESC, "
            "r.rowid DESC",
            (*pending_args, *pending_args,
             *scopes, *privacy, r.config.entity_id, *QUALIFICATION_SCOPES, *privacy),
        )
        from .open_agency.learning import LearningSpec

        records = RecordService(r.store)
        for row in rows:
            if row["target_id"] in self.restored_specs or not records.current_support(row["record_id"]):
                continue
            body = records.read(row["record_id"])["payload"]
            if type(body.get("kind")) is not str or body["kind"] not in QUALIFICATION_SCOPES or body.get("entity_id") != r.config.entity_id:
                continue
            try:
                spec = LearningSpec.model_validate_json(canonical(body["spec"]))
            except (KeyError, ValueError):
                continue
            if (
                spec.learning_key != row["target_id"]
                or spec.domain != DOMAIN
                or spec.hypothesis_policy != "PRACTICE_COMPARE"
                or not _valid_hypotheses(body['kind'], spec.hypotheses)
                or any(type(case.data) is not dict or case.data.get('kind') != body['kind'] for case in (*spec.practice, *spec.evaluation, *spec.transfer))
                or spec.baseline_method != "IDENTITY"
                or spec.estimated_cost_micro != 0
            ):
                continue
            try:
                for case in (*spec.practice, *spec.evaluation, *spec.transfer):
                    self.evaluator.evaluate("IDENTITY", (case,))
            except CoreError:
                continue
            service = self.service()
            if spec.learning_key in service.specs or len(service.specs) < 16:
                service.specs[spec.learning_key] = spec
                self.restored_specs[spec.learning_key] = row['record_id']
                if len(self.restored_specs) == 16:
                    break

    def resume_selected(self, scope):
        """Reconnect retained C choices to original G after a missing-spec host.

        This neither asks C again nor resurrects a dropped/expired intention.
        G retains its occurrence-key, concurrency and source admission checks.
        """
        from .subject.contracts import SubjectInput
        from .subject.state import visible

        r = self.runtime
        if not self.restored_specs:
            return
        records = RecordService(r.store)
        for intention in r.subject.pending(scope):
            cycle_row = r.store.db.execute(
                'SELECT * FROM subject_cycles WHERE subject_event_id=? ORDER BY revision DESC LIMIT 1',
                (intention['subject_event_id'],),
            ).fetchone()
            if not cycle_row or not visible(r.store, cycle_row['record_id'], scope, r.config.privacy_classes):
                continue
            cycle = r.subject.result(cycle_row)
            checkpoint = self.restored_specs.get(cycle.proposed_program_id)
            if (not checkpoint or cycle.intention_id != intention['intention_id']
                    or cycle.intention.behavior != 'LEARN'
                    or not visible(r.store, checkpoint, scope, r.config.privacy_classes)):
                continue
            source = r.store.one('subject_events', intention['subject_event_id'])
            if not source or not visible(r.store, source['record_id'], scope, r.config.privacy_classes):
                continue
            event = SubjectInput.model_validate_json(canonical(records.read(source['record_id'])['payload']['input']))
            if event.entity_id != r.config.entity_id or event.privacy_class not in r.config.privacy_classes:
                continue
            self.service().after_cycle(r, cycle, event)

    def capture(self, key, text, scope, parents, *, predicate=None):
        from .contracts import EvidenceInput, Provenance, MemoryCandidate, MemoryType

        memory = MemoryService(self.runtime.store)
        previous = self.runtime.store.db.execute(
            "SELECT observed_time_us FROM continuity_evidence WHERE source_namespace=? AND source_reference=?",
            ("recorded.project.note-retrieval", key),
        ).fetchone()
        now = previous[0] if previous else self.runtime.clock.utc_now_us()
        eid = memory.capture(
            EvidenceInput(
                provenance=Provenance(
                    domain="DEVELOPMENT_PROJECT",
                    source_namespace="recorded.project.note-retrieval",
                    source_reference=key,
                    source_kind="SYSTEM_VERIFICATION",
                ),
                text=text,
                privacy_class="PROJECT",
                observed_time_us=now,
            )
        )
        return memory.add(
            MemoryCandidate(
                entity_id=self.runtime.config.entity_id,
                scope=scope,
                memory_type=MemoryType.EPISODIC,
                epistemic_kind="OBSERVATION",
                source_evidence_id=eid,
                text=text,
                predicate_key=predicate,
                derived_from=tuple(parents),
            )
        )

    def experience(self, snapshot, terms, method, key, *, observation=None):
        from .learning import ExperienceInput, ExperienceService

        r = self.runtime
        parents = tuple(n["memory_id"] for n in snapshot["notes"])
        if observation is None:
            actual = sorted(n["memory_id"] for n in self.evaluator.lookup(method, terms, snapshot))
            expected = self.evaluator.oracle(snapshot, terms)
        else:
            expected, actual = observation
        result = self.capture(
            key,
            canonical(
                {
                    "data": actual,
                    "method": method,
                    "check": "RETAINED_NOTE_LOOKUP_NOT_FACT_TRUTH",
                    "source_stamp": snapshot["stamp"],
                }
            ),
            snapshot["scope"],
            # Notes and relevant question sources share the existing support bound.
            parents + snapshot.get("question_ids", ()),
        )
        experiences = ExperienceService(r.store, r.authority)
        verification = experiences.verify_structured_result(result, digest(expected), r.authority)
        prior = r.store.db.execute(
            "SELECT experience_id FROM experiences WHERE result_memory_id=? AND task_class=? ORDER BY rowid DESC LIMIT 1",
            (result, DOMAIN),
        ).fetchone()
        if prior:
            experiences.get(prior[0])
            return prior[0], result, verification
        eid = experiences.record(
            ExperienceInput(
                context_memory_ids=parents,
                scope=snapshot["scope"],
                task_class=DOMAIN,
                decision=("Check retrieval against explicit project note associations" if "cues" in snapshot
                          else "Check actual retained-note lookup against independent source normalization"),
                result_memory_id=result,
                verification_memory_id=verification,
            )
        )
        return eid, result, verification

    def _saved_episode(self, source_reference):
        store = self.runtime.store
        row = store.db.execute(
            "SELECT evidence_id FROM continuity_evidence WHERE source_namespace='recorded.project.note-retrieval' "
            "AND source_reference=? AND source_revision='1'",
            (source_reference,),
        ).fetchone()
        if row is None:
            return None
        source = MemoryService(store).evidence(row[0])
        if source["privacy_class"] != "PROJECT" or source["source_kind"] != "SYSTEM_VERIFICATION":
            raise CoreError("NOTE_STRATEGY_EPISODE_SOURCE_INVALID")
        evidence = json.loads(store.artifact(source["payload_artifact_id"]))
        return json.loads(evidence["text"])["strategy_episode"]

    def assess(self, selected, snapshot, terms, key, *, observed=None, review_key=None):
        from .world_loop.learning import EpisodeLearning

        r = self.runtime
        lesson_record, _ = selected
        lesson = r.store.db.execute("SELECT lesson_id FROM lessons WHERE record_id=?", (lesson_record,)).fetchone()
        case = case_for(snapshot, terms, "later-use")
        episode = {"episode_key": key, "lesson_id": lesson[0], "case": case.model_dump(mode="json")}
        reference = "episode." + key
        if observed is not None:
            episode['actual_result_digest'] = digest(observed)
            saved = self._saved_episode(reference)
            if saved is not None and "actual_result_digest" not in saved:
                # An older unfinished review did not retain its actual output.
                reference = "observed." + reference
                saved = self._saved_episode(reference)
            if saved is not None:
                # An interrupted review keeps the first captured lookup. Its
                # independent check may be rerun, with the same note snapshot.
                original = LearningCase.model_validate(saved["case"])
                if (saved["episode_key"] != key or saved["lesson_id"] != lesson[0]
                        or any(original.data[field] != case.data[field] for field in ("kind", "scope", "source_stamp"))):
                    raise CoreError("NOTE_STRATEGY_EPISODE_SOURCE_INVALID")
                case, episode = original, saved
        proof = self.capture(
            reference,
            canonical({"strategy_episode": episode}),
            snapshot["scope"],
            tuple(n["memory_id"] for n in snapshot["notes"]) + snapshot.get("question_ids", ()),
        )
        review = EpisodeLearning(
            r.store,
            r.authority,
            scopes=r.config.scopes,
            privacy_classes=r.config.privacy_classes,
            evaluator=self.evaluator,
        )
        try:
            return review.assess(lesson[0], proof, authority=r.authority)
        except CoreError as exc:
            if exc.code != 'NOTE_STRATEGY_EXECUTION_MISMATCH' or review_key is None:
                raise
            with r.store.transaction(
                "world.execution_mismatch",
                {"scope": snapshot["scope"]},
                source_namespace="living.note-retrieval",
                source_key=review_key,
            ) as tx:
                RecordService(r.store).create(
                    tx,
                    kind="RUNTIME_WORK",
                    scope=snapshot["scope"],
                    payload={
                        "kind": "EXECUTION_MISMATCH",
                        "adapter": DOMAIN,
                        "actual_result_digest": episode["actual_result_digest"],
                        "expected_result_digest": digest(case.expected),
                    },
                    memories=(proof,),
                    records=(lesson_record,),
                )
            return None

    def slice(self, scope, *, feedback_only=False):
        r = self.runtime
        if r.work.paused or "PROJECT" not in r.config.privacy_classes:
            return None
        self._feedback_due.pop(scope, None)
        if not feedback_only:
            self.resume_selected(scope)
        try:
            try:
                snapshot = self.evaluator.snapshot(scope, max_notes=self.max_notes)
            except CoreError as exc:
                if exc.code != "NOTE_STRATEGY_SCOPE_BOUND":
                    raise
                snapshot = None
                feedback = self.evaluator.snapshot(scope, max_notes=self.max_notes,
                                                   profile=CUE_EVALUATORS[self.max_notes])
            else:
                feedback = _cue_snapshot(r.store, snapshot) if len(snapshot['notes']) >= 3 else None
        except CoreError as exc:
            if exc.code in {"NOTE_RECALL_TIME_BOUND", "NOTE_RECALL_SAFE_POINT_REQUIRED", "NOTE_STRATEGY_SCOPE_BOUND"}:
                return {"note_retrieval": "DEFER", "reason": exc.code}
            raise
        if snapshot and len(snapshot["notes"]) < 3:
            return None  # no independent practice/evaluation/transfer yet
        if feedback_only and (not feedback or not feedback["questions"]):
            return None
        if feedback and len(feedback['cues']) >= 3:
            for method_id, eligible in self._review_order(feedback):
                count = _practice_count(_cue_rules(feedback)[method_id])
                if feedback_only and not any((mid, terms[0]) in feedback["questions"] for mid, terms in eligible[:count]):
                    # Annotation-only practice can still have a later real
                    # rejection. Recheck the live method without opening a
                    # new study or promoting that rejection into practice.
                    if (not any(terms[0] in feedback["rejected"] for _, terms in eligible[count:])
                            or not qualified_method(r.store, r.authority, r.config.entity_id, scope,
                                                    r.config.privacy_classes, profile=feedback["profile"],
                                                    method_id=method_id)):
                        continue
                review = self._review(feedback, candidates=eligible, cue_method=method_id)
                if review and review["note_retrieval"] != "CHECKED":
                    return review
        if feedback_only:
            return None
        if snapshot is None:
            return {"note_retrieval": "DEFER", "reason": "NOTE_STRATEGY_SCOPE_BOUND"}
        selected = qualified_method(r.store, r.authority, r.config.entity_id, scope, r.config.privacy_classes)
        profile = qualified_query_profile(r.store, selected) if selected else None
        candidates = tuple(text_probes(snapshot))
        if candidates and profile in TEXT_EVALUATORS.values():
            result = self._review({**snapshot, 'profile': TEXT_EVALUATORS[self.max_notes]}, candidates=candidates)
            if result is not None and result['note_retrieval'] != 'CHECKED':
                return result
            # A checked text profile did not use this slice's study admission.
            # Check whole words on the same source snapshot before it changes.
            word_result = self._review(snapshot, whole_tokens=True)
            return word_result if word_result is not None else result
        result = self._review(snapshot)
        if result and (result['note_retrieval'] == 'OFFERED_TO_C'
                       or result.get('reason') in {
                           'NOTE_STRATEGY_EXECUTION_MISMATCH', 'NOTE_STRATEGY_CHECKPOINT_UNAVAILABLE',
                       }):
            return result
        if candidates:
            # A new query shape needs a new trial, never a counterexample to a
            # method that was only qualified for WORDLIKE inputs.
            text_result = self._review({**snapshot, 'profile': TEXT_EVALUATORS[self.max_notes]}, candidates=candidates)
            if text_result is not None:
                return text_result
        return result

    def _review_order(self, feedback):
        """Prioritize observed failures without selecting a lesson for C."""
        families = {}
        rules = _cue_rules(feedback)
        for method, rule in rules.items():
            cases = [(mid, (cue,)) for mid, cue, _ in feedback["cues"] if _mapped_title(rule, cue)]
            if len(cases) >= _practice_count(rule) + 2:
                families[method] = cases
        if len(families) < 2 or not feedback["questions"]:
            return families.items()

        r = self.runtime
        active = {method for _, method, profile, _ in _qualified_methods(
            r.store, r.authority, r.config.entity_id, feedback["scope"], r.config.privacy_classes)
            if profile == feedback["profile"]}

        # Do not discard an alternate wording just to pass a smaller
        # one-example trial. Preserve the older paired review whenever it
        # already covers this family, including failed and pending reviews.
        paired = [set(rows) for method, rows in families.items() if _practice_count(rules[method]) == 2]
        for method in tuple(families):
            rule = rules[method]
            if method not in active and isinstance(rule, dict) and rule.get("single_layout"):
                cases = set(families[method])
                if any(cases <= coverage for coverage in paired):
                    del families[method]

        # A repeated current interest can break a tie between actual misses.
        # It is neither practice material nor authority to change an answer.
        from ..presence.contracts import DAY
        records = RecordService(r.store)
        interests = {}

        def interested(topic):
            if not topic:
                return False
            if topic not in interests:
                row = r.store.db.execute(
                    "SELECT c.record_id,h.privacy_class FROM open_concerns c JOIN continuity_records h "
                    "ON h.record_id=c.record_id WHERE c.concern_key=? AND c.state='INTEREST' "
                    "AND c.encounters>=2 AND c.updated_at_us>=? AND h.scope=? AND h.lifecycle='ACTIVE' "
                    "AND h.privacy_class IN ('PUBLIC','PROJECT')",
                    (digest([feedback["scope"], r.config.entity_id, topic]),
                     r.clock.utc_now_us()-3*DAY, feedback["scope"])).fetchone()
                interests[topic] = bool(row and row[1] in r.config.privacy_classes
                    and records.current_support(row[0]) and records.read(row[0])["payload"]["expected_value"] != "LOW")
            return interests[topic]

        def practice_rows(method):
            return families[method][:_practice_count(_cue_rules(feedback)[method])]

        # Only practice examples may influence ordering. A return
        # is specific to the original private discussion and confers no label.
        discussions = feedback["question_discussions"]
        practice_questions = {
            method: {feedback["questions"][(mid, terms[0])] for mid, terms in practice_rows(method)
                     if (mid, terms[0]) in feedback["questions"]}
            for method in families if method not in active
        }
        topics = {discussions[q][0] for questions in practice_questions.values()
                  for q in questions if q in discussions}
        returns = set()
        if (self.revisited_discussions and topics and feedback["scope"] == r.config.scopes[0]
                and sum(bool(q) for q in practice_questions.values()) >= 2):
            returns = self.revisited_discussions(topics, r.clock.utc_now_us())

        def priority(method):
            # Keep reassessment of live methods ahead of new practice. Only
            # practice provenance may break ties, never later answers or scores.
            if method in active:
                return 3, 0, False, False
            practice = [(mid, terms[0]) for mid, terms in practice_rows(method)]
            questions = practice_questions[method]
            rejected = any(cue in feedback["rejected"] for _, cue in practice)
            # Two distinct corrected misses give stronger evidence of a
            # recurring need than one miss plus an illustrative label.
            return (2 if rejected else int(bool(questions)), len(questions),
                    any(interested(discussions[q][0]) for q in questions if q in discussions),
                    any(discussions.get(q) in returns for q in questions))

        return ((method, families[method]) for method in sorted(families, key=priority, reverse=True))

    def _credited_notes(self, lesson_record, scope, candidates):
        if not candidates:
            return set()
        r = self.runtime
        privacy = tuple(r.config.privacy_classes)
        allowed = ",".join("?" for _ in privacy)
        sources = ",".join("?" for _ in candidates)
        return {
            row[0]
            for row in r.store.db.execute(
                "SELECT DISTINCT used.value FROM strategy_assessments a "
                "JOIN continuity_records c ON c.record_id=a.record_id "
                "JOIN artifacts p ON p.artifact_id=c.payload_artifact_id "
                "JOIN json_each(CAST(p.payload AS TEXT),'$.result.cases[0].actual') used "
                "WHERE a.lesson_id=(SELECT lesson_id FROM lessons WHERE record_id=?) "
                "AND a.verdict='SUCCESS' AND a.episode_key GLOB 'reuse.*' "
                "AND c.scope=? AND c.lifecycle='ACTIVE' "
                f"AND c.privacy_class IN ({allowed}) AND used.value IN ({sources})",
                (lesson_record, scope, *privacy, *candidates),
            )
        }

    def _offer_study(self, scope, key, learning_key, result, verification, *, misses=0):
        from .subject.opportunities import ConcernCue, LearningValue
        from .subject.contracts import SubjectInput
        from ..presence.contracts import RuntimeEvent, Cause

        r = self.runtime
        cue = ConcernCue(
            cue_kind="OPEN_LOOP",
            motivation_source="CAPABILITY_GAP",
            topic_key="note-retrieval",
            program_id=learning_key,
            possible_behaviors=("LEARN", "WATCH", "REST"),
            learning_value=LearningValue(
                goal_value="HIGH" if misses else "RELEVANT",
                future_reuse="HIGH" if misses >= 2 else "RELEVANT",
                relationship_relevance="RELEVANT" if misses else "LOW",
            ),
        )
        source = self.capture(
            "cue." + key,
            cue.model_dump_json(),
            scope,
            (result, verification),
            predicate="concern.note-retrieval." + key[:24],
        )
        now = MemoryService(r.store).read(source)["observed_time_us"]
        event = SubjectInput(
            domain="SOURCED_LIFE", source_key="local.note-retrieval." + key,
            kind="WAKE", origin="SELF_WAKE", entity_id=r.config.entity_id,
            scope=scope, privacy_class="PROJECT", observed_at_us=now,
            source_memory_ids=(source,), task_class=DOMAIN,
        )
        return r.submit(RuntimeEvent(
            event_type="SELF_EVENT", trigger="SELF_TRIGGER", input=event,
            causes=(Cause(kind="MEMORY", reference_id=source),), due_at_us=now, priority=0,
        ))

    def _finish_review(self, snapshot, key, gap_count, study):
        with self.runtime.store.transaction(
            "living.note_retrieval_reviewed",
            {"study_queue_id": study, "source_stamp": snapshot["stamp"], "scope": snapshot["scope"],
             "gap_count": gap_count, "review_version": 2},
            source_namespace="living.note-retrieval",
            source_key=key,
        ):
            pass
        return {"note_retrieval": "OFFERED_TO_C" if study else "CHECKED", "queue_id": study}

    def _resume_study(self, snapshot, key, learning_key, checkpoint):
        store = self.runtime.store
        records = RecordService(store)
        deferred = {"note_retrieval": "DEFER", "reason": "NOTE_STRATEGY_CHECKPOINT_UNAVAILABLE"}
        if self.restored_specs.get(learning_key) != checkpoint:
            self.restore()
        if self.restored_specs.get(learning_key) != checkpoint or not records.current_support(checkpoint):
            return deferred
        support = records.support(checkpoint)
        if len(support) != 2:
            return deferred
        proof = store.db.execute(
            "SELECT e.result_memory_id, e.verification_memory_id FROM experiences e "
            "JOIN continuity_records c ON c.record_id=e.record_id "
            "WHERE e.task_class=? AND e.outcome='FAILURE' AND c.lifecycle='ACTIVE' AND c.scope=? "
            "AND e.result_memory_id IN (?,?) AND e.verification_memory_id IN (?,?)",
            (DOMAIN, snapshot["scope"], *support, *support),
        ).fetchone()
        if proof is None:
            return deferred
        body = records.read(checkpoint)["payload"]
        misses = body.get("practice_misses", 0)
        study = self._offer_study(snapshot["scope"], key, learning_key, *proof, misses=misses)
        return self._finish_review(snapshot, key, body.get('review_gaps', 3), study)

    def _suspended_word_review(self, snapshot, key):
        """A prior failure is comparison evidence only, never a live strategy."""
        store = self.runtime.store
        # Use the indexed episode identity before querying its assessment.
        if not store.db.execute(
            "SELECT 1 FROM continuity_evidence WHERE source_namespace='recorded.project.note-retrieval' "
            "AND source_reference=? AND source_revision='1' AND state='AVAILABLE'",
            ("episode.counter." + key[:24],),
        ).fetchone():
            return None
        row = store.db.execute(
            "SELECT a.record_id FROM strategy_assessments a JOIN lessons l USING(lesson_id) "
            "JOIN continuity_records c ON c.record_id=a.record_id "
            "WHERE l.task_class=? AND l.state='SUSPENDED' AND a.verdict='COUNTEREXAMPLE' "
            "AND a.episode_key=? AND c.lifecycle='ACTIVE' AND c.scope=? AND c.privacy_class='PROJECT'",
            (DOMAIN, "counter." + key[:24], snapshot['scope']),
        ).fetchone()
        records = RecordService(store)
        if not row or not records.current_support(row[0]):
            return None
        body = records.read(row[0])['payload']
        case = body['episode']['case']
        if (body['method'] == 'UNICODE_WORDS' and case['data']['source_stamp'] == snapshot['stamp']
                and case['data']['kind'] == snapshot_evaluator(snapshot)):
            return body['method']

    def _review(self, snapshot, *, candidates=None, whole_tokens=False, cue_method=None):
        r = self.runtime
        scope = snapshot['scope']
        profile = snapshot_evaluator(snapshot)
        is_cue = profile in CUE_EVALUATORS.values()
        if is_cue:
            # An unrelated correction should neither retrigger a completed
            # comparison nor cause its counterexample to retire another rule.
            members = {(mid, terms[0]) for mid, terms in candidates}
            rows = [row for row in snapshot['cues'] if row[:2] in members]
            rejections = [snapshot['rejected'][cue] for _, cue, _ in rows if cue in snapshot.get('rejected', {})]
            stamp = digest([rows, rejections] if rejections else rows)
            questions = tuple(dict.fromkeys(q for key, q in snapshot['questions'].items() if key in members))
            if len(questions) + len(snapshot["notes"]) > 64:
                return None  # This family cannot be proved within the original source bound.
            snapshot = {**snapshot, 'question_ids': questions}
        else:
            stamp = snapshot["stamp"]
        key_parts = [r.config.entity_id, scope, stamp,
                     *([self.max_notes] if self.max_notes != MAX_NOTES else []),
                     *([profile] if profile in TEXT_EVALUATORS.values() else [])]
        # A whole-token follow-up has not explored prefixes. Keep its durable
        # completion separate from the ordinary word-first review.
        if whole_tokens:
            key_parts.append('whole-tokens')
        practice_count = 2
        split = 3
        if is_cue:
            rule = _cue_rules(snapshot).get(cue_method)
            practice_count = _practice_count(rule)
            if practice_count == 1:
                split = 2
                key_parts.extend([cue_method, split])
            elif isinstance(rule, dict) and (rule.get("movable_fields") or rule.get("crossed_headings")):
                split = _order_holdout_split(rule, candidates)
                if split and (split > 3 or rule.get("role_mixes") or rule.get("held_positions")
                              or rule.get("paired_questions") or rule.get("crossed_headings") or rule.get("clause_separator")):
                    # Old CHECKED receipts never evaluated these partitions.
                    key_parts.extend([cue_method, split])
        key = digest(key_parts)
        if is_cue and questions:
            # Keep the original key for retries, including pre-upgrade
            # checkpoints. A replacement turn can have the exact same cue
            # and note as a withdrawn holdout. Require a new source before
            # allowing a fresh comparison. Never reopen the old lesson.
            retired = r.store.db.execute(
                "SELECT record_id FROM continuity_records WHERE target_id=? AND scope=? "
                "AND record_kind='RUNTIME_WORK' AND privacy_class='PROJECT' AND lifecycle='DELETED'",
                ("learn.note-retrieval." + key[:24], scope),
            ).fetchone()
            if retired and r.store.db.execute(
                "SELECT 1 FROM json_each(?) q WHERE NOT EXISTS ("
                "SELECT 1 FROM record_dependencies d JOIN memory_dependencies m ON m.memory_id=d.parent_id "
                "WHERE d.record_id=? AND d.parent_kind='MEMORY' AND m.parent_kind='MEMORY' "
                "AND m.parent_id=q.value) LIMIT 1", (canonical(questions), retired[0]),
            ).fetchone():
                key = digest([key, questions])
        reviewed = "SELECT data_json FROM events WHERE source_namespace='living.note-retrieval' AND source_key=?"
        prior = r.store.db.execute(reviewed, (key,)).fetchone()
        prefix_review = profile in (EVALUATOR, EXPANDED_EVALUATOR) and not whole_tokens
        original_key = key
        if prior:
            # Older owners could suspend the word method and record two
            # failures without checking for a distinct success to preserve.
            receipt = json.loads(prior[0])['data']
            if (not prefix_review or receipt.get('review_version') or receipt.get('study_queue_id')
                    or receipt.get('gap_count') != 2):
                return None
            key = digest([key, 'preserve-independent-word'])
            if r.store.db.execute(reviewed, (key,)).fetchone():
                return None
        learning_key = "learn.note-retrieval." + key[:24]
        checkpoint = r.store.db.execute(
            "SELECT record_id FROM continuity_records WHERE record_kind='RUNTIME_WORK' "
            "AND target_id=? AND scope=? AND privacy_class='PROJECT' AND lifecycle='ACTIVE'",
            (learning_key, scope),
        ).fetchone()
        if checkpoint:
            # A cut after the checkpoint may occur before D accepted the cue.
            # Keep the persisted study and checked gap together on replay.
            return self._resume_study(snapshot, key, learning_key, checkpoint[0])
        # Capacity and query shape belong to the independent evaluator profile.
        # A newer lesson for another profile does not replace this method.
        selected = qualified_method(r.store, r.authority, r.config.entity_id, scope, r.config.privacy_classes,
                                    profile=profile, method_id=cue_method)
        # Also cover interruption between G's suspension and D's checkpoint.
        suspended = self._suspended_word_review(snapshot, original_key) if prefix_review and not selected else None
        if prior and not suspended:
            return None
        gaps = []
        checked = []
        observations = {}
        study_inputs = set()
        method = selected[1] if selected else suspended or "IDENTITY"
        if candidates is None:
            candidates = probes(snapshot, partial=bool(selected or suspended) and not whole_tokens, whole_tokens=whole_tokens)
        for mid, terms in candidates:
            # Same snapshot and method. Keep each source for later-use evidence,
            # but execute an identical query only once during this review.
            terms = tuple(terms)
            if terms not in observations:
                expected = self.evaluator.oracle(snapshot, terms)
                literal = self.evaluator.lookup('IDENTITY', terms, snapshot)
                actual_rows = self.evaluator.after_literal(method, terms, snapshot, literal)
                observations[terms] = expected, sorted(n["memory_id"] for n in actual_rows), bool(literal)
            expected, actual, literal = observations[terms]
            checked.append((mid, terms, expected, actual, literal))
            if actual != expected and expected and mid not in {gap[0] for gap in gaps}:
                # Different notes can yield the same probe or share the spacing
                # near-miss in study_cases. Never split one family across G's holdouts.
                family = tuple(" ".join(term.casefold().split()) for term in terms)
                if family in study_inputs:
                    continue
                study_inputs.add(family)
                gaps.append((mid, terms, expected, actual))
                if not is_cue and len(gaps) == 3:
                    break
        # Source changes cannot turn a timeout/unknown into a counterexample.
        # Only an actually executed discrepancy suspends an existing method.
        if selected and gaps:
            _, terms, _, actual = gaps[0]
            if self.assess(selected, snapshot, terms, "counter." + key[:24], observed=actual, review_key=key) is None:
                return {'note_retrieval':'DEFER', 'reason':'NOTE_STRATEGY_EXECUTION_MISMATCH'}
        elif selected:
            from .subject.experience_need import readable_ancestry

            support, incomplete = readable_ancestry(
                r.store, RecordService(r.store).support(selected[0]), scope, r.config.privacy_classes
            )
            if not incomplete:
                # Only normalized hits on a note outside the training ancestry
                # can be new evidence. A snapshot can change without adding one.
                reusable = [
                    (mid, terms, actual)
                    for mid, terms, expected, actual, literal in checked
                    if mid not in support and mid in expected and not literal and actual == expected
                ]
                credited = self._credited_notes(selected[0], scope, tuple(dict.fromkeys(mid for mid, _, _ in reusable)))
                later = next(((terms, actual) for mid, terms, actual in reusable if mid not in credited), None)
                if later and self.assess(selected, snapshot, later[0], "reuse." + key[:24],
                                         observed=later[1], review_key=key) is None:
                    return {'note_retrieval':'DEFER', 'reason':'NOTE_STRATEGY_EXECUTION_MISMATCH'}
        if is_cue:
            # Only an actual rejected prediction can teach overriding a literal
            # match. Require the same mistake in every independent partition.
            redirect = isinstance(rule, dict) and "instead_of" in rule
            if (selected or not 2 <= len(checked) - practice_count <= 9 or len(gaps) != len(checked)
                    or any(literal != redirect or expected != [mid]
                           or (literal and actual != [snapshot["rejected"].get(terms[0], (None,))[0]])
                           for mid, terms, expected, actual, literal in checked)):
                return self._finish_review(snapshot, key, len(gaps), None)
            if isinstance(rule, dict) and "forms" in rule:
                # Require both unseen combinations for every exchanged feature.
                exchanged = any(rule.get(k) for k in (
                    "swapped_endings", "swapped_prefixes", "swapped_widths", "swapped_title_marks", "reversed_clauses"))
                required = rule["forms"][2:] if exchanged else rule["forms"]
                if rule.get("single_layout"):
                    if not _independent_rotations(rule, gaps):
                        return self._finish_review(snapshot, key, len(gaps), None)
                elif rule.get("fronted_heading"):
                    # Evaluation repeats the original frame on a different
                    # title. Transfer must exercise the unpractised order.
                    if not _fronted_holdouts(rule["forms"], gaps, split):
                        return self._finish_review(snapshot, key, len(gaps), None)
                elif rule.get("movable_fields") or rule.get("crossed_headings"):
                    if split is None:
                        return self._finish_review(snapshot, key, len(gaps), None)
                elif not all(any(_mapped_title(form, row[1][0]) for row in gaps[2:]) for form in required):
                    return self._finish_review(snapshot, key, len(gaps), None)
            hypotheses = (cue_method,)
            practice = tuple(case_for(snapshot, row[1], f'practice-{i}') for i, row in enumerate(gaps[:practice_count]))
            evaluation = tuple(case_for(snapshot, row[1], f'evaluation-{i}' if i else 'evaluation')
                               for i, row in enumerate(gaps[practice_count:split]))
            transfer = tuple(case_for(snapshot, row[1], f'transfer-{i}') for i, row in enumerate(gaps[split:]))
        elif len(gaps) >= 3 or (len(gaps) == 2 and prefix_review and method == 'UNICODE_WORDS'):
            # A failed normalizer can still have answered whole words that
            # literal lookup could not. Hold one such success out, alongside
            # a second failing prefix. Never promote it to a practice miss.
            transfer_terms = gaps[2][1] if len(gaps) >= 3 else None
            if transfer_terms is None:
                occupied = {mid for mid, _, _, _ in gaps}
                if any(expected != [mid] for mid, _, expected, _ in gaps):
                    return self._finish_review(snapshot, key, len(gaps), None)
                transfer_terms = next((
                    terms for mid, terms, expected, actual, literal in checked
                    if not literal and expected == actual == [mid] and mid not in occupied
                    and all(terms[0].casefold() != row[1][0].casefold() for row in gaps)
                ), None)
                if not transfer_terms:
                    return self._finish_review(snapshot, key, len(gaps), None)
            hypotheses = QUALIFICATION_METHODS[profile][1:]
            practice = study_cases(snapshot, gaps[0][1], "practice")
            evaluation = study_cases(snapshot, gaps[1][1], "evaluation")
            transfer = study_cases(snapshot, transfer_terms, "transfer")
        else:
            return self._finish_review(snapshot, key, len(gaps), None)
        from .open_agency.learning import LearningSpec
        service = self.service()
        # Registry holds executable configurations, not authoritative history.
        # Do not evict another domain or an unfinished/UNKNOWN study.
        for old in tuple(service.specs):
            if (
                old.startswith("learn.note-retrieval.")
                and not r.store.db.execute(
                    "SELECT 1 FROM jobs j JOIN continuity_records c ON c.record_id=j.record_id "
                    "WHERE c.target_id=? AND j.state NOT IN ('DONE','CANCELLED')",
                    (old,),
                ).fetchone()
            ):
                service.specs.pop(old)
        if len(service.specs) >= 16:
            return {"note_retrieval": "DEFER", "reason": "LEARNING_POLICY_BOUND"}
        # Preserve chronological practice but ground the need in the
        # corrected lookup when the annotation predates that failure.
        corrected = {snapshot["questions"][(row[0], row[1][0])]: row for row in gaps[:practice_count]
                     if is_cue and (row[0], row[1][0]) in snapshot["questions"]}
        _, first_terms, expected, observed = next(iter(corrected.values()), gaps[0])
        spec = LearningSpec(
            learning_key=learning_key,
            domain=DOMAIN,
            baseline_method="IDENTITY",
            hypotheses=hypotheses,
            hypothesis_policy="PRACTICE_COMPARE",
            practice=practice, evaluation=evaluation, transfer=transfer,
        )
        service.specs[learning_key] = spec
        # A cut before publishing the course leaves a real checked result.
        # A retry for a different probe needs its own result and verifier.
        proof_key = "gap." + digest([key, method, first_terms, expected, observed])
        _, result, verification = self.experience(
            snapshot, first_terms, method, proof_key, observation=(expected, observed),
        )
        # Freeze the value of the practice evidence for D replay. A
        # holdout, however convincing, must not affect C's learning motive.
        misses = len(corrected)
        with r.store.transaction("living.note_retrieval_spec") as tx:
            RecordService(r.store).create(
                tx, kind="RUNTIME_WORK", scope=scope, target_id=learning_key,
                payload={"kind": profile, "entity_id": r.config.entity_id, "spec": spec.model_dump(mode="json"),
                         "practice_misses": misses, "review_gaps": len(gaps)},
                memories=(result, verification),
            )
        study = self._offer_study(scope, key, learning_key, result, verification, misses=misses)
        return self._finish_review(snapshot, key, len(gaps), study)
