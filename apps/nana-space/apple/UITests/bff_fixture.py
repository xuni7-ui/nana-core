"""Local iOS qualification with the original HTTP, authorization and receipt code."""

import argparse
import ssl
from pathlib import Path

from nana_core.life.live_api.auth import AuthService
from nana_core.life.live_api.bridge import GatewayService
from nana_core.life.live_api.contracts import Binding, Role
from nana_core.life.live_api.server import ApiServer, Handler


class FixtureHost:
    binding = Binding(subject_id="ios-qualification", lineage_binding="a" * 64)
    provider_live_authorized = False

    def __init__(self):
        self.epoch = 1

    def status(self):
        return {"owner_epoch": self.epoch, "subject_id": self.binding.subject_id, "process_ready": True}

    def restart(self):
        self.epoch += 1
        return self.status()


class QualificationGateway(GatewayService):
    def envelope(self, data, **kwargs):
        response = super().envelope(data, **kwargs)
        for capability in ("shared_life_candidates", "conversation_history", "backup_status"):
            response["capabilities"][capability] = False
        return response

    def provider_status(self):
        return {"state": "NO_PROVIDER_PROFILE"}

    def snapshot(self, principal, page):
        principal.require(Role.READER)
        return self.envelope({"page": page.value, "host": self.supervisor.status(), "items": [],
                              "privacy_watermark": self._privacy_watermark()}, principal=principal)

    def _privacy_watermark(self):
        return "ios-qualification-fixture"


class QualificationHandler(Handler):
    def _headers(self, code, content_type, length, **kwargs):
        path = self.path.split("?", 1)[0]
        if path in {"/", "/index.html", "/api/nana-space/v2/session", "/api/nana-space/v2/bootstrap",
                    "/api/nana-space/v2/host/confirmations", "/api/nana-space/v2/host/operations"}:
            print(f"{self.command} {path} {code}", flush=True)
        super()._headers(code, content_type, length, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--web", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18445)
    args = parser.parse_args()
    auth = AuthService(args.work / "auth.json", password="TEST_ONLY_NOT_SECRET_ios_qualification",
                       roles=(Role.READER, Role.CONVERSATION, Role.HOST_ADMIN))
    service = QualificationGateway(FixtureHost(), auth, args.work / "state")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.work / "tls.crt", args.work / "tls.key")
    with ApiServer(("127.0.0.1", args.port), service, public_origin=f"https://127.0.0.1:{args.port}",
                   web_root=args.web, tls_context=tls) as server:
        server.RequestHandlerClass = QualificationHandler
        server.serve_forever()


if __name__ == "__main__":
    main()
