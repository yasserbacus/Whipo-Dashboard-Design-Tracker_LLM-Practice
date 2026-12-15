"""Audit checks. Every check returns a list of finding dicts built with `make_finding`."""
from __future__ import annotations

import re

from ..util import compile_all, figma_link, stable_id

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}

# Frames the designer has marked as superseded ("[Old] Seeker Web – …") are left out of every check.
OLD_FRAME_RE = re.compile(r"(?i)^\s*[\[(]\s*(old|deprecated|unused|archived?|do not use)\s*[\])]")

# Words in a component name that mark a version of the same component ("Button Whipo Update").
_VERSION_WORDS = {"update": 1, "updated": 1, "new": 1, "latest": 1, "revamp": 1, "redesign": 1, "redesigned": 1,
                  "old": -1, "legacy": -1, "deprecated": -1, "outdated": -1}

# Coarse control types, used to tell "a different kind of control" from "a different library".
_ROLES = [
    ("checkbox", re.compile(r"(?i)check ?box")),
    ("radio", re.compile(r"(?i)radio")),
    ("toggle", re.compile(r"(?i)toggle|switch")),
    ("tab", re.compile(r"(?i)tabs?|tab ?(item|bar)|top ?tab|segmented")),
    ("chip", re.compile(r"(?i)chip|tags?|pill|badge")),
    ("button", re.compile(r"(?i)button|btn|cta")),
    ("field", re.compile(r"(?i)field|input|select|dropdown|picker|text ?area|search ?bar")),
]

CATEGORY_LABELS = {
    "missing-section": "Missing section",
    "missing-frame": "Missing screen / state",
    "flow-order": "Flow order",
    "copy": "Copy differs",
    "content": "Content gap",
    "placement": "Placement / order",
    "component": "Component mismatch",
    "style": "Style mismatch",
    "consistency": "Inconsistent design choice",
    "rule": "Design rule",
    "deprecated": "Deprecated component",
    "tokens": "Hard-coded values",
    "accessibility": "Accessibility",
    "hygiene": "File hygiene",
}


