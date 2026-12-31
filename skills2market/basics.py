"""The facts the user types in Set up (name, school, work eligibility, jobs they want), and whether enough is
on record for a search and a first package.

save() writes three places, all or none:
    profile.yaml                               every answer, under the keys of profile.example.yaml
    kit/config.md                              contact details, output email, work authorization line, role types
    kit/resume_builder/experience/education.md school, degree, major, GPA, graduation

No Qt here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from skills2market import claude
from skills2market.config import REPO_ROOT, Candidate, _deep_get, _merge, _read_yaml
from skills2market.knowledge import EDUCATION, EXPERIENCE, TAXONOMY, KnowledgeError, write_all

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
STANDINGS = ("Freshman", "Sophomore", "Junior", "Senior", "Graduate")
ACTIVE = ("job", "project", "club", "volunteering")      # what counts as an experience or project
MIN_SKILLS = 3               # fewer, and hardly any posting scores high enough to be shown


@dataclass(frozen=True)
class Field:
    key: str                 # in profile.yaml
    label: str
    kind: str = "text"       # text | yesno | list | year | date | gpa | email | one of the tuples above
    hint: str = ""
    needed: bool = False     # Set up isn't ready without it


SECTIONS: tuple[tuple[str, str, tuple[Field, ...]], ...] = (
    ("Contact details", "As they should appear on your resume.", (
        Field("personal.name", "Full name", hint="Jordan Example", needed=True),
        Field("personal.email", "Email", "email", "jordan@example.com", True),
        Field("personal.phone", "Phone", hint="555-555-0100", needed=True),
        Field("personal.location", "City and state", hint="Springfield, IL"),
        Field("personal.linkedin", "LinkedIn address"),
        Field("personal.website", "Website or GitHub address"))),
    ("Education", "", (
        Field("education.school", "School", hint="State University", needed=True),
        Field("education.degree", "Degree", hint="Bachelor of Science"),
        Field("education.major", "Major", hint="Marketing", needed=True),
        Field("education.gpa", "GPA (optional)", "gpa", "3.6"),
        Field("education.graduation_month", "Graduation month", "month"),
        Field("education.graduation_year", "Graduation year", "year", "2029", True),
        Field("education.class_standing_during_internship", "Your year during the internship", "standing"))),
    ("Work eligibility", "Postings often ask. Leave one empty if you aren't sure: it is then treated as unknown.", (
        Field("work_eligibility.us_citizen", "Are you a US citizen?", "yesno"),
        Field("work_eligibility.authorized_to_work_in_us", "Can you legally work in the US?", "yesno"),
        Field("work_eligibility.needs_sponsorship", "Will you need visa sponsorship?", "yesno"))),
    ("What you want", "", (
        Field("target_roles", "Job titles, best fit first, with commas between them", "list",
              "Marketing Intern, Data Analyst Intern", True),
        Field("availability.preferred_locations", "Places, with commas between them", "list", "Chicago, Remote"),
        Field("availability.start_date", "Earliest start", "date", "2027-06-01"),
        Field("availability.end_date", "Latest end", "date", "2027-08-20"),
        Field("availability.willing_to_relocate", "Would you move for the internship?", "yesno"),
        Field("availability.willing_to_work_onsite", "Would you work on site?", "yesno"))),
)
FIELDS = tuple(f for _, _, fields in SECTIONS for f in fields)


@dataclass
class Need:
    """One thing Set up checks."""
    name: str
    ok: bool
    detail: str
    step: str                # the Set up step that fixes it


# ---------- values ----------

def load(profile: Path) -> dict[str, str]:
    """{key: what the form shows}."""
    try:
        raw = _read_yaml(profile)
    except yaml.YAMLError:       # edited by hand and broken; save() says so instead of replacing it
        raw = {}
    out = {}
    for f in FIELDS:
        v = _deep_get(raw, f.key)
        if f.kind == "yesno":
            out[f.key] = "" if v is None or v == "" else "Yes" if v else "No"
        elif isinstance(v, (list, tuple)):
            out[f.key] = ", ".join(str(x) for x in v)
        else:
            out[f.key] = "" if v is None else str(v)
    return out


def _clean(value) -> str:
    return " ".join(str(value or "").split())


def problems(values: dict[str, str]) -> list[str]:
    """What is typed in a way that can't be used. Empty fields are fine here."""
    out = []
    for f in FIELDS:
        v = _clean(values.get(f.key))
        if not v:
            continue
        if f.kind == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            out.append("The email address doesn't look complete.")
        elif f.kind == "year" and not re.fullmatch(r"20\d\d", v):
            out.append("Write the graduation year with four digits, such as 2029.")
        elif f.kind == "gpa" and not re.fullmatch(r"\d{1,3}(\.\d+)?", v):
            out.append("Write the GPA as a number, such as 3.6.")
        elif f.kind == "date":
            try:
                date.fromisoformat(v)
            except ValueError:
                out.append(f"Write \"{f.label}\" as year-month-day, such as {f.hint}.")
    start, end = (_clean(values.get(f"availability.{k}_date")) for k in ("start", "end"))
    if not out and start and end and end < start:
        out.append("The latest end is before the earliest start.")
    return out


