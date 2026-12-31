#!/usr/bin/env python3
"""Mechanical checks for the kit's outputs, so Claude doesn't spend tokens on them.

Usage (from the kit folder):
  python ../tools/kitcheck.py output/Acme/e2e_acme_resume.tex --jd JDs/Acme.txt
  python ../tools/kitcheck.py output/Acme/e2e_acme_cover_letter.tex --jd JDs/Acme.txt --resume output/Acme/e2e_acme_resume.tex

Reports: page count, blank lines left at the bottom of the last page, AI-fingerprint
hits (banned words/phrases from resume_builder/support/ai_fingerprint_rules.md,
em-dash count, -ing bullet endings, "X, Y, and Z" triplets, repeated paragraph
openers, runs of same-length sentences), cover letter word and paragraph count,
and an ATS keyword table (JD keyword counts vs the document).
Standard library only; uses pypdf for the page-fill estimate when it is installed.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

# ---------- LaTeX -> rendered text ----------

def strip_comments(tex: str) -> str:
    return "\n".join(re.sub(r"(?<!\\)%.*", "", line) for line in tex.splitlines())


def body(tex: str) -> str:
    tex = strip_comments(tex)
    m = re.search(r"\\begin\{document\}(.*)\\end\{document\}", tex, re.S)
    return m.group(1) if m else tex


def render(tex: str) -> str:
    t = re.sub(r"\\(begin|end)\{[^}]*\}|\\[vh]space\*?\{[^}]*\}", " ", tex)
    t = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", t)
    for _ in range(3):
        t = re.sub(r"\\(?:textbf|textit|emph|underline|textnormal|ce|text|mbox|small|large)\{([^{}]*)\}", r"\1", t)
    t = t.replace("\\&", "&").replace("\\%", "%").replace("\\$", "$").replace("\\#", "#").replace("\\_", "_")
    t = t.replace("---", "\u2014").replace("--", "\u2013").replace("~", " ").replace("\\\\", "\n")
    t = re.sub(r"\$\\vert\$|\\vert", "|", t)
    t = re.sub(r"\\item(\[[^\]]*\])?", "\n\u2022 ", t)
    t = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", " ", t)   # remaining commands
    t = re.sub(r"[{}$]", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    return t


# ---------- fingerprint rules ----------

def load_rules(kit: Path) -> tuple[list[str], list[str]]:
    p = kit / "resume_builder/support/ai_fingerprint_rules.md"
    words, phrases = [], []
    if not p.exists():
        return words, phrases
    text = p.read_text(encoding="utf-8", errors="replace")
    sec1 = text.split("## 2.")[0]
    m = re.search(r"\*\*Tier 1[^\n]*\n([^\n]+)", sec1)
    if m:
        words += [w for w in re.split(r",\s*", m.group(1))]
    for row in re.finditer(r"^\|\s*([a-z][a-z \-]*?)\s*\|", sec1, re.M):
        if row.group(1) not in ("banned",):
            words.append(row.group(1))
    for m in re.finditer(r"\*\*Banned (?:Adverbs|Nouns)[^*]*:\*\*\s*([^\n]+)", sec1):
        words += re.split(r",\s*", m.group(1))
    clean = []
    for w in words:
        note = re.search(r"\(([^)]*)\)", w)
        w = re.sub(r"\(.*?\)", "", w).strip().lower()
        if w and w != "banned":
            clean.append((w, note.group(1) if note else ""))
    sec2 = text.split("## 2.")[1].split("## 3.")[0] if "## 2." in text else ""
    for m in re.finditer(r'^-\s*"([^"]+)"', sec2, re.M):
        phrases.append(m.group(1).rstrip(".").lower())
    seen, out = set(), []
    for w, note in clean:
        if w not in seen:
            seen.add(w)
            out.append(f"{w}|{note}")
    return out, phrases


def fingerprint(tex: str, text: str, kit: Path, is_cl: bool, counts: dict | None = None) -> list[str]:
    counts = {} if counts is None else counts
    words, phrases = load_rules(kit)
    low = text.lower()
    out = []
    for entry in words:
        w, note = entry.split("|", 1)
        stem = w[:-1] if w.endswith("e") else w
        hits = re.findall(rf"\b{re.escape(stem)}\w*\b" if len(w) > 4 else rf"\b{re.escape(w)}\b", low)
        hits = [h for h in hits if h.startswith(stem) and len(h) - len(w) <= 4]
        if hits:
            out.append(f"banned word '{w}': {', '.join(sorted(set(hits)))}" + (f"  (rule note: {note})" if note else ""))
    for ph in phrases:
        core = re.sub(r"\.\.\.$", "", ph).strip()
        if core and core in low:
            out.append(f"banned phrase: \"{core}\"")
    dashes = body(tex).count("---")
    if dashes > 2:
        out.append(f"{dashes} em-dashes (max 2 per document)")
    bullets = [b.strip() for b in re.split(r"\n\u2022 ", text)[1:]]
    for b in bullets:
        last = re.split(r"[,;]\s*", b.strip().rstrip(".").split("\n")[0])[-1].strip()
        first = last.split(" ")[0] if last else ""
        if first.endswith("ing") and len(first) > 4 and len(last.split()) <= 9 and not re.search(r"\d", last):
            out.append(f"check: bullet may end with an -ing phrase: \"...{last[-70:]}\"")
    if is_cl:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text)) if len(s.split()) > 3]
    else:
        sentences = [re.sub(r"\s+", " ", b) for b in bullets]
    trip = [s for s in sentences if re.search(r"\b[\w/+-]+(?: [\w/+-]+){0,3}, [\w/+-]+(?: [\w/+-]+){0,3},? and [\w/+-]+", s)]
    counts["triplets"] = len(trip)
    if len(trip) > 2:
        out.append(f"{len(trip)} sentences with 'X, Y, and Z' triplets (max 2): "
                   + " | ".join(re.sub(r"\s+", " ", s)[:60] + "..." for s in trip))
    if is_cl:
        lens = [len(s.split()) for s in sentences]
        for i in range(len(lens) - 2):
            a, b, c = lens[i:i + 3]
            if max(a, b, c) - min(a, b, c) <= 3:
                out.append(f"3 consecutive sentences of similar length ({a}/{b}/{c} words) starting: \"{sentences[i][:50]}...\"")
                break
    return out


# ---------- cover letter stats ----------

def cl_paragraphs(tex: str) -> list[str]:
    b = body(tex)
    m = re.search(r"\\makelettertitle(.*?)(\\makeletterclosing|\{Sincerely|Sincerely,|\\end\{document\})", b, re.S)
    core = m.group(1) if m else b
    core = re.sub(r"\\(begin|end)\{justify\}", "", core)
    core = re.sub(r"\\vspace\{[^}]*\}", "", core)
    paras = [render(p).strip() for p in re.split(r"\n\s*\n", core)]
    return [p for p in paras if len(p.split()) > 5]


# ---------- PDF ----------

def pdf_info(tex_path: Path) -> dict:
    info: dict = {}
    pdf = tex_path.with_suffix(".pdf")
    log = tex_path.with_suffix(".log")
    if log.exists():
        m = re.search(r"Output written on .*?\((\d+) pages?", log.read_text(encoding="latin-1", errors="replace"), re.S)
        if m:
            info["pages"] = int(m.group(1))
        if pdf.exists() and pdf.stat().st_mtime + 5 < tex_path.stat().st_mtime:
            info["stale"] = True
    if not pdf.exists():
        return info
    try:
        from pypdf import PdfReader
    except ImportError:
        info["fill_note"] = "install pypdf for a page-fill estimate"
        return info
    try:
        r = PdfReader(str(pdf))
        info["pages"] = len(r.pages)
        page = r.pages[-1]
        h = float(page.mediabox.height)
        ys, sizes = [], []

        def visit(text, cm, tm, fd, fs):
            if text.strip():
                ys.append(tm[5] * cm[3] + cm[5])
                sizes.append(fs * (abs(tm[3]) or 1) * (abs(cm[3]) or 1))
        page.extract_text(visitor_text=visit)
        if not ys:
            return info
        geo = re.search(r"bottom=([\d.]+)(in|cm|mm|pt)", tex_path.read_text(encoding="utf-8", errors="replace"))
        unit = {"in": 72, "cm": 28.35, "mm": 2.835, "pt": 1}
        bottom = float(geo.group(1)) * unit[geo.group(2)] if geo else max(28.8, h - max(ys) - 12)
        size = sorted(sizes)[len(sizes) // 2] or 10
        line = size * 1.2
        slack = max(0.0, min(ys) - bottom - size * 0.25)
        info["blank_lines_last_page"] = round(slack / line, 1)
    except Exception as e:  # a check failing must never block the kit
        info["fill_note"] = f"page-fill estimate failed: {e}"
    return info


# ---------- ATS ----------

# Terms postings use in computing and engineering, field by field.
TECH = """C|C++|C#|Python|Java|JavaScript|TypeScript|Rust|Go|Kotlin|Swift|PHP|Ruby|Scala|MATLAB|Bash|PowerShell|SQL|
algorithms|data structures|object-oriented|software development|requirements|documentation|cross-functional|Agile|Scrum|Jira|
Git|Linux|debugging|debug|unit testing|unit tests|integration testing|test automation|testing|test|code review|prototype|prototyping|
HTML|CSS|React|Angular|Vue|Node.js|Django|Flask|Spring Boot|.NET|REST API|GraphQL|web development|front end|back end|full stack|
mobile development|Android|iOS|React Native|Flutter|user interface|user experience|accessibility|GUI|Qt|
PostgreSQL|MySQL|MongoDB|databases|data modeling|ETL|data pipelines|data engineering|data science|pandas|NumPy|scikit-learn|Spark|
Hadoop|Kafka|Airflow|Snowflake|dbt|Jupyter|machine learning|deep learning|natural language processing|computer vision|OpenCV|
PyTorch|TensorFlow|CI/CD|Docker|Kubernetes|Terraform|Jenkins|AWS|Azure|Google Cloud|cloud computing|DevOps|microservices|
cybersecurity|network security|penetration testing|vulnerability|incident response|SIEM|encryption|Wireshark|Active Directory|
networking|TCP/IP|Ethernet|Bluetooth|help desk|troubleshooting|technical support|system administration|virtualization|ServiceNow|
embedded|firmware|microcontroller|microcontrollers|RTOS|real-time|device drivers|Arduino|ARM|I2C|SPI|UART|CAN|USB|protocols|
FPGA|Verilog|VHDL|PCB|KiCad|Altium|schematic|oscilloscope|circuit design|power electronics|power systems|signal processing|
sensors|actuators|motors|hardware|LabVIEW|PLC|SCADA|industrial automation|robotics|ROS|controls|Simulink|simulation|autonomous|
thermodynamics|heat transfer|fluid mechanics|structural analysis|materials science|materials testing|manufacturing|tolerance analysis|
Civil 3D|STAAD|SAP2000|ETABS|geotechnical|transportation planning|water resources|stormwater|reinforced concrete|
Aspen Plus|process design|P&ID|chemical processes|bioprocessing|medical devices|FDA|biomechanics|
renewable energy|solar|environmental compliance|permitting|time studies|work instructions""".replace("\n", "")


# Terms postings use outside engineering and computing.
OTHER_FIELDS = """Excel|PowerPoint|Word|Microsoft Office|Google Workspace|Google Sheets|Tableau|Power BI|Looker|Access|VBA|
SPSS|SAS|Stata|QuickBooks|NetSuite|SAP|Oracle|Workday|Salesforce|HubSpot|CRM|ERP|Bloomberg|GAAP|IFRS|CPA|
accounting|auditing|audit|tax|bookkeeping|budgeting|budget|forecasting|financial modeling|financial analysis|
financial statements|valuation|variance analysis|reconciliation|accounts payable|accounts receivable|invoices|investment|
risk management|compliance|internal controls|pivot tables|data analysis|data entry|data visualization|dashboards|reporting|
statistics|market research|marketing|digital marketing|social media|content creation|copywriting|branding|
campaigns|SEO|SEM|email marketing|Google Analytics|Google Ads|Mailchimp|Canva|Photoshop|Illustrator|InDesign|
Adobe Creative Cloud|Figma|graphic design|photography|video editing|public relations|press releases|journalism|editing|
sales|lead generation|customer service|client relations|negotiation|merchandising|retail|e-commerce|pricing|
supply chain|logistics|inventory|procurement|purchasing|operations|process improvement|Lean|Six Sigma|quality control|
project management|event planning|scheduling|stakeholders|presentations|communication|teamwork|leadership|training|
recruiting|onboarding|human resources|payroll|HRIS|legal research|contracts|grant writing|fundraising|
community outreach|volunteers|case management|curriculum|lesson planning|tutoring|teaching|bilingual|Spanish|
patient care|electronic health records|EHR|HIPAA|medical terminology|public health|epidemiology|clinical research|
laboratory|PCR|cell culture|microscopy|chromatography|HPLC|spectroscopy|assays|sample preparation|GIS|ArcGIS|field work|
hospitality|food safety|reservations|point of sale|guest services|front desk|travel|event marketing|
psychology|counseling|crisis intervention|behavioral health|social work|child development|classroom management|special education|
policy analysis|legislative|government affairs|advocacy|grant management|archival research|translation|proofreading|AP style|
paralegal|litigation|due diligence|Westlaw|LexisNexis|contract review|underwriting|actuarial|insurance|claims|real estate|property management|
credit analysis|equity research|portfolio management|mergers and acquisitions|private equity|financial planning|treasury|
nursing|phlebotomy|vital signs|pharmacy|physical therapy|nutrition|patient scheduling|ELISA|flow cytometry|Western blot|sequencing|
bioinformatics|ecology|wildlife|agriculture|horticulture|animal care|sustainability|LEED|Rhino|SketchUp|interior design|fashion|
technical writing|surveys|interviews|qualitative research|literature review|AutoCAD|Revit|SolidWorks|CAD|
finite element analysis|ANSYS|GD&T|machining|CNC|3D printing|HVAC|surveying|construction|OSHA|safety""".replace("\n", "")

CUE = re.compile(r"experience|proficien|knowledge|familiar|skill|using|tools?\b|software|coursework|certif|understanding", re.I)
NOT_TERMS = set("""a an and are as at be by for from in into is it its of on or our that the their this to we will with you your
who what when how have has can may must not all any other such more than up new well one two years year day days week weeks per
i ii iii january february march april june july august september october november december monday tuesday wednesday thursday
friday spring summer fall winter united states us usa u.s bachelor bachelor's master master's degree gpa intern interns
internship internships company team work working job role position experience skills ability strong including equal opportunity
employer employment applicants candidates""".split())


def jd_terms(jd: str) -> list[str]:
    """Names and repeated two-word phrases in the posting itself, so any field's words are counted."""
    header, rule, text = jd.partition("-" * 60)
    if not rule:
        header, text = "", jd
    company = re.search(r"^Company:(.*)$", header, re.M)
    skip = NOT_TERMS | set(re.findall(r"[a-z0-9']+", company.group(1).lower() if company else ""))
    names, pairs = [], Counter()
    for s in re.split(r"(?<=[.!?;:])\s+|\n+", text):
        s = s.strip(" \u2022*-\t")
        if CUE.search(s):
            for m in re.finditer(r"(?<=[\s(/])[A-Z][\w+#&-]*(?: [A-Z][\w+#&-]*){0,2}", s):
                words = m.group(0).rstrip("-&").split()
                if not any(w.lower() in skip for w in words):
                    names.append(" ".join(words))
        words = re.findall(r"[a-z][a-z'-]+|[.,;:()/]", s.lower())
        pairs.update(f"{a} {b}" for a, b in zip(words, words[1:])
                     if len(a) > 3 and len(b) > 3 and not {a, b} & skip)
    return names + [p for p, n in pairs.most_common(12) if n > 1]