class Ctx:
    """Everything a check needs: config, frames/sections of all audited pages, history."""

    def __init__(self, cfg, snapshot: dict, history: dict | None = None, structure: dict | None = None):
        self.cfg = cfg
        self.file_key = cfg.file_key
        self.snapshot = snapshot
        self.pages = snapshot["pages"]
        self.history = history or {}
        self.structure = structure or snapshot.get("structure") or {}
        self.frames: dict[str, dict] = {}          # live frames (what every check looks at)
        self.all_frames: dict[str, dict] = {}      # including frames marked [Old]
        self.old_frames: list[str] = []
        self.page_of: dict[str, dict] = {}
        self.sections: dict[str, dict] = {}
        self.section_page: dict[str, dict] = {}
        for p in self.pages.values():
            for fid, f in p["frames"].items():
                self.all_frames[fid] = f
                self.page_of[fid] = p
                if OLD_FRAME_RE.search(f["name"]):
                    self.old_frames.append(fid)
                else:
                    self.frames[fid] = f
            for s in p["sections"]:
                self.sections[s["id"]] = s
                self.section_page[s["id"]] = p
        self.ignore_text = compile_all(cfg.get_path("compare.ignore_text_patterns", []))
        self.ignore_props = compile_all(cfg.get_path("compare.ignore_variant_props", []))
        self.state_props = compile_all(cfg.get_path("compare.state_variant_props", [
            r"(?i)state", r"(?i)select", r"(?i)check", r"(?i)active", r"(?i)disabl", r"(?i)enabl", r"(?i)hover",
            r"(?i)press", r"(?i)focus", r"(?i)current", r"(?i)open", r"(?i)expand", r"(?i)filled", r"(?i)error",
            r"(?i)^on$", r"(?i)toggle", r"(?i)value"]))
        self.status_fam = re.compile(cfg.get_path("compare.status_families", "(?i)chip|badge|tag|pill|status"))
        self.consistency_fam = re.compile(cfg.get_path("compare.consistency_families", "(?i)chip|badge|button"))
        self.interactive_fam = re.compile(cfg.get_path("compare.interactive_families", "(?i)button"))
        self.color_th = cfg.get_path("compare.color_distance_threshold", 40)
        self.equiv = {}
        for group in cfg.get_path("compare.component_equivalents", []) or []:
            canon = group[0].lower()
            for name in group:
                self.equiv[name.lower()] = canon
        token_hexes = {}
        for p in self.pages.values():
            token_hexes.update(p.get("token_hexes") or {})
        self.token_hexes = token_hexes

    # -- helpers -----------------------------------------------------------------
    def canon_family(self, fam: str | None) -> str:
        if not fam:
            return ""
        f = fam.strip().lower()
        base = re.split(r"[/=,]", f)[0].strip()
        for key in (f, base):
            if key in self.equiv:
                return self.equiv[key]
        return f

    @staticmethod
    def comp_leaf(fam: str | None) -> str:
        """'Create Service / Summary Row' -> 'summary row' (the library folder is dropped)."""
        if not fam:
            return ""
        leaf = re.split(r"\s*/\s*", fam.strip())[-1]
        return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", leaf)).strip().lower()

    @classmethod
    def comp_base(cls, fam: str | None) -> tuple[str, int]:
        """('button whipo', 1) for 'Button Whipo Update': the name without version words, and the version rank."""
        ws = re.findall(r"[a-z0-9]+", cls.comp_leaf(fam))
        rank, keep = 0, []
        for w in ws:
            m = re.fullmatch(r"v(\d+)", w)
            if m:
                rank = max(rank, int(m.group(1)))
            elif w in _VERSION_WORDS:
                rank = _VERSION_WORDS[w] if rank == 0 else max(rank, _VERSION_WORDS[w])
            else:
                keep.append(w)
        return " ".join(keep), rank

    @classmethod
    def comp_role(cls, fam: str | None) -> str | None:
        leaf = cls.comp_leaf(fam)
        for role, rx in _ROLES:
            if rx.search(leaf):
                return role
        return None

    def variant_diff(self, a: dict | None, b: dict | None) -> list[tuple[str, str, str]]:
        a, b = a or {}, b or {}
        out = []
        for k in sorted(set(a) | set(b)):
            if any(p.search(k) for p in self.ignore_props):
                continue
            if a.get(k) != b.get(k) and k in a and k in b:
                out.append((k, a.get(k), b.get(k)))
        return out

    def is_state_prop(self, k: str) -> bool:
        return any(p.search(k) for p in self.ignore_props) or any(p.search(k) for p in self.state_props)

    def is_data_text(self, t: str) -> bool:
        return any(p.search(t) for p in self.ignore_text)

    def ref(self, fid: str) -> dict:
        f = self.all_frames[fid]
        p = self.page_of[fid]
        return {"id": fid, "name": f["name"], "page": p["key"], "platform": p["platform"], "side": p["side"],
                "section": " › ".join(f["sec_path"]), "link": figma_link(self.file_key, fid)}

    def section_ref(self, sid: str) -> dict:
        s = self.sections[sid]
        p = self.section_page[sid]
        return {"id": sid, "name": s["name"], "page": p["key"], "platform": p["platform"], "side": p["side"],
                "section": " › ".join(s["path"]), "link": figma_link(self.file_key, sid),
                "frames": len(s["frames"])}


def make_finding(category: str, severity: str, title: str, detail: str = "", *, key=None, side=None,
                 platforms=None, refs=None, items=None, group=None, rule=None, latest=None, extra=None) -> dict:
    refs = refs or []
    fid = stable_id(category, key if key is not None else title, sorted(r["id"] for r in refs))
    f = {"id": fid, "category": category, "severity": severity, "title": title, "detail": detail,
         "side": side or (refs[0]["side"] if refs else None),
         "platforms": sorted(set(platforms or [r["platform"] for r in refs])),
         "pages": sorted({r["page"] for r in refs}), "refs": refs, "items": items or [],
         "group": group, "rule": rule, "latest": latest}
    if extra:
        f.update(extra)
    return f
