"""Compare saved internship postings with the candidate knowledge base."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from skills2market.eligibility import levels_named, own_level


@dataclass
class Example:
    key: str
    company: str
    title: str
    sentence: str


@dataclass
class Gap:
    name: str
    kind: str
    postings: int
    required: int
    preferred: int
    status: str
    note: str
    examples: list[Example] = field(default_factory=list)


@dataclass
class Report:
    postings: int
    gaps: list[Gap]
    have: list[Gap]


MAJOR = (r"\b(?:(?:computer|electrical|aerospace|mechanical|civil|chemical|industrial|biomedical|environmental|materials) engineering|"
         r"(?:computer|data|political|environmental|information|animal|actuarial) science|accounting|finance|economics|marketing|"
         r"business(?: administration| analytics)?|supply chain(?: management)?|human resources|information systems|mathematics|"
         r"statistics|physics|chemistry|biology|biochemistry|psychology|sociology|communications?|journalism|public relations|"
         r"public health|nursing|kinesiology|education|english|history|graphic design|architecture|construction management|"
         r"hospitality(?: management)?)\b")

# Canonical names and conservative variants. Exact, bounded matching avoids treating
# ordinary words ("can", "go", "spring") as technical requirements.
VOCAB = {
 "skill": {
  "languages": {
   "C": [r"(?<![\w])C(?![\w+#-])", r"\bC language\b"],
   "C++": [r"(?<![\w+])C\+\+(?![\w+])"], "Python": [r"\bPython\b"], "Java": [r"\bJava\b"],
   "Rust": [r"\bRust\b"], "Go": [r"\bGo(?:lang)?\b"], "Ada": [r"\bAda\b"],
   "C#": [r"(?<![\w])C#(?![\w])", r"\bC sharp\b"], "JavaScript": [r"\bJavaScript\b"],
   "TypeScript": [r"\bTypeScript\b"], "MATLAB": [r"\bMATLAB\b"], "SQL": [r"\bSQL\b"],
   "Kotlin": [r"\bKotlin\b"], "PHP": [r"\bPHP\b"], "HTML and CSS": [r"\bHTML5?\b", r"\bCSS3?\b"],
  },
  "electronics": {
   "I2C": [r"\bI2C\b", r"\bI²C\b"], "SPI": [r"\bSPI\b"], "CAN bus": [r"\bCAN(?: bus)?\b"],
   "RTOS": [r"\bRTOS\b", r"real[- ]time operating system"], "FreeRTOS": [r"\bFreeRTOS\b"],
   "Device drivers": [r"\bdevice drivers?\b", r"\bdriver development\b"],
   "PLC programming": [r"\bPLCs?\b", r"\bladder logic\b", r"\bSCADA\b"], "Circuit design": [r"\bcircuit (?:design|analysis)\b"],
   "Power systems": [r"\bpower (?:systems|distribution|electronics)\b"], "LabVIEW": [r"\bLabVIEW\b"],
   "FPGA": [r"\bFPGA(?:s)?\b"], "VHDL": [r"\bVHDL\b"], "Verilog": [r"\bVerilog\b"],
   "PCB design": [r"\bPCB(?: design| layout| schematics?)\b", r"printed circuit board design"],
   "Schematic tools": [r"\bschematic(?: capture| design|s)?\b", r"\bKiCad\b", r"\bAltium\b", r"\bOrCAD\b"],
   "Oscilloscope": [r"\boscilloscopes?\b", r"\bscope measurements?\b"],
   "Logic analyzer": [r"\blogic analy[sz]ers?\b"], "UART": [r"\bUART\b"],
   "Embedded programming": [r"\bembedded (?:C|C\+\+|programming|software|firmware)\b", r"\bfirmware development\b"],
  },
  "os_tools": {
   "Docker": [r"\bDocker\b"], "Kubernetes": [r"\bKubernetes\b", r"\bK8s\b"],
   "Jenkins": [r"\bJenkins\b"], "Jira": [r"\bJira\b"], "CI/CD": [r"\bCI\s*/\s*CD\b", r"continuous integration(?: and delivery)?", r"\bGitHub Actions\b"],
   "CMake": [r"\bCMake\b"], "Terraform": [r"\bTerraform\b"], "Bash": [r"\bBash\b", r"\bshell scripting\b"],
   "Agile": [r"\bagile\b"], "Cloud": [r"\bcloud (?:computing|platforms?|infrastructure|services?|deployment)\b"],
   "Linux": [r"\bLinux\b"], "Git": [r"\bGit(?:Hub)?\b"], "AWS": [r"\bAWS\b", r"Amazon Web Services"],
   "Azure": [r"\bAzure\b"], "GDB": [r"\bGDB\b"],
  },
  "testing": {
   "Unit testing": [r"\bunit[- ]tests?\b", r"\bunit testing\b"],
   "GoogleTest": [r"\bGoogleTest\b", r"\bGTest\b"], "pytest": [r"\bpytest\b"],
   "Hardware-in-the-loop": [r"\bhardware[- ]in[- ]the[- ]loop\b", r"\bHIL testing\b"],
   "Requirements verification": [r"\brequirements? (?:verification|validation|traceability)\b"],
   "Automated testing": [r"\bautomated tests?\b", r"\btest automation\b"],
   "Integration testing": [r"\bintegration tests?\b", r"\bintegration testing\b"],
  },
  "software": {
   "Data structures and algorithms": [r"\bdata structures?(?:\s+(?:and|&)\s+algorithms?)?\b", r"\bDSA\b"],
   "Object-oriented programming": [r"\bobject[- ]oriented (?:programming|design)\b", r"\bOOP\b"],
   "Databases": [r"\bdatabases?\b", r"\bPostgreSQL\b", r"\bMySQL\b", r"\bMongoDB\b"], "REST APIs": [r"\bREST(?:ful)? APIs?\b"],
   "Web frameworks": [r"\b(?:Django|Flask|Spring Boot|React|Angular)\b"],
   "Protobuf/gRPC": [r"\bProtobuf\b", r"\bgRPC\b"], "Encryption": [r"\bencryption\b", r"\bcryptography\b"],
  },
  "data_science": {
   "pandas and NumPy": [r"\bpandas\b", r"\bNumPy\b"], "scikit-learn": [r"\bscikit[- ]learn\b"],
   "Data pipelines": [r"\bdata pipelines?\b", r"\bETL\b", r"\bdata engineering\b"], "Snowflake": [r"\bSnowflake\b"],
   "Natural language processing": [r"\bnatural language processing\b", r"\bNLP\b"], "Deep learning": [r"\bdeep learning\b"],
   "Databricks": [r"\bDatabricks\b", r"\bApache Spark\b", r"\bPySpark\b"],
  },
  "security_it": {
   "Cybersecurity": [r"\bcyber ?security\b", r"\binformation security\b"], "Networking": [r"\bcomputer networking\b", r"\bTCP/IP\b"],
   "Penetration testing": [r"\bpenetration testing\b"], "SIEM": [r"\bSIEM\b", r"\bSplunk\b"],
   "Technical support": [r"\btechnical support\b", r"\bhelp ?desk\b"], "Active Directory": [r"\bActive Directory\b"],
   "ServiceNow": [r"\bServiceNow\b"],
  },
  "mobile_design": {
   "Android development": [r"\bAndroid (?:development|apps?|Studio)\b"], "iOS development": [r"\biOS (?:development|apps?)\b", r"\bSwiftUI\b"],
   "UX design": [r"\bUX\b", r"\buser experience design\b"], "UI design": [r"\bUI design\b", r"\buser interface design\b"],
   "Accessibility": [r"\bweb accessibility\b", r"\bWCAG\b"],
  },
  "robotics_ml": {
   "ROS": [r"\bROS ?2?\b"],
   "Simulink": [r"\bSimulink\b"], "Control theory": [r"\bcontrol theory\b", r"\bcontrols? design\b"],
   "OpenCV": [r"\bOpenCV\b"], "PyTorch": [r"\bPyTorch\b"], "TensorFlow": [r"\bTensorFlow\b"],
   "Machine learning": [r"\bmachine learning\b", r"\bML models?\b"],
   "Signal processing": [r"\bsignal processing\b"], "RF": [r"\bRF\b", r"\bradio frequency\b"],
  },
  "office_data": {
   "Excel": [r"\bExcel\b(?! (?:in|at|as)\b)", r"\bspreadsheets?\b"], "PowerPoint": [r"\bPowerPoint\b"],
   "Microsoft Office": [r"\b(?:Microsoft|MS) Office\b"], "Tableau": [r"\bTableau\b"], "Power BI": [r"\bPower ?BI\b"],
   "R": [r"(?<![\w&.])R(?= (?:programming|language|or Python)|, Python| ?/ ?Python)", r"\bPython(?:,| or| and|/) ?R\b(?!&)", r"\bRStudio\b"],
   "SPSS": [r"\bSPSS\b"], "SAS": [r"\bSAS\b"], "Stata": [r"\bStata\b"], "VBA": [r"\bVBA\b"],
   "Data analysis": [r"\bdata analy(?:sis|tics)\b", r"\banaly[sz](?:e|ing) data\b"],
   "Data visualization": [r"\bdata visuali[sz]ations?\b", r"\bdashboards?\b"], "Statistics": [r"\bstatistic(?:s|al analysis)\b"],
  },
  "business_finance": {
   "Financial modeling": [r"\bfinancial model(?:s|ing)?\b"], "Financial analysis": [r"\bfinancial analysis\b"],
   "Accounting": [r"\baccounting (?:principles|knowledge|software|experience)\b", r"\bGAAP\b", r"\bIFRS\b"],
   "Bookkeeping": [r"\bbookkeeping\b", r"\bQuickBooks\b"], "Budgeting and forecasting": [r"\bbudgeting\b", r"\bforecasting\b"],
   "Valuation": [r"\bvaluations?\b", r"\bDCF\b"], "Auditing": [r"\bauditing\b", r"\baudit experience\b"],
   "Bloomberg Terminal": [r"\bBloomberg\b"], "SAP": [r"\bSAP\b"], "CRM software": [r"\bCRM\b", r"\bSalesforce\b", r"\bHubSpot\b"],
   "Supply chain": [r"\bsupply chain\b"], "Inventory management": [r"\binventory (?:management|control)\b"],
   "Project management": [r"\bproject management\b"], "Market research": [r"\bmarket research\b"],
  },
  "marketing_media": {
   "Social media": [r"\bsocial media\b"], "SEO": [r"\bSEO\b", r"\bsearch engine optimization\b"],
   "Google Analytics": [r"\bGoogle Analytics\b"], "Google Ads": [r"\bGoogle Ads\b"],
   "Email marketing": [r"\bemail (?:marketing|campaigns?)\b", r"\bMailchimp\b"],
   "Copywriting": [r"\bcopywriting\b", r"\bcontent (?:creation|writing)\b"], "Canva": [r"\bCanva\b"],
   "Adobe Creative Cloud": [r"\bAdobe (?:Creative (?:Cloud|Suite)|Photoshop|Illustrator|InDesign)\b", r"\bPhotoshop\b", r"\bInDesign\b"],
   "Figma": [r"\bFigma\b"], "Video editing": [r"\bvideo editing\b", r"\bPremiere Pro\b", r"\bFinal Cut\b"],
  },
  "lab_health": {
   "PCR": [r"\bq?PCR\b"], "Cell culture": [r"\bcell culture\b"], "Microscopy": [r"\bmicroscopy\b"],
   "Chromatography": [r"\bchromatography\b", r"\bHPLC\b"], "Good laboratory practice": [r"\bG[LM]P\b"],
   "Electronic health records": [r"\belectronic (?:health|medical) records?\b", r"\bEHR\b", r"\bEMR\b"],
   "HIPAA": [r"\bHIPAA\b"], "Clinical research": [r"\bclinical (?:research|trials?)\b"],
  },
  "nature_food": {
   "Environmental sampling": [r"\b(?:water|soil|environmental) sampling\b"], "Environmental permitting": [r"\benvironmental (?:permitting|compliance)\b"],
   "Animal care": [r"\banimal (?:care|handling|husbandry)\b"], "Food safety": [r"\bfood safety\b", r"\bServSafe\b", r"\bHACCP\b"],
   "Sustainability reporting": [r"\bsustainability report(?:s|ing)\b", r"\bESG\b"],
  },
  "people_policy_law": {
   "Recruiting": [r"\brecruiting\b", r"\btalent acquisition\b"], "Payroll": [r"\bpayroll\b", r"\bHRIS\b"],
   "Legal research": [r"\blegal research\b", r"\bWestlaw\b", r"\bLexisNexis\b"], "Contract review": [r"\bcontract (?:review|drafting)\b"],
   "Policy analysis": [r"\bpolicy (?:analysis|research)\b"], "Grant writing": [r"\bgrant[- ]writing\b"],
   "Fundraising": [r"\bfundraising\b"], "Case management": [r"\bcase management\b"],
   "Lesson planning": [r"\blesson plan(?:s|ning)\b", r"\bcurriculum (?:design|development)\b"],
   "Survey research": [r"\bsurvey (?:design|research)\b", r"\bQualtrics\b"], "Qualitative research": [r"\bqualitative (?:research|analysis)\b"],
  },
  "writing_events": {
   "Public relations": [r"\bpublic relations\b", r"\bpress releases?\b"], "News writing": [r"\bAP style\b", r"\bnews ?writing\b"],
   "Photography": [r"\bphotography\b"], "Editing": [r"\bcopy ?editing\b", r"\bproofreading\b"], "WordPress": [r"\bWordPress\b"],
   "Hospitality operations": [r"\bguest services?\b", r"\bfront desk\b", r"\bfood and beverage\b"],
  },
  "design_build": {
   "Civil 3D": [r"\bCivil 3D\b"], "Structural analysis": [r"\bstructural analysis\b", r"\bETABS\b", r"\bSTAAD\b"],
   "Surveying": [r"\bland surveying\b", r"\bsurveying\b"], "Construction estimating": [r"\bcost estimat(?:es|ing|ion)\b", r"\bBluebeam\b"],
   "Process simulation": [r"\bAspen (?:Plus|HYSYS)\b"], "HVAC design": [r"\bHVAC\b"], "SketchUp": [r"\bSketchUp\b", r"\bRhino 3D\b"],
   "Lean manufacturing": [r"\blean manufacturing\b", r"\bSix Sigma\b"], "3D printing": [r"\b3D printing\b", r"\badditive manufacturing\b"],
   "AutoCAD": [r"\bAutoCAD\b"], "Revit": [r"\bRevit\b"], "SolidWorks": [r"\bSolid ?Works\b"], "CAD": [r"\bCAD\b"],
   "Finite element analysis": [r"\bfinite element\b", r"\bFEA\b", r"\bANSYS\b"], "GD&T": [r"\bGD&T\b"],
   "Machining": [r"\bmachining\b", r"\bCNC\b"], "GIS": [r"\bGIS\b", r"\bArcGIS\b"],
  },
 },
 "experience": {
  "Previous internship": [r"\bprevious (?:internship|intern|industry experience)\b", r"\bprior internship\b"],
  "Customer service": [r"\bcustomer service\b", r"\bclient[- ]facing\b"],
  "Event planning": [r"\bevent (?:planning|coordination)\b"], "Tutoring or teaching": [r"\btutoring\b", r"\bteaching experience\b"],
  "Team projects": [r"\bteam projects?\b", r"\bcollaborat(?:e|ion) with (?:a )?team\b"],
  "Technical documentation": [r"\btechnical documentation\b", r"\bdocument(?:ation|ing) (?:software|design|process|test)\b"],
  "Sales": [r"\bsales experience\b", r"\bretail experience\b"], "Volunteering": [r"\bvolunteer(?:ing)? experience\b", r"\bcommunity service\b"],
  "Leadership": [r"\bleadership experience\b"], "Public speaking": [r"\bpublic speaking\b", r"\bpresentation skills\b"],
  "Research": [r"\bresearch experience\b"], "Lab work": [r"\blab(?:oratory)? experience\b"], "Field work": [r"\bfield ?work\b"],
  "Patient contact": [r"\bpatient (?:care|contact)\b"], "Regulated industries": [r"\bFDA regulations?\b", r"\bOSHA\b", r"\bISO \d{4,5}\b"],
  "Hardware/software integration": [r"\bhardware[/ ]software integration\b"],
 },
 "qualification": {
  "Class standing": [r"\b(?:rising|incoming|current)\s+(?:freshman|sophomore|junior|senior)\b", r"\b(?:junior|senior|sophomore|freshman) standing\b", r"\b(?:third|fourth|3rd|4th)[- ]year student\b", r"\bjunior or senior\b"],
  "Graduation window": [r"\bgraduat\w*[^.\n]{0,55}\b20\d{2}\b", r"\bclass of 20\d{2}\b"],
  "Current enrollment": [r"\bcurrently (?:enrolled|pursuing)\b", r"\benrolled in (?:a )?(?:bachelor|b\.s\.)"],
  "Security clearance": [r"\b(?:active|current|secret|top secret|TS/SCI) clearance\b", r"\bclearance (?:held|required|eligible)\b"],
  "GPA minimum": [r"\bGPA of?\s*\d(?:\.\d+)?\s*(?:or higher|minimum|above)?\b", r"\bminimum GPA\b"],
  "Specific major": [MAJOR],
  "On-site or relocation": [r"\bon[- ]site\b", r"\bin[- ]office\b", r"\bmust relocate\b", r"\brelocation required\b"],
  "Citizenship/work authorization": [r"\bU\.S\. citizen\b", r"\bUS citizen\b", r"\bwork authorization\b", r"\bITAR\b"],
 },
}

PREFERENCE = re.compile(r"\b(preferred|preferably|preferred qualifications|nice to have|a plus|bonus|ideally|desirable|familiarity with|would be an asset)\b", re.I)
REQUIRE = re.compile(r"\b(required|requirement|must|minimum|qualification|experience (?:with|in|writing|developing)|proficient|ability to|responsibilit\w*|you will|will (?:design|develop|write|test|support|work|build|contribute)|currently pursuing|currently enrolled|rising (?:junior|senior)|familiarity|familiar with|exposure to|knowledge of|working knowledge|understanding of|coursework|have experience)\b", re.I)
ALT_LIST = re.compile(r"\b(?:or|one or more|one of|any of|a variety of|various|such as|including|e\.g\.|for example|or similar|or equivalent|programming experience in|proficiency in a variety of)\b|(?<!\w)C/C\+\+(?![\w+])|(?<!\w)C\+\+/Python(?!\w)", re.I)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _header(text: str) -> tuple[dict, str]:
    rule = "-" * 60
    header, body = (text.split(rule, 1) + [""])[:2] if rule in text else ("", text)
    values = {}
    for line in header.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            values[k.strip().lower()] = v.strip()
    return values, body.strip()


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


def stamp(kit: Path, jobs: list) -> tuple:
    """Changes when the jobs or the knowledge base do, so a report can be kept until then."""
    from skills2market.profile import KB_GLOBS
    postings = hash(frozenset((r.key, len(r.listing.get("description") or "")) for r in jobs))
    files = []
    for pattern in KB_GLOBS:
        for p in kit.glob(pattern):
            try:
                s = p.stat()
                files.append((str(p), s.st_mtime_ns, s.st_size))
            except OSError:
                pass
    return postings, hash(frozenset(files))


def collect(settings, jobs: list) -> list[dict]:
    """Read full saved JDs and sufficiently detailed live records, deduplicating by text."""
    from skills2market import kit
    records = []
    by_text = {}
    root = Path(settings.kit_path) / "JDs"
    if root.exists():
        for path in sorted(root.glob("*.txt")):
            raw = _read(path)
            h, body = _header(raw)
            if len(body) < 450 or re.search(r"\b(template|example posting|insert job description)\b", body[:700], re.I):
                continue
            if not h.get("company") or not h.get("title"):
                continue
            body = kit.jd_body(path)
            rec = {"key": path.stem, "company": h["company"], "title": h["title"], "text": body}
            n = _norm(body)
            if n and n not in by_text:
                by_text[n] = rec
    for job in jobs or []:
        listing = getattr(job, "listing", {}) or {}
        if hasattr(job, "job"):
            try: listing = job.job.to_dict()
            except Exception: pass
        desc = str(listing.get("description", "") or "")
        if len(desc.strip()) < 450:
            continue
        n = _norm(desc)
        if not n or n in by_text:
            continue
        by_text[n] = {"key": getattr(job, "key", ""), "company": listing.get("company", ""),
                      "title": listing.get("title", ""), "text": desc}
    records = list(by_text.values())
    return records


def _taxonomy_status(settings):
    kit = Path(settings.kit_path)
    tax = _read(kit / "resume_builder/support/skills_taxonomy.md")
    have = set()
    for name in re.findall(r"^\|\s*([^|]+?)\s*\|\s*(?:proficient|familiar|expert)\s*\|", tax, re.M | re.I):
        have |= {name.lower().strip(), re.sub(r"\s*\(.*?\)", "", name).lower().strip()}
    confirmed = set()
    m = re.search(r"Confirmed NOT experienced[^:]*:\*{0,2}\s*([^\n]+)", tax, re.I)
    if m:
        confirmed.update(x.strip().lower() for x in re.split(r",|\band\b", m.group(1).split(".")[0]))
    notes = _read(kit / "knowledge_base/notes/skills2market_answers.md")
    experiences = "\n".join(_read(p) for p in sorted((kit / "resume_builder/experience").glob("*.md")))
    confirmed -= {"", "none"}
    prose = notes + "\n" + experiences
    return have, confirmed, prose, experiences


def _approved_facts(settings) -> list[str]:
    """Facts the candidate approved in the app, one line each, without the notes around them."""
    folder = Path(settings.kit_path) / "resume_builder/experience"
    lines = [f for p in sorted(folder.glob("experience_added_*.md")) for f in re.findall(r"^\*\*Fact:\*\* (.+)$", _read(p), re.M)]
    return [f for f in lines if not re.search(r"\b(?:not|never|no|without|\w+n't)\b", f, re.I)]


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#]+", s.lower()))


def _status(name, patterns, have, confirmed, prose, experiences=""):
    low = name.lower()
    aliases = {"data structures and algorithms": ("data structures & algorithms", "data structures", "algorithms"),
               "git": ("git / github", "github"), "ci/cd": ("ci", "github actions"),
               "schematic tools": ("kicad", "altium", "orcad"),
               "team projects": ("teamwork", "team leadership"),
               "excel": ("microsoft excel", "ms excel"), "microsoft office": ("excel", "microsoft excel"),
               "crm software": ("salesforce", "hubspot"), "bookkeeping": ("quickbooks",),
               "adobe creative cloud": ("photoshop", "illustrator", "indesign", "adobe photoshop", "adobe illustrator"),
               "cad": ("solidworks", "autocad", "revit", "onshape", "fusion 360"),
               "finite element analysis": ("ansys", "fea")}
    if low in have or any(a in have for a in aliases.get(low, ())):
        return "have", "Listed in the skills taxonomy."
    if name == "Previous internship" and re.search(r"\bintern(?:ships?)?\b", experiences, re.I):
        return "have", "An internship appears in the experience files."
    if name == "Team projects" and re.search(r"\bteam project|project team\b", experiences, re.I):
        return "have", "Team project work appears in the experience files."
    if any(low == c or _words(low) <= _words(c) or set() < _words(c) <= _words(low) for c in confirmed):
        return "confirmed_no", "The knowledge base explicitly records this as not experienced."
    # Match mentions in prose without treating planned work as having it.
    for p in patterns:
        matched = [x.strip() for x in re.split(r"(?<=[.!?])\s+", prose) if re.search(p, x, re.I)]
        for sentence in matched:
            if re.search(r"not on record|never claim|not yet|not done|planned only|no evidence", sentence, re.I):
                return "not_on_record", f"Knowledge base note: {sentence[:220]}"
        for sentence in matched:
            if sentence and re.search(r"\b(?:used|wrote|built|tested|worked|configured|designed|implemented|ran|created|developed|led|covered|coursework|experience|familiar)\b", sentence, re.I):
                return "mentioned", f"Mentioned in the knowledge base: {sentence[:220]}"
    return "not_on_record", "Not on record; this does not mean you lack the experience."


def _qualification_state(settings, name, sentence):
    """Use profile.yaml for explicit eligibility facts, without exposing values."""
    from skills2market.config import Candidate
    answers = Candidate.load()
    edu = answers.get("education", {}) or {}
    auth = answers.get("work_eligibility", {}) or {}
    if name == "Graduation window":
        years = [int(x) for x in re.findall(r"20\d{2}", sentence)]
        year = int(edu["graduation_year"]) if str(edu.get("graduation_year", "")).isdigit() else None
        if year and years:
            if re.search(r"or later|after|at least", sentence, re.I):
                meets = year >= min(years)
            elif re.search(r"or earlier|before|by", sentence, re.I):
                meets = year <= max(years)
            else:
                meets = year in years or (len(years) > 1 and min(years) <= year <= max(years))
            return ("have", "Graduation timing is in profile.yaml.") if meets else ("confirmed_no", "The requested graduation window does not match profile.yaml.")
    elif name == "Class standing":
        standing = str(edu.get("class_standing_during_internship", "")).casefold()
        asked, mine = levels_named(sentence), own_level(standing)
        if asked and mine:
            above = re.search(r"or (?:above|higher|later)|at least|minimum", sentence, re.I)
            fits = mine in asked or (above and 4 >= mine > min(asked))
            return ("have", "Class standing is in profile.yaml.") if fits else ("not_on_record", "The posting asks for a different class standing than recorded in profile.yaml.")
    elif name == "GPA minimum":
        minimum = re.search(r"\bGPA of?\s*(\d(?:\.\d+)?)", sentence, re.I)
        gpa = float(edu.get("gpa")) if re.fullmatch(r"\d(?:\.\d+)?", str(edu.get("gpa", ""))) else None
        if minimum and gpa is not None:
            return ("have", "GPA eligibility is in profile.yaml.") if gpa >= float(minimum.group(1)) else ("confirmed_no", "The posted GPA minimum is above the recorded GPA.")
    elif name == "Specific major":
        major = str(edu.get("major", "")).casefold()
        if major:
            low = sentence.casefold()
            accepted = major in low or any(re.search(rf"\b{re.escape(m.casefold())}\b", major)
                                           for m in re.findall(MAJOR, sentence, re.I))
            if accepted:
                return ("have", "Major is in profile.yaml.")
            if re.search(r"related (?:field|discipline|major|area)|engineering in general|technical (?:field|degree)|equivalent technical", low):
                return None
            return ("not_on_record", "The posting doesn't name the major recorded in profile.yaml.")
    elif name == "Security clearance" and re.search(r"must have|must hold|active|current clearance", sentence, re.I):
        return ("have", "profile.yaml records a clearance.") if auth.get("security_clearance") else (
            "confirmed_no", "profile.yaml records no held security clearance.")
    elif name == "Citizenship/work authorization" and re.search(r"citizen|US person|work authorization", sentence, re.I):
        only_citizens = (re.search(r"citizen", sentence, re.I) and
                         not re.search(r"permanent resident|green card|authoriz|US person|U\.S\. person", sentence, re.I))
        if (only_citizens and auth.get("us_citizen") is False) or auth.get("authorized_to_work_in_us") is False:
            return ("confirmed_no", "The posting's work authorization rule doesn't match profile.yaml.")
        if auth.get("us_citizen") or (auth.get("authorized_to_work_in_us") and not only_citizens):
            return ("have", "Work authorization is in profile.yaml.")
    elif name == "Citizenship/work authorization" and re.search(r"\bITAR\b", sentence, re.I):
        if auth.get("us_citizen"):
            return ("have", "Export-control eligibility is recorded in profile.yaml.")
    elif name == "On-site or relocation" and re.search(r"must relocate|relocation required", sentence, re.I):
        if answers.get("availability.willing_to_relocate"):
            return ("have", "Relocation willingness is in profile.yaml.")
    elif name == "On-site or relocation" and re.search(r"on[- ]site|in[- ]office", sentence, re.I):
        if answers.get("availability.willing_to_work_onsite"):
            return ("have", "On-site willingness is recorded in profile.yaml.")
    return None


def _split_sentences(text):
    return [s.strip(" \t•-\r") for s in re.split(r"(?<=[.!?])\s+(?=[A-Z•])|\n+", text) if len(s.strip()) > 5]


CUE = re.compile(r"\b(?:experience (?:with|using|in)|proficien\w+ (?:with|in)|knowledge of|familiar(?:ity)? with|skills? in|"
                 r"working with|certified in|exposure to)\s+([^.;\n]{2,160})", re.I)
NOT_TOOLS = _words("""a an the and or of in on with for to our your us usa u.s we you i ability strong excellent bachelor bachelors master
    masters phd bs ba ms gpa intern interns internship summer spring fall winter company team english spanish january february march
    april may june july august september october november december""")


def _known_patterns() -> list[str]:
    return [p for kind, groups in VOCAB.items() for items in (groups.values() if kind == "skill" else [groups])
            for patterns in items.values() for p in patterns]


def _named_tools(sentence: str, known: list[str], company: str) -> set[str]:
    """Names after "experience with" and the like that VOCAB lacks, so other fields' tools are counted too."""
    out = set()
    for listed in CUE.findall(sentence):
        for name in re.findall(r"(?<![\w.&-])[A-Z][\w+#]*(?: [A-Z][\w+#]*){0,2}(?![\w&-])", listed):
            if (2 <= len(name) <= 40 and not _words(name) & (NOT_TOOLS | _words(company))
                    and not any(re.search(p, name, re.I) for p in known)):
                out.add(name)
    return out


