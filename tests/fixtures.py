"""Synthetic Figma REST payloads with known problems, for tests (no network)."""
from __future__ import annotations

import copy
import datetime as dt

_n = [1000]


def _id():
    _n[0] += 1
    return f"9:{_n[0]}"


def rgb(h):
    h = h.lstrip("#")
    return {"r": int(h[0:2], 16) / 255, "g": int(h[2:4], 16) / 255, "b": int(h[4:6], 16) / 255, "a": 1}


def text(chars, x=0, y=0, color="#111111", fs=14, fw=400, style=None, id=None):
    n = {"id": id or _id(), "type": "TEXT", "name": chars[:30], "characters": chars,
         "absoluteBoundingBox": {"x": x, "y": y, "width": 120, "height": 20},
         "style": {"fontFamily": "Inter", "fontWeight": fw, "fontSize": fs},
         "fills": [{"type": "SOLID", "color": rgb(color)}]}
    if style:
        n["styles"] = {"text": style}
    return n


def box(name, x, y, w, h, children, fill=None, type="FRAME", id=None, bound=False):
    n = {"id": id or _id(), "type": type, "name": name, "children": children,
         "absoluteBoundingBox": {"x": x, "y": y, "width": w, "height": h}, "fills": []}
    if fill:
        p = {"type": "SOLID", "color": rgb(fill)}
        if bound:
            p["boundVariables"] = {"color": {"type": "VARIABLE_ALIAS", "id": "VariableID:1/1"}}
        n["fills"] = [p]
    return n


def inst(name, comp_id, x, y, w, h, children, variant=None, fill=None):
    n = box(name, x, y, w, h, children, fill=fill, type="INSTANCE")
    n["componentId"] = comp_id
    n["componentProperties"] = {k: {"type": "VARIANT", "value": v} for k, v in (variant or {}).items()}
    return n


COMPONENTS = {
    "c:chip-paid": {"key": "k1", "name": "Status=Paid", "componentSetId": "s:chip"},
    "c:chip-pending": {"key": "k2", "name": "Status=Pending", "componentSetId": "s:chip"},
    "c:chip-success": {"key": "k3", "name": "Status=Success", "componentSetId": "s:chip"},
    "c:btn": {"key": "k4", "name": "Type=Primary", "componentSetId": "s:btn"},
    "c:nav": {"key": "k5", "name": "side-nav"},
    "c:oldbadge": {"key": "k6", "name": "badge (old)"},
}
SETS = {"s:chip": {"key": "ks1", "name": "status-chip"}, "s:btn": {"key": "ks2", "name": "button"}}
STYLES = {"S:body": {"name": "Body/Regular", "styleType": "TEXT"}}


def chip(label, status, x, y, fill="#E6F4EA", color="#0A7A2F"):
    return inst("status-chip", f"c:chip-{status.lower()}", x, y, 80, 24,
                [text(label, x + 8, y + 4, color=color)], {"Status": status}, fill=fill)


def button(label, x, y, h=44):
    return inst("button", "c:btn", x, y, 160, h, [text(label, x + 16, y + 12, color="#FFFFFF")],
                {"Type": "Primary"}, fill="#1C64F2")


def section(name, children, x=0, y=0, id=None):
    return box(name, x, y, 9000, 3000, children, type="SECTION", id=id)


def canvas(id, name, children):
    return {"id": id, "type": "CANVAS", "name": name, "children": children,
            "backgroundColor": {"r": 0.96, "g": 0.96, "b": 0.96, "a": 1}}


