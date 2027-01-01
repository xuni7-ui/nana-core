"""Replay a controlled retrieval change with a stopped single-writer binary rollback.

Run with the older installation's .venv/bin/python -I -B and pass the two
installed roots and the test environment's site-packages. No existing home,
provider, archive extraction, release admission or production switch.
"""

import argparse
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

BASE = "59e206898f20c317ff17e0d205b97e035a09f1e916c3c81e13faa899ed60c46c"
CANDIDATE = "1a66159edf9937c2cb02fb8dbc94e972530e04f9747989aa571b62d516417a0c"


CHRONOLOGICAL_CANDIDATE = "4ba7ee780ee3d51095a7439532ddccfd8a299bb528c7d76ffb768a51726f1333"
PAIRED_CANDIDATE = "d5e3fde36f8ba9656f8d6f365d7cabf0424a3b2f0eafdae01eaa8ecbb2857966"
ORDER_BASE = "80018d02bc93999d1fe0a8727a62e83cacc37bf4c7fc435efd900b3e0b377f95"
ORDER_CANDIDATE = "a31553b595299219c3da9c1f43a85bb6a95a3d4432c6fb37d069c0c54351271f"
SENTENCE_CANDIDATE = "0fee7f442a3e2d94d1c33a557c3b930ffceaaf3f7f390469f17ea673a17261ea"
RETURNING_CANDIDATE = "80c409aa3cf6e160ad6804204e19234a306efc90fc4297258295177fb47df870"
COMBINED_CANDIDATE = "03a8a1bf24365339d7fec9e523d27d861ff2a2a959a3ef300924e9425ec1e826"
TEAM_CANDIDATE = "edb6fe0a2dc8138a440d0eb743b87643fe6aa1051fa9992a2baa58afcb99727b"
OPENING_CANDIDATE = "eef99aafe36bea07fe3a50ea44c45fc1a68456bbde94ef50fae13f912407c12a"
POSITION_CANDIDATE = "2e0c5cd87520c3f34b4b896504b066d5f6012ec764a72168752a22dd4d888f00"
REPAIRED_CANDIDATE = "1187c557c5bb2059aafeae34942f60455fbcc9c7ad92977c2015743a96a4fbbc"
MOVED_BASE = "ccd3b8b1a3414934ca5632a0c2c0a47de85f2544e01b4c034691975e0b49718b"
TITLE_CANDIDATE = "4990201016a5409289f0cf41c1dfb822e90f726751a1b8d58a9f2216fe237e85"
PLAIN_BASE = "a8d98f70803020610b7b3e7e71f0f8f3e0efa56050b13a56edd3e3db5f14f1c7"
PLAIN_CANDIDATE = "216ebb410b35d3b8cf28a5a57796e847ecde8ec5118fa0a5ced98733657f464c"
FRONTED_CANDIDATE = "4c50e8b3d5ba53a0cdd34732a015d7468701f405b9acf8ebe611d40af00e63ae"
PERSON_BASE = "78e5b9b85362800427ec0fc0ba8fae2ae629370ef369e9296f41daf46fec82e6"
PERSON_CANDIDATE = "95155aac4663f08838bd2416c185922cd88ab2ce3ba123827d9f0a53d9f3ac99"
MOVED_CANDIDATE = "eb8e9968a91a7934f82297e0afafdf5f7c4eb1ecc7785f24e3f5977dfe6a694e"
SHADOW_CANDIDATE = "1daface3ccefdce85b8bc8bd0ead369149e2936a322d1b02f1a6f47490526908"


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify_install(root, fingerprint):
    manifest = (root / "SHA256SUMS").read_bytes()
    check(hashlib.sha256(manifest).hexdigest() == fingerprint, "UNEXPECTED_BUILD")
    for line in manifest.decode().splitlines():
        expected, name = line.split("  ", 1)
        path = root / name
        check(path.resolve() == path and hashlib.sha256(path.read_bytes()).hexdigest() == expected, name)


