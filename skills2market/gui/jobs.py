"""The Jobs and Applied pages: listings in one table, with what can be done to the ones picked."""
from __future__ import annotations

import html

from collections import Counter
from functools import lru_cache

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView,
                               QLineEdit, QMenu, QPlainTextEdit, QSplitter, QStackedWidget, QTableView, QTextBrowser, QVBoxLayout, QWidget,
                               QWidgetAction)

from skills2market import platforms
from skills2market.gui import theme
from skills2market.gui.common import EmptyState, button, label, number, stage_line, stage_text, when
from skills2market.sources.enrich import is_full
from skills2market.store import REGENERATE_STAGES, STAGES

# action (the engine method): (button text, stages the engine accepts it in)
ACTIONS = {
    "create": ("Create documents", {"found"}),
    "regenerate": ("Regenerate documents", REGENERATE_STAGES),      # and only when its questions are finished
    "mark_applied": ("I already applied", set(STAGES) - {"handed_off"}),
    "skip": ("Skip", set(STAGES) - {"handed_off", "skipped", "closed"}),
    "retry": ("Try again", {"failed", "needs_you"}),
    "stop_job": ("Stop", {"queued", "building"}),
    "requeue_found": ("Put back", {"skipped", "handed_off", "closed"}),
}
APPLIED = {"handed_off"}                         # these leave Jobs and go on the Applied page

FILTERS = [
    ("All jobs", None),
    ("New matches", {"found"}),
    ("Documents ready", {"ready"}),
    ("In progress", {"queued", "building"}),
    ("Waiting for you", {"needs_you"}),
    ("Skipped or closed", {"skipped", "closed"}),
    ("Went wrong", {"failed"}),
]
COLUMNS = ["", "Company", "Title", "Platform", "Location", "Fit", "Score", "Stage", "Note"]
TICK, COMPANY, TITLE, PLATFORM, LOCATION, FIT, SCORE, STAGE, NOTE = range(9)
SORT_ROLE = Qt.UserRole + 1


@lru_cache(maxsize=None)
def platform_icon(platform: str) -> QIcon:
    return QIcon(str(platforms.icon(platform)))


def row_of(rec) -> tuple:
    d = rec.listing
    return (rec.key, d.get("company", ""), d.get("title", ""), platforms.of(d), d.get("location", ""), d.get("fit"),
            rec.score, rec.stage, " ".join((rec.note or rec.check or "").split()))


