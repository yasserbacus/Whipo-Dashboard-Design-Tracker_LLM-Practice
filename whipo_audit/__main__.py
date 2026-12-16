"""WHIPO design audit – command line.

  python -m whipo_audit run [--offline] [--force]    one audit run (updates the dashboard data)
  python -m whipo_audit serve [--open] [--auto 30]   dashboard at http://127.0.0.1:8765
                    [--host 0.0.0.0]               listen beyond this computer (needs DASHBOARD_PASSWORD)
  python -m whipo_audit watch --every 30             run repeatedly in this terminal
  python -m whipo_audit baseline --days 14           record how the file looked N days ago
  python -m whipo_audit check                        verify config, token and Ollama
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

from . import config as config_mod
from . import pipeline


def _check(cfg) -> int:
    print(f"Config OK – file {cfg.file_key}, {len(cfg.pages)} audited pages, "
          f"{len(cfg['_rules'].get('terms', []))} term rules, {len(cfg['_rules'].get('pattern', []))} pattern rules.")
    if not cfg.token:
        print("FIGMA_TOKEN missing: create a .env file next to config.toml with the line FIGMA_TOKEN=<your token>.")
        return 1
    from .figma_client import FigmaClient, FigmaError
    try:
        client = FigmaClient(cfg.token, timeout=30)
        who = client._get("/me")
        print(f"Token OK – signed in as {who.get('handle')}")
        meta = client.file_meta(cfg.file_key).get("file") or {}
        print(f"File OK – \"{meta.get('name')}\", last edited {meta.get('last_touched_at')}")
    except FigmaError as e:
        print(f"Figma check failed: {e}")
        return 1
    if cfg.get_path("llm.enabled"):
        try:
            with urllib.request.urlopen(cfg.get_path("llm.base_url") + "/api/tags", timeout=5) as r:
                names = [m["name"] for m in json.loads(r.read()).get("models", [])]
            print(f"Ollama OK – models: {', '.join(names) or 'none pulled'}")
        except Exception as e:
            print(f"Ollama not reachable: {e}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="whipo_audit", description="Read-only Figma web/app design audit")
    ap.add_argument("--config", help="path to config.toml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run one audit")
    r.add_argument("--offline", action="store_true", help="no network: re-analyse the last saved snapshot")
    r.add_argument("--force", action="store_true", help="refetch even if the file has not changed")
    s = sub.add_parser("serve", help="start the local dashboard")
    s.add_argument("--host", help="address to listen on; anything but 127.0.0.1 needs DASHBOARD_PASSWORD in .env")
    s.add_argument("--port", type=int)
    s.add_argument("--open", action="store_true", help="open the browser")
    s.add_argument("--auto", type=int, help="run the audit every N minutes while serving")
    w = sub.add_parser("watch", help="run the audit every N minutes")
    w.add_argument("--every", type=int, default=30)
    b = sub.add_parser("baseline", help="snapshot the file as it was N days ago")
    b.add_argument("--days", type=int, default=14)
    sub.add_parser("check", help="verify config, token and Ollama")
    a = ap.parse_args(argv)
    cfg = config_mod.load(a.config)

    if a.cmd == "run":
        rep = pipeline.run(cfg, offline=a.offline, force=a.force)
        for w_ in rep["run"].get("warnings", []):
            print("WARNING:", w_)
        return 0 if rep.get("summary") else 1
    if a.cmd == "serve":
        from .server import serve
        serve(cfg, host=a.host, port=a.port, open_browser=a.open, auto_minutes=a.auto)
        return 0
    if a.cmd == "watch":
        while True:
            try:
                pipeline.run(cfg)
            except Exception as e:
                print("Run failed:", e)
            print(f"Next run in {a.every} min (Ctrl+C to stop)")
            time.sleep(a.every * 60)
    if a.cmd == "baseline":
        print("Saved", pipeline.baseline(cfg, a.days))
        return 0
    if a.cmd == "check":
        return _check(cfg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
