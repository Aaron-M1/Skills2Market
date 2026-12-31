"""The "Set up" page: from nothing to a knowledge base that a search and a first package can use.

Seven steps, in any order, and as often as the user likes. What they type is kept on disk as they go. It counts
only once they press Save: Basics on its own step, everything Claude read on the Review step.
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget)

from skills2market import basics, knowledge
from skills2market.config import PROFILE_FILE
from skills2market.gui.common import EmptyState, button, clear_layout, label
from skills2market.gui.profile_page import STATE_TEXT, Choice, DropZone, Later, ReviewView, card, scroller

STEPS = {      # name: what to do there
    "Basics": "Who you are and what you want. This is used exactly as you type it, once you press Save.",
    "Documents": "Resumes, cover letters, transcripts and project reports, as many as you like. Claude reads each one "
                 "once: its text goes to Anthropic under your own Claude account. No documents? Go to the next step.",
    "In your own words": "Anything that isn't in a document. Plain sentences are fine. Say what you did yourself, "
                         "with which tools, and what came of it.",
    "Questions": "Things only you know. Skip any of them and come back later. What you skip is never guessed.",
    "Conflicts": "Where two of your sources say different things, choose the right one.",
    "Review": "Everything found, with the words it came from. Tick what is right, reword it if you like, and untick "
              "the rest. Only what is ticked is saved.",
    "Ready": "What a search and a first package need.",
}
TOPICS = {     # what to write about: what helps
    "Jobs": "Where did you work, as what, and from when to when? What did you do in a normal week? Which tools or "
            "programs did you use?",
    "Projects": "What did you make, and why? Was it your own or shared, and which part was yours? What did you use to "
                "make it?",
    "Classes": "Which classes fit the jobs you want? Was there a project, a paper or a lab you can describe?",
    "Clubs": "Which club or team, since when, and what did you do for it? Did you run or organize anything?",
    "Volunteering": "Where, how often, and what did you do there?",
    "Awards": "What was it for, who gave it, and when?",
    "Skills and tools": "Which programs, languages, machines or methods have you really used, and where? For example: "
                        "\"I used Excel to track stock at the shop.\"",
    "Anything else": "Anything an employer might like to know about your work.",
}
YES_NO = ("", "Yes", "No")


class BasicsForm(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.inputs: dict[str, QWidget] = {}
        self._later = Later(self, self._keep)
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 6, 0)
        box.setSpacing(10)
        for title, help_text, fields in basics.SECTIONS:
            frame, inside = card()
            inside.addWidget(label(title, "heading"))
            if help_text:
                inside.addWidget(label(help_text, "muted", wrap=True))
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(8)
            for n, field in enumerate(fields):
                cell = QVBoxLayout()
                cell.setSpacing(2)
                name = label(field.label + (" *" if field.needed else ""), wrap=True)
                cell.addWidget(name, 0, Qt.AlignBottom)
                widget = self._input(field)
                name.setBuddy(widget)
                cell.addWidget(widget)
                grid.addLayout(cell, n // 2, n % 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            inside.addLayout(grid)
            box.addWidget(frame)
        box.addWidget(label("* needed before a first package", "caption"))
        box.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroller(inner))
        self.saved = basics.load(page.profile_file)
        self.fill({**self.saved, **page.kb.draft("basics", {})})
        for widget in self.inputs.values():
            signal = widget.currentTextChanged if isinstance(widget, QComboBox) else widget.textChanged
            signal.connect(lambda _: self._changed())

    def _input(self, field: basics.Field) -> QWidget:
        options = {"yesno": YES_NO, "month": ("", *basics.MONTHS), "standing": ("", *basics.STANDINGS)}.get(field.kind)
        if options:
            widget = Choice(field.label)
            widget.addItems(options)
        else:
            widget = QLineEdit()
            widget.setPlaceholderText(field.hint)
            widget.setAccessibleName(field.label)
        self.inputs[field.key] = widget
        return widget

    def fill(self, values: dict[str, str]) -> None:
        for key, widget in self.inputs.items():
            text = values.get(key, "")
            if isinstance(widget, QComboBox):
                if widget.findText(text) < 0:            # written by hand in profile.yaml
                    widget.addItem(text)
                widget.setCurrentText(text)
            else:
                widget.setText(text)
                widget.setCursorPosition(0)

    def values(self) -> dict[str, str]:
        return {key: (w.currentText() if isinstance(w, QComboBox) else w.text()).strip()
                for key, w in self.inputs.items()}

    def unsaved(self) -> bool:
        return self.values() != self.saved

    def _changed(self) -> None:
        self._later.start()
        self.page.show_footer()

    def _keep(self) -> None:
        self.page.app.profile_page.keep_draft("basics", self.values() if self.unsaved() else None)

    def stored(self, values: dict[str, str]) -> None:
        """These values are in profile.yaml now."""
        self.saved = values
        self._keep()

    def hideEvent(self, event) -> None:
        self._later.now()
        super().hideEvent(event)


class Added(QWidget):
    """What was added so far, with its state and what can be done with it."""

    def __init__(self, page, notes: bool):
        super().__init__()
        self.page, self.notes = page, notes
        self.buttons: dict[tuple[str, str], QWidget] = {}
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 6, 0)
        self.rows.setSpacing(6)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(scroller(inner))

    def show_items(self, items: list, reading: set[str]) -> None:
        clear_layout(self.rows)
        self.buttons = {}
        for item in items:
            if item.name.startswith("Note: ") != self.notes:
                continue
            frame, box = card()
            row = QHBoxLayout()
            words = QVBoxLayout()
            words.setSpacing(0)
            words.addWidget(label(item.name, "strong", wrap=True))
            busy = item.id in reading
            state = "Reading it. This takes a minute or two." if busy else \
                f"Couldn't be read: {item.error}" if item.error else STATE_TEXT.get(item.state, item.state)
            words.addWidget(label(state, "muted", wrap=True))
            row.addLayout(words, 1)
            actions = []
            if not busy:
                if item.state in ("added", "empty") or item.error:
                    actions.append(("Read it", lambda i=item: self.page.app.profile_page.add_tab.read(i)))
                elif item.state == "review":
                    actions.append(("Review", lambda: self.page.go("Review")))
                elif item.state in ("undone", "left_out"):
                    actions.append(("Review again", lambda i=item: self.page.reopen(i)))
                elif item.state == "saved":
                    actions.append(("Undo", lambda i=item: self.page.undo(i)))
                actions += [("Open", lambda i=item: self.page.open(i)), ("Delete", lambda i=item: self.page.remove(i))]
            for text, slot in actions:
                b = self.buttons[item.id, text] = button(text, slot)
                b.setAccessibleName(f"{text}: {item.name}")
                row.addWidget(b)
            box.addLayout(row)
            self.rows.addWidget(frame)
        self.rows.addStretch(1)


class SetupPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.profile = app.profile_page                  # shares its store, its workers and its reading queue
        self.kb = self.profile.kb
        self.profile_file = getattr(app.engine, "profile_file", PROFILE_FILE)
        self.current = ""
        self.saving = False
        self._shown = None                               # what the current step was built from
        self._needs: list[basics.Need] = []
        self._checked = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(8)
        outer.addWidget(label("Set up", "title"))
        body = QHBoxLayout()
        body.setSpacing(16)
        self.steps = QListWidget()
        self.steps.setAccessibleName("Steps")
        self.steps.setFixedWidth(196)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for name in STEPS:
            self.steps.addItem(QListWidgetItem(name))
        body.addWidget(self.steps)
        right = QVBoxLayout()
        right.setSpacing(8)
        self.title = label("", "heading")
        self.help = label("", "muted", wrap=True)
        right.addWidget(self.title)
        right.addWidget(self.help)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        self.message = label("", "", wrap=True, selectable=True)
        self.message.hide()
        right.addWidget(self.message)
        foot = QHBoxLayout()
        self.back = button("Back", lambda: self.move(-1))
        self.hint = label("", "muted", wrap=True)
        self.next = button("Next", self._next, primary=True)
        foot.addWidget(self.back)
        foot.addWidget(self.hint, 1)
        foot.addWidget(self.next)
        right.addLayout(foot)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)

        self.form = BasicsForm(self)
        self.questions = ReviewView(self.profile, ("questions",))
        self.conflicts = ReviewView(self.profile, ("conflicts",))
        self.review = ReviewView(self.profile, ("facts",))
        self.review.changed.connect(self.show_footer)
        self.widgets = {"Basics": self.form, "Documents": self._documents(), "In your own words": self._words(),
                        "Questions": self._or_empty(self.questions, "No questions", "After each thing you add, a few "
                                                    "questions may show up here."),
                        "Conflicts": self._or_empty(self.conflicts, "Nothing disagrees",
                                                    "Your sources say the same things so far."),
                        "Review": self._or_empty(self.review, "Nothing to review", "Add a document, or write "
                                                 "something in your own words. What Claude finds in it shows up here."),
                        "Ready": self._ready()}
        for widget in self.widgets.values():
            self.stack.addWidget(widget)
        self.steps.currentRowChanged.connect(lambda row: row >= 0 and self._show(list(STEPS)[row]))
        self.profile.changed.connect(self._changed)
        self.profile.said.connect(self.say)
        start = self.kb.draft("step", "Basics")
        self.go(start if start in STEPS else "Basics")

    # ----- the steps -----

    def _documents(self) -> QWidget:
        w = QWidget()
        box = QVBoxLayout(w)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.drop = DropZone(self.add_files, self._choose)
        box.addWidget(self.drop)
        about = label("What are these, and what did you do yourself? (optional, and applies to the files you add next)",
                      "", wrap=True)
        self.about = QLineEdit(self.kb.draft("setup_about", ""))
        self.about.setPlaceholderText("Team report from my marketing class; I ran the survey")
        self._about_later = Later(self, lambda: self.profile.keep_draft("setup_about", self.about.text()))
        self.about.textChanged.connect(self._about_later.start)
        about.setBuddy(self.about)
        box.addWidget(about)
        box.addWidget(self.about)
        self.files = Added(self, notes=False)
        box.addWidget(self.files, 1)
        return w

    def _words(self) -> QWidget:
        w = QWidget()
        box = QVBoxLayout(w)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        row = QHBoxLayout()
        name = label("Write about")
        self.topic = QComboBox()
        self.topic.setAccessibleName("What to write about")
        self.topic.addItems(list(TOPICS))
        name.setBuddy(self.topic)
        row.addWidget(name)
        row.addWidget(self.topic)
        row.addStretch(1)
        box.addLayout(row)
        self.topic_help = label("", "muted", wrap=True)
        box.addWidget(self.topic_help)
        self.texts: dict[str, str] = self.kb.draft("words", {})
        self.words = QPlainTextEdit()
        self.words.setAccessibleName("Your own words")
        self.words.setTabChangesFocus(True)
        self.words.setMinimumHeight(110)
        box.addWidget(self.words, 1)
        send = QHBoxLayout()
        send.addWidget(label("One thing at a time works best. You review what Claude makes of it before it is saved.",
                             "caption", wrap=True), 1)
        self.add_words = button("Add this", self._add_words)
        send.addWidget(self.add_words)
        box.addLayout(send)
        self.notes = Added(self, notes=True)
        box.addWidget(self.notes, 1)
        self._words_later = Later(self, self._keep_words)
        self.topic.currentTextChanged.connect(self._show_topic)
        self.words.textChanged.connect(self._words_typed)
        self.topic.setCurrentText(next(iter(self.texts), "Jobs"))
        self._show_topic(self.topic.currentText())
        return w

    def _or_empty(self, view: QWidget, title: str, text: str) -> QStackedWidget:
        both = QStackedWidget()
        both.addWidget(view)
        both.addWidget(EmptyState(title, text))
        return both

    def _ready(self) -> QWidget:
        inner = QWidget()
        self.checks = QVBoxLayout(inner)
        self.checks.setContentsMargins(0, 0, 6, 0)
        self.checks.setSpacing(8)
        return scroller(inner)

    # ----- moving around -----

    def go(self, step: str) -> None:
        row = list(STEPS).index(step)
        if self.steps.currentRow() == row:
            self._show(step)
        else:
            self.steps.setCurrentRow(row)

    def move(self, by: int) -> None:
        names = list(STEPS)
        self.go(names[max(0, min(len(names) - 1, names.index(self.current) + by))])

    def _show(self, step: str) -> None:
        self.flush()
        if step != self.current:
            self.message.hide()
        self.current = step
        self.profile.keep_draft("step", step)
        self.title.setText(step)
        self.help.setText(STEPS[step])
        self.stack.setCurrentWidget(self.widgets[step])
        self._build()

    def flush(self) -> None:
        for later in (self.form._later, self._about_later, self._words_later):
            later.now()
        for view in (self.questions, self.conflicts, self.review):
            view.flush()

    def hideEvent(self, event) -> None:
        self.flush()
        super().hideEvent(event)

    def _reading(self) -> set[str]:
        return set(self.profile.add_tab.reading) | set(self.kb.reading)

    def _stamp(self) -> tuple:
        return (self.current, frozenset(self._reading()),
                tuple((i.id, i.state, i.error, len((i.proposal or {}).get("facts", [])),
                       len(i.saved.get("answered", []))) for i in self.kb.items()))

    def _build(self) -> None:
        """Show the current step as it is now."""
        self._shown = self._stamp()
        items = self.kb.items()[::-1]                    # oldest first
        waiting = [i for i in items if i.state == "review"]
        if self.current == "Documents":
            self.files.show_items(items[::-1], self._reading())
        elif self.current == "In your own words":
            self.notes.show_items(items[::-1], self._reading())
        elif self.current == "Questions":
            self.questions.show_items(waiting + [i for i in items if self.kb.open_questions(i)], keep_place=True)
            self.widgets["Questions"].setCurrentIndex(0 if self.questions.answers else 1)
        elif self.current == "Conflicts":
            self.conflicts.show_items(waiting, keep_place=True)
            self.widgets["Conflicts"].setCurrentIndex(0 if self.conflicts.picks else 1)
        elif self.current == "Review":
            self.review.show_items(waiting, keep_place=True)
            self.widgets["Review"].setCurrentIndex(0 if self.review.rows else 1)
        elif self.current == "Ready":
            self._show_checks()
        self._show_counts()
        self.show_footer()

    def _changed(self) -> None:
        """Something was added, read, saved or taken out."""
        self._checked = 0.0
        if self.current and self.isVisible() and self._stamp() != self._shown and not self._typing():
            self.flush()
            self._build()

    def _typing(self) -> bool:
        """Rebuilding would take the cursor out of an answer or a fact."""
        focus = QApplication.focusWidget()
        return isinstance(focus, (QLineEdit, QPlainTextEdit)) and any(
            v.isVisible() and v.isAncestorOf(focus) for v in (self.questions, self.review))

    def say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    # ----- counts and the footer -----

    def _waiting(self) -> dict[str, int]:
        items = self.kb.items()
        known = self.kb.known()
        out = {"Questions": 0, "Conflicts": 0, "Review": 0}
        for i in items:
            out["Questions"] += len(self.kb.open_questions(i))
            if i.state == "review":
                st = self.kb.state(i, items, known)
                out["Questions"] += sum(1 for q, a in st["answers"].items() if not a and q not in st["unknown"])
                out["Conflicts"] += sum(1 for c in st["conflicts"] if c["id"] not in st["picks"])
                out["Review"] += len(st["facts"])
        return out

    def _show_counts(self) -> None:
        counts = self._waiting()
        for row, name in enumerate(STEPS):
            text = f"{row + 1}  {name}"
            if counts.get(name):
                text += f"  ({counts[name]})"
            elif name == "Basics" and self.form.unsaved():
                text += "  (not saved)"
            self.steps.item(row).setText(text)

    def show_footer(self) -> None:
        """The buttons under the step, which depend on what is in it."""
        if not hasattr(self, "widgets"):
            return                                       # still being put together
        names = list(STEPS)
        self.back.setEnabled(self.current != names[0])
        text, hint, on = "Next", "", True
        if self.current == "Basics":
            text = "Save and continue" if self.form.unsaved() else "Next"
            hint = "Not saved yet. It is kept here if you close the app." if self.form.unsaved() else ""
        elif self.current == "Review" and self.review.rows:
            ticked, _, left = self._to_save()
            blocked = [(i, why) for i in self.review.items if self.kb.anything(self.review.states[i.id])
                       and (why := self.kb.blocker(i, self.review.states[i.id]))]
            n = sum(1 for i in ticked for f in self.review.states[i.id]["facts"].values() if f["tick"])
            text = f"Save {n} fact{'s' if n != 1 else ''}" if ticked else "Leave it all out" if left else "Save"
            on = not blocked and bool(ticked or left)
            hint = f"{blocked[0][0].name}: {blocked[0][1]}" + (
                " See the Conflicts step." if blocked[0][1].startswith("Pick which") else "") if blocked else (
                "" if on else "These wait for your answers, on the Questions step.")
        elif self.current == "Ready":
            ready = self.ready()
            text, on = "Find listings", ready
            hint = "" if ready else "Finish what is marked above first."
        self.next.setText(text)
        self.next.setEnabled(on and not self.saving)
        self.hint.setText(hint)

    def _to_save(self) -> tuple[list, list, list]:
        """(items with something to save, waiting for an answer, nothing wanted from them)."""
        ticked, waiting, left = [], [], []
        for i in self.review.items:
            st = self.review.states[i.id]
            if self.kb.anything(st):
                ticked.append(i)
            elif any(f["block"] == "question" for f in st["facts"].values()):
                waiting.append(i)
            else:
                left.append(i)
        return ticked, waiting, left

    # ----- doing things -----

    def _next(self) -> None:
        if self.current == "Basics" and self.form.unsaved():
            self._save_basics()
        elif self.current == "Review" and self.review.rows:
            self._save_review()
        elif self.current == "Ready":
            self.app.bridge.call("discover")
            self.app.goto("Jobs")
        else:
            self.move(1)

    def _run(self, work, done) -> None:
        """Off the window's thread; one save at a time."""
        self.flush()
        self.saving = True
        self.show_footer()

        def finished(result, error) -> None:
            self.saving = False
            self._checked = 0.0
            if error:
                self.say(str(error))
                self.show_footer()
            else:
                done(result)
        self.profile.quick.run(work, finished)

    def _save_basics(self) -> None:
        values = self.form.values()

        def done(_) -> None:
            self.form.stored(values)
            self.profile.gaps_stale()
            if self.current == "Basics" and not self.form.unsaved():
                self.move(1)
            self.say("Your basics are saved.")
        self._run(lambda: basics.save(self.kb.kit, self.profile_file, values, self.kb.busy()), done)

    def _save_review(self) -> None:
        ticked, _, left = self._to_save()

        def work() -> list[str]:
            lines = []
            try:
                for item in ticked:
                    lines += self.kb.save_reviewed(item.id)
            except knowledge.KnowledgeError as e:
                raise knowledge.KnowledgeError(" ".join([*lines, f"{item.name}: {e}"])) from e
            for item in left:
                self.kb.leave_out(item.id)
            return lines + [f"Left out: {', '.join(i.name for i in left)}."] * bool(left)

        def done(lines) -> None:
            self.profile.gaps_stale()
            self.profile.add_tab.reload()
            self.go("Ready")
            self.say("\n".join(lines))
        self._run(work, done)

    def _change(self, work) -> None:
        """Undo, delete or reopen one item."""
        def done(lines) -> None:
            self.profile.gaps_stale()
            self.profile.add_tab.reload()
            self._build()
            self.say("\n".join(lines or []))
        self._run(work, done)

    def reopen(self, item) -> None:
        self._change(lambda: self.kb.reopen(item.id))

    def undo(self, item) -> None:
        if self.app.confirm("Undo this?", f"What was saved from \"{item.name}\" is taken out again. The document stays "
                                          "in the list.", "Undo"):
            self._change(lambda: self.kb.undo(item.id))

    def remove(self, item) -> None:
        if self.app.confirm("Delete this?", f"This deletes the app's copy of \"{item.name}\" and every fact saved from "
                                            "it. Your own file stays where it is. Documents already made aren't "
                                            "changed.", "Delete"):
            self._change(lambda: self.kb.remove(item.id))

    def open(self, item) -> None:
        self.app.open_file(str(self.kb.kit / knowledge.PAPERS / item.stored))

    def _choose(self) -> None:
        kinds = " ".join(f"*{s}" for s in knowledge.SUPPORTED)
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to add", "", f"Documents and pictures ({kinds})")
        if paths:
            self.add_files(paths)

    def add_files(self, paths: list[str]) -> None:
        self.profile.add_tab.add_files(paths, self.about.text())
        self.about.clear()

    def _show_topic(self, topic: str) -> None:
        self.topic_help.setText(TOPICS[topic])
        self.words.setPlainText(self.texts.get(topic, ""))

    def _words_typed(self) -> None:
        text, topic = self.words.toPlainText(), self.topic.currentText()
        if text.strip():
            self.texts[topic] = text
        else:
            self.texts.pop(topic, None)
        self._words_later.start()

    def _keep_words(self) -> None:
        self.profile.keep_draft("words", dict(self.texts))

    def _add_words(self) -> None:
        topic, text = self.topic.currentText(), self.words.toPlainText()
        self.add_words.setEnabled(False)

        def done(item, error) -> None:
            self.add_words.setEnabled(True)
            if not error and self.texts.get(topic) == text:
                self.texts.pop(topic)
                if self.topic.currentText() == topic:
                    self.words.clear()
                self._keep_words()
            self.profile.add_tab._added(item, error)
        self.profile.quick.run(lambda: self.kb.add_note(text), done)

    # ----- ready -----

    def needs(self) -> list[basics.Need]:
        if time.monotonic() - self._checked > 2.0:
            self._needs = basics.readiness(self.kb.kit, self.profile_file)
            self._checked = time.monotonic()
        return self._needs

    def ready(self) -> bool:
        return all(n.ok for n in self.needs())

    def allow(self, call: str) -> bool:
        """Searching and making documents wait until there is something to do it with."""
        if call not in ("discover", "create") or self.ready():
            return True
        missing = ", ".join(n.name.lower() for n in self.needs() if not n.ok)
        self.app.show_message(f"Finish Set up first. Still missing: {missing}.")
        self.app.goto("Set up")
        self.go("Ready")
        return False

    def _show_checks(self) -> None:
        self._checked = 0.0
        clear_layout(self.checks)
        ready = self.ready()
        counts = self._waiting()
        self.checks.addWidget(label("You are ready." if ready else "Not ready yet.", "heading"))
        if ready:
            self.checks.addWidget(label("Find listings looks for internships that fit. You choose which ones to make "
                                        "documents for. Come back here at any time to add more: the more you have "
                                        "approved, the better your documents get.", "muted", wrap=True))
        for need in self.needs():
            frame, box = card()
            row = QHBoxLayout()
            mark = label("Done" if need.ok else "Missing", "badge-applied" if need.ok else "badge-failed")
            row.addWidget(mark, 0, Qt.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(0)
            words.addWidget(label(need.name, "strong"))
            words.addWidget(label(need.detail, "muted", wrap=True))
            row.addLayout(words, 1)
            if not need.ok:
                step = "Review" if counts["Review"] and need.step != "Basics" else \
                    "Documents" if need.step == "Review" else need.step
                row.addWidget(button(f"Go to {step}", lambda s=step: self.go(s)))
            box.addLayout(row)
            self.checks.addWidget(frame)
        for n, step, text in ((self.form.unsaved(), "Basics", "What you typed in Basics isn't saved yet."),
                              (counts["Review"], "Review", f"Facts waiting for your review: {counts['Review']}."),
                              (counts["Questions"], "Questions", f"Questions still open: {counts['Questions']}.")):
            if n:
                row = QHBoxLayout()
                row.addWidget(label(text, "muted", wrap=True), 1)
                row.addWidget(button(f"Go to {step}", lambda s=step: self.go(s)))
                self.checks.addLayout(row)
        self.checks.addStretch(1)

    # ----- what the window calls -----

    def count(self, data) -> int:
        return sum(1 for n in self.needs() if not n.ok)

    def select(self, key: str) -> None:
        pass

    def refresh(self, data, visible: bool = True) -> None:
        if visible:
            self._changed()
