"""The Questions page: facts only the user knows, answered one after another."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QSplitter, QStackedWidget, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from skills2market.gui import theme
from skills2market.gui.common import EmptyState, button, label, tip
from skills2market.gui.profile_page import Later
from skills2market.store import norm_question

SEVERAL = "Asked by several companies"
HEADER_ROLE, GROUP_ROLE, META_ROLE = Qt.UserRole, Qt.UserRole + 1, Qt.UserRole + 2


@dataclass
class Group:
    """One question as the page shows it, however many jobs asked it."""
    id: str
    question: str
    qids: list = field(default_factory=list)
    companies: list = field(default_factory=list)
    jobs: list = field(default_factory=list)       # "Company: title"
    why: str = ""

    @property
    def company(self) -> str:
        return (self.companies[0] if self.companies else "") if len(self.companies) < 2 else SEVERAL


def group_questions(questions) -> list[Group]:
    """Identical questions together, those several companies ask first."""
    groups: dict[str, Group] = {}
    for q in sorted(questions, key=lambda q: (q.created, q.id)):
        key = norm_question(q.question)
        g = groups.get(key)
        if not g:
            g = groups[key] = Group(q.id, q.question)
        g.qids.append(q.id)
        if q.company and q.company not in g.companies:
            g.companies.append(q.company)
        job = ": ".join(p for p in (q.company, q.title) if p)
        if job and job not in g.jobs:
            g.jobs.append(job)
        g.why = g.why or q.why
    return sorted(groups.values(), key=lambda g: (g.company != SEVERAL, g.company.lower(), g.question.lower()))


class QuestionDelegate(QStyledItemDelegate):
    """Headings, and questions wrapped over at most two lines."""

    def sizeHint(self, option, index) -> QSize:
        line = QFontMetrics(option.font).lineSpacing()
        if index.data(HEADER_ROLE):
            return QSize(120, line + 8)
        width = max(120, option.widget.viewport().width() - 24)
        rect = QFontMetrics(option.font).boundingRect(QRect(0, 0, width, 999), Qt.TextWordWrap,
                                                      index.data(Qt.DisplayRole))
        meta = line if index.data(META_ROLE) else 0
        return QSize(120, min(rect.height(), line * 2) + meta + 14)

    def paint(self, p, option, index) -> None:
        c = theme.colors
        p.save()
        rect = option.rect
        font = QFont(option.font)
        if index.data(HEADER_ROLE):
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() - 1)
            p.setFont(font)
            p.setPen(QColor(c["muted"]))
            p.drawText(rect.adjusted(8, 0, -8, -3), Qt.AlignLeft | Qt.AlignBottom,
                       QFontMetrics(font).elidedText(index.data(Qt.DisplayRole), Qt.ElideRight,
                                                     rect.width() - 16))
        else:
            selected = bool(option.state & QStyle.State_Selected)
            if selected or option.state & QStyle.State_MouseOver:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c["select" if selected else "hover"]))
                p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
            if selected:
                p.setBrush(QColor(c["accent"]))
                p.drawRoundedRect(QRect(rect.left() + 1, rect.top() + 6, 3, rect.height() - 12), 1, 1)
            p.setFont(option.font)
            p.setPen(QColor(c["text"]))
            fm = QFontMetrics(option.font)
            meta = index.data(META_ROLE)
            body = rect.adjusted(12, 6, -8, -6 - (fm.lineSpacing() if meta else 0))
            text = index.data(Qt.DisplayRole)
            full = fm.boundingRect(QRect(0, 0, body.width(), 999), Qt.TextWordWrap, text)
            if full.height() > fm.lineSpacing() * 2:     # cut at the end of the second line
                while len(text) > 10 and fm.boundingRect(
                        QRect(0, 0, body.width(), 999), Qt.TextWordWrap, text + "…").height() \
                        > fm.lineSpacing() * 2:
                    text = text[:-max(1, len(text) // 20)].rstrip()
                text += "…"
            p.drawText(body, Qt.TextWordWrap | Qt.AlignTop, text)
            if meta:
                p.setPen(QColor(c["muted"]))
                p.drawText(rect.adjusted(12, 0, -8, -5), Qt.AlignLeft | Qt.AlignBottom,
                           fm.elidedText(meta, Qt.ElideRight, rect.width() - 20))
        p.restore()


class QuestionList(QListWidget):
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()          # row heights depend on the width


class Editor(QWidget):
    """The question in full and the way to answer it."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.group: Group | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setProperty("role", "card")
        outer.addWidget(card)
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self.question = label("", "heading", wrap=True, selectable=True)
        self.why = label("", "muted", wrap=True, selectable=True)
        self.asked = label("", "caption", wrap=True, selectable=True)
        self.input = QPlainTextEdit()
        self.input.setAccessibleName("Your answer")
        self.input.setPlaceholderText("Your answer")
        self.input.setTabChangesFocus(True)
        self.input.setMinimumHeight(90)
        self.input.textChanged.connect(self._changed)
        self.input.installEventFilter(self)
        for w in (self.question, self.why, self.asked):
            box.addWidget(w)
        box.addSpacing(6)
        box.addWidget(self.input, 1)
        row = QHBoxLayout()
        self.save = button("Save and next", page.save, primary=True, tip="Ctrl+Enter")
        self.unknown = button("I don't know, leave it out", page.leave_out,
                              tip="The documents won't claim it")
        self.dismiss = button("Dismiss", page.dismiss, tip="Take it off the list without answering")
        row.addWidget(self.save)
        row.addWidget(self.unknown)
        row.addStretch(1)
        row.addWidget(self.dismiss)
        box.addLayout(row)
        box.addWidget(label("Ctrl+Enter saves and moves on.  Alt+Up and Alt+Down change question.",
                            "caption", wrap=True))

    def show_group(self, g: Group, draft: str = "") -> None:
        self.group = g
        self.question.setText(g.question)
        self.why.setText(f"Why it is asked: {g.why}" if g.why else "")
        self.why.setVisible(bool(g.why))
        jobs = "; ".join(g.jobs[:6]) + (f" and {len(g.jobs) - 6} more" if len(g.jobs) > 6 else "")
        self.asked.setText(f"Asked for {jobs}" if jobs else "")
        self.input.setPlainText(draft)
        self._changed()

    def eventFilter(self, obj, event) -> bool:
        if (event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and event.modifiers() & Qt.ControlModifier):
            self.page.save()
            return True
        return super().eventFilter(obj, event)

    def value(self) -> str:
        return self.input.toPlainText().strip()

    def _changed(self) -> None:
        self.save.setEnabled(bool(self.value()))


class QuestionsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.groups: list[Group] = []
        self.current = ""
        self.drafts: dict[str, str] | None = None  # answers being typed, kept on disk; read at the first refresh
        self.sent: set[str] = set()                # qids saved, not yet gone from the store
        self._stamp = None

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Questions", "title"))
        self.summary = label("", "muted")
        head.addSpacing(10)
        head.addWidget(self.summary)
        head.addStretch(1)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by word or company  (Ctrl+F)")
        self.filter.setClearButtonEnabled(True)
        self.filter.setAccessibleName("Filter questions")
        self.filter.setMinimumWidth(240)
        head.addWidget(self.filter)
        box.addLayout(head)

        self.finished = QFrame()                   # jobs whose documents can now be made again
        self.finished.setProperty("role", "card")
        row = QHBoxLayout(self.finished)
        row.setContentsMargins(14, 8, 10, 8)
        row.addWidget(label("Questions finished. Make the documents again with your answers:", wrap=True), 1)
        self.finished_job = QComboBox()
        self.finished_job.setAccessibleName("Job to regenerate documents for")
        self.finished_job.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.finished_job.setMinimumContentsLength(28)
        row.addWidget(self.finished_job)
        self.regenerate = button("Regenerate documents", self._regenerate,
                                 tip="Your current documents stay until the new ones are ready")
        row.addWidget(self.regenerate)
        self.finished.hide()
        box.addWidget(self.finished)

        self.list = QuestionList()
        self.list.setItemDelegate(QuestionDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setAccessibleName("Open questions")
        self.list.setMinimumWidth(300)
        self.editor = Editor(self)
        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(self.editor)
        split.setStretchFactor(1, 1)
        split.setSizes([430, 640])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        self.empty = EmptyState("No questions waiting",
                                "When your documents need a fact only you know, it shows up here. "
                                "Everything else carries on in the meantime.")
        self.no_match = EmptyState("No questions match", "Clear the filter to see them all.",
                                   button("Clear the filter", self.filter.clear))
        self.body = QStackedWidget()
        for w in (split, self.empty, self.no_match):
            self.body.addWidget(w)
        box.addWidget(self.body, 1)

        self._later = Later(self, self._store_drafts)
        self.editor.input.textChanged.connect(self._later.start)
        self.list.currentItemChanged.connect(self._picked)
        self.filter.textChanged.connect(self._rebuild)
        for keys, slot in (("Ctrl+Return", self.save), ("Ctrl+Enter", self.save),
                           ("Alt+Down", lambda: self.step(1)), ("Alt+Up", lambda: self.step(-1))):
            QShortcut(QKeySequence(keys), self, activated=slot, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.Find, self, activated=self.filter.setFocus)

    # ---------- data ----------

    def count(self, data) -> int:
        return len(group_questions([q for q in data.questions if q.id not in self.sent]))

    def refresh(self, data, visible: bool = True) -> None:
        if self.drafts is None:
            self.drafts = self.app.profile_page.kb.draft("questions", {})
        open_ids = {q.id for q in data.questions}
        self.sent &= open_ids
        if not visible:
            return
        self._show_finished(data)
        stamp = open_ids - self.sent
        if stamp != self._stamp:
            self._stamp = stamp
            self._rebuild()

    def _show_finished(self, data) -> None:
        jobs = {k: f"{r.listing.get('company', '')}: {r.listing.get('title', '')}"
                for k, r in data.by_key.items() if k in data.regenerable}
        have = {self.finished_job.itemData(i) for i in range(self.finished_job.count())}
        if have != set(jobs):
            chosen = self.finished_job.currentData()
            fresh = [k for k in jobs if k not in have] if have or not self.finished.isHidden() else []
            self.finished_job.clear()
            for key, text in sorted(jobs.items(), key=lambda kv: kv[1].lower()):
                self.finished_job.addItem(text, key)
            # the one just finished, else the one that was showing
            self.finished_job.setCurrentIndex(max(0, self.finished_job.findData(fresh[-1] if fresh else chosen)))
        self.finished.setVisible(bool(jobs))

    def _regenerate(self) -> None:
        if key := self.finished_job.currentData():
            self.app.regenerate([key])

    def visible_groups(self) -> list[Group]:
        words = self.filter.text().lower().split()
        return [g for g in self.groups
                if all(w in f"{g.question} {' '.join(g.jobs)} {g.why}".lower() for w in words)]

    def _keep_draft(self) -> None:
        if self.editor.group:
            if draft := self.editor.input.toPlainText():
                self.drafts[self.editor.group.id] = draft
            else:
                self.drafts.pop(self.editor.group.id, None)

    def _store_drafts(self) -> None:
        self._keep_draft()
        self.app.profile_page.keep_draft("questions", dict(self.drafts))

    def hideEvent(self, event) -> None:
        self._later.now()
        super().hideEvent(event)

    def _rebuild(self) -> None:
        self.groups = group_questions([q for q in self.app.data.questions if q.id not in self.sent])
        shown = self.visible_groups()
        self.summary.setText("Your answers strengthen your documents." if self.groups else "")
        bar = self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        company = None
        rows: dict[str, QListWidgetItem] = {}
        for g in shown:
            if g.company != company:
                company = g.company
                self._heading(company or "Every job")
            item = QListWidgetItem(g.question)
            item.setData(GROUP_ROLE, g.id)
            if len(g.companies) > 1:
                item.setData(META_ROLE, ", ".join(g.companies))
            item.setToolTip(tip(g.question))
            self.list.addItem(item)
            rows[g.id] = item
        self.list.blockSignals(False)
        self.list.scheduleDelayedItemsLayout()
        self.body.setCurrentIndex(0 if shown else 1 if not self.groups else 2)
        if not shown:
            self._keep_draft()
            self.editor.group = None
            return
        if self.current not in rows:
            self.current = shown[0].id
        self.list.blockSignals(True)
        self.list.setCurrentItem(rows[self.current])
        self.list.blockSignals(False)
        self.list.verticalScrollBar().setValue(bar)
        group = next(g for g in shown if g.id == self.current)
        old = self.editor.group
        if not old or (old.id, old.qids) != (group.id, group.qids):
            self._keep_draft()
            self.editor.show_group(group, self.drafts.get(group.id, ""))

    def _heading(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setData(HEADER_ROLE, True)
        item.setFlags(Qt.ItemIsEnabled)
        self.list.addItem(item)

    def _picked(self, item, _=None) -> None:
        if not item or not item.data(GROUP_ROLE):
            return
        self._keep_draft()
        self.current = item.data(GROUP_ROLE)
        group = next(g for g in self.groups if g.id == self.current)
        self.editor.show_group(group, self.drafts.get(group.id, ""))

    def select(self, key: str) -> None:
        """Show the first matching question of one job."""
        for q in self.app.data.questions:
            if q.job_key == key:
                self.select_question(q.id)
                return

    def select_question(self, question_id: str) -> None:
        """Open a particular question, independent of the current filters or selection."""
        self._keep_draft()
        self.groups = group_questions([q for q in self.app.data.questions if q.id not in self.sent])
        group = next((g for g in self.groups if question_id in g.qids), None)
        if group is None:
            return
        self.filter.clear()
        self.current = group.id
        self._rebuild()
        self.editor.show_group(group, self.drafts.get(group.id, ""))

    def step(self, by: int) -> None:
        shown = self.visible_groups()
        ids = [g.id for g in shown]
        if self.current in ids:
            target = ids[max(0, min(len(ids) - 1, ids.index(self.current) + by))]
            for i in range(self.list.count()):
                if self.list.item(i).data(GROUP_ROLE) == target:
                    self.list.setCurrentRow(i)
                    self.list.scrollToItem(self.list.item(i))

    # ---------- answering ----------

    def save(self) -> None:
        g, value = self.editor.group, self.editor.value() if self.editor.group else ""
        if g and value:
            self._send(g, "answer", value)

    def leave_out(self) -> None:
        if self.editor.group:
            self._send(self.editor.group, "answer", "")

    def dismiss(self) -> None:
        if self.editor.group:
            self._send(self.editor.group, "dismiss")

    def _send(self, g: Group, call: str, *args) -> None:
        """Take the question off the list at once and save in the background; put it back if that fails."""
        ids = [x.id for x in self.visible_groups()]
        at = ids.index(g.id) if g.id in ids else 0
        rest = ids[at + 1:] + ids[:at][::-1]
        self.current = rest[0] if rest else ""
        self.drafts.pop(g.id, None)
        self._later.start()
        value = self.editor.input.toPlainText()
        self.editor.group = None
        for qid in g.qids:
            self.sent.add(qid)

            def failed(qid=qid, gid=g.id, value=value):
                self.sent.discard(qid)
                if value:
                    self.drafts[gid] = value
                    self.app.profile_page.kb.set_draft("questions", dict(self.drafts))
                self._stamp = None

            self.app.bridge.call(call, qid, *args, on_error=failed)
        self._stamp = None
        self._rebuild()
        self.editor.input.setFocus()
