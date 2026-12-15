"""Design changes between two snapshots, attributed to version authors, with developer tags."""
from __future__ import annotations

from .comments import Roster
from .util import clean, figma_link, now_iso, parse_iso, stable_id


def _all_frames(snap: dict) -> dict:
    out = {}
    for p in snap["pages"].values():
        for fid, f in p["frames"].items():
            out[fid] = (p, f)
    return out


def _frame_detail(old: dict, new: dict) -> dict:
    d = {}
    if old["name"] != new["name"]:
        d["renamed"] = [old["name"], new["name"]]
    if (old["w"], old["h"]) != (new["w"], new["h"]):
        d["resized"] = [f"{old['w']}×{old['h']}", f"{new['w']}×{new['h']}"]
    ot = [clean(t["t"]) for t in old["texts"]]
    nt = [clean(t["t"]) for t in new["texts"]]
    so, sn = set(ot), set(nt)
    added = list(dict.fromkeys(t for t in nt if t not in so))       # unique, in screen order
    removed = list(dict.fromkeys(t for t in ot if t not in sn))
    if added:
        d["text_added"] = added[:25]
    if removed:
        d["text_removed"] = removed[:25]
    of = {i["fam"] for i in old["inst"]}
    nf = {i["fam"] for i in new["inst"]}
    if nf - of:
        d["components_added"] = sorted(nf - of)[:20]
    if of - nf:
        d["components_removed"] = sorted(of - nf)[:20]
    ov = {(i["fam"], tuple(sorted(i["var"].items()))) for i in old["inst"]}
    nv = {(i["fam"], tuple(sorted(i["var"].items()))) for i in new["inst"]}
    var_changed = sorted({f for f, _ in nv - ov} & {f for f, _ in ov - nv})
    if var_changed:
        d["variants_changed"] = var_changed[:20]
    if not d:
        d["other"] = "layout, colour or styling changed"
    return d


def _summary(kind: str, d: dict) -> str:
    if kind == "added":
        return "New screen"
    if kind == "removed":
        return "Screen removed"
    parts = []
    if "renamed" in d:
        parts.append("renamed")
    if "text_added" in d or "text_removed" in d:
        parts.append(f"copy changed (+{len(d.get('text_added', []))}/−{len(d.get('text_removed', []))})")
    if "components_added" in d or "components_removed" in d:
        parts.append("components changed")
    if "variants_changed" in d:
        parts.append("variants changed")
    if "resized" in d:
        parts.append("resized")
    return ", ".join(parts) or d.get("other", "changed")


def diff(prev: dict, cur: dict, versions: list[dict], cfg) -> list[dict]:
    roster = Roster(cfg)
    pf, cf = _all_frames(prev), _all_frames(cur)
    lo = parse_iso(prev.get("last_modified") or prev.get("taken_at"))
    hi = parse_iso(cur.get("last_modified") or cur.get("taken_at"))
    window = []
    for v in versions or []:
        t = parse_iso(v.get("created_at"))
        if t and (not lo or t > lo) and (not hi or t <= hi):
            window.append(v)
    authors = sorted({(v.get("user") or {}).get("handle", "unknown") for v in window})
    roles = {a: roster.role(a)[0] for a in authors}
    designer_made = (not authors) or any(r == "designer" for r in roles.values())
    notes = [{"label": v.get("label"), "description": v.get("description"),
              "by": (v.get("user") or {}).get("handle"), "at": v.get("created_at")}
             for v in window if v.get("label") or v.get("description")]

    out = []
    stamp = cur.get("taken_at") or now_iso()

    def entry(kind, page, frame, detail):
        devs = roster.developers_for(page["key"]) if designer_made else []
        return {
            "id": stable_id("change", frame["id"], kind, prev.get("version"), cur.get("version")),
            "kind": kind, "summary": _summary(kind, detail), "detail": detail,
            "frame": {"id": frame["id"], "name": frame["name"], "section": " › ".join(frame["sec_path"]),
                      "link": figma_link(cfg.file_key, frame["id"]) if kind != "removed" else None},
            "page": page["key"], "platform": page["platform"], "side": page["side"],
            "detected_at": stamp, "from_version": prev.get("version"), "to_version": cur.get("version"),
            "window": [prev.get("last_modified") or prev.get("taken_at"), cur.get("last_modified") or cur.get("taken_at")],
            "by": authors, "by_roles": roles, "designer_change": designer_made,
            "tags": [{"name": d.get("name"), "tag": d.get("tag") or d.get("name")} for d in devs],
            "version_notes": notes[:5],
        }

    for fid, (page, f) in cf.items():
        if fid not in pf:
            out.append(entry("added", page, f, {}))
        elif pf[fid][1]["hash"] != f["hash"]:
            out.append(entry("modified", page, f, _frame_detail(pf[fid][1], f)))
    for fid, (page, f) in pf.items():
        if fid not in cf:
            out.append(entry("removed", page, f, {}))
    return out


def update_history(history: dict, cur: dict, changes: list[dict], first_run: bool) -> dict:
    changed = {c["frame"]["id"]: c for c in changes if c["kind"] in ("added", "modified")}
    when = cur.get("last_modified") or cur.get("taken_at")
    seen = set()
    for p in cur["pages"].values():
        for fid, f in p["frames"].items():
            seen.add(fid)
            h = history.get(fid)
            if h is None:
                history[fid] = {"first_seen": cur.get("taken_at"), "hash": f["hash"],
                                "last_changed": None if first_run else when,
                                "last_changed_by": [] if first_run else (changed.get(fid) or {}).get("by", [])}
            elif h.get("hash") != f["hash"]:
                h.update({"hash": f["hash"], "last_changed": when,
                          "last_changed_by": (changed.get(fid) or {}).get("by", [])})
    for fid in list(history):
        if fid not in seen:
            history.pop(fid)
    return history
