"""Which application platform a listing is on."""
from types import SimpleNamespace

import pytest

from skills2market import platforms

SHORT = "https://go.vansh.nyc/1"


@pytest.mark.parametrize("listing,expected", [
    ({"url": "https://acme.wd1.myworkdayjobs.com/en-US/x/job/1"}, "workday"),
    ({"url": "https://job-boards.greenhouse.io/acme/jobs/1", "ats": ""}, "greenhouse"),
    ({"url": "https://acme.com/careers?gh_jid=12", "ats": "other"}, "greenhouse"),
    ({"url": "https://careers.acme.com/1", "ats": "greenhouse"}, "greenhouse"),       # the source knew
    ({"url": "https://acme.eightfold.ai/careers/job/1", "ats": "other"}, "eightfold"),
    ({"url": "https://workforcenow.adp.com/x", "ats": ""}, "adp"),
    ({"url": "https://acme.com/jobs/1", "ats": "other"}, "company"),
    ({"url": "https://notlever.co/jobs", "ats": "other"}, "company"),                 # only looks like lever.co
    ({"url": "https://acme.com/?next=jobs.lever.co", "ats": "other"}, "company"),
    ({"url": SHORT, "ats": "other"}, "unknown"),
    ({"url": SHORT, "ats": "other", "extra": {"final_url": "https://jobs.lever.co/a/1"}}, "lever"),
    ({"url": "https://[bad", "ats": ""}, "company"), ({}, "unknown")])
def test_platform_of_a_listing(listing, expected):
    assert platforms.of(listing) == expected


def test_every_platform_has_a_badge():
    assert all(platforms.icon(p).read_bytes().startswith(b"\x89PNG") for p in platforms.PLATFORMS)
    assert platforms.icon("../x") == platforms.icon("unknown")


def test_follow_stops_before_the_employers_page():
    asked = []

    def get(url, **kw):
        asked.append(url)
        assert kw["allow_redirects"] is False
        return SimpleNamespace(is_redirect=True, headers={"Location": "https://jobs.lever.co/a/1"})
    assert platforms.follow(SimpleNamespace(get=get), SHORT) == "https://jobs.lever.co/a/1" and asked == [SHORT]


def test_follow_gives_nothing_when_it_fails():
    def broken(url, **kw):
        raise OSError("offline")
    assert platforms.follow(SimpleNamespace(get=broken), SHORT) == ""
    dead = SimpleNamespace(get=lambda url, **kw: SimpleNamespace(is_redirect=False, headers={}))
    assert platforms.follow(dead, SHORT) == ""
    odd = SimpleNamespace(get=lambda url, **kw: SimpleNamespace(is_redirect=True, headers={"Location": "file:///c:/x"}))
    assert platforms.follow(odd, SHORT) == ""
