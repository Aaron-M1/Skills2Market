"""The desktop app's engine, with the builder and the network faked."""
import threading
import time
from types import SimpleNamespace

import pytest

from skills2market import engine as eng
from skills2market.config import Settings
from skills2market.models import Listing
from skills2market.store import Hub, JobRecord, JobStore, Question, QuestionStore
from skills2market.tracker import Tracker


def package(**kw):
    base = dict(check="", score=80.0, scores=[80.0], answers_used=[], score_weight_sets=[], cost_usd=0,
                session_file="s", resume_pdf="r", cover_letter_pdf="c")
    return SimpleNamespace(**{**base, **kw})


@pytest.fixture
def e(tmp_path, monkeypatch):
    import skills2market.tracker
    state = tmp_path / "state"
    state.mkdir()
    for mod in (eng, skills2market.tracker):
        monkeypatch.setattr(mod, "ensure_state_dir", lambda: state)
    monkeypatch.setattr(eng.workspace, "prepare", lambda: tmp_path)
    settings = Settings.load(tmp_path / "settings.yaml")          # the shipped defaults
    settings.raw["kit_path"] = str(tmp_path / "kit")
    (tmp_path / "kit").mkdir()
    x = eng.Engine(settings, Hub(state / "app"), JobStore(state / "app" / "jobs.json"),
                   QuestionStore(state / "q.json"))
    monkeypatch.setattr(x, "_posting_status", lambda rec: "open")
    monkeypatch.setattr(x, "_discover_due", lambda: False)
    monkeypatch.setattr(x, "_describe", lambda rec: rec)
    monkeypatch.setattr(x, "_cannot_apply", lambda rec: "")
    monkeypatch.setattr(x, "_keep_awake", lambda on: None)
    yield x
    x.shutdown(5)


def add(e, company, stage="ready", fit=90, **kw):
    job = Listing(company=company, title="Software Intern", url="https://x.test/1", source="t", fit=fit,
                  description=kw.pop("description", ""))
    e.jobs.put(JobRecord(job.key, job.to_dict(), stage=stage, resume_pdf="r.pdf" if stage != "found" else "", **kw))
    return job.key


def wait(e, key, *stages, t=8):
    end = time.time() + t
    while time.time() < end:
        if e.jobs.get(key).stage in stages:
            return e.jobs.get(key)
        time.sleep(0.05)
    raise AssertionError(f"still {e.jobs.get(key).stage}: {e.jobs.get(key).note}")


def test_short_links_are_followed_for_the_platform_only(e, monkeypatch):
    k = add(e, "Acme")
    before = {**e.jobs.get(k).listing, "url": "https://go.vansh.nyc/1", "apply_url": "https://go.vansh.nyc/1", "ats": "other"}
    e.jobs.update(k, listing=before)
    updated = e.jobs.get(k).updated
    monkeypatch.setattr(eng.platforms, "follow", lambda session, url: "https://a.wd1.myworkdayjobs.com/x")
    e._find_platforms()
    after = e.jobs.get(k).listing
    assert eng.platforms.of(before) == "unknown" and eng.platforms.of(after) == "workday"
    assert after["apply_url"] == before["apply_url"] and after["ats"] == "other" and e.jobs.get(k).updated == updated


def test_auto_create_stops_at_the_daily_cap_but_picked_jobs_do_not(e, monkeypatch):
    from skills2market import builder
    monkeypatch.setattr(builder, "build", lambda *a: package())
    e.set_setting("packages_per_day", 2)
    keys = [add(e, f"Company {n}", stage="found", fit=90 - n) for n in range(4)]
    e.auto_create = True
    e.start()
    wait(e, keys[0], "ready")
    wait(e, keys[1], "ready")
    time.sleep(2.5)
    assert [e.jobs.get(k).stage for k in keys[2:]] == ["found", "found"]
    assert e.status()["built_today"] == 2 == e.status()["cap"]
    e.create([keys[3]])
    wait(e, keys[3], "ready")
    assert e.jobs.get(keys[2]).stage == "found" and e.status()["built_today"] == 3


def test_auto_create_is_off_and_nothing_starts_by_itself(e, monkeypatch):
    from skills2market import builder
    monkeypatch.setattr(builder, "build", lambda *a: pytest.fail("nobody asked for this"))
    k = add(e, "Acme", stage="found")
    e.start()
    time.sleep(1.5)
    assert not e.auto_create and e.jobs.get(k).stage == "found"