def provider_web():
    nav = inst("side-nav", "c:nav", 0, 0, 272, 1024, [text("My bookings", 20, 100), text("Payouts", 20, 140)])
    f1 = box("Payouts – Booking transactions", 0, 0, 1440, 1024, [
        nav,
        text("Booking transactions", 300, 40, fs=24, fw=700),
        text("Total earnings", 300, 100),
        text("₱1,200.00", 300, 130),
        chip("Paid", "Paid", 300, 200),
        button("Request payout", 1200, 40),
        box("Frame 12", 300, 400, 200, 100, []), box("Frame 13", 300, 500, 200, 100, []),
        box("Frame 14", 300, 600, 200, 100, []), box("Frame 15", 300, 700, 200, 100, []),
        box("Frame 16", 300, 800, 200, 100, []),
        box("card", 300, 300, 400, 80, [text("Light grey text", 310, 310, color="#BBBBBB")], fill="#FFFFFF"),
    ], fill="#FFFFFF", id="10:1")
    f2 = box("Payouts – Request payout (errors)", 1600, 0, 1440, 1024, [
        nav, text("Enter an amount to continue", 300, 100), button("Request payout", 300, 300),
        text("Payouts are sent within 3 banking days after approval.", 300, 360),
    ], fill="#FFFFFF", id="10:2")
    f3 = box("Payouts – No earnings yet (new provider)", 3200, 0, 1440, 1024, [
        nav, text("No earnings yet", 300, 100)], fill="#FFFFFF", id="10:3")
    s1 = section("Provider Center | Payouts", [text("Payouts (Dec 7)", 0, -60), f1, f2, f3], id="20:1")
    a1 = box("Analytics – Overview", 0, 0, 1440, 1024, [nav, text("Analytics", 300, 40)], fill="#FFFFFF", id="10:4")
    s2 = section("Provider Center | Analytics", [a1], y=4000, id="20:2")
    b1 = box("My bookings – Requests", 0, 0, 1440, 1024, [
        nav, text("Requests", 300, 40, fs=24), chip("Confirmed", "Success", 300, 100),
        text("Pay by Dec 7, 10:00 AM", 300, 140), text("Manage at WHIPO", 300, 180),
    ], fill="#FFFFFF", id="10:5")
    b2 = box("My bookings – Confirmed", 1600, 0, 1440, 1024, [
        nav, chip("Confirmed", "Success", 300, 100), text("Whipo protects your payout", 300, 140)],
        fill="#FFFFFF", id="10:6")
    b3 = box("My bookings – Completed", 3200, 0, 1440, 1024, [
        nav, chip("Confirmed", "Success", 300, 100), text("Whipo keeps your fee", 300, 140),
        text("See Whipo policy", 300, 170)], fill="#FFFFFF", id="10:7")
    s3 = section("Provider Center | My bookings (split view)", [b1, b2, b3], y=8000, id="20:3")
    return canvas("1:1", "Provider - Web", [s1, s2, s3])


def provider_app(extra_text=False):
    f1_children = [
        text("Booking transactions", 20, 40, fs=20, fw=700),
        text("Total earnigns", 20, 100),
        text("₱950.00", 20, 130),
        chip("Paid", "Pending", 20, 200, fill="#FFF4E5", color="#B45309"),
        button("Request Payout", 20, 700, h=36),
        text("Withdraw anytime", 20, 300),
    ]
    if extra_text:
        f1_children.append(text("New: instant payouts", 20, 340))
    f1 = box("App – Payouts – Booking transactions", 0, 0, 360, 800, f1_children, fill="#FFFFFF", id="11:1")
    f2 = box("App – Payouts – Request payout (errors)", 500, 0, 360, 800, [
        text("Enter amount to continue", 20, 100), button("Request payout", 20, 700),
        text("Payouts are sent within 3 banking days after approval.", 20, 400)], fill="#FFFFFF", id="11:2")
    s1 = section("App | Payouts", [text("Payouts: mobile, matches web Payouts (Nov 25)", 0, -60), f1, f2], id="21:1")
    b1 = box("App – My bookings – Requests", 0, 0, 360, 800, [
        text("Requests", 20, 40), text("Confirmed", 20, 100, color="#0A7A2F"),
        text("Pay by Dec 7, 10:00 AM", 20, 140)], fill="#FFFFFF", id="11:5")
    s2 = section("App | Updates · My bookings (Requests, Confirmed)", [b1], y=2000, id="21:2")
    return canvas("1:2", "App – Provider", [s1, s2])


def seeker_web():
    c1 = box("Cart – Default", 0, 0, 1440, 1024, [text("Your cart", 300, 40), text("My purchases", 300, 80),
                                                  inst("badge", "c:oldbadge", 300, 120, 60, 20, [text("New", 300, 120)])],
             fill="#FFFFFF", id="12:1")
    return canvas("1:3", "Seeker - Web", [section("Seeker Web | Cart", [c1], id="22:1")])


