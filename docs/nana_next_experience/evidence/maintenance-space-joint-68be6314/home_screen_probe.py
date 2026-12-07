"""Read the exact paired Web home-screen assets through the original HTTPS BFF."""
from html.parser import HTMLParser
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import runpy
import socket
import ssl
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urljoin, urlsplit

repo = Path(sys.argv[1]).resolve(strict=True)
os.umask(0o077)
links = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
assert len(links) == 1 and links[0].split(": ", 2)[1] == "lo"
sys.path[:0] = [str(repo / "src"), str(repo)]
from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Role
from nana_core.life.live_api.server import ApiServer
from nana_core.life.live_api.supervisor import Supervisor
from tests.first_life_android_v2.test_supervisor import owned
from secrets import token_urlsafe

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and "rel" in values and "href" in values:
            self.links[values["rel"]] = values["href"]

with TemporaryDirectory(prefix="nana-stage-web-",dir="/tmp") as temporary:
    work = Path(temporary)
    home, binding, release = owned(work)
    host = work / "host"
    supervisor = Supervisor(home, host, binding, [release], active_release=release.release_id,
                            provider_live_authorized=False)
    try:
        tools = repo / "tools/nana_first_life_android_v2"
        issue = runpy.run_path(str(tools / "maintenance_phone_probe.py"))["issue_certs"]
        certs = issue(work)
        server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_tls.load_cert_chain(certs["serverCert"],certs["serverKey"])
        client_tls = ssl.create_default_context(cafile=certs["ca"])
        auth = AuthService(host / "auth.json", password=token_urlsafe(18), roles=(Role.READER,))
        service = GatewayService(supervisor, auth, host)
        root = repo / "apps/nana-space/dist"
        # No browser session is used. Register the exact isolated loopback authority.
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1",0))
            port = reserved.getsockname()[1]
        origin = f"https://127.0.0.1:{port}"
        with ApiServer(("127.0.0.1",port),service,public_origin=origin,
                       web_root=root,tls_context=server_tls) as bff:
            worker = Thread(target=bff.serve_forever,daemon=True)
            worker.start()
            def fetch(href):
                url = urlsplit(urljoin(origin,href))
                assert (url.scheme,url.netloc) == ("https",f"127.0.0.1:{bff.server_port}")
                target = url.path + (f"?{url.query}" if url.query else "")
                client = HTTPSConnection("127.0.0.1",bff.server_port,context=client_tls,timeout=4)
                try:
                    client.request("GET",target)
                    response = client.getresponse()
                    return response.status,dict(response.getheaders()),response.read()
                finally:
                    client.close()
            try:
                status, headers, _ = fetch("/")
                assert status == 303 and headers["Location"] == "/index.html?source=live"
                _, _, homepage = fetch(headers["Location"])
                page = Links()
                page.feed(homepage.decode())
                assert page.links["manifest"] == "/manifest.webmanifest"
                code, mime, data = fetch(page.links["manifest"])
                assert code == 200 and mime["Content-Type"].startswith("application/manifest+json")
                manifest = json.loads(data)
                assert manifest["display"] == "standalone" and manifest["scope"] == "/"
                assert manifest["start_url"] == "/index.html?source=live#home"
                code, _, entry = fetch(manifest["start_url"])
                assert code == 200 and entry == homepage == (root / "index.html").read_bytes()
                sizes = [("Apple touch",page.links["apple-touch-icon"],180)]
                sizes.extend((item["sizes"], item["src"],int(item["sizes"].split("x")[0])) for item in manifest["icons"])
                for _, href, size in sizes:
                    code, mime, icon = fetch(href)
                    assert code == 200 and mime["Content-Type"] == "image/png"
                    assert icon.startswith(b"\x89PNG\r\n\x1a\n")
                    assert struct.unpack(">II",icon[16:24]) == (size,size)
                assert fetch("/index.html?source=demo")[0] == 403
                assert supervisor.child is None and supervisor.status()["stop_latch"]
            finally:
                bff.shutdown()
                worker.join(4)
    finally:
        supervisor.close()

print(json.dumps({"originalHttpsStaticHandler":True,"samePairedBuild":True,
    "manifestMime":"application/manifest+json","startupRoute":manifest["start_url"],
    "standalone":True,"validatedIconSizes":[size for _,_,size in sizes],
    "demoEntryBlocked":True,"coreStarted":False,"realIosDevice":False},indent=2))
