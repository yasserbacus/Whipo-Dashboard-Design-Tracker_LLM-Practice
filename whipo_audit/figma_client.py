"""Read-only Figma REST client (GET requests only).

Endpoints used (all GET):
  /v1/files/:key/meta         – cheap "has the file changed?" check
  /v1/files/:key?depth=N      – page/section/frame structure (for comment mapping, drafts)
  /v1/files/:key/nodes?ids=   – full subtree of the audited pages
  /v1/files/:key/comments     – comment threads
  /v1/files/:key/versions     – version history (who saved what, when)

Token scopes needed: file_content:read, file_comments:read, file_versions:read
(and file_metadata:read for /meta – optional, we fall back to /versions).
"""
from __future__ import annotations

import gzip
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.figma.com/v1"


class FigmaError(Exception):
    def __init__(self, status: int, message: str, path: str = ""):
        super().__init__(f"Figma API {status} on {path}: {message}")
        self.status = status
        self.path = path
        self.message = message


class RateLimited(FigmaError):
    def __init__(self, retry_after: int, path: str, detail: str = ""):
        super().__init__(429, f"rate limited, retry after {retry_after}s {detail}".strip(), path)
        self.retry_after = retry_after


class FigmaClient:
    def __init__(self, token: str, timeout: int = 300, max_wait: int = 120, retries: int = 3, log=print):
        if not token:
            raise FigmaError(401, "No FIGMA_TOKEN set. Add it to the .env file (see README).")
        self._token = token
        self.timeout = timeout
        self.max_wait = max_wait
        self.retries = retries
        self.log = log
        self.calls = 0

    # -- transport ---------------------------------------------------------
    def _get_url(self, url: str) -> dict:
        # Figma's pagination links can contain raw spaces (e.g. "after=2026-11-23 22:46:21 UTC").
        url = urllib.parse.quote(url, safe=":/?&=%+,;@#")
        path = urllib.parse.urlparse(url).path
        req = urllib.request.Request(url, method="GET", headers={
            "X-Figma-Token": self._token,
            "Accept-Encoding": "gzip",
            "User-Agent": "whipo-design-audit/1.0 (read-only)",
        })
        attempt = 0
        while True:
            attempt += 1
            try:
                self.calls += 1
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                    return json.loads(raw)
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "replace")[:500]
                except Exception:
                    pass
                if e.code == 429:
                    wait = int(e.headers.get("Retry-After", "60") or 60)
                    detail = " ".join(f"{h}={e.headers.get(h)}" for h in
                                      ("X-Figma-Rate-Limit-Type", "X-Figma-Plan-Tier") if e.headers.get(h))
                    if wait > self.max_wait or attempt > self.retries:
                        raise RateLimited(wait, path, detail) from None
                    self.log(f"  rate limited on {path}; waiting {wait}s")
                    time.sleep(wait)
                    continue
                if e.code >= 500 and attempt <= self.retries:
                    self.log(f"  Figma {e.code} on {path}; retrying")
                    time.sleep(5 * attempt)
                    continue
                msg = body
                try:
                    msg = json.loads(body).get("err") or json.loads(body).get("message") or body
                except Exception:
                    pass
                raise FigmaError(e.code, str(msg), path) from None
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
                if attempt <= self.retries:
                    self.log(f"  network problem on {path} ({e}); retrying")
                    time.sleep(5 * attempt)
                    continue
                raise FigmaError(0, f"network error: {e}", path) from None

    def _get(self, path: str, params: dict | None = None) -> dict:
        q = ("?" + urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})) if params else ""
        return self._get_url(BASE + path + q)

    # -- endpoints -----------------------------------------------------------
    def file_meta(self, key: str) -> dict:
        return self._get(f"/files/{key}/meta")

    def file_tree(self, key: str, depth: int) -> dict:
        return self._get(f"/files/{key}", {"depth": depth})

    def nodes(self, key: str, ids: list[str], version: str | None = None) -> dict:
        return self._get(f"/files/{key}/nodes", {"ids": ",".join(ids), "version": version})

    def comments(self, key: str) -> list[dict]:
        return self._get(f"/files/{key}/comments").get("comments", [])

    def versions(self, key: str, pages: int = 2) -> list[dict]:
        out: list[dict] = []
        data = self._get(f"/files/{key}/versions", {"page_size": 50})
        for _ in range(max(1, pages)):
            out.extend(data.get("versions", []))
            nxt = (data.get("pagination") or {}).get("next_page")
            if not nxt or len(out) >= pages * 50:
                break
            try:
                data = self._get_url(nxt)
            except FigmaError as e:
                self.log(f"  version history: stopped after {len(out)} entries ({e})")
                break
        return out
