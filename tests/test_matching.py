"""Fit scored in code, the profile it is scored against, and calls to Claude that wait out a limit."""
from datetime import datetime, timedelta, timezone

import pytest

from skills2market import claude, kit, profile, rank
from skills2market.config import Settings
from skills2market.models import Listing

PROFILE = {
    "degree": "Bachelor of Science Data Science State University May 2030",
    "target_roles": ["Data Science Intern", "Backend Engineering Intern"],
    "strengths": ["Python", "SQL", "pandas", "Flask", "Git", "C++"],
    "gaps": ["Kubernetes", "React"],
    "search_keywords": ["data", "analytics", "backend", "database"],
    "_fingerprint": "fp1",
}


def settings(**over):
    return Settings({"term": "Summer 2027", "min_fit": 60, "strong_fit": 85, **over})


def job(title, desc, **kw):
    return Listing(company=kw.pop("company", "Acme"), title=title, url="https://x", source="greenhouse",
                   description=desc, posted_at=datetime.now(timezone.utc) - timedelta(days=2), **kw)


GOOD = job("Data Science Intern - Summer 2027",
           "Analyze ridership data with Python, SQL and pandas. Build a Flask page on our database. Git. "
           "Some analytics experience is a plus.")
WEB = job("Mobile Design Intern", "Build React screens and deploy services on Kubernetes. TypeScript, CSS.")


def test_rule_fit_ranks_good_over_weak():
    good, web = rank.rule_fit(GOOD, PROFILE, settings()), rank.rule_fit(WEB, PROFILE, settings())
    assert good["fit"] >= 75 and web["fit"] < 60, (good, web)
    assert "SQL" in good["reason"] and "gaps: kubernetes" in web["reason"]
    assert not good["standing_issue"] and not good["ineligible"]


def test_rule_fit_eligibility_flags():
    fit = lambda text, prof=PROFILE: rank.rule_fit(job("Data Science Intern", text), prof, settings())
    assert fit("Must be a rising junior or senior. Python.")["standing_issue"]
    assert fit("Graduating between December 2027 and June 2028. SQL.")["standing_issue"]
    assert fit("Applicants must be currently pursuing a Master's or PhD in statistics.")["ineligible_reason"] == \
        "graduate students only"
    assert not fit("Pursuing a Bachelor's, Master's or PhD. Ability to obtain a clearance.")["ineligible"]
    assert fit("Candidates must hold an active Secret clearance.")["ineligible"]


def test_rules_mode_never_calls_claude(monkeypatch, tmp_path):
    from skills2market import pipeline, sources
    from skills2market.tracker import Tracker
    monkeypatch.setattr(pipeline, "ensure_state_dir", lambda: tmp_path)
    monkeypatch.setattr(profile, "load_or_build", lambda s: PROFILE)
    monkeypatch.setattr(sources, "collect", lambda s: [GOOD, WEB])
    monkeypatch.setattr(sources, "http", lambda: None)
    monkeypatch.setattr(pipeline, "fill_description", lambda sess, j: j)
    monkeypatch.setattr(pipeline, "_write_shortlist", lambda short: None)
    monkeypatch.setattr(claude, "run", lambda *a, **k: pytest.fail("Claude was called"))
    short = pipeline.discover(settings(), Tracker(tmp_path / "apps.csv"), progress=lambda *a: None)
    assert [j.title for j in short] == [GOOD.title]

    seen = []                                    # hybrid: only the best go to Claude

    def fake_fit(jobs, prof, s, batch=10):
        seen.extend(j.title for j in jobs)
        for j in jobs:
            j.fit = 91.0
        return jobs
    monkeypatch.setattr(rank, "score_fit", fake_fit)
    (tmp_path / "fit_cache.json").unlink()
    pipeline.discover(settings(fit_scoring="hybrid"), Tracker(tmp_path / "apps.csv"), progress=lambda *a: None)
    assert seen == [GOOD.title]