def taxonomy_terms(kit: Path) -> list[str]:
    p = kit / "resume_builder/support/skills_taxonomy.md"
    if not p.exists():
        return []
    out = []
    for m in re.finditer(r"^\|\s*([^|]+?)\s*\|\s*(proficient|familiar|expert)", p.read_text(encoding="utf-8", errors="replace"), re.M | re.I):
        name = re.sub(r"\(.*?\)", "", m.group(1)).strip()
        out += [s.strip() for s in re.split(r"/| or ", name) if 1 <= len(s.strip()) <= 30]
    return out


CASED = {"Excel", "Word", "Access", "Lean", "Workday", "Oracle", "Canva", "React", "Angular", "Flask", "Swift", "Ruby", "Scala", "Spark",
         "Kafka", "Airflow", "Snowflake", "Flutter", "Rhino"}      # also ordinary words


def count(term: str, text: str) -> int:
    if term in CASED or len(term) <= 3 and re.fullmatch(r"[A-Za-z0-9+#]+", term):   # C, CAN, SPI, LIN: case-sensitive
        return len(re.findall(rf"(?<![\w+#]){re.escape(term)}(?![\w+#])", text))
    suffix = r"(?:s|es|d|ed|ing|ged|ging)?" if term[-1].isalpha() else ""
    return len(re.findall(rf"(?<![\w+#]){re.escape(term.lower())}{suffix}(?![\w+#])", text.lower()))


