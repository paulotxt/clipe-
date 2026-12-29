"""Google de mentira: login, canal e envio em partes, neste computador. Nada sai daqui."""

import base64
import hashlib
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from app.publishing.google import SCOPES, Google

CLIENT = {"installed": {"client_id": "cliente-de-teste", "client_secret": "segredo-de-teste"}}


class FakeGoogle:
    def __init__(self):
        self.channel = {"id": "UC1", "title": "Canal de teste", "handle": "@teste"}
        self.scope = " ".join(SCOPES)
        self.valid = {"refresh-1"}
        self.access = "acesso-1"
        self.codes = {}
        self.sessions = {}
        self.videos = {}
        self.upload_status = "processed"
        self.revoked = []
        self.faults = []  # (etapa, o que fazer), na ordem em que devem acontecer
        self.hooks = {}  # etapa -> função chamada antes de responder
        self.seen = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):
                fake.answer(self, "GET")

            def do_POST(self):
                fake.answer(self, "POST")

            def do_PUT(self):
                fake.answer(self, "PUT")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.urls = Google(*(f"{self.url}/{x}" for x in ("auth", "token", "revoke", "api", "up")))

    def answer(self, http, method):
        parts = urlsplit(http.path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        body = http.rfile.read(int(http.headers.get("Content-Length") or 0))
        step = parts.path.strip("/")
        if step.startswith("session/"):
            asking = http.headers["Content-Range"].startswith("bytes */")
            step = "ask" if asking else "part"
        self.seen.append(step)
        if step in self.hooks:
            self.hooks[step]()
        fault = None
        if self.faults and self.faults[0][0] == step:
            fault = self.faults.pop(0)[1]
        if fault == "drop":  # Cai antes de o pedido valer.
            return self.drop(http)
        if isinstance(fault, int):
            return self.send(http, fault, {"error": {"errors": [{"reason": "falha"}]}})
        if isinstance(fault, str) and fault not in ("lost", "piece"):
            return self.send(http, 403, {"error": {"errors": [{"reason": fault}]}})
        if fault == "piece":  # Chega só um pedaço e a conexão cai.
            self._session(http)["data"] += body[:20_000]
            return self.drop(http)
        status, data, headers = getattr(self, f"on_{step.replace('/', '_')}")(http, query, body)
        if fault == "lost":  # Valeu, mas a resposta se perdeu.
            return self.drop(http)
        self.send(http, status, data, headers)

    def drop(self, http):
        http.close_connection = True
        http.connection.close()

    def send(self, http, status, data=None, headers=None):
        raw = json.dumps(data).encode() if data is not None else b""
        http.send_response(status)
        for key, value in (headers or {}).items():
            http.send_header(key, value)
        http.send_header("Content-Length", str(len(raw)))
        http.end_headers()
        http.wfile.write(raw)

    def allowed(self, http):
        return http.headers.get("Authorization") == f"Bearer {self.access}"

    def on_auth(self, _http, query, _body):
        self.codes["codigo"] = query
        back = urlencode({"code": "codigo", "state": query["state"]})
        return 302, None, {"Location": f"{query['redirect_uri']}?{back}"}

    def on_token(self, _http, _query, body):
        sent = {k: v[0] for k, v in parse_qs(body.decode()).items()}
        if sent["client_secret"] != CLIENT["installed"]["client_secret"]:
            return 401, {"error": "invalid_client"}, None
        if sent["grant_type"] == "refresh_token":
            if sent["refresh_token"] not in self.valid:
                return 400, {"error": "invalid_grant"}, None
            return 200, {"access_token": self.access, "expires_in": 3600}, None
        asked = self.codes.pop(sent["code"], None)
        digest = hashlib.sha256(sent["code_verifier"].encode()).digest()
        proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if not asked or asked["code_challenge"] != proof:
            return 400, {"error": "invalid_grant"}, None
        return 200, {"access_token": self.access, "expires_in": 3600, "scope": self.scope,
                     "refresh_token": "refresh-1"}, None  # fmt: skip

    def on_revoke(self, _http, _query, body):
        self.revoked.append(parse_qs(body.decode())["token"][0])
        return 200, {}, None

    def on_api_channels(self, http, query, _body):
        if not self.allowed(http):
            return 401, {"error": {"errors": [{"reason": "authError"}]}}, None
        if not self.channel:
            return 200, {}, None
        return 200, {"items": [{
            "id": self.channel["id"],
            "snippet": {"title": self.channel["title"], "customUrl": self.channel["handle"]},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}},
        }]}, None  # fmt: skip

    def on_api_videos(self, http, query, _body):
        if not self.allowed(http):
            return 401, {"error": {"errors": [{"reason": "authError"}]}}, None
        video = self.videos.get(query["id"])
        items = [{"id": query["id"], "status": video["status"]
                  | {"uploadStatus": self.upload_status}}] if video else []  # fmt: skip
        return 200, {"items": items}, None

    def on_api_playlistItems(self, _http, _query, _body):  # noqa: N802
        return 200, {"items": [
            {"snippet": {"title": v["snippet"]["title"], "publishedAt": v["at"],
                         "resourceId": {"videoId": key}}} for key, v in self.videos.items()
        ]}, None  # fmt: skip

    def on_up(self, http, _query, body):
        if not self.allowed(http):
            return 401, {"error": {"errors": [{"reason": "authError"}]}}, None
        key = str(len(self.sessions) + 1)
        self.sessions[key] = {"resource": json.loads(body), "data": b"", "video": None,
                              "size": int(http.headers["X-Upload-Content-Length"])}  # fmt: skip
        return 200, None, {"Location": f"{self.url}/session/{key}"}

    def _session(self, http):
        return self.sessions.get(http.path.rsplit("/", 1)[1])

    def on_ask(self, http, _query, _body):
        session = self._session(http)
        if session is None:
            return 404, None, None
        if session["video"]:
            return 201, self.resource(session["video"]), None
        return self.incomplete(session)

    def incomplete(self, session):
        got = len(session["data"])
        return 308, None, {"Range": f"bytes=0-{got - 1}"} if got else {}

    def on_part(self, http, _query, body):
        session = self._session(http)
        if session is None:
            return 404, None, None
        first = int(http.headers["Content-Range"].split()[1].split("-")[0])
        assert first == len(session["data"])
        session["data"] += body
        if len(session["data"]) < session["size"]:
            return self.incomplete(session)
        key = f"video-{len(self.videos) + 1}"
        self.videos[key] = session["resource"] | {
            "data": session["data"], "at": datetime.now(UTC).isoformat()}  # fmt: skip
        session["video"] = key
        return 201, self.resource(key), None

    def resource(self, key):
        return {"id": key, "status": self.videos[key]["status"] | {"uploadStatus": "uploaded"}}
