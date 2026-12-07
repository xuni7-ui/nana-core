"""Qualify certificate rotation on the existing independent rescue runtime."""

import argparse
import hashlib
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import runpy
import secrets
import ssl
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
RUNTIME = "af8c525c36f62f381b839d19066d8877beef04cc"


def openssl(*args):
    return subprocess.check_output(["openssl", *map(str, args)], stderr=subprocess.PIPE)


def import_bundle(work, alias, cert, key, ca, password, pem_password):
    """Do the export/import on this host, with no plaintext key output."""
    archive = work / f"{alias}.p12"
    imported_leaf = work / f"{alias}-imported.pem"
    imported_key = work / f"{alias}-imported.key"
    pass_file = f"file:{password}"
    openssl("verify", "-purpose", "sslclient", "-CAfile", ca, cert)
    openssl("pkcs12", "-export", "-name", alias, "-in", cert, "-inkey", key,
            "-out", archive, "-passout", pass_file)
    openssl("pkcs12", "-in", archive, "-clcerts", "-nokeys", "-out", imported_leaf, "-passin", pass_file)
    openssl("pkcs12", "-in", archive, "-nocerts", "-out", imported_key, "-passin", pass_file,
            "-passout", f"file:{pem_password}")
    der = openssl("x509", "-in", imported_leaf, "-outform", "DER")
    if der != openssl("x509", "-in", cert, "-outform", "DER"):
        raise RuntimeError("PKCS12_CHANGED_CERTIFICATE")
    ctx = ssl.create_default_context(cafile=ca)
    # load_cert_chain also checks that the imported private key matches the leaf.
    ctx.load_cert_chain(imported_leaf, imported_key, password=pem_password.read_text().strip())
    return ctx, hashlib.sha256(der).hexdigest()


def http(port, ctx, path="/status", method="GET", body=None, headers=None):
    conn = HTTPSConnection(LOOPBACK, port, context=ctx, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        result = conn.getresponse()
        return result.status, result.read()
    finally:
        conn.close()


def terminate_panel(child):
    child.terminate()
    try:
        child.wait(timeout=6)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=6)


