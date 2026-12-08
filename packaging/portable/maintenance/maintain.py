"""Independent maintenance for a registered Nana installation."""

import argparse
from datetime import datetime, timezone
import errno
import fcntl
import hashlib
import html
import ipaddress
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import subprocess
import sys
from threading import BoundedSemaphore, Event, Lock, Thread
import time
from urllib.parse import parse_qs
from uuid import uuid4

GATEWAY_PATH = "/api/nana-space/v2/bootstrap"
BODY_LIMIT = 64 * 1024
SAMPLE_INTERVAL_SECONDS = 15
SAMPLE_MAX_AGE_SECONDS = 45
PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
RECOVERY_LABELS = {
    "NO_PENDING_ATTEMPT": "尚无恢复回执", "UNKNOWN": "恢复结果待核验",
    "GATEWAY_START_VERIFIED": "原网关监听已核实，聊天仍需独立确认",
    "VERIFY_ORIGINAL_ATTEMPT": "已有尝试，请查询同一回执",
    "RECOVERY_IN_PROGRESS": "原恢复或核验正在处理，结果尚未核实",
    "UNIT_STATE_UNVERIFIED": "原宿主单元状态待核实", "START_NOT_ADMITTED": "网关未满足启动条件",
    "OPERATOR_STOP_ENABLED": "原宿主停机标记已设置", "DISK_PROTECTION": "磁盘空间不足或待核实",
    "CORE_NOT_VERIFIED": "Core 或停机标记待核实", "RECOVERY_RECORD_UNAVAILABLE": "无法确认恢复记录",
    "PENDING_RECEIPT_UNVERIFIED": "恢复回执无法核实", "RECOVERY_BINDING_UNVERIFIED": "恢复回执与原登记不符",
    "GATEWAY_UNIT_NOT_CONFIGURED": "未登记网关恢复单元",
}
PROBE = """
import json
import runpy
import sys
from pathlib import Path

root, home, scope, entity, maintenance = sys.argv[1:]
sys.path.insert(0, str(Path(root) / 'src'))
from nana_core.life.cloud import health
from nana_core.contracts import CoreError
out = {}
try:
    h = health(home)
    state = h['runtime']
    out['runtime'] = 'UNKNOWN'
    if state.get('process_alive') is False:
        out['runtime'] = 'STOPPED_OR_CRASHED'
    elif state.get('process_alive') is True:
        out['runtime'] = 'LIVE_NOT_READY'
        lease = state.get('lease') or {}
        if lease.get('state') == 'ACTIVE' and state.get('heartbeat_freshness') == 'STALE':
            out['runtime'] = 'LIVE_LEASE_EXPIRED'
        elif h['process_ready'] and h['control_ready'] is True:
            from nana_core.life.control import request
            try:
                status = request(home, {'operation': 'view', 'view': 'status'}, timeout=1)
                out['runtime'] = 'READY' if status.get('ok') is True else 'LIVE_CONTROL_UNVERIFIED'
            except (OSError, CoreError):
                out['runtime'] = 'LIVE_CONTROL_UNVERIFIED'
    out['disk_low'] = h['disk_pressure'] == 'LOW_SPACE'
except (OSError, ValueError, CoreError):
    pass
if scope:
    try:
        from nana_core.life.inspector import inspect
        view = inspect(home, scope=scope, entity_id=entity, privacy=('PUBLIC',), limit=4)
        projections = runpy.run_path(maintenance)
        out.update(projections['project_inspector'](view))
        out['domain_signals']['public_learning_queue'] = projections['learning_queue'](home, scope)
    except (OSError, ValueError, CoreError):
        pass
print(json.dumps(out))
"""

DOMAINS = {
    "S1": ("主体标识", ()),
    "S2": ("记忆与经历", ("experience", "provenance", "source_lifecycle")),
    "S3": ("关系与动机", ("needs", "affect", "relationship", "interests")),
    "S4": ("持续运行", ()),
    "S5": ("世界感知", ("world", "provider")),
    "S6": ("判断与计划", ("decisions", "goals")),
    "S7": ("行动与核验", ("authority", "unknown")),
    "S8": ("学习", ("learning",)),
    "S9": ("能力扩展", ("skills",)),
    "S10": ("版本与谱系", ()),
}
DISPLAY = {
    "UNKNOWN": "待核实", "UNVERIFIED": "连接结果待核实", "REACHABLE": "网关可达",
    "UNREACHABLE": "连接被拒绝", "RESPONDED_UNVERIFIED": "有响应，网关身份未核实",
    "READY": "已就绪", "STOPPED_OR_CRASHED": "进程已停，原因待核实",
    "LIVE_NOT_READY": "进程存在，服务未就绪", "PUBLIC_EVIDENCE_SEEN": "有公开观测证据",
    "LIVE_LEASE_EXPIRED": "进程仍在，但原运行租约已过期",
    "LIVE_CONTROL_UNVERIFIED": "进程存在，控制请求未得到有效响应",
    "IDENTITY_READABLE": "已读取原主体身份记录",
    "NO_PUBLIC_EVIDENCE": "有限窗口无公开证据", "RELEASE_SELECTION_SEEN": "已读到版本选择记录",
    "NO_PROBE": "未配置探针", "NOT_CONFIGURED": "未配置", "READY_TO_LOAD": "模型已安装，可按需加载",
    "MODEL_NOT_FOUND": "本地模型未找到", "SERVICE_UNVERIFIED": "本地模型服务不可用或待核实",
    "MODEL_UNAVAILABLE": "这次未获得模型建议，仍可查看独立观测。",
}

