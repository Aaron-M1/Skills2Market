"""A stand-in engine with made-up companies and a made-up applicant, for `python -m skills2market.gui --demo`.

Everything it writes goes to a temporary folder. It never touches the network or Claude.
"""
from __future__ import annotations

import heapq
import itertools
import json
import re
import shutil
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from skills2market import knowledge
from skills2market.config import REPO_ROOT
from skills2market.engine import POLICY
from skills2market.models import Listing
from skills2market.store import Hub, JobRecord, JobStore, Question, QuestionStore, regenerable

COMPANIES = [   # company, title, location, fit
    ("Northwind Transit", "Data Engineering Intern", "Boulder, CO", 94),
    ("Kestrel Commerce", "Backend Engineering Intern", "Austin, TX", 91),
    ("Bluewater Health", "Data Science Intern", "Remote, US", 88),
    ("Halyard Maps", "Software Engineering Intern", "Seattle, WA", 92),
    ("Cinder Books", "Web Development Intern", "Dallas, TX", 89),
    ("Vela Learning", "Product Analytics Intern", "Denver, CO", 85),
    ("Marlin Freight", "Operations Analyst Intern", "San Diego, CA", 83),
    ("Tamarack Foods", "Business Intelligence Intern", "Minneapolis, MN", 79),
    ("Quillon Labs", "Research Software Intern", "Pittsburgh, PA", 82),
    ("Larkspur Media", "Frontend Engineering Intern", "New York, NY", 86),
    ("Ferrocast", "Quality Data Intern", "Cleveland, OH", 74),
    ("Osprey Insurance", "Actuarial Intern", "Hartford, CT", 81),
    ("Petrel Instruments", "Software Test Intern", "Madison, WI", 80),
    ("Saltbox Energy", "Forecasting Intern", "Houston, TX", 72),
    ("Northwind Transit", "Rider Research Intern", "Boulder, CO", 77),
    ("Juniper Motion", "UX Design Intern", "Portland, OR", 76),
    ("Cobalt Studios", "Tools Programming Intern", "Tucson, AZ", 84),
    ("Aspen Grid", "Site Reliability Intern", "Remote, US", 73),
    ("Meridian Library", "Digital Archives Intern", "Chicago, IL", 87),
    ("Hollow Pine Outdoors", "Marketing Analytics Intern", "Raleigh, NC", 71),
    ("Sable Harbor Bank", "Risk Analytics Intern", "Charlotte, NC", 90),
    ("Ridgeback Tickets", "Mobile Engineering Intern", "Nashville, TN", 75),
]
STAGE_PLAN = {   # index: stage at the start
    0: "queued", 1: "queued", 2: "queued", 3: "ready", 5: "needs_you", 6: "ready", 7: "ready", 8: "ready",
    9: "ready", 11: "ready", 15: "handed_off", 16: "handed_off", 17: "skipped", 19: "closed", 20: "ready",
    21: "failed",
}
TWEAKS = [   # doc, old, new, why, source, final state
    ("resume", "Worked on the campus shuttle app.",
     "Built the arrival-time page of the campus shuttle app in Python and SQL, used by 900 riders a week.",
     "The posting asks for Python and SQL; the rider count is in your notes.",
     "experience_shuttle_app.md", "applied"),
    ("resume", "Helped clean up survey data.",
     "Cleaned 4,200 survey responses in pandas and documented each rule so the results could be repeated.",
     "Says what you did instead of 'helped'.", "experience_research.md", "applied"),
    ("cover_letter", "I am very excited to apply for this amazing opportunity at your company.",
     "I want to work on schedules that riders can trust.",
     "The opening said nothing about you or the role.", "critique, pass 1", "applied"),
    ("resume", "Skills: Python, SQL, Git", "Skills: Python, SQL, pandas, Git",
     "The posting lists pandas and you have used it.", "skills_taxonomy.md", "applied"),
    ("resume", "Tutored students in statistics.",
     "Tutored 14 students in introductory statistics, two hours a week for a semester.",
     "A number makes the result checkable.", "experience_tutoring.md", "applied"),
    ("cover_letter", "My skills make me a perfect fit for your team.",
     "Finding a time-zone bug in our arrival times taught me to check the raw data first.",
     "Shows the claim instead of stating it.", "experience_shuttle_app.md", "failed"),
    ("resume", "Member of the data club.", "Run the weekly workshop of the data club (25 members).",
     "Leadership was asked for under preferred qualifications.", "skills2market_answers.md", "applied"),
]
KIT_QUESTIONS = [   # question, why, companies
    ("Did you design the shuttle database yourself, or extend one that was there?",
     "Decides whether the resume can say you designed it.", [3, 6, 9]),
    ("How many people used the attendance dashboard?", "A number would make the bullet stronger.", [3]),
    ("Any A/B testing or experiment design, including coursework?", "The posting lists it as preferred.", [9, 11]),
    ("Can you start in the first week of June?", "The posting gives a fixed start date.", [3, 7]),
    ("Have you used Spark on a project you can describe?", "Named in the requirements.", [8]),
    ("Are you comfortable working on site in San Diego for the summer?", "The role is on site only.", [6]),
    ("What did you change in the forecasting notebook, and how did you check the result?",
     "Lets the letter say something specific.", [20]),
]


