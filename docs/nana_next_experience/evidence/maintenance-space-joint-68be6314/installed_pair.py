"""Read one source-matched installed Core/BFF/maintenance and Web pairing."""
from hashlib import sha1, sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import runpy
from secrets import token_urlsafe
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

fixed = "6694b50314db7dd1332a4666074a3b9c22a4671c"
known_index = "c2e4828607fb5753240b169feea6d4fcec8de240ea48dcfa9bd4351527dc377e"
bundle, web, repo = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
os.umask(0o077)
links = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
assert len(links) == 1 and links[0].split(": ", 2)[1] == "lo"
assert os.getuid() != 0
assert Path(sys.prefix) == bundle / ".venv"
runtime = json.loads((bundle / "runtime.json").read_text())
assert runtime["source_commit"] == fixed

def blob_hash(raw):
    return sha1(f"blob {len(raw)}\x00".encode() + raw, usedforsecurity=False).hexdigest()

raw_tree = subprocess.check_output(["git","ls-tree","-r","-z",fixed,"--","src","packaging/portable"], cwd=repo)
blobs = {}
for entry in raw_tree.split(b"\x00"):
    if entry:
        meta, name = entry.split(b"\t",1)
        blobs[name.decode()] = meta.decode().split()[2]
source_paths = json.loads((bundle / "runtime-boundary.json").read_text())["runtime_source_assets"]
for name in source_paths:
    assert blob_hash((bundle / name).read_bytes()) == blobs[name], name
for path in ("maintenance/maintain.py","host_gateway.py","install.sh"):
    assert blob_hash((bundle / path).read_bytes()) == blobs["packaging/portable/" + path]
assert sha256((web / "index.html").read_bytes()).hexdigest() == known_index
assets = {file.relative_to(web).as_posix():sha256(file.read_bytes()).hexdigest()
          for file in sorted(web.rglob("*")) if file.is_file()}

sys.path.insert(0, str(bundle / "src"))
import nana_core
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Binding, Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Release, Supervisor
assert Path(nana_core.__file__).resolve().is_relative_to(bundle / "src")
tools = repo / "tools/nana_first_life_android_v2"
initialize = runpy.run_path(str(tools / "installed_gateway_probe.py"))["initialize"]
issue_certs = runpy.run_path(str(tools / "maintenance_phone_probe.py"))["issue_certs"]

with TemporaryDirectory(prefix="nana-ip-",dir="/tmp") as directory:
    work = Path(directory)
    home, host = work / "life", work / "host"
    host.mkdir(mode=0o700)
    subject, lineage = initialize(bundle, home)
    binding = Binding(subject_id=subject,lineage_binding=lineage)
    release = Release(release_id="installed",source_commit=fixed,root=str(bundle),python=sys.executable)
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1",0))
        port = reserve.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    roles = (Role.READER,Role.CONVERSATION)
    config = work / "host.json"
    config.write_text(json.dumps({"home":str(home),"host_state":str(host),"port":port,
        "binding":binding.model_dump(mode="json"),"public_origin":origin,
        "releases":[release.model_dump(mode="json")],"active_release":"installed",
        "web_root":str(web),"roles":[role.value for role in roles]}))
    checked = subprocess.check_output([sys.executable,"-I","-B",bundle / "host_gateway.py",
                                      "--config",config,"--check-only"],cwd=bundle)
    checked = json.loads(checked)
    assert checked["state"] == "READ_ONLY_BINDING_CHECKED"
    assert checked["subject_id"] == subject and checked["lineage_binding"] == lineage
    assert checked["persistent_changes"] == checked["provider_calls"] == 0

    supervisor = Supervisor(home, host, binding, [release],active_release="installed",
                            provider_live_authorized=False)
    try:
        started=supervisor.start()
        assert started["process_ready"] and started["owner_managed"]
        password = token_urlsafe(24)
        auth = AuthService(host / "auth.json",password=password,roles=roles)
        gateway = GatewayService(supervisor,auth,host)
        certs = issue_certs(work)
        server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_tls.load_cert_chain(certs["serverCert"],certs["serverKey"])
        trust=ssl.create_default_context(cafile=certs["ca"])
        def fetch(path,*,method="GET",body=None,headers=None):
            connection=HTTPSConnection("127.0.0.1",port,context=trust,timeout=5)
            try:
                connection.request(method,path,body=body,headers=headers or {})
                response=connection.getresponse()
                return response.status,dict(response.getheaders()),response.read()
            finally:
                connection.close()

        with ApiServer(("127.0.0.1",port),gateway,public_origin=origin,
                       web_root=web,tls_context=server_tls) as bff:
            server=Thread(target=bff.serve_forever,daemon=True)
            server.start()
            try:
                index, _, index_data=fetch("/index.html?source=live")
                assert index == 200 and sha256(index_data).hexdigest()==known_index
                runtime_assets=[name for name in assets if name.startswith("assets/LiveSpace-") and name.endswith(".js")]
                assert len(runtime_assets) == 1
                js, mime, javascript = fetch("/"+runtime_assets[0])
                assert js == 200 and "javascript" in mime["Content-Type"] and sha256(javascript).hexdigest() == assets[runtime_assets[0]]
                login, headers, raw = fetch("/api/nana-space/v2/session",method="POST",
                    body=json.dumps({"password":password,"subject_id":subject}),
                    headers={"Origin":origin,"Content-Type":"application/json"})
                assert login==200 and json.loads(raw)["subject_id"]==subject
                code, _, body = fetch("/api/nana-space/v2/bootstrap",
                                      headers={"Cookie":headers["Set-Cookie"].split(";",1)[0]})
                current=json.loads(body)
                assert code==200 and current["lineage_binding"]==lineage and current["subject_id"]==subject
                assert current["data"]["host"]["source_commit"]==fixed and current["data"]["host"]["process_ready"]
                assert current["owner_epoch"]==started["owner_epoch"]
                observed=subprocess.check_output([sys.executable,"-I","-B",bundle / "maintenance/maintain.py",
                    "status","--state",work / "maintenance","--bundle",bundle,"--home",home,
                    "--gateway-state",host,"--scope","project-work","--entity","project-user",
                    "--gateway-port",str(port),"--gateway-host",f"127.0.0.1:{port}","--gateway-ca",certs["ca"]],
                    cwd=bundle)
                observed=json.loads(observed)
                assert observed["gateway"]=="REACHABLE" and observed["runtime"]=="READY"
                assert observed["domains"]["S1"]=="IDENTITY_READABLE" and observed["domains"]["S4"]=="READY"
            finally:
                bff.shutdown()
                server.join(4)
    finally:
        assert supervisor.stop()["runtime_active"] is False
        supervisor.close()

print(json.dumps({"fixedSource":fixed,"payloadSourceFilesMatched":len(source_paths),
    "maintenanceEntrypointMatched":True,"installedCoreImports":True,"readOnlyHostCheck":checked["state"],
    "httpsStatic":{"indexHttp":index,"webEntryHttp":js,"webIndexSha256":known_index,"webFiles":len(assets)},
    "originalAuthAndBootstrap":{"loginHttp":login,"bootstrapHttp":code,"subjectAndLineageMatched":True},
    "independentMaintenance":{"gateway":observed["gateway"],"runtime":observed["runtime"],
                              "S1":observed["domains"]["S1"],"S4":observed["domains"]["S4"]},
    "originalSupervisorExitVerified":True,"messagePosts":0,"recoveryPosts":0,"modelInferenceCalls":0,
    "productionOrRealDevice":False},indent=2))
