"""Trusted isolated worker. Receives no Store, authority, network or host data."""

import json, os, re, resource, sys
from datetime import datetime, timezone


def utc_seconds(value):
    """A pure conversion inside the worker. No locale or host timezone defaults."""
    if (type(value) is not str or len(value) not in (20, 25) or value.endswith("-00:00")
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                                r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value)):
        raise ValueError("Expected a timestamp with explicit offset and second precision")
    when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    delta = when - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return delta.days * 86400 + delta.seconds


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    resource.setrlimit(resource.RLIMIT_AS, (192 * 1024 * 1024, 192 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
    request = json.load(open("/work/request.json"))
    if sys.argv[1:] == ["--qualify"]:
        checks = {
            name + "_namespace": os.readlink("/proc/self/ns/" + name) != old
            for name, old in request["namespaces"].items()
        }
        checks.update(
            host_paths_absent=not any(
                os.path.exists(p) for p in ("/workspace", "/home", "/root", request["host_marker"])
            ),
            host_env_absent="NANA_SANDBOX_PROBE" not in os.environ,
            no_new_privs="NoNewPrivs:\t1" in open("/proc/self/status").read(),
            no_capabilities=int(next(x.split()[1] for x in open("/proc/self/status") if x.startswith("CapEff:")), 16)
            == 0,
        )
        # bwrap binds /work read-only. An attempted write must fail.
        try:
            open("/work/should-not-write", "w").close()
            checks["readonly_work"] = False
        except OSError:
            checks["readonly_work"] = True
        sys.stdout.write(json.dumps(checks))
        return
    # Static checking is additional hygiene. OS namespaces/read-only mounts,
    # fresh /tmp, empty environment and resource bounds are the isolation fence.
    code = open("/work/skill.py").read()
    namespace = {
        "__builtins__": {
            "sum": sum,
            "len": len,
            "sorted": sorted,
            "min": min,
            "max": max,
            "isinstance": isinstance,
            "int": int,
            "float": float,
            "str": str,
            "list": list,
            "bool": bool,
            "enumerate": enumerate,
            "utc_seconds": utc_seconds,
        }
    }
    exec(compile(code, "/work/skill.py", "exec"), namespace)
    try:
        output = namespace["transform"](request["input"])
    except (LookupError, TypeError, ValueError, ArithmeticError, AttributeError, NameError):
        # No traceback, case data, field names or expected values cross the
        # boundary. Startup, resource and isolation failures remain unknown.
        sys.stdout.write('{"error":"SKILL_TRANSFORM_DATA_ERROR"}')
        return
    try:
        raw = json.dumps({"result": output}, allow_nan=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        # The transform returned, but its value violates the JSON contract.
        # Do not iterate a lazy result or send any part of it back for repair.
        sys.stdout.write('{"error":"SKILL_TRANSFORM_NON_JSON"}')
        return
    if len(raw.encode()) > 8192:
        raise ValueError("OUTPUT_LIMIT")
    sys.stdout.write(raw)


if __name__ == "__main__":
    main()