class JobsModel(QAbstractTableModel):
    """Rows are plain tuples, so only what changed is redrawn."""

    def __init__(self):
        super().__init__()
        self.rows: list[tuple] = []
        self.index_of: dict[str, int] = {}
        self.ticked: set[str] = set()
        self.icons_only = False               # a small window shows the platform's badge without its name

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return "" if section == PLATFORM and self.icons_only else COLUMNS[section]
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return f | Qt.ItemIsUserCheckable if index.column() == TICK else f

    def data(self, index, role=Qt.DisplayRole):
        row, col = self.rows[index.row()], index.column()
        key = row[0]
        if col == TICK:
            if role == Qt.CheckStateRole:
                return Qt.Checked if key in self.ticked else Qt.Unchecked
            if role == Qt.AccessibleTextRole:
                return f"Tick {row[COMPANY]} {row[TITLE]}"
            return (key in self.ticked) if role == SORT_ROLE else None
        value = row[col]
        if col == PLATFORM:
            if role == Qt.DecorationRole:
                return platform_icon(value)
            if role == Qt.DisplayRole:
                return None if self.icons_only else platforms.name(value)
            if role in (Qt.ToolTipRole, Qt.AccessibleTextRole):
                return platforms.name(value)
            return platforms.name(value).lower() if role == SORT_ROLE else None
        if role == Qt.DisplayRole:
            if col in (FIT, SCORE):
                return number(value)
            return stage_text(value) if col == STAGE else value
        if role == SORT_ROLE:
            if col in (FIT, SCORE):
                return -1.0 if value is None else float(value)
            if col == STAGE:
                return STAGES.index(value) if value in STAGES else len(STAGES)
            return str(value).lower()
        if role == Qt.ToolTipRole and value and col in (COMPANY, TITLE, LOCATION, NOTE):
            return f"<qt>{html.escape(str(value))}</qt>"
        if role == Qt.TextAlignmentRole and col in (FIT, SCORE):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def set_icons_only(self, on: bool) -> None:
        self.icons_only = on
        if self.rows:
            self.dataChanged.emit(self.index(0, PLATFORM), self.index(len(self.rows) - 1, PLATFORM))

    def setData(self, index, value, role=Qt.EditRole) -> bool:
        if index.column() != TICK or role != Qt.CheckStateRole:
            return False
        self.tick([self.rows[index.row()][0]], Qt.CheckState(value) == Qt.Checked)
        return True

    def tick(self, keys, on: bool) -> None:
        self.ticked = self.ticked | set(keys) if on else self.ticked - set(keys)
        if self.rows:
            self.dataChanged.emit(self.index(0, TICK), self.index(len(self.rows) - 1, TICK),
                                  [Qt.CheckStateRole])

    def update(self, records) -> None:
        new = {r.key: row_of(r) for r in records}
        gone = [i for i, row in enumerate(self.rows) if row[0] not in new]
        for i in reversed(gone):
            self.beginRemoveRows(QModelIndex(), i, i)
            del self.rows[i]
            self.endRemoveRows()
        if gone:
            self.index_of = {row[0]: i for i, row in enumerate(self.rows)}
            self.ticked &= set(new)
        for i, row in enumerate(self.rows):
            if new[row[0]] != row:
                self.rows[i] = new[row[0]]
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNS) - 1))
        added = [row for key, row in new.items() if key not in self.index_of]
        if added:
            start = len(self.rows)
            self.beginInsertRows(QModelIndex(), start, start + len(added) - 1)
            self.rows.extend(added)
            self.index_of.update({row[0]: start + i for i, row in enumerate(added)})
            self.endInsertRows()


class JobsFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.words: list[str] = []
        self.stages: set | None = None
        self.platforms: set[str] = set()       # empty = every platform
        self.setSortRole(SORT_ROLE)

    def set_filter(self, text: str, stages: set | None, chosen: set[str]) -> None:
        self.beginFilterChange()
        self.words, self.stages, self.platforms = text.lower().split(), stages, set(chosen)
        self.endFilterChange()

    def filterAcceptsRow(self, row, parent) -> bool:
        data = self.sourceModel().rows[row]
        if self.stages and data[STAGE] not in self.stages:
            return False
        if self.platforms and data[PLATFORM] not in self.platforms:
            return False
        if not self.words:
            return True
        hay = " ".join([data[COMPANY], data[TITLE], data[LOCATION], data[NOTE],
                        platforms.name(data[PLATFORM]), stage_text(data[STAGE])]).lower()
        return all(w in hay for w in self.words)


class Table(QTableView):
    def keyPressEvent(self, event) -> None:
        """Space ticks every highlighted row, not only the current cell."""
        if event.key() == Qt.Key_Space and self.selectionModel().selectedRows():
            model = self.model().sourceModel()
            keys = [model.rows[self.model().mapToSource(i).row()][0]
                    for i in self.selectionModel().selectedRows()]
            model.tick(keys, not set(keys) <= model.ticked)
            return
        super().keyPressEvent(event)


