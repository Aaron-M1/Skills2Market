"""Short links to a known ATS, Oracle Recruiting postings, and closed Workday postings (offline)."""
import pytest

from skills2market.sources.enrich import DescriptionError, fetch_description
from tests.test_jd_fetch import BODY, QUALS, FakeSession, Resp, listing

SHORT = "https://go.example.com/1Wb"
WORKDAY = "https://acme.wd5.myworkdayjobs.com/External/job/Houston-TX/Intern_R1"
API = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External/job/Houston-TX/Intern_R1"
ORACLE = "https://x.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/Main/job/42"


def landed(html):
    r = Resp(text=html)
    r.url = WORKDAY       # requests sets this to the URL after redirects
    return r


def test_short_link_uses_the_api_of_the_site_it_lands_on():
    s = FakeSession({SHORT: landed("<html><body></body></html>"),
                     API: Resp(data={"jobPostingInfo": {"jobDescription": f"<p>{BODY}</p>"}})})
    j = listing(SHORT, "other")
    assert "services in Python" in fetch_description(s, j)
    assert (j.url, j.ats, j.extra) == (SHORT, "other", {})


def test_closed_workday_posting_is_reported_as_closed():
    s = FakeSession({SHORT: landed("<script>window.workday = { postingAvailable: false }</script>")})
    with pytest.raises(DescriptionError) as e:
        fetch_description(s, listing(SHORT, "other"))
    assert "posting is closed" in str(e.value)
    assert s.calls == [SHORT]


def test_oracle_posting_includes_qualifications():
    item = {"ExternalDescriptionStr": f"<p>{BODY}</p>", "ExternalResponsibilitiesStr": None,
            "ExternalQualificationsStr": f"<p>{QUALS}</p>"}
    s = FakeSession({"https://x.fa.ocs.oraclecloud.com/hcmRestApi/": Resp(data={"items": [item]})})
    text = fetch_description(s, listing(ORACLE, "other"))
    assert "booking software" in text and QUALS in text
    assert "%2242%22,siteNumber=Main" in s.calls[0]


def test_oracle_posting_that_is_gone_fails_clearly():
    s = FakeSession({"https://x.fa.ocs.oraclecloud.com/hcmRestApi/": Resp(data={"items": []}),
                     ORACLE: Resp(text="<html><body></body></html>")})
    with pytest.raises(DescriptionError) as e:
        fetch_description(s, listing(ORACLE, "other"))
    assert "oracle API: only 0 characters" in str(e.value)
