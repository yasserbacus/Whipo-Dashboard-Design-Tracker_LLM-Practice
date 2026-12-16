"""One audit run: fetch (or reuse cache) → extract → compare → report."""
from __future__ import annotations

import datetime as dt
import gc
import time
import traceback

from . import changes as changes_mod
from . import report as report_mod
from .checks import OLD_FRAME_RE, Ctx, consistency, pairs, quality, rules
from .comments import build_threads, Roster
from .extract import build_structure_index, extract_page, merge_section_payloads
from .figma_client import FigmaClient, FigmaError, RateLimited
from .llm import LocalLLM
from .store import Store
from .util import now_iso, parse_iso


def _resolve_page_id(pc: dict, structure: dict | None) -> str:
    if not structure:
        return pc["id"]
    pages = structure.get("pages") or []
    if any(p["id"] == pc["id"] for p in pages):
        return pc["id"]
    norm = lambda s: s.replace("–", "-").replace("—", "-").strip().casefold()
    for p in pages:
        if norm(p["name"]) == norm(pc.get("name", "")):
            return p["id"]
    raise FigmaError(404, f"Page '{pc.get('name')}' ({pc['id']}) not found in the file", "structure")


def fetch_snapshot(client: FigmaClient, cfg, version_info: dict, log, version: str | None = None) -> dict:
    """Fetch the configured pages. Large pages are fetched a few sections at a time (planned from the
    shallow structure index) and each batch is extracted and freed before the next request, which keeps
    peak memory low; small pages come in one request."""
    key = cfg.file_key
    depth = cfg.get_path("figma.structure_depth", 3)
    strategy = cfg.get_path("figma.fetch_strategy", "auto")      # auto | page | section
    budget = max(20, cfg.get_path("figma.max_nodes_per_request", 200))
    structure = None
    if depth:
        log(f"  fetching file structure (depth {depth})")
        structure = build_structure_index(client.file_tree(key, depth) if not version
                                          else client._get(f"/files/{key}", {"depth": depth, "version": version}))
    out_pages = {}
    for pc in cfg.pages:
        pid = _resolve_page_id(pc, structure)
        t0 = time.time()
        batches = _plan_batches(structure, pid, budget) if structure else None
        by_sections = bool(batches) and (strategy == "section" or (strategy == "auto" and len(batches) > 1))
        page = None
        if not by_sections:
            log(f"  fetching page {pc['name']} ({pid})")
            try:
                payload = (client.nodes(key, [pid], version).get("nodes") or {}).get(pid)
                if not payload:
                    raise FigmaError(404, f"page {pid} returned no data", "nodes")
                page = extract_page(pc, cfg, payload)
                del payload
            except RateLimited:
                raise
            except FigmaError as e:
                if e.status in (401, 403, 404) or not batches:
                    raise
                log(f"  page request failed ({e.status}); fetching section by section")
                batches = _plan_batches(structure, pid, max(20, budget // 4))
        if page is None:
            log(f"  fetching page {pc['name']} ({pid}) in {len(batches)} parts")
            page = _fetch_by_sections(client, cfg, pc, pid, structure, batches, version)
        gc.collect()
        log(f"    {len(page['sections'])} sections, {len(page['frames'])} screens ({time.time() - t0:.0f}s)")
        out_pages[pc["key"]] = page
    trimmed = None
    if structure:
        trimmed = {"pages": structure["pages"], "index": structure["index"]}
    return {"taken_at": now_iso(), "version": version or version_info.get("version"),
            "last_modified": version_info.get("last_modified"), "file_name": version_info.get("name"),
            "pages": out_pages, "structure": trimmed}


def _plan_batches(structure: dict, pid: str, budget: int) -> list[list[str]]:
    """Group a page's top-level children into requests of about `budget` known nodes each."""
    index = structure["index"]
    top = [(nid, e) for nid, e in index.items() if e["page_id"] == pid and e["type"] != "CANVAS" and not e["sections"]]
    weight = {nid: 1 for nid, _ in top}
    by_name = {e["name"]: nid for nid, e in top if e["type"] == "SECTION"}
    for e in index.values():
        if e["page_id"] == pid and e["sections"]:
            nid = by_name.get(e["sections"][0])
            if nid:
                weight[nid] += 1
    batches, cur, size = [], [], 0
    for nid, _ in top:
        w = weight[nid]
        if cur and size + w > budget:
            batches.append(cur)
            cur, size = [], 0
        cur.append(nid)
        size += w
    if cur:
        batches.append(cur)
    return batches


def _fetch_by_sections(client, cfg, pc, pid, structure, batches, version) -> dict:
    def payloads():
        for batch in batches:
            data = client.nodes(cfg.file_key, batch, version).get("nodes") or {}
            for nid in batch:
                v = data.pop(nid, None)
                if v:
                    yield v
            del data
    page_meta = next((p for p in structure["pages"] if p["id"] == pid), {})
    stub = {"id": pid, "name": page_meta.get("name") or pc["name"], "type": "CANVAS", "bg": page_meta.get("bg")}
    return merge_section_payloads(pc, cfg, stub, payloads())


def _version_info(client: FigmaClient, cfg, log) -> dict:
    try:
        meta = client.file_meta(cfg.file_key).get("file") or {}
        return {"version": meta.get("version"), "last_modified": meta.get("last_touched_at"), "name": meta.get("name")}
    except RateLimited:
        raise
    except FigmaError as e:
        log(f"  /meta not available ({e.status}); using version history instead")
        vs = client.versions(cfg.file_key, pages=1)
        v = vs[0] if vs else {}
        return {"version": v.get("id"), "last_modified": v.get("created_at"), "name": None}


def run(cfg, *, offline: bool = False, force: bool = False, log=print) -> dict:
    store = Store(cfg.data_dir)
    state = store.state()
    started = now_iso()
    run_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    warnings, mode, fetched = [], "offline" if offline else "live", False
    if not cfg.get("_rules"):
        warnings.append(f"No design rules loaded: add {cfg.get_path('rules.file', 'rules/design_rules.toml')} "
                        "(copy rules/design_rules.example.toml). Rule checks are skipped.")
    snapshot = comments = versions = None
    api_calls = 0
    prev_name = state.get("last_snapshot")

    if not offline:
        try:
            client = FigmaClient(cfg.token, timeout=cfg.get_path("figma.request_timeout_s", 300),
                                 max_wait=cfg.get_path("figma.max_rate_limit_wait_s", 120), log=log)
            log("Checking Figma for changes…")
            vinfo = _version_info(client, cfg, log)
            marker = vinfo.get("version") or vinfo.get("last_modified")
            if not force and prev_name and marker and state.get("last_marker") == marker:
                snapshot = store.load_snapshot(prev_name)
                if snapshot:
                    log(f"  no design changes since last run (version {vinfo.get('version')}); reusing snapshot")
            if snapshot is None:
                snapshot = fetch_snapshot(client, cfg, vinfo, log)
                fetched = True
            log("  fetching comments and version history")
            comments = client.comments(cfg.file_key)
            store.write_json("cache/comments.json", comments)
            try:
                versions = client.versions(cfg.file_key, cfg.get_path("figma.version_history_pages", 2))
                store.write_json("cache/versions.json", versions)
            except FigmaError as e:
                warnings.append(f"Version history unavailable ({e}); changes are not attributed this run.")
            api_calls = client.calls
        except RateLimited as e:
            until = dt.datetime.now() + dt.timedelta(seconds=e.retry_after)
            warnings.append(f"Figma rate limit reached; it asked to wait {e.retry_after}s "
                            f"(until about {until:%b %d %H:%M}). Showing the last saved data.")
            mode = "cached"
        except FigmaError as e:
            warnings.append(str(e))
            mode = "cached"
        except Exception as e:
            warnings.append(f"Unexpected error while fetching: {e}")
            log(traceback.format_exc())
            mode = "cached"

    if snapshot is None:
        names = store.list_snapshots()
        name = prev_name if prev_name in names else (names[-1] if names else None)
        snapshot = store.load_snapshot(name) if name else None
    if comments is None:
        comments = store.read_json("cache/comments.json", []) or []
    if versions is None:
        versions = store.read_json("cache/versions.json", []) or []

    run_info = {"id": run_id, "started_at": started, "mode": mode, "fetched": fetched, "warnings": warnings,
                "api_calls": api_calls, "llm": False, "version": snapshot.get("version") if snapshot else None}
    if snapshot is None:
        run_info["finished_at"] = now_iso()
        if not warnings:
            warnings.append("No data yet. Add FIGMA_TOKEN to .env and run the audit.")
        rep = report_mod.empty(run_info, cfg)
        store.save_report(rep, cfg.get_path("storage.keep_reports", 30))
        return rep

    # -- change tracking ---------------------------------------------------------
    changes_log = store.read_json("changes.json", []) or []
    history = store.read_json("frame_history.json", {}) or {}
    if fetched:
        prev = store.load_snapshot(prev_name) if prev_name else None
        name = store.save_snapshot(snapshot, cfg.get_path("storage.keep_snapshots", 20))
        new_changes = changes_mod.diff(prev, snapshot, versions, cfg) if prev else []
        history = changes_mod.update_history(history, snapshot, new_changes, first_run=prev is None)
        if new_changes:
            log(f"  {len(new_changes)} design changes since the previous snapshot")
            known = {c["id"] for c in changes_log}
            changes_log = ([c for c in new_changes if c["id"] not in known] + changes_log)[:800]
            store.write_json("changes.json", changes_log)
        store.write_json("frame_history.json", history)
        state.update({"prev_snapshot": prev_name, "last_snapshot": name, "last_version": snapshot.get("version"),
                      "last_marker": snapshot.get("version") or snapshot.get("last_modified"), "last_fetch": now_iso()})
    state["last_run"] = now_iso()
    store.save_state(state)

    # -- analysis ----------------------------------------------------------------------
    log("Comparing web and app…")
    ctx = Ctx(cfg, snapshot, history)
    findings, groups = pairs.run(ctx)
    findings += consistency.run(ctx)
    findings += rules.run(ctx)
    findings += quality.run(ctx)
    threads = build_threads(comments, cfg, ctx, (snapshot.get("structure") or {}).get("index") or {})

    llm = LocalLLM(cfg, store, log)
    llm_on = llm.available()
    if llm_on:
        # answers cached from earlier runs are applied right away
        llm.rephrase_threads(threads["threads"], apply_only=True)
        llm.judge_copy(findings, apply_only=True)

    # developer tags follow the current roster, so editing [[team]] re-tags older changes too
    roster = Roster(cfg)
    for c in changes_log:
        roles = {a: roster.role(a)[0] for a in c.get("by", [])}
        c["by_roles"] = roles
        c["designer_change"] = (not roles) or any(r == "designer" for r in roles.values())
        # frames moved into an [Old] section (or renamed [Old]) are retired: nothing for developers to build
        c["retired"] = bool(OLD_FRAME_RE.search(c["frame"].get("section") or "") or OLD_FRAME_RE.search(c["frame"].get("name") or ""))
        devs = roster.developers_for(c["page"]) if c["designer_change"] and not c["retired"] else []
        c["tags"] = [{"name": d.get("name"), "tag": d.get("tag") or d.get("name")} for d in devs]

    keep = cfg.get_path("storage.keep_reports", 30)
    previous = store.latest_report()
    run_info["finished_at"] = now_iso()
    run_info["llm"] = f"{llm.model} (working…)" if llm_on else False
    del ctx
    gc.collect()
    rep = report_mod.build(run_info, findings, groups, threads, changes_log, store.triage(),
                           previous, cfg, snapshot)
    store.save_report(rep, keep)

    if llm_on:
        # the dashboard already has this run's report; the LLM only adds to it
        log(f"  asking local LLM ({llm.model}); the report is updated when it finishes")
        t0 = time.time()
        left = llm.rephrase_threads(threads["threads"]) + llm.judge_copy(findings)
        llm.save()
        llm.unload()
        log(f"  local LLM: {llm.used} requests in {time.time() - t0:.0f}s"
            + (f", {left} items left for the next run" if left else ""))
        run_info["llm"] = llm.model + (f" ({left} items queued for the next run)" if left else "")
        rep = report_mod.build(run_info, findings, groups, threads, changes_log, store.triage(),
                               previous, cfg, snapshot)
        store.save_report(rep, keep)
    s = rep["summary"]
    log(f"Done: {s['findings_open']} open findings ({s['new_findings']} new), "
        f"{s['pairs_total']} section pairs, {s['client_comments_unresolved']} unresolved client threads, "
        f"{s['changes_pending_ack']} design changes waiting for developers.")
    return rep


def baseline(cfg, days: int, log=print) -> str:
    """Record a snapshot of the file as it was N days ago, so the next run shows what changed since."""
    store = Store(cfg.data_dir)
    client = FigmaClient(cfg.token, timeout=cfg.get_path("figma.request_timeout_s", 300),
                         max_wait=cfg.get_path("figma.max_rate_limit_wait_s", 120), log=log)
    versions = client.versions(cfg.file_key, pages=max(2, cfg.get_path("figma.version_history_pages", 2)))
    target = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    older = [v for v in versions if (parse_iso(v.get("created_at")) or target) <= target]
    if not older:
        raise FigmaError(404, f"no version older than {days} days in the fetched history", "versions")
    v = older[0]
    log(f"Baseline: version {v['id']} from {v.get('created_at')} by {(v.get('user') or {}).get('handle')}")
    snap = fetch_snapshot(client, cfg, {"version": v["id"], "last_modified": v.get("created_at")}, log, version=v["id"])
    snap["taken_at"] = v.get("created_at") or snap["taken_at"]
    snap["baseline"] = True
    name = store.save_snapshot(snap, cfg.get_path("storage.keep_snapshots", 20))
    state = store.state()
    state.update({"last_snapshot": name, "last_version": v["id"], "last_marker": v["id"]})
    store.save_state(state)
    store.write_json("frame_history.json", changes_mod.update_history({}, snap, [], first_run=True))
    return name