def test_answering_the_last_question_continues_the_build(e, monkeypatch):
    from skills2market import builder
    k = add(e, "Asks", stage="found")

    def build(settings, rec, hub, questions, stop):
        if not questions.all("answered", k):
            questions.add(Question("Which database?", company="Asks", job_key=k))
            raise builder.NeedsCandidate(questions.all("open", k))
        return package()
    monkeypatch.setattr(builder, "build", build)
    e.start()
    e.create([k])
    assert wait(e, k, "needs_you").waiting_for == "build"
    e.answer(e.questions.all("open", k)[0].id, "Postgres")
    wait(e, k, "ready")
    assert "Postgres" in (e.settings.kit_path / "knowledge_base/notes/skills2market_answers.md").read_text(encoding="utf-8")


def test_skip_during_build_wins(e, monkeypatch):
    from skills2market import builder
    began, go = threading.Event(), threading.Event()

    def build(*a):
        began.set()
        go.wait(5)
        return package()
    monkeypatch.setattr(builder, "build", build)
    k = add(e, "Acme", stage="found")
    e.start()
    e.create([k])
    assert began.wait(5)
    e.skip(k)
    go.set()
    time.sleep(1)
    assert e.jobs.get(k).stage == "skipped"


def test_auto_create_builds_and_never_applies(e, monkeypatch):
    from skills2market import builder
    monkeypatch.setattr(builder, "build", lambda *a: package(check="note", scores=[78.0, 80.0]))
    k = add(e, "Acme", stage="found")
    e.auto_create = True
    e.start()
    assert wait(e, k, "ready").scores == [78.0, 80.0]
    time.sleep(1.5)
    assert e.jobs.get(k).stage == "ready" and Tracker().get(k)["status"] == "generated"


def test_one_posting_under_two_names_is_queued_once(e):
    text = "Build dashboards for schedules. " * 30
    jobs = [Listing(company=c, title="Data Intern", url="u", source="t", description=text, fit=90)
            for c in ("Fernwood", "Fernwood Labs")]
    assert e._add_found(jobs) == 1
    assert "Same posting as Fernwood" in e.jobs.get(jobs[1].key).note


def test_unmet_rule_needs_a_real_quote(e, monkeypatch, candidate):
    from skills2market import eligibility
    text = "Requirements:\n- Must be graduating within one year\n- Senior standing preferred"
    monkeypatch.setattr(eligibility.claude, "ask_json", lambda *a, **k: {"unmet": [
        {"quote": "Must be graduating within one year", "kind": "graduation_window", "reason": "graduates 2030"},
        {"quote": "PhD students only", "kind": "graduate_students_only", "reason": "made up"}]})
    assert [u["kind"] for u in eligibility.unmet(e.settings, candidate, text)] == ["graduation_window"]


def test_a_site_that_blocks_readers_asks_for_the_description(e, monkeypatch):
    from skills2market import builder
    from skills2market.sources.enrich import DescriptionError
    tries, built = [], []

    def describe(rec):
        if not rec.job.description:
            tries.append(1)
            error = DescriptionError("403")
            error.blocked = True
            raise error
        return rec

    def build(settings, rec, *a):
        built.append(rec.job.description)
        return package()
    monkeypatch.setattr(e, "_describe", describe)
    monkeypatch.setattr(builder, "build", build)
    k = add(e, "Acme", stage="found")
    e.start()
    e.create([k])
    r = wait(e, k, "needs_you", "failed")
    assert r.stage == "needs_you" and "doesn't let apps read" in r.note and r.waiting_for == "description" and len(tries) == 1
    with pytest.raises(ValueError):
        e.describe(k, "Data intern")
    text = "Write reports for the planning team. " * 20
    e.describe(k, text)
    assert wait(e, k, "ready").scores == [80.0] and built == [text.strip()]


def test_damaged_state_file_is_kept_aside(tmp_path):
    p = tmp_path / "q.json"
    p.write_text("[{", encoding="utf-8")
    assert QuestionStore(p).all() == []
    assert (tmp_path / "q.json.bad").read_text(encoding="utf-8") == "[{"


def test_a_damaged_fit_cache_does_not_stop_the_search(tmp_path, monkeypatch):
    from skills2market import pipeline
    monkeypatch.setattr(pipeline, "ensure_state_dir", lambda: tmp_path)
    (tmp_path / "fit_cache.json").write_text('{"a": {}}}', encoding="utf-8")      # two writers at once left this
    assert pipeline._fit_cache() == {}
    pipeline._save_fit_cache({"b": {"fit": 70}})
    assert pipeline._fit_cache() == {"b": {"fit": 70}}


def test_a_failed_search_is_shown_until_one_works(e, monkeypatch):
    from skills2market import pipeline
    (eng.ensure_state_dir() / "app").mkdir(exist_ok=True)
    e.auto_create = True

    def boom(*a):
        raise RuntimeError("no network")
    monkeypatch.setattr(pipeline, "discover", boom)
    e._discover()
    note = e.status()["idle_note"]
    assert "failed" in note and "no network" in note and "tries again" in note
    monkeypatch.setattr(pipeline, "discover", lambda *a: [])
    e._discover()
    assert "no new matches" in e.status()["idle_note"]
    add(e, "Acme", stage="found")
    assert e.status()["idle_note"] == ""


