"""Web <-> app comparison: coverage (flow), copy, content, placement, components, style."""
from __future__ import annotations

import bisect
from collections import defaultdict
from difflib import SequenceMatcher

from ..pairing import build_groups, draft_hint, match_frames
from ..util import (classify_copy_diff, clean, color_distance, compile_all, levenshtein, norm_text,
                    opposite_meaning, stem, words)
from . import Ctx, make_finding

import re

_DIGITS = re.compile(r"\d[\d,.]*")


def _content_texts(ctx: Ctx, frame: dict) -> list[dict]:
    out = []
    for t in frame["texts"]:
        if t.get("chrome") or (t.get("a") is not None and t["a"] < 0.05):
            continue
        if ctx.is_data_text(t["t"]):
            continue
        out.append(t)
    return out


def _lis_keep(seq: list[int]) -> set[int]:
    """Indices (into seq) of one longest increasing subsequence."""
    tails, tails_idx, prev = [], [], [-1] * len(seq)
    for i, v in enumerate(seq):
        pos = bisect.bisect_left(tails, v)
        if pos == len(tails):
            tails.append(v)
            tails_idx.append(i)
        else:
            tails[pos] = v
            tails_idx[pos] = i
        prev[i] = tails_idx[pos - 1] if pos else -1
    keep, k = set(), tails_idx[-1] if tails_idx else -1
    while k >= 0:
        keep.add(k)
        k = prev[k]
    return keep


def _short(t: str, n: int = 90) -> str:
    t = clean(t)
    return t if len(t) <= n else t[: n - 1] + "…"


def _match_texts(W: list[dict], A: list[dict]):
    idx = defaultdict(list)
    for a in A:
        idx[norm_text(a["t"])].append(a)
    matched, w_left = [], []
    for w in W:
        k = norm_text(w["t"])
        if idx.get(k):
            matched.append((w, idx[k].pop(0), "exact"))
        else:
            w_left.append(w)
    a_left = [a for lst in idx.values() for a in lst]
    cands = []
    for i, w in enumerate(w_left):
        nw = norm_text(w["t"])
        for j, a in enumerate(a_left):
            na = norm_text(a["t"])
            lw, la = len(nw), len(na)
            if not lw or not la or min(lw, la) / max(lw, la) < 0.5:
                continue
            sm = SequenceMatcher(None, nw, na, autojunk=False)
            thr = 0.72 if max(lw, la) >= 12 else 0.84
            if sm.real_quick_ratio() < thr or sm.quick_ratio() < thr:
                continue
            r = sm.ratio()
            if r >= thr and _word_overlap(w["t"], a["t"]) >= 0.5 and not opposite_meaning(w["t"], a["t"]):
                cands.append((r, i, j))
    cands.sort(reverse=True)
    uw, ua = set(), set()
    for r, i, j in cands:
        if i in uw or j in ua:
            continue
        uw.add(i)
        ua.add(j)
        matched.append((w_left[i], a_left[j], "fuzzy"))
    w_only = [w for i, w in enumerate(w_left) if i not in uw]
    a_only = [a for j, a in enumerate(a_left) if j not in ua]
    return matched, w_only, a_only


def _word_overlap(a: str, b: str) -> float:
    """Share of words two strings have in common; a word with a small typo still counts."""
    wa, wb = [stem(x) for x in words(a)], [stem(x) for x in words(b)]
    if not wa or not wb:
        return 0.0
    left, hit = list(wb), 0
    for x in wa:
        for y in left:
            n = min(len(x), len(y))
            if x == y or (n >= 5 and x[0] == y[0] and levenshtein(x, y, limit=2) <= (2 if n >= 7 else 1)):
                left.remove(y)
                hit += 1
                break
    return hit / (len(wa) + len(wb) - hit)


_ACTIVE = re.compile(r"(?i)^(true|yes|on|selected|active|checked|pressed|hover(ed)?|focus(ed)?|disabled|current)$")


def _active(ctx: Ctx, var: dict | None) -> bool:
    return any(ctx.is_state_prop(k) and _ACTIVE.match(str(v)) for k, v in (var or {}).items())


_TRIVIAL = re.compile(r"[#•·*]|^\s*#[.)]\s*|\(\s*#\s*\)")


