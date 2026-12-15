"""Local persistence: snapshots (gzip JSON), reports, run state, triage notes."""
from __future__ import annotations

import gzip
import json
import os
import pathlib
import tempfile
import threading

_lock = threading.RLock()


class Store:
    def __init__(self, data_dir: pathlib.Path):
        self.root = pathlib.Path(data_dir)
        for sub in ("snapshots", "reports", "cache"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    # -- generic -------------------------------------------------------------
    def _write(self, path: pathlib.Path, data, gz: bool = False, compact: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tight = gz or compact
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":") if tight else None,
                         indent=None if tight else 1, default=str).encode("utf-8")
        if gz:
            raw = gzip.compress(raw, compresslevel=6)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)

    def _read(self, path: pathlib.Path, default=None):
        if not path.exists():
            return default
        raw = path.read_bytes()
        if path.suffix == ".gz":
            raw = gzip.decompress(raw)
        return json.loads(raw)

    def read_json(self, name: str, default=None):
        with _lock:
            return self._read(self.root / name, default)

    def write_json(self, name: str, data) -> None:
        with _lock:
            self._write(self.root / name, data)

    # -- snapshots -------------------------------------------------------------
    def save_snapshot(self, snap: dict, keep: int) -> str:
        name = f"{snap['taken_at'].replace(':', '').replace('-', '')[:15]}_v{snap.get('version') or 'x'}.json.gz"
        with _lock:
            self._write(self.root / "snapshots" / name, snap, gz=True)
            snaps = sorted((self.root / "snapshots").glob("*.json.gz"))
            for old in snaps[:-keep] if keep > 0 else []:
                old.unlink(missing_ok=True)
        return name

    def list_snapshots(self) -> list[str]:
        return [p.name for p in sorted((self.root / "snapshots").glob("*.json.gz"))]

    def load_snapshot(self, name: str) -> dict | None:
        with _lock:
            return self._read(self.root / "snapshots" / name)

    # -- reports ---------------------------------------------------------------
    def save_report(self, report: dict, keep: int) -> None:
        rid = report["run"]["id"]
        with _lock:
            # the archive copy is only read for history, so it is stored compressed (~8x smaller)
            self._write(self.root / "reports" / f"{rid}.json.gz", report, gz=True)
            self._write(self.root / "reports" / "latest.json", report, compact=True)
            idx = self._read(self.root / "reports" / "index.json", []) or []
            idx = [r for r in idx if r.get("id") != rid]
            idx.append({"id": rid, **{k: report["run"].get(k) for k in ("finished_at", "mode", "version", "fetched")},
                        "summary": report.get("summary", {})})
            idx = idx[-keep:] if keep > 0 else idx
            self._write(self.root / "reports" / "index.json", idx)
            keep_ids = {r["id"] for r in idx}
            for p in (self.root / "reports").glob("*.json*"):
                stem = p.name.split(".")[0]
                if stem not in keep_ids and stem not in ("latest", "index"):
                    p.unlink(missing_ok=True)

    def latest_report(self) -> dict | None:
        return self.read_json("reports/latest.json")

    def report_index(self) -> list:
        return self.read_json("reports/index.json", []) or []

    # -- state / triage --------------------------------------------------------
    def state(self) -> dict:
        return self.read_json("state.json", {}) or {}

    def save_state(self, st: dict) -> None:
        self.write_json("state.json", st)

    def triage(self) -> dict:
        return self.read_json("triage.json", {}) or {}

    def set_triage_many(self, ids: list[str], status: str, note: str = "", by: str = "") -> dict:
        from .util import now_iso
        with _lock:
            tri = self.triage()
            at = now_iso()
            for item_id in ids:
                if status == "open" and not note:
                    tri.pop(item_id, None)
                else:
                    tri[item_id] = {"status": status, "note": note, "by": by, "at": at}
            self.write_json("triage.json", tri)
            return tri