def ats(jd: str, docs: dict[str, str], kit: Path, top: int = 20) -> list[str]:
    vocab = list(dict.fromkeys([*TECH.split("|"), *OTHER_FIELDS.split("|"), *taxonomy_terms(kit), *jd_terms(jd)]))
    vocab = list({t.lower() if len(t) > 3 else t: t for t in reversed(vocab)}.values())[::-1]
    req = re.split(r"(?i)(what you.ll bring|requirements|qualifications|you have|about you|must have)", jd, maxsplit=1)
    req_text = "".join(req[1:]) if len(req) > 1 else ""
    scored = []
    for t in vocab:
        n = count(t, jd)
        if n:
            scored.append((n + count(t, req_text), n, t))
    # drop a term when a longer selected term contains it with the same count (e.g. Kalman vs Kalman filter)
    scored.sort(key=lambda x: (-x[0], -len(x[2])))
    picked: list[tuple[int, str]] = []
    for _, n, t in scored:
        if any((t.lower() in p.lower() or p.lower().startswith(t.lower()[:-3])) and n <= pn
               for pn, p in picked if len(t) > 5 or t.lower() in p.lower()):
            continue
        picked.append((n, t))
        if len(picked) >= top:
            break
    names = list(docs)
    rows = [f"| keyword | JD | {' | '.join(names)} |", "|---|---|" + "---|" * len(names)]
    hit = 0
    for n, t in picked:
        cs = [count(t, docs[k]) for k in names]
        hit += cs[0] > 0
        rows.append(f"| {t} | {n} | {' | '.join(str(c) for c in cs)} |")
    rows.append(f"Verbatim match ({names[0]}): {hit}/{len(picked)} = {100 * hit // max(1, len(picked))}%")
    missing = [t for n, t in picked if count(t, docs[names[0]]) == 0 and n >= 2]
    if missing:
        rows.append("In the JD 2+ times but not in the " + names[0] + ": " + ", ".join(missing))
    sat = [t for _, t in picked if count(t, docs[names[0]]) > 8]
    if sat:
        rows.append("Over-saturated (>8 uses): " + ", ".join(sat))
    rows.append("(Verbatim only. Judge synonyms and truthful additions yourself.)")
    return rows