def test_an_outage_does_not_use_up_the_whole_queue(e, monkeypatch):
    from skills2market import builder

    def build(*a):
        raise RuntimeError("no network")
    monkeypatch.setattr(builder, "build", build)
    e.settings.raw["packages_at_once"] = 1
    keys = [add(e, f"Company {n}", stage="found") for n in range(6)]
    e.start()
    e.create(keys)
    time.sleep(6)
    stages = [e.jobs.get(k).stage for k in keys]
    assert stages.count("failed") <= 1 and stages.count("queued") >= 5
    assert "in a row failed" in e.status()["idle_note"]
    e.unpause()
    assert e.status()["idle_note"] == ""


def finished_questions(e, tmp_path, company="Acme", stage="ready", **kw):
    """A job with documents, one answered document question and one open."""
    session = tmp_path / "kit" / "output" / company / "session_x.md"
    session.parent.mkdir(parents=True)
    session.write_text("x")
    k = add(e, company, stage=stage, session_file=str(session), check="old check", **kw)
    qs = [Question(t, company=company, job_key=k) for t in ("Which database?", "How many people?")]
    e.questions.add(*qs)
    e.answer(qs[0].id, "Postgres")
    return k, qs


def test_regenerate_waits_for_the_last_question(e, tmp_path, monkeypatch):
    from skills2market import builder
    k, qs = finished_questions(e, tmp_path)
    with pytest.raises(ValueError, match="unanswered"):
        e.regenerate(k)
    e.answer(qs[1].id, "")                       # "I don't know" finishes it too

    def build(settings, rec, hub, questions, stop):
        assert rec.regenerating
        return package(session_file=rec.session_file, check="new", resume_pdf="new.pdf", answers_used=[q.id for q in qs])
    monkeypatch.setattr(builder, "build", build)
    e.regenerate(k)
    assert e.jobs.get(k).stage == "queued"
    e.start()
    r = wait(e, k, "ready")
    assert (r.resume_pdf, r.check, r.regenerating) == ("new.pdf", "new", "")
    with pytest.raises(ValueError):              # nothing new to add
        e.regenerate(k)


@pytest.mark.parametrize("how", ["fails", "stopped", "skipped", "closed"])
def test_an_unfinished_regeneration_keeps_the_earlier_documents(e, tmp_path, monkeypatch, how):
    from skills2market import builder
    k, qs = finished_questions(e, tmp_path)
    e.dismiss(qs[1].id)
    restored, running = [], threading.Event()
    monkeypatch.setattr(builder, "restore", lambda folder, token: restored.append((folder.name, bool(token))))

    def build(settings, rec, hub, questions, stop):
        running.set()
        if how == "fails":
            raise RuntimeError("boom")
        stop.wait(5)
        raise builder.Stopped()
    monkeypatch.setattr(builder, "build", build)
    if how == "closed":
        monkeypatch.setattr(e, "_posting_status", lambda rec: "closed")
    e.regenerate(k)
    e.start()
    if how in ("stopped", "skipped"):
        assert running.wait(5)
        (e.stop_job if how == "stopped" else e.skip)(k)
    r = wait(e, k, {"skipped": "skipped", "closed": "closed"}.get(how, "ready"))
    end = time.time() + 5
    while e.jobs.get(k).regenerating and time.time() < end:
        time.sleep(0.05)
    assert restored == [("Acme", True)] and not r.regenerating and r.resume_pdf == "r.pdf" and r.check == "old check"
    if how in ("fails", "stopped"):
        assert "earlier documents are kept" in r.note


def test_a_locked_file_is_said_not_hidden(e, tmp_path, monkeypatch):
    from skills2market import builder
    k, qs = finished_questions(e, tmp_path)
    e.dismiss(qs[1].id)

    def locked(folder, token):
        raise PermissionError("open in Acrobat")
    monkeypatch.setattr(builder, "restore", locked)
    e.regenerate(k)
    e.stop_job(k)
    r = e.jobs.get(k)
    assert r.stage == "failed" and "Close any" in r.note


def test_regenerating_survives_a_restart(e, tmp_path):
    k, qs = finished_questions(e, tmp_path)
    e.dismiss(qs[1].id)
    Tracker().update(e.jobs.get(k).job, "generated", folder=e.jobs.get(k).session_file)
    e.regenerate(k)
    e._recover()
    assert e.jobs.get(k).stage == "queued" and e.jobs.get(k).regenerating