def _typed(f: Field, value) -> object:
    v = _clean(value)
    if f.kind == "yesno":
        return {"yes": True, "no": False}.get(v.lower())
    if f.kind == "list":
        return list(dict.fromkeys(x for part in str(value or "").replace("\n", ",").split(",") if (x := _clean(part))))
    if f.kind == "year":
        return int(v) if v else None
    return v


# ---------- writing ----------

def save(kit: Path, profile: Path, values: dict[str, str], busy: bool = False) -> None:
    if wrong := problems(values):
        raise KnowledgeError(" ".join(wrong))
    if busy:
        raise KnowledgeError("Documents are being built right now, and the builder reads these files. "
                             "Try again when it has finished. Nothing was changed.")
    try:
        data = _merge(_read_yaml(REPO_ROOT / "profile.example.yaml"), _read_yaml(profile))
    except yaml.YAMLError as e:
        raise KnowledgeError(f"{profile} can't be read, so nothing was changed. Correct it, or delete it and save "
                             "again.") from e
    for f in FIELDS:
        node = data
        *path, last = f.key.split(".")
        for part in path:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[last] = _typed(f, values.get(f.key))
    config = kit / "config.md"
    text = (config if config.exists() else REPO_ROOT / "kit" / "config.md").read_text(encoding="utf-8-sig")
    writes = {
        profile: ("# Written by Set up in the app. You can also edit it here.\n"
                  + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)).encode("utf-8"),
        config: config_with(text, Candidate(data)).encode("utf-8"),
        kit / EDUCATION: _education(Candidate(data))}
    if not (kit / claude.ANSWERS_NOTE).exists():       # the builder is given this file, so it has to be there
        writes[kit / claude.ANSWERS_NOTE] = (
            b"# Answers the candidate gave in Skills2Market\n\nThe candidate wrote these, so they count as evidence. "
            b"An empty answer means the fact is unknown: leave it out.\n")
    try:
        write_all(writes)
    except OSError as e:
        raise KnowledgeError(f"Couldn't save ({e}). Nothing was changed.") from e


def _education(who: Candidate) -> bytes | None:
    rows = [("School", who.get("education.school")), ("Degree", who.get("education.degree")),
            ("Major", who.get("education.major")), ("GPA", who.get("education.gpa")),
            ("Expected graduation", _clean(f"{who.get('education.graduation_month') or ''} "
                                           f"{who.get('education.graduation_year') or ''}")),
            ("Class standing during the internship", who.get("education.class_standing_during_internship"))]
    lines = [f"- {name}: {value}" for name, value in rows if value]
    if not lines:
        return None
    return ("\n".join(["# Education", "", "> The candidate typed this in the app. Leave out what isn't listed here.",
                       "", *lines]) + "\n").encode("utf-8")


ROLE_MARK = "any employer hiring for it"


