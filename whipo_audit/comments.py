"""Comment threads: who is waiting on whom, where the comment sits, how old it is."""
from __future__ import annotations

import datetime as dt
import re

from .util import clean, figma_link, parse_iso


class Roster:
    def __init__(self, cfg):
        self.members = cfg.get("team", []) or []
        self.unknown_role = cfg.get_path("comments.unknown_author_role", "client")
        self.by_handle = {}
        for m in self.members:
            for h in m.get("figma_handles", []) or []:
                self.by_handle[h.strip().casefold()] = m

    def role(self, handle: str | None) -> tuple[str, bool]:
        m = self.by_handle.get((handle or "").strip().casefold())
        return (m["role"], True) if m else (self.unknown_role, False)

    def developers_for(self, page_key: str) -> list[dict]:
        return [m for m in self.members if m.get("role") == "developer" and page_key in (m.get("areas") or [])]


TEAM_ROLES = {"designer", "developer", "pm"}


def _locate(c: dict, ctx, structure_index: dict) -> dict:
    meta = c.get("client_meta") or {}
    nid = meta.get("node_id")
    if isinstance(nid, list):
        nid = nid[0] if nid else None
    if nid and nid in ctx.frames:
        r = ctx.ref(nid)
        return {"page": ctx.page_of[nid]["name"], "page_key": r["page"], "section": r["section"],
                "frame": r["name"], "node_id": nid, "audited": True}
    if nid and nid in structure_index:
        e = structure_index[nid]
        page_key = next((p["key"] for p in ctx.pages.values() if p["id"] == e["page_id"]), None)
        return {"page": e["page"], "page_key": page_key, "section": " › ".join(e["sections"]),
                "frame": e["name"] if e["type"] != "SECTION" else "", "node_id": nid, "audited": page_key is not None}
    x, y = meta.get("x"), meta.get("y")
    if x is not None and y is not None and structure_index:
        hits = {}
        for node_id, e in structure_index.items():
            if e["type"] not in ("FRAME", "SECTION"):
                continue
            bx, by, bw, bh = e["box"]
            if bx <= x <= bx + bw and by <= y <= by + bh:
                hits.setdefault(e["page_id"], []).append((bw * bh, node_id, e))
        if len(hits) == 1:
            _, node_id, e = sorted(next(iter(hits.values())))[0]
            page_key = next((p["key"] for p in ctx.pages.values() if p["id"] == e["page_id"]), None)
            return {"page": e["page"], "page_key": page_key, "section": " › ".join(e["sections"] + ([e["name"]] if e["type"] == "SECTION" else [])),
                    "frame": e["name"] if e["type"] == "FRAME" else "", "node_id": node_id, "approximate": True,
                    "audited": page_key is not None}
    return {"page": "", "page_key": None, "section": "", "frame": "", "node_id": nid, "audited": False}


def build_threads(raw: list[dict], cfg, ctx, structure_index: dict) -> dict:
    roster = Roster(cfg)
    done_words = [w.lower() for w in cfg.get_path("comments.done_words", [])]
    stale_days = cfg.get_path("comments.stale_after_days", 7)
    now = dt.datetime.now(dt.timezone.utc)
    roots = [c for c in raw if not c.get("parent_id")]
    replies: dict = {}
    for c in raw:
        if c.get("parent_id"):
            replies.setdefault(c["parent_id"], []).append(c)
    unknown = {}
    threads = []
    for root in roots:
        msgs = [root] + sorted(replies.get(root["id"], []), key=lambda c: c.get("created_at") or "")
        conv = []
        for m in msgs:
            handle = (m.get("user") or {}).get("handle") or "unknown"
            role, known = roster.role(handle)
            if not known:
                unknown[handle] = unknown.get(handle, 0) + 1
            conv.append({"id": m["id"], "author": handle, "role": role, "known": known,
                         "at": m.get("created_at"), "message": clean(m.get("message"))[:4000]})
        last = conv[-1]
        resolved = bool(root.get("resolved_at"))
        if resolved:
            status = "resolved"
        elif last["role"] in TEAM_ROLES:
            said_done = any(re.search(rf"(?i)(^|\W){re.escape(w)}(\W|$)", last["message"]) for w in done_words)
            status = "team-says-done" if said_done else "waiting-on-client"
        else:
            status = "waiting-on-team"
        last_at = parse_iso(last["at"])
        started = parse_iso(root.get("created_at"))
        idle_days = (now - last_at).days if last_at else None
        loc = _locate(root, ctx, structure_index)
        client_involved = any(m["role"] == "client" for m in conv)
        threads.append({
            "id": root["id"], "status": status, "resolved_at": root.get("resolved_at"),
            "started_by": conv[0]["author"], "started_role": conv[0]["role"], "client_involved": client_involved,
            "created_at": root.get("created_at"), "last_at": last["at"], "last_author": last["author"],
            "last_role": last["role"], "idle_days": idle_days,
            "age_days": (now - started).days if started else None,
            "stale": bool(status == "waiting-on-team" and idle_days is not None and idle_days >= stale_days),
            "messages": conv, "location": loc,
            "link": f"https://www.figma.com/file/{cfg.file_key}#{root['id']}",
            "node_link": figma_link(cfg.file_key, loc.get("node_id")) if loc.get("node_id") else None,
            "summary": None,
        })
    order = {"waiting-on-team": 0, "team-says-done": 1, "waiting-on-client": 2, "resolved": 3}
    threads.sort(key=lambda t: (order[t["status"]], -(t["idle_days"] or 0)))
    return {"threads": threads, "unknown_authors": unknown}
