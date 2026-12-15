"""Turn raw Figma node JSON into a compact, comparison-ready model.

Only what the checks need is kept (texts, component instances, variants, colours,
token usage, structure), so snapshots stay small and runs can be repeated offline.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys

from .util import clean, compile_all, any_match, dates_in, rgba_to_hex

sys.setrecursionlimit(20000)

SCREEN_TYPES = {"FRAME", "COMPONENT", "COMPONENT_SET", "INSTANCE"}
BG_TYPES = {"FRAME", "INSTANCE", "COMPONENT", "COMPONENT_SET", "SECTION"}
DEFAULT_NAME = re.compile(r"^(Frame|Group|Auto layout|Container)\s*\d+$")


def _solid_fill(node: dict, min_alpha: float = 0.0) -> tuple[str | None, dict | None]:
    for p in node.get("fills") or []:
        if p.get("type") != "SOLID" or p.get("visible") is False:
            continue
        alpha = (p.get("color") or {}).get("a", 1) * p.get("opacity", 1)
        if alpha < min_alpha:
            continue
        return rgba_to_hex(p.get("color")), p
    return None, None


def _box(node: dict) -> dict:
    return node.get("absoluteBoundingBox") or node.get("absoluteRenderBounds") or {"x": 0, "y": 0, "width": 0, "height": 0}


class PageExtractor:
    def __init__(self, page_cfg: dict, cfg, components: dict, component_sets: dict, styles: dict):
        self.page_cfg = page_cfg
        self.components = dict(components or {})
        self.component_sets = dict(component_sets or {})
        self.styles = dict(styles or {})
        self.chrome = compile_all(cfg.get_path("compare.chrome_patterns", []))
        self.min_w = cfg.get_path("pairing.min_screen_width", 280)
        self.min_h = cfg.get_path("pairing.min_screen_height", 300)
        self.sections: list[dict] = []
        self.frames: dict[str, dict] = {}
        self.token_hexes: dict[str, str] = {}
        self.component_names: dict[str, dict] = {}

    # -- component helpers ---------------------------------------------------
    def _component_info(self, node: dict) -> tuple[str, str, dict]:
        cid = node.get("componentId") or ""
        comp = self.components.get(cid) or {}
        comp_name = clean(comp.get("name") or node.get("name") or "")
        set_id = comp.get("componentSetId")
        fam = clean((self.component_sets.get(set_id) or {}).get("name") or "") if set_id else ""
        if not fam:
            fam = comp_name.split(",")[0].split("=")[0] if "=" in comp_name else comp_name
        variant = {}
        for k, v in (node.get("componentProperties") or {}).items():
            if (v or {}).get("type") == "VARIANT":
                variant[k.split("#")[0]] = str(v.get("value"))
        if not variant and "=" in comp_name:
            for part in comp_name.split(","):
                if "=" in part:
                    a, b = part.split("=", 1)
                    variant[a.strip()] = b.strip()
        if cid and cid not in self.component_names:
            self.component_names[cid] = {"name": comp_name, "family": fam, "key": comp.get("key"),
                                         "remote": comp.get("remote", False)}
        return fam, comp_name, variant

    def _token_for(self, node: dict, paint: dict | None) -> str | None:
        if paint and (paint.get("boundVariables") or {}).get("color"):
            return (paint["boundVariables"]["color"] or {}).get("id") or "variable"
        if (node.get("boundVariables") or {}).get("fills"):
            return "variable"
        sid = (node.get("styles") or {}).get("fill")
        if sid:
            return clean((self.styles.get(sid) or {}).get("name") or sid)
        return None

    # -- traversal -------------------------------------------------------------
    def run(self, canvas: dict) -> dict:
        self.begin(canvas)
        self.feed(canvas.get("children") or [])
        return self.finish()

    # begin / feed / finish let a page be built one section batch at a time, so the raw
    # API payload of a large page never has to sit in memory all at once.
    def begin(self, canvas: dict, bg: str | None = None) -> None:
        self._canvas = {"id": canvas.get("id"), "name": canvas.get("name")}
        self._bg = bg or rgba_to_hex(canvas.get("backgroundColor")) or "#FFFFFF"
        self._loose = {"id": f"{canvas.get('id')}::loose", "name": "(outside sections)", "parent": None,
                       "path": ["(outside sections)"], "notes": [], "dates": [], "frames": [], "updated": False}

    def feed(self, children: list, components: dict | None = None, component_sets: dict | None = None,
             styles: dict | None = None) -> None:
        self.components.update(components or {})
        self.component_sets.update(component_sets or {})
        self.styles.update(styles or {})
        for child in children:
            if child.get("visible") is False:
                continue
            t = child.get("type")
            if t == "SECTION":
                self._section(child, None, [], self._bg)
            elif t in SCREEN_TYPES and self._is_screen(child):
                self._frame(child, self._loose, self._bg)

    def finish(self) -> dict:
        if self._loose["frames"]:
            self.sections.append(self._loose)
        self._order_sections()
        return {
            "key": self.page_cfg["key"], "id": self._canvas["id"], "name": clean(self._canvas["name"]),
            "side": self.page_cfg["side"], "platform": self.page_cfg["platform"],
            "sections": self.sections, "frames": self.frames, "token_hexes": self.token_hexes,
            "components": self.component_names,
        }

    def _is_screen(self, n: dict) -> bool:
        b = _box(n)
        return b.get("width", 0) >= self.min_w and b.get("height", 0) >= self.min_h

    def _section(self, node: dict, parent: dict | None, path: list[str], bg: str) -> None:
        name = clean(node.get("name"))
        b = _box(node)
        sec_bg, _ = _solid_fill(node, 0.6)
        sec = {"id": node["id"], "name": name, "parent": parent["id"] if parent else None,
               "path": path + [name], "notes": [], "dates": dates_in(name), "frames": [],
               "x": b.get("x", 0), "y": b.get("y", 0), "w": b.get("width", 0), "h": b.get("height", 0),
               "updated": bool(re.search(r"(?i)\bupdates?\b\s*[·:\-–]", name))}
        self.sections.append(sec)
        self._section_children(node.get("children") or [], sec, sec_bg or bg)

    def _section_children(self, children: list, sec: dict, bg: str) -> None:
        for ch in children:
            if ch.get("visible") is False:
                continue
            t = ch.get("type")
            if t == "SECTION":
                self._section(ch, sec, sec["path"], bg)
            elif t in SCREEN_TYPES and self._is_screen(ch):
                self._frame(ch, sec, bg)
            elif t == "GROUP":
                self._section_children(ch.get("children") or [], sec, bg)
            elif t == "TEXT":
                txt = clean(ch.get("characters"))
                if txt:
                    sec["notes"].append(txt[:400])
                    sec["dates"].extend(dates_in(txt))

    def _order_sections(self) -> None:
        for i, s in enumerate(sorted(self.sections, key=lambda s: (s.get("y", 0), s.get("x", 0)))):
            s["order"] = i
        for s in self.sections:
            fr = [self.frames[f] for f in s["frames"]]
            fr.sort(key=lambda f: (round(f["y"] / 300), f["x"]))
            for i, f in enumerate(fr):
                f["order"] = i
            s["frames"] = [f["id"] for f in fr]
            s["dates"] = sorted(set(s["dates"]))

    def _frame(self, node: dict, sec: dict, parent_bg: str) -> None:
        b = _box(node)
        fx, fy = b.get("x", 0), b.get("y", 0)
        bg, _ = _solid_fill(node, 0.6)
        name = clean(node.get("name"))
        frame = {"id": node["id"], "name": name, "section": sec["id"], "sec_path": sec["path"],
                 "x": fx, "y": fy, "w": round(b.get("width", 0)), "h": round(b.get("height", 0)),
                 "bg": bg or parent_bg, "type": node.get("type"), "dates": dates_in(name),
                 "texts": [], "inst": [], "unbound": {}, "unstyled": 0, "text_count": 0,
                 "defnames": [], "defname_count": 0, "layers": set()}
        self._order = 0
        is_inst = node.get("type") == "INSTANCE"
        top_inst = None
        if is_inst:
            fam, comp, var = self._component_info(node)
            top_inst = {"fam": fam, "comp": comp, "var": var, "name": name, "chrome": False}
        self._walk(node, frame, fx, fy, frame["bg"], [top_inst] if top_inst else [], False, True)
        frame["layers"] = sorted(frame["layers"])[:500]
        frame["hash"] = _frame_hash(frame)
        self.frames[frame["id"]] = frame
        sec["frames"].append(frame["id"])

    def _walk(self, node, frame, fx, fy, bg, inst_stack, chrome, is_root=False):
        for ch in ([] if node.get("type") == "TEXT" else node.get("children") or []):
            if ch.get("visible") is False or ch.get("opacity", 1) == 0:
                continue
            t = ch.get("type")
            in_inst = bool(inst_stack)
            ch_bg = bg
            if t != "TEXT" and ch.get("name"):
                frame["layers"].add(ch["name"])
            if t in BG_TYPES:
                hexv, _ = _solid_fill(ch, 0.6)
                if hexv:
                    ch_bg = hexv
            # colour token usage
            hexv, paint = _solid_fill(ch, 0.01)
            if hexv:
                tok = self._token_for(ch, paint)
                if tok:
                    self.token_hexes.setdefault(hexv, tok)
                elif not in_inst and t not in ("GROUP",):
                    frame["unbound"][hexv] = frame["unbound"].get(hexv, 0) + 1
            # default layer names (only the screen's own structure, not component internals)
            if not in_inst and t in ("FRAME", "GROUP") and DEFAULT_NAME.match(ch.get("name") or ""):
                frame["defname_count"] += 1
                if len(frame["defnames"]) < 5:
                    frame["defnames"].append(ch.get("name"))

            if t == "INSTANCE":
                fam, comp, var = self._component_info(ch)
                lname = clean(ch.get("name"))
                is_chrome = chrome or any_match(self.chrome, fam) or any_match(self.chrome, lname)
                cb = _box(ch)
                if not in_inst:
                    frame["inst"].append({"i": ch["id"], "n": lname, "fam": fam, "comp": comp, "var": var,
                                          "cid": ch.get("componentId"), "w": round(cb.get("width", 0)),
                                          "h": round(cb.get("height", 0)), "chrome": is_chrome})
                self._walk(ch, frame, fx, fy, ch_bg,
                           inst_stack + [{"fam": fam, "comp": comp, "var": var, "name": lname, "chrome": is_chrome}],
                           is_chrome)
                continue
            if t == "TEXT":
                self._text(ch, frame, fx, fy, ch_bg, inst_stack, chrome)
                continue
            if ch.get("children"):
                is_chrome = chrome or (not in_inst and any_match(self.chrome, clean(ch.get("name"))))
                self._walk(ch, frame, fx, fy, ch_bg, inst_stack, is_chrome)

    def _text(self, node, frame, fx, fy, bg, inst_stack, chrome):
        txt = clean(node.get("characters"))
        if not txt:
            return
        st = node.get("style") or {}
        color, paint = _solid_fill(node, 0.01)
        alpha = 1.0
        if paint:
            alpha = (paint.get("color") or {}).get("a", 1) * paint.get("opacity", 1) * node.get("opacity", 1)
        sid = (node.get("styles") or {}).get("text")
        ts = clean((self.styles.get(sid) or {}).get("name") or "") if sid else ""
        b = _box(node)
        inst = inst_stack[-1] if inst_stack else None
        self._order += 1
        item = {"i": node["id"], "t": txt[:600], "x": round(b.get("x", 0) - fx), "y": round(b.get("y", 0) - fy),
                "w": round(b.get("width", 0)), "h": round(b.get("height", 0)),
                "fs": st.get("fontSize"), "fw": st.get("fontWeight"), "ff": st.get("fontFamily"),
                "c": color, "a": round(alpha, 2), "bg": bg, "ts": ts, "o": self._order,
                "chrome": bool(chrome or (inst and inst.get("chrome")))}
        if inst:
            item.update({"fam": inst["fam"], "var": inst["var"], "inst": inst["name"]})
        frame["texts"].append(item)
        frame["text_count"] += 1
        if not inst_stack and not sid:
            frame["unstyled"] += 1


def _frame_hash(frame: dict) -> str:
    sig = [frame["name"], frame["w"], frame["h"],
           [(t["t"], round(t["x"] / 4), round(t["y"] / 4), t.get("fam"), t.get("c")) for t in frame["texts"]],
           sorted([i["fam"], sorted(i["var"].items())] for i in frame["inst"])]
    return hashlib.sha1(json.dumps(sig, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def extract_page(page_cfg: dict, cfg, node_payload: dict) -> dict:
    """node_payload = response['nodes'][page_id] from /files/:key/nodes."""
    ex = PageExtractor(page_cfg, cfg, node_payload.get("components"), node_payload.get("componentSets"),
                       node_payload.get("styles"))
    return ex.run(node_payload["document"])


def merge_section_payloads(page_cfg: dict, cfg, page_stub: dict, payloads) -> dict:
    """Build a page from per-section /nodes responses. `payloads` may be a generator: each
    payload is extracted and dropped before the next one is fetched."""
    ex = PageExtractor(page_cfg, cfg, {}, {}, {})
    ex.begin(page_stub, page_stub.get("bg"))
    for p in payloads:
        ex.feed([p["document"]], p.get("components"), p.get("componentSets"), p.get("styles"))
    return ex.finish()


# ---------------------------------------------------------------------------
# Structure index (from /files/:key?depth=N): node id -> location, for all pages
# ---------------------------------------------------------------------------
def build_structure_index(tree: dict) -> dict:
    index: dict[str, dict] = {}
    pages = []
    doc = (tree or {}).get("document") or {}

    def walk(node, page, sections):
        for ch in node.get("children") or []:
            t = ch.get("type")
            b = ch.get("absoluteBoundingBox") or {}
            entry = {"page_id": page["id"], "page": page["name"], "type": t, "name": clean(ch.get("name")),
                     "sections": [s["name"] for s in sections],
                     "section_id": sections[-1]["id"] if sections else None,
                     "box": [b.get("x", 0), b.get("y", 0), b.get("width", 0), b.get("height", 0)]}
            index[ch["id"]] = entry
            if t == "SECTION":
                page["sections"].append({"id": ch["id"], "name": entry["name"], "parents": entry["sections"]})
                walk(ch, page, sections + [{"id": ch["id"], "name": entry["name"]}])
            elif ch.get("children"):
                walk(ch, page, sections)

    for p in doc.get("children") or []:
        page = {"id": p["id"], "name": clean(p.get("name")), "sections": [],
                "bg": rgba_to_hex(p.get("backgroundColor")) or "#FFFFFF"}
        pages.append(page)
        index[p["id"]] = {"page_id": p["id"], "page": page["name"], "type": "CANVAS", "name": page["name"],
                          "sections": [], "section_id": None, "box": [0, 0, 0, 0]}
        walk(p, page, [])
    return {"pages": pages, "index": index, "name": tree.get("name"), "version": tree.get("version"),
            "lastModified": tree.get("lastModified")}
