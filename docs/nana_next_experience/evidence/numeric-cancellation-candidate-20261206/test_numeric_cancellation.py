import json
import math
from fractions import Fraction

import pytest

from nana_core.contracts import CoreError
from nana_core.continuity.open_agency.code_skills import (
    CodeCandidate,
    CodeSkillService,
    CodeSpec,
    FixtureCodeProposer,
)
from nana_core.continuity.open_agency.learning import LearningCase
from nana_core.continuity.open_agency.world import transform
from nana_core.continuity.records import RecordService
from open_autonomy.helpers import fresh
from open_autonomy.test_code_skills import skill_need


class SplitNumericProposer:
    """An isolated pure-data candidate using exact integer accumulation."""

    def implement(self, spec, diagnostic=None):
        return CodeCandidate(source=(
            "def transform(data):\n"
            "    return (sum(int(x) for x in data if isinstance(x, (int, float)))\n"
            "            + sum(x - int(x) for x in data if isinstance(x, (int, float))))\n"
        ))


def oracle_case(case_id, values):
    expected = float(sum(map(Fraction, values)))
    return LearningCase(case_id=case_id, context="independent-data",
                        data=values, expected=expected)


def qualify(service, cycle, spec, proposer, cases, diagnostic=None):
    generated = service.propose(cycle, spec, proposer, diagnostic=diagnostic)
    tested = service.test(generated, cases)
    tested_body = service.records.read(tested)["payload"]
    assert tested_body["state"] == "TESTED"
    active = service.review(tested, authority=service.authority,
                            expected_digest=tested_body["source_digest"])
    return active, tested_body


def test_cancellation_needs_a_different_mechanism_and_keeps_rollback(tmp_path):
    db = tmp_path / "subject" / "self.db"
    familiar = oracle_case("ordinary-fractions", [.25, .5])
    heldout = oracle_case("wide-offset", [2**68, .25, -(2**68), .125])
    transfer = oracle_case("opposite-residual", [2**70, .125, -(2**70), -.0625])
    future = oracle_case("exact-integer-unit", [2**68 + 1, .25, -(2**68), .125])
    spec = CodeSpec(name="decimal-total", revision=2, task="FRACTIONAL_TOTAL",
                    purpose="Local numeric cancellation experiment with exactly representable fractions")

    with fresh(db, schema_target=13) as runtime:
        identity = runtime.identity_id
        _, cycle = skill_need(runtime)
        service = CodeSkillService(runtime.store, runtime.authority)
        assert service.runner.qualify()["code"] == "BWRAP_ISOLATION_VERIFIED"
        records = service.records
        old, _ = qualify(service, cycle, spec, FixtureCodeProposer(), (familiar,),
                         diagnostic="Fractional precision was lost")
        assert transform("NAIVE_SUM", familiar.data) == 0
        assert transform("NUMERIC_SUM", familiar.data) == familiar.expected == service.invoke(old, familiar.data)
        baselines = []
        for case in (heldout, transfer):
            current = transform("NUMERIC_SUM", case.data)
            assert transform("NAIVE_SUM", case.data) != case.expected
            assert service.invoke(old, case.data) == current != case.expected
            baselines.append([current, case.expected])
        assert [math.fsum(c.data) for c in (heldout, transfer)] == [c.expected for c in (heldout, transfer)]
        assert math.fsum(future.data) != future.expected

        suspended = service.monitor(old, (heldout, transfer), authority=runtime.authority)
        rejected = records.read(suspended)["payload"]
        assert rejected["state"] == "SUSPENDED"
        assert [r["passed"] for r in rejected["later_counterexamples"]] == [False, False]
        with pytest.raises(CoreError):
            service.invoke(old, familiar.data)

        candidate, receipt = qualify(service, cycle, spec.model_copy(update={"revision": 3}),
                                     SplitNumericProposer(), (familiar, heldout, transfer))
        assert all(row["passed"] for row in receipt["tests"]["cases"])
        assert len({row["input_digest"] for row in receipt["tests"]["cases"]}) == 3
        assert all(service.invoke(candidate, case.data) == case.expected
                   for case in (familiar, heldout, transfer))
        fresh_check = service.monitor(candidate, (future,), authority=runtime.authority)
        checked = records.read(fresh_check)["payload"]
        assert checked["state"] == "ACTIVE" and checked["later_counterexamples"][0]["passed"]
        assert service.invoke(fresh_check, future.data) == future.expected
        package = service.package(fresh_check, tmp_path / "candidate")
        assert not package["installation_authority"]
        retired = service.retire(fresh_check, authority=runtime.authority)
        assert records.read(retired)["payload"]["state"] == "RETIRED"
        with pytest.raises(CoreError):
            service.invoke(fresh_check, future.data)
        assert not runtime.store.all("grants")
        assert not runtime.store.all("actions")
        assert not runtime.store.all("cognitive_requests")
        print(json.dumps({
            "baseline_numeric_sum_vs_oracle": baselines,
            "suspension_received_two_failed_cases": True,
            "candidate_test_cases": len(receipt["tests"]["cases"]),
            "new_monitor_case": [math.fsum(future.data), future.expected],
            "candidate_source_digest": package["source_digest"],
            "candidate_test_wall_us": receipt["tests"]["wall_latency_us"],
            "retired_without_grants": True,
            "provider_calls": 0,
        }, sort_keys=True))

    with fresh(db, schema_target=13) as reopened:
        assert reopened.identity_id == identity
        service = CodeSkillService(reopened.store, reopened.authority)
        assert RecordService(reopened.store).read(retired)["payload"]["state"] == "RETIRED"
        with pytest.raises(CoreError, match="CURRENT_REALM_REVIEW_REQUIRED"):
            service.invoke(fresh_check, future.data)
        assert transform("NUMERIC_SUM", familiar.data) == familiar.expected
        assert transform("NUMERIC_SUM", future.data) != future.expected