def run(bundle, parent):
    if os.getuid() == 0:
        raise ValueError("OWNED_NONROOT_FIXTURE_REQUIRED")
    source = json.loads((bundle / "runtime.json").read_text())["source_commit"]
    if source != RUNTIME:
        raise ValueError("USE_PINNED_PHONE_RESCUE_INSTALL")
    # Never import Core or open files from the repository checkout.
    sys.path.insert(0, str(bundle / "src"))
    from nana_core.life.control import request
    from nana_core.life.live_api.contracts import Binding
    from nana_core.life.live_api.supervisor import Release, Supervisor
    from tempfile import TemporaryDirectory

    initialize = runpy.run_path(str(SCRIPTS / "installed_gateway_probe.py"))["initialize"]
    helpers = runpy.run_path(str(SCRIPTS / "maintenance_topology_probe.py"))
    issue_certs = runpy.run_path(str(SCRIPTS / "maintenance_phone_probe.py"))["issue_certs"]
    port, gateway_port = helpers["free_port"](), helpers["free_port"]()
    assert port != gateway_port

    with TemporaryDirectory(prefix="nana-cert-", dir=parent) as temporary:
        work = Path(temporary)
        home, host = work / "life", work / "host"
        host.mkdir(mode=0o700)
        subject, lineage = initialize(bundle, home)
        tls = issue_certs(work)
        password = work / "fixture-password"
        pem_password = work / "fixture-pem-password"
        password.write_text(secrets.token_urlsafe(32) + "\n")
        pem_password.write_text(secrets.token_urlsafe(32) + "\n")
        old_ctx, old_pin = import_bundle(
            work, "nana-old", tls["operatorCert"], tls["operatorKey"], tls["ca"], password, pem_password)
        new_ctx, new_pin = import_bundle(
            work, "nana-reissued", tls["siblingCert"], tls["siblingKey"], tls["ca"], password, pem_password)
        assert old_pin == tls["fingerprint"] and new_pin != old_pin
        release = Release(release_id="installed", source_commit=source, root=str(bundle), python=sys.executable)
        binding = Binding(subject_id=subject, lineage_binding=lineage)
        supervisor = Supervisor(home, host, binding, [release], active_release=release.release_id)
        state = work / "maintenance"
        command = [sys.executable, "-B", "-I", bundle / "maintenance/maintain.py", "serve",
                   "--state", state, "--port", str(port), "--gateway-port", str(gateway_port),
                   "--bundle", bundle, "--home", home, "--gateway-state", host, "--operator-host", LOOPBACK,
                   "--operator-cert", tls["serverCert"], "--operator-key", tls["serverKey"],
                   "--operator-ca", tls["ca"]]

        def core_identity():
            result = supervisor.status()
            assert result["process_ready"] and result["owner_managed"] and result["runtime_active"]
            assert request(home, {"operation": "view", "view": "status"}, timeout=2)["ok"] is True
            return (result["subject_id"], result["lineage_binding"], result["owner_epoch"],
                    supervisor.state.read()["owner"])

        def access(pin, admitted, refused):
            # Use fresh TLS connections, keeping the old credential available
            # on the client after it is removed from the server registration.
            with (work / "panel.log").open("ab") as log:
                child = subprocess.Popen([*command, "--operator-fingerprint", pin], cwd=work,
                                         stdout=log, stderr=log, stdin=subprocess.DEVNULL)
                try:
                    def read_ready():
                        if child.poll() is not None:
                            raise RuntimeError("MAINTENANCE_HTTPS_FAILED")
                        code, data = http(port, admitted)
                        if code != 200:
                            raise RuntimeError("REGISTERED_CERTIFICATE_REJECTED")
                        return json.loads(data)

                    view = helpers["wait_for"](read_ready, lambda row: row.get("runtime") == "READY", timeout=18)
                    assert view["model_configured"] is False
                    assert http(port, admitted, "/")[0] == 200
                    assert http(port, refused, "/")[0] == 403
                    assert http(port, refused)[0] == 403
                    origin = f"https://{LOOPBACK}:{port}"
                    assert http(port, refused, "/recover", "POST", "confirmation=invalid", {
                        "Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})[0] == 403
                    assert not (state / "pending-gateway.json").exists()
                    return core_identity()
                finally:
                    terminate_panel(child)

        try:
            supervisor.start()
            original = core_identity()
            before = access(old_pin, old_ctx, new_ctx)
            rotated = access(new_pin, new_ctx, old_ctx)
            assert before == rotated == core_identity() == original
        finally:
            try:
                supervisor.stop()
            finally:
                supervisor.close()

    return {
        "installed_runtime_commit": source,
        "certificate_format": "PASSWORD_PROTECTED_PKCS12_OPENSSL_EXPORT_AND_IMPORT",
        "old_and_new_distinct_leaves_same_issuer": True,
        "private_material": "LOCAL_TEMPORARY_DIRECTORY_REMOVED_NO_UPLOAD",
        "before_rotation": {"old": 200, "new": 403},
        "after_maintenance_only_restart": {"old": 403, "new": 200},
        "revoked_old": {"page": 403, "status": 403, "recovery_post": 403},
        "same_core_subject_lineage_pid_process_start_boot_and_owner_epoch": True,
        "gateway_recovery_attempts": 0,
        "measured_with": "LOCAL_HTTPS_CLIENT_AND_ACTUAL_INSTALLED_CORE",
        "android_certificate_picker": "NOT_RUN_NO_AUTHORIZED_DEVICE",
    }


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--temp-parent", default=Path("/tmp"), type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.bundle.resolve(strict=True), args.temp_parent.resolve(strict=True)), indent=2))
