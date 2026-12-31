"""The "Your profile" page: what postings ask for that the knowledge base lacks, and a way to add to it."""
from __future__ import annotations

import html
import queue
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLineEdit, QPlainTextEdit, QRadioButton, QButtonGroup,
                               QScrollArea, QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QTableWidget,
                               QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from skills2market import claude, gaps, knowledge
from skills2market.gui import theme
from skills2market.gui.common import EmptyState, button, clear_layout, label, set_role, tip, when

KIND_NAMES = {"skill": "Skills", "experience": "Experience", "qualification": "Qualifications"}
STATUS_TEXT = {"not_on_record": "Not on record", "confirmed_no": "You said no",
               "mentioned": "Mentioned in your notes"}
STATE_TEXT = {"added": "Not read yet", "review": "Waiting for your review", "empty": "Nothing new found",
              "saved": "Saved", "undone": "Undone", "left_out": "Left out by you"}
TYPE_TEXT = {"job": "Job", "project": "Project", "class": "Class", "club": "Club", "volunteering": "Volunteering",
             "award": "Award", "other": "Something else"}
BLOCK_TEXT = {"planned": "Planned or still being learned, so it is not saved as something you have.",
              "question": "This needs your answer first. Without one it stays out.",
              "old": "You kept the other statement, so this one isn't saved.",
              "newer": "You chose what another document says, so this one isn't saved."}
PART_TEXT = (("Choose your part…", "unclear"), ("I did this myself", "own"), ("Shared team work", "team"))
LEVEL_HELP = ("Proficient: your own work on a substantial project, or used in two or more positions.\n"
              "Familiar: used in one project, or in shared or team work.")
SHARE_ROLE = Qt.UserRole + 1


class Worker(QObject):
    """Runs functions one at a time on its own thread; the callback runs on the window's thread."""
    done = Signal(object, object, object)          # callback, result, error

    def __init__(self, name: str, parent: QObject):
        super().__init__(parent)
        self._queue: queue.Queue = queue.Queue()
        self.done.connect(self._deliver, Qt.QueuedConnection)
        self._thread = threading.Thread(target=self._work, name=name, daemon=True)
        self._thread.start()

    def run(self, fn, callback) -> None:
        self._queue.put((fn, callback))

    def _work(self) -> None:
        while (item := self._queue.get()) is not None:
            fn, callback = item
            result = error = None
            try:
                result = fn()
            except Exception as e:                # shown in the window; the app carries on
                if not isinstance(e, (knowledge.KnowledgeError, claude.Stopped)):
                    traceback.print_exc()
                error = e
            try:
                self.done.emit(callback, result, error)
            except RuntimeError:                  # the window has already gone
                pass
            self._queue.task_done()
        self._queue.task_done()

    @Slot(object, object, object)
    def _deliver(self, callback, result, error) -> None:
        callback(result, error)

    def wait(self) -> None:
        self._queue.join()

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=8)


class Share(QStyledItemDelegate):
    """"14 of 30" with a plain bar under it."""

    def paint(self, p: QPainter, option, index) -> None:
        super().paint(p, option, index)
        share = index.data(SHARE_ROLE) or 0.0
        r = option.rect
        track = QRect(r.left() + 6, r.bottom() - 7, r.width() - 14, 4)
        p.save()
        p.setPen(Qt.NoPen)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(theme.colors["border"]))
        p.drawRoundedRect(track, 2, 2)
        p.setBrush(QColor(theme.colors["accent"]))
        p.drawRoundedRect(QRect(track.left(), track.top(), max(4, int(track.width() * share)), 4), 2, 2)
        p.restore()

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.displayAlignment = Qt.AlignLeft | Qt.AlignVCenter
        option.state &= ~QStyle.State_HasFocus


def card(role: str = "card") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setProperty("role", role)
    box = QVBoxLayout(frame)
    box.setContentsMargins(14, 10, 14, 12)
    box.setSpacing(6)
    return frame, box


