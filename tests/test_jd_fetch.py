"""Full job description fetching (mocked HTTP; the sandbox can't reach job sites)."""
import json

import pytest
import requests

from skills2market import kit
from skills2market.models import Listing
from skills2market.sources import enrich
from skills2market.sources.enrich import DescriptionError, ensure_description, fetch_description

BODY = ("You will develop booking software for the city's public library. "
        "Responsibilities include services in Python, writing unit tests, "
        "and supporting the front desk team. ") * 4
QUALS = "Pursuing a B.S. in Information Systems. Experience with C, C++ or Python."


class Resp:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, timeout=None, **kw):
        self.calls.append(url)
        for prefix, resp in self.routes.items():
            if url.startswith(prefix):
                return resp
        return Resp(404)


def listing(url, ats, description=""):
    return Listing(company="Acme Library", title="Web Intern", url=url,
                   source="github_list", ats=ats, description=description)


def test_greenhouse_api():
    s = FakeSession({"https://boards-api.greenhouse.io/v1/boards/acme/jobs/123":
                     Resp(data={"content": f"&lt;p&gt;{BODY}&lt;/p&gt;&lt;ul&gt;&lt;li&gt;{QUALS}&lt;/li&gt;&lt;/ul&gt;"})})
    text = fetch_description(s, listing("https://job-boards.greenhouse.io/acme/jobs/123", "greenhouse"))
    assert "front desk" in text and "• Pursuing a B.S." in text and "<" not in text


def test_greenhouse_embed_with_board_token():
    s = FakeSession({"https://boards-api.greenhouse.io/v1/boards/acme/jobs/55": Resp(data={"content": BODY})})
    j = listing("https://boards.greenhouse.io/embed/job_app?for=acme&token=55&gh_jid=55", "greenhouse")
    assert "booking software" in fetch_description(s, j)


def test_lever_api_includes_lists():
    data = {"descriptionPlain": BODY, "lists": [{"text": "Qualifications", "content": f"<li>{QUALS}</li>"}],
            "additionalPlain": "Equal opportunity employer."}
    s = FakeSession({"https://api.lever.co/v0/postings/acme/0f8fad5b-d9cb-469f-a165-70867728950e": Resp(data=data)})
    text = fetch_description(s, listing(
        "https://jobs.lever.co/acme/0f8fad5b-d9cb-469f-a165-70867728950e/apply", "lever"))
    assert "Qualifications" in text and "Pursuing a B.S." in text and "Equal opportunity" in text


def test_ashby_api_finds_posting_by_id():
    jid = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
    data = {"jobs": [{"id": "other", "descriptionPlain": "wrong job " * 100},
                     {"id": jid, "descriptionPlain": BODY}]}
    s = FakeSession({"https://api.ashbyhq.com/posting-api/job-board/acme": Resp(data=data)})
    text = fetch_description(s, listing(f"https://jobs.ashbyhq.com/acme/{jid}", "ashby"))
    assert text.startswith("You will develop") and "wrong job" not in text


def test_workday_api_from_url():
    s = FakeSession({"https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External/job/Houston-TX/Intern_R1":
                     Resp(data={"jobPostingInfo": {"jobDescription": f"<p>{BODY}</p>"}})})
    j = listing("https://acme.wd5.myworkdayjobs.com/en-US/External/job/Houston-TX/Intern_R1", "workday")
    assert "services in Python" in fetch_description(s, j)


def test_company_page_jsonld():
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "Organization", "name": "Acme"},
        {"@type": "JobPosting", "title": "Intern", "description": f"<p>{BODY}</p>"}]}
    html = f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head>' \
           '<body><nav>Home Careers Login</nav><p>short</p></body></html>'
    s = FakeSession({"https://careers.acme.com/job/1": Resp(text=html)})
    text = fetch_description(s, listing("https://careers.acme.com/job/1", "other"))
    assert "booking software" in text and "Login" not in text


def test_company_page_main_content_without_nav():
    html = (f"<html><body><header>Acme Careers Sign in</header><nav>Jobs Teams</nav>"
            f"<main><h1>Web Intern</h1><p>{BODY}</p></main><footer>© Acme</footer></body></html>")
    s = FakeSession({"https://careers.acme.com/job/2": Resp(text=html)})
    text = fetch_description(s, listing("https://careers.acme.com/job/2", "other"))
    assert "booking software" in text and "Sign in" not in text and "© Acme" not in text


def test_api_failure_falls_back_to_page():
    html = f"<html><body><article>{BODY}</article></body></html>"
    s = FakeSession({"https://boards-api.greenhouse.io": Resp(500),
                     "https://job-boards.greenhouse.io/acme/jobs/9": Resp(text=html)})
    text = fetch_description(s, listing("https://job-boards.greenhouse.io/acme/jobs/9", "greenhouse"))
    assert "booking software" in text


def test_fails_clearly_when_nothing_found():
    s = FakeSession({"https://careers.acme.com/job/3": Resp(text="<html><body><div id=root></div></body></html>")})
    with pytest.raises(DescriptionError) as e:
        fetch_description(s, listing("https://careers.acme.com/job/3", "other"))
    assert "Acme Library" in str(e.value) and "posting page: only" in str(e.value)


def test_a_site_that_refuses_readers_is_told_apart():
    """Some sites answer 403 to anything but a person's browser; a missing page is another matter."""
    for status, blocked in ((403, True), (404, False)):
        response = Resp(status)

        def refuse(r=response, code=status):
            raise requests.HTTPError(f"HTTP {code}", response=type("R", (), {"status_code": code})())
        response.raise_for_status = refuse
        s = FakeSession({"https://careers.refuses.example/careers/search/job/1": response})
        with pytest.raises(DescriptionError) as e:
            fetch_description(s, listing("https://careers.refuses.example/careers/search/job/1", "other"))
        assert e.value.blocked is blocked


def test_ensure_skips_fetch_when_full_and_fill_never_raises():
    s = FakeSession({})
    j = listing("https://careers.acme.com/job/4", "other", description=BODY)
    ensure_description(s, j)
    assert s.calls == []
    stub = listing("https://careers.acme.com/job/5", "other", description="Intern role")
    enrich.fill_description(s, stub)
    assert "HTTP 404" in stub.extra["description_error"]


def test_save_jd_refuses_stub_and_replaces_old_stub(tmp_path):
    j = listing("https://u", "other", description="Intern role")
    with pytest.raises(DescriptionError):
        kit.save_jd(tmp_path, j)
    assert not (tmp_path / "JDs" / f"{j.slug()}.txt").exists()

    # a header-only file left by an older run gets rewritten with the full text
    old = tmp_path / "JDs" / f"{j.slug()}.txt"
    old.write_text("Company: Acme Library\nTitle: Web Intern\nLocation: Houston\n"
                   "Posting URL: https://u\nDate posted: unknown\nSaved by skills2market: 2026-12-11T10:00\n\n"
                   + "-" * 60 + "\n\n\n", encoding="utf-8")
    j.description = BODY
    p = kit.save_jd(tmp_path, j)
    assert "front desk" in kit.jd_body(p)

    # a full file is kept as is on reruns
    j.description = "different " * 100
    kit.save_jd(tmp_path, j)
    assert "front desk" in kit.jd_body(p)
