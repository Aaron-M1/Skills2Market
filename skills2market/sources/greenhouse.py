"""Greenhouse public job board API: boards-api.greenhouse.io/v1/boards/<token>/jobs"""
from __future__ import annotations

from datetime import datetime

from skills2market.models import Listing, html_to_text
from skills2market.sources import is_internship

API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"


def fetch(session, entry: dict, settings) -> list[Listing]:
    r = session.get(API.format(token=entry["token"]), timeout=30)
    r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        if not is_internship(j.get("title", "")):
            continue
        posted = j.get("first_published") or j.get("updated_at")
        out.append(Listing(
            company=entry.get("company") or entry["token"],
            title=j["title"].strip(),
            url=j.get("absolute_url", ""),
            apply_url=j.get("absolute_url", ""),
            source="greenhouse",
            ats="greenhouse",
            location=(j.get("location") or {}).get("name", ""),
            posted_at=datetime.fromisoformat(posted) if posted else None,
            description=html_to_text(j.get("content", "")),
            extra={"board_token": entry["token"], "job_id": j.get("id")},
        ))
    return out