# ---------- repeats across letters ----------

def sentences_of(tex: str) -> list[str]:
    text = " ".join(cl_paragraphs(tex))
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text)) if len(s.split()) >= 8]


def repeats(tex_path: Path, folder: Path) -> list[tuple[str, str]]:
    """(sentence, earlier letter) for sentences of 8+ words that another package's letter also has."""
    def key(s: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", s.lower()))
    mine = {key(s): s for s in sentences_of(tex_path.read_text(encoding="utf-8", errors="replace"))}
    found = {}
    for other in sorted(folder.rglob("*cover_letter*.tex")):
        if other.resolve().parent == tex_path.resolve().parent:
            continue
        for s in sentences_of(other.read_text(encoding="utf-8", errors="replace")):
            if key(s) in mine:
                found.setdefault(mine[key(s)], other.parent.name)
    return list(found.items())


# ---------- main ----------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tex", type=Path)
    ap.add_argument("--jd", type=Path)
    ap.add_argument("--resume", type=Path, help="resume .tex, when checking a cover letter")
    ap.add_argument("--kind", choices=["resume", "cl"], help="default: from the file name")
    ap.add_argument("--against", type=Path, help="folder of earlier packages: list repeated letter sentences")
    ap.add_argument("--kit", type=Path, default=Path(__file__).resolve().parent.parent / "kit",
                    help="whose word rules and skills list to use")
    a = ap.parse_args(argv)
    tex_path = a.tex.resolve()
    if not tex_path.exists():
        print(f"not found: {a.tex}")
        return 2
    kit = a.kit.resolve()
    tex = tex_path.read_text(encoding="utf-8", errors="replace")
    is_cl = (a.kind == "cl") if a.kind else ("cover_letter" in tex_path.name or "\\makelettertitle" in tex)
    text = render(body(tex))

    print(f"# kitcheck: {tex_path.name} ({'cover letter' if is_cl else 'resume/CV'})")
    info = pdf_info(tex_path)
    if info.get("pages") is not None:
        line = f"Pages: {info['pages']}"
        if "blank_lines_last_page" in info:
            line += f" | blank space at bottom of last page: ~{info['blank_lines_last_page']} lines"
        print(line + ("  (PDF older than .tex: recompile first)" if info.get("stale") else ""))
    else:
        print("Pages: no compiled PDF/log found (compile first)")
    if info.get("fill_note"):
        print(info["fill_note"])

    if is_cl:
        paras = cl_paragraphs(tex)
        words = sum(len(p.split()) for p in paras)
        print(f"Words (body): {words} | Paragraphs: {len(paras)} ({', '.join(str(len(p.split())) for p in paras)} words)")
        openers = [" ".join(p.split()[:2]).lower() for p in paras]
        dup = [o for o, c in Counter(openers).items() if c > 1]
        if dup:
            print(f"Paragraphs share an opener: {dup}")

    counts: dict = {}
    fp = fingerprint(tex, text, kit, is_cl, counts)
    print(f"'X, Y, and Z' lists: {counts.get('triplets', 0)} (max 2; a fix must not push it over)")
    print("AI-fingerprint scan: " + ("clean" if not fp else f"{len(fp)} issue(s)"))
    for f in fp:
        print(f"  - {f}")

    if a.against and is_cl:
        rep = repeats(tex_path, a.against.resolve())
        print(f"Sentences also in an earlier letter: {len(rep)}")
        for sentence, where in rep:
            print(f"  = [{where}] {sentence}")

    if a.jd and a.jd.exists():
        docs = {("CL" if is_cl else "resume"): text}
        if a.resume and a.resume.exists():
            docs["resume"] = render(body(a.resume.read_text(encoding="utf-8", errors="replace")))
        print("\nATS keywords (top JD terms):")
        for r in ats(a.jd.read_text(encoding="utf-8", errors="replace"), docs, kit):
            print(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
