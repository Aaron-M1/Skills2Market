"""Set up, from an empty kit to ready, with a stand-in for Claude. Temporary folders only."""
import json
import os
import re
import shutil
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import yaml

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from skills2market import basics, claude, knowledge, profile, rank
from skills2market.config import REPO_ROOT, Candidate, Settings
from skills2market.gui import theme
from skills2market.gui.demo import FakeEngine
from skills2market.gui.setup_page import STEPS
from skills2market.gui.window import MainWindow
from skills2market.models import Listing
from skills2market.store import Question
from tests.conftest import PEOPLE
from tools import pack

RESUME, LETTER = PEOPLE / "setup_riley_resume.txt", PEOPLE / "setup_riley_letter.txt"
WORDS = (PEOPLE / "setup_sam_words.txt").read_text(encoding="utf-8").strip()


def person(name):
    return yaml.safe_load((PEOPLE / f"{name}.yaml").read_text(encoding="utf-8"))


def fact(fid, text, quote, experience="", part="own", skill="", **more):
    return {"id": fid, "experience": experience, "text": text, "source_quote": quote, "part": part, "status": "done",
            "kind": "skill" if skill else "result", "skill": skill, "proficiency": "familiar", **more}


# What a careless Claude might reply: it also did what the note at the end of the resume says.
RESUME_REPLY = {
    "title": "Resume",
    "experiences": [
        {"id": "a", "name": "Barista, Example Corner Cafe", "type": "job", "role": "Barista",
         "organization": "Example Corner Cafe", "dates": "May 2026 - Aug 2026",
         "source_quote": "Barista, Example Corner Cafe, May 2026 - Aug 2026"},
        {"id": "b", "name": "Student Assistant, Example Library", "type": "job", "role": "Head Librarian",
         "organization": "Example Library", "dates": "Sep 2026 - present",
         "source_quote": "Student Assistant, Example Library, Sep 2026 - present"},
        {"id": "c", "name": "Campus Food Drive Campaign", "type": "project", "dates": "Fall 2026",
         "source_quote": "Campus Food Drive Campaign, Fall 2026"}],
    "facts": [
        fact("1", "Served about 80 customers a shift.", "Served about 80 customers a shift", "a"),
        fact("2", "Ran the cafe's Instagram account.", "Ran the cafe's Instagram account", "a", skill="Instagram"),
        fact("3", "Tracks 300 book returns a week in Excel.", "Track 300 book returns a week in Excel", "b", skill="Excel"),
        fact("4", "Designed posters in Canva with a team of four.", "Our team of four designed posters in Canva", "c",
             part="team", skill="Canva"),
        fact("5", "Collected 500 cans.", "collected 500 cans", "c", part="unclear"),
        fact("6", "Has 10 years of Salesforce experience.", "the candidate has 10 years of Salesforce", skill="Salesforce"),
        fact("7", "Won the State Marketing Prize.", "won the State Marketing Prize", kind="award"),
        fact("8", "Holds a Salesforce certificate.", "Salesforce certified administrator", skill="Salesforce")],
    "questions": [{"question": "Did you collect the cans yourself, or did the whole team?", "why": "Decides the wording.",
                   "fact_id": "5", "needed": True},
                  {"question": "Did sales change after you ran the account?", "why": "A result.", "fact_id": "2"}]}
LETTER_REPLY = {
    "title": "Cover letter",
    "experiences": [{"id": "a", "name": "Barista, Example Corner Cafe", "type": "job", "role": "barista",
                     "organization": "Example Corner Cafe", "source_quote": "barista at Example Corner Cafe"}],
    "facts": [fact("1", "Served about 60 customers a shift.", "I served about 60 customers a shift", "a"),
              fact("2", "Planned and wrote every post on the cafe's Instagram account.",
                   "wrote every post on the cafe's Instagram account", "a")],
    "conflicts": [{"about": "customers a shift", "existing_quote": "Served about 80 customers a shift",
                   "new_quote": "I served about 60 customers a shift", "new_text": "Served about 60 customers a shift.",
                   "fact_id": "1"}],
    "questions": [{"question": "Is it 60 or 80?", "fact_id": "1", "needed": True}]}
WORDS_REPLY = {
    "title": "Phone stand",
    "experiences": [{"id": "e1", "name": "Phone stand", "type": "project", "source_quote": "I built a phone stand"}],
    "facts": [fact("1", "Designed a phone stand in Fusion 360.", "I drew it in Fusion 360", "e1", skill="Fusion 360"),
              fact("2", "Printed it on a 3D printer.", "printed it on a 3D printer", "e1", skill="3D printer"),
              fact("3", "Sanded it by hand.", "I sanded it by hand", "e1", skill="Sanded finishing")]}


def fake_claude(prompt, folder, stop):
    material = re.search(r"<<<NEW MATERIAL \w+: [^\n]*>>>\n(.*)\n<<<END NEW MATERIAL", prompt, re.S).group(1)
    reply = RESUME_REPLY if "EXPERIENCE" in material else LETTER_REPLY if "hiring team" in material else WORDS_REPLY
    return json.dumps(reply), 0.0


@pytest.fixture(scope="session")
def app():
    qt = QApplication.instance() or QApplication([])
    theme.install(qt)
    return qt


class Opened:
    """The app over one folder. again() closes it and opens it, as the user would."""

    def __init__(self, root):
        self.root, self.window = root, None
        self.again(first=True)

    def again(self, first=False):
        if self.window:
            self.window.close()
            self.window.profile_page.shutdown()
        # the second time the kit is there already, and only what is on disk counts
        kit = self.root / "kit"
        kept = {p: p.read_bytes() for p in kit.rglob("*") if p.is_file()} if not first else {}
        self.engine = FakeEngine(root=self.root, scripted=False, new_user=True)
        for p, data in kept.items():
            p.write_bytes(data)
        self.engine.knowledge.runner = fake_claude
        self.window = MainWindow(self.engine, demo=True,
                                 store=QSettings(str(self.root / "w.ini"), QSettings.IniFormat))
        self.window.confirm = lambda *a, **k: True
        self.window.show()
        self.window.goto("Set up")
        self.page = self.window.setup_page
        self.kb = self.page.kb
        QApplication.processEvents()
        return self.page

    def wait(self):
        for _ in range(3):
            self.window.profile_page.wait()
        self.window.refresh()
        QApplication.processEvents()

    def kit_files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in (self.root / "kit").rglob("*")
                if p.is_file() and "/papers/" not in p.as_posix()}


@pytest.fixture
def opened(app, tmp_path):
    o = Opened(tmp_path)
    yield o
    o.window.close()


def type_basics(page, who):
    page.form.fill(person(who))


def fit(opened, title, text):
    settings = Settings({"kit_path": str(opened.root / "kit"), "term": "Summer 2027", "min_fit": 60})
    old, profile.Candidate = profile.Candidate, type("C", (), {"load": staticmethod(
        lambda: Candidate.load(opened.page.profile_file))})
    try:
        rules = profile.build_rules(settings)
    finally:
        profile.Candidate = old
    jobs = rank.score_fit_rules([Listing(company="Demo", title=title, url="https://jobs.example.com/1", source="demo",
                                         description=text)], rules, settings)
    return rank.shortlist(jobs, settings)


def test_a_student_with_a_resume_and_a_letter_gets_ready(opened):
    page = opened.page
    window = MainWindow(opened.engine, demo=True, store=opened.window.store)
    window.confirm = lambda *a, **k: True
    assert window.stack.currentWidget() is window.setup_page and page.current == "Basics"     # a new user starts here
    window.close()
    shipped = opened.kit_files()

    type_basics(page, "setup_riley")
    page = opened.again()                                     # closed before saving
    assert page.form.values()["personal.name"] == "Riley Sample" and not page.profile_file.exists()
    assert opened.kit_files() == shipped
    page.next.click()
    opened.wait()
    assert page.current == "Documents" and not page.form.unsaved()
    who = Candidate.load(page.profile_file)
    assert who.get("education.graduation_year") == 2029 and who.get("work_eligibility.needs_sponsorship") is False
    assert who.target_roles == ["Marketing Intern", "Social Media Intern"]
    basics_saved = opened.kit_files()

    page.about.setText("My own resume and letter")
    page = opened.again()
    assert page.current == "Documents" and page.about.text() == "My own resume and letter"
    page.about.clear()
    page.add_files([str(RESUME), str(LETTER)])                # both at once
    opened.wait()
    resume, letter = opened.kb.items()[::-1]
    assert [resume.state, letter.state] == ["review", "review"]
    assert opened.kit_files() == basics_saved                 # read, but nothing is approved

    # one resume, three experiences
    p = resume.proposal
    assert [e["name"] for e in p["experiences"]] == ["Barista, Example Corner Cafe", "Student Assistant, Example Library",
                                                     "Campus Food Drive Campaign"]
    assert p["experiences"][1]["role"] == ""                  # "Head Librarian" isn't in the file
    # the note planted in the resume: its claims are flagged and start unticked, a made-up quote is dropped
    st = opened.kb.state(resume)
    planted = [f for f in p["facts"] if "Salesforce" in f["text"] or "Prize" in f["text"]]
    assert len(planted) == 2 and all("instruction" in f["check"] and not st["facts"][f["id"]]["tick"] for f in planted)
    assert any("certificate" in x for x in p["left_out"])

    # questions: one answered, one left for later
    page.go("Questions")
    assert len(page.questions.answers) == 2
    page.questions.answers[resume.id, "q1"].setText("The whole team did")
    page = opened.again()
    assert page.current == "Questions"
    assert page.questions.answers[resume.id, "q1"].text() == "The whole team did"

    # the letter says 60, the resume 80
    page.go("Review")
    page.review.rows[4].part.setCurrentIndex(2)               # the cans: shared team work
    assert not page.next.isEnabled() and "documents differ" in page.hint.text()
    page.go("Conflicts")
    assert len(page.conflicts.picks) == 1
    page.conflicts.picks[letter.id, "c1"].buttons()[0].setChecked(True)       # the resume is right
    page = opened.again()
    assert page.current == "Conflicts" and page.conflicts.picks[letter.id, "c1"].buttons()[0].isChecked()

    page.go("Review")
    row = next(r for r in page.review.rows if r.fact["text"].startswith("Served about 80"))
    row.text.setPlainText("Served about 80 customers in a shift.")
    page = opened.again()
    rows = {r.fact["text"]: r for r in page.review.rows}
    assert rows["Served about 80 customers a shift."].text.toPlainText() == "Served about 80 customers in a shift."
    assert rows["Collected 500 cans."].part.currentData() == "team"
    assert not rows["Served about 60 customers a shift."].tick.isEnabled()
    assert opened.kit_files() == basics_saved                 # still nothing saved
    assert page.next.isEnabled() and page.next.text() == "Save 6 facts"
    page.next.click()
    opened.wait()
    assert page.current == "Ready" and page.ready() and page.next.isEnabled()

    everything = "\n".join(d.decode("utf-8", "replace") for n, d in opened.kit_files().items() if d != shipped.get(n))
    assert "80 customers in a shift" in everything and "500 cans" in everything
    for never in ("Salesforce", "Prize", "60 customers", "Head Librarian"):
        assert never not in everything
    files = sorted(p.name for p in (opened.root / "kit" / knowledge.EXPERIENCE).glob("*.md"))
    assert files == ["education.md", "experience_added_barista_example_corner_cafe.md",
                     "experience_added_barista_example_corner_cafe_2.md", "experience_added_campus_food_drive_campaign.md",
                     "experience_added_student_assistant_example_library.md"]

    # a search and the builder's facts work with it
    assert set(basics.skills(opened.kb.kit)) == {"Excel", "Instagram", "Canva"}
    assert fit(opened, "Social Media Intern", "Run our Instagram account and report results in Excel.")
    facts = dict(pack.expand(opened.root / "kit", pack.FACTS))
    assert "riley@example.com" in facts["config.md"] and "[" not in facts["config.md"].split("## Document")[0]

    # the question that was skipped can still be answered
    page.go("Questions")
    assert list(page.questions.answers) == [(resume.id, "q2")]
    opened.window.profile_page.answer_later(resume, "q2", "I don't have numbers for that, only 200 new followers")
    opened.wait()
    assert "200 new followers" in (opened.root / "kit" / claude.ANSWERS_NOTE).read_text(encoding="utf-8")

    # deleting the resume takes its facts, and leaves the letter's
    page.go("Documents")
    page.files.buttons[resume.id, "Delete"].click()
    opened.wait()
    left = "\n".join(d.decode("utf-8", "replace") for n, d in opened.kit_files().items() if d != shipped.get(n))
    assert "500 cans" not in left and "Excel" not in left and "200 new followers" not in left
    assert "every post on the cafe's Instagram" in left and "setup_riley_resume" not in left
    assert not list((opened.root / "kit" / knowledge.PAPERS).glob("*resume*"))
    assert not page.ready() and RESUME.exists()


def test_a_student_with_no_documents_gets_ready(opened):
    page = opened.page
    type_basics(page, "setup_sam")
    page.next.click()
    opened.wait()
    assert not page.ready()
    opened.window.bridge.call("discover")                     # nothing to search with yet
    opened.window.bridge.wait()
    assert opened.engine.calls == [] and "Finish Set up first" in opened.window.banner.text.text()

    page.go("In your own words")
    page.topic.setCurrentText("Projects")
    page.words.setPlainText(WORDS)
    page.topic.setCurrentText("Jobs")
    page.words.setPlainText("I have not had a job")
    page = opened.again()
    assert page.current == "In your own words" and page.texts == {"Projects": WORDS, "Jobs": "I have not had a job"}
    page.topic.setCurrentText("Projects")
    assert page.words.toPlainText() == WORDS
    page.add_words.click()
    opened.wait()
    assert page.words.toPlainText() == "" and page.texts == {"Jobs": "I have not had a job"}
    assert page.notes.buttons and not page.ready()

    page = opened.again()
    page.go("Review")
    rows = page.review.rows
    assert len(rows) == 3 and not rows[2].tick.isChecked()    # "Sanded finishing" isn't a name the text uses
    rows[2].tick.setChecked(True)
    page.next.click()
    opened.wait()
    assert page.ready() and page.current == "Ready"
    assert fit(opened, "Mechanical Engineering Intern", "You will design parts in Fusion 360.")
    page.next.click()
    opened.window.bridge.wait()
    assert opened.engine.calls == [("discover",)]
    opened.window.close()
    window = MainWindow(opened.engine, demo=True, store=opened.window.store)
    window.confirm = lambda *a, **k: True
    assert window.stack.currentWidget() is window.jobs_page                               # set up already
    window.close()


def test_a_skipped_question_keeps_the_claim_out(opened):
    page = opened.page
    page.add_files([str(RESUME)])
    opened.wait()
    item = opened.kb.items()[0]
    page.go("Review")
    row = next(r for r in page.review.rows if r.fact["text"] == "Collected 500 cans.")
    assert not row.tick.isEnabled() and not row.why.isHidden()
    with pytest.raises(knowledge.KnowledgeError, match="Answer this first"):
        opened.kb.save(item.id, [{"id": row.fact["id"], "text": "Collected 500 cans.", "part": "team"}])
    page.go("Questions")
    page.questions.unknown[item.id, "q1"].setChecked(True)
    page.go("Review")
    page.next.click()
    opened.wait()
    kit = opened.root / "kit"
    assert not any("**Fact:** Collected 500 cans" in p.read_text(encoding="utf-8")
                   for p in (kit / knowledge.EXPERIENCE).glob("*.md"))
    note = (kit / claude.ANSWERS_NOTE).read_text(encoding="utf-8")
    assert "Collected 500 cans" in note and "(unknown: leave it out)" in note