class PasteDialog(QDialog):
    """Where to paste a posting whose site doesn't let the app read it."""

    def __init__(self, app, rec, text: str = ""):
        super().__init__(app)
        self.setWindowTitle(f"Job description: {rec.listing.get('company', '')}")
        self.resize(640, 520)
        box = QVBoxLayout(self)
        box.addWidget(label(rec.listing.get("title", ""), "heading", wrap=True))
        box.addWidget(label("Open the listing, select everything from the job title to the end of the posting, "
                            "copy it and paste it here.", "muted", wrap=True))
        self.text = QPlainTextEdit(text)
        self.text.setAccessibleName("Job description")
        self.text.setPlaceholderText("Paste the whole posting")
        box.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.addWidget(button("Open listing", lambda: app.open_url(rec.listing.get("url", ""))))
        row.addStretch(1)
        row.addWidget(button("Cancel", self.reject))
        self.save = button("Create documents", self.accept, primary=True)
        row.addWidget(self.save)
        box.addLayout(row)
        self.text.textChanged.connect(self._check)
        self._check()

    def _check(self) -> None:
        self.save.setEnabled(is_full(self.text.toPlainText()))


class JobsPage(QWidget):
    """What hasn't been applied to yet, or with `applied`, what has."""

    def __init__(self, app, applied: bool = False):
        super().__init__()
        self.app = app
        self.applied = applied
        self.actions = {n: a for n, a in ACTIONS.items() if not applied or n == "requeue_found"}
        self.model = JobsModel()
        self.proxy = JobsFilter()
        self.proxy.setSourceModel(self.model)
        self._detail_stamp = None

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Applied" if applied else "Jobs", "title"))
        head.addSpacing(14)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search company, title, platform, location or note  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search roles you applied to" if applied else "Search jobs")
        self.filter = QComboBox()
        self.filter.setAccessibleName("Show")
        for name, _ in FILTERS:
            self.filter.addItem(name)
        self.filter.setMinimumWidth(180)
        self.platforms: set[str] = set()       # the ticked ones; none ticked shows every platform
        self.platform_button = button("Platform: all")
        self.platform_button.setAccessibleName("Filter by application platform")
        self.platform_menu = QMenu(self.platform_button)
        self.platform_menu.aboutToShow.connect(self._fill_platforms)
        self.platform_button.setMenu(self.platform_menu)
        head.addWidget(self.search, 1)
        head.addWidget(self.platform_button)
        head.addWidget(self.filter)
        self.filter.setHidden(applied)
        box.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.buttons = {}
        in_menu = () if applied else ("regenerate", "stop_job", "requeue_found")
        for name, (text, _) in self.actions.items():
            if name in in_menu:
                continue
            self.buttons[name] = button(text, lambda n=name: self.run(n), primary=name == "create")
            bar.addWidget(self.buttons[name])
        more = button("More")
        menu = QMenu(more)
        for name in in_menu:
            self.buttons[name] = menu.addAction(ACTIONS[name][0], lambda n=name: self.run(n))
        more.setMenu(menu)
        more.setHidden(applied)
        bar.addWidget(more)
        bar.addStretch(1)
        self.selection_label = label("", "muted")
        bar.addWidget(self.selection_label)
        self.tick_all = button("Tick all shown", self._tick_all,
                               tip="Then press Put back" if applied else
                               "Then press I already applied, Skip or another action")
        self.clear_ticks = button("Clear ticks", lambda: self.model.tick(set(self.model.ticked), False))
        bar.addWidget(self.tick_all)
        bar.addWidget(self.clear_ticks)
        box.addLayout(bar)

        self.table = Table()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTabKeyNavigation(False)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(TITLE, QHeaderView.Stretch)
        for col, width in ((TICK, 32), (COMPANY, 165), (PLATFORM, 145), (LOCATION, 120), (FIT, 48), (SCORE, 60),
                           (STAGE, 150), (NOTE, 200)):
            self.table.setColumnWidth(col, width)
        if applied:
            self.table.sortByColumn(COMPANY, Qt.AscendingOrder)
        else:
            self.table.sortByColumn(FIT, Qt.DescendingOrder)

        self.empty = EmptyState(
            "No applications yet", "Roles move here from Jobs when you press I already applied.",
        ) if applied else EmptyState(
            "No jobs yet", "Press Find listings to look for internships that fit you.",
            button("Find listings", lambda: app.bridge.call("discover"), primary=True))
        self.no_match = EmptyState("No jobs match", "Clear the search box or the platform filter." if applied else
                                   "Clear the search box and filters. Roles you applied to are on the Applied page.",
                                   button("Show all jobs", self._reset_filter))
        self.left = QStackedWidget()
        for w in (self.table, self.empty, self.no_match):
            self.left.addWidget(w)

        detail = QWidget()
        side = QVBoxLayout(detail)
        side.setContentsMargins(0, 0, 0, 0)
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.setAccessibleName("Details of the selected job")
        side.addWidget(self.detail, 1)
        links = QGridLayout()
        links.setSpacing(6)
        self.open_listing = button("Open listing", self._open_listing, tip="Open the posting in your browser")
        self.open_resume = button("Open resume", lambda: self._open_pdf("resume_pdf"))
        self.open_letter = button("Open cover letter", lambda: self._open_pdf("cover_letter_pdf"))
        self.answer_questions = button("Answer document questions", self._answer_questions,
                                       tip="Answer questions Claude asked while creating these documents")
        self.regenerate = button("Regenerate documents", lambda: app.regenerate([self.current_key()]),
                                 tip="Make the resume and cover letter again with the answers you gave")
        self.paste = button("Paste description", self._paste, tip="For a posting the app couldn't read")
        self.watch = button("Live view", lambda: app.goto("Live", self.current_key()),
                            tip="See each step and change for this job")
        for i, b in enumerate((self.open_listing, self.watch, self.open_resume, self.open_letter)):
            links.addWidget(b, i // 2, i % 2)
        links.addWidget(self.answer_questions, 2, 0, 1, 2)
        links.addWidget(self.regenerate, 3, 0, 1, 2)
        links.addWidget(self.paste, 4, 0, 1, 2)
        side.addLayout(links)
        detail.setMinimumWidth(300)

        split = QSplitter()
        split.addWidget(self.left)
        split.addWidget(detail)
        split.setStretchFactor(0, 1)
        split.setSizes([760, 320])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        box.addWidget(split, 1)
        self.side, self._narrow = detail, None

        self.search.textChanged.connect(self._apply_filter)
        self.filter.currentIndexChanged.connect(self._apply_filter)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())
        self.table.selectionModel().currentRowChanged.connect(lambda *_: self._selection_changed())
        self.model.dataChanged.connect(lambda *a: self._update_actions())
        self.table.doubleClicked.connect(lambda i: i.column() != TICK and self._open_listing())
        QShortcut(QKeySequence.Find, self, activated=self.search.setFocus)
        self._selection_changed()

    # ---------- data ----------

    def count(self, data) -> int:
        return len(self._mine(data.jobs))

    def _mine(self, jobs) -> list:
        return [r for r in jobs if (r.stage in APPLIED) == self.applied]

    def on_events(self, events) -> None:
        key = self.current_key()
        if any(e.key == key and e.kind in ("stage", "score") for e in events):
            self._detail_stamp = None

    def refresh(self, data, visible: bool = True) -> None:
        self.model.update(self._mine(data.jobs))
        self._show_left()
        if visible:
            self._show_detail()
            self._update_actions()

    def _show_left(self) -> None:
        widget = (self.empty if not self.model.rows
                  else self.no_match if not self.proxy.rowCount() else self.table)
        if self.left.currentWidget() is not widget:
            self.left.setCurrentWidget(widget)

    def _fill_platforms(self) -> None:
        """Only platforms these jobs use, the most common first, and any that is still ticked."""
        self.platform_menu.clear()
        self.platform_menu.addAction("Show every platform", lambda: self._pick_platforms(set()))
        self.platform_menu.addSeparator()
        counts = Counter({p: 0 for p in self.platforms})
        counts.update(row[PLATFORM] for row in self.model.rows)
        for p, n in sorted(counts.items(), key=lambda x: (x[0] == "unknown", -x[1], platforms.name(x[0]))):
            box = QCheckBox(f"{platforms.name(p)} ({n})")      # a real box: ticking it doesn't close the menu
            box.setIcon(platform_icon(p))
            box.setChecked(p in self.platforms)
            box.setStyleSheet("padding: 5px 14px 5px 10px;")
            box.toggled.connect(lambda on, p=p: self._pick_platforms(
                self.platforms | {p} if on else self.platforms - {p}))
            action = QWidgetAction(self.platform_menu)
            action.setData(p)
            action.setDefaultWidget(box)
            self.platform_menu.addAction(action)

    def _pick_platforms(self, chosen: set[str]) -> None:
        self.platforms = chosen
        self.platform_button.setText("Platform: all" if not chosen else f"Platform: {platforms.name(next(iter(chosen)))}"
                                     if len(chosen) == 1 else f"Platforms: {len(chosen)}")
        self._apply_filter()

    def _apply_filter(self) -> None:
        self.proxy.set_filter(self.search.text(), FILTERS[self.filter.currentIndex()][1], self.platforms)
        self._show_left()
        self._update_actions()

    def _reset_filter(self) -> None:
        self.search.clear()
        self.filter.setCurrentIndex(0)
        self._pick_platforms(set())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self.width()
        self.table.setColumnHidden(LOCATION, width < 1180)
        self.table.setColumnHidden(NOTE, width < 1350)
        narrow = width < 1000
        if narrow != self._narrow:               # keep room for the title in a small window
            self._narrow = narrow
            self.side.setMinimumWidth(260 if narrow else 300)
            self.table.setColumnWidth(COMPANY, 120 if narrow else 165)
            self.table.setColumnWidth(STAGE, 130 if narrow else 150)
            self.table.setColumnWidth(PLATFORM, 36 if narrow else 145)
            self.table.setColumnHidden(SCORE, narrow)      # the panel beside the table still shows it
            self.model.set_icons_only(narrow)
            self.side.parentWidget().setSizes([width - 290, 260] if narrow else [width - 350, 320])

    # ---------- selection and actions ----------

    def _key_at(self, proxy_index) -> str:
        return self.model.rows[self.proxy.mapToSource(proxy_index).row()][0]

    def shown_keys(self) -> list[str]:
        return [self._key_at(self.proxy.index(i, 0)) for i in range(self.proxy.rowCount())]

    def highlighted_keys(self) -> list[str]:
        rows = sorted(self.table.selectionModel().selectedRows(), key=lambda i: i.row())
        return [self._key_at(i) for i in rows]

    def target_keys(self) -> list[str]:
        """Ticked rows that are on screen; with nothing ticked, the highlighted rows."""
        if self.model.ticked:
            return [k for k in self.shown_keys() if k in self.model.ticked]
        return self.highlighted_keys()

    def current_key(self) -> str:
        index = self.table.currentIndex()
        if not index.isValid() or not self.table.selectionModel().hasSelection():
            return ""
        return self._key_at(index)

    def select(self, key: str) -> None:
        self._reset_filter()
        if key in self.model.index_of:
            index = self.proxy.mapFromSource(self.model.index(self.model.index_of[key], COMPANY))
            self.table.selectRow(index.row())
            self.table.scrollTo(index)

    def eligible(self, name: str) -> list[str]:
        stages = ACTIONS[name][1]
        by_key = self.app.data.by_key
        return [k for k in self.target_keys() if k in by_key and by_key[k].stage in stages
                and (name != "regenerate" or k in self.app.data.regenerable)]

    def run(self, name: str) -> None:
        keys = self.eligible(name)
        if not keys:
            return
        if name == "mark_applied" and len(keys) > 1 and not self.app.confirm(
                f"Mark {len(keys)} jobs as already applied?",
                "They move to the Applied page. To undo, pick them there and choose Put back.", f"Mark {len(keys)} as applied"):
            return
        if name == "skip" and len(keys) > 10 and not self.app.confirm(
                f"Skip {len(keys)} jobs?", "You can put them back later.", f"Skip {len(keys)}"):
            return
        if name == "regenerate":
            self.app.regenerate(keys)
        elif name == "create":
            self.app.bridge.call(name, keys)
        else:
            for key in keys:
                self.app.bridge.call(name, key)
        self.model.tick(keys, False)
        if name in ("mark_applied", "requeue_found"):
            self.table.clearSelection()          # the row leaves: a second click mustn't reach the next one

    def _tick_all(self) -> None:
        self.model.tick(self.shown_keys(), True)

    def _selection_changed(self) -> None:
        self._update_actions()
        self._show_detail()

    def _update_actions(self) -> None:
        keys = self.target_keys()
        for name, (text, _) in self.actions.items():
            n = len(self.eligible(name))
            self.buttons[name].setText(f"{text} ({n})" if n > 1 else text)
            self.buttons[name].setEnabled(n > 0)
        if "retry" in self.buttons:
            self.buttons["retry"].setVisible(self.buttons["retry"].isEnabled())
        if self.model.ticked:
            hidden = len(self.model.ticked) - len(keys)
            self.selection_label.setText(f"{len(keys)} ticked" + (f", {hidden} hidden" if hidden else ""))
        else:
            self.selection_label.setText(f"{len(keys)} selected" if len(keys) > 1
                                         else f"{self.proxy.rowCount()} shown")
        self.clear_ticks.setVisible(bool(self.model.ticked))

    # ---------- detail ----------

    def _record(self):
        return self.app.data.by_key.get(self.current_key()) if hasattr(self.app, "data") else None

    def _open_listing(self) -> None:
        rec = self._record()
        if rec:
            self.app.open_url(rec.listing.get("url", ""))

    def _open_pdf(self, attr: str) -> None:
        rec = self._record()
        if rec:
            self.app.open_file(getattr(rec, attr))

    def _answer_questions(self) -> None:
        rec = self._record()
        if rec:
            question = next((q for q in reversed(self.app.data.questions)
                             if q.job_key == rec.key), None)
            self.app.goto("Questions")
            if question:
                self.app.questions_page.select_question(question.id)

    def _paste(self) -> None:
        rec = self._record()
        if not rec:
            return
        dialog = PasteDialog(self.app, rec)
        if dialog.exec():
            self.app.bridge.call("describe", rec.key, dialog.text.toPlainText())

    def _menu(self, pos) -> None:
        menu = QMenu(self)
        rec = self._record()
        for name, (text, _) in self.actions.items():
            n = len(self.eligible(name))
            if n:
                menu.addAction(f"{text} ({n})" if n > 1 else text, lambda x=name: self.run(x))
        if rec:
            menu.addSeparator()
            menu.addAction("Open listing", self._open_listing)
            if rec.resume_pdf:
                menu.addAction("Open resume", lambda: self._open_pdf("resume_pdf"))
            if rec.cover_letter_pdf:
                menu.addAction("Open cover letter", lambda: self._open_pdf("cover_letter_pdf"))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _show_detail(self) -> None:
        rec = self._record()
        for b, on in ((self.open_listing, bool(rec and rec.listing.get("url"))),
                      (self.open_resume, bool(rec and rec.resume_pdf)),
                      (self.open_letter, bool(rec and rec.cover_letter_pdf)),
                      (self.answer_questions, bool(rec and rec.stage in ("ready", "needs_you") and any(
                          q.job_key == rec.key for q in self.app.data.questions))),
                      (self.regenerate, bool(rec and rec.key in self.app.data.regenerable)),
                      (self.paste, bool(rec and rec.stage == "needs_you" and rec.waiting_for == "description")),
                      (self.watch, bool(rec))):
            b.setEnabled(on)
            if b in (self.answer_questions, self.regenerate, self.paste):
                b.setVisible(on)
        if not rec:
            self._detail_stamp = None
            muted = theme.colors["muted"]
            self.detail.setHtml(f"<p style='color:{muted}'>Select a job to see its notes, scores and history."
                                "</p><p style='color:{0}'>To act on several, tick their boxes or select rows "
                                "with Shift or Ctrl.</p>".format(muted))
            return
        question_ids = tuple(q.id for q in self.app.data.questions
                             if q.job_key == rec.key)
        stamp = (rec.key, rec.stage, rec.note, rec.check, rec.updated, tuple(rec.scores),
                 tuple((item.get("name"), tuple(sorted(item.get("weights", {}).items())))
                       for item in rec.score_weight_sets), question_ids, platforms.of(rec.listing),
                 theme.colors["text"])
        if stamp == self._detail_stamp:
            return
        same = self._detail_stamp is not None and self._detail_stamp[0] == rec.key
        self._detail_stamp = stamp
        scroll = self.detail.verticalScrollBar().value()
        self.detail.setHtml(self.detail_html(rec))
        self.detail.verticalScrollBar().setValue(scroll if same else 0)

    def detail_html(self, rec) -> str:
        e = lambda s: html.escape(str(s)).replace("\n", "<br>")
        c, d = theme.colors, rec.listing
        platform = platforms.of(d)
        muted = f"style='color:{c['muted']}'"
        out = [f"<h3 style='margin-bottom:2px'>{e(d.get('title', ''))}</h3>",
               f"<div>{e(d.get('company', ''))}</div><div {muted}>{e(d.get('location', ''))}</div>",
               f"<p><img src='{QUrl.fromLocalFile(str(platforms.icon(platform))).toString()}' width='18' height='18' "
               f"style='vertical-align:middle'>&nbsp; Application platform: {e(platforms.name(platform))}</p>",
               f"<p><b>{e(stage_text(rec.stage))}</b>" + (f"<br>{e(rec.note)}" if rec.note else "") + "</p>"]
        if rec.check:
            out.append(f"<table width='100%' cellpadding='8' style='background:{c['warn']}'><tr><td>"
                       f"<b>Check before applying</b><br>{e(rec.check)}</td></tr></table>")
        facts = []
        if d.get("fit") is not None:
            facts.append(f"Fit {number(d['fit'])} out of 100" +
                         (f": {e(d['fit_reason'])}" if d.get("fit_reason") else ""))
        if rec.scores:
            facts.append("Document score: " + " → ".join(number(s, 1) for s in rec.scores))
            if rec.score_weight_sets:
                facts.append("Scoring weights: " + " → ".join(
                    html.escape(str(item.get("name", "Recommended default")))
                    for item in rec.score_weight_sets[:len(rec.scores)]))
        if rec.cost_usd:
            facts.append(f"Claude cost so far: ${rec.cost_usd:.2f}")
        if d.get("posted_at"):
            facts.append(f"Posted {e(str(d['posted_at'])[:10])}")
        if facts:
            out.append("<p>" + "<br>".join(facts) + "</p>")
        history = self.app.engine.hub.history(rec.key)
        lines, changes = [], 0
        for ev in history:
            x = ev.data
            if ev.kind == "tweak" and x.get("state") == "applied":
                changes += 1
            text = (stage_line(x.get("stage", ""), x.get("note", "")) if ev.kind == "stage" else x.get("text", "") if ev.kind in ("step", "log")
                    else (f"Score {number(x.get('score'), 1)} — "
                          f"{x.get('weight_set', {}).get('name', 'Recommended default')} weights"
                          if ev.kind == "score" else ""))
            if text:
                lines.append(f"<tr><td {muted}>{e(when(ev.at))}&nbsp;&nbsp;</td><td>{e(text)}</td></tr>")
        out.append("<h4>History</h4>")
        if changes:
            out.append(f"<div {muted}>{changes} document changes. Open Live view to read them.</div>")
        out.append(f"<table cellpadding='2'>{''.join(lines[-60:][::-1])}</table>" if lines
                   else f"<div {muted}>Nothing has happened to this job yet.</div>")
        return "".join(out)
