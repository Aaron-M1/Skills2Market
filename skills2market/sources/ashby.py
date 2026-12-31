"""Ashby public job board API: api.ashbyhq.com/posting-api/job-board/<org>"""
from __future__ import annotations

from datetime import datetime

from skills2market.models import Listing, html_to_text
from skills2market.sources import is_internship

API = "https://api.ashbyhq.com/posting-api/job-board/{org}"


def fetch(session, entry: dict, settings) -> list[Listing]:
    r = session.get(API.format(org=entry["org"]), timeout=30)
    r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        if not is_internship(j.get("title", "")) or j.get("isListed") is False:
            continue
        pub = j.get("publishedAt")
        loc = j.get("location", "") or ""
        if j.get("isRemote"):
            loc = f"{loc} (Remote)".strip()
        out.append(Listing(
            company=entry.get("company") or entry["org"],
            title=j["title"].strip(),
            url=j.get("jobUrl", ""),
            apply_url=j.get("applyUrl") or j.get("jobUrl", ""),
            source="ashby",
            ats="ashby",
            location=loc,
            posted_at=datetime.fromisoformat(pub.replace("Z", "+00:00")) if pub else None,
            description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", "")),
        ))
    return out
