"""Pair web and app sections (many-to-many groups), then pair frames inside each group."""
from __future__ import annotations

import re

import math
from collections import Counter

from .util import flat as clean, name_similarity, seq_ratio, split_parens, stable_id, tokens


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------
def section_topic(name: str) -> tuple[str, str, bool]:
    """'Provider Center | Help Center (v0.4 content)' -> ('Help Center', 'v0.4 content', False)."""
    n = clean(name)
    if "|" in n:
        n = n.split("|", 1)[1]
    updated = False
    m = re.match(r"\s*updates?\s*[·:\-]\s*", n, re.I)
    if m:
        updated = True
        n = n[m.end():]
    base, paren = split_parens(n)
    return base.strip(" -·"), paren, updated


FRAME_NOISE = {"page", "screen", "frame"}
# State words (stemmed): two frames whose names differ only by these are the same screen.
STATE_WORDS = {"default", "loading", "loaded", "empty", "error", "filled", "typing", "open", "opened", "closed",
               "selected", "pressed", "hover", "disabled", "success", "logged", "in", "out", "full", "scroll",
               "focused", "expanded", "collapsed", "initial", "skeleton", "state", "variant", "example"}


def apply_synonyms(name: str, synonyms: list[list[str]] | None) -> str:
    """Replace every listed phrase with the first phrase of its group (case-insensitive)."""
    for group in synonyms or []:
        canon = group[0]
        for alt in sorted(group[1:], key=len, reverse=True):
            name = re.sub(rf"(?i)(?<![\w]){re.escape(alt)}(?![\w])", canon, name)
    return name


def frame_tokens(name: str, synonyms: list[list[str]] | None = None) -> set[str]:
    """Word set of a frame name, without platform words ('App', 'Web', 'Mobile')."""
    name = apply_synonyms(name, synonyms)
    return tokens(re.sub(r"[()\[\],|/·›>:–—-]", " ", clean(name))) - FRAME_NOISE


def token_similarity(ta: set[str], tb: set[str], weights: dict | None = None) -> float:
    """Weighted word-set similarity. Rare words (high weight) decide; words shared by
    every frame of the group (low weight) barely count."""
    if not ta or not tb:
        return 0.0
    w = weights or {}
    W = lambda s: sum(w.get(t, 1.0) for t in s)
    inter = W(ta & tb)
    jac = inter / W(ta | tb) if inter else 0.0
    cont = (inter / min(W(ta), W(tb))) * 0.85 if inter >= 0.4 else 0.0
    sig_a = " ".join(sorted(t for t in ta if w.get(t, 1.0) >= 0.2))
    sig_b = " ".join(sorted(t for t in tb if w.get(t, 1.0) >= 0.2))
    seq = 0.8 * seq_ratio(sig_a, sig_b) if sig_a and sig_b else 0.0
    return max(jac, cont, seq)


def frame_similarity(a: str, b: str) -> float:
    return token_similarity(frame_tokens(a), frame_tokens(b))


def _group_keys(wframes: list[dict], aframes: list[dict], synonyms=None) -> tuple[list[set], list[set], dict]:
    """Frame word sets for one section group plus IDF-style word weights.

    Words that appear in most frames of one side and never on the other side are
    naming prefixes ("Seeker Web – …") and are dropped."""
    kw = [frame_tokens(f["name"], synonyms) for f in wframes]
    ka = [frame_tokens(f["name"], synonyms) for f in aframes]
    cw = Counter(t for k in kw for t in k)
    ca = Counter(t for k in ka for t in k)
    prefix = set()
    if len(kw) >= 2:
        prefix |= {t for t, c in cw.items() if c / len(kw) >= 0.8 and t not in ca}
    if len(ka) >= 2:
        prefix |= {t for t, c in ca.items() if c / len(ka) >= 0.8 and t not in cw}
    kw = [(k - prefix) or k for k in kw]
    ka = [(k - prefix) or k for k in ka]
    n = len(kw) + len(ka)
    df = Counter(t for k in kw + ka for t in k)
    weights = {t: max(0.01, math.log((n + 1) / (c + 0.5))) for t, c in df.items()}
    return kw, ka, weights


def _name_matches(target: str, section_name: str) -> bool:
    t = clean(target).casefold()
    full = clean(section_name).casefold()
    after = full.split("|", 1)[1].strip() if "|" in full else full
    return t in (full, after)


