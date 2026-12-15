"""Design rules from rules/design_rules.toml: terms, spelling variants, patterns, sentence case."""
from __future__ import annotations

import re
from collections import defaultdict

from ..util import clean, is_sentence_case
from . import Ctx, make_finding


def _frames_in(ctx: Ctx, pages: list[str] | None, section_re: str | None = None, frame_re: str | None = None):
    sre = re.compile(section_re) if section_re else None
    fre = re.compile(frame_re) if frame_re else None
    for fid, f in ctx.frames.items():
        p = ctx.page_of[fid]
        if pages and p["key"] not in pages:
            continue
        if sre and not sre.search(" › ".join(f["sec_path"])):
            continue
        if fre and not fre.search(f["name"]):
            continue
        yield fid, f


def _phrase_re(phrase: str, case_sensitive: bool = False) -> re.Pattern:
    body = r"\s+".join(re.escape(w) for w in phrase.split())
    return re.compile(rf"(?<![\w-]){body}(?![\w-])", 0 if case_sensitive else re.I)


def _terms(ctx: Ctx, rules: list[dict]) -> list[dict]:
    out = []
    for r in rules:
        if r.get("enabled") is False:
            continue
        pats = [_phrase_re(a) for a in r.get("avoid", [])] + [re.compile(x, re.I) for x in r.get("avoid_regex", [])]
        hits = defaultdict(list)
        for fid, f in _frames_in(ctx, r.get("scope")):
            for t in f["texts"]:
                for p in pats:
                    m = p.search(t["t"])
                    if m:
                        hits[f["section"]].append({"text": clean(t["t"])[:160], "found": m.group(0),
                                                   "frame": f["name"], "fid": fid, "page": ctx.page_of[fid]["key"]})
                        break
        for sid, items in hits.items():
            sec = ctx.sections[sid]
            fids = sorted({i["fid"] for i in items})
            prefer = f" Use “{r['prefer']}”." if r.get("prefer") else ""
            out.append(make_finding(
                "rule", r.get("severity", "medium"), r.get("title", r["id"]),
                f"{len(items)} text{'s' * (len(items) != 1)} in “{sec['name']}” use avoided wording.{prefer}"
                + (f" Source: {r['source']}." if r.get("source") else ""),
                key=("term", r["id"], sid), refs=[ctx.ref(f) for f in fids[:10]], rule=r["id"],
                items=[{k: v for k, v in i.items() if k != "fid"} for i in items[:60]],
                extra={"expected": r["prefer"]} if r.get("prefer") else None))
    return out


def _variants(ctx: Ctx, rules: list[dict]) -> list[dict]:
    out = []
    for r in rules:
        if r.get("enabled") is False:
            continue
        cs = bool(r.get("case_sensitive", False))
        forms = r.get("forms", [])
        pats = [(f, _phrase_re(f, cs)) for f in forms]
        uses = defaultdict(list)
        for fid, f in _frames_in(ctx, r.get("scope")):
            for t in f["texts"]:
                for form, p in pats:
                    if p.search(t["t"]):
                        uses[form].append({"text": clean(t["t"])[:160], "found": form, "frame": f["name"],
                                           "fid": fid, "page": ctx.page_of[fid]["key"]})
        used = {k: v for k, v in uses.items() if v}
        if len(used) < 2:
            continue
        major = max(used, key=lambda k: len(used[k]))
        for form, items in used.items():
            if form == major:
                continue
            fids = sorted({i["fid"] for i in items})
            out.append(make_finding(
                "rule", r.get("severity", "low"),
                f"{r.get('title', r['id'])}: “{form}” used {len(items)}×",
                f"Most screens use “{major}” ({len(used[major])}×). Unify the spelling.",
                key=("variant", r["id"], form), refs=[ctx.ref(f) for f in fids[:10]], rule=r["id"],
                items=[{k: v for k, v in i.items() if k != "fid"} for i in items[:60]],
                extra={"expected": major}))
    return out


def _frame_has_text(f: dict, rx: re.Pattern) -> str | None:
    for t in f["texts"]:
        if rx.search(t["t"]):
            return clean(t["t"])[:120]
    return None


def _frame_has_component(f: dict, rx: re.Pattern) -> str | None:
    for i in f["inst"]:
        for s in (i.get("fam"), i.get("comp"), i.get("n")):
            if s and rx.search(s):
                return s
    for t in f["texts"]:
        if t.get("fam") and rx.search(t["fam"]):
            return t["fam"]
    for name in f.get("layers", []):
        if rx.search(name):
            return name
    return None


