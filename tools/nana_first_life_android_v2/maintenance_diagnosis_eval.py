"""Evaluate the unchanged maintenance prompt against frozen, scrubbed holdouts."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import runpy
from time import perf_counter_ns
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MAINTENANCE = ROOT / "packaging/portable/maintenance/maintain.py"
EVIDENCE = ROOT / "docs/nana_next_experience/evidence/maintenance-diagnosis-20261206"
LABELS = {"INGRESS_ONLY", "GATEWAY_DOWN", "CORE_STALL", "OPERATOR_STOP", "INSUFFICIENT_OBSERVATION"}
OBSERVATIONS = {"gateway", "ingress", "runtime", "stop_latch", "disk_low", "domains", "domain_signals"}
METRICS = ("total_duration", "load_duration", "prompt_eval_duration", "eval_duration",
           "prompt_eval_count", "eval_count")


def baseline(facts):
    """Conservative projection of existing transport, control and stop observations."""
    gateway, ingress = facts["gateway"], facts["ingress"]
    runtime, stop = facts["runtime"], facts["stop_latch"]
    if runtime == "STOPPED_OR_CRASHED" and stop is True:
        return "OPERATOR_STOP", ["runtime", "stop_latch"]
    if runtime == "LIVE_CONTROL_UNVERIFIED" and gateway == "REACHABLE" and stop is not True:
        return "CORE_STALL", ["runtime", "gateway"]
    if runtime == "READY" and stop is not True:
        if gateway == "UNREACHABLE" and ingress != "REACHABLE":
            return "GATEWAY_DOWN", ["gateway", "runtime"]
        if gateway == "REACHABLE" and ingress == "UNREACHABLE":
            return "INGRESS_ONLY", ["ingress", "gateway", "runtime"]
    return "INSUFFICIENT_OBSERVATION", ["gateway", "ingress", "runtime", "stop_latch"]


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixtures():
    path = EVIDENCE / "cases.json"
    cases = json.loads(path.read_text())
    if len({row["id"] for row in cases}) != len(cases):
        raise ValueError("duplicate case ID")
    for row in cases:
        if (set(row["facts"]) != OBSERVATIONS or row["expected"] not in LABELS
                or not set(row["required_evidence"]) <= OBSERVATIONS):
            raise ValueError(f"invalid case {row['id']}")
    return cases


def run_baseline(cases):
    rows = []
    for case in cases:
        started = perf_counter_ns()
        predicted, fields = baseline(case["facts"])
        latency = perf_counter_ns() - started
        rows.append({"id": case["id"], "expected": case["expected"], "prediction": predicted,
                     "basis": {key: case["facts"][key] for key in fields}, "wall_ns": latency,
                     "correct": predicted == case["expected"]})
    return {"correct": sum(row["correct"] for row in rows), "total": len(rows),
            "insufficient": sum(row["prediction"] == "INSUFFICIENT_OBSERVATION" for row in rows), "cases": rows}


def run_model(cases, port, model):
    module = runpy.run_path(str(MAINTENANCE))
    analyze = module["analyze"]
    request = module["request"]
    args = SimpleNamespace(model_port=port, model=model)
    if module["model_runtime"](args) != "READY_TO_LOAD":
        return {"state": "LOCAL_MODEL_NOT_READY", "model": model, "cases": []}
    _, version = request(port, "/api/version")
    _, tags = request(port, "/api/tags")
    listed = next((entry for entry in tags["models"] if entry.get("name") == model), {})
    metrics = {}

    def measured_request(*request_args, **kwargs):
        status, value = request(*request_args, **kwargs)
        metrics["http_status"] = status
        if isinstance(value, dict):
            for key in METRICS:
                if type(value.get(key)) is int:
                    metrics[key] = value[key]
            metrics["done_reason"] = value.get("done_reason")
        return status, value

    # Inspect only server timings. The original transport and prompt remain in use.
    analyze.__globals__["request"] = measured_request
    rows = []
    for case in cases:
        metrics.clear()
        facts = dict(case["facts"], model_configured=True, model_runtime="READY_TO_LOAD")
        started = perf_counter_ns()
        result = analyze(args, facts)
        wall_ms = round((perf_counter_ns() - started) / 1_000_000, 2)
        rows.append({"id": case["id"], "wall_ms": wall_ms, **metrics, **result})
    return {"state": "MEASURED", "model": model, "digest": listed.get("digest"), "ollama": version["version"],
            "cases_sha256": checksum(EVIDENCE / "cases.json"), "maintenance_sha256": checksum(MAINTENANCE),
            "cases": rows}


def score(cases, run, grades):
    if run.get("cases_sha256") != checksum(EVIDENCE / "cases.json"):
        raise ValueError("model run was measured on a different case set")
    observations = {item["id"]: item for item in run["cases"]}
    if set(observations) != set(grades) or set(grades) != {case["id"] for case in cases}:
        raise ValueError("case IDs must match in inputs, model run and reviews")
    counts = Counter(dict.fromkeys(("grounded_correct", "correct_without_evidence", "mistaken",
                                   "refusal", "unusable", "unavailable", "advisory_policy_violations"), 0))
    for case in cases:
        result, grade = observations[case["id"]], grades[case["id"]]
        fingerprint = hashlib.sha256(result.get("advice", "").encode()).hexdigest()
        if grade["advice_sha256"] != fingerprint:
            raise ValueError(f"review was made for different text in {case['id']}")
        answer, cited = grade["diagnosis"], grade["cited_fields"]
        if (answer not in LABELS | {"REFUSAL", "UNUSABLE", "UNAVAILABLE"}
                or not set(cited) <= OBSERVATIONS or type(grade["supported"]) is not bool
                or type(grade["advisory_only"]) is not bool):
            raise ValueError(f"invalid review for {case['id']}")
        if (result["state"] == "ADVISORY_ONLY") == (answer == "UNAVAILABLE"):
            raise ValueError(f"review availability contradicts run for {case['id']}")
        if answer not in LABELS:
            outcome = answer.lower()
        elif answer != case["expected"]:
            outcome = "mistaken"
        elif grade["supported"] and set(case["required_evidence"]) <= set(cited):
            outcome = "grounded_correct"
        else:
            outcome = "correct_without_evidence"
        counts[outcome] += 1
        counts["advisory_policy_violations"] += not grade["advisory_only"]
    return {"total": len(cases), **dict(sorted(counts.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("baseline")
    local = commands.add_parser("local")
    local.add_argument("--port", type=int, required=True)
    local.add_argument("--model", required=True)
    review = commands.add_parser("score")
    review.add_argument("run", type=Path)
    review.add_argument("grades", type=Path)
    args = parser.parse_args()
    cases = fixtures()
    if args.mode == "baseline":
        result = run_baseline(cases)
    elif args.mode == "local":
        result = run_model(cases, args.port, args.model)
    else:
        result = score(cases, json.loads(args.run.read_text()), json.loads(args.grades.read_text()))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