# ---------------------------------------------------------------------------
# Section groups
# ---------------------------------------------------------------------------
class _UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def build_groups(web: dict, app: dict, cfg) -> list[dict]:
    side = web["side"]
    th = cfg.get_path("pairing.section_threshold", 0.6)
    W = [s for s in web["sections"] if s["frames"]]
    A = [s for s in app["sections"] if s["frames"]]
    uf = _UF()
    forced = set()
    edge_score: dict[tuple[str, str], float] = {}

    for ov in cfg.get_path("pairing.overrides", []) or []:
        if ov.get("side") and ov["side"] != side:
            continue
        ws = [s for s in W if any(_name_matches(n, s["name"]) for n in ov.get("web", []))]
        as_ = [s for s in A if any(_name_matches(n, s["name"]) for n in ov.get("app", []))]
        members = [("w", s["id"]) for s in ws] + [("a", s["id"]) for s in as_]
        for m in members:
            uf.find(m)
            forced.add(m)
        for m in members[1:]:
            uf.union(members[0], m)
        for w in ws:
            for a in as_:
                edge_score[(w["id"], a["id"])] = 1.0

    # sections expected on one platform only are never auto-paired (only through overrides)
    exp_w = [re.compile(x) for x in cfg.get_path("pairing.expected_unpaired.web", []) or []]
    exp_a = [re.compile(x) for x in cfg.get_path("pairing.expected_unpaired.app", []) or []]
    solo = {s["id"] for s in W if any(x.search(s["name"]) for x in exp_w)} |            {s["id"] for s in A if any(x.search(s["name"]) for x in exp_a)}
    topics_w = {s["id"]: section_topic(s["name"]) for s in W}
    topics_a = {s["id"]: section_topic(s["name"]) for s in A}
    scores = {}
    for w in W:
        for a in A:
            if ("w", w["id"]) in forced or ("a", a["id"]) in forced or w["id"] in solo or a["id"] in solo:
                continue
            scores[(w["id"], a["id"])] = name_similarity(topics_w[w["id"]][0], topics_a[a["id"]][0])

    def best(items, key_idx):
        out = {}
        for (wid, aid), sc in scores.items():
            k = (wid, aid)[key_idx]
            if sc >= th and sc > out.get(k, (0, None))[0]:
                out[k] = (sc, (wid, aid))
        return out

    edges = {v[1] for v in best(W, 0).values()} | {v[1] for v in best(A, 1).values()}
    edges |= {k for k, sc in scores.items() if sc >= max(0.8, th)}
    for wid, aid in edges:
        uf.union(("w", wid), ("a", aid))
        edge_score[(wid, aid)] = scores[(wid, aid)]
    for s in W:
        uf.find(("w", s["id"]))
    for s in A:
        uf.find(("a", s["id"]))

    comps: dict = {}
    for node in list(uf.p):
        comps.setdefault(uf.find(node), []).append(node)
    by_id = {s["id"]: s for s in W + A}
    groups = []
    for members in comps.values():
        wids = sorted((m[1] for m in members if m[0] == "w"), key=lambda i: by_id[i].get("order", 0))
        aids = sorted((m[1] for m in members if m[0] == "a"), key=lambda i: by_id[i].get("order", 0))
        sc = max([edge_score.get((w, a), 0) for w in wids for a in aids] or [0])
        title_src = by_id[wids[0]] if wids else by_id[aids[0]]
        groups.append({
            "id": stable_id(side, wids, aids), "side": side, "web": wids, "app": aids,
            "title": section_topic(title_src["name"])[0] or title_src["name"],
            "score": round(sc, 2), "forced": any(("w", w) in forced for w in wids),
            "updated_app": any(by_id[a].get("updated") for a in aids),
            "updated_web": any(by_id[w].get("updated") for w in wids),
        })
    groups.sort(key=lambda g: (min([by_id[i].get("order", 0) for i in g["web"]] or [999]),
                               min([by_id[i].get("order", 0) for i in g["app"]] or [999])))
    return groups


