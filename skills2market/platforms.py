"""Which application platform (applicant tracking system) a listing uses, for showing and filtering.

`Listing.ats` stays what the code can read and fill in. This covers many more platforms, and only by name.
The badges in platform_icons/ are our own lettered images, not the companies' logos. After adding a
platform here, run `python tools/make_platform_icons.py`.
"""
from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from skills2market.models import detect_ats

log = logging.getLogger(__name__)
ICONS = Path(__file__).parent / "platform_icons"

# id: (name, letters on the badge, badge colour, domains)
PLATFORMS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "workday": ("Workday", "W", "#0b5cab", ("myworkdayjobs.com", "myworkdaysite.com")),
    "greenhouse": ("Greenhouse", "G", "#1a7f5a", ("greenhouse.io",)),
    "lever": ("Lever", "L", "#4a4f57", ("lever.co",)),
    "ashby": ("Ashby", "A", "#5b43c6", ("ashbyhq.com",)),
    "smartrecruiters": ("SmartRecruiters", "SR", "#2e7d32", ("smartrecruiters.com",)),
    "oracle": ("Oracle", "O", "#b3341f", ("oraclecloud.com", "taleo.net")),
    "eightfold": ("Eightfold", "8", "#00727f", ("eightfold.ai",)),
    "icims": ("iCIMS", "iC", "#12507b", ("icims.com",)),
    "successfactors": ("SuccessFactors", "SF", "#7a5200", ("successfactors.com", "successfactors.eu", "sapsf.com")),
    "avature": ("Avature", "Av", "#a02c6d", ("avature.net",)),
    "paylocity": ("Paylocity", "PL", "#b04a00", ("paylocity.com",)),
    "paycom": ("Paycom", "PC", "#00694b", ("paycomonline.net", "paycomonline.com")),
    "adp": ("ADP", "ADP", "#c21f2c", ("adp.com",)),
    "ukg": ("UKG", "UKG", "#005151", ("ultipro.com", "ukg.com", "ukg.net")),
    "dayforce": ("Dayforce", "D", "#2f4bb8", ("dayforcehcm.com",)),
    "jazzhr": ("JazzHR", "J", "#7b3fa0", ("applytojob.com",)),
    "jobvite": ("Jobvite", "Jv", "#9a3412", ("jobvite.com",)),
    "workable": ("Workable", "Wb", "#00695c", ("workable.com",)),
    "bamboohr": ("BambooHR", "B", "#4d7c0f", ("bamboohr.com",)),
    "rippling": ("Rippling", "R", "#6b2147", ("rippling.com",)),
    "teamtailor": ("Teamtailor", "T", "#be185d", ("teamtailor.com",)),
    "trinet": ("TriNet", "TN", "#a83c00", ("trinethire.com",)),
    "company": ("Company website", "Co", "#59616c", ()),
    "unknown": ("Not known yet", "?", "#7a828d", ()),
}
SHORT_LINKS = ("go.vansh.nyc",)      # the community lists' own redirects


def _on(url: str, domains) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in domains)


def of_url(url: str) -> str:
    """The platform a link belongs to, or "" when the link doesn't say."""
    for name, (_, _, _, domains) in PLATFORMS.items():
        if _on(url, domains):
            return name
    return "greenhouse" if url and detect_ats(url) == "greenhouse" and "gh_jid=" in url.lower() else ""


def of(listing: dict) -> str:
    """The platform id for a saved listing: its links first, then what the source said."""
    links = [str(u) for u in ((listing.get("extra") or {}).get("final_url"), listing.get("apply_url"),
                              listing.get("url")) if u]
    if found := next((p for u in links if (p := of_url(u))), ""):
        return found
    if (ats := listing.get("ats") or "") in PLATFORMS:
        return ats
    return "company" if any(u.startswith("http") and not _on(u, SHORT_LINKS) for u in links) else "unknown"


def name(platform: str) -> str:
    return PLATFORMS.get(platform, PLATFORMS["unknown"])[0]


def icon(platform: str) -> Path:
    return ICONS / f"{platform if platform in PLATFORMS else 'unknown'}.png"


def short_link(listing: dict) -> str:
    """The link to follow to learn the platform, or "" when that isn't needed."""
    if of(listing) != "unknown":
        return ""
    return next((u for u in (listing.get("apply_url"), listing.get("url")) if u and _on(u, SHORT_LINKS)), "")


def follow(session, url: str) -> str:
    """Where a short link leads, or "". It reads redirects only and never opens the employer's page."""
    try:
        for _ in range(4):
            r = session.get(url, timeout=8, allow_redirects=False)
            url = urljoin(url, r.headers.get("Location") or "") if r.is_redirect else ""
            if not url.startswith(("http://", "https://")):
                return ""
            if not _on(url, SHORT_LINKS):
                return url
    except Exception as e:                  # offline, or the short link service is down: tried again next time
        log.info("short link not followed: %s", type(e).__name__)
    return ""
