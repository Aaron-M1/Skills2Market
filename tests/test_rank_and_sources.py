from datetime import datetime, timedelta, timezone

from skills2market import rank
from skills2market.config import Settings
from skills2market.kit import parse_score
from skills2market.models import Listing, detect_ats, html_to_text
from skills2market.sources import dedupe, github_lists
from skills2market.sources.enrich import greenhouse_ids, workday_api
from skills2market.sources.workday import parse_posted_on, parse_site
from skills2market.tracker import looks_like_past_application


def settings(**over):
    raw = {"term": "Summer 2027", "max_age_days": 45, "include_keywords": ["software", "data"],
           "exclude_keywords": ["marketing"], "min_fit": 70, "strong_fit": 85}
    raw.update(over)
    return Settings(raw)


def job(title, **kw):
    kw.setdefault("posted_at", datetime.now(timezone.utc) - timedelta(days=2))
    return Listing(company=kw.pop("company", "Acme"), title=title, url="https://x", source="greenhouse", **kw)


def test_term_ok():
    assert rank.term_ok(job("Software Intern - Summer 2027"), "Summer 2027")
    assert rank.term_ok(job("Data Software Intern"), "Summer 2027")
    assert not rank.term_ok(job("Software Intern - Summer 2026"), "Summer 2027")
    assert not rank.term_ok(job("Software Co-op (Fall 2027)"), "Summer 2027")


def test_rule_filter():
    s = settings()
    jobs = [job("Software Engineering Intern"), job("Marketing Intern"),
            job("Data Intern", location="Toronto, Canada"),
            job("Software Intern", posted_at=datetime.now(timezone.utc) - timedelta(days=90)),
            job("Mechanical Intern")]
    keep, dropped = rank.rule_filter(jobs, s, set())
    assert [j.title for j in keep] == ["Software Engineering Intern"]
    assert len(dropped) == 4


def test_linkedin_postings_skipped():
    li, own = job("Data Software Intern"), job("Data Software Intern")
    li.url = "https://www.linkedin.com/jobs/view/123"
    own.url = "https://acme.com/jobs/1?utm_source=linkedin.com"
    keep, dropped = rank.rule_filter([li, own], settings(), set())
    assert keep == [own] and "LinkedIn" in dropped[0][1]


def test_shortlist_standing():
    s = settings()
    a, b, c = job("A software intern"), job("B software intern"), job("C software intern")
    a.fit, b.fit, c.fit = 90, 80, 60
    b.extra["standing_issue"] = True
    assert [j.title for j in rank.shortlist([a, b, c], s)] == ["A software intern"]
    b.fit = 88
    assert len(rank.shortlist([a, b, c], s)) == 2


def test_workday_parsing():
    assert parse_site("https://acme.wd1.myworkdayjobs.com/en-US/Acme_External_Site") == (
        "https://acme.wd1.myworkdayjobs.com", "acme", "Acme_External_Site")
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert parse_posted_on("Posted Today", now) == now
    assert parse_posted_on("Posted 3 Days Ago", now) == now - timedelta(days=3)
    assert parse_posted_on("Posted 30+ Days Ago", now) == now - timedelta(days=30)
    assert workday_api("https://acme.wd1.myworkdayjobs.com/Careers/job/Texas/Software-Intern_R123") == (
        "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Careers", "/job/Texas/Software-Intern_R123")


def test_detect_ats_and_ids():
    assert detect_ats("https://job-boards.greenhouse.io/acme/jobs/123") == "greenhouse"
    assert detect_ats("https://jobs.lever.co/beta/abc") == "lever"
    assert detect_ats("https://jobs.ashbyhq.com/x/y") == "ashby"
    assert detect_ats("https://a.wd5.myworkdayjobs.com/x") == "workday"
    assert greenhouse_ids("https://job-boards.greenhouse.io/acme/jobs/123") == ("acme", "123")


def test_html_to_text():
    t = html_to_text("&lt;p&gt;Hello&lt;/p&gt;<ul><li>C++</li><li>Python</li></ul>")
    assert "Hello" in t and "• C++" in t


