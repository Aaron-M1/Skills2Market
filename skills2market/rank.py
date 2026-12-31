"""Filter listings with cheap rules, then score fit against the profile.

Fit scoring is plain code by default (`fit_scoring: rules`), so `discover` uses no
Claude tokens. `hybrid` adds a Claude rescore of only the top few; `claude` is the
old all-Claude behaviour.
"""
from __future__ import annotations

import json
import re

from skills2market import claude
from skills2market.eligibility import levels_named, own_level
from skills2market.models import Listing

SEASONS = ("spring", "summer", "fall", "autumn", "winter")
US_HINTS = re.compile(
    r"\b(united states|usa|u\.s\.|remote|[A-Z][a-z]+,\s*[A-Z]{2}\b|AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b")
NON_US = re.compile(r"\b(canada|toronto|vancouver|ontario|united kingdom|london|uk|india|"
                    r"bangalore|germany|berlin|munich|france|paris|australia|sydney|singapore|"
                    r"japan|tokyo|israel|tel aviv|ireland|dublin|netherlands|poland|mexico)\b", re.I)


def term_ok(job: Listing, term: str) -> bool:
    """Reject only when the posting clearly names a different term."""
    season, _, year = term.lower().partition(" ")
    text = f"{job.title}\n{job.description[:1500]}".lower()
    if f"{season} {year}" in text or f"{season} '{year[-2:]}" in text:
        return True
    title = job.title.lower()
    other_years = {y for y in re.findall(r"\b20\d\d\b", title) if y != year}
    if other_years and year not in title:
        return False
    other_seasons = [s for s in SEASONS if s != season and s in title]
    if other_seasons and season not in title:
        return False
    return True


def location_ok(job: Listing) -> bool:
    loc = job.location or ""
    if not loc:
        return True
    if US_HINTS.search(loc):
        return True
    return not NON_US.search(loc)


def relevance(job: Listing, keywords: list[str]) -> int:
    """Cheap pre-score so fit scoring (and description fetches) go to the most promising postings first."""
    title, desc = job.title.lower(), job.description[:5000].lower()
    score = 0
    for k in keywords:
        k = k.lower()
        if re.search(rf"\b{re.escape(k)}\b", title):
            score += 3
        elif k in desc:
            score += 1
    return score


def rule_filter(jobs: list[Listing], settings, already_applied: set[str]) -> tuple[list[Listing], list[tuple[Listing, str]]]:
    inc = [k.lower() for k in settings.get("include_keywords", [])]
    exc = [k.lower() for k in settings.get("exclude_keywords", [])]
    max_age = float(settings.get("max_age_days", 45))
    keep, dropped = [], []
    for j in jobs:
        t = j.title.lower()
        reason = None
        if j.key in already_applied:
            reason = "already handled"
        elif re.match(r"https?://([\w-]+\.)*linkedin\.com/", j.url or "", re.I):
            reason = "LinkedIn posting (Easy Apply is not used)"
        elif any(k in t for k in exc):
            reason = "excluded keyword in title"
        elif inc and not any(k in f"{t} {j.description[:3000].lower()}" for k in inc):
            reason = "no target keyword"
        elif j.age_days is not None and j.age_days > max_age:
            reason = f"posted {j.age_days:.0f} days ago"
        elif not term_ok(j, settings.term):
            reason = f"not {settings.term}"
        elif not location_ok(j):
            reason = "outside the US"
        (dropped.append((j, reason)) if reason else keep.append(j))
    keep.sort(key=lambda j: (j.age_days if j.age_days is not None else 999))
    return keep, dropped


FIT_PROMPT = """\
You screen internship postings for one candidate. Candidate profile:
{profile}

For each posting below, judge how strong a fit it is for this candidate for a
{term} internship (0-100). 90+ = squarely in their strongest evidence;
70-89 = solid fit worth a tailored application; below 70 = weak.
Also flag hard eligibility problems (wrong term, requires a degree level or class
standing the candidate won't have, non-US, requires clearance they don't hold).
Postings requiring junior/senior standing are still allowed but set
"standing_issue": true.

Return a JSON list: [{{"key": ..., "fit": int, "reason": "one sentence",
"standing_issue": bool, "ineligible": bool, "ineligible_reason": ""}}]

Postings:
{postings}
"""


def score_fit(jobs: list[Listing], profile: dict, settings, batch: int = 10) -> list[Listing]:
    prof = {k: v for k, v in profile.items() if not k.startswith("_")}
    for i in range(0, len(jobs), batch):
        chunk = jobs[i:i + batch]
        postings = "\n\n".join(
            f"### key={j.key}\n{j.company} | {j.title} | {j.location}\n{j.description[:3500]}"
            for j in chunk)
        result = claude.ask_json(settings, FIT_PROMPT.format(
            profile=json.dumps(prof, indent=1), term=settings.term, postings=postings),
            settings.kit_path, tools=[])
        by_key = {r.get("key"): r for r in result if isinstance(r, dict)}
        for j in chunk:
            _apply(j, by_key.get(j.key, {}))
    return jobs