def _copy_kind(rw: str, ra: str) -> str | None:
    """Kind of copy difference, or None when only counters / numbering / bullets differ."""
    tw, ta = (re.sub(r"\s+", " ", _TRIVIAL.sub(" ", x)).strip() for x in (rw, ra))
    if tw == ta:
        return "required marker" if rw.count("*") != ra.count("*") else None
    if tw.casefold() == ta.casefold() and ("#" in rw) != ("#" in ra):
        return None                     # "3 bookings" vs "Bookings": a counter, not copy
    kind = classify_copy_diff(rw, ra)
    return None if kind == "same" else kind


def _latest(ctx: Ctx, wf: dict, af: dict, group: dict) -> tuple[str | None, str]:
    hw_e, ha_e = ctx.history.get(wf["id"]) or {}, ctx.history.get(af["id"]) or {}
    hw, ha = hw_e.get("last_changed"), ha_e.get("last_changed")
    if hw and ha and hw[:10] != ha[:10]:
        return ("web", f"web changed {hw[:10]}, app {ha[:10]}") if hw > ha else ("app", f"app changed {ha[:10]}, web {hw[:10]}")
    if bool(hw) != bool(ha):
        changed, when, other_e = ("web", hw, ha_e) if hw else ("app", ha, hw_e)
        since = (other_e.get("first_seen") or "")[:10]
        if not since or when[:10] >= since:
            other = "app" if changed == "web" else "web"
            return changed, f"{changed} changed {when[:10]}; {other} unchanged since {since or 'tracking began'}"
    sw = ctx.sections.get(wf["section"], {})
    sa = ctx.sections.get(af["section"], {})
    dw = max(wf.get("dates", []) + sw.get("dates", []), default=None)
    da = max(af.get("dates", []) + sa.get("dates", []), default=None)
    if dw != da and (dw or da):
        if not da or (dw and dw > da):
            return "web", f"web is dated {dw} in Figma" + (f", app {da}" if da else "")
        return "app", f"app is dated {da} in Figma" + (f", web {dw}" if dw else "")
    if group.get("updated_app") and not group.get("updated_web"):
        return "app", "app section is marked \"Updates\""
    if group.get("updated_web") and not group.get("updated_app"):
        return "web", "web section is marked \"Updates\""
    return None, ""


def _latest_note(latest: str | None, reason: str) -> str:
    if not latest:
        return ""
    other = "app" if latest == "web" else "web"
    return f" Latest design looks like the {latest} version ({reason}); the {other} version likely needs to catch up."


def _where(wf: dict, af: dict) -> str:
    return f"{wf['name']} ↔ {af['name']}"