TAXONOMY = """# Skills Taxonomy
- **Confirmed NOT experienced:** A/B testing, Rust. Never claim these.
- Top methods: regression, Python, dashboards (Tableau)

| Skill | Proficiency | Evidence | Resume Weight |
|-------|-------------|----------|---------------|
| Python (pandas) | proficient | S1 | HIGH |
| SAS | familiar | C1 | MED |
| Typing | familiar | C2 | LOW |
"""


def small_kit(tmp_path):
    k = tmp_path / "kit"
    (k / "resume_builder/support").mkdir(parents=True)
    (k / "resume_builder/support/skills_taxonomy.md").write_text(TAXONOMY)
    (k / "CLAUDE.md").write_text("| Acme | output/Acme/session_acme_data_intern.md |\n")
    return k


def test_profile_comes_from_the_kit_and_profile_yaml(tmp_path, monkeypatch, candidate):
    monkeypatch.setattr(claude, "run", lambda *a, **k: pytest.fail("Claude was called"))
    monkeypatch.setattr(profile.Candidate, "load", lambda *a: candidate)
    monkeypatch.setattr(profile, "ensure_state_dir", lambda: tmp_path)
    s = settings(kit_path=str(small_kit(tmp_path)))
    p = profile.load_or_build(s)
    assert p["strengths"] == ["Python", "SAS"] and p["gaps"] == ["A/B testing", "Rust"]
    assert p["target_roles"] == candidate.target_roles and "State University" in p["degree"]
    assert "regression" in p["search_keywords"] and p["applied"][0]["role"] == "acme_data_intern"
    assert "no sponsorship needed" in p["preferences"]
    monkeypatch.setattr(profile, "build_rules", lambda s: pytest.fail("the saved profile was still right"))
    assert profile.load_or_build(s) == p


def test_an_acronym_matches_only_as_an_acronym():
    p = {**PROFILE, "strengths": ["SAS", "GIT"]}
    assert "SAS" in rank.rule_fit(job("Data Intern", "SAS required."), p, settings())["reason"]
    assert "SAS" not in rank.rule_fit(job("Data Intern", "A sassy team."), p, settings())["reason"]


def test_save_jd(tmp_path):
    j = Listing(company="Fernwood Transit", title="Data Intern (Summer 2027)", url="https://u", source="lever",
                description="Do things. " * 60)
    p = kit.save_jd(tmp_path, j)
    assert p.name == "FernwoodTransit_DataInternSummer2027.txt"
    assert "Posting URL: https://u" in p.read_text() and "Do things" in p.read_text()


# ---------- Claude ----------

def test_usage_limit_waits_then_retries(monkeypatch):
    replies = [claude.ClaudeError("Claude Code failed (1): Claude AI usage limit reached. Your limit will reset at 3am"),
               claude.ClaudeResult(text="ok")]

    def once(*a, **k):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    slept = []
    monkeypatch.setattr(claude, "_run_once", once)
    monkeypatch.setattr("time.sleep", slept.append)
    assert claude.run(Settings({}), "p", None).text == "ok" and slept == [15 * 60]


def test_usage_limit_gives_up_after_max_wait_and_other_errors_at_once(monkeypatch):
    def fail(text):
        def once(*a, **k):
            raise claude.ClaudeError(text)
        monkeypatch.setattr(claude, "_run_once", once)
    monkeypatch.setattr("time.sleep", lambda s: None)
    fail("usage limit reached")
    with pytest.raises(claude.UsageLimitError):
        claude.run(Settings({"usage_limit": {"retry_minutes": 60, "max_wait_hours": 2}}), "p", None)
    fail("tool not allowed")
    with pytest.raises(claude.ClaudeError) as e:
        claude.run(Settings({}), "p", None)
    assert not isinstance(e.value, claude.UsageLimitError)


def test_answers_are_kept_and_unknown_is_left_out(tmp_path):
    claude.record_answers(tmp_path, [("How many riders?", "900 a week"), ("Was it audited?", "")], "Acme | Data Intern")
    note = (tmp_path / claude.ANSWERS_NOTE).read_text(encoding="utf-8")
    assert "900 a week" in note and "leave it out" in note and "Acme | Data Intern" in note