# ---------- rule-based fit (no tokens) ----------

def _terms(items) -> list[str]:
    """Flatten profile entries like 'UART / serial' or 'CAN bus' into match terms.
    Case is kept so acronyms (CAN, C, SPI) can be matched case-sensitively."""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            it = " ".join(str(v) for v in it.values())
        it = re.sub(r"\(.*?\)", "", str(it))
        for part in re.split(r"[,;/]|\band\b", it):
            part = re.sub(r"\s+", " ", part).strip(" .:-")
            if 1 <= len(part) <= 40:
                out.append(part)
            # acronyms inside longer names: "CAN bus" -> CAN, "ADC sensor input" -> ADC
            out += [w for w in re.findall(r"\b[A-Z][A-Z0-9+]{1,5}\b", part) if w != part]
    seen, uniq = set(), []
    for t in out:
        k = t if _acronym(t) else t.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq


def _acronym(term: str) -> bool:
    return len(term) <= 6 and bool(re.fullmatch(r"[A-Z][A-Z0-9+#]*", term))


def _has(term: str, text: str, raw: str = "") -> bool:
    """text is lowercased; raw keeps case for acronyms ("CAN" must not match "can")."""
    if _acronym(term):
        return re.search(rf"(?<![\w+#&-]){re.escape(term)}(?![\w+#&-])", raw or text) is not None
    if re.fullmatch(r"[a-z0-9 ]+", term):
        return re.search(rf"\b{re.escape(term)}\b", text) is not None
    return term in text   # C++, C#, .NET etc. don't sit on word boundaries


# Words that say nothing about the field, so sharing one isn't a match ("Tax Analyst" and "Security Analyst").
ROLE_STOP = set("""intern interns internship engineer engineering summer spring fall winter co op coop student and of the in for
    analyst associate assistant specialist coordinator manager representative technician trainee program undergraduate""".split())
SAME = {"hr": "human resources", "it": "information technology", "ml": "machine learning", "pr": "public relations",
        "ux": "user experience", "ai": "artificial intelligence", "swe": "software"}

STANDING_RE = re.compile(
    r"\b(rising |current(ly)? (a )?)?(junior|senior)s?\b[^.\n]{0,40}\b(standing|year|status|or above|or higher|level)|"
    r"\b(3rd|third|4th|fourth|final)[- ]year\b|\bjunior or senior\b|\bupperclass", re.I)
GRAD_RE = re.compile(r"graduat\w*[^.\n]{0,60}?\b(20\d\d)\b", re.I)
GRAD_ONLY_RE = re.compile(r"\b(currently )?(pursuing|enrolled in)( a)? (master'?s|m\.s\.|ph\.?d|graduate degree)", re.I)
BACHELOR_RE = re.compile(r"bachelor|b\.s\.|undergrad", re.I)
CLEARANCE_RE = re.compile(r"\b(must|required to) (have|hold|possess)[^.\n]{0,30}\b(active|current)\b[^.\n]{0,20}"
                          r"(secret|ts/sci|top secret)\b", re.I)


def _role_words(text: str) -> set[str]:
    """The words of a job title that name its field."""
    words = set(re.findall(r"[a-z+#]+", text.lower()))
    for short, full in SAME.items():
        if short in words or set(full.split()) <= words:
            words |= {short, *full.split()}
    return words - ROLE_STOP


def _roles(profile: dict) -> list[str]:
    """Target roles, or the major until some are picked."""
    return _terms(profile.get("target_roles")) or _terms([profile["major"]] if profile.get("major") else [])


def search_terms(profile: dict, settings) -> list[str]:
    """What decides which postings are scored first: the target roles, then the knowledge base's keywords."""
    words = sorted({w for r in _roles(profile) for w in _role_words(r)})
    return list(dict.fromkeys([*words, *(profile.get("search_keywords") or []), *settings.get("include_keywords", [])]))


def _standing_issue(text: str, profile: dict, term: str) -> bool:
    """The posting wants a higher class year than the candidate's. Not known is not an issue."""
    mine = own_level(str(profile.get("class_standing_summer") or ""), _grad_year(profile), term)
    if not mine:
        return False
    for m in STANDING_RE.finditer(text):
        start = max(text.rfind(c, 0, m.start()) for c in ".\n") + 1
        end = min((i for c in ".\n" if (i := text.find(c, m.end())) >= 0), default=len(text))
        if (levels := levels_named(text[start:end])) and mine < min(levels):
            return True
    return False


def _share(found: int, known: int, full: float) -> float:
    """Part of the points earned. With fewer than `full` terms on record, little is known either way, so up to
    half is given; a new user's matches aren't lost, and adding a skill never costs much."""
    return min(1.0, max(found / full, 0.5 * (1 - known / full)))


