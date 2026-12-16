"""Dashboard server: login, health check, host check and public-listening guard. Run:  python -m unittest discover -s tests"""
from __future__ import annotations

import base64
import http.client
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whipo_audit import config as config_mod  # noqa: E402
from whipo_audit import server  # noqa: E402
from whipo_audit.store import Store  # noqa: E402

PASSWORD = "correct horse battery staple"


def _basic(password: str, user: str = "team") -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


class DashboardServer(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="whipo-server-test-"))
        self.cfg = config_mod.load(ROOT / "config.example.toml")
        self.cfg["storage"] = {"data_dir": str(self.tmp)}
        self.cfg["server"] = {"allowed_hosts": ["Audit.Example.com"]}
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        os.environ.pop("DASHBOARD_PASSWORD", None)
        self.httpd = None

    def tearDown(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _start(self, password: str | None = None):
        if password is not None:
            os.environ["DASHBOARD_PASSWORD"] = password
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        self.port = self.httpd.server_port
        self.httpd.RequestHandlerClass = server.make_handler(self.cfg, server.Runner(self.cfg),
                                                             Store(self.cfg.data_dir), self.port)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def _request(self, method="GET", path="/", host=None, auth=None, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": host or f"localhost:{self.port}", **(headers or {})}
        if auth:
            h["Authorization"] = auth
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        conn.request(method, path, body=data, headers=h)
        res = conn.getresponse()
        out = (res.status, dict(res.getheaders()), res.read())
        conn.close()
        return out

    def test_right_password_opens_the_dashboard(self):
        self._start(PASSWORD)
        status, _, body = self._request(auth=_basic(PASSWORD))
        self.assertEqual(status, 200)
        self.assertIn(b"WHIPO design audit", body)
        self.assertEqual(self._request(path="/api/report", auth=_basic(PASSWORD))[0], 200)

    def test_without_password_set_the_local_dashboard_needs_no_login(self):
        self._start()
        self.assertEqual(self._request()[0], 200)

    def test_missing_or_wrong_password_asks_for_login(self):
        self._start(PASSWORD)
        status, headers, _ = self._request()
        self.assertEqual(status, 401)
        self.assertIn("Basic", headers.get("WWW-Authenticate", ""))
        for auth in (_basic("wrong"), _basic(""), "Basic !!not-base64!!", "Bearer " + PASSWORD, _basic(PASSWORD + " ")):
            with self.subTest(auth=auth):
                self.assertEqual(self._request(path="/api/report", auth=auth)[0], 401)

    def test_health_check_needs_no_login_and_shows_no_data(self):
        self._start(PASSWORD)
        status, _, body = self._request(path="/healthz")
        self.assertEqual((status, body), (200, b"ok"))

    def test_unknown_host_is_refused_even_with_the_password(self):
        self._start(PASSWORD)
        self.assertEqual(self._request(host="evil.example.net", auth=_basic(PASSWORD))[0], 403)
        self.assertEqual(self._request(host="audit.example.com", auth=_basic(PASSWORD))[0], 200)

    def test_post_needs_login_and_the_dashboard_header(self):
        self._start(PASSWORD)
        triage = {"id": "f1", "status": "reviewed"}
        dash = {"X-Whipo-Dashboard": "1", "Content-Type": "application/json"}
        self.assertEqual(self._request("POST", "/api/triage", body=triage, headers=dash)[0], 401)
        self.assertEqual(self._request("POST", "/api/triage", auth=_basic(PASSWORD), body=triage)[0], 403)
        self.assertEqual(self._request("POST", "/api/triage", auth=_basic(PASSWORD), body=triage, headers=dash)[0], 200)

    def test_bad_post_bodies_get_a_clear_400(self):
        self._start(PASSWORD)
        dash = {"X-Whipo-Dashboard": "1"}
        for raw in (b"[1, 2]", b"not json", b"\xff\xfe", b'"text"', b"null"):
            with self.subTest(raw=raw):
                status, _, body = self._request("POST", "/api/triage", auth=_basic(PASSWORD), body=raw, headers=dash)
                self.assertEqual((status, json.loads(body)), (400, {"error": "bad json"}))

    def test_repeated_wrong_passwords_lock_out_only_that_client(self):
        self._start(PASSWORD)
        attacker = {"X-Forwarded-For": "203.0.113.7"}
        for _ in range(server.MAX_FAILED_LOGINS):
            self.assertEqual(self._request(auth=_basic("guess"), headers=attacker)[0], 401)
        self.assertEqual(self._request(auth=_basic(PASSWORD), headers=attacker)[0], 429)
        self.assertEqual(self._request(auth=_basic(PASSWORD), headers={"X-Forwarded-For": "198.51.100.2"})[0], 200)

    def test_listening_publicly_without_a_password_is_refused(self):
        with self.assertRaises(SystemExit) as ctx:
            server.serve(self.cfg, host="0.0.0.0", port=0)
        self.assertIn("DASHBOARD_PASSWORD", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
