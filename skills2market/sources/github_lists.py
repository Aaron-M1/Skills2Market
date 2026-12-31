"""Community internship lists (listings.json files)."""
from __future__ import annotations

from datetime import datetime, timezone

from skills2market.models import Listing, detect_ats


def fetch(session, url: str, settings) -> list[Listing]:
    r = session.get(url, timeout=60)
    if r.status_code == 404:
        return []  # repo for this season doesn't exist yet
    r.raise_for_status()
    term = settings.term.lower()
    out = []
    for j in r.json():
        if not j.get("active", True) or j.get("is_visible") is False:
            continue
        terms = [t.lower() for t in j.get("terms", []) or []]
        if terms and term not in terms:
            continue
        posted = j.get("date_posted") or j.get("date_updated")
        link = j.get("url", "")
        out.append(Listing(
            company=j.get("company_name", "").strip(),
            title=j.get("title", "").strip(),
            url=link,
            apply_url=link,
            source="github_list",
            ats=detect_ats(link),
            location="; ".join(j.get("locations", []) or []),
            posted_at=datetime.fromtimestamp(posted, tz=timezone.utc) if posted else None,
            extra={"list": url, "sponsorship": j.get("sponsorship", "")},
        ))
    return out