def _patterns(ctx: Ctx, rules: list[dict]) -> list[dict]:
    out = []
    for r in rules:
        if r.get("enabled") is False:
            continue
        frames = list(_frames_in(ctx, r.get("pages"), r.get("section"), r.get("frame")))
        if not frames:
            continue
        req_t = re.compile(r["require_text"]) if r.get("require_text") else None
        req_c = re.compile(r["require_component"]) if r.get("require_component") else None
        forb_t = re.compile(r["forbid_text"]) if r.get("forbid_text") else None
        forb_c = re.compile(r["forbid_component"]) if r.get("forbid_component") else None
        follows, misses, forbidden = [], [], []
        for fid, f in frames:
            ok = True
            if req_t and not _frame_has_text(f, req_t):
                ok = False
            if req_c and not _frame_has_component(f, req_c):
                ok = False
            (follows if ok else misses).append(fid)
            hit = (forb_t and _frame_has_text(f, forb_t)) or (forb_c and _frame_has_component(f, forb_c))
            if hit:
                forbidden.append((fid, hit))
        mode = r.get("mode", "always")
        src = f" Source: {r['source']}." if r.get("source") else ""
        if (req_t or req_c) and misses and (mode == "always" or follows):
            detail = (f"{len(follows)} screen{'s' * (len(follows) != 1)} follow this choice, "
                      f"{len(misses)} in the same scope do not." if mode == "adoption"
                      else f"{len(misses)} of {len(frames)} screens in scope do not follow this rule.")
            out.append(make_finding(
                "rule" if mode == "always" else "consistency", r.get("severity", "medium"), r.get("title", r["id"]),
                detail + src, key=("pattern", r["id"], "missing"), refs=[ctx.ref(f) for f in misses[:12]],
                rule=r["id"],
                items=[{"frame": ctx.frames[f]["name"], "status": "does not follow",
                        "section": " › ".join(ctx.frames[f]["sec_path"])} for f in misses[:60]] +
                      [{"frame": ctx.frames[f]["name"], "status": "follows",
                        "section": " › ".join(ctx.frames[f]["sec_path"])} for f in follows[:10]]))
        if forbidden:
            out.append(make_finding(
                "rule", r.get("severity", "medium"), r.get("title", r["id"]),
                f"{len(forbidden)} screen{'s' * (len(forbidden) != 1)} contain something this rule forbids.{src}",
                key=("pattern", r["id"], "forbidden"), refs=[ctx.ref(f) for f, _ in forbidden[:12]], rule=r["id"],
                items=[{"frame": ctx.frames[f]["name"], "found": hit} for f, hit in forbidden[:60]]))
    return out


def _sentence_case(ctx: Ctx, rule: dict) -> list[dict]:
    if not rule or not rule.get("enabled", True):
        return []
    fam = re.compile(rule.get("families", "(?i)button"))
    nouns = rule.get("proper_nouns", [])
    single = {n for n in nouns if " " not in n}
    phrases = sorted((n for n in nouns if " " in n), key=len, reverse=True)
    per_page: dict = defaultdict(dict)
    for fid, f in ctx.frames.items():
        for t in f["texts"]:
            if t.get("chrome") or not t.get("fam") or not fam.search(t["fam"]):
                continue
            txt = clean(t["t"])
            if len(txt) > 40 or txt.isupper() or is_sentence_case(txt, single, phrases):
                continue
            e = per_page[ctx.page_of[fid]["key"]].setdefault(txt, {
                "text": txt, "screens": set(), "component": t["fam"],
                "example": f["name"], "example_node": fid})
            e["screens"].add(fid)
    out = []
    for pkey, rows in per_page.items():
        page = ctx.pages[pkey]
        items = sorted(rows.values(), key=lambda e: -len(e["screens"]))
        fids = sorted({x for e in items for x in e["screens"]})
        for e in items:
            e["screens"] = len(e["screens"])
        out.append(make_finding(
            "rule", rule.get("severity", "low"),
            f"{len(items)} button label{'s' * (len(items) != 1)} not in sentence case on {page['name']}",
            "Buttons and CTAs use sentence case (“Request payout”, not “Request Payout”). "
            "Add real proper nouns to rules → sentence_case.proper_nouns.",
            key=("sentence-case", pkey), side=page["side"], platforms=[page["platform"]],
            refs=[ctx.ref(f) for f in fids[:10]], rule="sentence-case", items=items[:80]))
    return out


def run(ctx: Ctx) -> list[dict]:
    rules = ctx.cfg.get("_rules", {})
    return (_terms(ctx, rules.get("terms", [])) + _variants(ctx, rules.get("variants", []))
            + _patterns(ctx, rules.get("pattern", [])) + _sentence_case(ctx, rules.get("sentence_case")))
