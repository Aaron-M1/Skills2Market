"""Find listings, score how well they fit, and recheck that finished ones are still open."""
from __future__ import annotations

import csv
import json

from skills2market import profile, rank, sources
from skills2market.config import Settings, ensure_state_dir
from skills2market.models import Listing
from skills2market.sources.enrich import fill_description, posting_status
from skills2market.tracker import Tracker


def _fit_cache() -> dict:
    p = ensure_state_dir() / "fit_cache.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save_fit_cache(cache: dict) -> None:
    (ensure_state_dir() / "fit_cache.json").write_text(json.dumps(cache, indent=1), encoding="utf-8")


def discover(settings: Settings, tracker: Tracker, progress=print, max_score: int | None = None) -> list[Listing]:
    prof = profile.load_or_build(settings)
    max_score = max_score if max_score is not None else int(settings.get("fit_scoring_per_run", 60))
    progress("Searching sources...")
    jobs = sources.collect(settings)
    progress(f"  {len(jobs)} internship postings found")
    keep, dropped = rank.rule_filter(jobs, settings, tracker.handled_keys())
    progress(f"  {len(keep)} pass the term/location/keyword/age rules ({len(dropped)} dropped)")

    keywords = rank.search_terms(prof, settings)
    for j in keep:
        j.extra["relevance"] = rank.relevance(j, keywords)
    keep.sort(key=lambda j: (-j.extra["relevance"], j.age_days if j.age_days is not None else 999))

    session = sources.http()
    cache = _fit_cache()
    mode = rank.fit_mode(settings)
    band = float(settings.get("min_fit", 70)) - 10      # hybrid: Claude rescores rule scores above this
    to_score = []
    for j in keep:
        c = cache.get(j.key) or {}
        by = c.get("by")
        fresh = c.get("term") == settings.term and (by == "claude" or (
            c.get("fp") == prof.get("_fingerprint") and (mode == "rules" or (mode == "hybrid" and c.get("fit", 0) < band))))
        if fresh:
            j.fit, j.fit_reason = c["fit"], c["reason"]
            j.extra.update(c.get("extra", {}))
        elif len(to_score) < max_score:
            fill_description(session, j)
            to_score.append(j)
    unscored = sum(1 for j in keep if j.fit is None) - len(to_score)
    more = f" ({unscored} more left for later runs)" if unscored > 0 else ""
    by_claude: list[Listing] = []
    if to_score and mode == "claude":
        progress(f"  asking Claude to score fit for {len(to_score)} postings{more}")
        rank.score_fit(to_score, prof, settings)
        by_claude = to_score
    elif to_score:
        progress(f"  scoring fit for {len(to_score)} postings with keyword rules (no Claude){more}")
        rank.score_fit_rules(to_score, prof, settings)
        if mode == "hybrid":
            top_n = int(settings.get("hybrid_top", 10))
            top = sorted([j for j in to_score if j.fit >= band and not j.extra.get("ineligible")],
                         key=lambda j: -j.fit)[:top_n]
            if top:
                progress(f"  asking Claude to rescore the top {len(top)}")
                rank.score_fit(top, prof, settings)
                by_claude = top
    claude_keys = {j.key for j in by_claude}
    for j in to_score:
        cache[j.key] = {"term": settings.term, "fit": j.fit, "reason": j.fit_reason,
                        "by": "claude" if j.key in claude_keys else "rules",
                        "fp": prof.get("_fingerprint"),
                        "extra": {k: j.extra[k] for k in ("standing_issue", "ineligible") if k in j.extra}}
    if to_score:
        _save_fit_cache(cache)
    short = rank.shortlist([j for j in keep if j.fit is not None], settings)
    _write_shortlist(short)
    return short


def _write_shortlist(short: list[Listing]) -> None:
    path = ensure_state_dir() / "shortlist.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fit", "company", "title", "location", "posted", "ats", "url", "reason"])
        for j in short:
            w.writerow([f"{j.fit:.0f}", j.company, j.title, j.location,
                        j.posted_at.date().isoformat() if j.posted_at else "", j.ats, j.url, j.fit_reason])
    (ensure_state_dir() / "shortlist.json").write_text(
        json.dumps([j.to_dict() for j in short], indent=1), encoding="utf-8")


def recheck(tracker: Tracker, progress=print) -> list[tuple[dict, str]]:
    """Is each finished, package's posting still open? Changes nothing."""
    from concurrent.futures import ThreadPoolExecutor
    rows = [r for r in tracker.rows.values() if r.get("status") == "generated"]

    def check(r):
        return posting_status(sources.http(), Listing(company=r["company"], title=r["title"], url=r["url"],
                                                      source="tracker", ats=r.get("ats") or "other"))
    with ThreadPoolExecutor(8) as ex:
        out = sorted(zip(rows, ex.map(check, rows)), key=lambda x: ("closed", "unknown", "open").index(x[1]))
    for r, state in out:
        progress(f"{state:<8} {r['company'][:22]:<22} {r['title'][:55]:<55} {r['url']}")
    return out
