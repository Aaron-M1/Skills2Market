"""Workday career sites, via the JSON endpoints the public site itself uses.

Configured as the public URL, e.g. https://acme.wd1.myworkdayjobs.com/Acme_Careers
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from skills2market.models import Listing, html_to_text
from skills2market.sources import is_internship

PAGE = 20


def parse_site(url: str) -> tuple[str, str, str]:
    """-> (base, tenant, site). Handles optional locale segment like /en-US/."""
    u = urlparse(url)
    tenant = u.netloc.split(".")[0]
    parts = [p for p in u.path.split("/") if p]
    parts = [p for p in parts if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
    if not parts:
        raise ValueError(f"No Workday site name in {url}")
    return f"{u.scheme}://{u.netloc}", tenant, parts[0]


def parse_posted_on(text: str, now: datetime | None = None) -> datetime | None:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago'."""
    now = now or datetime.now(timezone.utc)
    t = (text or "").lower()
    if "today" in t:
        return now
    if "yesterday" in t:
        return now - timedelta(days=1)
    m = re.search(r"(\d+)\+?\s*day", t)
    if m:
        return now - timedelta(days=int(m.group(1)))
    return None


def _post(session, url: str, body: dict, tries: int = 4):
    """Workday rate-limits (429) quickly; back off and retry."""
    for i in range(tries):
        r = session.post(url, json=body, timeout=30)
        if r.status_code != 429:
            break
        time.sleep(int(r.headers.get("Retry-After", 0) or 0) or 5 * (i + 1))
    if r.status_code == 422:
        raise ValueError(f"Workday rejected the site name; check the URL in settings.yaml ({url})")
    r.raise_for_status()
    return r


def fetch(session, entry: dict, settings) -> list[Listing]:
    base, tenant, site = parse_site(entry["url"])
    api = f"{base}/wday/cxs/{tenant}/{site}"
    out: list[Listing] = []
    offset = 0
    max_age = int(settings.get("max_age_days", 45))
    while offset < 200:
        r = _post(session, f"{api}/jobs", {"appliedFacets": {}, "limit": PAGE,
                                            "offset": offset, "searchText": "intern"})
        time.sleep(1)
        data = r.json()
        posts = data.get("jobPostings", [])
        for p in posts:
            if not is_internship(p.get("title", "")):
                continue
            posted = parse_posted_on(p.get("postedOn", ""))
            if posted and (datetime.now(timezone.utc) - posted).days > max_age:
                continue
            path = p.get("externalPath", "")
            out.append(Listing(
                company=entry.get("company") or tenant,
                title=p["title"].strip(),
                url=f"{base}/{site}{path}",
                apply_url=f"{base}/{site}{path}/apply",
                source="workday",
                ats="workday",
                location=p.get("locationsText", ""),
                posted_at=posted,
                extra={"api": api, "path": path},
            ))
        offset += PAGE
        if len(posts) < PAGE or offset >= data.get("total", 0):
            break
    return out


def fetch_description(session, listing: Listing) -> str:
    api, path = listing.extra.get("api"), listing.extra.get("path")
    if not api or not path:
        return ""
    r = session.get(f"{api}{path}", timeout=30)
    r.raise_for_status()
    info = r.json().get("jobPostingInfo", {})
    return html_to_text(info.get("jobDescription", ""))
