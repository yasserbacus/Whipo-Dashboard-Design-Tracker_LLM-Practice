"""Assemble the dashboard report: findings + pairs + comments + changes + summary."""
from __future__ import annotations

import datetime as dt
from collections import Counter

from .checks import CATEGORY_LABELS, SEVERITY_ORDER
from .util import parse_iso

CLOSED = {"ignored", "fixed", "intended"}
CATEGORY_ORDER = {c: i for i, c in enumerate([
    "missing-section", "rule", "missing-frame", "copy", "component", "consistency", "style", "deprecated",
    "content", "flow-order", "placement", "tokens", "accessibility", "hygiene"])}


def build(run: dict, findings: list[dict], groups: list[dict], threads: dict, changes_log: list[dict],
          triage: dict, previous: dict | None, cfg, snapshot: dict) -> dict:
    prev_ids = {f["id"] for f in (previous or {}).get("findings", [])}
    prev_first_seen = {f["id"]: f.get("first_seen") for f in (previous or {}).get("findings", [])}
    cur_ids = set()
    for f in findings:
        cur_ids.add(f["id"])
        f["first_seen"] = prev_first_seen.get(f["id"]) or run["finished_at"]
        f["is_new"] = bool(previous) and f["id"] not in prev_ids
        tri = triage.get(f["id"])
        f["triage"] = tri
        f["open"] = not (tri and tri.get("status") in CLOSED)
    findings.sort(key=lambda f: (not f["open"], SEVERITY_ORDER.get(f["severity"], 9),
                                 CATEGORY_ORDER.get(f["category"], 99), f["title"]))
    resolved = [{"id": f["id"], "title": f["title"], "category": f["category"]}
                for f in (previous or {}).get("findings", []) if f["id"] not in cur_ids][:200]

    for c in changes_log:
        tri = triage.get(c["id"])
        c["ack"] = tri if tri and tri.get("status") in ("acknowledged", "done", "ignored") else None
    for t in threads["threads"]:
        t["triage"] = triage.get(t["id"])

    # the report carries a short copy of each change; data/changes.json keeps the full text lists
    show = cfg.get_path("report.change_text_lines", 10)
    changes_out = []
    for c in changes_log:
        d = dict(c.get("detail") or {})
        for k in ("text_added", "text_removed"):
            if d.get(k):
                full = list(dict.fromkeys(d[k]))          # older records may repeat a line per card
                d[k] = full[:show]
                if len(full) > show:
                    d[k + "_more"] = len(full) - show
        changes_out.append({**{k: v for k, v in c.items() if k != "version_notes"}, "detail": d})
    # named Figma versions ("Ready for dev" …) are the same for every change of one run: list them once
    notes = {}
    for c in changes_log:
        for n in c.get("version_notes") or []:
            notes[(n.get("at"), n.get("label"))] = n
    version_notes = sorted(notes.values(), key=lambda n: n.get("at") or "", reverse=True)[:60]
    open_f = [f for f in findings if f["open"]]
    unresolved = [t for t in threads["threads"] if t["status"] != "resolved"]
    # resolved threads are only shown for a while; older ones are counted, not shipped to the browser
    keep_days = cfg.get_path("report.resolved_comment_days", 30)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=keep_days)
    shown = [t for t in threads["threads"] if t["status"] != "resolved"
             or (parse_iso(t.get("resolved_at") or t.get("last_at")) or cutoff) >= cutoff]
    client_unresolved = [t for t in unresolved if t["client_involved"]]
    summary = {
        "findings_open": len(open_f),
        "findings_total": len(findings),
        "new_findings": sum(1 for f in open_f if f["is_new"]),
        "resolved_since_last": len(resolved),
        "by_severity": dict(Counter(f["severity"] for f in open_f)),
        "by_category": dict(Counter(f["category"] for f in open_f)),
        "by_side": dict(Counter(f["side"] or "file" for f in open_f)),
        "pairs_total": len(groups),
        "pairs_by_status": dict(Counter(g["status"] for g in groups)),
        "missing_counterparts": sum(1 for f in open_f if f["category"] in ("missing-section", "missing-frame")),
        "copy_issues": sum(1 for f in open_f if f["category"] in ("copy", "content")),
        "design_inconsistencies": sum(1 for f in open_f if f["category"] in ("consistency", "component", "style", "deprecated")),
        "rule_violations": sum(1 for f in open_f if f["category"] == "rule"),
        "comments_unresolved": len(unresolved),
        "client_comments_unresolved": len(client_unresolved),
        "comments_waiting_on_team": sum(1 for t in unresolved if t["status"] == "waiting-on-team"),
        "comments_team_says_done": sum(1 for t in unresolved if t["status"] == "team-says-done"),
        "comments_stale": sum(1 for t in unresolved if t["stale"]),
        "comments_resolved_hidden": len(threads["threads"]) - len(shown),
        "changes_pending_ack": sum(1 for c in changes_log if not c.get("ack") and c.get("tags")),
        "changes_total": len(changes_log),
    }
    pages = [{"key": p["key"], "name": p["name"], "side": p["side"], "platform": p["platform"],
              "sections": len(p["sections"]), "frames": len(p["frames"])} for p in snapshot["pages"].values()]
    return {
        "schema": 1, "run": run, "summary": summary, "pages": pages,
        "categories": CATEGORY_LABELS, "pairs": groups, "findings": findings, "resolved": resolved,
        "comments": shown, "unknown_authors": threads["unknown_authors"],
        "changes": changes_out, "version_notes": version_notes,
        "team": [{k: m.get(k) for k in ("name", "tag", "role", "areas")} for m in cfg.get("team", [])],
        "file": {"key": cfg.file_key, "name": snapshot.get("file_name"), "version": snapshot.get("version"),
                 "last_modified": snapshot.get("last_modified"), "snapshot_taken": snapshot.get("taken_at")},
    }


def empty(run: dict, cfg) -> dict:
    return {"schema": 1, "run": run, "summary": {}, "pages": [], "categories": CATEGORY_LABELS, "pairs": [],
            "findings": [], "resolved": [], "comments": [], "unknown_authors": {}, "changes": [],
            "team": [{k: m.get(k) for k in ("name", "tag", "role", "areas")} for m in cfg.get("team", [])],
            "file": {"key": cfg.file_key}}
