"""Exercise a failed role upgrade and stopped rollback, only on disposable synthetic homes."""
import argparse
import hashlib
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
OLD = "e3102a4839e07fa5be23f14ebeeec6419e3d49f34621203d820e095d5c1ccd0c"
NEW = "c8f60624af5d2648b08571233d39ac0840817af39457ed1fc6da3080233ff9e1"
ALIASES = "7b6acfec4e554b811c7166d7fc99758d69c307a869cb2bf380b4d51de6e87a61"
INTACT = "44cd1fa7bd93a7efefc5d9aac1bb851b8530c4165dc8fe33ab9ac3518e0e28b1"
SPOKEN = "37a9d9cb4bad1e6ff67736c54dab30bb07279aefb49fdf507f97d4ed9e527f2e"
DELIMITERS = "e240035496a6cfd8237bd674760dda63754c174025cbf76d4aa146b04f2a52d5"
JUDGE = "41c28215b649e938fd7d6144d856002cb8ab33924869cbaa95b9c1bd272b9369"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous", "candidate", "test_packages"):
        parser.add_argument(name, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--delimiters", action="store_true",
                      help="Keep two spoken question styles intact across rollback")
    mode.add_argument("--intact", action="store_true",
                      help="Keep each speaker's vocabulary together in independently reordered checks")
    mode.add_argument("--aliases", action="store_true",
                        help="Test a learned vocabulary unavailable to the older reader")
    args = parser.parse_args()
    old, new = args.previous.resolve(), args.candidate.resolve()
    judge = HERE / "verify_retrieval_switch.py"
    if hashlib.sha256(judge.read_bytes()).hexdigest() != JUDGE:
        raise ValueError("JUDGE_CHANGED")
    host = runpy.run_path(str(judge))
    check, ask, note = host["check"], host["ask"], host["note"]
    check(Path(sys.prefix).resolve() == old / ".venv" and sys.flags.isolated, "OLDER_ISOLATED_PYTHON_REQUIRED")
    previous, candidate = (ALIASES, INTACT) if args.intact else (NEW, ALIASES) if args.aliases else (OLD, NEW)
    if args.delimiters:
        previous, candidate = SPOKEN, DELIMITERS
    host["verify_install"](old, previous)
    host["verify_install"](new, candidate)
    sys.path.insert(0, str(old / "src"))
    from nana_core.life.live_api.supervisor import existing_identity

    schedule = list(host["phases"](old, new, paired=True, chronological=True))
    east, west, legacy, receipt, returned = schedule[3][1]
    change = schedule[4][1][-1]
    read_back = schedule[5][1][0]
    # A new title has exactly one note, with both roles reversed relative to the question.
    clip = "展览·晨光\n队长：小林\n讲解：新月\n长廊"
    wrong = "解说是小林、领队是新月、展出是晨光，去哪集合？"
    right = "解说是新月、领队是小林、展出是晨光，去哪集合？"
    clarify = ask(wrong, terms=["晨光"])
    correct = ask(right, clip, learned=True, terms=["晨光"])
    fresh = "SYNTHETIC ＦＲＥＥＳＩＡ window Sunday"
    unseen = ask("FREESIA", fresh, learned=True)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        fixtures = root / "fixtures"
        tests = fixtures / "tests/independent_life"
        tests.mkdir(parents=True)
        (tests.parent / "__init__.py").touch()
        for name in ("__init__", "conftest", "test_dialogue", "test_note_recall"):
            shutil.copyfile(HERE.parents[2] / "tests/independent_life" / f"{name}.py", tests / f"{name}.py")
        shutil.copyfile(HERE / "retrieval_phase.py", fixtures / "phase.py")
        seed = root / "seed"
        seed.mkdir(mode=0o700)
        identity = None
        queries, history, lessons = [], {}, set()

        def phase(path, bundle, epoch, cases, *, fault=None, failure=None, actual=None):
            nonlocal identity
            started = time.monotonic()
            inputs = [(op, None if op == 'ask' else key, data) for op, key, data in cases]
            host["run"](bundle, args.test_packages.resolve(), fixtures, path, inputs, epoch, fault=fault)
            answers = [key for op, key, _ in cases if op == 'ask']
            with host["stopped_copy"](path) as home:
                current = existing_identity(home)
                check(not current[-1] and (identity is None or current == identity), "LINEAGE_OR_OPEN_REQUEST")
                identity = current
                db = home / "subject/self.db"

                def review(expected):
                    host["observe"](db, epoch+1, queries + expected, history, lessons, len(answers)*2)

                if failure:
                    try:
                        review(answers)
                    except ValueError as exc:
                        if str(exc) != failure:
                            raise
                    else:
                        raise ValueError("EXPECTED_FAILURE_MISSING")
                    # Verify the precise failure including its visible evidence,
                    # then keep the actual exchange in history through rollback.
                    check(actual[2] == cases[-1][2], "DIFFERENT_INPUT")
                    answers[-1] = actual[1]
                review(answers)
                queries.extend(answers)
            print(path.name, epoch+1, 'old' if bundle == old else 'new', failure or 'PASS',
                  len(history), len(lessons), len(queries), round(time.monotonic()-started, 3), flush=True)

        phase(seed, old, 0, schedule[0][1])
        if args.aliases or args.intact or args.delimiters:
            # Two practice cases, two complementary unseen combinations.
            # Neither source contains the new title or the transfer answers.
            study = ("study", None, None)
            first = "展出是沧海、领队是秋山、解说是南风，去哪集合？"
            second = "带团人是云虹、导览员是秋雨、活动是落日，去哪集合？"
            if args.delimiters:
                first = first.replace("、", "，")
                second = "领队是云虹；解说是秋雨；展出是落日；碰头地点呢？"
                third = "解说是山岩，展出是流云，领队是雪松，去哪集合？"
                fourth = "展出是月色；解说是小白；领队是飞雪；碰头地点呢？"
                query = "解说是青山，领队是青田，展出是北辰，去哪集合？"
                reverse = "领队是青山；展出是北辰；解说是青田；碰头地点呢？"
            elif args.intact:
                third = "解说是山岩、展出是流云、领队是雪松，去哪集合？"
                fourth = "活动是月色、导览员是小白、带团人是飞雪，去哪集合？"
                query = "解说是青山、领队是青田、展出是北辰，去哪集合？"
                reverse = "带团人是青山、活动是北辰、导览员是青田，去哪集合？"
            else:
                third = "导览员是山岩、展出是流云、领队是雪松，去哪集合？"
                fourth = "活动是月色、解说是小白、带团人是飞雪，去哪集合？"
                query = "解说是青山、带团人是青田、展出是北辰，去哪集合？"
                reverse = "领队是青山、活动是北辰、解说是青田，去哪集合？"
            phase(seed, old, 1, [
                ask(first),
                note("one", "展览·沧海\n队长：秋山\n讲解：南风\n大厅", "correct"),
                note("two", "展览·落日\n队长：云虹\n讲解：秋雨\n大厅", second),
                note("three", "展览·流云\n队长：雪松\n讲解：山岩\n大厅", third),
                note("four", "展览·月色\n队长：飞雪\n讲解：小白\n大厅", fourth),
                study, legacy,
            ])
            terms = ["青田", "北辰"] if args.delimiters else ["青田", "北辰", "青山"]
            before = ask(query, terms=terms)
            after = ask(query, east[1][1], learned=True, terms=terms)
            opposite = ask(reverse, west[1][1], learned=True, terms=terms)
            phase(seed, old, 2, [before])
            phase(seed, new, 3, [study])
            phase(seed, new, 4, [after, opposite, legacy, receipt])
            # Older software must abstain on the unfamiliar method and
            # preserve both its proof and newer writes through maintenance.
            phase(seed, old, 5, [study, before, legacy, returned, change])
            # Keep the old daily ceiling even when the rollback study
            # finishes late in its virtual day.
            phase(seed, new, 6, [read_back, after, opposite])
            phase(seed, new, 7, [legacy])
            label = "DELIMITER" if args.delimiters else "INTACT" if args.intact else "ALIAS"
            print(f"SYNTHETIC_{label}_RECOVERY_PASS")
            return

        phase(seed, old, 1, [*schedule[1][1][:-2], east, legacy, note("clip", clip), note("fresh", fresh)])
        original = list(queries), dict(history), set(lessons)

        source = (new / "src/nana_core/continuity/retrieval_growth.py").read_text()
        before = "if (role_terms or literal or normalized_checked or cue_result) and not is_cue:"
        check(source.count(before) == 1, "UNEXPECTED_METHOD_FILTER")
        fault = root / "cues_only.py"
        fault.write_text(source.replace(before, "if not is_cue:"))
        for branch in ("baseline", "regression", "candidate"):
            work = root / branch
            shutil.copytree(seed, work, ignore=shutil.ignore_patterns("self.db-shm"))
            queries, history, lessons = (item.copy() for item in original)
            if branch == "baseline":
                phase(work, old, 2, [clarify], failure="UNSUPPORTED_ANSWER", actual=ask(wrong, clip, terms=["晨光"]))
                continue
            broken = branch == "regression"
            phase(work, new, 2, [clarify, correct, receipt, returned, unseen],
                  fault=fault if broken else None, failure="BAD_TRANSFER" if broken else None, actual=ask("FREESIA"))
            # A failed candidate must hand its actual database back to the
            # pinned binary. No restoration from the pre-upgrade copy.
            phase(work, old, 3, [returned, unseen, west, change])
            phase(work, new, 4, [read_back, clarify, correct, legacy])
        print("SYNTHETIC_ROLE_RECOVERY_PASS")


if __name__ == "__main__":
    main()
