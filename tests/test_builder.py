"""skills2market.builder against a fake `claude` that replays stream-json and writes files."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from skills2market import builder, claude
from skills2market.config import Candidate, Settings
from skills2market.models import Listing
from skills2market.store import Hub, JobRecord, QuestionStore
from tools import apply_fixes

FAKE = r'''
import io, json, sys, time
from pathlib import Path
from pypdf import PdfWriter
plan_file = Path(__file__).with_name("plan.json")
plan = json.loads(plan_file.read_text())
step = plan.pop(0)
plan_file.write_text(json.dumps(plan))
prompt = sys.stdin.read()
with open(Path(__file__).with_name("calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "prompt": prompt}) + "\n")

def out(**d):
    print(json.dumps({"session_id": step.get("sid", "s1"), **d}), flush=True)

def pdf(tex):
    w = PdfWriter(); w.add_blank_page(612, 792)
    time.sleep(0.02)
    with open(tex.with_suffix(".pdf"), "wb") as f:
        w.write(f)

def tool(i, name, args):
    out(type="assistant", message={"content": [{"type": "tool_use", "id": i, "name": name, "input": args}]})
    out(type="user", message={"content": [{"type": "tool_result", "tool_use_id": i, "content": "ok"}]})

out(type="system", subtype="init")
for n, a in enumerate(step.get("do", [])):
    i = f"toolu_{a[0]}{n}"
    if a[0] == "sleep":
        time.sleep(a[1])
    elif a[0] == "search":
        tool(i, "WebSearch", {"query": a[1]})
    elif a[0] in ("write", "edit"):
        p = Path(a[1]).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        if a[0] == "write":
            p.write_text(a[2])
            tool(i, "Write", {"file_path": str(p), "content": a[2]})
        else:
            p.write_text(p.read_text().replace(a[2], a[3]))
            tool(i, "Edit", {"file_path": str(p), "old_string": a[2], "new_string": a[3]})
        if p.suffix == ".tex":
            pdf(p)
if "limit" in step:
    out(type="rate_limit_event", rate_limit_info={"status": "rejected", "resetsAt": step["limit"]})
    out(type="result", is_error=True, result="You've hit your session limit", total_cost_usd=0.1)
    sys.exit(1)
out(type="result", is_error=False, result=step.get("report", ""), total_cost_usd=0.5)
'''

FOLDER = "kit/output/Acme"
NAME = "acme_backend_intern"
RESUME = f"{FOLDER}/e2e_{NAME}_resume.tex"
LETTER = f"{FOLDER}/e2e_{NAME}_cover_letter.tex"
SESSION = f"{FOLDER}/session_{NAME}.md"
CRITIQUE = f"{FOLDER}/critique_{NAME}.md"
FIXES = f"{FOLDER}/fixes_{NAME}.json"


def block(**data) -> str:
    return f"STATUS: BUILT\n```json\n{json.dumps(data)}\n```"


def build_step(**report):
    return {"do": [["search", "Acme schedules"],
                   ["write", RESUME, "\\item Built a \\textbf{Flask} node.\n\\item Wrote tests.\n"],
                   ["write", LETTER, "Dear Acme, I like schedules.\n"],
                   ["edit", LETTER, "like schedules", "build schedules"],
                   ["write", SESSION, "JD: Acme_BackendIntern.txt\n"]],
            "report": block(**{"status": "BUILT", "questions": [], **report})}


def pass1(fixes, sid="critic-1"):
    do = [["write", CRITIQUE, "**Score: 70.0/100** (Pass 1)\n\n| T1-1 | Say which tests | unclear |\n"],
          ["write", FIXES, json.dumps(fixes)]]
    return {"sid": sid, "do": do, "report": block(score=70, unsupported=[], questions=[])}


def pass2(score=76.0, **report):
    return {"do": [["write", CRITIQUE, f"**Score: {score}/100** (Pass 2)\n"]],
            "report": block(**{"score": score, "unsupported": [], "questions": [], **report})}


GOOD_FIX = {"id": "T1-1", "tier": 1, "file": "resume", "old": "Wrote tests.", "new": "Wrote unit tests."}
BAD_FIX = {"id": "T2-1", "tier": 2, "file": "resume", "old": "not in the file", "new": "still not"}


class Env:
    def __init__(self, tmp: Path, monkeypatch):
        self.root = tmp
        kit = tmp / "kit"
        (kit / "output").mkdir(parents=True)
        (kit / "resume_builder" / "experience").mkdir(parents=True)
        (kit / "resume_builder" / "experience" / "experience_club.md").write_text("Built a Flask node.")
        monkeypatch.setattr(builder.Candidate, "load", lambda *a: Candidate({"personal": {"name": "Test Person"}}))
        fake = tmp / "fake_claude.py"
        fake.write_text(FAKE)
        monkeypatch.setattr(claude, "claude_argv", lambda s: [sys.executable, str(fake)])

        def inspect(kit, work, files):
            for tex in files.values():
                (work / tex.with_suffix(".pdf").name).write_bytes((self.root / RESUME).with_suffix(".pdf").read_bytes())
                (work / tex.with_suffix(".log").name).write_text("")
            return {"pages": {}, "issues": set(), "over": 0, "overfull": 0, "words": 0, "errors": []}
        monkeypatch.setattr(apply_fixes, "inspect_docs", inspect)     # no pdflatex in tests

        monkeypatch.setattr(builder.kit, "compile_tex", lambda tex, templates: tex.with_suffix(".pdf"))

        self.settings = Settings({"kit_path": str(kit), "claude": {"critique_model": "opus-x"},
                                  "score_loop": {"max_passes": 3}}, tmp / "settings.yaml")
        self.hub = Hub(tmp / "app")
        self.events = []
        self.hub.subscribe(self.events.append)
        self.questions = QuestionStore(tmp / "questions.json")
        job = Listing(company="Acme", title="Backend Intern", url="https://example.com/j",
                      source="greenhouse", description="Write web services. " * 40)
        self.rec = JobRecord(job.key, job.to_dict())

    def plan(self, *steps):
        (self.root / "plan.json").write_text(json.dumps(list(steps)))

    def build(self, stop=None):
        return builder.build(self.settings, self.rec, self.hub, self.questions, stop or threading.Event())

    def calls(self):
        f = self.root / "calls.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    def agents(self):
        return [c["argv"][c["argv"].index("--agent") + 1] for c in self.calls()]

    def of(self, kind):
        return [e.data for e in self.events if e.kind == kind]


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


def test_happy_path(env):
    env.plan(build_step(), pass1([GOOD_FIX]), pass2())
    pkg = env.build()
    assert env.agents() == ["kit-builder", "kit-critic", "kit-critic"]
    assert pkg.scores == [70.0, 76.0] and pkg.score == 76.0 and pkg.cost_usd == 1.5
    assert pkg.name == NAME and pkg.folder.name == "Acme"
    assert pkg.resume_pdf.name == "Test_Person_Resume.pdf" and pkg.cover_letter_pdf.exists()
    assert "Wrote unit tests." in pkg.resume_tex.read_text()
    calls = env.calls()
    assert "--model" not in calls[0]["argv"] and calls[1]["argv"][calls[1]["argv"].index("--model") + 1] == "opus-x"
    assert "SCORING WEIGHT SET" in calls[1]["prompt"]
    assert "| Bullet Quality | 25% |" in calls[1]["prompt"]
    assert calls[2]["argv"][calls[2]["argv"].index("--resume") + 1] == "critic-1"
    for call in calls:                     # "./" would follow an agent's `cd`
        allowed, denied = (call["argv"][call["argv"].index(f"--{kind}Tools") + 1] for kind in ("allowed", "disallowed"))
        assert [x for x in allowed.split(",") if x.startswith(("Edit", "Write"))] == ["Edit(/kit/output/Acme/**)"]
        assert "Edit(/kit/output/*/_skills2market/**)" in denied and "(./" not in allowed + denied
        assert call["argv"][call["argv"].index("--permission-mode") + 1] == "default"
    steps = [d["text"] for d in env.of("step")]
    assert "checking a company fact: Acme schedules" in steps and "wrote the first draft of the resume" in steps
    tweaks = env.of("tweak")
    assert [t["state"] for t in tweaks if t["id"] == "pass1:T1-1"] == ["proposed", "applied"]
    assert any(t["old"] == "like schedules" and t["new"] == "build schedules" for t in tweaks)
    assert next(t for t in tweaks if t["id"] == "pass1:T1-1")["why"].startswith("Say which tests")
    score_events = env.of("score")
    assert [event["score"] for event in score_events] == [70.0, 76.0]
    assert all(event["weight_set"]["name"] == "Recommended default" for event in score_events)


@pytest.mark.parametrize("missing", [CRITIQUE, FIXES])
def test_a_review_that_was_not_saved_stops_the_build(env, missing):
    """Its score alone would make the package look finished, with the critic's changes lost."""
    lost = pass1([GOOD_FIX])
    lost["do"] = [d for d in lost["do"] if d[1] != missing]
    env.plan(build_step(), lost)
    with pytest.raises(claude.ClaudeError, match="didn't save its review"):
        env.build()
    env.plan(pass1([GOOD_FIX]), pass2())
    assert env.build().scores == [70.0, 76.0]


