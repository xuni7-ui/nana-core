"""Actual combined Core, BFF, Space and maintenance, using only an isolated DEV home."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import runpy
import secrets
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

repo = Path(sys.argv[1]).resolve(strict=True)
drive_browser = Path(sys.argv[2]).resolve(strict=True)
maintenance = repo / "packaging/portable/maintenance/maintain.py"
unit = "nana-fixture-gateway.service"

if len(sys.argv) == 4:
    assert sys.argv[3] == "--panel"
    config_path = Path(sys.argv[2])
    setup = json.loads(config_path.read_text())
    main = runpy.run_path(str(maintenance))["main"]

    def read_fixture_unit(requested, action):
        # The process launching this panel owns the real gateway listener.
        # This replacement can only read the simulated systemd unit state.
        assert requested == unit and action == "state"
        return (config_path.parent / "fixture-unit").read_text()

    main.__globals__["systemctl"] = read_fixture_unit
    sys.argv = [str(maintenance), *setup["panel"]]
    main()
    raise SystemExit(0)

os.umask(0o077)
assert os.getuid() != 0
sys.path.insert(0, str(repo / "src"))
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Supervisor

sys.path.insert(0, str(repo))
from tests.first_life_android_v2.test_supervisor import owned

tools = repo / "tools/nana_first_life_android_v2"
ports = runpy.run_path(str(tools / "maintenance_topology_probe.py"))
tls = runpy.run_path(str(tools / "maintenance_certificate_lifecycle_probe.py"))
certs = runpy.run_path(str(tools / "maintenance_phone_probe.py"))["issue_certs"]
FixedRelay = runpy.run_path(str(repo / "deployment/first-life-v2/docker/loopback_relay.py"))["FixedRelay"]
source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
assets = repo / "apps/nana-space/dist"
assert (assets / "index.html").is_file()
# Guard the caller as well as the launch instructions. Nothing can use a public route.
links = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
assert len(links) == 1 and links[0].split(": ", 2)[1] == "lo"

with TemporaryDirectory(prefix="nana-b-joint-",dir="/tmp") as tmp, ExitStack() as cleanup:
    work = Path(tmp)
    host, state = work / "host", work / "maintenance"
    state.mkdir(mode=0o700)
    home, binding, release = owned(work)
    assert release.source_commit == source
    supervisor = Supervisor(home, host, binding, [release],
                            active_release=release.release_id, provider_live_authorized=False)
    cleanup.callback(supervisor.close)
    cleanup.callback(supervisor.stop)
    ready_initial = supervisor.start()
    stopped = supervisor.stop()
    assert ready_initial["process_ready"] and stopped["stop_latch"] and not stopped["runtime_active"]
    password = secrets.token_urlsafe(24)
    auth = AuthService(host / "auth.json", password=password, roles=(Role.READER, Role.CONVERSATION))
    service = GatewayService(supervisor, auth, host)
    sockets = []
    for _ in range(3):
        sock = cleanup.enter_context(socket.socket())
        sock.bind(("127.0.0.1",0))
        sockets.append(sock)
    gateway_port, space_port, panel_port = [sock.getsockname()[1] for sock in sockets]
    issued = certs(work)
    gateway_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    gateway_tls.load_cert_chain(issued["serverCert"], issued["serverKey"])
    authorized = ssl.create_default_context(cafile=issued["ca"])
    authorized.load_cert_chain(issued["operatorCert"], issued["operatorKey"])
    space_origin = f"https://127.0.0.1:{space_port}"
    panel_origin = f"https://127.0.0.1:{panel_port}"
    gateway_host = f"127.0.0.1:{space_port}"
    cfg = work / "target.json"
    attempt = secrets.token_hex(16)
    pending = state / "pending-gateway.json"
    pending.write_text(json.dumps({"attempt_id":attempt,"binding":{
        "unit":unit,"port":gateway_port,"host":gateway_host,"tls":True}}))
    saved_attempt = pending.read_bytes()
    (work / "fixture-unit").write_text("failed")
    cfg.write_text(json.dumps({"subject":binding.subject_id, "lineage":binding.lineage_binding,
        "panelOrigin":panel_origin, "spaceOrigin":space_origin, "password":password,
        "operatorCert":issued["operatorCert"],"operatorKey":issued["operatorKey"],
        "readyMarker":str(work / "start-owner"),"attempt":attempt,
        "playwright":str(repo / "apps/nana-space/node_modules/playwright"),
        "panel":["serve","--state",str(state),"--bundle",str(repo),"--home",str(home),
                 "--scope","project-work","--entity","project-user","--gateway-state",str(host),
                 "--gateway-unit",unit,"--gateway-port",str(gateway_port),"--gateway-host",gateway_host,
                 "--gateway-ca",issued["ca"],"--ingress-port",str(space_port),"--ingress-ca",issued["ca"],
                 "--model","fixture-disabled","--model-port",str(ports["free_port"]()),
                 "--port",str(panel_port),"--operator-host","127.0.0.1",
                 "--operator-cert",issued["serverCert"],"--operator-key",issued["serverKey"],
                 "--operator-ca",issued["ca"],"--operator-fingerprint",issued["fingerprint"]]}))
    sockets[2].close()
    with (work / "panel.log").open("wb") as log:
        panel = subprocess.Popen([sys.executable, "-B", "-I", __file__, str(repo), str(cfg), "--panel"],
            cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        cleanup.callback(tls["terminate_panel"], panel)
        def read_facts():
            status, raw = tls["http"](panel_port, authorized)
            assert status == 200
            return json.loads(raw)
        offline = ports["wait_for"](read_facts,
            lambda f:f["gateway"]=="UNREACHABLE" and f["runtime"]=="STOPPED_OR_CRASHED", timeout=17)
        assert offline["stop_latch"] and offline["model_runtime"] == "SERVICE_UNVERIFIED"
        status, page = tls["http"](panel_port, authorized, "/")
        assert status == 200 and attempt in page.decode() and "恢复结果待核验" in page.decode()
        sockets[0].close()
        bff = cleanup.enter_context(ApiServer(("127.0.0.1",gateway_port),service,
            public_origin=space_origin,web_root=assets,tls_context=gateway_tls))
        bff_thread=Thread(target=bff.serve_forever,daemon=True)
        bff_thread.start()
        cleanup.callback(bff_thread.join,4)
        cleanup.callback(bff.shutdown)
        sockets[1].close()
        relay=FixedRelay(("127.0.0.1",space_port),("127.0.0.1",gateway_port))
        relay_thread=Thread(target=relay.serve,daemon=True)
        relay_thread.start()
        cleanup.callback(relay_thread.join,4)
        cleanup.callback(relay.close)
        (work / "fixture-unit").write_text("active")
        child = subprocess.Popen(["node",drive_browser,cfg],cwd=work,
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        cleanup.callback(tls["terminate_panel"],child)
        try:
            try:
                ports["wait_for"](lambda: (work / "start-owner").exists() or child.poll() is not None,bool,timeout=26)
            except RuntimeError:
                child.terminate()
                _, errors = child.communicate(timeout=6)
                raise RuntimeError(errors.strip() or "BROWSER_NEVER_REQUESTED_OWNER") from None
            if child.poll() is None:
                assert (work / "start-owner").exists()
                resumed = supervisor.start()
                assert resumed["subject_id"] == ready_initial["subject_id"] and resumed["lineage_binding"] == ready_initial["lineage_binding"]
                assert resumed["owner_epoch"] > ready_initial["owner_epoch"] and resumed["process_ready"]
            output, errors = child.communicate(timeout=35)
            if child.returncode:
                raise RuntimeError(errors.strip())
        finally:
            if panel.poll() is not None:
                raise RuntimeError("MAINTENANCE_PROCESS_EXITED")
        assert not pending.exists() and (state / "last-gateway.json").read_bytes() == saved_attempt
        facts = ports["wait_for"](read_facts,
            lambda f:f["gateway"]=="REACHABLE" and f["ingress"]=="REACHABLE" and f["runtime"]=="READY",timeout=20)
        assert facts["model_runtime"] == "SERVICE_UNVERIFIED"
        assert json.loads((host / "supervisor.json").read_text())["stop_latch"] is False
        final = json.loads(output)
        assert final["messagePosts"] == 1
        print(json.dumps({"jointSource":source,"originalSupervisor":True,
            "originalTlsGateway":True,"originalRelay":True,"independentMaintenance":True,
            "fixtureSystemdQueryOnly":True,"fixtureSeededPendingReceipt":True,
            "originalAttemptVerifiedAndRetained":True,"sameSubjectAndLineageAfterExplicitStart":True,
            "modelInferenceCalls":0,"formalHostOrRealDevice":False,**final},indent=2))
