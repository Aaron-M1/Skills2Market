"""Application log (state/applications.csv) and duplicate detection."""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path

from skills2market.config import ensure_state_dir
from skills2market.models import Listing

FIELDS = ["updated", "key", "company", "title", "url", "ats", "posted", "fit", "score",
          "status", "folder", "built", "notes"]
# found | generated | handed_off (you applied) | declined (skipped) | closed
FINAL = {"handed_off", "declined", "closed"}


class Tracker:
    def __init__(self, path: Path | None = None):
        self.path = path or ensure_state_dir() / "applications.csv"
        self.rows: dict[str, dict] = {}
        if self.path.exists():
            with open(self.path, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    self.rows[r["key"]] = r

    def save(self) -> None:
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(self.rows.values())

    def update(self, job: Listing, status: str, **kw) -> None:
        r = self.rows.get(job.key, {k: "" for k in FIELDS})
        r.update(key=job.key, company=job.company, title=job.title, url=job.url, ats=job.ats,
                 posted=job.posted_at.date().isoformat() if job.posted_at else "",
                 fit=f"{job.fit:.0f}" if job.fit is not None else r.get("fit", ""),
                 status=status, updated=datetime.now().isoformat(timespec="seconds"))
        for k, v in kw.items():
            if k in FIELDS:
                r[k] = "" if v is None else str(v)
        self.rows[job.key] = r
        self.save()

    def handled_keys(self) -> set[str]:
        return {k for k, r in self.rows.items() if r.get("status") in FINAL}

    def built_today(self) -> int:
        """Builds finished today, failed ones included: they used the candidate's plan too."""
        today = date.today().isoformat()
        return sum(1 for r in self.rows.values() if r.get("built") == today)

    def get(self, key: str) -> dict | None:
        return self.rows.get(key)


def _words(s: str) -> set[str]:
    stop = {"intern", "internship", "summer", "the", "and", "of", "engineering", "engineer"}
    return {w for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 2 and w not in stop}


def kit_past_sessions(kit: Path) -> list[str]:
    """Session names from the table in the kit's CLAUDE.md: packages made by running the kit by hand."""
    f = kit / "CLAUDE.md"
    return re.findall(r"session_([a-z0-9_]+)\.md", f.read_text(encoding="utf-8", errors="replace")) if f.exists() else []


def looks_like_past_application(job: Listing, past: list[str]) -> str | None:
    company = _words(job.company)
    title = _words(job.title)
    for name in past:
        words = set(name.split("_"))
        if company & words and len(title & words) >= 1:
            return name
    return None