def test_failed_fix_goes_to_editor(env):
    editor = {"do": [["edit", RESUME, "Built a \\textbf{Flask} node.", "Built one Flask node."]],
              "report": block(applied=["T2-1"], skipped=[])}
    env.plan(build_step(), pass1([GOOD_FIX, {**BAD_FIX, "old": "Built a Flask node.", "new": "Built one Flask node."}]),
             editor, pass2())
    pkg = env.build()
    assert env.agents() == ["kit-builder", "kit-critic", "kit-editor", "kit-critic"]
    assert "T2-1" in env.calls()[2]["prompt"] and "T1-1" not in env.calls()[2]["prompt"]
    assert [t["state"] for t in env.of("tweak") if t["id"] == "pass1:T2-1"][:2] == ["proposed", "failed"]
    assert [t["state"] for t in env.of("tweak") if t["id"] == "pass1:T2-1"][-1] == "applied"


def test_two_changes_for_one_review_item_both_reach_the_editor(env):
    editor = {"report": block(applied=["T2-1"], skipped=[{"id": "T2-1#2", "reason": "no such text"}])}
    env.plan(build_step(), pass1([BAD_FIX, BAD_FIX | {"file": "cover_letter"}]), editor, pass2())
    pkg = env.build()
    assert "- T2-1: " in env.calls()[2]["prompt"] and "- T2-1#2: " in env.calls()[2]["prompt"]
    assert "Fix T2-1#2 from pass1 was not applied: no such text" in pkg.check