def compare_pair(ctx: Ctx, group: dict, pair: dict, w_pool: set, a_pool: set) -> tuple[dict, dict]:
    """Raw differences for one web/app screen pair. `w_pool` / `a_pool` hold every text of the
    section pair's web / app frames, so a text shown in another state does not count as missing."""
    wf, af = ctx.frames[pair["web"]], ctx.frames[pair["app"]]
    latest, reason = _latest(ctx, wf, af, group)
    W, A = _content_texts(ctx, wf), _content_texts(ctx, af)
    matched, w_only, a_only = _match_texts(W, A)
    where = _where(wf, af)
    raw = {"copy": [], "content": [], "component": [], "style": [], "placement": None}
    lat = {"latest": latest} if latest else {}

    # 1. copy differences
    for w, a, how in matched:
        rw, ra = _DIGITS.sub("#", clean(w["t"])), _DIGITS.sub("#", clean(a["t"]))
        if rw == ra:
            continue
        kind = _copy_kind(rw, ra)
        if not kind:
            continue
        raw["copy"].append({"kind": kind, "web": _short(w["t"], 200), "app": _short(a["t"], 200), **lat,
                            "first seen in": where, "web_node": w["i"], "app_node": a["i"], "_k": (norm_text(w["t"]), norm_text(a["t"]), clean(w["t"]), clean(a["t"]))})

    # 2. content that exists on one platform only (anywhere in the section pair)
    for side, lst, pool in (("web only", w_only, a_pool), ("app only", a_only, w_pool)):
        for t in lst:
            k = norm_text(t["t"])
            if k in pool or not re.search(r"[A-Za-z]{2}", t["t"]):
                continue
            raw["content"].append({"side": side, "text": _short(t["t"], 200), "first seen in": where, "node": t["i"],
                                   "_k": (side, k)})

    # 3. placement / order (only real words: a lone "*" required marker is not an element)
    placed = [m for m in matched if sum(ch.isalnum() for ch in m[0]["t"]) >= 2]
    if len(placed) >= 4:
        ordered = sorted(placed, key=lambda m: m[0]["o"])
        a_rank = {id(m[1]): r for r, m in enumerate(sorted(placed, key=lambda m: m[1]["o"]))}
        seq = [a_rank[id(m[1])] for m in ordered]
        keep = _lis_keep(seq)
        moved = [i for i in range(len(seq)) if i not in keep]
        if len(moved) >= 2 and len(moved) / len(seq) >= 0.15:
            raw["placement"] = {"screens": where, "moved": f"{len(moved)} of {len(seq)}",
                                "examples": "; ".join(f"“{_short(ordered[i][0]['t'], 40)}” web #{i + 1} → app #{seq[i] + 1}"
                                                      for i in moved[:4]),
                                "moves": [{"text": _short(ordered[i][0]["t"], 50), "web": i + 1, "app": seq[i] + 1}
                                          for i in moved[:8]]}

    # 4. components and 5. style of the same element
    for w, a, how in matched:
        label = _short(w["t"], 60)
        fw, fa = w.get("fam"), a.get("fam")
        short = len(clean(w["t"]).split()) <= 5
        rw_, ra_ = ctx.comp_role(fw), ctx.comp_role(fa)
        nodes = {"web_node": w["i"], "app_node": a["i"]}
        item = None
        if fw and fa:
            if ctx.canon_family(fw) == ctx.canon_family(fa):
                vd = ctx.variant_diff(w.get("var"), a.get("var"))
                if vd:
                    item = {"kind": "variant", "text": label, "web": f"{fw}: " + ", ".join(f"{k}={x}" for k, x, _ in vd),
                            "app": f"{fa}: " + ", ".join(f"{k}={y}" for k, _, y in vd)}
            else:
                (bw, vw), (ba, va) = ctx.comp_base(fw), ctx.comp_base(fa)
                if bw and bw == ba and vw != va:
                    item = {"kind": "version", "text": label, "web": fw, "app": fa}
                elif rw_ and ra_ and rw_ != ra_ and ctx.canon_family(rw_) != ctx.canon_family(ra_):
                    item = {"kind": "control type", "text": label, "web": f"{fw} ({rw_})", "app": f"{fa} ({ra_})"}
        elif short and (fw or fa) and (rw_ or ra_) in ("button", "chip", "tab"):
            item = {"kind": "detached", "text": label,
                    "web": fw or "plain layer (not a component)", "app": fa or "plain layer (not a component)"}
        if item:
            raw["component"].append({**item, **lat, "first seen in": where, **nodes, "_k": (item["kind"], item["web"], item["app"])})

        same_role = rw_ == ra_ and rw_ not in ("tab", "checkbox", "radio", "toggle", "field")
        if short and same_role and bool(fw) == bool(fa) and _active(ctx, w.get("var")) == _active(ctx, a.get("var")):
            is_status = bool(ctx.status_fam.search(fw or "") or ctx.status_fam.search(fa or ""))
            diffs = []
            if color_distance(w.get("c"), a.get("c")) > ctx.color_th:
                diffs.append(f"text {w.get('c')} vs {a.get('c')}")
            if is_status and color_distance(w.get("bg"), a.get("bg")) > ctx.color_th:
                diffs.append(f"background {w.get('bg')} vs {a.get('bg')}")
            if w.get("fw") and a.get("fw") and abs(w["fw"] - a["fw"]) >= 200:
                diffs.append(f"weight {w['fw']} vs {a['fw']}")
            if diffs:
                d = "; ".join(diffs)
                look = {"web_color": w.get("c"), "app_color": a.get("c"), "web_weight": w.get("fw"),
                        "app_weight": a.get("fw")}
                if is_status:
                    look.update(web_bg=w.get("bg"), app_bg=a.get("bg"))
                raw["style"].append({"kind": "status label" if is_status else "label", "text": label, "diff": d, **lat,
                                     "first seen in": where, **nodes, **look, "_k": (norm_text(w["t"]), d)})

    total = len(W) + len(A)
    exact = sum(1 for m in matched if m[2] == "exact")
    fuzzy = len(matched) - exact
    copy_score = round((2 * exact + fuzzy) / total, 2) if total else 1.0
    metrics = {"copy": copy_score, "shared": len(matched), "web_texts": len(W), "app_texts": len(A),
               "latest": latest, "latest_reason": reason}
    return raw, metrics


def _dedupe(items: list[dict]) -> list[dict]:
    """Collapse the same difference seen in several screen pairs into one row with a count."""
    out: dict = {}
    for it in items:
        k = it["_k"]
        if k in out:
            out[k]["screens"] += 1
            continue
        out[k] = {**{x: y for x, y in it.items() if x != "_k"}, "screens": 1}
    return list(out.values())


def _expected(ctx: Ctx, platform: str, name: str) -> bool:
    pats = compile_all(ctx.cfg.get_path(f"pairing.expected_unpaired.{platform}", []))
    return any(p.search(name) for p in pats)


def run(ctx: Ctx) -> tuple[list[dict], list[dict]]:
    """Returns (findings, pair_groups)."""
    findings, out_groups = [], []
    drafts = []
    draft_names = {n.lower() for n in ctx.cfg.get_path("reference_pages.drafts", [])}
    for p in (ctx.structure.get("pages") or []):
        if p["name"].lower() in draft_names:
            drafts += [{**s, "page": p["name"]} for s in p["sections"]]

    by_side = defaultdict(dict)
    for p in ctx.pages.values():
        by_side[p["side"]][p["platform"]] = p
    for side, plats in by_side.items():
        web, app = plats.get("web"), plats.get("app")
        if not web or not app:
            continue
        for g in build_groups(web, app, ctx.cfg):
            out_groups.append(_run_group(ctx, g, drafts, findings))
    return findings, out_groups


def _frames_of(ctx: Ctx, section_ids: list[str]) -> list[dict]:
    out = []
    for sid in section_ids:
        out += [ctx.frames[f] for f in ctx.sections[sid]["frames"] if f in ctx.frames]
    return out


_RAW_FINDINGS = {
    # category: (title template, detail, severity rule)
    "copy": ("{title}: {n} copy difference{s} between web and app",
             "The same text is worded, cased or punctuated differently. Each row is one difference; "
             "“screens” counts the screen pairs where it appears."),
    "content": ("{title}: {extra}",
                "Text that appears on one platform only, in any screen of this section pair (mock data ignored)."),
    "component": ("{title}: {n} element{s} built with a different component",
                  "The same element uses a different kind of control, an older version of the component, "
                  "a different variant, or is not a component at all on one platform. Separate web/app "
                  "libraries with the same kind of control are not flagged."),
    "style": ("{title}: {n} label{s} styled differently",
              "Text colour or weight differs for the same label on web and app."),
    "placement": ("{title}: element order differs in {n} screen pair{s}",
                  "Shared content is read in a different order on web and app."),
}


def _group_findings(ctx: Ctx, g: dict, raw_by_cat: dict, refs: list[dict], note: str) -> list[dict]:
    out = []
    gid = g["id"]
    for cat, (title_t, detail) in _RAW_FINDINGS.items():
        rows = raw_by_cat.get(cat) or []
        if not rows:
            continue
        items = rows if cat == "placement" else _dedupe(rows)
        n = len(items)
        extra = ""
        if cat == "content":
            nw = sum(1 for i in items if i["side"] == "web only")
            extra = f"{nw} text{'s' * (nw != 1)} only on web, {n - nw} only on app"
            sev = "medium" if n >= 3 else "low"
        elif cat == "copy":
            sev = "medium" if any(i["kind"] in ("wording", "typo") for i in items) else "low"
        elif cat == "component":
            sev = "medium" if any(i["kind"] in ("version", "detached", "control type") for i in items) else "low"
        elif cat == "style":
            sev = "medium" if any(i.get("kind") == "status label" for i in items) else "low"
        else:
            sev = "low"
        if cat != "placement":
            items.sort(key=lambda i: -i["screens"])
        out.append(make_finding(
            cat, sev, title_t.format(title=g["title"], n=n, s="s" * (n != 1), extra=extra), detail + note,
            key=(cat, gid), refs=refs, items=items[:150], group=gid, latest=g.get("latest")))
    return out


