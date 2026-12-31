"""Matching, gaps, eligibility and packs for students in different majors, with only what a new user has."""
import shutil
from pathlib import Path

import pytest

from skills2market import builder, eligibility, gaps, profile, rank
from skills2market.config import REPO_ROOT, Candidate, Settings
from skills2market.models import Listing
from tools import apply_fixes, kitcheck, pack

PEOPLE = Path(__file__).parent / "people"


def working_folder(tmp_path, who) -> Path:
    """profile.yaml and approved experience only: config.md is as shipped, and there are no bundles."""
    shutil.copytree(REPO_ROOT / "kit", tmp_path / "kit")
    shutil.copyfile(PEOPLE / f"{who}_profile.yaml", tmp_path / "profile.yaml")
    for p in PEOPLE.glob(f"{who}_experience_*.md"):
        shutil.copyfile(p, tmp_path / "kit/resume_builder/experience" / p.name.removeprefix(f"{who}_"))
    tax = PEOPLE / f"{who}_skills_taxonomy.md"
    if tax.exists():
        shutil.copyfile(tax, tmp_path / "kit/resume_builder/support/skills_taxonomy.md")
    return tmp_path


@pytest.fixture(params=["engineering", "business"])
def student(request, tmp_path, monkeypatch):
    root = working_folder(tmp_path, request.param)
    who = Candidate.load(root / "profile.yaml")
    monkeypatch.setattr(Candidate, "load", classmethod(lambda cls, path=None: who))
    settings = Settings({"term": "Summer 2027", "min_fit": 60, "strong_fit": 85, "kit_path": str(root / "kit")})
    return request.param, root, who, settings


def job(title, text="", **kw):
    return Listing(company="Acme", title=title, url="https://x", source="lever", description=text, **kw)


def posting(who):
    return (PEOPLE / f"{who}_posting.txt").read_text(encoding="utf-8")


# ---------- matching ----------

def test_each_student_matches_their_own_field(student):
    who, _, _, settings = student
    p = profile.build_rules(settings)
    other = {"engineering": "business", "business": "engineering"}[who]
    title = {"engineering": "Mechanical Engineering Intern", "business": "Marketing Intern"}
    own, not_own = (rank.rule_fit(job(title[w], posting(w)), p, settings) for w in (who, other))
    assert 60 <= own["fit"] and not own["standing_issue"] and not own["ineligible"], own
    assert not_own["fit"] < 60, not_own


def fit(title, text="", **prof):
    return rank.rule_fit(job(title, text), prof, Settings({"term": "Summer 2027"}))


def test_roles_without_skills_still_match_but_never_look_strong():
    roles = {"target_roles": ["Marketing Intern", "HR Intern"]}
    hit = fit("Marketing Intern - Summer 2027", "Write posts.", **roles)
    assert 60 <= hit["fit"] < 85 and "add your skills" in hit["reason"]
    assert fit("Human Resources Intern", **roles)["fit"] >= 60
    assert fit("Software Engineering Intern", **roles)["fit"] < 60
    assert fit("Nursing Intern", major="Nursing")["fit"] >= 60                # no roles picked yet: the major
    assert fit("Nursing Intern")["fit"] < 60


def test_the_first_skill_does_not_cost_the_match():
    assert fit("Marketing Intern", "Write posts.", target_roles=["Marketing Intern"], strengths=["Canva"])["fit"] >= 60


@pytest.mark.parametrize("role, title", [("Financial Analyst Intern", "Security Analyst Intern"),
                                         ("IT Intern", "Audit Intern"), ("IT Intern", "Digital Media Intern")])
def test_a_shared_filler_word_is_not_a_title_match(role, title):
    assert "title fits" not in fit(title, target_roles=[role])["reason"]


def test_postings_near_the_target_roles_are_scored_first():
    terms = rank.search_terms({"target_roles": ["Marketing Intern"]}, Settings({}))
    jobs = sorted([job("Welding Intern"), job("Marketing Intern")], key=lambda j: -rank.relevance(j, terms))
    assert jobs[0].title == "Marketing Intern"


@pytest.mark.parametrize("text, standing, issue", [
    ("Must be a rising junior or senior.", "Sophomore", True), ("Must be a rising junior or senior.", "Senior", False),
    ("Must be a rising junior or senior.", "", False), ("Sophomore, junior or senior standing.", "Sophomore", False),
    ("Third-year students only.", "Freshman", True)])
