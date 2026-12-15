"""Fix prompts: one ready-to-paste prompt per finding or client comment thread, for a Claude session
that has the Figma tools (and ideally the whipo-figma-design skill).

The prompt is built from the audit's own data (exact screen names, node ids, links, web vs app text,
which side is newer, the rule and its source), so nothing in it is made up. The local LLM contributes
only what it was asked for and is labelled as such: the plain-English rewrite of a client thread and
the same/different meaning call on wording pairs.

Prompts are built on request by the dashboard server and are not stored in the report.
"""
from __future__ import annotations

from .util import figma_link, parse_iso

MAX_ITEMS = 15
CATEGORY_NAMES = {
    "missing-section": "missing section", "missing-frame": "missing screen or state", "copy": "copy difference",
    "content": "content on one side only", "component": "component mismatch", "style": "style mismatch",
    "placement": "element order", "flow-order": "flow order", "consistency": "cross-section consistency",
    "deprecated": "deprecated component", "rule": "design rule", "tokens": "tokens / text styles",
    "accessibility": "accessibility", "hygiene": "file hygiene",
}
STATUS_WORDS = {"waiting-on-team": "waiting on the design team", "team-says-done": "the designer says it is done",
                "waiting-on-client": "waiting on the client", "resolved": "resolved"}


def _canvas_id(nid: str | None) -> str | None:
    """'I596:60933;34:1494' (a layer inside an instance) -> '596:60933' (the instance on the canvas)."""
    if not nid:
        return None
    nid = str(nid)
    return nid[1:].split(";")[0] if nid.startswith("I") else nid


def _q(s, n: int = 160) -> str:
    s = " ".join(str(s or "").split())
    return f"“{s[:n] + ('…' if len(s) > n else '')}”"


class _Ctx:
    def __init__(self, cfg, report: dict):
        self.key = cfg.file_key
        self.file = (report.get("file") or {}).get("name") or "the Figma file"
        fin = parse_iso((report.get("run") or {}).get("finished_at"))
        self.when = fin.astimezone().strftime("%b %d, %Y") if fin else "the last run"
        self.devs = [m.get("name") for m in cfg.get("team", []) if m.get("role") == "developer" and m.get("name")]

    def link(self, nid: str | None) -> str:
        return figma_link(self.key, _canvas_id(nid))

    def at(self, name: str, nid: str | None) -> str:
        return f"{_q(name, 110)} ({self.link(nid)})" if nid else _q(name, 110)


def _header(c: _Ctx, task: str, source: str) -> list[str]:
    return [
        f"Task: {task}",
        "",
        "Context",
        "- Product: WHIPO, a services marketplace with a seeker side and a provider side, each with a web and a mobile app design.",
        f"- Figma file: “{c.file}”, https://www.figma.com/design/{c.key} (file key {c.key}).",
        f"- Source: {source}",
        "- If the whipo-figma-design skill is available, follow its workflow and design rules.",
    ]


def _footer(c: _Ctx, steps: list[str], verify: str) -> list[str]:
    devs = ", ".join(c.devs) if c.devs else "the developers"
    out = ["", "What to do", f"1. {verify}"]
    out += [f"{i}. {s}" for i, s in enumerate(steps, start=2)]
    n = len(steps) + 2
    out += [
        f"{n}. Before you change anything in Figma, show me the plan (which frames, what exactly changes) and wait for my OK. "
        "Duplicate a frame before editing it, reuse existing components and variables, and put changes to shared components "
        "or tokens on the Scratch page first.",
        f"{n + 1}. When done, list the frames you changed with their links, and note anything {devs} or the client need to know.",
    ]
    return out


