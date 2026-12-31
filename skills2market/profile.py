"""What listings are matched against, from the knowledge base and profile.yaml. Cached in state/profile.json.

profile_source: rules (default) parses the kit's skills taxonomy, config.md and
profile.yaml in code. profile_source: claude has Claude read the whole KB (one call
each time the KB changes).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from skills2market import claude
from skills2market.config import PROFILE_FILE, Candidate, ensure_state_dir

KB_GLOBS = ["config.md", "knowledge_base/**/*.md", "resume_builder/experience/*.md",
            "resume_builder/bundles/*.md", "resume_builder/support/skills_taxonomy.md"]

PROMPT = """\
Read this repository's knowledge base to understand the candidate: config.md,
knowledge_base/extractions/*.md, knowledge_base/notes/*, resume_builder/experience/*.md,
resume_builder/bundles/*.md and resume_builder/support/skills_taxonomy.md.
Also read CLAUDE.md "Active Sessions" to see which roles were already applied to.

Return a JSON object with these keys:
- "summary": 3-4 sentences on who the candidate is and their strongest evidence
- "degree": degree, school, expected graduation
- "class_standing_summer": likely class standing during a {term} internship
- "target_roles": list of internship role titles that fit best, most fitting first
- "strengths": list of concrete skills/technologies with real evidence in the KB
- "gaps": list of skills commonly asked for in these roles that the KB does NOT support
- "search_keywords": 15-30 short keywords that signal a good-fit posting
- "applied": list of {{"company": ..., "role": ...}} already listed there
Use only facts from the files. Do not modify any file.
"""


def kb_fingerprint(kit: Path) -> str:
    h = hashlib.sha1()
    for pattern in KB_GLOBS:
        for p in sorted(kit.glob(pattern)):
            if p.is_file():
                h.update(str(p.relative_to(kit)).encode())
                h.update(p.read_bytes())
    if PROFILE_FILE.exists():
        h.update(PROFILE_FILE.read_bytes())
    return h.hexdigest()


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\(.*?\)", "", name)).strip(" *")


def build_rules(settings) -> dict:
    """The same shape Claude's answer has, parsed from the kit's own tables."""
    from skills2market.tracker import kit_past_sessions
    kit = settings.kit_path
    tax = _read(kit / "resume_builder/support/skills_taxonomy.md")
    rows = re.findall(r"^\|\s*([^|]+?)\s*\|\s*(proficient|familiar|expert)\s*\|[^|]*\|\s*([^|]*?)\s*\|",
                      tax, re.M | re.I)
    strengths, high = [], []
    for name, prof, weight in rows:
        if "low" in weight.lower() and "high" not in weight.lower():
            continue
        strengths.append(_clean(name))
        if "high" in weight.lower():
            high.append(_clean(name))
    if not rows:                         # no skills list yet: what the experience files name as skills
        kb = "\n".join(_read(p) for p in sorted(kit.glob("resume_builder/experience/*.md")))
        named = re.findall(r"^### [^:\n]*:\s*([^\n]+)\n\*\*Kind:\*\* skill\b", kb, re.M)
        named += [s for line in re.findall(r"^\*\*(?:Key skills|Skills|Methods|Tools):\*\*\s*([^\n]+)", kb, re.M)
                  for s in re.split(r"[,;]\s*", line)]
        strengths = list(dict.fromkeys(c for s in named if (c := _clean(s).rstrip("."))))
    high = high or strengths[:15]
    gaps = []
    m = re.search(r"Confirmed NOT experienced[^:]*:\*{0,2}\s*([^\n]+)", tax, re.I)
    if m:
        txt = re.split(r"\.\s", m.group(1))[0]
        gaps = [_clean(g) for g in re.split(r",\s*|\s+and\s+", txt) if _clean(g)]
    top = re.search(r"Top methods:\s*([^\n]+)", tax)
    keywords = list(dict.fromkeys(high + ([_clean(t) for t in top.group(1).split(",")] if top else [])))

    config = _read(kit / "config.md")
    roles_sec = config.split("## Role Types")[1] if "## Role Types" in config else ""
    who = Candidate.load()
    roles = who.target_roles or [r.strip() for r in re.findall(r"^\|\s*([^|]+?)\s*\|[^|]*\|\s*\d\s*\|", roles_sec, re.M)]
    edu = who.get("education", {}) or {}
    degree = " ".join(str(x) for x in (edu.get("degree"), edu.get("major"), edu.get("school"),
                                        edu.get("graduation_month"), edu.get("graduation_year")) if x)
    if not degree:
        kb = " ".join(_read(p) for p in sorted(kit.glob("knowledge_base/**/*.md")))
        g = re.search(r"(?:Class of|expected(?: graduation)?:?)\s*(?:\w+\s)?(20\d\d)", kb, re.I)
        degree = f"expected {g.group(1)}" if g else ""
    applied = [{"company": n.split("_")[0], "role": n} for n in kit_past_sessions(kit)
               if "template" not in n and "example" not in n]
    return {
        "summary": (f"{degree + '. ' if degree else ''}Target roles: {', '.join(roles)}. Strongest evidence: "
                    f"{', '.join(high[:10])}. Never claim: {', '.join(gaps)}."),
        "degree": degree,
        "major": str(edu.get("major") or ""),
        "class_standing_summer": str(edu.get("class_standing_during_internship", "")),
        "target_roles": roles,
        "strengths": strengths,
        "gaps": gaps,
        "search_keywords": keywords,
        "applied": applied,
    }


def preferences(who: Candidate) -> str:
    """Where the candidate can work, in words. Only what profile.yaml says."""
    facts = [("work_eligibility.us_citizen", "US citizen", ""),
             ("work_eligibility.needs_sponsorship", "needs visa sponsorship", "no sponsorship needed"),
             ("availability.willing_to_relocate", "willing to relocate", "can't relocate")]
    said = [yes if who.get(key) else no for key, yes, no in facts if who.get(key) is not None]
    return ". ".join([f"Wants: {', '.join(who.target_roles)}"] * bool(who.target_roles) + [s for s in said if s])


def load_or_build(settings, force: bool = False) -> dict:
    kit = settings.kit_path
    path = ensure_state_dir() / "profile.json"
    fp = kb_fingerprint(kit)
    source = str(settings.get("profile_source", "rules")).lower()
    if path.exists() and not force:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("_fingerprint") == fp and cached.get("_term") == settings.term \
                and cached.get("_source") == source:
            return cached
    if source == "claude":
        prof = claude.ask_json(settings, PROMPT.format(term=settings.term), kit,
                               tools=["Read", "Glob", "Grep"])
    else:
        prof = build_rules(settings)
    who = Candidate.load()
    prof["preferences"] = preferences(who)
    prof["clearance"] = who.get("work_eligibility.security_clearance") or ""
    prof["_source"] = source
    prof["_fingerprint"] = fp
    prof["_term"] = settings.term
    path.write_text(json.dumps(prof, indent=2), encoding="utf-8")
    return prof
