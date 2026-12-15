"""Cross-section consistency: the same element built differently in different places.

This is what catches "one section adopted the new design choice, the others did not":
a label like "Confirmed" that is a `status-chip / Success` in 12 screens and a plain
green text (or an old badge) in 2 others.
"""
from __future__ import annotations

from collections import defaultdict

from ..util import clean, norm_text
from . import Ctx, make_finding


def _treatment(ctx: Ctx, t: dict) -> tuple:
    """How a label is built: component family + design variant props (state props such as
    Selected / Disabled / Hover are ignored – they are expected to change)."""
    var = tuple(sorted((k, v) for k, v in (t.get("var") or {}).items() if not ctx.is_state_prop(k)))
    return (t.get("fam") or ""), var


def _describe(tr: tuple) -> str:
    fam, var = tr
    v = ", ".join(f"{k}={x}" for k, x in var)
    return f"{fam or 'plain text'}{' (' + v + ')' if v else ''}"


def _saturated(hexv: str | None) -> bool:
    if not hexv or len(hexv) != 7:
        return False
    r, g, b = (int(hexv[i:i + 2], 16) for i in (1, 3, 5))
    return max(r, g, b) - min(r, g, b) >= 60


def run(ctx: Ctx) -> list[dict]:
    findings = []
    occ: dict = defaultdict(lambda: defaultdict(list))
    for fid, f in ctx.frames.items():
        plat = ctx.page_of[fid]["platform"]
        for t in f["texts"]:
            if t.get("chrome"):
                continue
            txt = clean(t["t"])
            if not txt or len(txt) > 40 or len(txt.split()) > 4 or ctx.is_data_text(txt):
                continue
            occ[(plat, norm_text(txt))][_treatment(ctx, t)].append((fid, txt, t))

    for (plat, label), treats in occ.items():
        total = sum(len(v) for v in treats.values())
        if len(treats) < 2 or total < 4:
            continue
        dom, dom_list = max(treats.items(), key=lambda kv: len(kv[1]))
        dom_fam = dom[0]
        if not dom_fam or not ctx.consistency_fam.search(dom_fam) or len(dom_list) / total < 0.6:
            continue
        dom_base = ctx.comp_base(dom_fam)[0]
        is_status = bool(ctx.status_fam.search(dom_fam))
        outliers = []
        for tr, lst in treats.items():
            if tr == dom or len(lst) / total > 0.34:
                continue
            fam = tr[0]
            if fam == dom_fam:
                why = "different variant"
            elif fam and dom_base and ctx.comp_base(fam)[0] == dom_base:
                continue          # old vs new version of the component: reported once by _versions()
            elif not fam and is_status and any(_saturated(t.get("c")) for _, _, t in lst):
                why = "coloured plain text instead of the component"
            else:
                continue          # a different component altogether = a different context, not an inconsistency
            outliers.append((tr, lst, why))
        if not outliers:
            continue
        shown = clean(dom_list[0][1])
        items = [{"treatment": _describe(dom), "role": "most screens", "count": len(dom_list),
                  "screens": ", ".join(sorted({ctx.frames[f]["name"] for f, _, _ in dom_list})[:4])}]
        out_frames = []
        for tr, lst, why in sorted(outliers, key=lambda o: -len(o[1])):
            fids = sorted({f for f, _, _ in lst})
            out_frames += fids
            for fid in fids[:12]:
                n = next(t for f, _, t in lst if f == fid)
                items.append({"treatment": _describe(tr), "role": why, "count": sum(1 for f, _, _ in lst if f == fid),
                              "screens": ctx.frames[fid]["name"], "screens_node": n["i"],
                              "section": " › ".join(ctx.frames[fid]["sec_path"])})
        n_out = sum(len(lst) for _, lst, _ in outliers)
        serious = is_status or any(w != "different variant" for _, _, w in outliers)
        findings.append(make_finding(
            "consistency", "medium" if serious else "low",
            f"“{shown}” is built differently in {n_out} place{'s' * (n_out != 1)} on {plat}",
            f"Most screens use {_describe(dom)} for “{shown}” ({len(dom_list)} of {total}). "
            f"The places below did not follow that choice.",
            key=("label", plat, label), refs=[ctx.ref(f) for f in out_frames[:10]], items=items,
            platforms=[plat]))

    findings += _versions(ctx)
    findings += _deprecated(ctx)
    return findings


