"""Listing sources. Each returns a list of Listing objects for the configured term."""
from __future__ import annotations

import logging
from typing import Callable

import requests

from skills2market.models import Listing

log = logging.getLogger(__name__)

USER_AGENT = "Skills2Market/0.1 (personal internship search tool)"


def http() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def collect(settings) -> list[Listing]:
    from skills2market.sources import ashby, github_lists, greenhouse, lever, workday

    jobs: list[Listing] = []
    runners: list[tuple[str, Callable]] = [
        ("github_lists", github_lists.fetch),
        ("greenhouse", greenhouse.fetch),
        ("lever", lever.fetch),
        ("ashby", ashby.fetch),
        ("workday", workday.fetch),
    ]
    session = http()
    failed: list[str] = []
    for name, fn in runners:
        for entry in settings.get(f"sources.{name}", []) or []:
            try:
                found = fn(session, entry, settings)
                log.info("%s %s: %d postings", name, entry, len(found))
                jobs.extend(found)
            except Exception as e:  # one bad source must not stop the run
                failed.append(f"{name}:{entry.get('company', entry) if isinstance(entry, dict) else entry}")
                log.info("%s %s failed: %s", name, entry, e)
    if failed:
        print(f"  {len(failed)} sources failed ({', '.join(failed)}); "
              "run `python -m skills2market sources check` for details")
    return dedupe(jobs)


def dedupe(jobs: list[Listing]) -> list[Listing]:
    """Keep one listing per company+title, preferring a direct ATS source."""
    rank = {"greenhouse": 0, "lever": 0, "ashby": 0, "workday": 0, "github_list": 1}
    best: dict[str, Listing] = {}
    for j in jobs:
        cur = best.get(j.key)
        if cur is None or rank.get(j.source, 2) < rank.get(cur.source, 2):
            if cur and not j.posted_at:
                j.posted_at = cur.posted_at
            best[j.key] = j
    return list(best.values())


def is_internship(title: str) -> bool:
    t = title.lower()
    return any(w in t for w in ("intern", "co-op", "coop", "co op"))