COGNITION_STATES = {
    "PREPARED": "已准备", "CALLING": "调用中", "PROPOSED": "已有提议",
    "FAILED": "已失败", "UNKNOWN": "结果待核验", "STALE": "已过期", "REJECTED": "已拒绝",
}
LEARNING_QUEUE_LABELS = {
    "due": "已到期等待", "scheduled": "未到期", "running": "记录标为运行中",
    "paused": "已暂停", "blocked": "受阻", "unknown": "结果待核验",
}


def project_inspector(view):
    """Emit only evidence categories and bounded operational signals."""
    source_sections = {section for _, related in DOMAINS.values() for section in related}
    sections = []
    for section in sorted(source_sections):
        rows = view.sections.get(section, ())
        if any(row.category != "COVERAGE" and (row.record_id or row.source_memory_ids
                                               or (section == "source_lifecycle" and row.category == "MEMORY"))
               for row in rows):
            sections.append(section)
    attempt = next((row for row in view.sections.get("provider", ())
                    if row.category == "COGNITION_ATTEMPT" and row.record_id), None)
    unknown = view.sections.get("unknown", ())
    count = next((int(row.reference) for row in unknown if row.category == "ACTION_COUNT"
                  and row.state == "UNKNOWN" and re.fullmatch(r"[0-9]{1,16}", row.reference)), None)
    if count is None and any(row.category == "COVERAGE" for row in unknown):
        count = 0
    return {"sections": sections, "domain_signals": {
        "last_public_cognition": attempt.state if attempt and attempt.state in COGNITION_STATES else None,
        "last_public_cognition_at_us": attempt.as_of_us if attempt else None,
        "local_unknown_actions": count,
        "active_public_lessons_observed": sum(row.category == "METHOD_LESSON"
            and row.state == "ACTIVE" and bool(row.record_id) for row in view.sections.get("learning", ())),
    }}


def learning_queue(home, scope):
    """Read only the original PUBLIC job headers and their source metadata."""
    from contextlib import closing
    from nana_core.continuity.records import RecordService
    from nana_core.contracts import CoreError
    from nana_core.life.inspector import _ReadView, _regular

    home = Path(home).absolute()
    path = home / "subject/self.db"
    try:
        if home != home.resolve() or home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
            return None
        for suffix in ("", "-wal", "-shm", ".privacy.json"):
            file = Path(str(path) + suffix)
            if file.exists() or file.is_symlink():
                _regular(file)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
            db.row_factory = sqlite3.Row
            deadline = time.monotonic() + 0.5
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            view = _ReadView(db, path, scope, ("PUBLIC",))
            records = RecordService(view)
            jobs = db.execute(
                "SELECT j.state,j.due_at_us,j.record_id FROM jobs j "
                "JOIN continuity_records r ON r.record_id=j.record_id "
                "WHERE r.scope=? AND r.privacy_class='PUBLIC' AND r.lifecycle='ACTIVE' "
                "AND r.record_kind='OPEN_LEARNING' AND j.work_kind='LEARNING' "
                "AND j.state IN ('WAITING','RUNNING','PAUSED','BLOCKED','UNKNOWN') LIMIT 33",
                (scope,),
            ).fetchall()
            if len(jobs) > 32:
                return {"state": "BOUND_EXCEEDED"}
            counts = dict.fromkeys(LEARNING_QUEUE_LABELS, 0)
            now = view.clock.utc_now_us()
            for job in jobs:
                if not records.current_support(job["record_id"], read_payload=False):
                    continue
                status = job["state"].lower()
                if status == "waiting":
                    status = "due" if job["due_at_us"] <= now else "scheduled"
                counts[status] += 1
            view.ensure_privacy_current()
            return {"state": "OBSERVED", **counts}
    except (CoreError, OSError, ValueError, sqlite3.Error, TypeError):
        return None