def _grad_year(profile: dict) -> int | None:
    years = re.findall(r"\b20\d\d\b", json.dumps(profile.get("degree", "")))
    return int(years[-1]) if years else None


def rule_fit(job: Listing, profile: dict, settings) -> dict:
    """Score 0-100 from keyword evidence. Returns the same shape Claude used to."""
    w = {"base": 25, "title": 30, "skills": 30, "keywords": 10, "preferred": 10, "gap": 4,
         **(settings.get("fit_rules.weights", {}) or {})}
    title = job.title.lower()
    desc = job.description[:8000].lower()
    text = f"{title}\n{desc}"

    roles = _roles(profile)
    role_words = {x for r in roles for x in _role_words(r)}
    title_words = _role_words(title)
    pref = [p.lower() for p in settings.get("fit_rules.preferred") or []]
    role_hit = (any(re.search(rf"\b{re.escape(r.lower())}(?!\w)", title) for r in roles) or bool(role_words & title_words)
                or any(_has(p, title) for p in pref))
    title_pts = w["title"] if role_hit else 0

    raw = f"{job.title}\n{job.description[:8000]}"
    mine = _terms(profile.get("strengths"))
    strengths = [t for t in mine if _has(t, text, raw)]
    skill_pts = w["skills"] * _share(len(strengths), len(mine), float(settings.get("fit_rules.skills_for_full", 6)))

    kws = _terms([*(profile.get("search_keywords") or []), *settings.get("include_keywords", [])])
    kw_hits = [k for k in kws if _has(k, text, raw)]
    kw_pts = w["keywords"] * _share(len(kw_hits), len(kws), 5)

    pref_hits = [p for p in pref if _has(p, title)] or [p for p in pref if _has(p, desc)][:1]
    pref_pts = w["preferred"] if any(_has(p, title) for p in pref) else (w["preferred"] / 2 if pref_hits else 0)

    gaps = [g for g in _terms(profile.get("gaps")) if _has(g, text, raw)]
    gap_pts = min(5, len(gaps)) * w["gap"]

    fit = max(0, min(100, round(w["base"] + title_pts + skill_pts + kw_pts + pref_pts - gap_pts)))

    standing = _standing_issue(text, profile, settings.term)
    grad = _grad_year(profile)
    years = [int(y) for y in GRAD_RE.findall(desc)]
    if grad and years and max(years) < grad - 1:
        standing = True
    ineligible = ""
    if GRAD_ONLY_RE.search(desc) and not BACHELOR_RE.search(desc) \
            and own_level(str(profile.get("class_standing_summer") or "")) != 5:
        ineligible = "graduate students only"
    elif CLEARANCE_RE.search(desc) and not str(profile.get("clearance", "")).strip():
        ineligible = "requires an active clearance"

    bits = []
    if role_hit:
        bits.append("title fits target roles")
    if strengths:
        bits.append("skills: " + ", ".join(strengths[:5]))
    if role_hit and not mine:
        bits.append("add your skills for a better score")
    if pref_hits:
        bits.append("preferred: " + ", ".join(pref_hits[:3]))
    if gaps:
        bits.append("gaps: " + ", ".join(gaps[:3]))
    return {"key": job.key, "fit": fit, "reason": "; ".join(bits) or "few keyword matches",
            "standing_issue": standing, "ineligible": bool(ineligible), "ineligible_reason": ineligible}


def score_fit_rules(jobs: list[Listing], profile: dict, settings) -> list[Listing]:
    for j in jobs:
        _apply(j, rule_fit(j, profile, settings))
    return jobs


def _apply(j: Listing, r: dict) -> None:
    j.fit = float(r.get("fit", 0))
    j.fit_reason = r.get("reason", "")
    j.extra["standing_issue"] = bool(r.get("standing_issue"))
    j.extra.pop("ineligible", None)
    if r.get("ineligible"):
        j.extra["ineligible"] = r.get("ineligible_reason") or "ineligible"


def fit_mode(settings) -> str:
    m = str(settings.get("fit_scoring", "rules")).lower()
    return m if m in ("rules", "hybrid", "claude") else "rules"


def shortlist(jobs: list[Listing], settings) -> list[Listing]:
    min_fit = float(settings.get("min_fit", 70))
    strong = float(settings.get("strong_fit", 85))
    out = []
    for j in jobs:
        if j.extra.get("ineligible") or j.fit is None or j.fit < min_fit:
            continue
        if j.extra.get("standing_issue") and j.fit < strong:
            continue
        out.append(j)
    # Newer first within fit bands of 10 points, so fresh strong posts lead.
    out.sort(key=lambda j: (-(int(j.fit) // 10), j.age_days if j.age_days is not None else 999))
    return out