def test_dedupe_prefers_ats():
    a = job("Software Intern", company="Acme")
    a.source = "github_list"
    b = job("Software Intern", company="ACME")
    b.source = "greenhouse"
    out = dedupe([a, b])
    assert len(out) == 1 and out[0].source == "greenhouse"


class FakeResp:
    def __init__(self, data, code=200):
        self._d, self.status_code = data, code

    def json(self):
        return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, data, code=200):
        self.data, self.code = data, code

    def get(self, *a, **k):
        return FakeResp(self.data, self.code)


def test_github_list_term_filter():
    data = [
        {"company_name": "Acme", "title": "Software Intern", "url": "https://jobs.lever.co/acme/1",
         "terms": ["Summer 2027"], "active": True, "date_posted": 1796000000, "locations": ["Austin, TX"]},
        {"company_name": "Old", "title": "Intern", "url": "https://x", "terms": ["Summer 2026"], "active": True},
        {"company_name": "Closed", "title": "Intern", "url": "https://x", "terms": ["Summer 2027"], "active": False},
    ]
    out = github_lists.fetch(FakeSession(data), "u", settings())
    assert [j.company for j in out] == ["Acme"] and out[0].ats == "lever"
    assert github_lists.fetch(FakeSession([], 404), "u", settings()) == []


CRITIQUE = """**Date:** 2027-01-15 | **Pass:** 1 | **Score: 81.2 / 100**

| Part | Score | Weight | Points | Why |
|---|---|---|---|---|
| Keywords | 8.1 | 100% | 8.1 | x |
| **Total** | | **100%** | **81.2** | |
"""


def test_parse_score():
    assert parse_score(CRITIQUE) == 81.2
    assert parse_score("| **Total** | | **100%** | **78.3** |") == 78.3


def test_past_application_detection():
    past = ["acme_analytics_intern", "beta_data_design_intern"]
    assert looks_like_past_application(job("Analytics Engineering Intern", company="Acme Industries"), past)
    assert not looks_like_past_application(job("Mission Planning Intern", company="Acme"), past)
    assert not looks_like_past_application(job("Analytics Intern", company="Gamma"), past)


def test_claude_prompt_goes_through_stdin(monkeypatch):
    """Long prompts must not be on the command line (Windows 32k limit)."""
    import subprocess

    from skills2market import claude
    seen = {}

    def fake_run(args, **kw):
        seen["args"], seen["input"] = args, kw.get("input")
        return subprocess.CompletedProcess(args, 0, stdout='{"result": "[]"}', stderr="")

    monkeypatch.setattr(claude.subprocess, "run", fake_run)
    monkeypatch.setattr(claude, "claude_bin", lambda s: "claude")
    big = "x" * 100_000
    claude.run(Settings({}), big, cwd=__import__("pathlib").Path("."), tools=[])
    assert seen["input"] == big
    assert all(len(a) < 5000 for a in seen["args"])


def test_workday_retries_429(monkeypatch):
    from skills2market.sources import workday
    monkeypatch.setattr(workday.time, "sleep", lambda s: None)

    class R:
        def __init__(self, code):
            self.status_code, self.headers = code, {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

    codes = iter([429, 429, 200])

    class S:
        def post(self, *a, **k):
            return R(next(codes))

    assert workday._post(S(), "u", {}).status_code == 200


def test_same_posting_different_title_suffix_dedupes():
    a = job("Data Science Intern", company="Fernwood Transit")
    b = job("Data Science Intern Summer 2027", company="Fernwood Transit USA, Inc.")
    c = job("Data Science Internship (Summer 2027)", company="Fernwood Transit")
    assert a.key == b.key == c.key
    assert job("Design Intern", company="Fernwood Transit").key != a.key


def test_relevance_prefers_title_hits():
    kws = ["data science", "software", "design"]
    assert rank.relevance(job("Data Science Intern"), kws) > rank.relevance(
        job("Intern", description="some software work"), kws)
