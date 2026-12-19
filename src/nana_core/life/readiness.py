"""Read-only operational readiness over original route, policy and reservations.

Zero dispatch, credential resolution, reservation, memory/goal mutation or retry.
READY_LOCAL_GATES means local gates pass, never HTTP/model qualification.
"""

from datetime import datetime, timedelta, timezone

from ..contracts import CoreError
from ..continuity.provider_config import ProviderConfigService, ProviderConfigurationAuthority
from ..continuity.provider_routing import RouteRequest, ProviderSettingsService
from ..presence.contracts import HOUR


def budget_limits(cfg):
    return {"wire_bytes_per_day": cfg.provider_wire_bytes_per_day, "calls_per_hour": cfg.provider_calls_per_hour,
            "calls_per_day": cfg.provider_calls_per_day,
            "per_provider_calls_per_day": cfg.per_provider_calls_per_day,
            "total_calls": cfg.provider_total_calls_limit,
            "total_reserved_cost_micro": cfg.provider_total_reserved_cost_micro,
            "per_call_reserved_cost_micro": cfg.provider_cost_ceiling_micro}


def budget_report(app, snapshot, *, calls=1):
    """Read original immutable reservations, retaining diagnostics when blocked."""
    cfg, store = app.config, app.runtime.store
    now = app.runtime.clock.utc_now_us()
    count, cost = store.db.execute(
        "SELECT count(*),coalesce(sum(reserved_cost_micro),0) FROM cognitive_requests"
    ).fetchone()
    hour = store.db.execute(
        "SELECT count(*) FROM cognitive_requests WHERE created_at_us>=?", (now - HOUR,)
    ).fetchone()[0]
    day = store.db.execute(
        "SELECT count(*) FROM cognitive_requests WHERE created_at_us>=?", (now - 24 * HOUR,)
    ).fetchone()[0]
    profile_source = (
        " FROM cognitive_requests c "
        "JOIN continuity_records r ON r.record_id=c.record_id "
        "JOIN artifacts a ON a.artifact_id=r.payload_artifact_id "
        "WHERE c.created_at_us>=? AND "
        "json_extract(CAST(a.payload AS TEXT),'$.request.route_snapshot.provider_profile_id')=?"
    )
    profile_args = (now - 24 * HOUR, snapshot.provider_profile_id)
    profile = store.db.execute("SELECT count(*)" + profile_source, profile_args).fetchone()[0]
    report = {"reserved_calls_total": count, "reserved_cost_micro_total": cost,
            "calls_last_hour": hour, "calls_last_day": day,
            "provider_calls_last_day": profile, "minimum_calls_for_dialogue": calls,
            "unknown_reservations_refunded": False,
            "accounting": "CONSERVATIVE_RESERVATIONS_NOT_PROVIDER_BILLING",
            "window": "TRAILING_1H_AND_24H_NOT_LOCAL_MIDNIGHT",
            "limits": budget_limits(cfg)}
    reason = projected_budget_block(report, calls=calls)
    recovery, at, message = _budget_recheck(store, report, reason, now, profile_source, profile_args)
    return {**report, "block_reason": reason, "block_message": message,
            "budget_recheck": recovery, "budget_recheck_at_us": at}


_WINDOWS = (
    ("calls_last_hour", "calls_per_hour", HOUR, "过去一小时", "PROVIDER_HOURLY_BUDGET"),
    ("calls_last_day", "calls_per_day", 24 * HOUR, "过去24小时", "PROVIDER_DAILY_BUDGET"),
    ("provider_calls_last_day", "per_provider_calls_per_day", 24 * HOUR, "这个模型服务过去24小时",
     "PROVIDER_PROFILE_DAILY_BUDGET"),
)


def _budget_recheck(store, report, reason, now, profile_source, profile_args):
    if not reason:
        return "NOT_BLOCKED", None, None
    calls = report["minimum_calls_for_dialogue"]
    if reason in {"PROVIDER_TOTAL_CALL_BUDGET", "PROVIDER_TOTAL_RESERVED_COST_BUDGET"}:
        item = "剩余次数" if reason == "PROVIDER_TOTAL_CALL_BUDGET" else "可预留费用"
        return "NO_ROLLING_RESET", None, f"本次授权的{item}不足以支持 {calls} 次调用，等待不会恢复总额度。"
    limits = report["limits"]
    for _, key, _, label, _ in _WINDOWS:
        if limits[key] < calls:
            message = f"{label}的调用上限为 {limits[key]} 次，这次需要 {calls} 次，等待后仍不足。"
            return "LIMIT_BELOW_REQUEST", None, message

    releases = []
    for used, key, duration, _, _ in _WINDOWS:
        allowed = limits[key] - calls
        if report[used] <= allowed:
            continue
        if used == "provider_calls_last_day":
            source, args = profile_source, profile_args
        else:
            source, args = " FROM cognitive_requests c WHERE c.created_at_us>=?", (now - duration,)
        # At most 'allowed' reservations may remain. The lower
        # bound is inclusive, including simultaneous reservations.
        stamp, = store.db.execute("SELECT c.created_at_us" + source +
            " ORDER BY c.created_at_us DESC LIMIT 1 OFFSET ?", (*args, allowed)).fetchone()
        releases.append(stamp + duration + 1)
    at = max(releases)
    utc = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=at)
    message = f"当前余量不足 {calls} 次。若无新增预留，最早可在 {utc.isoformat()} 复查。"
    return "RECHECK_IF_NO_NEW_RESERVATIONS", at, message