def config_with(text: str, who: Candidate) -> str:
    """config.md with the user's details, and without the kit's examples and [placeholders]."""
    def put(label: str, value) -> None:
        nonlocal text
        text = re.sub(rf"^(- \*\*{re.escape(label)}:\*\*).*$", lambda m: f"{m.group(1)} {_clean(value)}".rstrip(),
                      text, count=1, flags=re.M)
    for label, key in (("Name", "name"), ("Email", "email"), ("Phone", "phone"), ("Location", "location"),
                       ("LinkedIn", "linkedin"), ("Website", "website"), ("Email in all outputs", "email")):
        put(label, who.get(f"personal.{key}"))
    can = who.get("work_eligibility.authorized_to_work_in_us") is True
    needs = who.get("work_eligibility.needs_sponsorship")
    put("Immigration line", 'Yes | "Authorized to work in the United States"' if can and needs is False else "No")
    pages = who.pages("resume")
    put("Resume package", f"{pages} page{'s' if pages != 1 else ''} + 1-page cover letter")
    text = re.sub(r"^(- \*\*(?:Degree suffix|Google Scholar|ORCID):\*\*) \[.*\]$", r"\1", text, flags=re.M)
    text = text.replace("- **CV package:** [N] pages", "- **CV package:** 5 pages")
    text = re.sub(r"^(\| _Example.*\||\| _\[.*\||- _\[.*\]_)\n", "", text, flags=re.M)
    rows = "".join(f"| {role.replace('|', '/')} | {ROLE_MARK} | {1 if not n else 2} | none |\n"
                   for n, role in enumerate(who.target_roles))
    text = re.sub(rf"^\|[^|\n]*\| {ROLE_MARK} \|.*\n", "", text, flags=re.M)
    return re.sub(r"^(\| Role Name \|.*\n\|[-| ]+\|\n)", lambda m: m.group(1) + rows, text, count=1, flags=re.M)


# ---------- readiness ----------

def _experiences(kit: Path) -> int:
    n = 0
    for p in sorted((kit / EXPERIENCE).glob("*.md")):
        if p.name == Path(EDUCATION).name:
            continue
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        kind = re.search(r"^\*\*Type:\*\* (\w+)", text, re.M)
        # a file the user made with the kit itself has no such line, and counts
        n += kind.group(1) in ACTIVE if kind else "Confirmed in the app on" not in text
    return n


def skills(kit: Path) -> list[str]:
    path = kit / TAXONOMY
    text = path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""
    return re.findall(r"^\|\s*([^|]+?)\s*\|\s*(?:proficient|familiar|expert)\s*\|", text, re.M | re.I)


def readiness(kit: Path, profile: Path) -> list[Need]:
    """What a search and a first package need, read from the files they will use."""
    values = load(profile)

    def missing(prefix: str) -> str:
        names = [f.label.lower() for f in FIELDS if f.needed and f.key.startswith(prefix) and not _clean(values[f.key])]
        return f"Still needed: {', '.join(names)}." if names else ""
    contact, school, found, have = missing("personal."), missing("education."), _experiences(kit), skills(kit)
    roles = _typed(Field("", "", "list"), values["target_roles"])
    return [
        Need("Contact details", not contact, contact or "Name, email and phone are saved.", "Basics"),
        Need("Education", not school, school or "Your school, major and graduation year are saved.", "Basics"),
        Need("Jobs you want", bool(roles), ", ".join(roles) if roles else
             "Add at least one job title, so the search knows what to look for.", "Basics"),
        Need("An experience or project", bool(found), f"{found} approved." if found else
             "Approve one job, project, club or volunteer role.", "Review"),
        Need("Skills", len(have) >= MIN_SKILLS, (f"{len(have)} approved: {', '.join(have[:8])}"
                                                 + (" and more." if len(have) > 8 else ".")) if have and
             len(have) >= MIN_SKILLS else f"{len(have)} of {MIN_SKILLS} approved. Postings are matched on your skills, so "
             "with fewer the search finds next to nothing.", "In your own words"),
    ]