DEMO_KIT = {       # a made-up knowledge base for the "Your profile" page
    "resume_builder/support/skills_taxonomy.md": """# Skills Taxonomy

- **Confirmed NOT experienced:** Rust, Tableau, Spark. Never claim these.

## Proficiency Levels
- **Proficient:** own work on a substantial project
- **Familiar:** used in one project

## Categories

| Skill | Proficiency | Evidence | Resume Weight |
|-------|-------------|----------|---------------|
| Python | proficient | S1 | HIGH |
| SQL | familiar | S2 | MED |
| Git | familiar | S1 | MED |
""",
    "resume_builder/experience/experience_shuttle_app.md": """# Experience: Campus Shuttle App, State University

### Achievement S1: Arrival times
Built the arrival-time page in Python. It refreshes the shuttle positions every 30 seconds.
""",
    "knowledge_base/extractions/_INVENTORY.md": "# Extraction Inventory\n",
}
DEMO_NOTE = ("Data club, spring 2027. I built the attendance dashboard in Tableau for our workshops. "
             "Our team cut sign-in from five minutes to one. The shuttle page refreshes every 10 seconds. "
             "I am planning to learn Spark over the summer.")
DEMO_REPLY = {
    "title": "Data club dashboard",
    "facts": [
        {"id": "f1", "text": "Built the data club's attendance dashboard in Tableau.", "kind": "skill",
         "skill": "Tableau", "where": "Data club", "part": "own", "proficiency": "familiar",
         "status": "done", "source_quote": "I built the attendance dashboard in Tableau for our workshops"},
        {"id": "f2", "text": "Cut workshop sign-in from five minutes to one.", "kind": "result",
         "where": "Data club", "part": "unclear", "status": "done",
         "source_quote": "Our team cut sign-in from five minutes to one"},
        {"id": "f3", "text": "The shuttle page refreshes every 10 seconds.", "kind": "fact", "where": "Shuttle app",
         "part": "team", "status": "done", "source_quote": "The shuttle page refreshes every 10 seconds"},
        {"id": "f4", "text": "Planning to learn Spark.", "kind": "skill", "skill": "Spark",
         "part": "own", "status": "planned", "source_quote": "I am planning to learn Spark"}],
    "conflicts": [{"about": "how often the page refreshes",
                   "existing_quote": "It refreshes the shuttle positions every 30 seconds",
                   "new_quote": "The shuttle page refreshes every 10 seconds", "new_text":
                   "The shuttle page refreshes every 10 seconds.", "fact_id": "f3"}],
    "questions": [{"question": "Did you build the whole dashboard, or part of it?",
                   "why": "Decides how the resume words it."}],
}
DEMO_PROFILE = """personal: {name: Jordan Example, email: jordan@example.com, phone: 555-555-0100, location: "Springfield, IL"}
education: {school: State University, degree: Bachelor of Science, major: Data Science, gpa: "3.6",
            graduation_month: May, graduation_year: 2030, class_standing_during_internship: Sophomore}
work_eligibility: {us_citizen: true, authorized_to_work_in_us: true, needs_sponsorship: false}
target_roles: [Data Science Intern, Backend Engineering Intern]
"""
GAPS = [   # name, kind, postings, required, preferred, status
    ("Spark", "skill", 17, 9, 8, "confirmed_no"),
    ("Tableau", "skill", 14, 6, 8, "confirmed_no"),
    ("A/B testing", "skill", 11, 4, 7, "mentioned"),
    ("Rust", "skill", 9, 2, 7, "confirmed_no"),
    ("Docker", "skill", 7, 3, 4, "not_on_record"),
    ("Kubernetes", "skill", 4, 0, 4, "not_on_record"),
    ("Customer interviews", "experience", 10, 3, 7, "not_on_record"),
    ("Production monitoring", "experience", 8, 2, 6, "mentioned"),
    ("Driver's license", "qualification", 5, 5, 0, "not_on_record"),
    ("Junior standing or higher", "qualification", 12, 12, 0, "not_on_record"),
]