def run(bundle, deps, fixtures, work, operations, epoch, *, fault=None):
    runtime = str(Path(sys.base_prefix).resolve())
    args = [
        "bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", runtime, runtime, "--ro-bind", str(bundle / "src"), "/bundle/src",
        "--ro-bind", str(bundle / "materials"), "/bundle/materials",
        "--ro-bind", str(bundle / ".venv"), "/bundle/.venv",
        "--ro-bind", str(fixtures), "/fixtures", "--ro-bind", str(deps), "/deps",
        "--bind", str(work), "/run", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", "/tmp", "--chdir", "/run",
        "/bundle/.venv/bin/python", "-I", "-B", "/fixtures/phase.py",
    ]
    if fault:
        args[-4:-4] = ["--ro-bind", str(fault), "/bundle/src/nana_core/continuity/retrieval_growth.py"]
    request = dict(when=1791590400000000 + epoch * 86400000000, init=epoch == 0, inputs=operations)
    subprocess.run(args, input=json.dumps(request).encode(), stdout=subprocess.DEVNULL, timeout=45, check=True)


@contextmanager
def stopped_copy(work):
    """Never retain a SQLite handle in the next owner's mount namespace."""
    source = work / "life/subject/self.db"
    with tempfile.TemporaryDirectory(dir=work.parent) as tmp:
        home = Path(tmp)
        target = home / "subject"
        target.mkdir()
        shutil.copyfile(source, target / source.name)
        wal = source.with_name("self.db-wal")
        if wal.exists():
            shutil.copyfile(wal, target / wal.name)
        # Reconstruct the shared-memory index locally from the stopped WAL.
        yield home


def check_request_sequence(db, exchanges, queries):
    """Verify stored model inputs independently of the final utterance."""
    requests = db.execute(
        "SELECT c.request_id,a.payload FROM cognitive_requests c "
        "JOIN continuity_records r ON r.record_id=c.record_id "
        "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
        "WHERE r.record_kind='COGNITION_REQUEST' AND r.lifecycle='ACTIVE' ORDER BY c.rowid"
    )
    for item, (_, answer, _) in zip(exchanges, queries, strict=True):
        for role in ("INTERPRET", "SOCIAL"):
            row = next(requests, None)
            check(row is not None, "MISSING_MODEL_INPUT")
            request = json.loads(row[1])["request"]
            check(request["request_id"] == row[0] and request["cognitive_role"] == role
                  and item["user_memory_id"] in request["primary_source_refs"], "WRONG_MODEL_INPUT")
            supplied = []
            for block in json.loads(request["context_json"])["blocks"]:
                if block["kind"] != "MEMORY":
                    continue
                memory = json.loads(block["data_json"])
                if memory["memory_type"] == "SEMANTIC" and memory["epistemic_kind"] == "STATEMENT":
                    supplied.append((memory["memory_id"], memory["text"]))
            expected = [] if role == "INTERPRET" or answer is None else [(item["recall_prediction_id"], answer)]
            check(supplied == expected, "WRONG_NOTE_VISIBILITY")
    check(next(requests, None) is None, "EXTRA_MODEL_INPUT")