def scroller(inner: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setObjectName("plainscroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(inner)
    return area


class GapsTab(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.report = None
        self.shown: list = []
        self.selected = ""

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 10, 0, 0)
        box.setSpacing(8)
        head = QHBoxLayout()
        intro = QVBoxLayout()
        intro.setSpacing(0)
        intro.addWidget(label("Often asked for, not in your knowledge base", "heading"))
        self.summary = label("\"Not on record\" may only mean you never added it.", "muted", wrap=True)
        intro.addWidget(self.summary)
        head.addLayout(intro, 1)
        self.hidden = QCheckBox("Show hidden")
        self.hidden.toggled.connect(lambda _: self.fill())
        head.addWidget(self.hidden)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Which gaps")
        for value, name in KIND_NAMES.items():
            self.kind.addItem(name, value)
        self.kind.currentIndexChanged.connect(lambda _: self.fill())
        head.addWidget(self.kind)
        box.addLayout(head)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Asked for by", "Require it", "Status"])
        self.table.setAccessibleName("Skill gaps")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setTabKeyNavigation(False)
        self.table.setShowGrid(False)
        self.table.setItemDelegateForColumn(1, Share(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in ((1, 96), (2, 76), (3, 166)):
            self.table.setColumnWidth(column, width)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._picked)

        detail, d = card()
        self.name = label("", "heading", wrap=True)
        self.facts = label("", "muted", wrap=True)
        self.examples = QTextBrowser()
        self.examples.setAccessibleName("Where postings ask for it")
        self.have = button("I have this", self._have, primary=True,
                           tip="Say where and how you used it, and add it to your knowledge base")
        self.no = button("I don't have it", lambda: self._mark("no"), tip="Take it off this list")
        self.learning = button("Learning it", lambda: self._mark("learning"),
                               tip="A label for you. It is never claimed in a resume.")
        d.addWidget(self.name)
        d.addWidget(self.facts)
        d.addWidget(self.examples, 1)
        d.addWidget(self.have)
        row = QHBoxLayout()
        row.addWidget(self.no)
        row.addWidget(self.learning)
        d.addLayout(row)
        self.detail = detail
        detail.setMinimumWidth(300)

        split = QSplitter()
        split.addWidget(self.table)
        split.addWidget(detail)
        split.setStretchFactor(0, 1)
        split.setSizes([590, 320])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        self.message = EmptyState("", "")
        self.body = QStackedWidget()
        self.body.addWidget(split)
        self.body.addWidget(self.message)
        box.addWidget(self.body, 1)
        self.say("Reading the postings…", "This is done on your PC and uses no Claude.")

    def say(self, title: str, text: str) -> None:
        self.message.title.setText(title)
        self.message.text.setText(text)
        self.body.setCurrentIndex(1)

    def show_report(self, report) -> None:
        self.report = report
        self.fill()

    def _status(self, gap, marks) -> str:
        if gap.name in marks["no"]:
            return "You said no"
        if gap.name in marks["learning"]:
            return "Learning it"
        return STATUS_TEXT.get(gap.status, gap.status)

    def fill(self) -> None:
        if not self.report:
            return
        if not self.report.postings:
            self.say("No postings to read yet", "Press Find listings at the top. Gaps show once there are jobs.")
            return
        marks = self.page.kb.marks()
        kind = self.kind.currentData()
        filled = self.page.kb.filled()
        of_kind = [g for g in self.report.gaps if g.kind == kind and g.name not in filled]
        hidden = sum(1 for g in of_kind if g.name in marks["no"])
        self.hidden.setText(f"Show hidden ({hidden})")
        self.hidden.setEnabled(bool(hidden) or self.hidden.isChecked())
        self.shown = [g for g in of_kind if self.hidden.isChecked() or g.name not in marks["no"]]
        n = self.report.postings
        self.summary.setText(f"From {n} posting{'s' if n != 1 else ''}. "
                             "\"Not on record\" may only mean you never added it.")
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(self.shown))
        for row, g in enumerate(self.shown):
            for column, text in enumerate((g.name, f"{g.postings} of {n}", str(g.required),
                                           self._status(g, marks))):
                item = QTableWidgetItem(text)
                if column == 1:
                    item.setData(SHARE_ROLE, g.postings / n)
                item.setToolTip(tip(text))
                self.table.setItem(row, column, item)
        names = [g.name for g in self.shown]
        if self.selected not in names:
            self.selected = names[0] if names else ""
        if self.selected:
            self.table.selectRow(names.index(self.selected))
        self.table.blockSignals(False)
        if not self.shown:
            self.say(f"No gaps under {KIND_NAMES[kind]}",
                     "Nothing postings often ask for is missing here." if not hidden
                     else "You hid them all. Tick Show hidden to see them.")
            return
        self.body.setCurrentIndex(0)
        self._show_detail()

    def _gap(self):
        return next((g for g in self.shown if g.name == self.selected), None)

    def _picked(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self.shown):
            self.selected = self.shown[rows[0].row()].name
            self._show_detail()

    def _show_detail(self) -> None:
        g = self._gap()
        if not g:
            return
        marks = self.page.kb.marks()
        self.name.setText(g.name)
        n = self.report.postings
        note = getattr(g, "note", "") or ""
        note = "" if note.startswith(STATUS_TEXT["not_on_record"]) else f"\n{note}" if note else ""
        self.facts.setText(f"{self._status(g, marks)}. Asked for by {g.postings} of {n} postings; "
                           f"{g.required} require it, {g.preferred} prefer it.{note}")
        parts = [f"<p><b>{html.escape(e.company)}</b>, {html.escape(e.title)}<br>"
                 f"\"{html.escape(e.sentence)}\"</p>" for e in g.examples[:6]]
        self.examples.setHtml("".join(parts) or "<p>No example sentence was kept.</p>")
        hidden, learning = g.name in marks["no"], g.name in marks["learning"]
        self.no.setText("Put it back" if hidden else "I don't have it")
        self.learning.setText("Not learning it" if learning else "Learning it")

    def _mark(self, which: str) -> None:
        g = self._gap()
        if not g:
            return
        current = self.page.kb.marks()
        on = g.name not in current[which]
        row = self.table.currentRow()
        try:
            self.page.kb.mark(g.name, which if on else "")
        except OSError as e:
            self.page.app.show_message(f"Couldn't save that: {e}")
            return
        if which == "no" and on and not self.hidden.isChecked():
            rest = [x.name for x in self.shown if x.name != g.name]
            self.selected = rest[min(row, len(rest) - 1)] if rest else ""
        self.fill()

    def _have(self) -> None:
        if g := self._gap():
            self.page.add_tab.ask_about(g.name)


class DropZone(QFrame):
    def __init__(self, on_files, choose):
        super().__init__()
        self.on_files = on_files
        self.setProperty("role", "card")
        self.setAcceptDrops(True)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        row = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(label("Drop files here", "strong"))
        words.addWidget(label("PDF, Word, text, LaTeX or a picture, up to 10 MB each", "caption", wrap=True))
        row.addLayout(words, 1)
        self.choose = button("Choose files…", choose)
        row.addWidget(self.choose)
        box.addLayout(row)

    def dragEnterEvent(self, event) -> None:
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()
            set_role(self, "warn")

    def dragLeaveEvent(self, event) -> None:
        set_role(self, "card")

    def dropEvent(self, event) -> None:
        set_role(self, "card")
        event.acceptProposedAction()
        self.on_files([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])


class Choice(QComboBox):
    """A combo box that leaves the mouse wheel to the page around it."""

    def __init__(self, name: str):
        super().__init__()
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event) -> None:
        event.ignore()


class Later(QTimer):
    """Calls `fn` a moment after the last start(), or at once with now()."""

    def __init__(self, parent: QObject, fn, ms: int = 300):
        super().__init__(parent)
        self.fn = fn
        self.setSingleShot(True)
        self.setInterval(ms)
        self.timeout.connect(fn)

    def now(self) -> None:
        if self.isActive():
            self.stop()
            self.fn()


class FactRow(QFrame):
    """One suggested fact, with its tick. `changed(values)` is called with what the user changes."""

    def __init__(self, fact: dict, now: dict, places: list[tuple[str, str]], changed, answers: list[str] = ()):
        super().__init__()
        self.fact = fact
        planned = fact["status"] != "done"
        self.setProperty("role", "card")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 12, 10)
        box.setSpacing(5)
        top = QHBoxLayout()
        self.tick = QCheckBox()
        self.tick.setAccessibleName(f"Save this fact: {fact['text']}")
        self.text = QPlainTextEdit(now["text"])
        self.text.setAccessibleName("The fact, which you can reword")
        self.text.setTabChangesFocus(True)
        self.text.setReadOnly(planned)
        self.text.setFixedHeight(self.text.fontMetrics().lineSpacing() * 2 + 20)
        top.addWidget(self.tick, 0, Qt.AlignTop)
        top.addWidget(self.text, 1)
        box.addLayout(top)

        kind = fact["kind"].capitalize() + (f": {fact['skill']}" if fact["skill"] else "")
        box.addWidget(label("  ·  ".join(x for x in (kind, fact["where"]) if x), "caption", wrap=True))
        if fact["quote"]:
            box.addWidget(label(f"Quoted: \"{fact['quote']}\"", "muted", wrap=True, selectable=True))
        for text in answers:
            box.addWidget(label(text, "muted", wrap=True, selectable=True))
        if fact["check"]:
            box.addWidget(label(f"Check this against the file. {fact['check']} Tick it if it is right.",
                                "strong", wrap=True))
        for entry in [] if planned else fact.get("off_list", []):
            box.addWidget(label(f"Saving this takes it off your \"not experienced\" list ({entry}).",
                                "strong", wrap=True))
        self.why = label("", "strong", wrap=True)
        box.addWidget(self.why)

        row = QHBoxLayout()
        self.part = Choice("What your part was")
        for text, value in PART_TEXT:
            self.part.addItem(text, value)
        self.part.setCurrentIndex(self.part.findData(now["part"]))
        self.unclear = label("Your part isn't clear. Choose it.", "badge-failed")
        self.level = Choice("Proficiency for your skills list")
        self.level.setToolTip(LEVEL_HELP)
        for value in knowledge.LEVELS:
            self.level.addItem(value.capitalize(), value)
        self.level.setCurrentIndex(max(0, self.level.findData(now["proficiency"])))
        self.place = Choice("The job or project it belongs to")
        self.place.addItem("Not part of one of these", "")
        for value, name in places:
            self.place.addItem(name or "New experience", value)
        self.place.setCurrentIndex(max(0, self.place.findData(now["experience"])))
        self.place.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.place.setMinimumContentsLength(8)
        row.addWidget(self.part)
        level_label = label("Skills list as", "muted")
        row.addWidget(level_label)
        row.addWidget(self.level)
        row.addWidget(self.place, 1)
        box.addLayout(row)
        box.addWidget(self.unclear, 0, Qt.AlignLeft)
        for w, shown in ((self.part, True), (level_label, fact["kind"] == "skill"),
                         (self.level, fact["kind"] == "skill"), (self.place, bool(places)), (self.unclear, True)):
            w.setVisible(shown and not planned)

        self.show_state(now)
        self.tick.toggled.connect(lambda on: changed({"tick": on}))
        self.part.currentIndexChanged.connect(lambda _: changed({"part": self.part.currentData()}))
        self.level.currentIndexChanged.connect(lambda _: changed({"proficiency": self.level.currentData()}))
        self.place.currentIndexChanged.connect(lambda _: changed({"experience": self.place.currentData()}))
        self.text.textChanged.connect(lambda: changed({"text": self.text.toPlainText()}))

    def show_state(self, now: dict) -> None:
        """What an answer or a choice elsewhere on the page changes here."""
        self.tick.blockSignals(True)
        self.tick.setEnabled(not now["block"])
        self.tick.setChecked(now["tick"])
        self.tick.blockSignals(False)
        self.why.setText(BLOCK_TEXT.get(now["block"], ""))
        self.why.setVisible(bool(now["block"]))
        if self.fact["status"] != "done":
            return
        self.unclear.setVisible(now["tick"] and self.part.currentData() == "unclear")
        team = self.part.currentData() == "team"      # shared work is "familiar" by the taxonomy
        if team:
            self.level.setCurrentIndex(self.level.findData("familiar"))
        self.level.setEnabled(not team)