# ---------------------------------------------------------------------------
# Frames inside a group
# ---------------------------------------------------------------------------
def match_frames(wframes: list[dict], aframes: list[dict], cfg) -> dict:
    th = cfg.get_path("pairing.frame_threshold", 0.55)
    kw, ka, weights = _group_keys(wframes, aframes, cfg.get_path("pairing.synonyms", []))
    nw, na = max(1, len(wframes) - 1), max(1, len(aframes) - 1)
    sim = {}
    cands = []
    for i, w in enumerate(wframes):
        for j, a in enumerate(aframes):
            s = token_similarity(kw[i], ka[j], weights)
            order = 1 - abs(i / nw - j / na)
            sim[(i, j)] = s + 0.03 * order
            if s >= th:
                # best similarity first; on ties prefer fewer extra words, then canvas order
                cands.append((round(s, 2), -len(kw[i] ^ ka[j]), order, s, i, j))
    cands.sort(reverse=True)
    used_w, used_a, pairs = {}, {}, []
    for *_, s, i, j in cands:
        if i in used_w or j in used_a:
            continue
        used_w[i] = used_a[j] = len(pairs)
        pairs.append({"web": wframes[i]["id"], "app": aframes[j]["id"], "score": round(min(1.0, s), 2),
                      "secondary_web": [], "secondary_app": []})
    # second pass: same screen once state words are dropped ("Home (logged in)" ~ "Home – Default")
    bw = [k - STATE_WORDS for k in kw]
    ba = [k - STATE_WORDS for k in ka]
    base_sec_w, base_sec_a = {}, {}
    for i in range(len(wframes)):
        if i in used_w or not bw[i]:
            continue
        same = [j for j in range(len(aframes)) if ba[j] == bw[i]]
        free = [j for j in same if j not in used_a]
        if free:
            j = free[0]
            used_w[i] = used_a[j] = len(pairs)
            pairs.append({"web": wframes[i]["id"], "app": aframes[j]["id"], "score": round(min(1.0, sim[(i, j)]), 2),
                          "secondary_web": [], "secondary_app": [], "base_match": True})
        elif same:
            base_sec_w[i] = same[0]
    for j in range(len(aframes)):
        if j in used_a or not ba[j]:
            continue
        same = [i for i in range(len(wframes)) if bw[i] == ba[j] and i in used_w]
        if same:
            base_sec_a[j] = same[0]
    for i, j in base_sec_w.items():
        if i not in used_w and j in used_a:
            pairs[used_a[j]]["secondary_web"].append(wframes[i]["id"])
            used_w[i] = used_a[j]
    for j, i in base_sec_a.items():
        if j not in used_a and i in used_w:
            pairs[used_w[i]]["secondary_app"].append(aframes[j]["id"])
            used_a[j] = used_w[i]

    unmatched_w, unmatched_a = [], []
    for i, w in enumerate(wframes):
        if i in used_w:
            continue
        j_best = max(range(len(aframes)), key=lambda j: sim[(i, j)], default=None)
        sc = sim.get((i, j_best), 0) if j_best is not None else 0
        if j_best is not None and sc >= 0.72 and j_best in used_a:
            pairs[used_a[j_best]]["secondary_web"].append(w["id"])
        else:
            unmatched_w.append({"id": w["id"], "closest": aframes[j_best]["id"] if j_best is not None and sc >= 0.35 else None,
                                "closest_score": round(min(1.0, sc), 2)})
    for j, a in enumerate(aframes):
        if j in used_a:
            continue
        i_best = max(range(len(wframes)), key=lambda i: sim[(i, j)], default=None)
        sc = sim.get((i_best, j), 0) if i_best is not None else 0
        if i_best is not None and sc >= 0.72 and i_best in used_w:
            pairs[used_w[i_best]]["secondary_app"].append(a["id"])
        else:
            unmatched_a.append({"id": a["id"], "closest": wframes[i_best]["id"] if i_best is not None and sc >= 0.35 else None,
                                "closest_score": round(min(1.0, sc), 2)})
    return {"pairs": pairs, "unmatched_web": unmatched_w, "unmatched_app": unmatched_a}


def draft_hint(section_name: str, drafts: list[dict]) -> dict | None:
    """Find a Scratch/draft section that looks like the missing counterpart."""
    topic = section_topic(section_name)[0]
    best, best_sc = None, 0.0
    for d in drafts:
        sc = name_similarity(topic, section_topic(d["name"])[0])
        if sc > best_sc:
            best, best_sc = d, sc
    if best and best_sc >= 0.7:
        return {"id": best["id"], "name": best["name"], "page": best.get("page"), "score": round(best_sc, 2)}
    return None
