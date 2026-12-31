"""Shared data types."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional


@dataclass
class Listing:
    company: str
    title: str
    url: str                      # posting page a person would open
    source: str                   # greenhouse | lever | ashby | workday | github_list
    location: str = ""
    posted_at: Optional[datetime] = None
    description: str = ""         # plain text; may be empty until fetched
    apply_url: str = ""
    ats: str = ""                 # greenhouse | lever | ashby | workday | other
    extra: dict = field(default_factory=dict)
    fit: Optional[float] = None
    fit_reason: str = ""

    @property
    def key(self) -> str:
        """Stable id used for dedupe across runs and sources."""
        return hashlib.sha1(f"{norm_company(self.company)}|{norm_title(self.title)}".encode()).hexdigest()[:12]

    @property
    def age_days(self) -> Optional[float]:
        if not self.posted_at:
            return None
        dt = self.posted_at if self.posted_at.tzinfo else self.posted_at.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400

    def slug(self) -> str:
        def clean(s: str) -> str:
            return re.sub(r"[^A-Za-z0-9]+", "", s.title())[:30]
        return f"{clean(self.company)}_{clean(self.title)}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["posted_at"] = self.posted_at.isoformat() if self.posted_at else None
        d["key"] = self.key
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Listing":
        d = dict(d)
        d.pop("key", None)
        if d.get("posted_at"):
            d["posted_at"] = datetime.fromisoformat(d["posted_at"])
        return cls(**d)


TERM_NOISE = re.compile(r"\b(spring|summer|fall|autumn|winter|20\d\d|internship|interns)\b")


def norm_title(title: str) -> str:
    """'Marketing Intern - Summer 2027' and 'Marketing Intern' are one posting."""
    t = title.lower().replace("internship", "intern")
    t = TERM_NOISE.sub(" ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def norm_company(company: str) -> str:
    c = re.sub(r"[^a-z0-9]+", " ", company.lower())
    c = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|industries|technologies|usa|us)\b", " ", c)
    return re.sub(r"\s+", " ", c).strip()


def detect_ats(url: str) -> str:
    u = url.lower()
    if "greenhouse.io" in u or "gh_jid=" in u:
        return "greenhouse"
    if "lever.co" in u:
        return "lever"
    if "ashbyhq.com" in u:
        return "ashby"
    if "myworkdayjobs.com" in u or "myworkdaysite.com" in u:
        return "workday"
    return "other"


def html_to_text(html: str) -> str:
    """Small, dependency-free HTML to text for job descriptions."""
    import html as htmllib
    s = htmllib.unescape(html or "")
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n• ", s)
    s = re.sub(r"(?i)</(p|div|h[1-6]|ul|ol|li|tr)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = htmllib.unescape(s)
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r"\n\s*\n\s*\n+", "\n\n", s)
    return s.strip()
