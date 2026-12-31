"""AI-use policy flag and the check that a posting is still open."""
from types import SimpleNamespace

import requests

from skills2market import pipeline
from skills2market.models import Listing
from skills2market.policy import ai_policy
from skills2market.sources.enrich import posting_status
from skills2market.tracker import Tracker

GH = "https://boards.greenhouse.io/acme/jobs/123"


class Web:
    def __init__(self, status=200, text="", data=None, url=None):
        self.status_code, self.text, self.data, self.url = status, text, data, url

    def get(self, url, **kw):
        self.url = self.url or url
        return self

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=SimpleNamespace(status_code=self.status_code))


def job(url=GH, **kw):
    return Listing(company="Acme", title="Data Intern", url=url, source="x", **kw)


def test_ai_policy():
    limit = ("You are welcome to check your spelling with AI tools, but they must not be used to write "
             "your answers or during an interview.")
    assert ai_policy("About us.\n" + limit) == limit
    assert ai_policy("We may use artificial intelligence (AI) tools to review applications. These tools "
                     "do not replace human judgment.") == ""
    assert ai_policy("Explore applications of AI-based tools. You must not submit late.") == ""
    assert ai_policy(None) == ""


def test_posting_status():
    long = "Build reports. " * 60
    assert posting_status(Web(data={"content": long}), job()) == "open"
    assert posting_status(Web(404), job()) == "closed"
    assert posting_status(Web(403), job()) == "unknown"
    assert posting_status(Web(500), job()) == "unknown"
    page = "https://acme.com/careers/1"
    assert posting_status(Web(text="<p>This position has been filled.</p>"), job(page)) == "closed"
    assert posting_status(Web(text="<p>Careers at Acme</p>"), job(page)) == "unknown"
    ashby = "https://jobs.ashbyhq.com/acme/00000000-0000-0000-0000-000000000000"
    assert posting_status(Web(data={"jobs": []}), job(ashby)) == "closed"
    assert posting_status(Web(500), job(ashby)) == "unknown"


def test_recheck_only_finished_packages(tmp_path, monkeypatch):
    t = Tracker(tmp_path / "a.csv")
    t.update(job(), "generated")
    other = job(GH + "4")
    other.title = "Web Intern"
    t.update(other, "handed_off")
    monkeypatch.setattr(pipeline.sources, "http", lambda: Web(404))
    out = pipeline.recheck(t, progress=lambda *_: None)
    assert [(r["url"], s) for r, s in out] == [(GH, "closed")]
    assert t.get(job().key)["status"] == "generated"