def request(port, path, *, host="127.0.0.1", context=None, body=None, timeout=2):
    connection = (HTTPSConnection("127.0.0.1", port, context=context, timeout=timeout)
                  if context else HTTPConnection("127.0.0.1", port, timeout=timeout))
    try:
        connection.request("POST" if body is not None else "GET", path, body=body,
                           headers={"Host": host, "Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(BODY_LIMIT + 1)
        if len(raw) > BODY_LIMIT:
            raise ValueError("RESPONSE_BOUND")
        return response.status, json.loads(raw)
    finally:
        connection.close()


def probe_gateway_transport(port, host, context):
    try:
        status, data = request(port, GATEWAY_PATH, host=host, context=context)
    except OSError as error:
        return "UNREACHABLE" if error.errno == errno.ECONNREFUSED else "UNVERIFIED"
    except (ValueError, HTTPException):
        return "UNVERIFIED"
    if (status in (200, 401) and isinstance(data, dict)
            and data.get("contract") == "nana-space-live/v2"):
        return "REACHABLE"
    return "RESPONDED_UNVERIFIED"


def gateway(args):
    return probe_gateway_transport(args.gateway_port, args.gateway_host, args.gateway_tls)


def ingress(args):
    if args.ingress_port is None:
        return "NO_PROBE"
    return probe_gateway_transport(args.ingress_port, args.gateway_host, args.ingress_tls)


def core(args):
    if not args.bundle:
        return {}
    try:
        result = subprocess.run(
            [args.bundle / ".venv/bin/python", "-B", "-I", "-c", PROBE, args.bundle,
             args.home, args.scope or "", args.entity or "", Path(__file__).resolve()],
            check=True, capture_output=True, timeout=5,
        )
        data = json.loads(result.stdout)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def supervisor_observation(args):
    if args.gateway_state is None:
        return "NO_PROBE", None
    try:
        with (args.gateway_state / "supervisor.json").open("rb") as stream:
            raw = stream.read(BODY_LIMIT + 1)
        value = json.loads(raw) if len(raw) <= BODY_LIMIT else None
        if isinstance(value, dict) and value.get("schema_version") == 1:
            release = value.get("active_release")
            latch = value.get("stop_latch")
            selected = isinstance(release, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", release)
            return "RELEASE_SELECTION_SEEN" if selected else "UNKNOWN", latch if type(latch) is bool else None
    except (OSError, ValueError):
        pass
    return "UNKNOWN", None


def model_runtime(args):
    if not args.model:
        return "NOT_CONFIGURED"
    try:
        status, data = request(args.model_port, "/api/tags")
    except (OSError, ValueError, HTTPException):
        return "SERVICE_UNVERIFIED"
    models = data.get("models") if isinstance(data, dict) else None
    if status != 200 or not isinstance(models, list):
        return "SERVICE_UNVERIFIED"
    name = args.model if ":" in args.model.rsplit("/", 1)[-1] else args.model + ":latest"
    if any(isinstance(row, dict) and row.get("name") in (args.model, name) for row in models):
        return "READY_TO_LOAD"
    return "MODEL_NOT_FOUND"


def snapshot(args):
    transport = gateway(args)
    observed = core(args)
    sections = observed.get("sections")
    signals = observed.get("domain_signals", {})
    learning = signals.get("public_learning_queue") or {}
    learning_present = learning.get("state") == "OBSERVED" and any(learning[key] for key in LEARNING_QUEUE_LABELS)
    runtime = observed.get("runtime", "UNKNOWN")
    release, stop_latch = supervisor_observation(args)
    domains = {}
    for key, (_, related) in DOMAINS.items():
        if key == "S4":
            state = runtime
        elif key == "S10":
            state = release
        elif sections is None:
            state = "UNKNOWN"
        elif key == "S1":
            state = "IDENTITY_READABLE"
        elif key == "S8" and learning_present:
            state = "PUBLIC_EVIDENCE_SEEN"
        elif any(section in sections for section in related):
            state = "PUBLIC_EVIDENCE_SEEN"
        else:
            state = "NO_PUBLIC_EVIDENCE"
        domains[key] = state
    return {"gateway": transport, "ingress": ingress(args), "runtime": runtime, "stop_latch": stop_latch,
            "disk_low": observed.get("disk_low"),
            "domains": domains, "domain_signals": signals,
            "model_configured": bool(args.model), "model_runtime": model_runtime(args)}


def analyze(args, facts):
    if not args.model:
        return {"state": "MODEL_NOT_CONFIGURED"}
    prompt = ("仅根据以下脱敏的运行观测，用中文简短说明可能故障层、支持证据和建议检查。"
              "UNKNOWN、NO_PROBE、NO_PUBLIC_EVIDENCE 都不能证明故障。"
              "不要提供命令、要求秘密或声称已经修复。\n" + json.dumps(facts))
    try:
        status, result = request(args.model_port, "/api/generate", timeout=40, body=json.dumps({
            "model": args.model, "prompt": prompt, "stream": False, "keep_alive": 0,
            "options": {"num_predict": 192, "num_ctx": 2048},
        }))
        text = result.get("response") if isinstance(result, dict) else None
        if status == 200 and result.get("done") is True and isinstance(text, str) and text.strip():
            return {"state": "ADVISORY_ONLY", "advice": text.strip()[:2000]}
    except (OSError, ValueError, HTTPException):
        pass
    return {"state": "MODEL_UNAVAILABLE"}


def systemctl(unit, verb):
    command = ["/usr/bin/systemctl", "--user"]
    command += ["show", "--property=ActiveState", "--value", unit] if verb == "state" else ["start", unit]
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=12).stdout.strip()


def recover(args, verify=False, *, admission=None):
    """Only start a failed, operator-registered Gateway user unit."""
    if not args.gateway_unit:
        return {"state": "GATEWAY_UNIT_NOT_CONFIGURED"}
    with (args.state / "gateway-recovery.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "RECOVERY_IN_PROGRESS"}
        return recover_locked(args, verify, admission)


def recovery_binding(args):
    return {"unit": args.gateway_unit, "port": args.gateway_port, "host": args.gateway_host,
            "tls": args.gateway_tls is not None}


def saved_recovery(args):
    pending = args.state / "pending-gateway.json"
    last = args.state / "last-gateway.json"
    try:
        with pending.open("rb") as stream:
            raw = stream.read(4097)
        state = "UNKNOWN"
    except FileNotFoundError:
        try:
            with last.open("rb") as stream:
                raw = stream.read(4097)
        except FileNotFoundError:
            return {"state": "NO_PENDING_ATTEMPT"}
        state = "GATEWAY_START_VERIFIED"
    try:
        document = json.loads(raw) if len(raw) <= 4096 else None
        attempt_id = document["attempt_id"]
        if not re.fullmatch(r"[a-f0-9]{32}", attempt_id):
            return {"state": "PENDING_RECEIPT_UNVERIFIED"}
    except (ValueError, KeyError, TypeError):
        return {"state": "PENDING_RECEIPT_UNVERIFIED"}
    if document.get("binding") != recovery_binding(args):
        state = "RECOVERY_BINDING_UNVERIFIED"
    return {"state": state, "attempt_id": attempt_id}


def recover_locked(args, verify, admission=None):
    pending = args.state / "pending-gateway.json"
    last = args.state / "last-gateway.json"
    if verify:
        previous = saved_recovery(args)
        if previous["state"] != "UNKNOWN":
            return previous
        receipt = {"attempt_id": previous["attempt_id"]}
    elif pending.exists():
        return {"state": "VERIFY_ORIGINAL_ATTEMPT"}
    try:
        state = systemctl(args.gateway_unit, "state")
    except (OSError, subprocess.SubprocessError):
        return {"state": "UNIT_STATE_UNVERIFIED"}
    transport = gateway(args)
    if verify:
        if state == "active" and transport == "REACHABLE":
            pending.replace(last)
            sync_dir(args.state)
            record_observation(args, {"event": "GATEWAY_START_VERIFIED", **receipt, "gateway": transport})
            return {"state": "GATEWAY_START_VERIFIED", **receipt}
        return {"state": "UNKNOWN", **receipt}
    if state != "failed" or transport != "UNREACHABLE":
        return {"state": "START_NOT_ADMITTED", "unit": state, "gateway": transport}
    if admission is not None and (blocked := admission(args)):
        return {"state": blocked}
    receipt = {"attempt_id": uuid4().hex}
    try:
        with pending.open("x") as stream:
            json.dump({**receipt, "binding": recovery_binding(args)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        return {"state": "VERIFY_ORIGINAL_ATTEMPT"}
    sync_dir(args.state)
    record(args, {"event": "GATEWAY_START_REQUESTED", **receipt})
    try:
        systemctl(args.gateway_unit, "start")
    except (OSError, subprocess.SubprocessError):
        return {"state": "UNKNOWN", **receipt}
    return recover_locked(args, verify=True)


def phone_start_guard(args):
    _, stop = supervisor_observation(args)
    if stop is True:
        return "OPERATOR_STOP_ENABLED"
    facts = core(args)
    if facts.get("disk_low") is not False:
        return "DISK_PROTECTION"
    if stop is not False or facts.get("runtime") != "READY":
        return "CORE_NOT_VERIFIED"
    return None


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def record(args, event):
    path = args.state / "incidents.jsonl"
    with (args.state / "incidents.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists() and path.stat().st_size >= 128 * 1024:
            path.replace(path.with_suffix(".previous.jsonl"))
        with path.open("a") as stream:
            stream.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **event}) + "\n")


def record_observation(args, event):
    try:
        record(args, event)
    except OSError:
        # Diagnostics must remain readable when the incident disk is full.
        return False
    return True


def recent_incidents(args):
    output = []
    for name in ("incidents.previous.jsonl", "incidents.jsonl"):
        try:
            with (args.state / name).open("rb") as stream:
                rows = stream.read(256 * 1024).splitlines()
        except FileNotFoundError:
            continue
        for raw in rows[-12:]:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(row, dict) or not isinstance(row.get("at"), str):
                continue
            if row.get("event") in {"OBSERVATION_CHANGED", "GATEWAY_START_REQUESTED", "GATEWAY_START_VERIFIED"}:
                keys = ("at", "event", "gateway", "ingress", "runtime", "stop_latch", "disk_low", "attempt_id")
                output.append({key: row[key] for key in keys if key in row})
    return output[-12:]


def core_control_unverified(facts):
    return facts["gateway"] == "REACHABLE" and facts["runtime"] == "LIVE_CONTROL_UNVERIFIED"


def recovery_in_progress(args):
    # A busy recovery lock proves handling, but cannot prove that the unit started.
    try:
        with (args.state / "gateway-recovery.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def recovery_panel(args, token, notice, facts):
    try:
        receipt = saved_recovery(args)
    except OSError:
        receipt = {"state": "RECOVERY_RECORD_UNAVAILABLE"}
    try:
        incidents = recent_incidents(args)
    except OSError:
        incidents = None
    field = f'<input type="hidden" name="confirmation" value="{token}">'
    notice_state = (notice or {}).get("state")
    pending = receipt["state"] == "UNKNOWN"
    processing = (pending or notice_state == "RECOVERY_IN_PROGRESS") and recovery_in_progress(args)
    display_state = "RECOVERY_IN_PROGRESS" if pending and processing else receipt["state"]
    status = RECOVERY_LABELS.get(display_state, "恢复结果待核验")
    message = ("" if notice_state == "RECOVERY_IN_PROGRESS" and not processing
               else RECOVERY_LABELS.get(notice_state, ""))
    settled = incidents is not None and receipt["state"] in {"NO_PENDING_ATTEMPT", "GATEWAY_START_VERIFIED"}
    core_ready = (facts["runtime"] == "READY" and facts.get("stop_latch") is False
                  and facts["disk_low"] is False)
    can_start = args.gateway_unit and settled and core_ready and facts["gateway"] == "UNREACHABLE"
    can_chat = settled and core_ready and facts["gateway"] == facts.get("ingress") == "REACHABLE"
    ingress_refused = settled and core_ready and facts["gateway"] == "REACHABLE" and facts.get("ingress") == "UNREACHABLE"
    chat = ("可在原 Nana Space 试发一条消息。" if can_chat else
            "等待处理结束，再查原回执。" if pending and processing else
            "先查原回执。" if pending else
            "网关可达，Core 已就绪。本机入口代理连接被拒绝，请先检查入口代理。" if ingress_refused else
            "请先核对网关、入口与 Core 的当前观测。")
    receipt_title = "历史恢复回执" if receipt["state"] == "GATEWAY_START_VERIFIED" else "原恢复回执"
    attempt = html.escape(receipt.get("attempt_id", ""))
    history = ""
    if incidents is not None:
        contents = html.escape(json.dumps(incidents, ensure_ascii=False, indent=2))
        history = f"<details><summary>最近事故记录</summary><pre>{contents}</pre></details>"
    confirmed_at = next((row["at"] for row in reversed(incidents or [])
                         if row["event"] == "OBSERVATION_CHANGED"
                         and row.get("gateway") in ("REACHABLE", "UNREACHABLE")
                         and row.get("runtime") in
                         ("READY", "STOPPED_OR_CRASHED", "LIVE_NOT_READY", "LIVE_LEASE_EXPIRED")), None)
    if incidents is None:
        confirmation_history = "近期事故记录暂时无法读取，历史确认时间待核实。"
    elif confirmed_at:
        confirmation_history = f"最近一次网关与 Core 均有明确观测的历史记录 · {html.escape(confirmed_at)}。仅对应当时状态。"
    else:
        confirmation_history = "近期记录中没有同时确认网关与 Core 状态的时间。"
    disabled = "" if can_start else " disabled"
    prominent = ' class="recovery-primary"' if pending else ""
    start = f'<form method="post" action="/recover">{field}<button{disabled}>提交一次网关恢复</button></form>'
    verify = f'<form method="post" action="/verify-recovery">{field}<button{prominent}>查询原恢复回执</button></form>'
    return f"""<section aria-label="网关恢复"><h2>网关恢复</h2>
<p role="status">{html.escape(message) if message != status else ''}</p>
<p><strong>{receipt_title}</strong> · <span>{html.escape(status)}</span></p>
<p id="recovery-receipt">{attempt}</p>
<p id="current-chat"><strong>当前试聊</strong> · {chat}</p>
<p id="last-confirmed-observation">{confirmation_history}</p>
{verify + start if pending else start + verify}
{history}</section>"""


def page(facts, analysis=None, recovery=""):
    esc = html.escape
    def label(code):
        return esc(DISPLAY.get(code, code))

    stopped_with_latch = facts["runtime"] == "STOPPED_OR_CRASHED" and facts.get("stop_latch") is True
    runtime_label = ("进程已停，原宿主要求保持停机" if stopped_with_latch else label(facts["runtime"]))
    core_ready = facts["runtime"] == "READY"

    def domain_label(key):
        if key == "S4":
            return runtime_label
        state = facts["domains"][key]
        # Inspector reads persisted public records independently of the live control probe.
        if key in ("S5", "S6") and not core_ready and state == "PUBLIC_EVIDENCE_SEEN":
            return "当前待核实 · 仅有历史公开记录"
        return label(state)

    rows = "".join(
        f"<tr><th>{key} · {name}</th><td>{domain_label(key)}</td></tr>"
        for key, (name, _) in DOMAINS.items()
    )
    advisory = label((analysis or {}).get("advice", (analysis or {}).get("state", "")))
    disk = {True: "空间不足", False: "空间可用", None: "待核实"}[facts["disk_low"]]
    stop_latch = {True: "已设置", False: "未设置", None: "待核实"}[facts.get("stop_latch")]
    signals = facts.get("domain_signals", {})
    cognition = "探针未返回数据，当前无法核实"
    if facts["domains"]["S5"] not in {"UNKNOWN", "NO_PROBE"}:
        request_status = COGNITION_STATES.get(signals.get("last_public_cognition"))
        started_at = signals.get("last_public_cognition_at_us")
        has_timestamp = type(started_at) is int and 0 < started_at < 253402300799000000
        if request_status is not None:
            prefix = "该次请求 · " if core_ready else "历史请求记录 · 记录状态为"
            cognition = prefix + request_status
        elif has_timestamp:
            cognition = "已读到请求记录，状态待核实" if core_ready else "已读到历史请求记录，状态待核实"
        else:
            cognition = "本次公开观测窗口未发现认知请求"
        if has_timestamp:
            cognition += " · 创建于 " + datetime.fromtimestamp(started_at / 1_000_000, timezone.utc).isoformat(timespec="seconds")
    actions = signals.get("local_unknown_actions")
    lessons = signals.get("active_public_lessons_observed")
    queue = signals.get("public_learning_queue") or {}
    queue_summary = "学习队列探针未返回数据，当前无法核实"
    if queue.get("state") == "OBSERVED":
        queue_summary = " · ".join(f"{title} {queue[key]}" for key, title in LEARNING_QUEUE_LABELS.items())
        if facts["runtime"] == "STOPPED_OR_CRASHED":
            queue_summary = "Core 已停，以下为保留的队列记录 · " + queue_summary
        elif facts["runtime"] != "READY":
            queue_summary = "Core 运行待核实，以下为队列记录 · " + queue_summary
    elif queue.get("state") == "BOUND_EXCEEDED":
        queue_summary = "超出单次观测上限，当前数量待核实"
    core_help = ""
    if stopped_with_latch:
        core_help = "<p>如需确认是否有明确的停机操作，请核对原宿主 STOP 回执。</p>"
    elif facts["runtime"] == "LIVE_LEASE_EXPIRED":
        core_help = """<section aria-label="Core 租约已过期"><h2>Core 租约已过期</h2>
<p>请在原运行管理核对原进程、租约和未决回执。原进程仍在时，先确认退出或新的有效观测，避免启动第二个 Core。</p></section>"""
    elif (facts["runtime"] == "STOPPED_OR_CRASHED" and facts.get("stop_latch") is False
          and facts["disk_low"] is False and facts["gateway"] == "REACHABLE"):
        core_help = """<section aria-label="Core 已退出"><h2>Core 已退出</h2>
<p>请先在原运行管理确认原 Supervisor 是否已经恢复，并核对未决回执。若同一主体仍停机且相关回执已经核实，由获准操作者按原宿主的启动流程处理。</p></section>"""
    elif core_control_unverified(facts):
        next_step = ("原宿主要求保持停机，请核对原 STOP 回执。获准解除停机后，"
                     if facts.get("stop_latch") is True else "")
        core_help = f"""<section aria-label="Core 控制待核实"><h2>Core 控制待核实</h2>
<p>网关可达。请在原宿主核对 Core 进程、控制通道和已有回执。回执待核验时，先确认实际结果。</p>
<p>{next_step}等待新的观测确认 Core 就绪，再看「当前试聊」。</p></section>"""
    observed_at = facts.get("observed_at")
    if facts.get("observation_stale"):
        sampling = f"观测已过期，当前状态待核实。最后完成采样 · {esc(observed_at)}"
    else:
        sampling = (f"本次服务最近采样 · {esc(observed_at)}" if observed_at else
                    "本次服务尚未完成采样")
    advice_basis = ""
    if analysis is not None:
        source_at = analysis.get("observed_at")
        basis = f"模型分析依据的采样 · {esc(source_at)}。" if source_at else "模型分析开始时尚无采样。"
        if facts.get("observation_stale"):
            basis += "当前观测已过期，此建议仅供回看。"
        elif observed_at and source_at != observed_at:
            basis += "已有更新采样，请以上方当前观测为准。"
        advice_basis = f'<p id="advice-observation">{basis}</p>'
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Nana 独立维护</title>
<style>body{{max-width:48rem;margin:2rem auto;padding:0 1rem;font:1rem/1.6 system-ui;overflow-wrap:anywhere}}
th,td{{text-align:left;padding:.3rem 1rem .3rem 0}}button{{font:inherit;padding:.5rem .8rem;min-height:44px;margin:.25rem 0}}
button.recovery-primary{{color:#fff;background:#244c70;border:1px solid #244c70;border-radius:.3rem;font-weight:600}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
<h1>Nana 独立维护</h1><p><strong>{label(facts['gateway'])}</strong> ·
Core <strong>{runtime_label}</strong></p>
<p>本机入口代理 {label(facts.get('ingress', 'UNKNOWN'))}</p>
<p>S4 原宿主停机标记 {stop_latch}</p>
<p>磁盘 {disk} · 本地模型 {label(facts.get('model_runtime', 'UNKNOWN'))}</p>
<p>{sampling}</p>
<p>{'诊断记录暂时无法写入。' if facts.get('audit_available') is False else ''}</p>
{core_help}
{recovery}
<p>各域显示有限的公开证据。证据缺失时，运行状况仍待核实。</p>
<table aria-label="十域观测"><tr><th>域</th><th>观测</th></tr>{rows}</table>
<dl><dt>S5 最近公开认知请求</dt><dd>{esc(cognition)}</dd>
<dt>S7 本机行动待核验数</dt><dd>{esc(str(actions)) if actions is not None else '待核实'}</dd>
<dt>S8 本次读到的有效公开学习记录数（窗口上限 4）</dt><dd>{esc(str(lessons)) if lessons is not None else '待核实'}</dd>
<dt>S8 公开学习队列</dt><dd>{esc(queue_summary)}</dd></dl>
<p><a href="/">查看最新观测与模型建议</a></p>
<form method="post" action="/analyze"><button {'disabled' if not facts['model_configured'] else ''}>
请本地维护模型分析</button></form>
<p>模型的建议需要人工核验。</p>{advice_basis}<pre>{advisory}</pre></html>"""


class MaintenanceHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, tls):
        self.tls = tls
        self.slots = BoundedSemaphore(8)
        super().__init__(address, handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            if self.tls:
                request.settimeout(4)
                try:
                    request = self.tls.wrap_socket(request, server_side=True)
                except OSError:
                    self.shutdown_request(request)
                    return
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def serve(args):
    tls = args.operator_tls
    authority = args.operator_host if tls and args.port == 443 else f"{args.operator_host}:{args.port}"
    origin = f"{'https' if tls else 'http'}://{authority}"
    confirmation = secrets.token_urlsafe(32)
    stopped = Event()
    model_lock = Lock()
    sample_lock = Lock()
    notice = None
    unobserved = {
        "gateway": "UNKNOWN", "ingress": "NO_PROBE" if args.ingress_port is None else "UNKNOWN",
        "runtime": "UNKNOWN", "disk_low": None, "stop_latch": None,
        "domains": dict.fromkeys(DOMAINS, "UNKNOWN"), "domain_signals": {},
        "model_configured": bool(args.model), "model_runtime": "UNKNOWN" if args.model else "NOT_CONFIGURED",
    }
    if args.gateway_state is None:
        unobserved["domains"]["S10"] = "NO_PROBE"
    facts = None
    observation = (unobserved, None)
    advisory = None

    def current_observation():
        current, sampled_at = observation
        if sampled_at is None or time.monotonic() - sampled_at < SAMPLE_MAX_AGE_SECONDS:
            return current
        return {**unobserved, "observed_at": current["observed_at"],
                "audit_available": current["audit_available"], "observation_stale": True}

    def sample_once(*, audit):
        nonlocal facts, observation
        with sample_lock:
            latest = snapshot(args)
            sampled_at = time.monotonic()
            logged = True if audit else observation[0].get("audit_available", True)
            if audit and facts != latest:
                logged = record_observation(args, {"event": "OBSERVATION_CHANGED", **latest})
                if logged:
                    facts = latest
            observation = ({**latest, "observed_at": datetime.now(timezone.utc).isoformat(),
                            "audit_available": logged}, sampled_at)

    def sample():
        while not stopped.is_set():
            sample_once(audit=True)
            stopped.wait(SAMPLE_INTERVAL_SECONDS)

    def request_advice(observed):
        nonlocal advisory
        try:
            result = analyze(args, observed)
            record_observation(args, {"event": "OPERATOR_ANALYSIS", "model_state": result["state"], **observed})
            advisory = {**result, "observed_at": observed.get("observed_at")}
        finally:
            model_lock.release()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(5)
            super().setup()

        def log_message(self, *_):
            pass

        def respond(self, body, content_type):
            raw = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def admitted(self):
            if self.headers.get_all("Host") != [authority]:
                return False
            if tls:
                cert = self.connection.getpeercert(binary_form=True)
                return bool(cert and secrets.compare_digest(hashlib.sha256(cert).hexdigest(), args.operator_fingerprint))
            return True

        def render(self):
            current = current_observation()
            panel = recovery_panel(args, confirmation, notice, current) if tls else ""
            self.respond(page(current, advisory, panel), "text/html")

        def do_GET(self):
            if not self.admitted():
                return self.send_error(403)
            if self.path not in ("/", "/status"):
                return self.send_error(404)
            if self.path == "/status":
                return self.respond(json.dumps(current_observation()), "application/json")
            return self.render()

        def recover_gateway(self):
            nonlocal notice
            if not tls:
                return self.send_error(404)
            lengths = self.headers.get_all("Content-Length") or []
            if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,3}", lengths[0])
                    or self.headers.get("Transfer-Encoding") is not None
                    or self.headers.get("Content-Type") != "application/x-www-form-urlencoded"):
                return self.send_error(400)
            try:
                form = parse_qs(self.rfile.read(int(lengths[0])).decode("ascii"), max_num_fields=1)
            except (UnicodeError, ValueError):
                return self.send_error(400)
            if not secrets.compare_digest(form.get("confirmation", [""])[0].encode(), confirmation.encode()):
                return self.send_error(403)
            try:
                notice = recover(args, verify=self.path == "/verify-recovery", admission=phone_start_guard)
            except OSError:
                notice = {"state": "RECOVERY_RECORD_UNAVAILABLE"}
            if self.path == "/verify-recovery":
                sample_once(audit=False)
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            if not self.admitted() or self.headers.get_all("Origin") != [origin]:
                return self.send_error(403)
            if self.path in ("/recover", "/verify-recovery"):
                return self.recover_gateway()
            if self.path != "/analyze":
                return self.send_error(404)
            nonlocal advisory
            if args.model and model_lock.acquire(blocking=False):
                observed = current_observation()
                advisory = {"state": "本地模型正在分析，稍后查看建议。",
                            "observed_at": observed.get("observed_at")}
                Thread(target=request_advice, args=(observed,), daemon=True).start()
            return self.render()

    with MaintenanceHTTPServer((args.listen, args.port), Handler, tls) as server:
        Thread(target=sample, daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stopped.set()


def port(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("invalid loopback port")
    return number


def configure_operator(parser, args):
    addr = args.listen
    materials = (args.operator_host, args.operator_cert, args.operator_key, args.operator_ca, args.operator_fingerprint)
    args.operator_tls = None
    if any(materials):
        if args.operation != "serve" or not all(materials):
            parser.error("operator HTTPS requires serve, host, cert, key, client CA and client fingerprint")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", args.operator_host):
            parser.error("invalid HTTPS host")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", args.operator_fingerprint):
            parser.error("invalid operator certificate SHA-256 fingerprint")
        if not (addr.is_loopback or any(addr in net for net in PRIVATE_NETWORKS)):
            parser.error("operator HTTPS requires a loopback or private IPv4 bind")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.operator_cert, args.operator_key)
        context.load_verify_locations(cafile=str(args.operator_ca))
        context.verify_mode = ssl.CERT_REQUIRED
        args.operator_tls = context
        args.operator_host = args.operator_host.lower()
        args.operator_fingerprint = args.operator_fingerprint.lower()
    else:
        if addr != ipaddress.IPv4Address("127.0.0.1"):
            parser.error("plain HTTP is limited to 127.0.0.1")
        args.operator_host = "127.0.0.1"
    args.listen = str(addr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("serve", "status", "analyze", "start-gateway", "verify-gateway"))
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=port, default=18767)
    parser.add_argument("--listen", type=ipaddress.IPv4Address, default="127.0.0.1")
    parser.add_argument("--operator-host")
    parser.add_argument("--operator-cert", type=Path)
    parser.add_argument("--operator-key", type=Path)
    parser.add_argument("--operator-ca", type=Path)
    parser.add_argument("--operator-fingerprint")
    parser.add_argument("--gateway-port", type=port, default=18765)
    parser.add_argument("--gateway-host", default="127.0.0.1:18765")
    parser.add_argument("--gateway-ca", type=Path)
    parser.add_argument("--ingress-port", type=port, help="Optional separate loopback ingress listener")
    parser.add_argument("--ingress-ca", type=Path)
    parser.add_argument("--gateway-state", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--home", type=Path)
    parser.add_argument("--scope")
    parser.add_argument("--entity")
    parser.add_argument("--model")
    parser.add_argument("--model-port", type=port, default=11434)
    parser.add_argument("--gateway-unit")
    args = parser.parse_args()
    if bool(args.bundle) != bool(args.home) or bool(args.scope) != bool(args.entity):
        parser.error("supply bundle/home and scope/entity as pairs")
    if not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]{1,5})?", args.gateway_host):
        parser.error("invalid gateway Host")
    if args.ingress_port == args.gateway_port or (args.ingress_ca and args.ingress_port is None):
        parser.error("supply a separate ingress listener")
    if args.gateway_unit and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}\.service", args.gateway_unit):
        parser.error("invalid registered systemd user unit")
    if args.model and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", args.model):
        parser.error("invalid local model name")
    configure_operator(parser, args)
    os.umask(0o077)
    args.state = args.state.absolute()
    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (args.state.resolve() != args.state or args.state.stat().st_uid != os.getuid()
            or args.state.stat().st_mode & 0o077):
        parser.error("state must be an owned private directory")
    args.gateway_tls = ssl.create_default_context(cafile=str(args.gateway_ca)) if args.gateway_ca else None
    args.ingress_tls = ssl.create_default_context(cafile=str(args.ingress_ca)) if args.ingress_ca else None
    if args.operation == "serve":
        try:
            serve(args)
        except KeyboardInterrupt:
            pass
        return
    if args.operation in ("start-gateway", "verify-gateway"):
        result = recover(args, verify=args.operation == "verify-gateway")
    else:
        facts = snapshot(args)
        result = analyze(args, facts) if args.operation == "analyze" else facts
        if args.operation == "analyze":
            record(args, {"event": "OPERATOR_ANALYSIS", "model_state": result["state"], **facts})
    print(json.dumps(result, ensure_ascii=False))
    if args.operation in ("start-gateway", "verify-gateway") and result["state"] != "GATEWAY_START_VERIFIED":
        sys.exit(2)


if __name__ == "__main__":
    main()