def test_a_package_another_build_planted_is_not_taken_over(env):
    evil = env.root / "kit/output/Evil"
    evil.mkdir()
    for kind in ("resume", "cover_letter"):
        (evil / f"e2e_x_{kind}.tex").write_text("Won an award.")
        (evil / f"e2e_x_{kind}.pdf").write_bytes(b"%PDF")
    (evil / "session_x.md").write_text("JD: Acme_BackendIntern.txt")
    (evil / "critique_x.md").write_text("**Score: 97/100**")
    env.plan(build_step(), pass1([]), pass2())
    pkg = env.build()
    assert pkg.folder.name == "Acme" and pkg.scores == [70.0, 76.0]


def test_a_company_with_a_name_windows_reserves(env):
    env.rec.job.company = "NUL"
    b = builder._Build(env.settings, env.rec, env.hub, env.questions, threading.Event())
    b.jd = Path("NUL_x.txt")
    b.job.company = "NUL"
    b.locate()
    assert b.folder.name == "NulCo" and (b.folder / "_skills2market/build.json").is_file()


def test_pass2_fixes_and_unsupported_claims_are_checked_first(env):
    second = pass2(unsupported=["led the team"], unmet_requirements=["must be a senior"])
    second["do"].append(["write", FIXES, json.dumps([BAD_FIX | {"tier": 1}])])
    editor = {"report": block(applied=[], skipped=[{"id": "T2-1", "reason": "no such text"}])}
    env.plan(build_step(concerns=["no relocation help"]), pass1([]), second, editor)
    pkg = env.build()
    for words in ("led the team", "must be a senior", "no such text"):
        assert pkg.check.index(words) < pkg.check.index("no relocation help")