def demo_gaps(jobs) -> SimpleNamespace:
    """A made-up gap report in the shape of skills2market.gaps.Report."""
    if not jobs:
        return SimpleNamespace(postings=0, gaps=[], have=[])
    n = max(len(jobs), 22)
    sentences = ["Experience with {} is required.", "Familiarity with {} is a plus.",
                 "You will use {} most days."]
    gaps = []
    for name, kind, postings, required, preferred, status in GAPS:
        examples = [SimpleNamespace(key=str(i), company=c, title=t, sentence=sentences[i % 3].format(name))
                    for i, (c, t, _, _) in enumerate(COMPANIES[:min(4, postings)])]
        gaps.append(SimpleNamespace(name=name, kind=kind, postings=postings, required=required,
                                    preferred=preferred, status=status, note="", examples=examples))
    gaps.sort(key=lambda g: (-g.postings, -g.required))
    return SimpleNamespace(postings=n, gaps=gaps, have=[])


def demo_runner(prompt: str, folder, stop) -> tuple[str, float]:
    """Stands in for Claude: each sentence of the new material becomes a suggested fact."""
    material = re.search(r"<<<NEW MATERIAL \w+: [^\n]*>>>\n(.*)\n<<<END NEW MATERIAL", prompt, re.S).group(1)
    if material.strip() == DEMO_NOTE:
        return json.dumps(DEMO_REPLY), 0.0
    if folder:
        return json.dumps({"facts": [], "conflicts": [], "questions": []}), 0.0
    facts = [{"id": str(n), "text": s.strip(), "kind": "fact", "source_quote": s.strip(), "status": "done",
              "part": "own" if s.strip().startswith("I ") else "unclear"}
             for n, s in enumerate(re.split(r"(?<=[.!?])\s+", material.strip())[:8]) if len(s.strip()) > 8]
    return json.dumps({"facts": facts, "conflicts": [], "questions": []}), 0.0


class DemoSettings:
    def __init__(self):
        self.raw = {"auto_create": False, "term": "Summer 2027", "min_fit": 60, "packages_at_once": 3,
                    "packages_per_day": 10}

    def get(self, key, default=None):
        return self.raw.get(key, default)


