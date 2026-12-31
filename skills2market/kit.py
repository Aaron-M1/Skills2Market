"""The files of one application package: the saved job description, the documents, their score and PDFs."""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from skills2market import claude, latex
from skills2market.config import Candidate
from skills2market.models import Listing


@dataclass
class Package:
    folder: Path
    session_file: Path
    name: str
    resume_pdf: Path | None = None
    cover_letter_pdf: Path | None = None
    score: float | None = None
    scores: list[float] = field(default_factory=list)
    score_weight_sets: list[dict] = field(default_factory=list)
    critique_file: Path | None = None
    cost_usd: float = 0.0
    check: str = ""            # what to look at before applying
    answers_used: list[str] = field(default_factory=list)      # ids of the questions answered before it was written

    @property
    def resume_tex(self) -> Path:
        for suffix in ("_resume.tex", "_cv.tex"):
            p = self.folder / f"e2e_{self.name}{suffix}"
            if p.exists():
                return p
        return self.folder / f"e2e_{self.name}_resume.tex"

    @property
    def cover_letter_tex(self) -> Path:
        return self.folder / f"e2e_{self.name}_cover_letter.tex"


# ---------- JD ----------

JD_RULE = "-" * 60


def jd_body(path: Path) -> str:
    """The description part of a saved JD file (everything after the header rule)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text.split(JD_RULE, 1)[1].strip() if JD_RULE in text else text.strip()


def save_jd(kit: Path, job: Listing) -> Path:
    """Write the JD file. Refuses to write a stub: the description must be the full posting text."""
    from skills2market.sources.enrich import DescriptionError, is_full
    jd_dir = kit / "JDs"
    jd_dir.mkdir(exist_ok=True)
    path = jd_dir / f"{job.slug()}.txt"
    if path.exists() and is_full(jd_body(path)):
        return path  # keep the original (a rerun is resuming this JD)
    if not is_full(job.description):
        raise DescriptionError(
            f"Not writing {path.name}: the job description for {job.company} | {job.title} "
            f"is missing or too short ({len(job.description.strip())} characters).")
    header = [
        f"Company: {job.company}",
        f"Title: {job.title}",
        f"Location: {job.location}",
        f"Posting URL: {job.url}",
        f"Date posted: {job.posted_at.date().isoformat() if job.posted_at else 'unknown'}",
        f"Saved by skills2market: {datetime.now().isoformat(timespec='minutes')}",
        "", JD_RULE, "",
    ]
    path.write_text("\n".join(header) + job.description.strip() + "\n", encoding="utf-8")
    return path


# ---------- score parsing ----------

SCORE_PATTERNS = [
    re.compile(r"\*\*Score:\s*([\d.]+)\s*/\s*100", re.I),
    re.compile(r"\|\s*\*\*Total\*\*\s*\|[^\n]*?\*\*([\d.]+)\*\*\s*\|", re.I),
    re.compile(r"Score:\s*([\d.]+)\s*/\s*100", re.I),
]


def parse_score(text: str) -> float | None:
    """Most recent score in a critique file (later passes are appended or replace)."""
    for pat in SCORE_PATTERNS:
        found = pat.findall(text)
        if found:
            return float(found[-1])
    return None


def compile_tex(tex: Path, templates: Path) -> Path | None:
    """Always makes the PDF again: the one in the folder could be anything a build wrote there. Raises latex.Refused."""
    try:
        latex.compile_document(tex, templates, ["-interaction=nonstopmode"], creationflags=claude.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return None
    pdf = tex.with_suffix(".pdf")
    return pdf if pdf.exists() else None


def finalize_pdfs(pkg: Package) -> None:
    """Copy the PDFs, which have just been made, to the names the candidate sends: First_Last_Resume.pdf."""
    parts = [w for w in re.findall(r"[^\W\d_]+", Candidate.load().name) if len(w) > 1]
    stem = "_".join([parts[0], parts[-1]]) if len(parts) >= 2 else "Applicant"
    for tex, label, attr in [(pkg.resume_tex, "Resume", "resume_pdf"),
                             (pkg.cover_letter_tex, "Cover_Letter", "cover_letter_pdf")]:
        pdf = tex.with_suffix(".pdf")
        if pdf.exists():
            final = pkg.folder / f"{stem}_{label}.pdf"
            shutil.copy2(pdf, final)
            setattr(pkg, attr, final)