class ExperienceCard(QFrame):
    """The heading a group of facts is saved under: what it was, where and when."""

    def __init__(self, e: dict, changed):
        super().__init__()
        self.setProperty("role", "card")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 12, 10)
        box.setSpacing(5)
        top = QHBoxLayout()
        self.type = Choice("What kind of experience this is")
        for value in knowledge.TYPES:
            self.type.addItem(TYPE_TEXT[value], value)
        self.type.setCurrentIndex(self.type.findData(e["type"]))
        self.type.currentIndexChanged.connect(lambda _: changed({"type": self.type.currentData()}))
        top.addWidget(self.type)
        self.edits = {}
        top.addWidget(self._edit("name", "Name, such as Barista, Corner Cafe", e, changed), 1)
        box.addLayout(top)
        row = QHBoxLayout()
        for key, hint in (("role", "Your role"), ("organization", "Employer, club or school"), ("dates", "Dates")):
            row.addWidget(self._edit(key, hint, e, changed), 1)
        box.addLayout(row)
        if e["quote"]:
            box.addWidget(label(f"Quoted: \"{e['quote']}\"", "muted", wrap=True, selectable=True))
        if e["check"]:
            box.addWidget(label(f"Check this against the file. {e['check']}", "strong", wrap=True))

    def _edit(self, key: str, hint: str, e: dict, changed) -> QLineEdit:
        edit = self.edits[key] = QLineEdit(e[key])
        edit.setCursorPosition(0)
        edit.setPlaceholderText(hint)
        edit.setAccessibleName(hint)
        edit.setToolTip(hint)
        if key == "name":
            edit.setStyleSheet("font-weight: 600;")
        edit.textChanged.connect(lambda text: changed({key: text}))
        return edit


