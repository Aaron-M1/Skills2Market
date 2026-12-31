"""Lever public postings API: api.lever.co/v0/postings/<site>"""
from __future__ import annotations

from datetime import datetime, timezone

from skills2market.models import Listing
from skills2market.sources import is_internship

API = "https://api.lever.co/v0/postings/{site}?mode=json"


def _text(p: dict) -> str:
    parts = [p.get("descriptionPlain", "")]
    for lst in p.get("lists", []) or []:
        from skills2market.models import html_to_text
        parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content', ''))}")
    parts.append(p.get("additionalPlain", ""))
    return "\n\n".join(x.strip() for x in parts if x and x.strip())


def fetch(session, entry: dict, settings) -> list[Listing]:
    r = session.get(API.format(site=entry["site"]), timeout=30)
    r.raise_for_status()
    out = []
    for p in r.json():
        if not is_internship(p.get("text", "")):
            continue
        created = p.get("createdAt")
        out.append(Listing(
            company=entry.get("company") or entry["site"],
            title=p["text"].strip(),
            url=p.get("hostedUrl", ""),
            apply_url=p.get("applyUrl") or p.get("hostedUrl", ""),
            source="lever",
            ats="lever",
            location=(p.get("categories") or {}).get("location", "") or "",
            posted_at=datetime.fromtimestamp(created / 1000, tz=timezone.utc) if created else None,
            description=_text(p),
        ))
    return out