def test_standing_is_the_candidates_own(text, standing, issue):
    assert fit("Data Intern", text, class_standing_summer=standing)["standing_issue"] is issue


def test_standing_from_the_graduation_year():
    assert [eligibility.own_level("", y, "Summer 2027") for y in (2028, 2029, 2031, 2027, None)] == [4, 3, 1, None, None]
    assert not fit("Data Intern", "Currently pursuing a Master's.", class_standing_summer="Graduate")["ineligible"]


def test_r_is_not_r_and_d():
    assert "skills" not in fit("Intern", "Join our R&D group.", strengths=["R"])["reason"]
    assert "skills: R" in fit("Intern", "Use R or Python.", strengths=["R"])["reason"]


# ---------- gaps ----------

def test_gaps_cover_the_students_own_field(student):
    who, _, _, settings = student
    posts = [{"key": str(i), "company": f"c{i}", "title": "Intern", "text": posting(who)} for i in range(2)]
    report = gaps.analyze(settings, posts)
    missing, have = {g.name for g in report.gaps}, {g.name for g in report.have}
    assert {"engineering": {"GD&T"}, "business": {"Google Analytics", "Email marketing"}}[who] <= missing
    assert {"engineering": {"SolidWorks", "MATLAB"}, "business": {"Specific major"}}[who] <= have
    assert "Class standing" not in missing


def test_a_tool_the_vocabulary_lacks_counts_once_two_companies_ask(student):
    _, _, _, settings = student
    text = "Requirements\nExperience with Blackbaud and strong writing is required."
    posts = [{"key": str(i), "company": f"c{i}", "title": "Intern", "text": text} for i in range(2)]
    assert "Blackbaud" in {g.name for g in gaps.analyze(settings, posts).gaps}
    assert "Blackbaud" not in {g.name for g in gaps.analyze(settings, [dict(p, company="one") for p in posts]).gaps}


def test_work_authorization_reads_the_profile(tmp_path, monkeypatch):
    state = lambda text, **auth: (monkeypatch.setattr(Candidate, "load", classmethod(
        lambda cls, path=None: Candidate({"work_eligibility": auth}))),
        gaps._qualification_state(None, "Citizenship/work authorization", text))[1]
    assert state("Must be a U.S. citizen.", us_citizen=False, authorized_to_work_in_us=True)[0] == "confirmed_no"
    assert state("Must be a U.S. citizen.", authorized_to_work_in_us=True) is None
    assert state("Must have work authorization.", authorized_to_work_in_us=True)[0] == "have"


# ---------- packs and checks ----------

def test_a_builder_pack_needs_only_the_profile_and_experience(student):
    who, root, person, _ = student
    jd = root / "kit/JDs/Acme.txt"
    jd.write_text(posting(who), encoding="utf-8")
    text = "".join(p.read_text(encoding="utf-8") for p in pack.build(root, "builder", jd))
    assert person.name in text and "Not set up for this candidate: " in text and "role bundles" in text
    assert "[Your Full Name]" not in text and "Example: National Lab" not in text       # config.md as shipped
    assert "Resume bullet variant" in text and "student_resume_template.tex" in text


def test_a_pack_without_experience_says_so(tmp_path):
    shutil.copytree(REPO_ROOT / "kit", tmp_path / "kit")
    (tmp_path / "profile.yaml").write_text("personal: {name: Nobody}\n")
    with pytest.raises(pack.PackError, match="no experience files"):
        pack.build(tmp_path, "builder", tmp_path / "kit/JDs/example_jd.txt")


