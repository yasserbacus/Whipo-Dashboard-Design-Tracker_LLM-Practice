"""Polish checks: hard-coded tokens, unstyled text, contrast, touch targets, layer names, frame sizes.

Each check gives one finding per audited page; every distinct problem (a colour pair, a component
size, a hex value) is listed once with how often it occurs and an example screen.
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..util import clean, contrast_ratio
from . import Ctx, make_finding

_INACTIVE = re.compile(r"(?i)disabled|placeholder|inactive|unavailable|skeleton|loading")


def _example(ctx: Ctx, fid: str) -> dict:
    return {"example": ctx.frames[fid]["name"], "example_node": fid}


def run(ctx: Ctx) -> list[dict]:
    cfg = ctx.cfg
    out = []
    by_page = defaultdict(list)
    for fid, f in ctx.frames.items():
        by_page[ctx.page_of[fid]["key"]].append(fid)
    uses_text_styles = any(t.get("ts") for f in ctx.frames.values() for t in f["texts"])

    for pkey, fids in by_page.items():
        page = ctx.pages[pkey]
        pname = page["name"]
        frames = [ctx.frames[f] for f in fids]
        side, plats = page["side"], [page["platform"]]

        def finding(cat, sev, title, detail, key, items, ref_ids):
            out.append(make_finding(cat, sev, title, detail, key=key, side=side, platforms=plats,
                                    refs=[ctx.ref(x) for x in ref_ids[:10]], items=items))

        # hard-coded colours that exist as tokens/styles
        if cfg.get_path("compare.check_tokens", True) and ctx.token_hexes:
            agg = defaultdict(lambda: {"uses": 0, "frames": []})
            for f in frames:
                for hexv, n in f["unbound"].items():
                    if hexv in ctx.token_hexes:
                        agg[hexv]["uses"] += n
                        agg[hexv]["frames"].append(f["id"])
            total = sum(a["uses"] for a in agg.values())
            if total >= 5:
                items = [{"color": h, "token": ctx.token_hexes[h], "uses": a["uses"], "screens": len(a["frames"]),
                          **_example(ctx, a["frames"][0])}
                         for h, a in sorted(agg.items(), key=lambda kv: -kv[1]["uses"])][:40]
                finding("tokens", "low", f"{total} hard-coded colours that exist as tokens on {pname}",
                        "These fills use a raw hex value even though the same colour exists as a variable/style "
                        "elsewhere in the file. Bind them so developers get the token.",
                        ("tokens", pkey), items, [a["frames"][0] for a in agg.values()])

        # text without a text style, per section
        if uses_text_styles:
            per_sec = defaultdict(lambda: [0, 0, None])
            for f in frames:
                e = per_sec[" › ".join(f["sec_path"])]
                e[0] += f["unstyled"]
                e[1] += f["text_count"]
                if f["unstyled"] and (e[2] is None or f["unstyled"] > ctx.frames[e[2]]["unstyled"]):
                    e[2] = f["id"]
            rows = [{"section": sec, "unstyled": u, "texts": n, **_example(ctx, ex)}
                    for sec, (u, n, ex) in per_sec.items() if n >= 10 and u / n >= 0.5 and ex]
            if rows:
                rows.sort(key=lambda r: -r["unstyled"])
                tot = sum(r["unstyled"] for r in rows)
                finding("tokens", "low", f"{len(rows)} section{'s' * (len(rows) != 1)} on {pname} mostly use{'s' * (len(rows) == 1)} text without a text style",
                        f"{tot} text layers in these sections are not linked to a text style.",
                        ("unstyled", pkey), rows, [r["example_node"] for r in rows])

        # contrast – one row per colour pair
        if cfg.get_path("compare.check_contrast", True):
            pairs = {}
            for f in frames:
                for t in f["texts"]:
                    if t.get("chrome") or not t.get("c") or not t.get("bg") or (t.get("a") or 1) < 0.9:
                        continue
                    if any(_INACTIVE.search(f"{k}={v}") for k, v in (t.get("var") or {}).items()):
                        continue
                    r = contrast_ratio(t["c"], t["bg"])
                    large = (t.get("fs") or 0) >= 24 or ((t.get("fs") or 0) >= 18.66 and (t.get("fw") or 0) >= 700)
                    need = 3.0 if large else 4.5
                    if r >= need:
                        continue
                    k = (t["c"], t["bg"], need)
                    e = pairs.setdefault(k, {"text": t["c"], "background": t["bg"], "ratio": round(r, 2), "needs": need,
                                             "layers": 0, "screens": set(), "example text": clean(t["t"])[:60],
                                             "example": f["name"], "example_node": f["id"]})
                    e["layers"] += 1
                    e["screens"].add(f["id"])
            if pairs:
                items = sorted(pairs.values(), key=lambda e: (e["ratio"], -e["layers"]))
                n_layers = sum(e["layers"] for e in items)
                for e in items:
                    e["screens"] = len(e["screens"])
                finding("accessibility", "low",
                        f"{len(items)} colour pair{'s' * (len(items) != 1)} below WCAG AA contrast on {pname}",
                        f"{n_layers} text layers in total. Contrast is measured against the nearest filled container, "
                        "so overlapping layers can cause false alarms, and disabled/placeholder text is exempt in WCAG – "
                        "mark those as intended.",
                        ("contrast", pkey), items[:60], [e["example_node"] for e in items])

        # touch targets (app only) – one row per component and size
        if page["platform"] == "app" and cfg.get_path("compare.check_touch_targets", True):
            minpx = cfg.get_path("compare.min_touch_target_px", 44)
            small = {}
            for f in frames:
                for i in f["inst"]:
                    if i.get("chrome") or not ctx.interactive_fam.search(i.get("fam") or i.get("n") or ""):
                        continue
                    if 0 < i["h"] < minpx:
                        k = (i.get("fam") or i.get("n"), round(i["h"]))
                        e = small.setdefault(k, {"component": k[0], "height": f"{round(i['h'])}px", "instances": 0,
                                                 "screens": set(), **_example(ctx, f["id"])})
                        e["instances"] += 1
                        e["screens"].add(f["id"])
            if small:
                items = sorted(small.values(), key=lambda e: -e["instances"])
                for e in items:
                    e["screens"] = len(e["screens"])
                finding("accessibility", "low",
                        f"{len(items)} component{'s' * (len(items) != 1)} with tap targets under {minpx}px on {pname}",
                        f"Interactive components on mobile should be at least {minpx}px tall.",
                        ("touch", pkey), items[:60], [e["example_node"] for e in items])

        # default layer names, per section
        if cfg.get_path("compare.check_layer_names", True):
            per_sec = defaultdict(lambda: [0, None, []])
            for f in frames:
                if f["defname_count"]:
                    e = per_sec[" › ".join(f["sec_path"])]
                    e[0] += f["defname_count"]
                    if e[1] is None or f["defname_count"] > ctx.frames[e[1]]["defname_count"]:
                        e[1] = f["id"]
                    e[2] += f["defnames"]
            rows = [{"section": sec, "unnamed": n, "examples": ", ".join(sorted(set(names))[:4]), **_example(ctx, ex)}
                    for sec, (n, ex, names) in per_sec.items() if n >= 5]
            if rows:
                rows.sort(key=lambda r: -r["unnamed"])
                finding("hygiene", "info", f"{sum(r['unnamed'] for r in rows)} unnamed layers (“Frame 123”) on {pname}",
                        "Default layer names make handoff harder for developers.",
                        ("layers", pkey), rows, [r["example_node"] for r in rows])

        # frames sized for the other platform
        wrong = [f for f in frames if (page["platform"] == "app" and f["w"] > 600)
                 or (page["platform"] == "web" and f["w"] < 600)]
        if wrong:
            finding("hygiene", "info", f"{len(wrong)} frame{'s' * (len(wrong) != 1)} sized for the other platform on {pname}",
                    f"Frames on the {page['platform']} page with a {'desktop' if page['platform'] == 'app' else 'mobile'} width.",
                    ("platform-size", pkey),
                    [{"screen": f["name"], "screen_node": f["id"], "size": f"{f['w']}×{f['h']}",
                      "section": " › ".join(f["sec_path"])} for f in wrong[:60]], [f["id"] for f in wrong])

        # frames marked [Old] are skipped by every check – list them so nobody is surprised
        old = [x for x in ctx.old_frames if ctx.page_of[x]["key"] == pkey]
        if old:
            finding("hygiene", "info", f"{len(old)} frame{'s' * (len(old) != 1)} marked old on {pname} (not audited)",
                    "Frames whose name starts with [Old] are left out of pairing and checks. "
                    "Move them to the “Old and deleted” page when they are no longer needed.",
                    ("old-frames", pkey),
                    [{"screen": ctx.all_frames[x]["name"], "screen_node": x,
                      "section": " › ".join(ctx.all_frames[x]["sec_path"])} for x in old], old)
    return out