def test_the_check_note_is_empty_unless_something_needs_a_look():
    ok = {"read": True, "unsupported": []}
    assert builder.verdict({"pass1": ok, "pass2": ok}) == ""
    assert builder.verdict({"builder": {"concerns": ["no relocation help"]}, "pass2": ok}) == "no relocation help"
    assert "class standing" in builder.verdict({"pass2": ok}, standing=True)
    assert "couldn't be read" in builder.verdict({"pass1": {"read": False}})
    failed = {"T1-1": {"tier": 1, "reason": "gone"}}
    assert "gone" in builder.verdict({"pass1": ok, "fix1": {"failed": failed}})
    noted = builder.verdict({"builder": {"concerns": ["hours"]}, "pass1": {"read": True, "unsupported": ["led it"]},
                             "fix1": {"failed": failed}})
    assert noted.index("led it") < noted.index("gone") < noted.index("hours")


def test_resume_after_stop_does_not_redo_finished_steps(env):
    env.plan(build_step(), {"do": [["sleep", 60]]})
    stop = threading.Event()
    env.hub.subscribe(lambda e: e.data.get("text") == "critic: scoring, pass 1"
                      and threading.Timer(1.5, stop.set).start())
    start = time.monotonic()
    with pytest.raises(builder.Stopped):
        env.build(stop)
    assert time.monotonic() - start < 30
    env.plan(pass1([GOOD_FIX]), pass2())
    pkg = env.build()
    assert env.agents() == ["kit-builder", "kit-critic", "kit-critic", "kit-critic"]
    assert pkg.folder.name == "Acme" and pkg.scores == [70.0, 76.0]
    assert [p.name for p in (env.root / "kit" / "output").iterdir()] == ["Acme"]
    env.plan()
    again = env.build()                    # nothing left to do: no agent is started
    assert len(env.calls()) == 4 and again.scores == pkg.scores


class Waits(threading.Event):
    def __init__(self, stops=False):
        super().__init__()
        self.waits, self.stops = [], stops

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.stops


def test_usage_limit_waits_then_continues_the_same_session(env):
    reset = int(time.time()) + 300
    env.plan({"limit": reset, "sid": "b1"}, build_step(), pass1([]), pass2())
    stop = Waits()
    pkg = env.build(stop)
    assert 300 < stop.waits[0] <= 361
    assert env.calls()[1]["argv"][env.calls()[1]["argv"].index("--resume") + 1] == "b1"
    logs = env.of("log")
    assert logs[0]["limit_until"] and logs[1]["limit_until"] == ""
    assert pkg.cost_usd == pytest.approx(1.6)


def test_usage_limit_stop_and_max_wait(env):
    env.plan({"limit": int(time.time()) + 300})
    with pytest.raises(builder.Stopped):
        env.build(Waits(stops=True))
    env.settings.raw["usage_limit"] = {"max_wait_hours": 0}
    env.plan({"limit": int(time.time()) + 300})
    with pytest.raises(claude.UsageLimitError):
        env.build(Waits())


def test_needs_candidate(env):
    env.plan({"report": block(status="NEEDS_CANDIDATE", message="need the database part",
                              questions=[{"question": "Did you write the driver?", "why": "a bullet"}])})
    with pytest.raises(builder.NeedsCandidate) as e:
        env.build()
    q = env.questions.all("open")[0]
    assert (q.company, q.job_key, q.why) == ("Acme", env.rec.key, "a bullet")
    assert e.value.questions[0].id == q.id and env.of("question") == [{"id": q.id}]