def projected_budget_block(report, *, calls):
    """Apply owner admission order to one snapshot without reserving anything."""
    limits = report["limits"]
    total = limits["total_calls"]
    cost = limits["total_reserved_cost_micro"]
    if total is not None and report["reserved_calls_total"] + calls > total:
        return "PROVIDER_TOTAL_CALL_BUDGET"
    if cost is not None and report["reserved_cost_micro_total"] + calls * limits["per_call_reserved_cost_micro"] > cost:
        return "PROVIDER_TOTAL_RESERVED_COST_BUDGET"
    for used, key, _, _, reason in _WINDOWS:
        if report[used] + calls > limits[key]:
            return reason
    return None


def budget(app, snapshot, *, calls=1):
    """Same admission order/bounds; inspection never reserves or refunds."""
    report = budget_report(app, snapshot, calls=calls)
    if report['block_reason']:
        raise CoreError(report['block_reason'])
    return report


def provider_readiness(app, *, privacy="PROJECT", operation="COGNITION", candidate=None):
    result = {"operation": operation, "privacy_class": privacy, "state": "UNKNOWN",
              "network_calls": 0, "live_check": "LIVE_PROVIDER_CHECK_NOT_AUTHORIZED",
              "qualification": "NOT_ESTABLISHED_BY_READINESS", "dispatch_happened": False,
              "budget_limits": budget_limits(app.config)}
    if candidate is not None:
        result["candidate"] = candidate
    try:
        authority = ProviderConfigurationAuthority()
        config = ProviderConfigService(app.home / "providers.json", authority)
        document = config.load()
        result["configuration_revision"] = document.revision
        if candidate is not None and candidate["configuration_revision"] != document.revision:
            raise CoreError("PROVIDER_CONFIG_REVISION_CONFLICT")
        if not document.providers or not document.models or (candidate is None and not document.routes):
            raise CoreError("PROVIDER_UNCONFIGURED")
        if app.router is None:
            raise CoreError("RUNTIME_PROVIDER_UNBOUND")
        from ..presence.resources import resource_state

        resources = resource_state(app.runtime.store, app.runtime.config)
        result["unresolved_calls"] = resources.unresolved_calls
        if candidate is not None and resources.unresolved_live_calls:
            raise CoreError("UNRESOLVED_PROVIDER_CALL_NO_RETRY")
        if app.session is not None and sum(w.is_alive() for w in app.session._workers) >= 2:
            raise CoreError("PROVIDER_WORKER_BOUND_PRE_DISPATCH")
        snapshot = app.router.inspect(RouteRequest(
            operation=operation, privacy_class=privacy,
            timeout_ms=app.config.provider_timeout_ms,
            cost_ceiling=app.config.provider_cost_ceiling_micro,
            context_limit=app.config.provider_context_tokens,
            output_limit=app.config.provider_output_tokens,
            exact_provider_profile_id=candidate["provider_profile_id"] if candidate else None,
            exact_model_profile_id=candidate["model_profile_id"] if candidate else None,
        ), app.policy)
        if candidate is not None and snapshot.config_revision != candidate["configuration_revision"]:
            raise CoreError("PROVIDER_CONFIG_REVISION_CONFLICT")
        result["route"] = snapshot.model_dump(mode="json")
        result["budget"] = budget_report(app, snapshot, calls=2 if operation == "COGNITION" else 1)
        if result["budget"]["block_reason"]:
            raise CoreError(result["budget"]["block_reason"])
        result["state"] = "READY_LOCAL_GATES"
    except CoreError as exc:
        result["state"] = "PROVIDER_UNCONFIGURED" if exc.code == "PROVIDER_CONFIG_UNAVAILABLE" else exc.code
    return result


def provider_settings(app):
    """Project the active runtime resolver, not a fresh resolver-free factory."""
    if app.router is None:
        from .live_api.provider_settings import projection
        return projection(app.home)
    authority = ProviderConfigurationAuthority()
    config = ProviderConfigService(app.home / "providers.json", authority)
    return ProviderSettingsService(config, authority, app.router.factory).projection()