def _run_group(ctx: Ctx, g: dict, drafts: list, findings: list) -> dict:
    gid = g["id"]
    wfr, afr = _frames_of(ctx, g["web"]), _frames_of(ctx, g["app"])
    group_out = {**g, "web_sections": [ctx.section_ref(s) for s in g["web"]],
                 "app_sections": [ctx.section_ref(s) for s in g["app"]],
                 "frame_pairs": [], "unmatched_web": [], "unmatched_app": [], "findings": []}
    start = len(findings)
    sec_refs = group_out["web_sections"] + group_out["app_sections"]

    if not g["web"] or not g["app"]:
        missing = "web" if not g["web"] else "app"
        present = "app" if missing == "web" else "web"
        for sid in g[present]:
            s = ctx.sections[sid]
            hint = draft_hint(s["name"], drafts)
            expected = _expected(ctx, present, s["name"])
            detail = f"\"{s['name']}\" ({len(s['frames'])} screens) exists on {present} but has no {missing} section."
            if hint:
                detail += f" A similar section exists only as a draft on {hint['page']}: \"{hint['name']}\"."
            if expected:
                detail += " Marked as expected in config (pairing.expected_unpaired)."
            findings.append(make_finding(
                "missing-section", "info" if expected else "medium", f"No {missing} counterpart: {s['name']}",
                detail, key=("missing-section", sid), refs=[ctx.section_ref(sid)], group=gid,
                extra={"draft_hint": hint, "missing_platform": missing}))
        group_out["status"] = f"missing-{missing}"
        group_out["coverage"] = 0.0
        group_out["copy"] = None
        group_out["findings"] = [f["id"] for f in findings[start:]]
        return group_out

    m = match_frames(wfr, afr, ctx.cfg)
    w_pool = {norm_text(t["t"]) for f in wfr for t in _content_texts(ctx, f)}
    a_pool = {norm_text(t["t"]) for f in afr for t in _content_texts(ctx, f)}
    copy_scores, latest_votes = [], defaultdict(int)
    raw_by_cat: dict = defaultdict(list)
    pair_rows = []
    for pair in m["pairs"]:
        raw, metrics = compare_pair(ctx, g, pair, w_pool, a_pool)
        n_items = 0
        cats = []
        for cat in ("copy", "content", "component", "style"):
            if raw[cat]:
                raw_by_cat[cat] += raw[cat]
                n_items += len(raw[cat])
                cats.append(cat)
        if raw["placement"]:
            raw_by_cat["placement"].append(raw["placement"])
            cats.append("placement")
        copy_scores.append(metrics["copy"])
        if metrics["latest"]:
            latest_votes[metrics["latest"]] += 1
        pair_rows.append((pair, metrics, n_items, cats))

    latest = max(latest_votes, key=latest_votes.get) if latest_votes else None
    g = {**g, "latest": latest}
    note = _latest_note(latest, f"{latest_votes[latest]} of {len(m['pairs'])} screen pairs") if latest else ""
    gf = _group_findings(ctx, g, raw_by_cat, sec_refs, note)
    cat_ids = {f["category"]: f["id"] for f in gf}
    for pair, metrics, n_items, cats in pair_rows:
        group_out["frame_pairs"].append({
            "web": ctx.ref(pair["web"]), "app": ctx.ref(pair["app"]), "score": pair["score"],
            "secondary_web": [ctx.ref(x) for x in pair["secondary_web"]],
            "secondary_app": [ctx.ref(x) for x in pair["secondary_app"]],
            **metrics, "findings": [cat_ids[c] for c in cats if c in cat_ids], "issues": n_items})

    # screens / states with no counterpart, one finding per direction and kind
    for missing, lst, sec_key in (("app", m["unmatched_web"], "secondary_web"), ("web", m["unmatched_app"], "secondary_app")):
        present = "web" if missing == "app" else "app"
        screens, states = [], []
        for u in lst:
            r = ctx.ref(u["id"])
            closest = ctx.ref(u["closest"]) if u.get("closest") else None
            (group_out["unmatched_web"] if missing == "app" else group_out["unmatched_app"]).append(
                {**r, "closest": closest, "closest_score": u.get("closest_score")})
            row = {"screen": r["name"], "screen_node": r["id"],
                   f"closest {missing} screen": closest["name"] if closest else "",
                   f"closest {missing} screen_node": closest["id"] if closest else None,
                   "match": f"{int(u['closest_score'] * 100)}%" if closest else ""}
            (states if closest and u["closest_score"] >= 0.5 else screens).append(row)
        for pair in m["pairs"]:
            base = ctx.frames[pair["app" if missing == "app" else "web"]]
            for x in pair[sec_key]:
                states.append({"screen": ctx.frames[x]["name"], "screen_node": x,
                               f"closest {missing} screen": base["name"], f"closest {missing} screen_node": base["id"],
                               "match": "variant of a paired screen"})
        behind = latest == missing
        if screens:
            n = len(screens)
            findings.append(make_finding(
                "missing-frame", "medium", f"{g['title']}: {n} {present} screen{'s' * (n != 1)} with no {missing} version",
                f"These {present} screens have no similar {missing} screen in this section pair."
                + (f" The {present} side looks newer, so {missing} likely needs these." if latest == present else "")
                + (f" The {missing} side looks newer – check whether these {present} screens were dropped on purpose." if behind else ""),
                key=("missing-frame", gid, missing), refs=sec_refs, items=screens, group=gid,
                extra={"missing_platform": missing}))
        if states:
            n = len(states)
            findings.append(make_finding(
                "missing-frame", "low", f"{g['title']}: {n} {present} state{'s' * (n != 1)} with no {missing} frame",
                f"Variants of a screen (error, empty, loading, open sheet …) that exist on {present} only. "
                f"The closest {missing} screen is listed; check whether {missing} needs the state too.",
                key=("extra-states", gid, missing), refs=sec_refs, items=states, group=gid,
                extra={"missing_platform": missing}))

    # flow order (sequence of matched screens)
    pairs = m["pairs"]
    if len(pairs) >= 3:
        worder = {f["id"]: i for i, f in enumerate(wfr)}
        aorder = {f["id"]: i for i, f in enumerate(afr)}
        ordered = sorted(pairs, key=lambda p: worder[p["web"]])
        arank = {p["app"]: r for r, p in enumerate(sorted(pairs, key=lambda p: aorder[p["app"]]))}
        seq = [arank[p["app"]] for p in ordered]
        keep = _lis_keep(seq)
        moved = [i for i in range(len(seq)) if i not in keep]
        if moved:
            items = [{"web_step": i + 1, "app_step": seq[i] + 1, "web": ctx.frames[ordered[i]["web"]]["name"],
                      "app": ctx.frames[ordered[i]["app"]]["name"]} for i in moved]
            findings.append(make_finding(
                "flow-order", "low", f"{g['title']}: flow order differs for {len(moved)} screen{'s' * (len(moved) != 1)}",
                f"{g['title']}: screens appear in a different sequence on web and app (canvas order).",
                key=("flow-order", gid), refs=[ctx.section_ref(s) for s in g["web"] + g["app"]], items=items,
                group=gid))

    n_matched = len(pairs) + sum(len(p["secondary_web"]) + len(p["secondary_app"]) for p in pairs)
    coverage = round(min(1.0, (2 * len(pairs) + sum(len(p["secondary_web"]) + len(p["secondary_app"]) for p in pairs))
                         / max(1, len(wfr) + len(afr))), 2)
    copy = round(sum(copy_scores) / len(copy_scores), 2) if copy_scores else None
    findings.extend(gf)
    gf = findings[start:]
    serious = sum(1 for f in gf if f["severity"] in ("high", "medium"))
    # match: (almost) every screen has a counterpart and nothing medium or worse is open
    # partial: most screens are paired; mismatch: fewer than 60 % of screens have a counterpart
    if coverage >= 0.9 and not serious:
        status = "match"
    elif coverage >= 0.6:
        status = "partial"
    else:
        status = "mismatch"
    group_out.update({"status": status, "coverage": coverage, "copy": copy, "latest": latest,
                      "latest_votes": dict(latest_votes), "matched": n_matched,
                      "web_frames": len(wfr), "app_frames": len(afr), "findings": [f["id"] for f in gf]})
    return group_out