# -- findings ------------------------------------------------------------------------------------
def _items(c: _Ctx, f: dict) -> list[str]:
    cat, out = f["category"], []
    for it in f.get("items") or []:
        g = it.get
        if cat == "copy":
            line = f"- Web says {_q(g('web'))}; app says {_q(g('app'))} ({g('kind')}"
            if g("screens"):
                line += f", in {g('screens')} screen pair{'s' if g('screens') != 1 else ''}"
            line += ")."
            if g("meaning"):
                line += (f" Local LLM check: {'same meaning' if g('meaning') == 'same' else 'DIFFERENT meaning'}"
                         + (f" ({g('note')})" if g("note") else "") + ".")
            line += f" Web layer {c.link(g('web_node'))} · app layer {c.link(g('app_node'))}"
        elif cat == "content":
            line = f"- {_q(g('text'))} appears on {g('side') or 'one side'}" + \
                   (f" ({g('screens')} screens)" if g("screens") else "") + (f": {c.link(g('node'))}" if g("node") else "")
        elif cat == "component":
            line = (f"- {_q(g('text'), 60)}: web uses {g('web')}, app uses {g('app')} ({g('kind')}"
                    + (f", {g('screens')} screens" if g("screens") else "") + f"). Web {c.link(g('web_node'))} · app {c.link(g('app_node'))}")
        elif cat == "style":
            line = (f"- {_q(g('text'), 60)}: {g('diff')}. Web {c.link(g('web_node'))} · app {c.link(g('app_node'))}")
        elif cat == "placement":
            moves = "; ".join(f"{_q(m['text'], 40)} is #{m['web']} on web but #{m['app']} on app" for m in (g("moves") or [])[:5])
            line = f"- {g('screens')}: {g('moved')} shared elements in a different order. {moves or g('examples') or ''}"
        elif cat == "flow-order":
            line = f"- {_q(g('web'), 90)} is step {g('web_step')} on web; its app match {_q(g('app'), 90)} is step {g('app_step')}."
        elif cat == "missing-frame":
            ck = next((k for k in it if k.startswith("closest") and not k.endswith("_node")), None)
            line = f"- {c.at(g('screen'), g('screen_node'))}"
            if g("match") == "variant of a paired screen":
                line += f": a state of a screen that is paired; the other side only has {_q(it.get(ck), 90) if ck else 'the base screen'}"
            elif ck and it.get(ck):
                line += f"; closest on the other side: {c.at(it[ck], it.get(ck + '_node'))} ({g('match') or 'weak'} match)"
        elif cat == "consistency" and g("old component") is not None:
            line = (f"- {g('section')}: {g('screens')} screen(s), {g('instances')} instance(s) of “{g('old component')}”, "
                    f"e.g. {c.at(g('example'), g('example_node'))}")
        elif cat == "consistency":
            line = (f"- {g('role')}: built as {g('treatment')} ({g('count') or ''}) in {g('screens')}"
                    + (f" · {c.link(g('screens_node'))}" if g("screens_node") else ""))
        elif cat == "rule":
            where = g("frame") or g("example") or g("screen") or ""
            found = g("found") or g("form") or ""
            line = f"- {_q(g('text'), 140)}" + (f" (uses {_q(found, 40)})" if found else "") + (f" on {_q(where, 90)}" if where else "")
            if g("example_node"):
                line += f": {c.link(g('example_node'))}"
        else:
            parts, node = [], None
            for k, v in it.items():
                if k.endswith("_node") or k in ("node", "fid") or v in (None, "", []):
                    node = node or (v if k.endswith("_node") or k == "node" else None)
                    continue
                parts.append(f"{k}: {v}")
            line = "- " + "; ".join(parts) + (f" ({c.link(node)})" if node else "")
        out.append(line)
    return out


def _steps(f: dict, report: dict) -> list[str]:
    cat, latest = f["category"], f.get("latest")
    other = {"web": "app", "app": "web"}.get(latest or "", "")
    ref = (f"The {latest} side was edited most recently, so it is the reference: change {other} to match it, "
           f"unless the {latest} version is clearly the mistake.") if latest else \
          "Work out which side is the newer design (the audit could not tell) and use it as the reference."
    lacks = f.get("missing_platform")
    has = {"web": "app", "app": "web"}.get(lacks or "", "")
    if cat == "copy":
        return [ref, "Make each pair read the same on web and app. Fix casing, typos and plurals to the correct form. "
                "Pairs the local check marked as DIFFERENT meaning say different things: do not copy one over the other, "
                "list them for me so I can confirm with the client."]
    if cat == "content":
        return [ref, "For each text, decide whether the other platform should show it too. Some content is platform-specific "
                "(step counters, web-only side panels): say which ones you think are intended. Add the rest using that "
                "platform's existing components."]
    if cat == "component":
        return [ref, "Use the same library component and variant for the same element on both platforms. Replace plain or "
                "detached layers with the library component, and older component versions with the current one."]
    if cat == "style":
        return [ref, "Make the colour or weight match using the existing text style or colour variable of the reference side. "
                "Do not hardcode hex values."]
    if cat == "placement":
        return [ref, "Reorder the elements so the reading order matches. If the platform layout needs a different order, "
                "say why instead of changing it."]
    if cat == "flow-order":
        return [ref, "Make the order of the flow's steps the same on both platforms, then check that the screen names and "
                "any step counters still match."]
    if cat == "missing-frame":
        return [f"For each {has} screen listed, decide whether {lacks} needs its own version. If yes, build it from the {has} "
                f"screen with the {lacks} side's existing components and patterns, as a separate frame next to its closest "
                f"{lacks} screen, named like its neighbours. If it is platform-specific, say so and I will mark it intended."]
    if cat == "missing-section":
        hint = f.get("draft_hint")
        return [(f"There may be a draft on the {hint['page']} page: “{hint['name']}”. Check it first. " if hint else "")
                + f"Confirm with me whether {lacks} needs this section at all before designing anything.",
                f"If it does: list the screens and states first (default, empty, loading, error), then build them for {lacks} "
                f"as pairs of the {has} screens, using the {lacks} components."]
    if cat == "consistency":
        return ["Replace the older component with the current one in the listed places (keep the same variant and "
                "properties), or switch the outlier to the treatment most screens use. Leave places where the difference "
                "is intended, and list them."]
    if cat == "rule":
        exp = f.get("expected")
        rule = f.get("rule")
        if rule == "sentence-case":
            return ["Rewrite each label in sentence case: capitalise only the first word and proper nouns "
                    "(Whipo, Quick Consult, Provider Center, GCash …)."]
        return [(f"Change the wording to {_q(exp, 60)} as the rule says. " if exp else "Change each text so it follows the rule. ")
                + "Keep the rest of the sentence and the layout as they are. Legal or quoted text may be an exception: list it instead."]
    if cat == "accessibility":
        return ["Fix it with existing variables and components: text contrast at least 4.5:1 (3:1 for large text), "
                "tap targets at least 44 px high on mobile. If the fix belongs in a shared component, propose it on Scratch."]
    if cat == "tokens":
        return ["Apply the matching text styles or colour variables instead of local values. Do not create new styles."]
    if cat == "deprecated":
        return ["Replace the deprecated components with their current library versions."]
    if cat == "hygiene":
        return ["Tidy the listed items (layer names, old frames) without changing how the screens look."]
    return ["Fix the issue described above."]