def _versions(ctx: Ctx) -> list[dict]:
    """A newer version of a component exists ("Button Whipo Update") but some screens still use the old one."""
    use: dict = defaultdict(lambda: defaultdict(list))       # (platform, base) -> fam -> [(fid, inst)]
    for fid, f in ctx.frames.items():
        plat = ctx.page_of[fid]["platform"]
        for i in f["inst"]:
            fam = i.get("fam")
            if not fam or i.get("chrome"):
                continue
            base, _ = ctx.comp_base(fam)
            if base:
                use[(plat, base)][fam].append((fid, i))
    out = []
    for (plat, base), fams in use.items():
        ranks = {fam: ctx.comp_base(fam)[1] for fam in fams}
        if len(set(ranks.values())) < 2:
            continue
        newest = max(ranks.values())
        new_fams = [f for f, r in ranks.items() if r == newest]
        old = [(fam, lst) for fam, lst in fams.items() if ranks[fam] < newest]
        n_new = sum(len(fams[f]) for f in new_fams)
        n_old = sum(len(lst) for _, lst in old)
        if n_new < 3 or not n_old:
            continue
        per_sec: dict = defaultdict(lambda: {"screens": set(), "instances": 0, "first": None})
        for fam, lst in old:
            for fid, i in lst:
                sec = " › ".join(ctx.frames[fid]["sec_path"])
                e = per_sec[(sec, fam)]
                e["screens"].add(fid)
                e["instances"] += 1
                e["first"] = e["first"] or fid
        items = [{"section": sec, "old component": fam, "screens": len(e["screens"]), "instances": e["instances"],
                  "example": ctx.frames[e["first"]]["name"], "example_node": e["first"]}
                 for (sec, fam), e in sorted(per_sec.items(), key=lambda kv: -kv[1]["instances"])]
        fids = sorted({fid for e in per_sec.values() for fid in e["screens"]})
        newer = " / ".join(new_fams)
        older = " / ".join(f for f, _ in old)
        out.append(make_finding(
            "consistency", "medium",
            f"{len(fids)} {plat} screen{'s still use' if len(fids) != 1 else ' still uses'} “{older}” instead of “{newer}”",
            f"“{newer}” is used {n_new}× on {plat}; {n_old} instance{'s' * (n_old != 1)} of the older "
            f"“{older}” {'remain' if n_old != 1 else 'remains'} in the sections below. "
            f"Swap {'them' if n_old != 1 else 'it'} if the update applies everywhere.",
            key=("version", plat, base), refs=[ctx.ref(f) for f in fids[:10]], items=items[:80], platforms=[plat]))
    return out


def _deprecated(ctx: Ctx) -> list[dict]:
    import re
    pat = re.compile(ctx.cfg.get_path("compare.deprecated_name_pattern", r"(?i)\bdeprecated\b"))
    dep_pages = {p.lower() for p in ctx.cfg.get_path("reference_pages.deprecated", [])}
    dep_ids = {nid for nid, e in (ctx.structure.get("index") or {}).items()
               if e.get("page", "").lower() in dep_pages and e.get("type") in ("COMPONENT", "COMPONENT_SET")}
    per_section: dict = defaultdict(list)
    for fid, f in ctx.frames.items():
        for i in f["inst"]:
            why = None
            if i.get("cid") in dep_ids:
                why = "main component is on a deprecated page"
            elif pat.search(i.get("fam") or "") or pat.search(i.get("comp") or ""):
                why = "component name marks it as old/deprecated"
            if why:
                per_section[f["section"]].append({"frame": f["name"], "component": i.get("comp") or i.get("fam"),
                                                  "layer": i.get("n"), "why": why, "fid": fid})
    out = []
    for sid, items in per_section.items():
        sec = ctx.sections[sid]
        fids = sorted({x["fid"] for x in items})
        out.append(make_finding(
            "deprecated", "medium", f"{len(items)} deprecated component instance{'s' * (len(items) != 1)} in {sec['name']}",
            "These instances point to components that are old or live on the deprecated page; "
            "swap them for the current component.",
            key=("deprecated", sid), refs=[ctx.ref(f) for f in fids[:10]],
            items=[{k: v for k, v in x.items() if k != "fid"} for x in items[:60]]))
    return out