class FakeEngine:
    """The Engine interface over real stores in a temporary folder, driven by a short script."""

    def __init__(self, root: Path | None = None, speed: float = 1.0, scripted: bool = True,
                 new_user: bool = False):
        """`new_user` starts with the kit as it ships and no profile, to try Set up."""
        self._tmp = None if root else tempfile.TemporaryDirectory(prefix="skills2market-demo-",
                                                                  ignore_cleanup_errors=True)
        self.root = Path(root or self._tmp.name)
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings = DemoSettings()
        self.hub = Hub(self.root)
        self.jobs = JobStore(self.root / "jobs.json")
        self.questions = QuestionStore(self.root / "questions.json")
        self.speed = speed
        self._lock = threading.RLock()
        self._tasks: list = []                     # heap of (due, n, key, generator)
        self._order = itertools.count()
        self._clock = 0.0                          # the script's own time, in seconds
        self._building: list[str] = []
        self._discovering = False
        self._paused = False
        self.built_today = 1
        self.limit_until = ""
        self.calls: list[tuple] = []
        self.stopped = False
        self._quit = threading.Event()
        self._thread = None
        self.settings.kit_path = self.root / "kit"
        self.profile_file = self.root / "profile.yaml"
        if new_user:
            shutil.copytree(REPO_ROOT / "kit", self.settings.kit_path, dirs_exist_ok=True)
        else:
            self.profile_file.write_text(DEMO_PROFILE, encoding="utf-8")
        for name, text in DEMO_KIT.items() if not new_user else ():
            path = self.settings.kit_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        templates = Path("resume_builder/templates")
        shutil.copytree(REPO_ROOT / "kit" / templates, self.settings.kit_path / templates, dirs_exist_ok=True)
        self.knowledge = knowledge.Knowledge(self.settings, self.root, demo_runner,
                                             busy=lambda: bool(self._building))
        self.analyze_gaps = demo_gaps
        if scripted:
            self._seed()
            if not new_user:
                self._seed_profile()

    # ----- made-up state -----

    def _seed(self) -> None:
        records = []
        now = datetime.now()
        for i, (company, title, location, fit) in enumerate(COMPANIES):
            stage = STAGE_PLAN.get(i, "found")
            job = Listing(company=company, title=title, location=location, fit=float(fit),
                          url=f"https://jobs.example.com/{i}", source="demo",
                          ats=("greenhouse", "workday", "lever", "ashby", "icims", "company")[i % 6],
                          posted_at=now - timedelta(days=i % 9 + 1),
                          fit_reason="Matches your Python and SQL work.")
            rec = JobRecord(key=job.key, listing=job.to_dict(), stage=stage)
            if stage not in ("found", "queued", "failed"):
                rec.resume_pdf, rec.cover_letter_pdf = self._pdfs(rec.key)
                rec.scores = [68.0 + i % 7, 74.5 + i % 5]
            if i == 3:
                rec.check = f'{POLICY} "Applicants must not use AI tools to write their application answers."'
            if i == 5:
                rec.waiting_for = "description"
                rec.note = ("The company's site doesn't let apps read its postings. Open the listing, copy the whole "
                            "posting, then choose Paste description.")
                rec.resume_pdf = rec.cover_letter_pdf = ""
                rec.scores = []
            if i == 6:
                rec.check = "Asks for junior standing or higher. You will be a sophomore that summer."
            if stage == "failed":
                rec.note = "Building failed: the reviewer gave no score."
            if stage == "handed_off":
                rec.note = "You applied yourself."
            if stage == "closed":
                rec.note = "The posting has closed."
            records.append(rec)
        self.jobs.put_many(records)
        keys = [r.key for r in records]
        for r in records:
            if r.stage not in ("found", "queued"):
                if r.resume_pdf:
                    self.hub.emit("step", r.key, text="Wrote the resume and cover letter")
                self.hub.emit("stage", r.key, stage=r.stage, note=r.note)
        asks = []
        for text, why, where in KIT_QUESTIONS:
            asks += [Question(text, company=COMPANIES[i][0], title=COMPANIES[i][1],
                              job_key=keys[i], why=why) for i in where]
        self.questions.add(*asks)
        for i in (0, 1, 2):
            self._queue_task(keys[i], self._build(keys[i], i), delay=i * 1.5)

    def _seed_profile(self) -> None:
        kb = self.knowledge
        saved = kb.propose(kb.add_note("I made the spreadsheet template our club's treasurer uses.").id)
        kb.save(saved.id, saved.proposal["facts"])
        kb.propose(kb.add_note(DEMO_NOTE).id)

    def _pdfs(self, key: str) -> tuple[str, str]:
        out = []
        for name in ("Resume", "Cover_Letter"):
            path = self.root / key / f"Jordan_Example_{name}.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"%PDF-1.4\n% demo file\n")
            out.append(str(path))
        return out[0], out[1]

    # ----- the script -----

    def _queue_task(self, key: str, task, delay: float = 0.0) -> None:
        with self._lock:
            heapq.heappush(self._tasks, (self._clock + delay, next(self._order), key, task))

    def advance(self, seconds: float) -> None:
        """Play the script forward, without waiting."""
        end = self._clock + seconds
        while True:
            with self._lock:
                if not self._tasks or self._tasks[0][0] > end:
                    break
                due, n, key, task = heapq.heappop(self._tasks)
                self._clock = due
            if self._paused and key not in self._building:
                self._queue_task(key, task, delay=2.0)
                continue
            try:
                delay = next(task)
            except StopIteration:
                continue
            self._queue_task(key, task, delay)
        self._clock = end

    def _stage(self, key: str, stage: str, note: str = "", **changes) -> None:
        self.jobs.update(key, stage=stage, note=note, **changes)
        self.hub.emit("stage", key, stage=stage, note=note)

    def _build(self, key: str, offset: int):
        self._building.append(key)
        self._stage(key, "building", "Writing the resume and cover letter.")
        say = lambda text: self.hub.emit("step", key, text=text)
        say("Reading the job description")
        yield 1.5
        say("Writing the resume")
        yield 3.0
        say("Writing the cover letter")
        yield 2.5
        say("Reviewer is scoring, first pass")
        yield 2.0
        score = 69.5 + offset * 1.8
        self.hub.emit("score", key, score=score, pass_no=1)
        say("Applying the reviewer's fixes")
        for n, (doc, old, new, why, source, state) in enumerate(TWEAKS[offset:] + TWEAKS[:offset]):
            tweak = dict(id=f"t{n}", doc=doc, old=old, new=new, why=why, source=source, tier=1)
            self.hub.emit("tweak", key, state="proposed", **tweak)
            yield 1.2
            self.hub.emit("tweak", key, state=state, **tweak)
            if state == "failed":
                self.hub.emit("log", key, text="One change could not be applied: the line had already moved.")
            yield 0.8
        say("Reviewer is scoring, second pass")
        yield 2.5
        self.hub.emit("score", key, score=score + 7.3, pass_no=2)
        resume, letter = self._pdfs(key)
        self._building.remove(key)
        self.built_today += 1
        self._stage(key, "ready", "Ready to apply.", resume_pdf=resume, cover_letter_pdf=letter,
                    scores=[score, score + 7.3], cost_usd=0.84)

    # ----- the Engine interface -----

    @property
    def auto_create(self) -> bool:
        return bool(self.settings.raw["auto_create"])

    @auto_create.setter
    def auto_create(self, on: bool) -> None:
        self.settings.raw["auto_create"] = bool(on)
        self.hub.emit("settings", data_key="auto_create")

    def status(self) -> dict:
        return {"discovering": self._discovering, "building": list(self._building),
                "built_today": self.built_today, "cap": self.settings.get("packages_per_day"),
                "paused": self._paused, "limit_until": self.limit_until}

    def start(self) -> None:
        def run() -> None:
            last = time.monotonic()
            while not self._quit.wait(0.1):
                now = time.monotonic()
                self.advance((now - last) * self.speed)
                last = now
        self._thread = threading.Thread(target=run, name="demo", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self.stopped = True
        self._quit.set()
        if self._thread:
            self._thread.join(timeout=3)

    def discover(self) -> None:
        self.calls.append(("discover",))
        self._discovering = True

        def task():
            self.hub.emit("log", text="Looking for new listings.")
            yield 3.0
            job = Listing(company="Plover Weather", title="Data Visualization Intern", location="Remote, US",
                          url="https://jobs.example.com/new", source="demo", fit=87.0, posted_at=datetime.now())
            self.jobs.put(JobRecord(key=job.key, listing=job.to_dict()))
            self._discovering = False
            self.hub.emit("log", text="1 new match.")
        self._queue_task("", task())

    def create(self, keys) -> None:
        self.calls.append(("create", list(keys)))
        for n, key in enumerate(keys):
            rec = self.jobs.get(key)
            if rec and rec.stage in ("found", "failed", "skipped"):
                self._stage(key, "queued", "Waiting to be built.")
                self._queue_task(key, self._build(key, n % 3), delay=1.0 + n * 4)

    def regenerate(self, key: str) -> None:
        self.calls.append(("regenerate", key))
        rec = self.jobs.get(key)
        if key not in regenerable([rec], self.questions.all(job_key=key)):
            raise ValueError("this job has unanswered document questions, or no new answers.")
        rec.answers_used = [q.id for q in self.questions.all("answered", key)]
        self._stage(key, "queued", "Waiting for its documents to be made again with your answers.")
        self._queue_task(key, self._build(key, 0), delay=1.0)

    def resume(self, key: str) -> None:
        self.calls.append(("resume", key))
        if self.jobs.get(key).stage == "needs_you":
            self._stage(key, "failed")
            self.create([key])

    def _drop(self, key: str) -> None:
        with self._lock:
            self._tasks = [t for t in self._tasks if t[2] != key]
            heapq.heapify(self._tasks)
        if key in self._building:
            self._building.remove(key)

    def skip(self, key: str) -> None:
        self.calls.append(("skip", key))
        self._drop(key)
        self._stage(key, "skipped", "Skipped by you.")

    def mark_applied(self, key: str) -> None:
        self.calls.append(("mark_applied", key))
        self._drop(key)
        self._stage(key, "handed_off", "You applied yourself.")

    def retry(self, key: str) -> None:
        self.calls.append(("retry", key))
        self._stage(key, "failed")
        self.create([key])

    def describe(self, key: str, text: str) -> None:
        self.calls.append(("describe", key, text))
        self._stage(key, "failed")
        self.create([key])

    def requeue_found(self, key: str) -> None:
        self.calls.append(("requeue_found", key))
        rec = self.jobs.get(key)
        self._stage(key, "ready" if rec.resume_pdf else "found")

    def stop_job(self, key: str) -> None:
        self.calls.append(("stop_job", key))
        self._drop(key)
        rec = self.jobs.get(key)
        self._stage(key, "ready" if rec.resume_pdf else "found", "Stopped.")

    def answer(self, qid: str, text: str) -> None:
        self.calls.append(("answer", qid, text))
        q = self.questions.answer(qid, text, self.settings.kit_path)
        self.hub.emit("question", q.job_key, id=qid)

    def dismiss(self, qid: str) -> None:
        self.calls.append(("dismiss", qid))
        self.questions.dismiss(qid)
        self.hub.emit("question", self.questions.get(qid).job_key, id=qid)

    def pause(self) -> None:
        self.calls.append(("pause",))
        self._paused = True
        self.hub.emit("status")

    def unpause(self) -> None:
        self.calls.append(("unpause",))
        self._paused = False
        self.hub.emit("status")

    def set_setting(self, key: str, value) -> None:
        self.calls.append(("set_setting", key, value))
        self.settings.raw[key] = value
        self.hub.emit("settings", data_key=key)

    def recheck(self) -> None:
        self.calls.append(("recheck",))
        self.hub.emit("log", text="Checked the postings: all are still open (demo).")
