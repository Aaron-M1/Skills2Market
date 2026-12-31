"""Fetch a listing's full job description from the posting itself.

Order of attempts:
  1. the ATS's public JSON API (Greenhouse, Lever, Ashby, Workday, Oracle)
  2. the posting page's schema.org JobPosting JSON-LD (most career sites embed it)
  3. the main content of the posting page
A short link is followed first: if it lands on a known ATS, that ATS's API is used.

`fill_description` is best effort (used while scoring fit). `ensure_description`
is strict: it raises DescriptionError when no real description can be found, so
the pipeline never writes a JD file that is only a header.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

from skills2market.models import Listing, detect_ats, html_to_text

MIN_CHARS = 400          # below this, a "description" is a stub (title, location, a link)
MAX_CHARS = 30000


class DescriptionError(RuntimeError):
    """No full job description could be fetched for a listing."""
    blocked = False      # the site refuses automated readers (some do), so trying again won't help


# ---------- URL parsing ----------

def greenhouse_ids(url: str) -> tuple[str, str] | None:
    u = urlparse(url)
    m = re.search(r"/([^/]+)/jobs/(\d+)", u.path)
    if "greenhouse.io" in u.netloc and m:
        return m.group(1), m.group(2)
    q = parse_qs(u.query)
    if "gh_jid" in q:
        board = q.get("for", [""])[0]
        return board, q["gh_jid"][0]
    return None


def lever_ids(url: str) -> tuple[str, str] | None:
    m = re.search(r"jobs\.(?:eu\.)?lever\.co/([^/?#]+)/([0-9a-f-]{36})", url)
    return (m.group(1), m.group(2)) if m else None


def ashby_ids(url: str) -> tuple[str, str] | None:
    m = re.search(r"ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", url)
    return (m.group(1), m.group(2)) if m else None


def workday_api(url: str) -> tuple[str, str] | None:
    from skills2market.sources.workday import parse_site
    try:
        base, tenant, site = parse_site(url)
    except ValueError:
        return None
    path = urlparse(url).path
    m = re.search(r"(/job/.+?)(/apply.*)?$", path)
    if not m:
        return None
    return f"{base}/wday/cxs/{tenant}/{site}", m.group(1)


def oracle_ids(url: str) -> tuple[str, str, str] | None:
    """Oracle Recruiting -> (base, site, requisition id)."""
    u = urlparse(url)
    m = re.search(r"/hcmUI/CandidateExperience/(?:[^/]+/)?sites/([^/]+)/(?:job|requisitions/preview)/(\d+)", u.path)
    return (f"{u.scheme}://{u.netloc}", m.group(1), m.group(2)) if m else None


def api_for(url: str) -> str:
    """Name of the fetcher that handles this posting URL ("other" if none does)."""
    return "oracle" if oracle_ids(url) else detect_ats(url)


# ---------- per-ATS fetchers ----------

def _greenhouse(session, job: Listing) -> str:
    ids = greenhouse_ids(job.url) or greenhouse_ids(job.apply_url or "")
    if not ids or not ids[0]:
        return ""            # gh_jid on a company site with no board token: use the page
    r = session.get(f"https://boards-api.greenhouse.io/v1/boards/{ids[0]}/jobs/{ids[1]}", timeout=30)
    r.raise_for_status()
    return html_to_text(r.json().get("content", ""))


def _lever(session, job: Listing) -> str:
    ids = lever_ids(job.url) or lever_ids(job.apply_url or "")
    if not ids:
        return ""
    host = "api.eu.lever.co" if "eu.lever.co" in job.url else "api.lever.co"
    r = session.get(f"https://{host}/v0/postings/{ids[0]}/{ids[1]}", timeout=30)
    r.raise_for_status()
    from skills2market.sources.lever import _text
    return _text(r.json())


def _ashby(session, job: Listing) -> str:
    ids = ashby_ids(job.url) or ashby_ids(job.apply_url or "")
    if not ids:
        return ""
    from skills2market.sources.ashby import API
    r = session.get(API.format(org=ids[0]), timeout=30)
    r.raise_for_status()
    for j in r.json().get("jobs", []):
        if j.get("id") == ids[1] or ids[1] in (j.get("jobUrl") or ""):
            return j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))
    return ""


def _workday(session, job: Listing) -> str:
    from skills2market.sources.workday import fetch_description
    if "api" not in job.extra:
        ids = workday_api(job.url)
        if not ids:
            return ""
        job.extra["api"], job.extra["path"] = ids
    return fetch_description(session, job)


def _oracle(session, job: Listing) -> str:
    """The page is rendered by JavaScript; this is the public endpoint it loads the posting from."""
    ids = oracle_ids(job.url)
    if not ids:
        return ""
    base, site, req = ids
    r = session.get(f"{base}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
                    f"?expand=all&onlyData=true&finder=ById;Id=%22{req}%22,siteNumber={site}", timeout=30)
    r.raise_for_status()
    items = r.json().get("items") or [{}]
    parts = [html_to_text(items[0].get(f"External{k}Str") or "")
             for k in ("Description", "Responsibilities", "Qualifications")]
    return "\n\n".join(p for p in parts if p)


FETCHERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "workday": _workday,
            "oracle": _oracle}


# ---------- generic page ----------

def _jsonld_description(html: str) -> str:
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                types = d.get("@type")
                types = types if isinstance(types, list) else [types]
                if "JobPosting" in types and d.get("description"):
                    return html_to_text(str(d["description"]))
                stack.extend(v for k, v in d.items() if k == "@graph" or isinstance(v, (dict, list)))
    return ""


def _main_content(html: str) -> str:
    s = re.sub(r"(?is)<(script|style|noscript|svg|head|nav|header|footer|form)\b.*?</\1>", "", html)
    for tag in ("main", "article"):
        m = re.search(rf"(?is)<{tag}\b[^>]*>(.*)</{tag}>", s)
        if m and len(html_to_text(m.group(1))) >= MIN_CHARS:
            return html_to_text(m.group(1))
    m = re.search(r'(?is)<[^>]+(?:id|class)="[^"]*(?:job-?description|jobdescription|posting-?description|job-?details)[^"]*"[^>]*>(.*)', s)
    if m and len(html_to_text(m.group(1))) >= MIN_CHARS:
        return html_to_text(m.group(1))
    m = re.search(r"(?is)<body\b[^>]*>(.*)</body>", s)
    return html_to_text(m.group(1) if m else s)


def _page(session, job: Listing) -> str:
    url = job.url or job.apply_url
    if not url:
        return ""
    r = session.get(url, timeout=30)
    r.raise_for_status()
    html = r.text
    if re.search(r"postingAvailable:\s*false", html):     # Workday's page for a removed posting
        raise DescriptionError("the posting is closed (Workday says it is no longer available)")
    final = getattr(r, "url", None) or url
    ats = api_for(final)
    if final != url and ats != job.ats and ats in FETCHERS:      # a short link to a known ATS
        try:
            text = FETCHERS[ats](session, replace(job, url=final, ats=ats, extra=dict(job.extra)))
        except Exception as e:
            page = _jsonld_description(html) or _main_content(html)
            if not is_full(page):
                raise DescriptionError(f"{ats} API for {final}: {e}") from e
            return page
        if is_full(text):
            return text
    return _jsonld_description(html) or _main_content(html)


# ---------- public ----------

def is_full(text: str | None) -> bool:
    return bool(text) and len(text.strip()) >= MIN_CHARS


def fetch_description(session, job: Listing) -> str:
    """Return the full description text, or raise DescriptionError saying what was tried."""
    errors = []
    attempts = []
    blocked = False
    ats = job.ats if job.ats in FETCHERS else api_for(job.url)
    if ats in FETCHERS:
        attempts.append((f"{ats} API", FETCHERS[ats]))
    attempts.append(("posting page", _page))
    for name, fn in attempts:
        try:
            text = (fn(session, job) or "").strip()
        except Exception as e:  # network error, 404, bad JSON
            errors.append(f"{name}: {e}")
            blocked = blocked or getattr(getattr(e, "response", None), "status_code", None) in (401, 403, 429)
            continue
        if is_full(text):
            return text[:MAX_CHARS]
        errors.append(f"{name}: only {len(text)} characters")
    error = DescriptionError(
        f"Could not fetch the job description for {job.company} | {job.title} ({job.url}). "
        + "; ".join(errors))
    error.blocked = blocked
    raise error


CLOSED_RE = re.compile(r"no longer (accepting applications|available|open|active)|(position|job|posting|role) "
                       r"(has been|is|was) (now )?(filled|closed|removed)|postingAvailable:\s*false", re.I)


def _try_page(session, url: str):
    try:
        r = session.get(url, timeout=30)
        r.raise_for_status()
        return r
    except Exception:
        return None


def posting_status(session, job: Listing) -> str:
    """"open", "closed" or "unknown". Closed needs evidence; a network error or a blocked page is unknown."""
    def gone(e: Exception) -> bool:
        return getattr(getattr(e, "response", None), "status_code", None) in (404, 410)

    url, ats, page = job.url or job.apply_url or "", api_for(job.url or job.apply_url or ""), None
    if not url:
        return "unknown"
    if ats not in FETCHERS:                       # a company page, or a short link to a known ATS
        try:
            page = session.get(url, timeout=30)
            page.raise_for_status()
        except Exception as e:
            return "closed" if gone(e) else "unknown"
        url = getattr(page, "url", None) or url
        ats = api_for(url)
    if ats in FETCHERS:
        try:
            text = FETCHERS[ats](session, replace(job, url=url, ats=ats, extra=dict(job.extra)))
        except Exception as e:
            if gone(e):
                return "closed"
            text = None                           # Workday answers 403 here; its page may say more
            page = page or _try_page(session, url)
        if is_full(text):
            return "open"
        if ats == "ashby" and ashby_ids(url) and text is not None:   # the board loaded without this job
            return "closed"
    if page is None:
        return "unknown"
    if CLOSED_RE.search(html_to_text(page.text)) or "postingAvailable: false" in page.text:
        return "closed"
    return "open" if is_full(_jsonld_description(page.text)) else "unknown"


def ensure_description(session, job: Listing) -> Listing:
    """Strict: make sure job.description holds the full posting text, or raise DescriptionError."""
    if is_full(job.description):
        return job
    job.description = fetch_description(session, job)
    job.extra.pop("description_error", None)
    return job


def fill_description(session, job: Listing) -> Listing:
    """Best effort, for fit scoring: never raises; records the reason on failure."""
    try:
        ensure_description(session, job)
    except Exception as e:
        job.extra["description_error"] = str(e)
    return job
