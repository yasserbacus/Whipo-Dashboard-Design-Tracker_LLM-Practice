"""Optional local LLM via Ollama (http://127.0.0.1:11434). Never required.

Two jobs, both read-only:
  * rephrase unresolved comment threads (often Tagalog / Taglish) into one clear English line,
    plus who has to do what next
  * judge whether two different web/app copy strings tell the user the same thing

Built for a small laptop: one small model, a short context window, results cached per string pair
and per thread (data/cache/llm.json), a time budget per run, and the model is unloaded from RAM
as soon as the run is done. The audit report is saved before this step, so a slow or missing model
never holds up the dashboard.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time
import urllib.request

_COPY_SCHEMA = {
    "type": "object",
    "properties": {"results": {"type": "array", "items": {
        "type": "object",
        "properties": {"i": {"type": "integer"}, "same_meaning": {"type": "boolean"}, "note": {"type": "string"}},
        "required": ["i", "same_meaning", "note"]}}},
    "required": ["results"],
}
_THREAD_SCHEMA = {
    "type": "object",
    "properties": {"rephrased": {"type": "string"}, "next": {"type": "string"}},
    "required": ["rephrased", "next"],
}
_COPY_SYSTEM = (
    "You review UI text of one product that has a website and a mobile app. For each numbered pair, "
    "decide if a user would understand the same thing from the web text and the app text. Different "
    "wording, length or tone is fine if the meaning is the same. Different facts, actions, numbers or "
    "states mean different. Reply in JSON: {\"results\": [{\"i\": number, \"same_meaning\": true or false, "
    "\"note\": \"at most 10 words on what differs\"}]} with one result per pair.")
_THREAD_SYSTEM = (
    "You help a design team read client feedback left as comments on Figma screens. Messages may be in "
    "English, Tagalog or Taglish. Rewrite what is being asked or reported as one clear, polite English "
    "sentence of at most 30 words that a designer can act on. Keep names of screens, buttons and "
    "features as written. Do not add requests that are not in the thread. Then say who should do what "
    "next (client, designer or developer) in at most 12 words. Reply in JSON: "
    "{\"rephrased\": \"...\", \"next\": \"...\"}")


def _key(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()


class LocalLLM:
    def __init__(self, cfg, store, log=print):
        g = cfg.get_path
        self.enabled = bool(g("llm.enabled", False))
        self.base = g("llm.base_url", "http://127.0.0.1:11434").rstrip("/")
        self.model = g("llm.model", "qwen2.5:3b-instruct")
        self.timeout = g("llm.timeout_s", 180)
        self.max_items = g("llm.max_items_per_run", 400)
        self.deadline = None
        self.minutes = g("llm.max_minutes_per_run", 6)
        self.batch = max(1, g("llm.copy_batch", 8))
        self.exe = g("llm.ollama_exe") or shutil.which("ollama")
        self.options = {"temperature": 0, "num_ctx": g("llm.num_ctx", 2048)}
        if g("llm.num_thread", 0):
            self.options["num_thread"] = g("llm.num_thread", 0)
        self.store = store
        self.log = log
        self.cache = store.read_json("cache/llm.json", {}) or {}
        self._ok = None
        self.used = 0
        self.skipped = 0
        self._dirty = False

    # -- service ---------------------------------------------------------------
    def _tags(self) -> list[str]:
        with urllib.request.urlopen(self.base + "/api/tags", timeout=5) as r:
            return [m.get("name", "") for m in json.loads(r.read()).get("models", [])]

    def _start_server(self) -> bool:
        """Start `ollama serve` in the background if the tray app is not running."""
        if not self.exe or not pathlib.Path(self.exe).exists():
            return False
        env = dict(os.environ, OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        try:
            subprocess.Popen([self.exe, "serve"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
        except OSError as e:
            self.log(f"  could not start Ollama ({e})")
            return False
        for _ in range(20):
            time.sleep(1)
            try:
                self._tags()
                self.log("  started the local Ollama server")
                return True
            except Exception:
                pass
        return False

    def available(self) -> bool:
        if not self.enabled:
            return False
        if self._ok is None:
            names = None
            try:
                names = self._tags()
            except Exception:
                if self._start_server():
                    try:
                        names = self._tags()
                    except Exception:
                        names = None
            if names is None:
                self.log(f"  Ollama not reachable at {self.base}; continuing without the local LLM")
                self._ok = False
            else:
                self._ok = any(n == self.model or n == self.model + ":latest" for n in names)
                if not self._ok:
                    self.log(f"  Ollama is running but model '{self.model}' is not pulled (ollama pull {self.model})")
        return self._ok

    def _out_of_budget(self) -> bool:
        if self.deadline is None:
            self.deadline = time.time() + self.minutes * 60
        return self.used >= self.max_items or time.time() > self.deadline

    def _chat(self, system: str, prompt: str, schema: dict) -> dict | None:
        body = json.dumps({"model": self.model, "stream": False, "format": schema, "keep_alive": "2m",
                           "options": self.options,
                           "messages": [{"role": "system", "content": system},
                                        {"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(self.base + "/api/chat", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                content = json.loads(r.read())["message"]["content"]
            return json.loads(content)
        except Exception as e:
            self.log(f"  LLM call failed: {e}")
            return None
        finally:
            self.used += 1

    def unload(self) -> None:
        """Free the model's RAM right away instead of waiting for keep_alive."""
        body = json.dumps({"model": self.model, "keep_alive": 0}).encode()
        req = urllib.request.Request(self.base + "/api/generate", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=20).read()
        except Exception:
            pass

    def save(self) -> None:
        if self._dirty:
            self.store.write_json("cache/llm.json", self.cache)
            self._dirty = False

    # -- comment threads -------------------------------------------------------------
    def rephrase_threads(self, threads: list[dict], apply_only: bool = False) -> int:
        """Rephrase unresolved threads. A thread is asked again only when a new reply arrives."""
        todo = 0
        for t in threads:
            if t.get("status") == "resolved" or not t.get("messages"):
                continue
            k = _key(self.model, "thread", t["id"], t["messages"][-1]["id"])
            res = self.cache.get(k)
            if res is None and not apply_only and not self._out_of_budget():
                convo = "\n".join(f"{m['author']} ({m['role']}): {m['message'][:500]}" for m in t["messages"][-8:])
                loc = t.get("location") or {}
                where = " › ".join(x for x in (loc.get("page"), loc.get("section"), loc.get("frame")) if x)
                prompt = (f"Screen: {where}\n" if where else "") + f"Thread status: {t.get('status')}\n\n{convo}"
                res = self._chat(_THREAD_SYSTEM, prompt, _THREAD_SCHEMA)
                if res and res.get("rephrased"):
                    self.cache[k] = {"rephrased": res["rephrased"].strip(), "next": (res.get("next") or "").strip()}
                    self._dirty = True
                    res = self.cache[k]
                    self.save()
            if res:
                t["summary"] = {"rephrased": res["rephrased"], "ask": res["rephrased"], "next": res.get("next")}
            else:
                todo += 1
        return todo

    # -- copy ----------------------------------------------------------------------------
    def judge_copy(self, findings: list[dict], apply_only: bool = False) -> int:
        """Mark each 'wording' difference as same / different meaning; returns how many are still unjudged."""
        items = [it for f in findings if f["category"] == "copy" for it in f["items"] if it.get("kind") == "wording"]
        key = lambda it: _key(self.model, "copy", it.get("web") or "", it.get("app") or "")
        pending, seen = [], set()
        for it in items:
            k = key(it)
            if k not in self.cache and k not in seen:
                seen.add(k)
                pending.append(it)
        if not apply_only:
            for start in range(0, len(pending), self.batch):
                if self._out_of_budget():
                    break
                chunk = pending[start:start + self.batch]
                prompt = "\n".join(f"{i}. web: \"{it['web']}\"\n   app: \"{it['app']}\"" for i, it in enumerate(chunk))
                res = self._chat(_COPY_SYSTEM, prompt, _COPY_SCHEMA)
                for r in (res or {}).get("results", []):
                    i = r.get("i")
                    if isinstance(i, int) and 0 <= i < len(chunk) and isinstance(r.get("same_meaning"), bool):
                        self.cache[key(chunk[i])] = {"same": r["same_meaning"], "note": (r.get("note") or "").strip()}
                        self._dirty = True
                self.save()
        left = 0
        for it in items:
            res = self.cache.get(key(it))
            if res:
                it["meaning"] = "same" if res["same"] else "different"
                it["note"] = res.get("note") or None
            else:
                left += 1
        for f in findings:
            if f["category"] != "copy":
                continue
            wording = [it for it in f["items"] if it.get("kind") == "wording"]
            if not wording or any("meaning" not in it for it in wording):
                continue
            if "Local LLM:" in f["detail"]:
                continue
            if all(it["meaning"] == "same" for it in wording) and not any(it.get("kind") == "typo" for it in f["items"]):
                f["severity"] = "low"
                f["detail"] += " Local LLM: the wording differs but the meaning matches."
            elif any(it["meaning"] == "different" for it in wording):
                f["detail"] += " Local LLM: at least one pair tells the user something different."
        return left