def seeker_app():
    c1 = box("App – Cart – Default", 0, 0, 360, 800, [text("Your cart", 20, 40), text("My bookings", 20, 80)],
             fill="#FFFFFF", id="13:1")
    fav = box("App – Favorites – Empty", 500, 0, 360, 800, [text("No favorites yet", 20, 40)], fill="#FFFFFF", id="13:2")
    return canvas("1:4", "App - Seeker", [section("App | Cart", [c1], id="23:1"),
                                                 section("App | Favorites", [fav], y=2000, id="23:2")])


def page_payload(doc):
    return {"document": doc, "components": copy.deepcopy(COMPONENTS), "componentSets": copy.deepcopy(SETS),
            "styles": copy.deepcopy(STYLES)}


def _find_node(n, nid):
    if n.get("id") == nid:
        return n
    for c in n.get("children") or []:
        hit = _find_node(c, nid)
        if hit:
            return hit
    return None


def structure_tree(pages):
    def strip(n, depth):
        m = {k: v for k, v in n.items() if k != "children"}
        if depth > 0 and n.get("children"):
            m["children"] = [strip(c, depth - 1) for c in n["children"]]
        return m
    scratch = canvas("1:5", "Scratch", [section("Provider Center | Analytics (draft)", [], id="30:1")])
    return {"name": "Design file (test)", "version": "v1", "lastModified": "2026-12-07T00:00:00Z",
            "document": {"id": "0:0", "type": "DOCUMENT", "children": [strip(p, 3) for p in pages] + [scratch]}}


# The designer edit is stamped "now" so it always falls after the first snapshot, whatever today is.
V2_AT = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

COMMENTS = [
    {"id": "c1", "parent_id": "", "user": {"handle": "Client Reviewer"}, "created_at": "2026-11-20T02:00:00Z",
     "resolved_at": None, "message": "Can we align the payout copy with web?", "client_meta": {"node_id": "11:1"}},
    {"id": "c2", "parent_id": "c1", "user": {"handle": "Design Team"},
     "created_at": "2026-11-21T02:00:00Z", "resolved_at": None, "message": "Done!", "client_meta": None},
    {"id": "c3", "parent_id": "", "user": {"handle": "Client Reviewer"}, "created_at": "2026-11-10T02:00:00Z",
     "resolved_at": None, "message": "The requests list needs an empty state", "client_meta": {"node_id": "10:5"}},
    {"id": "c4", "parent_id": "", "user": {"handle": "Someone New"}, "created_at": "2026-12-01T02:00:00Z",
     "resolved_at": "2026-12-02T02:00:00Z", "message": "Fixed spacing", "client_meta": {"x": 10, "y": 10}},
]

VERSIONS = [
    {"id": "v2", "created_at": V2_AT, "label": "Payout copy", "description": "instant payouts",
     "user": {"handle": "Design Team"}},
    {"id": "v1", "created_at": "2026-12-07T00:00:00Z", "label": None, "description": None,
     "user": {"handle": "Design Team"}},
]


class FakeClient:
    """Stands in for FigmaClient. `version` switches the provider app page to a modified design."""
    version = "v1"

    def __init__(self, *a, **k):
        self.calls = 0

    def _pages(self):
        return {"1:1": provider_web(), "1:2": provider_app(extra_text=FakeClient.version == "v2"),
                "1:3": seeker_web(), "1:4": seeker_app()}

    def file_meta(self, key):
        self.calls += 1
        lm = V2_AT if FakeClient.version == "v2" else "2026-12-07T00:00:00Z"
        return {"file": {"name": "Design file (test)", "version": FakeClient.version, "last_touched_at": lm}}

    def file_tree(self, key, depth):
        self.calls += 1
        return structure_tree(list(self._pages().values()))

    def nodes(self, key, ids, version=None):
        self.calls += 1
        pages = self._pages()
        out = {}
        for i in ids:
            if i in pages:
                out[i] = page_payload(pages[i])
                continue
            for pg in pages.values():                      # a section or frame inside a page
                hit = _find_node(pg, i)
                if hit:
                    out[i] = page_payload(hit)
                    break
        return {"nodes": out}

    def comments(self, key):
        self.calls += 1
        return copy.deepcopy(COMMENTS)

    def versions(self, key, pages=2):
        self.calls += 1
        return copy.deepcopy(VERSIONS if FakeClient.version == "v2" else VERSIONS[1:])