def _own_skills(settings, known: list[str]) -> dict[str, list[str]]:
    """The candidate's skills list as search terms, for any field VOCAB doesn't cover."""
    tax = _read(Path(settings.kit_path) / "resume_builder/support/skills_taxonomy.md")
    out = {}
    for row in re.findall(r"^\|\s*([^|]+?)\s*\|\s*(?:proficient|familiar|expert)\s*\|", tax, re.M | re.I):
        name = re.sub(r"\s*\(.*?\)", "", row).strip()
        if len(name) > 2 and not any(re.search(p, name, re.I) for p in known):
            out[name] = [rf"(?<!\w){re.escape(name)}(?!\w)"]
    return out


def analyze(settings, postings: list[dict]) -> Report:
    """Find repeated, contextual requirements unsupported by the knowledge base."""
    have, confirmed, prose, experiences = _taxonomy_status(settings)
    approved = _approved_facts(settings)
    found, supported = {}, {}
    known = _known_patterns()
    own = _own_skills(settings, known)
    named: dict[str, set[str]] = {}          # {tool VOCAB lacks: companies that ask for it}
    for post in postings:
        heading = ""
        for sentence in _split_sentences(post.get("text", "")):
            if len(sentence) < 100 and not re.search(r"[.!?;]", sentence) and re.search(r"\b(qualifications?|requirements?|preferred|nice to have|what you.ll bring|responsibilities|minimum|duties)\b", sentence, re.I):
                heading = sentence
                continue
            if len(sentence) < 20:
                continue
            context = heading + " " + sentence
            if not (REQUIRE.search(context) or PREFERENCE.search(context)):
                continue
            if re.search(r"clearance[^.\n]{0,35}:\s*no\b|no clearance required", sentence, re.I):
                continue
            if re.search(r"options? for .*on[- ]site|on[- ]site work .*can be discussed", sentence, re.I):
                continue
            if re.search(r"\b(our mission|our products|company (?:is|was)|we believe|we are proud|industry leader|we maintain .* working environment|agile, future-ready)\b", sentence, re.I):
                continue
            if re.search(r"^adaptable\s*&\s*agile\b", sentence, re.I):
                continue
            # Company/domain descriptions can name technologies without requiring them.
            if re.search(r"\b(?:following\s+)?(?:domains?|markets?|products?)\b[^.]{0,80}(?:include|including|following|such as)?\s*:", sentence, re.I):
                continue
            pref = bool(PREFERENCE.search(context))
            hits = []
            for kind, groups in VOCAB.items():
                for items in groups.values() if kind == "skill" else [groups]:
                    for name, patterns in items.items():
                        if any(re.search(p, sentence, re.I) for p in patterns):
                            hits.append((name, kind, patterns))
            hits += [(name, "skill", patterns) for name, patterns in own.items()
                     if any(re.search(p, sentence, re.I) for p in patterns)]
            mine = {name.casefold() for name in own}
            for name in _named_tools(sentence, known, str(post.get("company", ""))):
                if name.casefold() not in mine:
                    named.setdefault(name, set()).add(str(post.get("company", "")).casefold() or str(post.get("key", "")))
                    hits.append((name, "skill", [rf"(?<!\w){re.escape(name)}(?!\w)"]))
            # Lists of interchangeable languages/tools/experience are one requirement.
            # If the candidate has one named option, the others in this list aren't gaps.
            if ALT_LIST.search(sentence) and any(_status(n, pats, have, confirmed, prose, experiences)[0] == "have"
                                                  for n, _, pats in hits):
                hits = [(n, k, pats) for n, k, pats in hits
                        if _status(n, pats, have, confirmed, prose, experiences)[0] == "have"]
            seen_here = set()
            for name, kind, patterns in hits:
                if name in {"C", "CAN bus", "Go", "Rust", "REST APIs", "Ada", "Git", "R", "ROS", "SIEM", "SAS", "SAP", "Excel", "CAD"}:
                    if not any(re.search(p, sentence) for p in patterns):
                        continue
                if name == "C" and not re.search(r"\bC\s+(?:language|programming)\b|programming in C\b|\bC/C\+\+|\bC, C\+\+|\bC or C\+\+", sentence):
                    continue
                status, note = _status(name, patterns, have, confirmed, prose, experiences)
                if status != "have" and kind != "qualification" and any(re.search(p, f, 0 if len(name) < 5 else re.I) for f in approved for p in patterns):
                    status, note = "have", "You added this in the app."
                duty_heading = bool(re.search(r"responsibilit|what you.ll do|what you will do|key duties|duties", heading, re.I))
                direct_duty = bool(re.match(r"(?:help|assist|support|write|develop|build|design|work|contribute|participate|conduct|use|perform|test|debug|implement|maintain|create|collaborate|integrate|explore|investigate|review|document|assemble|troubleshoot)\b", sentence, re.I))
                explicit = bool(re.search(r"\b(required|must|minimum|qualification|experience with|proficient|ability to|preferred|bonus|a plus|ideally)\b", sentence, re.I))
                duty_only = (duty_heading or direct_duty) and not explicit and not PREFERENCE.search(context)
                if kind == "qualification":
                    if name == "Specific major" and not re.search(r"\b(?:pursuing|majoring|studying|degree in|enrolled in|major in|program in|rising)\b", sentence, re.I):
                        continue
                    state = _qualification_state(settings, name, sentence)
                    if state:
                        status, note = state
                    elif name == "Specific major" and re.search(r"related (?:field|discipline|major|area)|engineering in general|technical (?:field|degree)|equivalent technical", sentence, re.I):
                        continue
                    if name == "Current enrollment" and re.search(r"currently pursuing|currently enrolled|enrolled in", sentence, re.I):
                        status, note = "have", "Current enrollment is recorded in profile.yaml."
                if status == "have":
                    item = supported.setdefault(name, {"kind": kind, "note": note, "posts": {}, "required": 0, "preferred": 0, "examples": []})
                else:
                    if name in seen_here:
                        continue
                    seen_here.add(name)
                    item = found.setdefault(name, {"kind": kind, "status": status, "note": note,
                                                   "posts": {}, "required": 0, "preferred": 0, "examples": []})
                key = post.get("key", "")
                if key not in item["posts"]:
                    item["posts"][key] = True
                    if not duty_only:
                        item["preferred" if pref else "required"] += 1
                    company = str(post.get("company", "")).casefold() or key
                    if len(item["examples"]) < 3 and all(e.company.casefold() != company for e in item["examples"]):
                        item["examples"].append(Example(key, post.get("company", ""), post.get("title", ""), sentence[:500]))
    gaps = [Gap(name, i["kind"], len(i["posts"]), i["required"], i["preferred"], i["status"], i["note"], i["examples"])
            for name, i in found.items() if (len(i["posts"]) >= 2 or i["kind"] == "qualification")
            and len(named.get(name, "ab")) >= 2]              # a name only one company uses may be its own product
    present = [Gap(name, i["kind"], len(i["posts"]), i["required"], i["preferred"], "have",
                   i["note"], i["examples"]) for name, i in supported.items()]
    order = lambda g: (-g.postings, -g.required, g.name.casefold())
    return Report(len(postings), sorted(gaps, key=order), sorted(present, key=order))