@pytest.fixture
def after_setup(tmp_path):
    """Exactly what the Set up page leaves: no bundles, reframing guide, significance files, voice guide or letters."""
    root = working_folder(tmp_path, "business")
    kit = root / "kit"
    shutil.copytree(REPO_ROOT / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    config = (kit / "config.md").read_text(encoding="utf-8")
    config = config.replace("[Your Full Name]", "Morgan Placeholder").replace("[your@email.com]", "morgan.placeholder@example.com")
    config = "\n".join(line for line in config.splitlines() if not line.startswith("| _"))
    config = config.replace("|-----------|-----------------|------|-------------|",
                            "|-----------|-----------------|------|-------------|\n"
                            "| Marketing Intern | any employer hiring for it | 1 | none |")
    (kit / "config.md").write_text(config, encoding="utf-8")
    (kit / "resume_builder/experience/education.md").write_text("# Education\n\n- School: Sample Valley College\n")
    (kit / "resume_builder/support/skills_taxonomy.md").write_text(
        "# Skills Taxonomy\n\n## Added in the app\n\n| Skill | Proficiency | Evidence | Resume Weight |\n|---|---|---|---|\n"
        "| Canva | proficient | experience_added_film_club.md (A2) | MED |\n")
    (kit / "knowledge_base/notes/skills2market_answers.md").write_text("# Answers the candidate gave in Skills2Market\n")
    shutil.copyfile(PEOPLE / "business_posting.txt", kit / "JDs/Pretend.txt")
    return root


def test_set_up_is_enough_to_pack_for_the_builder_and_the_critic(after_setup):
    kit, jd = after_setup / "kit", after_setup / "kit/JDs/Pretend.txt"
    read = lambda files: "".join(p.read_text(encoding="utf-8") for p in files)
    for bundles in (None, ["none"]):
        text = read(pack.build(after_setup, "builder", jd, bundles=bundles))
        for part in ("education.md", "| Canva |", "| Marketing Intern |", "student_letter_template.tex", "Not set up"):
            assert part in text
        assert "[CONFIG:" not in text                    # that template is for the kit's own commands
    folder = kit / "output/Pretend"
    folder.mkdir(parents=True)
    (folder / "session_p.md").write_text("JD: Pretend.txt\n")
    for doc in ("resume", "cover_letter"):
        (folder / f"e2e_p_{doc}.tex").write_text("\\begin{document}\n\\item Designed 18 film posters in Canva.\n\\end{document}\n")
    text = read(pack.build(after_setup, "critic", jd, folder / "session_p.md"))
    assert "Designed 18 film posters" in text and "critique_framework.md" in text and "significance files" in text
    assert text.count("(exit 0)") == 3                   # char_count and both kitchecks ran
    again = pack.build(after_setup, "critic", jd, folder / "session_p.md", package_only=True)
    assert [p.name for p in again] == ["critic_package_1.md"]


def test_the_education_form_alone_is_not_experience(after_setup):
    for p in (after_setup / "kit/resume_builder/experience").glob("experience_*.md"):
        p.unlink()
    with pytest.raises(pack.PackError, match="no experience files"):
        pack.build(after_setup, "builder", after_setup / "kit/JDs/Pretend.txt")
    b = builder._Build.__new__(builder._Build)
    b.kit, b.candidate = after_setup / "kit", Candidate({"personal": {"name": "Morgan Placeholder"}})
    with pytest.raises(builder.NeedsCandidate, match="experience"):
        b.ready()


def test_the_briefs_ship_and_name_real_files():
    names = {"builder": "kit-builder", "critic": "kit-critic", "editor": "kit-editor"}
    for role, agent in names.items():
        assert (REPO_ROOT / "briefs" / f"{role}_brief.md").exists()
        assert f"briefs/{role}_brief.md" in (REPO_ROOT / ".claude/agents" / f"{agent}.md").read_text(encoding="utf-8")


def test_nothing_is_spent_without_a_name_or_experience(tmp_path, monkeypatch):
    b = builder._Build.__new__(builder._Build)
    b.kit, b.candidate = tmp_path, Candidate({})
    with pytest.raises(builder.NeedsCandidate, match="name"):
        b.ready()
    b.candidate = Candidate({"personal": {"name": "Robin Sampleton"}})
    with pytest.raises(builder.NeedsCandidate, match="experience"):
        b.ready()


def test_keywords_come_from_any_field():
    rows = "\n".join(kitcheck.ats(posting("business"), {"resume": "Built pivot tables."}, REPO_ROOT / "kit"))
    assert "social media" in rows and "market research" in rows.lower() and "Pretend" not in rows
    assert kitcheck.count("Excel", "You will excel here.") == 0


def test_escaped_signs_count_once():
    from kit.resume_builder.helpers.char_count import strip_latex
    assert strip_latex(r"\item Raised \$500, 20\% more, for R\&D") == "Raised $500, 20% more, for R&D"


def test_a_bullets_first_word_is_not_a_new_name():
    assert apply_fixes.new_facts(r"\item Reworked the form in Canva.", "the form") == ["Canva"]
