"""Replay a controlled retrieval change with a stopped single-writer binary rollback.

Run with the older installation's .venv/bin/python -I -B and pass the two
installed roots and the test environment's site-packages. No existing home,
provider, archive extraction, release admission or production switch.
"""

import argparse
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


def run(bundle, deps, fixtures, work, operations, epoch):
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
    request = dict(when=1791590400000000 + epoch * 86400000000, init=epoch == 0, inputs=operations)
    subprocess.run(args, input=json.dumps(request).encode(), stdout=subprocess.DEVNULL, timeout=45, check=True)


def observe(path, epoch, queries, history, lessons, calls):
    """Use the stopped Store and old schema. Never score the worker's stdout."""
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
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
        return len(states)


def note(key, text, cue=None):
    return "note", key, (text, cue)


def ask(text, answer=None, *, learned=False, terms=None):
    # Only the input part is sent into the sandbox.
    return "ask", (text, answer, learned), (text, terms)


def phases(old, new):
    study = ("study", None, None)
    legacy = ask("ORION", "SYNTHETIC ＯＲＩＯＮ window Thursday", learned=True)
    first = "展览·北辰\n队长：青田\n讲解：青山\n东馆"
    second = "展览·北辰\n队长：青山\n讲解：青田\n西馆"
    terms = ["青田", "北辰", "青山"]
    east = "解说是青山、领队是青田、展出北辰，去哪集合？"
    west = "领队是青山、展出北辰、解说是青田，去哪集合？"
    gap = ask(east, terms=terms)
    swapped = ask(west, second, learned=True, terms=terms)
    receipt = "回程凭证\n约在红楼"
    return_trip = ask("回程凭证", receipt)
    change = "转场便笺\n下一站青城"
    wide = [note(f"wide{i}", f"SYNTHETIC {word} window Thursday")
            for i, word in enumerate(("ＯＲＩＯＮ", "ＡＴＬＡＳ", "ＬＹＲＡ"))]
    yield old, [*wide, study, note("alpha", first), note("bravo", second)]
    yield old, [
        ask("展出沧海、领队是秋山、解说是南风，去哪集合？"),
        note("one", "展览·沧海\n队长：秋山\n讲解：南风\n大厅", "correct"),
        note("two", "展览·落日\n队长：云虹\n讲解：秋雨\n大厅", "领队是云虹、解说是秋雨、展出落日，去哪集合？"),
        note("three", "展览·流云\n队长：雪松\n讲解：山岩\n大厅", "解说是山岩、展出流云、领队是雪松，去哪集合？"),
        note("four", "展览·月色\n队长：飞雪\n讲解：小白\n大厅", "展出月色、解说是小白、领队是飞雪，去哪集合？"),
        study, gap, legacy,
    ]
    yield new, [study]
    yield new, [ask(east, first, learned=True, terms=terms), swapped, legacy, note("receipt", receipt), return_trip]
    yield old, [return_trip, legacy, gap, note("change", change)]
    yield new, [ask("转场便笺", change), return_trip, swapped, legacy]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "candidate", "test_packages"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    old, new = args.previous.resolve(), args.candidate.resolve()
    check(Path(sys.prefix).resolve() == old / ".venv" and sys.flags.isolated, "OLDER_ISOLATED_PYTHON_REQUIRED")
    verify_install(old, BASE)
    verify_install(new, CANDIDATE)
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
        for i, (bundle, cases) in enumerate(phases(old, new)):
            inputs = [(op, None if op == "ask" else key, data) for op, key, data in cases]
            answers = [key for op, key, _ in cases if op == "ask"]
            queries.extend(answers)
            start = time.monotonic()
            run(bundle, args.test_packages.resolve(), fixtures, work, inputs, i)
            home = work / "life"
            current = existing_identity(home)
            check(not current[-1] and (not identity or current == identity), "LINEAGE_OR_OPEN_REQUEST")
            identity = current
            observe(home / "subject/self.db", i + 1, queries, history, lessons, 2 * len(answers))
            print(i + 1, "base" if bundle == old else "candidate", len(history), len(lessons),
                  len(queries), round(time.monotonic() - start, 3), flush=True)
        check(len(history) == 25 and len(queries) == 14, "INCOMPLETE_REPLAY")
        print("SYNTHETIC_SWITCH_AND_RETURN_PASS")


if __name__ == "__main__":
    main()
