"""Load config.toml, the rules file and .env (FIGMA_TOKEN)."""
from __future__ import annotations

import os
import pathlib
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_env(path: pathlib.Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class Config(dict):
    """dict with a dotted getter: cfg.get_path('compare.chrome_patterns', [])"""

    def get_path(self, dotted: str, default=None):
        cur = self
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @property
    def data_dir(self) -> pathlib.Path:
        p = pathlib.Path(self.get_path("storage.data_dir", "data"))
        return p if p.is_absolute() else ROOT / p

    @property
    def file_key(self) -> str:
        return self["figma"]["file_key"]

    @property
    def token(self) -> str | None:
        return os.environ.get("FIGMA_TOKEN") or None

    @property
    def pages(self) -> list[dict]:
        return self.get("pages", [])


def load(config_path: str | None = None) -> Config:
    _load_env(ROOT / ".env")
    path = pathlib.Path(config_path) if config_path else ROOT / "config.toml"
    if not path.exists():
        raise SystemExit(f"{path.name} not found: copy config.example.toml to config.toml and fill in your Figma file.")
    with open(path, "rb") as f:
        cfg = Config(tomllib.load(f))
    rules_path = ROOT / cfg.get_path("rules.file", "rules/design_rules.toml")
    if rules_path.exists():
        with open(rules_path, "rb") as f:
            cfg["_rules"] = tomllib.load(f)
    else:
        cfg["_rules"] = {}
    cfg["_root"] = str(ROOT)
    return cfg