def finding_prompt(cfg, report: dict, f: dict) -> str:
    c = _Ctx(cfg, report)
    cat = f["category"]
    refs = f.get("refs") or []
    task = {"missing-section": "Decide on and, if needed, design a missing section",
            "missing-frame": "Add missing screens or states, or confirm they are platform-specific",
            "copy": "Align web and app copy", "rule": "Fix design-rule violations"}.get(cat, f"Fix a {CATEGORY_NAMES.get(cat, cat)} issue")
    lines = _header(c, f"{task}: {f['title']}",
                    f"finding {f['id']} ({CATEGORY_NAMES.get(cat, cat)}, {f['severity']} severity), found by the automated "
                    f"WHIPO design audit on {c.when}. Treat it as a lead to check, not as a fact.")
    if refs:
        lines += ["", "Where"]
        for r in refs[:8]:
            sec, name = r.get("section") or "", r.get("name") or ""
            label = f"{sec} › {name}" if sec and name and name != sec and not sec.endswith(name) else (sec or name)
            lines.append(f"- {r.get('platform', '').capitalize()} · {label}: {r.get('link') or c.link(r.get('id'))}")
        if len(refs) > 8:
            lines.append(f"- and {len(refs) - 8} more")
    lines += ["", "What the audit found", f["detail"]]
    items = _items(c, f)
    if items:
        lines += [""] + items[:MAX_ITEMS]
        if len(items) > MAX_ITEMS:
            lines.append(f"- and {len(items) - MAX_ITEMS} more like these (in the audit dashboard).")
    verify = ("Open the screens above (get_metadata and get_screenshot on the node ids) and check that the problem is real "
              "in the current file. If it is intended or already fixed, stop and tell me; I will mark it in the dashboard.")
    lines += _footer(c, _steps(f, report), verify)
    return "\n".join(lines)


# -- client comment threads ------------------------------------------------------------------------
def thread_prompt(cfg, report: dict, t: dict) -> str:
    c = _Ctx(cfg, report)
    loc = t.get("location") or {}
    where = " › ".join(x for x in (loc.get("page"), loc.get("section"), loc.get("frame")) if x) or "an unknown place"
    lines = _header(c, f"Address client feedback on {_q(loc.get('frame') or loc.get('section') or 'a screen', 90)}",
                    f"a Figma comment thread (id {t['id']}), as listed by the WHIPO design audit on {c.when}.")
    lines += ["", "Where", f"- {where}" + (f": {t['node_link']}" if t.get("node_link") else ""),
              f"- Comment thread: {t.get('link')}",
              f"- Status: {STATUS_WORDS.get(t.get('status'), t.get('status'))}"
              + (f", no reply for {t['idle_days']} days" if t.get("idle_days") else "")]
    lines += ["", "Thread (verbatim; may be in Tagalog or Taglish)"]
    for m in (t.get("messages") or [])[-10:]:
        lines.append(f"- {m['author']} ({m['role']}, {str(m.get('at') or '')[:10]}): {_q(m['message'], 600)}")
    s = t.get("summary") or {}
    if s.get("rephrased"):
        lines += ["", "Plain-English reading by a small local model (may be wrong; the thread above is the source):",
                  f"- Ask: {s['rephrased']}"] + ([f"- Suggested next step: {s['next']}"] if s.get("next") else [])
    verify = ("Read the thread and look at the frame (get_screenshot on the node id). Work out exactly what the client "
              "wants. If it is unclear or contradicts another decision, draft a short question for the client instead "
              "of changing the design.")
    steps = ["If the change affects the matching screen on the other platform (web or app), include it in the plan.",
             "Draft a short reply for the Figma thread saying what changed. I will post it myself."]
    lines += _footer(c, steps, verify)
    return "\n".join(lines)


def build(cfg, report: dict, item_id: str) -> str | None:
    for f in report.get("findings") or []:
        if f["id"] == item_id:
            return finding_prompt(cfg, report, f)
    for t in report.get("comments") or []:
        if t["id"] == item_id:
            return thread_prompt(cfg, report, t)
    return None
