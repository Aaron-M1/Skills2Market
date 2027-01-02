"""What the desktop app remembers: job records, questions for the candidate and the live event feed.
Plain JSON in the user's data folder. Safe to use from any thread.

Everything the app shows comes from here, so the GUI never talks to Claude directly.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Callable

from skills2market.config import ensure_state_dir
from skills2market.models import Listing

log = logging.getLogger(__name__)

# A job moves left to right. `needs_you` waits for the candidate, who applies by hand ("handed_off").
STAGES = ("found", "queued", "building", "needs_you", "ready", "handed_off", "skipped", "closed", "failed")
FINAL_STAGES = {"handed_off", "skipped", "closed"}
REGENERATE_STAGES = {"ready", "failed"}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def write_json(path: Path, data) -> None:
    """Write through a temporary file, so a crash can't leave half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # Windows: another process has the file open for a moment
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError:
        bad = path.with_name(path.name + ".bad")
        log.error("%s can't be read; keeping a copy in %s and starting fresh", path, bad.name)
        shutil.copyfile(path, bad)
        return default


def norm_question(q: str) -> str:
    return re.sub(r"[^a-z0-9+#]+", " ", (q or "").lower()).strip()


# ---------- live events ----------

@dataclass
class Event:
    """One line of the live feed.

    kind    data
    log     text
    stage   stage, note
    step    text                       what the builder is doing now ("critic: scoring, pass 1")
    tweak   id, doc ("resume" | "cover_letter"), state ("proposed" | "applied" | "failed"),
            old, new, why, tier, source
    score   score, pass_no
    question id                        a question was added or answered
    """
    kind: str
    key: str = ""                      # Listing.key, or "" for app-wide events
    data: dict = field(default_factory=dict)
    at: str = field(default_factory=now)


