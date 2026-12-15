"""Local dashboard server (127.0.0.1 only) + small JSON API.

GET  /                 dashboard
GET  /api/report       latest report
GET  /api/status       is a run in progress, last error, recent log lines
GET  /api/runs         run history (for the trend line)
GET  /api/prompt?id=   fix prompt for one finding or comment thread (built on request)
POST /api/run          start an audit run   {"offline": false, "force": false}
POST /api/triage       mark an item         {"id": "...", "status": "reviewed|ignored|fixed|intended|acknowledged|done|open", "note": ""}
                       or several at once   {"ids": ["...", "..."], "status": "acknowledged"}
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import mimetypes
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import pipeline, prompts
from .config import ROOT
from .store import Store

DASH = ROOT / "dashboard"
TRIAGE_STATUSES = {"open", "reviewed", "ignored", "fixed", "intended", "acknowledged", "done"}


class Runner:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.running = False
        self.last_error = None
        self.log = collections.deque(maxlen=300)
        self.next_run_at = None
        self.started_at = None

    def _log(self, msg: str) -> None:
        line = f"{dt.datetime.now():%H:%M:%S} {msg}"
        print(line, flush=True)
        self.log.append(line)

    def start(self, offline=False, force=False) -> bool:
        with self.lock:
            if self.running:
                return False
            self.running = True
            self.started_at = dt.datetime.now().isoformat(timespec="seconds")
        threading.Thread(target=self._go, args=(offline, force), daemon=True).start()
        return True

    def _go(self, offline, force):
        try:
            self.last_error = None
            pipeline.run(self.cfg, offline=offline, force=force, log=self._log)
        except Exception as e:
            self.last_error = str(e)
            self._log("ERROR " + traceback.format_exc())
        finally:
            self.running = False

    def schedule(self, minutes: int) -> None:
        if minutes <= 0:
            return

        def loop():
            while True:
                self.next_run_at = (dt.datetime.now() + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")
                threading.Event().wait(minutes * 60)
                self.start()
        threading.Thread(target=loop, daemon=True).start()


def make_handler(cfg, runner: Runner, store: Store, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        server_version = "WhipoAudit/1.0"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, data):
            self._send(code, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            path = self.path.split("?", 1)[0]
            if path == "/api/prompt":
                qs = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                item = (qs.get("id") or [""])[0][:64]
                rep = store.latest_report() or {}
                text = prompts.build(cfg, rep, item) if item else None
                if not text:
                    return self._json(404, {"error": "no finding or thread with that id in the latest report"})
                return self._json(200, {"id": item, "prompt": text})
            if path == "/api/report":
                return self._json(200, store.latest_report() or {"schema": 1, "empty": True})
            if path == "/api/status":
                latest = store.report_index()[-1:] or [{}]
                return self._json(200, {"running": runner.running, "started_at": runner.started_at,
                                        "last_error": runner.last_error, "log": list(runner.log)[-40:],
                                        "latest_run": latest[0].get("id"), "next_run_at": runner.next_run_at,
                                        "has_token": bool(cfg.token)})
            if path == "/api/runs":
                return self._json(200, store.report_index())
            if path == "/":
                path = "/index.html"
            f = (DASH / path.lstrip("/")).resolve()
            if DASH.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, f.read_bytes(), ctype)

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Whipo-Dashboard") != "1":
                return self._send(403, b"forbidden", "text/plain")
            try:
                n = int(self.headers.get("Content-Length", "0") or 0)
                body = json.loads(self.rfile.read(min(n, 100_000)) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json(400, {"error": "bad json"})
            path = self.path.split("?", 1)[0]
            if path == "/api/run":
                ok = runner.start(offline=bool(body.get("offline")), force=bool(body.get("force")))
                return self._json(202 if ok else 409, {"started": ok, "running": runner.running})
            if path == "/api/triage":
                raw_ids = body.get("ids") if isinstance(body.get("ids"), list) else [body.get("id", "")]
                ids = [str(i)[:64] for i in raw_ids[:2000] if i]
                status = str(body.get("status", ""))
                if not ids or status not in TRIAGE_STATUSES:
                    return self._json(400, {"error": "id (or ids) and a valid status are required"})
                store.set_triage_many(ids, status, str(body.get("note", ""))[:1000], str(body.get("by", ""))[:80])
                return self._json(200, {"ok": True, "count": len(ids)})
            return self._json(404, {"error": "not found"})

    return H


def serve(cfg, port: int | None = None, open_browser: bool = False, auto_minutes: int | None = None):
    host = cfg.get_path("server.host", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"Refusing to bind to {host}: the dashboard is local-only. Using 127.0.0.1.")
        host = "127.0.0.1"
    port = port or cfg.get_path("server.port", 8765)
    store = Store(cfg.data_dir)
    runner = Runner(cfg)
    minutes = cfg.get_path("server.auto_run_minutes", 0) if auto_minutes is None else auto_minutes
    runner.schedule(minutes)
    httpd = ThreadingHTTPServer((host, port), make_handler(cfg, runner, store, port))
    url = f"http://127.0.0.1:{port}/"
    print(f"WHIPO design audit dashboard: {url}  (Ctrl+C to stop)")
    if minutes:
        print(f"Auto-run every {minutes} min.")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