class ReviewView(QWidget):
    """Conflicts, facts and questions of one or more things that were read. Everything the user does here is
    kept on disk as they go; nothing reaches the knowledge base until something calls kb.save_reviewed()."""
    changed = Signal()

    def __init__(self, page, parts=("conflicts", "facts", "questions")):
        super().__init__()
        self.page, self.kb, self.parts = page, page.kb, parts
        self.items: list = []
        self.all: list = []                                    # every item, with ours in place of the stored ones
        self.states: dict[str, dict] = {}
        self.rows: list[FactRow] = []
        self.picks: dict[tuple[str, str], QButtonGroup] = {}
        self.answers: dict[tuple[str, str], QLineEdit] = {}
        self.unknown: dict[tuple[str, str], QCheckBox] = {}
        self.cards_of: dict[tuple[str, str], ExperienceCard] = {}
        self._dirty: set[str] = set()
        self._known: dict[str, str] = {}
        self._later = Later(self, self._write)
        inner = QWidget()
        self.cards = QVBoxLayout(inner)
        self.cards.setContentsMargins(0, 0, 6, 0)
        self.cards.setSpacing(8)
        self.scroll = scroller(inner)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.scroll)

    # ----- the draft -----

    def flush(self) -> None:
        self._later.now()

    def _write(self) -> None:
        for item in [i for i in self.items if i.id in self._dirty]:
            try:
                self.kb.keep(item)
                self._dirty.discard(item.id)
            except knowledge.KnowledgeError:                   # deleted meanwhile
                self._dirty.discard(item.id)
            except OSError as e:
                self.page.app.show_message(f"Couldn't keep your changes: {e}")

    def hideEvent(self, event) -> None:
        self.flush()
        super().hideEvent(event)

    def _set(self, item, kind: str, key: str, value) -> None:
        d = item.draft.setdefault(kind, {})
        if isinstance(value, dict):
            d.setdefault(key, {}).update(value)
        else:
            d[key] = value
        self._touched(item)

    def _touched(self, item) -> None:
        self._dirty.add(item.id)
        self._later.start()
        self.sync()

    def sync(self) -> None:
        self.states = {i.id: self.kb.state(i, self.all, self._known) for i in self.items}
        for row in self.rows:
            row.show_state(self.states[row.item.id]["facts"][row.fact["id"]])
        self.changed.emit()

    # ----- building it -----

    def show_items(self, items: list, keep_place: bool = False) -> None:
        self.flush()
        self.items = items
        mine = {i.id: i for i in items}
        self.all = [mine.get(i.id, i) for i in self.kb.items()]
        self._known = self.kb.known()
        self.build(keep_place)

    def build(self, keep_place: bool = False) -> None:
        at = self.scroll.verticalScrollBar().value()
        self.states = {i.id: self.kb.state(i, self.all, self._known) for i in self.items}
        clear_layout(self.cards)
        self.rows, self.picks, self.answers, self.unknown, self.cards_of = [], {}, {}, {}, {}
        for item in self.items:
            before = self.cards.count()
            if "conflicts" in self.parts:
                self._conflicts(item)
            if "facts" in self.parts:
                self._facts(item)
            if "questions" in self.parts:
                self._questions(item)
            if self.cards.count() > before and self.parts != ("conflicts", "facts", "questions"):
                self.cards.insertWidget(before, label(f"From {item.name}", "heading", wrap=True))
        self.cards.addStretch(1)
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(at if keep_place else 0))
        self.changed.emit()

    def _conflicts(self, item) -> None:
        st = self.states[item.id]
        for c in st["conflicts"]:
            frame, box = card("warn")
            other = bool(c.get("old_item"))
            box.addWidget(label(f"{'Two of your documents differ' if other else 'This differs from what is on file'}"
                                f"{': ' + c['about'] if c['about'] else ''}. Which is right?", "strong", wrap=True))
            typed = self.kb.typed(c)
            place = "You typed" if typed else f"{'In' if other else 'On file,'} {c['old_file'].rsplit('/', 1)[-1]}"
            box.addWidget(label(f"{place}: \"{c['old_quote']}\"", "", wrap=True, selectable=True))
            box.addWidget(label(f"In {item.name}: \"{c['new_quote'] or c['new_text']}\"", "", wrap=True, selectable=True))
            row = QHBoxLayout()
            group = QButtonGroup(frame)
            for value, text in (("old", "Keep what I typed" if typed else f"{c['old_file']} is right" if other
                                 else "Keep what is on file"),
                                ("new", f"{item.name} is right" if other else "Use the new one")):
                radio = QRadioButton(text)
                radio.setProperty("value", value)
                radio.setChecked(st["picks"].get(c["id"]) == value)
                radio.toggled.connect(lambda on, cid=c["id"], v=value: on and self._set(item, "conflicts", cid, v))
                group.addButton(radio)
                row.addWidget(radio)
            row.addStretch(1)
            box.addLayout(row)
            if typed:
                box.addWidget(label("If the new one is right, correct it in Set up, Basics. This then goes away.",
                                    "muted", wrap=True))
            self.picks[item.id, c["id"]] = group
            self.cards.addWidget(frame)

    def _facts(self, item) -> None:
        p, st = item.proposal, self.states[item.id]
        places = [(e["id"], e["name"]) for e in st["experiences"].values()]
        said = {}
        for q in p["questions"]:
            if q.get("fact_id"):
                answer = st["answers"][q["id"]] or ("I don't know" if q["id"] in st["unknown"] else "not answered")
                said.setdefault(q["fact_id"], []).append(f"You were asked: {q['question']} Your answer: {answer}")
        for eid, _ in [*places, ("", "")]:
            facts = [f for f in p["facts"] if st["facts"][f["id"]]["experience"] == eid]
            if eid:
                head = ExperienceCard(st["experiences"][eid],
                                      lambda v, eid=eid: self._set(item, "experiences", eid, v))
                self.cards_of[item.id, eid] = head
                self.cards.addWidget(head)
                if not facts:
                    self.cards.addWidget(label("Nothing is under this yet. Use the list on a fact to move it here.",
                                               "muted", wrap=True))
            elif facts and places:
                self.cards.addWidget(label("Not part of one job or project", "strong", wrap=True))
            for f in facts:
                row = FactRow(f, st["facts"][f["id"]], places, lambda v, fid=f["id"]: self._fact(item, fid, v),
                              said.get(f["id"], []))
                row.item = item
                self.rows.append(row)
                if eid:
                    holder = QHBoxLayout()
                    holder.setContentsMargins(22, 0, 0, 0)
                    holder.addWidget(row)
                    self.cards.addLayout(holder)
                else:
                    self.cards.addWidget(row)
        if p["facts"]:
            row = QHBoxLayout()
            row.addWidget(button("Add an experience", lambda: self._add_experience(item),
                                 tip="When facts of two jobs or projects ended up under one"))
            row.addStretch(1)
            self.cards.addLayout(row)
        if p["left_out"]:
            n = len(p["left_out"])
            out = label(f"{n} suggestion{'s were' if n != 1 else ' was'} left out because the file doesn't back "
                        f"{'them' if n != 1 else 'it'} up.", "caption", wrap=True)
            out.setToolTip(tip("\n".join(p["left_out"])))
            self.cards.addWidget(out)

    def _fact(self, item, fid: str, values: dict) -> None:
        self._set(item, "facts", fid, values)
        if "experience" in values:                             # it moves to another heading
            QTimer.singleShot(0, lambda: self.build(keep_place=True))

    def _add_experience(self, item) -> None:
        n = 1
        while f"n{n}" in item.draft.get("experiences", {}):
            n += 1
        self._set(item, "experiences", f"n{n}", {"name": "", "type": "other"})
        QTimer.singleShot(0, lambda: self.build(keep_place=True))

    def _questions(self, item) -> None:
        later = item.state == "saved"
        asked = self.kb.open_questions(item) if later else item.proposal["questions"]
        if not asked:
            return
        frame, box = card()
        if len(self.parts) > 1:
            box.addWidget(label("Only you know these (optional)", "strong"))
        texts = {f["id"]: f["text"] for f in item.proposal["facts"]}
        for q in asked:
            key = (item.id, q["id"])
            box.addWidget(label(q["question"], "strong" if self.parts == ("questions",) else "", wrap=True))
            about = f"About: {texts[q['fact_id']]}" if q.get("fact_id") in texts else ""
            if q.get("needed") and not later:
                about += " Without an answer this stays out."
            if about or q["why"]:
                box.addWidget(label(about or q["why"], "caption", wrap=True))
            row = QHBoxLayout()
            edit = QLineEdit(item.draft.get("answers", {}).get(q["id"], ""))
            edit.setAccessibleName(q["question"])
            edit.setPlaceholderText("Your answer, or leave it empty to skip it")
            edit.setToolTip(tip(q["why"]))
            edit.textChanged.connect(lambda text, qid=q["id"]: self._set(item, "answers", qid, text))
            row.addWidget(edit, 1)
            if later:
                row.addWidget(button("Save answer", lambda qid=q["id"], e=edit: e.text().strip()
                                     and self.page.answer_later(item, qid, e.text())))
                row.addWidget(button("I don't know", lambda qid=q["id"]: self.page.answer_later(item, qid, "")))
            else:
                box_ = self.unknown[key] = QCheckBox("I don't know")
                box_.setChecked(q["id"] in item.draft.get("unknown", []))
                box_.toggled.connect(lambda on, qid=q["id"]: self._dont_know(item, qid, on))
                row.addWidget(box_)
            box.addLayout(row)
            box.addSpacing(4)
            self.answers[key] = edit
        self.cards.addWidget(frame)

    def _dont_know(self, item, qid: str, on: bool) -> None:
        rest = [q for q in item.draft.get("unknown", []) if q != qid]
        item.draft["unknown"] = rest + [qid] if on else rest
        if on:
            self.answers[item.id, qid].clear()
        self._touched(item)


