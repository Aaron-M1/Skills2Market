"""Settings, the candidate's profile, and paths.

The program's own files are in this repository. Everything about the person using it is in DATA_DIR
(%LOCALAPPDATA%\\Skills2Market), so it can't end up in a copy of the code by accident.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# Opened in the browser only when the user presses the button. The README and .github/ use the same addresses.
FEEDBACK_URL = ("https://docs.google.com/forms/d/e/1FAIpQLSf1cDVt-uKEhbN5EISsYrxiVjrVs4EzRQ8d_LXSHt45ssGJQA/"
                "viewform")
BUGS_URL = "https://github.com/Aaron-M1/Skills2Market/issues"


def _data_dir() -> Path:
    if chosen := os.environ.get("SKILLS2MARKET_DATA"):
        return Path(chosen).resolve()
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    return Path(base) / "Skills2Market"


DATA_DIR = _data_dir()
DEFAULTS_FILE = REPO_ROOT / "settings.yaml"          # shipped; read only
SETTINGS_FILE = DATA_DIR / "settings.yaml"           # only what the user changed
PROFILE_FILE = DATA_DIR / "profile.yaml"             # written from profile.example.yaml
STATE_DIR = DATA_DIR / "state"


def _deep_get(d: dict, dotted: str, default: Any = None) -> Any:
    cur: Any = d
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}


@dataclass
class Settings:
    raw: dict
    path: Path = SETTINGS_FILE

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> "Settings":
        """The shipped defaults with the user's own changes on top."""
        return cls(_merge(_read_yaml(DEFAULTS_FILE), _read_yaml(path)), path)

    def get(self, dotted: str, default: Any = None) -> Any:
        return _deep_get(self.raw, dotted, default)

    @property
    def kit_path(self) -> Path:
        """The user's working copy of the kit; workspace.prepare() makes it."""
        return Path(self.get("kit_path") or DATA_DIR / "kit")

    @property
    def term(self) -> str:
        return str(self.get("term", "Summer 2027"))

    def set_value(self, key: str, value: Any) -> None:
        """Change one top-level key in the user's settings file, keeping their comments."""
        text = self.path.read_text(encoding="utf-8") if self.path.exists() else ""
        rendered = yaml.safe_dump(value, default_flow_style=True, width=10_000).strip()
        if rendered.endswith("..."):
            rendered = rendered[:-3].strip()
        pattern = re.compile(rf"^({re.escape(key)}:\s*)([^#\n]*?)(\s*(#.*)?)$", re.M)
        if pattern.search(text):
            text = pattern.sub(lambda m: f"{m.group(1)}{rendered}{m.group(3)}", text, count=1)
        else:
            text = f"{text.rstrip()}\n{key}: {rendered}\n".lstrip()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")
        self.raw[key] = value


@dataclass
class Candidate:
    """The facts in profile.yaml: name, school, class standing, work eligibility, pages, target roles."""
    raw: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> "Candidate":
        return cls(_read_yaml(path or PROFILE_FILE))

    def get(self, dotted: str, default: Any = None) -> Any:
        return _deep_get(self.raw, dotted, default)

    @property
    def name(self) -> str:
        return str(self.get("personal.name") or "").strip()

    @property
    def target_roles(self) -> list[str]:
        return [str(r) for r in self.get("target_roles") or []]

    def pages(self, doc: str) -> int:
        """The most pages the resume or cover letter may have."""
        return int(self.get(f"documents.{doc}_pages") or 1)


def ensure_state_dir() -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR
