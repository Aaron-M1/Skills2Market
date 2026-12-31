"""The desktop window, offscreen, over the demo engine (made-up jobs, temporary files)."""
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from skills2market import platforms
from skills2market.config import BUGS_URL, FEEDBACK_URL
from skills2market.gui import theme
from skills2market.gui.common import plain_tex, stage_line, word_diff
from skills2market.gui.demo import FakeEngine
from skills2market.gui.jobs import ACTIONS, COMPANY, PLATFORM, TICK
from skills2market.gui.live import JobFeed
from skills2market.gui.questions import group_questions
from skills2market.gui.window import MainWindow
from skills2market.store import STAGES, Event, Question


@pytest.fixture(scope="session")
def app():
    qt = QApplication.instance() or QApplication([])
    theme.install(qt)
    return qt


@pytest.fixture
def engine(app, tmp_path):
    e = FakeEngine(root=tmp_path)
    yield e
    e.shutdown()


@pytest.fixture
def window(engine, tmp_path):
    w = MainWindow(engine, demo=True, store=QSettings(str(tmp_path / "w.ini"), QSettings.IniFormat))
    w.asked = []
    w.answer_yes = True
    w.confirm = lambda title, text, yes, no="Cancel": w.asked.append((title, text)) or w.answer_yes
    w.opened = []
    w.open_url = w.opened.append
    w.resize(1280, 800)
    w.show()
    yield w
    w.answer_yes = True
    w.close()


def settle(window):
    """Let queued engine calls and events reach the window."""
    window.bridge.wait()
    for _ in range(3):
        QApplication.processEvents()
    window.bridge.flush()
    window.refresh()
    QApplication.processEvents()


def keys_in(window, stage):
    return [r.key for r in window.data.jobs if r.stage == stage]


def test_word_diff_marks_without_relying_on_colour(app):
    before, after = word_diff("Built a robot with a team.", "Tuned a robot with a team of 4.")
    assert "line-through" in before and "Built" in before
    assert "underline" in after and "Tuned" in after
    assert plain_tex(r"\textbf{C++} at 40\% of $\sim$5 kHz --- done") == "C++ at 40% of ~5 kHz — done"
    assert stage_line("needs_you", "Needs you: x.") == "Needs you: x."
    assert word_diff("", "a <b>")[1].count("&lt;b&gt;") == 1


def test_every_stage_has_plain_words_and_feed_ignores_replays():
    from skills2market.gui.common import STAGE_TEXT
    assert set(STAGE_TEXT) == set(STAGES)
    feed = JobFeed("k")
    events = [Event("step", "k", {"text": "Writing"}),
              Event("tweak", "k", {"id": "t1", "doc": "resume", "state": "proposed", "old": "a", "new": "b"}),
              Event("tweak", "k", {"id": "t1", "doc": "resume", "state": "applied", "old": "", "new": "b"}),
              Event("score", "k", {"score": 70, "pass_no": 1})]
    for ev in events + events:
        feed.add(ev)
    assert len(feed.steps) == 1 and len(feed.tweaks) == 1
    assert feed.tweaks["t1"]["state"] == "applied" and feed.tweaks["t1"]["old"] == "a"
    assert feed.trajectory() == "70.0"


def test_identical_questions_are_one(app):
    qs = [Question("Do you know Spark?", company="A", job_key="1"),
          Question("do you know Spark", company="B", job_key="2"),
          Question("Which semester?", company="Acme", job_key="3")]
    groups = group_questions(qs)
    assert sorted(groups[0].companies) == ["A", "B"] and len(groups[0].qids) == 2 and len(groups) == 2


def test_window_shows_jobs_and_counts(window, engine):
    applied = {r.key for r in engine.jobs.all() if r.stage in ("handed_off",)}
    assert applied and set(window.applied_page.model.index_of) == applied
    assert set(window.jobs_page.model.index_of) == {r.key for r in engine.jobs.all()} - applied
    assert window.nav.item(0).text().startswith("Jobs")
    assert window.nav.item(1).text() == f"Applied   {len(applied)}"
    assert window.count_label.text() == "1 of 10"


def test_actions_go_to_the_eligible_jobs(window, engine):
    page = window.jobs_page
    page.filter.setCurrentIndex(2)                                 # Documents ready
    ready = page.shown_keys()
    assert ready and all(window.data.by_key[k].stage == "ready" for k in ready)
    page._tick_all()
    assert page.buttons["mark_applied"].text() == f"I already applied ({len(ready)})"
    assert not page.buttons["create"].isEnabled()
    window.answer_yes = False
    page.run("mark_applied")                                       # the answer is no: nothing happens
    settle(window)
    assert not engine.calls
    window.answer_yes = True
    page.run("mark_applied")
    settle(window)
    assert sorted(c[1] for c in engine.calls) == sorted(ready)
    assert all(engine.jobs.get(k).stage == "handed_off" for k in ready)
    assert not page.model.ticked


def test_ready_job_opens_its_document_question(window, engine):
    key = keys_in(window, "ready")[0]
    engine.questions.add(Question("Which project should we highlight?", company="Demo",
                                  title="Intern", job_key=key))
    window.refresh()
    page = window.jobs_page
    page.select(key)
    assert page.answer_questions.isVisible() and page.answer_questions.isEnabled()
    page.answer_questions.click()
    assert window.nav.currentItem().text().startswith("Questions")
    assert window.questions_page.editor.group.question == "Which project should we highlight?"


def test_a_role_moves_to_applied_and_back(window, engine):
    jobs, applied = window.jobs_page, window.applied_page
    key = keys_in(window, "ready")[0]
    jobs.select(key)
    jobs.run("mark_applied")
    settle(window)
    assert key not in jobs.model.index_of and key in applied.model.index_of
    jobs.run("mark_applied")                                       # a second click doesn't mark the next row
    settle(window)
    assert len(engine.calls) == 1
    window.goto("Applied", key)
    assert applied.current_key() == key and set(applied.buttons) == {"requeue_found"}
    applied.run("requeue_found")
    settle(window)
    assert key in jobs.model.index_of and key not in applied.model.index_of


def test_ticking_a_row_and_searching(window, engine):
    page = window.jobs_page
    page.search.setText("kestrel")
    assert [engine.jobs.get(k).listing["company"] for k in page.shown_keys()] == ["Kestrel Commerce"]
    index = page.proxy.index(0, TICK)
    page.proxy.setData(index, Qt.Checked.value, Qt.CheckStateRole)
    page.search.setText("meridian")
    page.table.selectRow(0)
    assert page.target_keys() == []                                # the ticked job is hidden
    page.model.tick(set(page.model.ticked), False)
    assert len(page.target_keys()) == 1
    page.run("create")
    settle(window)
    assert engine.calls[-1][0] == "create"
    assert page.proxy.index(0, COMPANY).data() == "Meridian Library"
    assert set(ACTIONS) <= {name for name in dir(engine)}


def test_platforms_show_a_badge_and_filter_by_checklist(window, engine):
    page = window.jobs_page
    everything = page.shown_keys()
    index = page.proxy.index(0, PLATFORM)
    assert index.data() and not index.data(Qt.DecorationRole).isNull()
    page._fill_platforms()
    boxes = {a.data(): a.defaultWidget() for a in page.platform_menu.actions() if a.data()}
    used = {k: platforms.of(engine.jobs.get(k).listing) for k in everything}
    assert set(boxes) == set(used.values()) and len(boxes) > 2
    boxes["workday"].click()
    assert page.shown_keys() and {used[k] for k in page.shown_keys()} == {"workday"}
    boxes["lever"].click()                                       # a second tick adds to the first
    assert {used[k] for k in page.shown_keys()} == {"workday", "lever"}
    assert page.platform_button.text() == "Platforms: 2"
    page._reset_filter()
    assert set(page.shown_keys()) == set(everything) and page.platform_button.text() == "Platform: all"
    page.table.selectRow(0)
    settle(window)
    assert "Application platform" in page.detail.toPlainText()


def test_live_shows_changes(window, engine):
    engine.advance(17)
    settle(window)
    window.goto("Live")
    live = window.live_page
    assert live.cards.count() >= 3 and live.tweaks.cards
    feed = live.feed(live.selected)
    assert feed.tweaks and feed.scores
    live.fill_history()
    assert live.history.count() > 3


def test_questions_are_answered_and_the_next_one_shows(window, engine):
    window.goto("Questions")
    page = window.questions_page
    first = page.editor.group
    assert not page.editor.save.isEnabled()
    total = page.count(window.data)
    page.editor.input.setPlainText("Yes")
    page.save()
    assert page.editor.group.id != first.id
    settle(window)
    assert engine.calls[-1][0] == "answer" and page.count(window.data) == total - 1
    page.filter.setText("shuttle database")
    group = page.editor.group
    assert len(group.qids) == 3
    page.leave_out()
    settle(window)
    answers = [c for c in engine.calls if c[0] == "answer" and c[1] in group.qids]
    assert len(answers) == 3 and all(c[2] == "" for c in answers)


def test_a_draft_survives_refreshes_and_a_failed_save_comes_back(window, engine):
    window.goto("Questions")
    page = window.questions_page
    page.filter.setText("San Diego")
    page.editor.input.setPlainText("My own words")
    engine.questions.add(Question("Another one?", company="Zed", job_key="z"))
    settle(window)
    assert page.editor.input.toPlainText() == "My own words"

    def broken(*args):
        raise RuntimeError("disk full")

    engine.answer = broken
    page.save()
    settle(window)
    assert window.banner.isVisible() and "disk full" in window.banner.text.text()
    assert page.editor.input.toPlainText() == "My own words"


def test_ctrl_enter_saves_once_and_moves_on(window, engine):
    window.goto("Questions")
    window.activateWindow()
    page = window.questions_page
    page.select_question(next(q.id for q in window.data.questions if "San Diego" in q.question))
    page.editor.input.setFocus()
    asked = page.editor.group
    assert page.editor.input.toPlainText() == ""
    page.editor.input.setPlainText("Yes")
    QTest.keyClick(page.editor.input, Qt.Key_Return, Qt.ControlModifier)
    settle(window)
    assert [c[:2] for c in engine.calls] == [("answer", asked.qids[0])]
    assert page.editor.group.id != asked.id


def test_try_again(window, engine):
    key = keys_in(window, "failed")[0]
    page = window.jobs_page
    page.select(key)
    assert page.buttons["retry"].isVisible() and page.buttons["retry"].isEnabled()
    page.run("retry")
    settle(window)
    assert ("retry", key) in engine.calls and engine.jobs.get(key).stage == "queued"


def test_paste_a_description(window, engine, monkeypatch):
    from skills2market.gui import jobs
    key = keys_in(window, "needs_you")[0]
    page = window.jobs_page
    page.select(key)
    assert page.paste.isVisible() and "copy the whole posting" in page.detail.toPlainText()
    dialog = jobs.PasteDialog(window, engine.jobs.get(key), "too short")
    assert not dialog.save.isEnabled()
    dialog.text.setPlainText("Write reports. " * 40)
    assert dialog.save.isEnabled()

    def fill_in(self):
        self.text.setPlainText("Write reports. " * 40)
        return True
    monkeypatch.setattr(jobs.PasteDialog, "exec", fill_in)
    page.paste.click()
    settle(window)
    assert ("describe", key, "Write reports. " * 40) in engine.calls and engine.jobs.get(key).stage == "queued"


def test_settings_are_saved_and_auto_create_switches(window, engine):
    window.goto("Settings")
    page = window.settings_page
    assert page.editors["packages_per_day"].value() == 10
    page.editors["packages_per_day"].setValue(8)
    settle(window)
    assert engine.settings.get("packages_per_day") == 8 and window.count_label.text() == "1 of 8"
    assert not engine.auto_create
    window.create_switch.click()
    assert engine.auto_create


def test_feedback_and_bug_links_open_the_right_pages(window):
    window.goto("Settings")
    window.settings_page.feedback.click()
    window.settings_page.report_bug.click()
    assert window.opened == [FEEDBACK_URL, BUGS_URL]


def test_events_from_other_threads_and_notifications(window, engine):
    key = keys_in(window, "ready")[0]

    def work():
        for i in range(2000):
            engine.hub.emit("log", key, text=f"line {i}")
        engine.jobs.update(key, stage="needs_you", note="Paste the description.")
        engine.hub.emit("stage", key, stage="needs_you", note="Paste the description.")

    thread = threading.Thread(target=work)
    started = time.monotonic()
    thread.start()
    thread.join()
    settle(window)
    assert time.monotonic() - started < 30
    assert "line 1999" in window.activity_page.text.toPlainText()
    assert any("Paste the description" in n for n in window.notified)


def test_many_jobs_stay_quick(window, engine):
    from skills2market.models import Listing
    from skills2market.store import JobRecord
    records = []
    for i in range(600):
        job = Listing(company=f"Company {i}", title="Intern", url="https://x.example", source="demo", fit=70.0)
        records.append(JobRecord(key=job.key, listing=job.to_dict()))
    engine.jobs.put_many(records)
    started = time.monotonic()
    for _ in range(10):
        window.refresh()
    assert time.monotonic() - started < 5
    assert window.jobs_page.model.rowCount() + window.applied_page.model.rowCount() == len(engine.jobs.all())


def test_close_asks_while_work_runs(window, engine):
    engine.advance(1)
    window.answer_yes = False
    assert not window.close() and not engine.stopped
    window.answer_yes = True
    assert window.close() and engine.stopped


def test_empty_app_says_what_to_do(app, tmp_path):
    engine = FakeEngine(root=tmp_path, scripted=False)
    w = MainWindow(engine, demo=True, store=QSettings(str(tmp_path / "w.ini"), QSettings.IniFormat))
    w.show()
    assert w.jobs_page.left.currentWidget() is w.jobs_page.empty
    for name, page in (("Live", w.live_page), ("Questions", w.questions_page)):
        w.goto(name)
        assert page.body.currentWidget() is page.empty
    assert w.status_label.text() == "Nothing is running."
    QApplication.processEvents()
    rows = [w.nav.visualItemRect(w.nav.item(i)) for i in range(w.nav.count())]
    assert all(b.top() >= a.bottom() for a, b in zip(rows, rows[1:]))
    w.close()
    assert engine.stopped


def open_profile(window):
    window.goto("Your profile")
    window.profile_page.wait()
    return window.profile_page


def gap_names(page):
    table = page.gaps_tab.table
    return [table.item(row, 0).text() for row in range(table.rowCount())]


def test_skill_gaps_filter_hide_and_mark(window, engine):
    page = open_profile(window)
    tab = page.gaps_tab
    assert "Tableau" in gap_names(page) and "Customer interviews" not in gap_names(page)
    tab.kind.setCurrentIndex(2)
    assert gap_names(page)[0] == "Junior standing or higher"
    tab.kind.setCurrentIndex(0)
    tab.table.selectRow(gap_names(page).index("Docker"))
    assert "7 of 22" in tab.facts.text() and tab.examples.toPlainText()
    tab.learning.click()
    assert tab.table.item(tab.table.currentRow(), 3).text() == "Learning it"
    tab.no.click()
    assert "Docker" not in gap_names(page) and page.kb.marks()["no"] == {"Docker"}
    tab.hidden.setChecked(True)
    tab.table.selectRow(gap_names(page).index("Docker"))
    assert tab.no.text() == "Put it back"
    tab.no.click()
    assert page.kb.marks() == {"no": set(), "learning": set()}
    assert not list((engine.settings.kit_path).rglob("*added*"))[1:]      # marks never reach the kit


def test_i_have_this_add_review_save_undo(window, engine):
    page = open_profile(window)
    page.gaps_tab.table.selectRow(gap_names(page).index("Kubernetes"))
    page.gaps_tab.have.click()
    add = page.add_tab
    assert page.tabs.currentWidget() is add and add.note.toPlainText() == "Kubernetes: "
    assert "Kubernetes" in add.note_label.text()
    add.add_note.click()
    assert window.banner.isVisible()                                      # nothing said yet
    add.note.setPlainText("Kubernetes: I ran a three node cluster for our club website. We moved it in May.")
    add.add_note.click()
    page.wait()
    assert add.current().state == "review" and add.review_button.isEnabled()
    assert window.profile_page.count(window.data) == 2
    add.review_button.click()
    assert add.stack.currentIndex() == 1 and len(add.rows) == 2
    assert not add.save.isEnabled() and "your part" in add.blocker.text()
    for row in add.rows:
        row.part.setCurrentIndex(row.part.findData("team"))
    assert add.save.isEnabled()
    engine._building.append("x")                                          # a build is running
    add.save.click()
    page.wait()
    assert "being built" in window.banner.text.text() and add.stack.currentIndex() == 1
    engine._building.clear()
    assert add.save.isEnabled()
    add.save.click()
    page.wait()
    assert add.stack.currentIndex() == 0 and "Saved 2 facts" in add.result.text()
    assert add.current().state == "saved" and add.undo_button.isEnabled()
    page.gaps_tab.fill()
    assert "Kubernetes" not in gap_names(page)                             # filled, so no longer a gap
    add.undo_button.click()
    page.wait()
    assert add.current().state == "undone" and add.review_button.isEnabled()
    page.gaps_tab.fill()
    assert "Kubernetes" in gap_names(page)


def test_review_marks_conflicts_planned_and_files(window, engine, tmp_path):
    page = open_profile(window)
    page.tabs.setCurrentIndex(1)
    add = page.add_tab
    add.table.selectRow(next(n for n, i in enumerate(add.items) if i.state == "review"))
    add.review_button.click()
    planned = next(r for r in add.rows if r.fact["status"] == "planned")
    assert not planned.tick.isEnabled() and not planned.tick.isChecked()
    for row in add.rows:
        if row.part.currentData() == "unclear":
            row.part.setCurrentIndex(row.part.findData("team"))
    assert not add.save.isEnabled() and "which is right" in add.blocker.text().lower()
    keep, new = add.picks["c1"].buttons()
    differs = next(r for r in add.rows if r.fact["text"].endswith("10 seconds."))
    keep.setChecked(True)
    assert not differs.tick.isChecked() and not differs.tick.isEnabled()
    new.setChecked(True)
    assert differs.tick.isChecked() and add.save.isEnabled()
    add.back.click()
    report = tmp_path / "report.txt"
    report.write_text("I designed the club's poster. It was used at two events.", encoding="utf-8")
    add.add_files([str(report), str(tmp_path / "missing.txt")])
    page.wait()
    assert "missing.txt" in window.banner.text.text()
    assert add.items[0].name == "report.txt" and add.items[0].state == "review"


def test_regenerate_appears_once_a_jobs_questions_are_finished(window, engine):
    key = keys_in(window, "ready")[0]
    for q in engine.questions.all("open", key):
        engine.questions.dismiss(q.id)
    qs = [Question(t, company="Demo", job_key=key) for t in ("Which database?", "How many people?")]
    engine.questions.add(*qs)
    jobs, page = window.jobs_page, window.questions_page
    engine.answer(qs[0].id, "Postgres")
    settle(window)
    jobs.select(key)
    assert not jobs.regenerate.isVisible()
    window.goto("Questions")
    before = page.finished_job.count()
    page.select(key)
    page.leave_out()
    settle(window)
    assert page.finished.isVisible() and page.finished_job.count() == before + 1
    assert page.finished_job.currentData() == key
    window.goto("Jobs")
    assert jobs.regenerate.isVisible() and jobs.eligible("regenerate") == [key]
    window.goto("Questions")
    page.regenerate.click()
    settle(window)
    assert ("regenerate", key) in engine.calls and engine.jobs.get(key).stage in ("queued", "building")
    assert key not in window.data.regenerable