class AddTab(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.items: list = []
        self.reading: dict[str, str] = {}          # item id -> name, queued or being read
        self.prefill = self.gap = ""
        self.reviewing = None                      # the Item on the review screen
        self.saving = False
        self._later = Later(self, self._keep_note)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 10, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        self.stack.addWidget(self._form())
        self.stack.addWidget(self._review())
        kept = page.kb.draft("add_note", {})
        self.about.setText(kept.get("about", ""))
        self.note.setPlainText(kept.get("text", ""))
        self.note.textChanged.connect(self._later.start)
        self.about.textChanged.connect(self._later.start)

    @property
    def rows(self) -> list[FactRow]:
        return self.view.rows

    @property
    def picks(self) -> dict[str, QButtonGroup]:
        return {cid: group for (_, cid), group in self.view.picks.items()}

    @property
    def answers(self) -> dict[str, QLineEdit]:
        return {qid: edit for (_, qid), edit in self.view.answers.items()}

    def _keep_note(self) -> None:
        text, about = self.note.toPlainText(), self.about.text()
        untouched = not text.strip() or text.strip() == self.prefill.strip()
        self.page.keep_draft("add_note", None if untouched and not about else
                             {"text": "" if untouched else text, "about": about})

    def hideEvent(self, event) -> None:
        self._later.now()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.reviewing and self.stack.currentIndex() == 1 and not self.saving:
            self._show_review(self.reviewing.id)       # Set up may have changed it meanwhile

    def _form(self) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(6)
        self.drop = DropZone(self.add_files, self._choose)
        left.addWidget(self.drop)
        about_label = label("What is this, and what did you do yourself? (optional)", "strong", wrap=True)
        self.about = QLineEdit()
        self.about.setPlaceholderText("Team report from my robotics club; I wrote the motor code")
        about_label.setBuddy(self.about)
        left.addWidget(about_label)
        left.addWidget(self.about)
        left.addSpacing(6)
        self.note_label = label("Or type a note", "strong", wrap=True)
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("Your note")
        self.note.setTabChangesFocus(True)
        self.note.setPlaceholderText("What you did, where, with which tools, and your own part in it")
        self.note_label.setBuddy(self.note)
        left.addWidget(self.note_label)
        left.addWidget(self.note, 1)
        send = QHBoxLayout()
        send.addWidget(label("Claude reads it once. You review what it found before anything is saved.",
                             "caption", wrap=True), 1)
        self.add_note = button("Add note", self._add_note, primary=True, tip="Ctrl+Enter")
        send.addWidget(self.add_note)
        left.addLayout(send)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(label("Added before", "heading"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["What", "Added", "State"])
        self.table.setAccessibleName("What you added before")
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setTabKeyNavigation(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setColumnWidth(1, 112)
        self.table.setColumnWidth(2, 162)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.table.itemActivated.connect(lambda _: self._primary())
        right.addWidget(self.table, 1)
        self.result = label("", "", wrap=True, selectable=True)
        right.addWidget(self.result)
        busy = QHBoxLayout()
        self.progress = label("", "muted", wrap=True)
        self.stop = button("Stop", self.page.stop_reading)
        busy.addWidget(self.progress, 1)
        busy.addWidget(self.stop)
        right.addLayout(busy)
        actions = QHBoxLayout()
        self.review_button = button("Review", self._open_review, primary=True)
        self.read_button = button("Read it", self._read, tip="Have Claude read this one (again)")
        self.undo_button = button("Undo", self._undo, tip="Put the knowledge base back as it was before")
        self.open_button = button("Open file", self._open)
        for b in (self.review_button, self.read_button, self.undo_button, self.open_button):
            actions.addWidget(b)
        actions.addStretch(1)
        right.addLayout(actions)

        row.addLayout(left, 4)
        row.addLayout(right, 5)
        self.progress.hide()
        self.stop.hide()
        self.result.hide()
        return w

    def _review(self) -> QWidget:
        w = QWidget()
        box = QVBoxLayout(w)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.review_title = label("", "heading", wrap=True)
        self.review_sub = label("Tick what is right and reword it if you like. Nothing is saved until you "
                                "press Save.", "muted", wrap=True)
        box.addWidget(self.review_title)
        box.addWidget(self.review_sub)
        self.view = ReviewView(self.page)
        self.view.changed.connect(self._blocked)
        box.addWidget(self.view, 1)
        foot = QHBoxLayout()
        self.back = button("Back", self._back, tip="Keep it for later (Esc)")
        self.blocker = label("", "muted", wrap=True)
        self.save = button("Save to knowledge base", self._save, primary=True)
        foot.addWidget(self.back)
        foot.addWidget(self.blocker, 1)
        foot.addWidget(self.save)
        box.addLayout(foot)
        return w

    # ----- adding -----

    def ask_about(self, skill: str) -> None:
        """From a gap's "I have this"."""
        self.page.kb.mark(skill, "")
        self.page.tabs.setCurrentWidget(self)
        self.stack.setCurrentIndex(0)
        self.prefill, self.gap = f"{skill}: ", skill
        self.note_label.setText(f"Where and how did you use {skill}? What did you do yourself?")
        self.note.setPlainText(self.prefill)
        self.note.moveCursor(QTextCursor.End)
        self.note.setFocus()

    def _choose(self) -> None:
        kinds = " ".join(f"*{s}" for s in knowledge.SUPPORTED)
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to add", "", f"Documents and pictures ({kinds})")
        if paths:
            self.add_files(paths)

    def add_files(self, paths: list[str], about: str | None = None) -> None:
        if about is None:
            about = self.about.text()
            self.about.clear()
        for path in paths:
            self.page.quick.run(lambda p=path: self.page.kb.add(p, about), self._added)

    def _add_note(self) -> None:
        text, about = self.note.toPlainText(), self.about.text()
        if self.prefill and text.strip() == self.prefill.strip():
            self.page.app.show_message("Say where and how you used it first.")
            return
        self.add_note.setEnabled(False)
        gap = self.gap if self.prefill and text.strip().startswith(self.prefill.strip()) else ""
        self.page.quick.run(lambda: self.page.kb.add_note(text, about, gap), self._note_added)

    def _note_added(self, item, error) -> None:
        self.add_note.setEnabled(True)
        if not error:
            self.note.clear()
            self.about.clear()
            self.prefill = ""
            self.note_label.setText("Or type a note")
        self._added(item, error)

    def _added(self, item, error) -> None:
        if error:
            self.page.app.show_message(str(error))
            return
        if item.again and item.state in ("review", "saved"):
            self._say(f"You added this before: {item.name}. It is in the list.")
            self.reload(select=item.id)
            return
        self.read(item)

    def read(self, item) -> None:
        if item.id in self.reading:
            return
        self.reading[item.id] = item.name
        stop = self.page.stop_event
        self.page.slow.run(lambda: self.page.kb.propose(item.id, stop),
                           lambda result, error, i=item.id: self._read_done(i, result, error))
        self.result.hide()
        self.reload(select=item.id)

    def _read_done(self, item_id: str, item, error) -> None:
        name = self.reading.pop(item_id, "it")
        if isinstance(error, claude.Stopped):
            self._say(f"Stopped. {name} is in the list; press Read it to try again.")
        elif error:
            self.page.app.show_message(str(error))
        elif item.state == "empty":
            self._say(f"Nothing new was found in {name}.")
        else:
            n = len(item.proposal["facts"])
            self._say(f"{name}: {n} fact{'s' if n != 1 else ''} to review. Nothing is saved yet.")
        self.reload(select=item_id)

    def _say(self, text: str) -> None:
        self.result.setText(text)
        self.result.show()
        self.page.said.emit(text)

    # ----- the list -----

    def reload(self, select: str = "") -> None:
        keep = select or (self.current().id if self.current() else "")
        try:
            self.items = self.page.kb.items()
        except (OSError, ValueError) as e:
            self.page.app.show_message(f"Couldn't read what you added before: {e}")
            return
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            state = "Reading…" if item.id in self.reading or item.id in self.page.kb.reading else STATE_TEXT.get(item.state, item.state)
            if item.error and item.id not in self.reading:
                state = "Couldn't be read"
            for column, text in enumerate((item.name, when(item.added), state)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(tip(item.error or item.about or item.name if column != 1 else item.added))
                self.table.setItem(row, column, cell)
        ids = [i.id for i in self.items]
        if ids:
            self.table.selectRow(ids.index(keep) if keep in ids else 0)
        self.table.blockSignals(False)
        names = list(self.reading.values())
        self.progress.setText(f"Reading {names[0]}. This takes a minute or two."
                              + (f" {len(names) - 1} more waiting." if len(names) > 1 else "") if names else "")
        self.progress.setVisible(bool(names))
        self.stop.setVisible(bool(names))
        self._buttons()
        self.page.changed.emit()

    def current(self):
        rows = self.table.selectionModel().selectedRows()
        return self.items[rows[0].row()] if rows and rows[0].row() < len(self.items) else None

    def _buttons(self) -> None:
        item = self.current()
        idle = bool(item) and item.id not in self.reading
        self.review_button.setEnabled(idle and item.state in knowledge.REVIEWABLE and bool(item.proposal))
        self.read_button.setEnabled(idle and item.state != "saved")
        self.undo_button.setEnabled(idle and item.state == "saved")
        self.open_button.setEnabled(bool(item))

    def _primary(self) -> None:
        if self.review_button.isEnabled():
            self._open_review()

    def _read(self) -> None:
        if item := self.current():
            self.read(item)

    def _open(self) -> None:
        if item := self.current():
            self.page.app.open_file(str(self.page.kb.kit / knowledge.PAPERS / item.stored))

    def _undo(self) -> None:
        item = self.current()
        if not item or not self.page.app.confirm(
                "Undo this?", f"The knowledge base goes back to how it was before \"{item.name}\" was saved. "
                              "The original stays in the list.", "Undo"):
            return
        self.undo_button.setEnabled(False)
        self.page.quick.run(lambda: self.page.kb.undo(item.id), lambda r, e: self._finished(item.id, r, e))

    def _finished(self, item_id: str, lines, error) -> None:
        """After save or undo."""
        self.saving = False
        if error:
            self.page.app.show_message(str(error))
            self._blocked()
        else:
            self.stack.setCurrentIndex(0)
            self.reviewing = None
            self._say("\n".join(lines))
            self.page.gaps_stale()
        self.reload(select=item_id)

    # ----- reviewing -----

    def _open_review(self) -> None:
        item = self.current()
        if item and item.proposal:
            self._show_review(item.id)
            (self.rows[0].tick if self.rows else self.back).setFocus()

    def _show_review(self, item_id: str) -> None:
        self.view.flush()
        try:
            item = self.page.kb.item(item_id)
        except knowledge.KnowledgeError:
            item = None
        if not item or item.state not in knowledge.REVIEWABLE or not item.proposal:
            self._back()
            return
        self.reviewing = item
        self.review_title.setText(f"Review: {item.proposal['title']}")
        self.view.show_items([item])
        self.stack.setCurrentIndex(1)
        self._blocked()

    def _blocked(self) -> None:
        """Enable Save only when everything ticked can be saved, and say why not."""
        item = self.reviewing
        if not item or item.id not in self.view.states:
            return
        why = self.page.kb.blocker(item, self.view.states[item.id])
        self.blocker.setText(why)
        self.save.setEnabled(not why and not self.saving)

    def _save(self) -> None:
        if not self.save.isEnabled():
            return
        item = self.reviewing
        self.view.flush()
        self.saving = True
        self.save.setEnabled(False)
        self.page.quick.run(lambda: self.page.kb.save_reviewed(item.id),
                            lambda r, e: self._finished(item.id, r, e))

    def _back(self) -> None:
        self.view.flush()
        self.reviewing = None
        self.stack.setCurrentIndex(0)
        self.table.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.stack.currentIndex() == 1:
            self._back()
        elif (event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier
              and self.note.hasFocus()):
            self._add_note()
        else:
            super().keyPressEvent(event)


class ProfilePage(QWidget):
    changed = Signal()          # the list of what was added is different
    said = Signal(str)          # what a reading or a save led to

    def __init__(self, app):
        super().__init__()
        self.app = app
        engine = app.engine
        self.kb = getattr(engine, "knowledge", None) or knowledge.Knowledge(
            engine.settings, busy=lambda: bool(engine.status().get("building")))
        self.analyze = getattr(engine, "analyze_gaps", None) or self._analyze
        self.quick = Worker("profile-files", self)     # copying, saving, undo
        self.slow = Worker("profile-reading", self)    # Claude, one file at a time
        self.counting = Worker("profile-gaps", self)
        self.stop_event = threading.Event()
        self._gap_stamp = self._files = None
        self._gap_running = False
        self._looked = 0.0

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        box.addWidget(label("Your profile", "title"))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.gaps_tab = GapsTab(self)
        self.add_tab = AddTab(self)
        self.tabs.addTab(self.gaps_tab, "Skill gaps")
        self.tabs.addTab(self.add_tab, "Add information")
        box.addWidget(self.tabs, 1)
        self.add_tab.reload()
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    # ----- what the window calls -----

    def count(self, data) -> int:
        return sum(1 for i in self.add_tab.items if i.state == "review")

    def select(self, key: str) -> None:
        pass

    def refresh(self, data, visible: bool = True) -> None:
        if not visible or self._gap_running or time.monotonic() - self._looked < 1.0:
            return
        self._looked = time.monotonic()
        self._catch_up()
        stamp = gaps.stamp(self.kb.kit, data.jobs)
        if stamp != self._gap_stamp:
            self._gap_stamp = stamp
            self._gap_running = True
            jobs = list(data.jobs)
            self.counting.run(lambda: self.analyze(jobs), self._gaps_done)

    def _catch_up(self) -> None:
        """Show what was added, saved or marked outside this page."""
        now = []
        for name in ("knowledge.json", "gaps.json"):
            try:
                now.append((self.kb.root / name).stat().st_mtime_ns)
            except OSError:
                now.append(0)
        now.append(frozenset(self.kb.reading))
        if now != self._files and self.add_tab.stack.currentIndex() == 0:
            self._files = now
            self.add_tab.reload()
            self.gaps_tab.fill()

    def keep_draft(self, name: str, value) -> None:
        try:
            self.kb.set_draft(name, value)
        except OSError as e:
            self.app.show_message(f"Couldn't keep what you typed: {e}")

    def answer_later(self, item, qid: str, text: str) -> None:
        """A question skipped earlier, answered from a ReviewView."""
        def done(_, error) -> None:
            if error:
                self.app.show_message(str(error))
            self.add_tab.reload()
        self.quick.run(lambda: self.kb.answer_later(item.id, qid, text), done)

    # ----- gaps -----

    def _analyze(self, jobs):
        settings = self.app.engine.settings
        return gaps.analyze(settings, gaps.collect(settings, jobs))

    def _gaps_done(self, report, error) -> None:
        self._gap_running = False
        if isinstance(error, ImportError):
            self.gaps_tab.say("Skill gaps aren't available yet", "The part that reads the postings is missing.")
        elif error:
            self.gaps_tab.say("The postings couldn't be read", str(error)[:300])
        else:
            self.gaps_tab.show_report(report)

    def gaps_stale(self) -> None:
        self._gap_stamp, self._looked = None, 0.0

    # ----- stopping -----

    def stop_reading(self) -> None:
        self.stop_event.set()
        self.stop_event = threading.Event()

    def wait(self) -> None:
        """Until the background work is done (tests and screenshots)."""
        for _ in range(3):
            for worker in (self.quick, self.slow, self.counting):
                worker.wait()
            QApplication.processEvents()

    def shutdown(self) -> None:
        self.stop_event.set()                       # kills a running Claude reading
        for worker in (self.quick, self.slow, self.counting):
            worker.close()
