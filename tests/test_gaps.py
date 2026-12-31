from types import SimpleNamespace

from skills2market.gaps import analyze, collect


class Settings:
    def __init__(self, kit):
        self.kit_path = kit


def kb(tmp_path):
    kit = tmp_path / "kit"
    (kit / "JDs").mkdir(parents=True)
    (kit / "resume_builder/support").mkdir(parents=True)
    (kit / "knowledge_base/notes").mkdir(parents=True)
    (kit / "resume_builder/support/skills_taxonomy.md").write_text(
        "**Confirmed NOT experienced:** Rust, Ada. Never claim.\n"
        "| C++ | proficient | proof | high |\n| Git | familiar | proof | med |", encoding="utf-8")
    (kit / "knowledge_base/notes/skills2market_answers.md").write_text("", encoding="utf-8")
    return kit


def jd(path, company, title, body):
    path.write_text(f"Company: {company}\nTitle: {title}\nPosting URL: https://example.test\n{'-' * 60}\n{body}", encoding="utf-8")


def test_collect_uses_saved_jd_and_deduplicates_live_copy(tmp_path):
    kit = kb(tmp_path)
    body = "Requirements\nMust have experience with Docker and firmware. " + "Details. " * 100
    jd(kit / "JDs/one.txt", "A", "Embedded Intern", body)
    rec = SimpleNamespace(key="same", listing={"company": "A", "title": "Embedded Intern", "description": body})
    result = collect(Settings(kit), [rec])
    assert len(result) == 1
    assert result[0]["company"] == "A"


def test_ambiguous_words_do_not_become_gaps(tmp_path):
    kit = kb(tmp_path)
    settings = Settings(kit)
    texts = [
        "Spring 2027 is a great time to go to market. The rest of the team can help. R&D and C-suite leaders are here.",
        "Spring 2027 is a great time to go to market. The rest of the team can help. R&D and C-suite leaders are here.",
    ]
    report = analyze(settings, [{"key": str(i), "company": "x", "title": "Intern", "text": t} for i, t in enumerate(texts)])
    names = {g.name for g in report.gaps}
    assert not ({"C", "Go", "Rust", "CAN bus", "REST APIs", "Ada", "Web frameworks", "Git", "DMA"} & names)


def test_short_names_stay_case_sensitive_in_requirement_prose(tmp_path):
    kit = kb(tmp_path)
    body = "Requirements: Must go to market, can review the rest of the files, and report to C-suite leaders. "
    report = analyze(Settings(kit), [{"key": str(i), "company": "x", "title": "Intern", "text": body}
                                     for i in range(2)])
    assert not ({"C", "Go", "CAN bus", "REST APIs"} & {g.name for g in report.gaps})


def test_real_requirement_context_counts_preference_and_excludes_have(tmp_path):
    kit = kb(tmp_path)
    # Two independent postings pass the frequency threshold. C++ is supported.
    posts = [{"key": str(i), "company": "x", "title": "Firmware Intern", "text":
              "Qualifications\nExperience with C++ and Docker required. Experience with Rust is a plus."}
             for i in range(2)]
    report = analyze(Settings(kit), posts)
    by_name = {g.name: g for g in report.gaps}
    assert "C++" not in by_name
    assert by_name["Docker"].postings == 2
    assert by_name["Rust"].status == "confirmed_no"
    assert by_name["Rust"].preferred == 2
    assert by_name["Rust"].examples[0].sentence.startswith("Experience with Rust")


def test_experience_and_taxonomy_support_appear_in_have(tmp_path):
    kit = kb(tmp_path)
    (kit / "resume_builder/support/skills_taxonomy.md").write_text(
        "| Python | proficient | project | high |\n| GitHub Actions (CI) | familiar | P3 | med |\n"
        "| KiCad (schematic capture) | familiar | P9 | med |\n| C++ | proficient | projects | high |", encoding="utf-8")
    exp = kit / "resume_builder/experience"
    exp.mkdir()
    (exp / "job.md").write_text("Two summer internships; team project work; embedded firmware integrated with sensors and hardware; wrote a device driver.", encoding="utf-8")
    posts = [{"key": str(i), "company": "One Company", "title": "Embedded Intern", "text":
              "Requirements\nExperience with Python, CI/CD, KiCad schematic tools, device drivers, prior internship, team projects, and hardware/software integration."}
             for i in range(2)]
    report = analyze(Settings(kit), posts)
    have = {g.name: g for g in report.have}
    for name in ("Python", "CI/CD", "Schematic tools", "Previous internship", "Team projects"):
        assert name in have
        assert have[name].postings == 2
        assert len(have[name].examples) == 1
    assert "CI/CD" in have