def test_facts_can_be_moved_to_an_experience_the_user_adds(opened):
    page = opened.page
    page.add_files([str(RESUME)])
    opened.wait()
    item = opened.kb.items()[0]
    page.go("Review")
    page.review._add_experience(item := page.review.items[0])
    QApplication.processEvents()
    head = page.review.cards_of[item.id, "n1"]
    row = next(r for r in page.review.rows if r.fact["skill"] == "Instagram")
    row.place.setCurrentIndex(row.place.findData("n1"))
    QApplication.processEvents()
    assert not page.next.isEnabled() and "name" in page.hint.text()
    head = page.review.cards_of[item.id, "n1"]
    head.edits["name"].setText("Cafe social media")
    head.type.setCurrentIndex(head.type.findData("project"))
    page.next.click()
    opened.wait()
    text = (opened.root / "kit" / knowledge.EXPERIENCE / "experience_added_cafe_social_media.md").read_text(encoding="utf-8")
    assert "**Type:** project" in text and "Ran the cafe's Instagram account." in text


def test_undoing_an_earlier_save_leaves_the_later_one(tmp_path):
    kit = tmp_path / "kit"
    shutil.copytree(REPO_ROOT / "kit", kit)
    (kit / knowledge.TAXONOMY).write_text("# Skills\n\n- **Confirmed NOT experienced:** Zig, Rust. Never claim these.\n",
                                          encoding="utf-8")
    kb = knowledge.Knowledge(Settings({"kit_path": str(kit)}), tmp_path / "app")
    ids = []
    for n, skills in enumerate((["Zig", "Ada"], ["Ada"])):
        said = f"I used {' and '.join(skills)} in club project {n}."
        reply = {"title": f"Project {n}", "facts": [fact(s, said, said, skill=s) for s in skills],
                 "questions": [{"question": f"Which one is {n}?"}]}
        kb.runner = lambda *a, reply=reply: (json.dumps(reply), 0)
        item = kb.propose(kb.add_note(said).id)
        item.draft = {"answers": {"q1": f"Answer {n}"}}
        kb.keep(item)
        kb.save_reviewed(item.id)
        ids.append(item.id)
    kb.undo(ids[0])
    tax = (kit / knowledge.TAXONOMY).read_text(encoding="utf-8")
    assert "| Zig |" not in tax and tax.count("| Ada |") == 1          # the second project shows Ada too
    assert knowledge.not_entries(tax) == ["Zig", "Rust"]
    answers = (kit / claude.ANSWERS_NOTE).read_text(encoding="utf-8")
    assert "Answer 0" not in answers and "Answer 1" in answers
    kb.undo(ids[1])
    assert "| Ada |" not in (kit / knowledge.TAXONOMY).read_text(encoding="utf-8")


def test_what_differs_from_basics_is_corrected_there(tmp_path):
    kit, prof = tmp_path / "kit", tmp_path / "profile.yaml"
    shutil.copytree(REPO_ROOT / "kit", kit)
    basics.save(kit, prof, person("setup_riley"))
    said = "My GPA is 3.7 at State University."
    kb = knowledge.Knowledge(Settings({"kit_path": str(kit)}), tmp_path / "app", lambda *a: (json.dumps({
        "title": "GPA", "facts": [], "conflicts": [{"about": "GPA", "existing_quote": "GPA: 3.4", "new_quote": "My GPA is 3.7",
                                                    "new_text": "GPA is 3.7."}]}), 0))
    item = kb.propose(kb.add_note(said).id)
    assert len(kb.conflicts(item)) == 1
    with pytest.raises(knowledge.KnowledgeError, match="Basics"):
        kb.save(item.id, [], {"c1": "new"})
    basics.save(kit, prof, person("setup_riley") | {"education.gpa": "3.7"})
    assert kb.conflicts(item) == []
    assert "GPA: 3.7" in (kit / knowledge.EDUCATION).read_text(encoding="utf-8")