class Hub:
    """Passes events to subscribers and keeps each job's history in state/app/events/<key>.jsonl.
    Subscribers are called on the emitting thread; a GUI must hop to its own thread."""

    def __init__(self, root: Path | None = None):
        self.root = (root or ensure_state_dir() / "app") / "events"
        self._subs: list[Callable[[Event], None]] = []
        self._lock = threading.Lock()
        saved = read_json(self.root.parent / "token_usage.json", {})
        self._token_usage: dict[str, dict] = saved if isinstance(saved, dict) else {}

    @property
    def token_usage(self) -> dict[str, dict]:
        with self._lock:
            return {key: dict(value) for key, value in self._token_usage.items()}

    def subscribe(self, fn: Callable[[Event], None]) -> None:
        self._subs.append(fn)

    def emit(self, kind: str, key: str = "", **data) -> Event:
        ev = Event(kind, key, data)
        if kind == "token_usage" and key:
            with self._lock:
                self._token_usage.pop(key, None)  # preserve most recently updated session at the end
                self._token_usage[key] = dict(data)
                write_json(self.root.parent / "token_usage.json", self._token_usage)
        if key:
            with self._lock:
                self.root.mkdir(parents=True, exist_ok=True)
                with open(self.root / f"{key}.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(ev), ensure_ascii=False) + "\n")
        for fn in list(self._subs):
            fn(ev)
        return ev

    def history(self, key: str) -> list[Event]:
        p = self.root / f"{key}.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(Event(**json.loads(line)))
            except (json.JSONDecodeError, TypeError):
                continue
        return out


# ---------- jobs ----------

@dataclass
class JobRecord:
    key: str
    listing: dict
    stage: str = "found"
    note: str = ""                     # why it is in this stage, in words the candidate can act on
    check: str = ""                    # what to check before applying (eligibility, AI-use policy)
    waiting_for: str = ""              # in needs_you: "build" (answers), or "description" (the posting's text)
    session_file: str = ""
    resume_pdf: str = ""
    cover_letter_pdf: str = ""
    scores: list[float] = field(default_factory=list)
    score_weight_sets: list[dict] = field(default_factory=list)
    cost_usd: float = 0.0
    answers_used: list[str] = field(default_factory=list)   # ids of the kit questions answered before the documents were written
    regenerating: str = ""             # set while the documents are being made again; names that request
    updated: str = field(default_factory=now)

    @property
    def job(self) -> Listing:
        return Listing.from_dict(self.listing)

    @property
    def score(self) -> float | None:
        return self.scores[-1] if self.scores else None

    @property
    def can_regenerate(self) -> bool:
        """It has documents that nothing is using. Whether its questions are finished is `regenerable`."""
        return self.stage in REGENERATE_STAGES and bool(self.resume_pdf) and not self.regenerating


class JobStore:
    def __init__(self, path: Path | None = None):
        self.path = path or ensure_state_dir() / "app" / "jobs.json"
        self._lock = threading.RLock()
        known = {f.name for f in fields(JobRecord)}
        raw = read_json(self.path, {})
        self._jobs = {k: JobRecord(**{a: b for a, b in v.items() if a in known})
                      for k, v in raw.items()}

    def all(self) -> list[JobRecord]:
        with self._lock:
            return list(self._jobs.values())

    def get(self, key: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(key)

    def put(self, rec: JobRecord) -> JobRecord:
        with self._lock:
            rec.updated = now()
            self._jobs[rec.key] = rec
            self._save()
            return rec

    def put_many(self, recs: list[JobRecord]) -> None:
        with self._lock:
            for r in recs:
                self._jobs[r.key] = r
            self._save()

    def update(self, key: str, **changes) -> JobRecord:
        with self._lock:
            rec = self._jobs[key]
            for k, v in changes.items():
                if not hasattr(rec, k):
                    raise AttributeError(k)
                setattr(rec, k, v)
            rec.updated = now()
            self._save()
            return rec

    def set_final_urls(self, urls: dict[str, str]) -> None:
        """Note where short links lead. Not news about the job, so `updated` stays as it was."""
        with self._lock:
            for key, url in urls.items():
                if rec := self._jobs.get(key):
                    rec.listing = {**rec.listing, "extra": {**(rec.listing.get("extra") or {}), "final_url": url}}
            self._save()

    def move(self, key: str, old: str, new: str) -> bool:
        """Change the stage only if it is still `old`, so two threads can't both act on one job."""
        with self._lock:
            if (rec := self._jobs.get(key)) is None or rec.stage != old:
                return False
            self.update(key, stage=new)
            return True

    def in_stage(self, *stages: str) -> list[JobRecord]:
        return [r for r in self.all() if r.stage in stages]

    def _save(self) -> None:
        write_json(self.path, {k: asdict(v) for k, v in self._jobs.items()})


# ---------- questions ----------

@dataclass
class Question:
    question: str
    company: str = ""
    title: str = ""
    job_key: str = ""
    why: str = ""
    status: str = "open"               # open | answered | dismissed
    answer: str = ""
    created: str = field(default_factory=now)
    id: str = ""

    def __post_init__(self):
        if not self.id:
            seed = f"{self.job_key or self.company}|{norm_question(self.question)}"
            self.id = hashlib.sha1(seed.encode()).hexdigest()[:12]


class QuestionStore:
    """Questions only the candidate can answer. Answers are kept in the kit's skills2market_answers.md,
    where every later package reads them."""

    def __init__(self, path: Path | None = None):
        self.path = path or ensure_state_dir() / "questions.json"
        self._lock = threading.RLock()
        self._qs = {q["id"]: Question(**q) for q in read_json(self.path, [])}

    def all(self, status: str | None = None, job_key: str | None = None) -> list[Question]:
        with self._lock:
            return [q for q in self._qs.values() if (status is None or q.status == status)
                    and (job_key is None or q.job_key == job_key)]

    def get(self, qid: str) -> Question | None:
        return self._qs.get(qid)

    def add(self, *questions: Question) -> list[Question]:
        """Adds new ones; a question already here (answered or not) is left as it is."""
        with self._lock:
            added = []
            for q in questions:
                if q.question.strip() and q.id not in self._qs:
                    self._qs[q.id] = q
                    added.append(q)
            if added:
                self._save()
            return added

    def answer(self, qid: str, text: str, kit: Path) -> Question:
        """Save the candidate's answer. Blank means "I don't know, leave it out"."""
        with self._lock:
            q = self._qs[qid]
            from skills2market.claude import record_answers
            record_answers(kit, [(q.question, text.strip())], f"{q.company} | {q.title}".strip(" |"))
            q.status, q.answer = "answered", text.strip()
            self._save()
            return q

    def dismiss(self, qid: str) -> None:
        with self._lock:
            self._qs[qid].status = "dismissed"
            self._save()

    def _save(self) -> None:
        write_json(self.path, [asdict(q) for q in self._qs.values()])


def regenerable(jobs: list[JobRecord], questions: list[Question]) -> set[str]:
    """Jobs whose document questions are finished, with an answer their documents don't have yet."""
    waiting, answered = set(), {}
    for q in questions:
        if q.status == "open":
            waiting.add(q.job_key)
        elif q.status == "answered" and q.answer:      # "I don't know" gives nothing to add
            answered.setdefault(q.job_key, set()).add(q.id)
    return {r.key for r in jobs if r.can_regenerate and r.key not in waiting
            and answered.get(r.key, set()) - set(r.answers_used)}