def observe(path, epoch, queries, history, lessons, calls):
    """Use the stopped Store and old schema. Never score the worker's stdout."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "STORE_INTEGRITY")
        check(db.execute("SELECT epoch,state FROM runtime_lease").fetchall() == [(epoch, "STOPPED")], "OWNER")
        check(not db.execute("SELECT 1 FROM actions").fetchone(), "UNEXPECTED_ACTION")
        counts = db.execute("SELECT count(*),count(*) FILTER (WHERE state='PROPOSED' AND actual_cost_micro=0) "
                            "FROM cognitive_requests WHERE owner_epoch=?", (epoch,)).fetchone()
        check(counts == (calls, calls), "INCOMPLETE_OR_PAID")
        current = dict(db.execute("SELECT m.memory_id,a.payload FROM memories m JOIN artifacts a "
                                  "ON m.payload_artifact_id=a.artifact_id WHERE m.lifecycle='ACTIVE' "
                                  "AND m.privacy_class='PROJECT' AND m.epistemic_kind='STATEMENT'"))
        check(history.items() <= current.items(), "LOST_HISTORY")
        history.update(current)
        states = dict(db.execute("SELECT record_id,state FROM lessons WHERE task_class='retrieval.notes'"))
        check(lessons <= states.keys(), "LOST_LESSON")
        lessons.update(states)
        records = db.execute(
            "SELECT a.payload FROM continuity_records r JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
            "WHERE r.record_kind='RELATIONSHIP_EVENT' AND r.lifecycle='ACTIVE' ORDER BY r.rowid"
        )
        exchanges = [row for body, in records if (row := json.loads(body)).get("person_kind") == "CONVERSATION_EXCHANGE"]
        check(len(exchanges) == len(queries), "MISSING_OR_EXTRA_REPLY")
        for item, (question, answer, learned) in zip(exchanges, queries, strict=True):
            check(item["user_statement"] == question, "WRONG_QUESTION")
            if answer is None:
                check(item["judgment"] == "ASK" and not item.get("recall_prediction_id")
                      and item["assistant_utterance"] == "SYNTHETIC no supplied note", "UNSUPPORTED_ANSWER")
                continue
            source = item.get("recall_prediction_id")
            check(source in item["render_memory_refs"] and current.get(source) == answer.encode()
                  and item["judgment"] == "WATCH"
                  and item["assistant_utterance"] == "SYNTHETIC supplied user statement: " + answer, "BAD_TRANSFER")
            if learned:
                check(item.get("recall_lesson_record_id") in lessons, "NO_LESSON")
        check_request_sequence(db, exchanges, queries)
        return len(states)


def note(key, text, cue=None):
    return "note", key, (text, cue)


def ask(text, answer=None, *, learned=False, terms=None):
    # Only the input part is sent into the sandbox.
    return "ask", (text, answer, learned), (text, terms)


def phases(old, new, *, paired=False, chronological=False, same_order=False, sentence=False, returning=False, combined=False, team=False, opening=False, position=False, moved=False):
    def wording(text, *, written=False, exchange=False):
        rendered = format_roles(text, written=written, exchange=exchange)
        if opening or (position and not written):
            roles, question = rendered.rsplit("。", 1)
            return question + roles
        return rendered

    def format_roles(text, *, written, exchange):
        if same_order:
            if written != (combined and exchange):
                text = text.replace("领队是", "负责带队的")
            if written:
                text = (text.replace("解说是", "负责讲解的")
                        .replace("、", "；").replace("，去哪集合？", "；碰头地点呢？"))
                return text.replace("；碰头", "。碰头") if sentence else text
            if sentence:
                text = text.replace("，去哪", "。去哪")
            return text.replace("、", "，")
        if not paired:
            return text
        marked = text.replace("展出", "展出是")
        return marked.replace("是", "：") if written else marked

    study = ("study", None, None)
    legacy = ask("ORION", "SYNTHETIC ＯＲＩＯＮ window Thursday", learned=True)
    first = "展览·北辰\n队长：青田\n讲解：青山\n东馆"
    second = "展览·北辰\n队长：青山\n讲解：青田\n西馆"
    terms = ["青田", "北辰", "青山"]
    east = wording("解说是青山、领队是青田、展出北辰，去哪集合？", exchange=True)
    west = wording("领队是青山、展出北辰、解说是青田，去哪集合？", written=True, exchange=True)
    gap = ask(east, terms=terms)
    swapped = ask(west, second, learned=True, terms=terms)
    receipt = "回程凭证\n约在红楼"
    return_trip = ask("回程凭证", receipt)
    change = "转场便笺\n下一站青城"
    wide = [note(f"wide{i}", f"SYNTHETIC {word} window Thursday")
            for i, word in enumerate(("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡ"))]
    familiar = note("familiar", "展览·清风\n队长：秋水\n讲解：溪流\n大厅",
                    wording("展出清风、领队是秋水、解说是溪流，去哪集合？"))
    leader = "秋山" if returning else "云虹"
    guide = "南风" if team else "秋雨"
    later = (f"展出落日、领队是{leader}、解说是{guide}，去哪集合？" if same_order
             else f"领队是{leader}、解说是{guide}、展出落日，去哪集合？")
    if moved:
        later = f"展出落日、解说是{guide}、领队是{leader}，去哪集合？"
    yield old, [*wide, study, note("alpha", first), note("bravo", second)]
    yield old, [
        ask(wording("展出沧海、领队是秋山、解说是南风，去哪集合？")),
        note("one", "展览·沧海\n队长：秋山\n讲解：南风\n大厅", "correct"),
        note("two", f"展览·落日\n队长：{leader}\n讲解：{guide}\n大厅", wording(later, written=True)),
        *([familiar] if chronological else []),
        note("three", "展览·流云\n队长：雪松\n讲解：山岩\n大厅", wording("解说是山岩、展出流云、领队是雪松，去哪集合？", exchange=True)),
        note("four", "展览·月色\n队长：飞雪\n讲解：小白\n大厅", wording(
            "领队是飞雪、解说是小白、展出月色，去哪集合？" if same_order else "展出月色、解说是小白、领队是飞雪，去哪集合？",
            written=True, exchange=True)),
        study, gap, legacy,
    ]
    yield new, [study]
    yield new, [ask(east, first, learned=True, terms=terms), swapped, legacy, note("receipt", receipt), return_trip]
    # This older reader already understands both styles. It should use
    # the new trial's lesson after rollback, even though it could not
    # choose the new chronological evaluation split itself.
    rollback = ask(east, first, learned=True, terms=terms) if chronological else gap
    yield old, [return_trip, legacy, rollback, note("change", change)]
    yield new, [ask("转场便笺", change), return_trip, swapped, legacy]


def person_phases(old, new):
    """Learn on the prior release. Keep both role probes off the unsafe rollback path."""
    study = ("study", None, None)
    legacy = ask("ORION", "SYNTHETIC ＯＲＩＯＮ window Thursday", learned=True)
    wide = [note(f"wide{i}", f"SYNTHETIC {word} window Thursday")
            for i, word in enumerate(("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡＳ"))]
    first = "排练单·春潮\n领队：海燕\n助理：雪松\n林荫道"
    second = "排练单·夏雨\n领队：竹影\n紫藤路"
    gain = ask("《春潮》海燕的资料去哪领？", first, terms=["海燕"], learned=True)
    other = ask("《夏雨》竹影的资料去哪领？", second, terms=["竹影"], learned=True)
    receipt = "回程凭证\n约在红楼"
    trip = ask("回程凭证", receipt)
    yield old, [*wide, study, note("alpha", first)]
    yield old, [
        ask("流云的《春溪》资料去哪领？", terms=["春溪"]),
        note("one", "排练单·春溪\n领队：流云\n松林街", "correct"),
        note("two", "排练单·南风\n领队：林青\n紫藤桥", "林青的《南风》资料去哪领？"),
        note("three", "排练单·山海\n领队：青竹\n北门", "《山海》青竹的资料去哪领？"),
        note("other", "排练单·春潮\n领队：雪松\n助理：海燕\n荷花路"),
        study, legacy,
    ]
    yield new, [note("bravo", second), legacy]
    yield new, [gain, other, legacy, note("receipt", receipt), trip]
    yield new, [trip, legacy, gain, other]


def reject_wrong_role(old, deps, fixtures, work, identity, queries, history, lessons, probe, distractor, epoch):
    """Require the pinned old regression on a disposable stopped copy, never on the primary."""
    from nana_core.life.live_api.supervisor import existing_identity

    branch = work.parent / "rollback"
    shutil.copytree(work, branch, ignore=shutil.ignore_patterns("self.db-shm"))
    run(old, deps, fixtures, branch, [("ask", None, probe[2])], epoch)
    with stopped_copy(branch) as home:
        check(existing_identity(home) == identity, "ROLLBACK_LINEAGE_OR_OPEN_REQUEST")
        path = home / "subject/self.db"
        try:
            observe(path, epoch + 1, [*queries, probe[1]], dict(history), set(lessons), 2)
        except ValueError as exc:
            if str(exc) != "BAD_TRANSFER":
                raise
        else:
            raise ValueError("MISSING_PINNED_REGRESSION")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            payload, = db.execute(
                "SELECT a.payload FROM continuity_records r JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
                "WHERE r.record_kind='RELATIONSHIP_EVENT' AND r.lifecycle='ACTIVE' "
                "AND json_extract(a.payload,'$.person_kind')='CONVERSATION_EXCHANGE' ORDER BY r.rowid DESC LIMIT 1"
            ).fetchone()
            item = json.loads(payload)
            body, = db.execute(
                "SELECT a.payload FROM cognitive_requests c JOIN continuity_records r ON r.record_id=c.record_id "
                "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id WHERE c.owner_epoch=? ORDER BY c.rowid DESC LIMIT 1",
                (epoch + 1,),
            ).fetchone()
            request = json.loads(body)["request"]
            supplied = [json.loads(block["data_json"]) for block in json.loads(request["context_json"])["blocks"]
                        if block["kind"] == "MEMORY"]
            # Either note can render first. The regression is exposing both
            # competing roles to SOCIAL even as the subject asks for clarity.
            check(item["judgment"] == "ASK" and not item.get("recall_prediction_id")
                  and request["cognitive_role"] == "SOCIAL" and item["user_memory_id"] in request["primary_source_refs"]
                  and {m["text"] for m in supplied if m["memory_type"] == "SEMANTIC"
                       and m["epistemic_kind"] == "STATEMENT"} == {probe[1][1], distractor},
                  "DIFFERENT_ROLLBACK_FAILURE")
    shutil.rmtree(branch)
    print("OLD_ROLE_REJECTED", epoch, flush=True)


def title_phases(old, new, *, plain=False, fronted=False):
    """Transfer a corrected miss to a new title and new wording after upgrade."""
    study = ("study", None, None)
    legacy = ask("ORION", "SYNTHETIC ＯＲＩＯＮ window Thursday", learned=True)
    wide = [note(f"wide{i}", f"SYNTHETIC {word} window Thursday")
            for i, word in enumerate(("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡＳ"))]
    first, second = "放映日程·Silver River\n星期三", "放映日程·夏雨\n星期一"
    if fronted:
        first = "放映日程·春潮\n星期三"
    question = "《春潮》重映定在哪天？" if fronted else "重映Silver River定在哪天"
    gap = ask(question)
    gain = ask(question, first, learned=True)
    def revisit(title):
        if fronted:
            return f"《{title}》重映定在哪天？"
        return "再看" + (title if plain else f"《{title}》") + "是什么时候"

    other = ask(revisit("夏雨"), second, learned=True)
    receipt, change = "回程凭证\n约在红楼", "转场便笺\n下一站青城"
    trip = ask("回程凭证", receipt)
    yield old, [*wide, study, note("alpha", first), note("bravo", second)]
    if fronted:
        yield old, [
            ask("重映《春溪》定在哪天？"),
            note("one", "放映日程·春溪\n周六", "correct"),
            note("two", "放映日程·南风\n周一", "重映《南风》定在哪天？"),
            note("three", "放映日程·山海\n周二", revisit("山海")),
            note("other", "取票日程·春潮\n周日"),
            study, gap, legacy,
        ]
    else:
        yield old, [
            ask("重映《春溪》是什么时候"),
            note("one", "放映日程·春溪\n周六", "correct"),
            note("two", "放映日程·Red Earth\n周一", "再看Red Earth定在哪天"),
            note("three", "放映日程·Dark Sky\n周二", "重映Dark Sky定在哪天"),
            note("four", "放映日程·南风\n周五", revisit("南风")),
            study, gap, legacy,
        ]
    yield new, [study]
    yield new, [gain, other, legacy, note("receipt", receipt), trip]
    yield old, [trip, legacy, gap, note("change", change)]
    yield new, [ask("转场便笺", change), trip, other, legacy]


def shadow_check(old, new, deps, fixtures, work, identity, queries, history, lessons, schedule):
    """Before the first switch, compare stopped copies under the older judge."""
    from nana_core.life.live_api.supervisor import existing_identity

    # One reversible fault, applied only as a read-only mount in the negative
    # control. Neither installation nor the primary synthetic home is patched.
    source = (new / "src/nana_core/continuity/retrieval_growth.py").read_text()
    # A candidate that only consults its new cue rules loses older methods.
    before = "if (role_terms or literal or normalized_checked or cue_result) and not is_cue:"
    if before not in source:
        before = before.replace("role_terms or", "whole_question or role_terms or")
    check(source.count(before) == 1, "UNEXPECTED_METHOD_FILTER")
    fault = work.parent / "cues_only.py"
    fault.write_text(source.replace(before, "if not is_cue:"))
    gap, improved = schedule[1][1][-2], schedule[3][1][0]
    check(gap[2] == improved[2] and gap[1][1] is None and improved[1][1], "NO_FIXED_COMPARISON")
    # Introduce the unseen note only AFTER study, on each private copy.
    fresh = "SYNTHETIC ＦＲＥＥＳＩＡ window Sunday"
    unseen = ask("FREESIA", fresh, learned=True)
    for name, bundle, target, overlay in (
        ("baseline", old, gap, None), ("regression", new, improved, fault), ("candidate", new, improved, None)
    ):
        branch = work.parent / name
        shutil.copytree(work, branch, ignore=shutil.ignore_patterns("self.db-shm"))
        records, skills = dict(history), set(lessons)
        started = time.monotonic()
        expected = list(queries)
        for epoch, cases in enumerate((schedule[2][1], [target], [note("fresh", fresh), unseen]), 2):
            inputs = [(op, None if op == "ask" else key, data) for op, key, data in cases]
            run(bundle, deps, fixtures, branch, inputs, epoch, fault=overlay)
            with stopped_copy(branch) as home:
                check(existing_identity(home) == identity, "SHADOW_LINEAGE_OR_OPEN_REQUEST")
                answers = [key for op, key, _ in cases if op == "ask"]
                expected.extend(answers)
                db = home / "subject/self.db"
                try:
                    observe(db, epoch + 1, expected, records, skills, 2 * len(answers))
                except ValueError as exc:
                    if not overlay or epoch != 4 or str(exc) != "BAD_TRANSFER":
                        raise
                    # A crash, missing request, different failure or regression on
                    # the fixed question does not count as this negative control.
                    observe(db, 5, expected[:-1] + [ask("FREESIA")[1]], records, skills, 2)
                else:
                    check(not overlay or epoch != 4, "REGRESSION_NOT_CAUGHT")
        print(name, "GAIN" if target is improved else "ASK",
              "HELDOUT_REJECTED" if overlay else "HELDOUT_PASS", round(time.monotonic() - started, 3), flush=True)
        shutil.rmtree(branch)
    with stopped_copy(work) as home:
        check(existing_identity(home) == identity, "ORIGINAL_LINEAGE_OR_OPEN_REQUEST")
        initial, learned = dict(history), set(lessons)
        observe(home / "subject/self.db", 2, queries, initial, learned, 2 * len(queries))
    check(initial == history and learned == lessons, "SHADOW_CHANGED_ORIGINAL")


def check_correction_transfer(old, rejected, new, deps, fixtures, work, identity, history, lessons):
    """Compare acquisition after the switch, not only use of pre-switch labels."""
    from nana_core.life.live_api.supervisor import existing_identity

    # The first annotation is derived from a real retained miss in this
    # branch. Supplying the question as an annotation would mask the defect.
    training = [
        ask("海棠散场后林青走哪里？", terms=["海棠"]),
        note("fix", "剧目·海棠\n场记：林青\n后台", "correct"),
        note("practice", "剧目·海风\n场记：林夏\n后台", "林夏跟海风走哪边"),
        note("review", "剧目·立春\n场记：白芷\n后台", "立春散场后白芷走哪里"),
        note("transfer", "剧目·星夜\n场记：云松\n后台", "云松跟星夜走哪边？"),
        ("study", None, None),
    ]
    # The unseen assignment enters a later process, after study is closed.
    answer = "剧目·初雪\n场记：远山\n东门"
    unseen = [note("fresh", answer), ask("远山跟初雪走哪边？", answer, learned=True)]
    for name, bundle in (("previous", old), ("rejected", rejected), ("replacement", new)):
        branch = work.parent / name
        shutil.copytree(work, branch, ignore=shutil.ignore_patterns("self.db-shm"))
        records, skills, expected = dict(history), set(lessons), []
        started = time.monotonic()
        for epoch, cases in enumerate((training, unseen), 1):
            inputs = [(op, None if op == "ask" else key, data) for op, key, data in cases]
            run(bundle, deps, fixtures, branch, inputs, epoch)
            with stopped_copy(branch) as home:
                check(existing_identity(home) == identity, "CORRECTION_LINEAGE_OR_OPEN_REQUEST")
                expected.extend(key for op, key, _ in cases if op == "ask")
                db = home / "subject/self.db"
                try:
                    observe(db, epoch + 1, expected, records, skills, 2)
                except ValueError as exc:
                    if bundle != rejected or epoch != 2 or str(exc) != "BAD_TRANSFER":
                        raise
                    observe(db, 3, [expected[0], ask(expected[-1][0])[1]], records, skills, 2)
                else:
                    check(bundle != rejected or epoch != 2, "LOST_CORRECTION_NOT_CAUGHT")
        print(name, "CORRECTION_REJECTED" if bundle == rejected else "CORRECTION_PASS",
              round(time.monotonic() - started, 3), flush=True)
        shutil.rmtree(branch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "candidate", "test_packages"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--audit-observer", action="store_true",
                        help="Compare the input visibility judge with the pinned prior version on stopped copies.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--chronological", action="store_true", help="Compare 452e6037 with 3a292615 after a familiar example.")
    mode.add_argument("--paired-markers", action="store_true", help="Compare 8f9fdd24 with 452e6037 on spoken and written cues.")
    mode.add_argument("--shadow-check", action="store_true", help="Use the pinned 8f9fdd24 candidate and check stopped copies before switching.")
    mode.add_argument("--same-order", action="store_true", help="Compare 5edee6a with 3ee9b8c on same-order practice.")
    mode.add_argument("--sentence", action="store_true", help="Compare 3ee9b8c with 6dd4cd6 on separate questions.")
    mode.add_argument("--returning", action="store_true", help="Compare 6dd4cd6 with f38089e when the practice leader recurs.")
    mode.add_argument("--combined", action="store_true", help="Reuse old approved examples for mixed wording from f38089e to 5e67e3a.")
    mode.add_argument("--team", action="store_true", help="Upgrade 5e67e3a to 7f1a784 with both original roles recurring.")
    mode.add_argument("--opening", action="store_true", help="Carry question-first corrections from 7f1a784 to c2312ef.")
    mode.add_argument("--question-position", action="store_true",
                      help="Carry distinct initial and final question styles from 975d840 to 81d5166.")
    mode.add_argument("--fronted-role", action="store_true",
                      help="Compare e699977 with 3c2b715 when only the name follows a marked title in the hint.")
    mode.add_argument("--fronted-heading", action="store_true",
                      help="Check a single corrected heading and independent title-order transfer from 3263685 to e295fe1.")
    mode.add_argument("--plain-titles", action="store_true",
                      help="Check consistent unmarked follow-ups from 348b809 to 3263685.")
    mode.add_argument("--title-phrases", action="store_true",
                      help="Check title punctuation and phrasing transfer from 3be8504 to 3b28fad.")
    mode.add_argument("--moved-roles", action="store_true",
                      help="Check changing roles and question position together from 0c8e446 to 3be8504.")
    mode.add_argument("--repair", type=Path, metavar="REJECTED_INSTALL",
                      help="Gate 7f1a784 to 975d840 against the confirmed c2312ef correction regression.")
    args = parser.parse_args()
    if args.plain_titles or args.fronted_heading:
        args.title_phrases = True
    if args.repair:
        args.opening = True
    if args.opening or args.question_position:
        args.team = True
    if args.question_position:
        args.returning = True  # Preserve both styles intact, including their role wording.
    elif args.team:
        args.combined = True
    if args.combined:
        args.returning = True
    if args.returning:
        args.sentence = True
    if args.moved_roles:
        args.sentence = True
    if args.sentence:
        args.same_order = True
    if (args.same_order or args.title_phrases or args.fronted_role) and args.audit_observer:
        parser.error("The historical observer does not cover this replay")
    old, new = args.previous.resolve(), args.candidate.resolve()
    check(Path(sys.prefix).resolve() == old / ".venv" and sys.flags.isolated, "OLDER_ISOLATED_PYTHON_REQUIRED")
    previous, candidate = BASE, CANDIDATE
    if args.fronted_role:
        previous, candidate = PERSON_BASE, PERSON_CANDIDATE
    elif args.fronted_heading:
        previous, candidate = PLAIN_CANDIDATE, FRONTED_CANDIDATE
    elif args.plain_titles:
        previous, candidate = PLAIN_BASE, PLAIN_CANDIDATE
    elif args.title_phrases:
        previous, candidate = MOVED_CANDIDATE, TITLE_CANDIDATE
    elif args.moved_roles:
        previous, candidate = MOVED_BASE, MOVED_CANDIDATE
    elif args.question_position:
        previous, candidate = REPAIRED_CANDIDATE, POSITION_CANDIDATE
    elif args.opening:
        previous, candidate = TEAM_CANDIDATE, OPENING_CANDIDATE
    elif args.team:
        previous, candidate = COMBINED_CANDIDATE, TEAM_CANDIDATE
    elif args.combined:
        previous, candidate = RETURNING_CANDIDATE, COMBINED_CANDIDATE
    elif args.returning:
        previous, candidate = SENTENCE_CANDIDATE, RETURNING_CANDIDATE
    elif args.sentence:
        previous, candidate = ORDER_CANDIDATE, SENTENCE_CANDIDATE
    elif args.same_order:
        previous, candidate = ORDER_BASE, ORDER_CANDIDATE
    elif args.chronological:
        previous, candidate = PAIRED_CANDIDATE, CHRONOLOGICAL_CANDIDATE
    elif args.paired_markers:
        previous, candidate = SHADOW_CANDIDATE, PAIRED_CANDIDATE
    elif args.shadow_check:
        candidate = SHADOW_CANDIDATE
    if args.repair:
        verify_install(args.repair.resolve(), OPENING_CANDIDATE)
        candidate = REPAIRED_CANDIDATE
    verify_install(old, previous)
    verify_install(new, candidate)
    sys.path.insert(0, str(old / "src"))
    from nana_core.life.live_api.supervisor import existing_identity

    here = Path(__file__).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        fixtures = root / "fixtures"
        tests = fixtures / "tests/independent_life"
        tests.mkdir(parents=True)
        (tests.parent / "__init__.py").touch()
        for name in ("__init__", "conftest", "test_dialogue", "test_note_recall"):
            shutil.copyfile(here.parents[3] / "tests/independent_life" / f"{name}.py", tests / f"{name}.py")
        shutil.copyfile(here.with_name("retrieval_phase.py"), fixtures / "phase.py")
        work = root / "work"
        work.mkdir(mode=0o700)
        identity = None
        history, lessons, queries = {}, set(), []
        if args.fronted_role:
            schedule = list(person_phases(old, new))
            distractor = next(data[0] for op, key, data in schedule[1][1] if op == "note" and key == "other")
        elif args.title_phrases:
            schedule = list(title_phases(old, new, plain=args.plain_titles, fronted=args.fronted_heading))
        else:
            schedule = list(phases(old, new, paired=args.paired_markers or args.chronological,
                                   chronological=args.chronological, same_order=args.same_order,
                                   sentence=args.sentence, returning=args.returning, combined=args.combined,
                                   team=args.team, opening=args.opening, position=args.question_position or args.moved_roles,
                                   moved=args.moved_roles))
        for i, (bundle, cases) in enumerate(schedule):
            if args.fronted_role and i in (2, 4):
                reject_wrong_role(old, args.test_packages.resolve(), fixtures, work, identity, queries,
                                  history, lessons, schedule[3][1][0], distractor, i)
            if i == 1 and args.repair:
                check_correction_transfer(old, args.repair.resolve(), new, args.test_packages.resolve(),
                                          fixtures, work, identity, history, lessons)
            if i == 2 and (args.title_phrases or args.shadow_check or args.paired_markers or args.chronological or args.same_order):
                shadow_check(old, new, args.test_packages.resolve(), fixtures, work, identity, queries, history, lessons, schedule)
            inputs = [(op, None if op == "ask" else key, data) for op, key, data in cases]
            answers = [key for op, key, _ in cases if op == "ask"]
            queries.extend(answers)
            start = time.monotonic()
            run(bundle, args.test_packages.resolve(), fixtures, work, inputs, i)
            with stopped_copy(work) as home:
                current = existing_identity(home)
                check(not current[-1] and (not identity or current == identity), "LINEAGE_OR_OPEN_REQUEST")
                identity = current
                observe(home / "subject/self.db", i + 1, queries, history, lessons, 2 * len(answers))
            print(i + 1, "base" if bundle == old else "candidate", len(history), len(lessons),
                  len(queries), round(time.monotonic() - start, 3), flush=True)
        if args.fronted_role:
            check(len(history) == 21 and len(queries) == 11, "INCOMPLETE_PERSON_REPLAY")
            print("SYNTHETIC_UPGRADE_PASS_UNSAFE_ROLLBACK_BLOCKED")
            return
        check(len(history) == (26 if args.chronological else 25) and len(queries) == 14, "INCOMPLETE_REPLAY")
        if args.audit_observer:
            import runpy
            audit = runpy.run_path(str(here.with_name("audit_retrieval_observer.py")))["audit"]
            audit(work, paired=args.paired_markers, chronological=args.chronological)
        print("SYNTHETIC_SWITCH_AND_RETURN_PASS")


if __name__ == "__main__":
    main()