def test_class_standing_only_matches_applicant_eligibility_and_major_is_cautious(tmp_path):
    kit = kb(tmp_path)
    posts = [
        {"key": "a", "company": "A", "title": "Intern", "text": "Responsibilities\nWork alongside senior engineers."},
        {"key": "b", "company": "B", "title": "Intern", "text": "Requirements\nRising senior in Computer Science or Electrical Engineering."},
        {"key": "c", "company": "C", "title": "Intern", "text": "Requirements\nBachelor's in Computer Engineering or a related field."},
    ]
    report = analyze(Settings(kit), posts)
    by_name = {g.name: g for g in report.gaps}
    assert by_name["Class standing"].postings == 1
    assert by_name["Class standing"].status == "not_on_record"
    assert by_name["Specific major"].postings == 1
    assert by_name["Specific major"].examples[0].company == "B"


def test_negative_kb_prose_is_not_on_record_and_alternative_lists_suppress_gaps(tmp_path):
    kit = kb(tmp_path)
    (kit / "knowledge_base/notes/skills2market_answers.md").write_text("Not on record: oscilloscope, databases. Data structures and algorithms coursework covered some.", encoding="utf-8")
    posts = [
        {"key": "a", "company": "A", "title": "Software Intern", "text": "Qualifications\nProficiency in a variety of C++, Go, Rust, Java, and Python."},
        {"key": "b", "company": "B", "title": "Hardware Intern", "text": "Preferred qualifications\nOscilloscope experience is a plus; experience with data structures is preferred."},
        {"key": "c", "company": "C", "title": "Hardware Intern", "text": "Preferred qualifications\nOscilloscope experience is a plus; experience with data structures is preferred."},
    ]
    report = analyze(Settings(kit), posts)
    by_name = {g.name: g for g in report.gaps}
    assert "Rust" not in by_name and "Java" not in by_name and "Go" not in by_name
    assert by_name["Oscilloscope"].status == "not_on_record"
    assert "Not on record" in by_name["Oscilloscope"].note
    assert by_name["Data structures and algorithms"].status == "mentioned"


def test_bullet_formats_and_domain_copy_are_filtered(tmp_path):
    kit = kb(tmp_path)
    posts = [
        {"key": "a", "company": "A", "title": "ML Intern", "text":
         "Selected interns work in the following domains: machine learning, computer vision, and modeling.\n"},
        {"key": "b", "company": "B", "title": "ML Intern", "text":
         "Responsibilities\n- Develop embedded software using Docker.\n· Help build CI/CD pipelines.\n• Coursework in machine learning preferred."},
        {"key": "c", "company": "C", "title": "ML Intern", "text":
         "Responsibilities\n- Develop embedded software using Docker.\n· Help build CI/CD pipelines.\n• Coursework in machine learning preferred."},
    ]
    report = analyze(Settings(kit), posts)
    names = {g.name for g in report.gaps}
    assert "Machine learning" in names
    assert next(g for g in report.gaps if g.name == "Machine learning").postings == 2
    assert "Docker" in names and "CI/CD" in names
    for term in ("Docker", "CI/CD"):
        gap = next(g for g in report.gaps if g.name == term)
        assert gap.postings == 2 and gap.required == gap.preferred == 0


def test_approved_facts_close_a_gap(tmp_path):
    kit = kb(tmp_path)
    (kit / "resume_builder/experience").mkdir(exist_ok=True)
    f = kit / "resume_builder/experience/experience_added_x.md"
    posts = [{"key": str(i), "company": f"c{i}", "title": "Intern", "text": "Requirements: Must have experience with Docker and Jenkins."} for i in range(2)]
    f.write_text("**Fact:** Ran the club website in Docker.\n**Fact:** Has not used Jenkins.\n", encoding="utf-8")
    assert {g.name for g in analyze(Settings(kit), posts).gaps} == {"Jenkins"}
    f.unlink()                                                             # what Undo does
    assert {g.name for g in analyze(Settings(kit), posts).gaps} == {"Docker", "Jenkins"}