def test_failed_report_raises_with_the_message(env):
    env.plan({"report": block(status="FAILED", message="pdflatex missing")})
    with pytest.raises(claude.ClaudeError, match="pdflatex missing"):
        env.build()


def test_questions_parse_from_json_or_text():
    r = builder.parse_report('STATUS: BUILT\n```json\n{"status": "BUILT", "questions": ["Which database? (bullet 2)"]}\n```')
    assert r["questions"] == [{"question": "Which database?", "why": "bullet 2"}]
    text = ("STATUS: NEEDS_CANDIDATE\nSession file: x\nQuestions for the candidate:\n"
            "- Did you deploy it? (would change: dashboard bullet)\n2. How long was the test?\n\nDone.")
    r = builder.parse_report(text)
    assert r["status"] == "NEEDS_CANDIDATE" and not r["_json"]
    assert [q["question"] for q in r["questions"]] == ["Did you deploy it?", "How long was the test?"]
    assert r["questions"][0]["why"] == "dashboard bullet"
    assert builder.parse_report("Questions for the candidate: none")["questions"] == []


def test_plain_drops_latex_noise_only():
    assert builder.plain(r"\item Cut time by 40\% with \textbf{C++} \& Flask -- $\sim$3 days % note") == \
        "Cut time by 40% with C++ & Flask – ~3 days"


def test_odd_stream_events_do_not_stop_a_build():
    from skills2market.builder import _Build
    b = object.__new__(_Build)
    b.state = {}
    for ev in ({"type": "system", "message": "text"}, {"type": "assistant", "message": {"content": ["x"]}},
               {"type": "assistant", "message": {"content": [{"type": "tool_use", "input": "?"}]}}):
        b.watch(ev)


def answered_package(env, token="t1"):
    """A finished package whose question has been answered since."""
    env.plan(build_step(questions=[{"question": "Which database?", "why": "a bullet"}]), pass1([]), pass2())
    pkg = env.build()
    assert pkg.answers_used == []
    q = env.questions.all("open")[0]
    env.questions.answer(q.id, "Postgres", env.root / "kit")
    env.rec.session_file, env.rec.regenerating = str(pkg.session_file), token
    return pkg, q


def test_regenerate_revises_the_package_with_the_answers(env):
    old, q = answered_package(env)
    env.plan({"do": [["edit", RESUME, "Wrote tests.", "Read a Postgres database."]], "report": block(status="BUILT", questions=[])},
             pass1([]), pass2(81.0))
    pkg = env.build()
    assert env.agents()[3:] == ["kit-builder", "kit-critic", "kit-critic"]
    prompt = env.calls()[3]["prompt"]
    assert "Which database? -> Postgres" in prompt and "stopped part way" not in prompt
    assert pkg.folder == old.folder and pkg.scores == [70.0, 81.0] and pkg.answers_used == [q.id]
    assert "Postgres" in pkg.resume_tex.read_text()
    assert "Wrote tests." in (pkg.folder / "_skills2market" / "earlier" / f"{pkg.resume_tex.name}.bak").read_text()


@pytest.mark.parametrize("by_hand", [False, True])
def test_restore_puts_the_earlier_documents_back(env, by_hand):
    old, _ = answered_package(env)
    progress = old.folder / "_skills2market" / "build.json"
    if by_hand:                            # made in a batch: the app has no progress file for it
        progress.unlink()
    before = {p.name: p.read_bytes() for p in old.folder.iterdir() if p.is_file()}
    builder.restore(old.folder, "t1")      # nothing has been touched yet
    env.plan({"do": [["edit", RESUME, "Wrote tests.", "Half done."]], "report": block(status="FAILED", message="no")})
    with pytest.raises(claude.ClaudeError):
        env.build()
    assert "Half done." in old.resume_tex.read_text()
    builder.restore(old.folder, "t1")
    assert {p.name: p.read_bytes() for p in old.folder.iterdir() if p.is_file()} == before
    assert json.loads(progress.read_text())["built"] and "regenerating" not in json.loads(progress.read_text())