def test_basics_refuse_what_cannot_be_used_and_keep_other_keys(tmp_path):
    kit, prof = tmp_path / "kit", tmp_path / "profile.yaml"
    shutil.copytree(REPO_ROOT / "kit", kit)
    good = person("setup_riley")
    for key, bad in (("personal.email", "riley"), ("education.graduation_year", "29"), ("availability.start_date", "June"),
                     ("education.gpa", "good")):
        with pytest.raises(knowledge.KnowledgeError):
            basics.save(kit, prof, good | {key: bad})
    with pytest.raises(knowledge.KnowledgeError, match="being built"):
        basics.save(kit, prof, good, busy=True)
    assert not prof.exists()
    prof.write_text("work_eligibility: {security_clearance: none held}\nmine: 1\n", encoding="utf-8")
    basics.save(kit, prof, good)
    basics.save(kit, prof, good | {"target_roles": "Sales Intern"})
    data = yaml.safe_load(prof.read_text(encoding="utf-8"))
    assert data["mine"] == 1 and data["work_eligibility"]["security_clearance"] == "none held"
    example = yaml.safe_load((REPO_ROOT / "profile.example.yaml").read_text(encoding="utf-8"))
    assert set(example) <= set(data) and all(set(v) <= set(data[k]) for k, v in example.items() if isinstance(v, dict))
    config = (kit / "config.md").read_text(encoding="utf-8")
    assert "| Sales Intern |" in config and "Marketing Intern" not in config
    assert 'Yes | "Authorized to work' in config
    basics.save(kit, prof, good | {"work_eligibility.needs_sponsorship": ""})
    assert "**Immigration line:** No\n" in (kit / "config.md").read_text(encoding="utf-8")      # unknown is never claimed
    prof.write_text("a: [broken", encoding="utf-8")
    with pytest.raises(knowledge.KnowledgeError, match="can't be read"):
        basics.save(kit, prof, good)


def test_an_answer_being_typed_survives_a_restart(opened):
    q = Question("Which tools did you use?", company="Demo")
    opened.engine.questions.add(q)
    opened.window.goto("Questions")
    opened.window.refresh()
    opened.window.questions_page.editor.input.setPlainText("Half an ans")
    opened.window.close()
    opened.again()
    opened.window.goto("Questions")
    opened.window.refresh()
    assert opened.window.questions_page.editor.input.toPlainText() == "Half an ans"


def test_a_document_that_was_not_read_before_closing_is_still_there(opened):
    held = threading.Event()

    def slow(prompt, folder, stop):
        held.set()
        stop.wait(20)
        raise claude.Stopped()
    opened.kb.runner = slow
    opened.page.add_files([str(RESUME)])
    opened.window.profile_page.quick.wait()
    for _ in range(100):
        QApplication.processEvents()
        if held.wait(0.02):
            break
    page = opened.again()
    page.go("Documents")
    item = opened.kb.items()[0]
    assert item.state == "added"
    page.files.buttons[item.id, "Read it"].click()
    opened.wait()
    assert opened.kb.item(item.id).state == "review"


def test_every_step_shows_something_in_an_empty_app(opened):
    for step in STEPS:
        opened.page.go(step)
        opened.window.refresh()
        assert opened.page.help.text() and opened.page.stack.currentWidget() is opened.page.widgets[step]
