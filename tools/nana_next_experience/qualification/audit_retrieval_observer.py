"""Compare two host judges on a stopped, synthetic switch fixture only.

Run outside either worker with the older isolated interpreter. The first argument
is a retained synthetic work directory from the six-epoch switch exercise.
The previous judge owns the questions, copy procedure and original verdicts.
"""
from contextlib import closing
from pathlib import Path
import argparse
import hashlib
import json
import runpy
import sqlite3
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BASE = "962be9e4bf36192072dbaae22e36704415f424e6"
SHA256 = "8add32dec4fd4ea09767ec8c9d8fe328192cf2aeae4de4ec69731d2bbf65cce0"


def reference():
    name = "verify_retrieval_switch.py"
    raw = subprocess.check_output(
        ["git", "--no-replace-objects", "show", BASE + ":tools/nana_next_experience/qualification/" + name],
        cwd=HERE,
    )
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("REFERENCE_CHANGED")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(raw)
        return runpy.run_path(str(path))


def inconsistent_inputs(db):
    """Perturb stored requests only. Leave the answer, source and lesson intact."""
    rows = db.execute(
        "SELECT a.artifact_id,a.payload FROM cognitive_requests c "
        "JOIN continuity_records r ON r.record_id=c.record_id "
        "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id ORDER BY c.rowid"
    ).fetchall()
    # Locate the two competing role answers by their source contexts.
    notes = []
    for index, (_, raw) in enumerate(rows):
        request = json.loads(raw)["request"]
        if request["cognitive_role"] != "SOCIAL":
            continue
        for block in json.loads(request["context_json"])["blocks"]:
            if block["kind"] != "MEMORY":
                continue
            data = json.loads(block["data_json"])
            if (data["memory_type"] == "SEMANTIC" and data["epistemic_kind"] == "STATEMENT"
                    and data["text"].startswith("展览·北辰\n")):
                notes.append((index, block))
    if len(notes) < 2 or notes[0][1] == notes[1][1]:
        raise ValueError("MISSING_ROLE_PAIR")
    for label, index in (("interpret", notes[0][0] - 1), ("clarification", 1), ("competing", notes[0][0])):
        key, raw = rows[index]
        payload = json.loads(raw)
        request = payload["request"]
        context = json.loads(request["context_json"])
        context["blocks"].append(notes[1][1])
        request["context_json"] = json.dumps(context, ensure_ascii=False)
        yield label, key, json.dumps(payload, ensure_ascii=False).encode()


def candidate_verdict(path, questions):
    """Expose only one detached snapshot and one scoring input per process."""
    runtime = str(Path(sys.base_prefix).resolve())
    worker = """
import json, runpy, sys
from pathlib import Path
observe = runpy.run_path('/judge.py')['observe']
try:
    observe(Path('/tmp/fixture.db'), 6, json.load(sys.stdin), {}, set(), 8)
except ValueError as exc:
    print(str(exc))
else:
    print('PASS')
"""
    args = [
        "bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--ro-bind", runtime, runtime, "--tmpfs", "/tmp", "--dev", "/dev", "--chdir", "/tmp",
        "--ro-bind", str(HERE / "verify_retrieval_switch.py"), "/judge.py",
        "--ro-bind", str(path), "/tmp/fixture.db",
        str(Path(sys.executable).resolve()), "-I", "-B", "-c", worker,
    ]
    result = subprocess.run(args, input=json.dumps(questions), capture_output=True, text=True, timeout=5, check=True)
    return result.stdout.strip()


def audit(work, *, paired=False, chronological=False):
    trusted = reference()
    check = trusted["check"]
    cases = trusted["phases"](0, 1, paired=paired or chronological, chronological=chronological)
    questions = [key for _, batch in cases for op, key, _ in batch if op == "ask"]
    with trusted["stopped_copy"](work) as home:
        path = home / "subject/self.db"

        def verdict(observer, db_path, expected):
            try:
                observer(db_path, 6, expected, {}, set(), 8)
            except ValueError as exc:
                return str(exc)
            return "PASS"

        old = trusted["observe"]
        check(verdict(old, path, questions) == "PASS", "NOT_VERIFIED_SYNTHETIC_FIXTURE")
        # Materialize the stopped WAL before mounting a single read-only file.
        clean = home / "clean.db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(clean)) as db:
            source.backup(db)
        check(candidate_verdict(clean, questions) == "PASS", "REJECTED_GOOD_HISTORY")
        for index, code in ((0, "WRONG_QUESTION"), (3, "BAD_TRANSFER")):
            changed = list(questions)
            question, answer, learned = changed[index]
            changed[index] = (question + "?", answer, learned) if not index else (question, "wrong", learned)
            check(verdict(old, path, changed) == candidate_verdict(clean, changed) == code, "WEAKENED_CHECK")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            for label, key, body in inconsistent_inputs(source):
                trial = home / (label + ".db")
                with closing(sqlite3.connect(trial)) as db:
                    source.backup(db)
                    with db:
                        db.execute("UPDATE artifacts SET payload=? WHERE artifact_id=?", (body, key))
                check(verdict(old, trial, questions) == "PASS", "REFERENCE_ALREADY_REJECTS")
                check(candidate_verdict(trial, questions) == "WRONG_NOTE_VISIBILITY", "MISSED_INPUT_CHANGE")
                print(label, "old PASS, candidate WRONG_NOTE_VISIBILITY")
        check(verdict(old, path, questions) == "PASS", "REFERENCE_HISTORY_CHANGED")
    print("SYNTHETIC_OBSERVER_COMPARISON_PASS")


if __name__ == "__main__":
    if not sys.flags.isolated:
        raise ValueError("ISOLATED_PYTHON_REQUIRED")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("synthetic_work", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--paired-markers", action="store_true")
    mode.add_argument("--chronological", action="store_true")
    args = parser.parse_args()
    audit(args.synthetic_work.resolve(), paired=args.paired_markers, chronological=args.chronological)
