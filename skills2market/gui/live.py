"""The Live page: what is being written, as it happens."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QListView,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QScrollArea, QSplitter,
                               QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from skills2market.gui import theme
from skills2market.gui.common import (DOC_TEXT, WORKING, EmptyState, button, label, number,
                               set_role, stage_line, stage_text,
                               tip, when, word_diff)

SHOWN_AT_ONCE = 80
TWEAK_STATE = {"proposed": ("Proposed", "badge"), "applied": ("Applied", "badge-applied"),
               "failed": ("Not applied", "badge-failed")}


class JobFeed:
    """Everything known about one job's run, built from its events. Replaying an event changes nothing."""

    def __init__(self, key: str):
        self.key = key
        self.steps: list[tuple[str, str]] = []     # (time, text)
        self.tweaks: dict[str, dict] = {}
        self.scores: dict[int, float] = {}
        self.score_weight_sets: dict[int, dict] = {}
        self.logs: dict[tuple[str, str], None] = {}
        self.version = 0

    def add(self, ev) -> None:
        d = ev.data
        if ev.kind == "step" or ev.kind == "stage":
            text = (d.get("text", "") if ev.kind == "step"
                    else stage_line(d.get("stage", ""), d.get("note", "")))
            if (ev.at, text) not in self.steps[-12:]:
                self.steps.append((ev.at, text))
        elif ev.kind == "tweak":
            tid = str(d.get("id", len(self.tweaks)))
            old = self.tweaks.get(tid, {})
            self.tweaks[tid] = {**old, **{k: v for k, v in d.items() if v not in ("", None)}}
        elif ev.kind == "score" and d.get("score") is not None:
            pass_no = int(d.get("pass_no") or len(self.scores) + 1)
            self.scores[pass_no] = float(d["score"])
            if d.get("weight_set"):
                self.score_weight_sets[pass_no] = dict(d["weight_set"])
        elif ev.kind == "log":
            self.logs[(ev.at, d.get("text", ""))] = None
        else:
            return
        self.version += 1

    @property
    def step(self) -> str:
        return self.steps[-1][1] if self.steps else ""

    def trajectory(self) -> str:
        return "   →   ".join(number(self.scores[p], 1) for p in sorted(self.scores))


class TweakCard(QFrame):
    def __init__(self, tweak: dict):
        super().__init__()
        self.setProperty("role", "card")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)
        head = QHBoxLayout()
        self.doc = label("", "strong")
        self.state = label("", "badge")
        head.addWidget(self.doc)
        head.addStretch(1)
        head.addWidget(self.state)
        box.addLayout(head)
        self.lines = {}
        for side, name in (("before", "Before"), ("after", "After")):
            row = QHBoxLayout()
            tag = label(name, "caption")
            tag.setFixedWidth(44)
            text = label(wrap=True, selectable=True)
            text.setTextFormat(Qt.RichText)
            row.addWidget(tag, 0, Qt.AlignTop)
            row.addWidget(text, 1, Qt.AlignTop)
            box.addLayout(row)
            self.lines[side] = (tag, text)
        self.why = label("", "muted", wrap=True, selectable=True)
        self.source = label("", "caption", wrap=True, selectable=True)
        box.addWidget(self.why)
        box.addWidget(self.source)
        self._shown = None
        self.update_tweak(tweak)

    def update_tweak(self, t: dict) -> None:
        stamp = (t.get("state"), t.get("old"), t.get("new"), t.get("why"), theme.colors["add"])
        if stamp == self._shown:
            return
        self._shown = stamp
        self.doc.setText(DOC_TEXT.get(t.get("doc", ""), t.get("doc", "Document")))
        text, role = TWEAK_STATE.get(t.get("state", ""), (t.get("state", ""), "badge"))
        self.state.setText(text)
        if self.state.property("role") != role:
            set_role(self.state, role)
        before, after = word_diff(t.get("old", ""), t.get("new", ""))
        for side, value, empty in (("before", before, "(nothing: this is a new line)"),
                                   ("after", after, "(removed)")):
            tag, line = self.lines[side]
            line.setText(value or f"<i>{empty}</i>")
        self.why.setText(f"Why: {t['why']}" if t.get("why") else "")
        self.why.setVisible(bool(t.get("why")))
        self.source.setText(f"Based on: {t['source']}" if t.get("source") else "")
        self.source.setVisible(bool(t.get("source")))
        self.setAccessibleName(f"{self.doc.text()} change, {text}")


class StickyScroll(QScrollArea):
    """Follows the newest entry unless the user has scrolled up."""

    def __init__(self):
        super().__init__()
        self.setObjectName("plainscroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.follow = True
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._moved)
        bar.rangeChanged.connect(self._grew)
        self._max = 0

    def _moved(self, value: int) -> None:
        bar = self.verticalScrollBar()
        if bar.maximum() == self._max:              # the user moved it (not the list growing)
            self.follow = value >= bar.maximum() - 6

    def _grew(self, low: int, high: int) -> None:
        self._max = high
        if self.follow:
            self.verticalScrollBar().setValue(high)


class TweakFeed(QWidget):
    follow_changed = Signal()

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 8, 0, 0)
        self.earlier = button("Show earlier changes", self._more)
        box.addWidget(self.earlier, 0, Qt.AlignHCenter)
        self.scroll = StickyScroll()
        inner = QWidget()
        self.column = QVBoxLayout(inner)
        self.column.setContentsMargins(0, 0, 4, 0)
        self.column.setSpacing(8)
        self.column.addStretch(1)
        self.scroll.setWidget(inner)
        self.stack = QStackedWidget()
        self.empty = EmptyState("No changes to the documents yet",
                                "Each edit appears here as it is made, with the reason for it.")
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self.empty)
        box.addWidget(self.stack, 1)
        self.cards: dict[str, TweakCard] = {}
        self.feed: JobFeed | None = None
        self.limit = SHOWN_AT_ONCE

    def show_feed(self, feed: JobFeed | None) -> None:
        if feed is not self.feed:
            self.feed, self.limit = feed, SHOWN_AT_ONCE
            self._clear()
            self.scroll.follow = True
        tweaks = list(feed.tweaks.items()) if feed else []
        hidden = max(0, len(tweaks) - self.limit)
        for tid, t in tweaks[hidden:]:
            card = self.cards.get(tid)
            if card:
                card.update_tweak(t)
            else:
                self.cards[tid] = card = TweakCard(t)
                self.column.insertWidget(self.column.count() - 1, card)
        for tid, _ in tweaks[:hidden]:
            card = self.cards.pop(tid, None)
            if card:
                card.setParent(None)
                card.deleteLater()
        self.earlier.setVisible(hidden > 0)
        self.stack.setCurrentWidget(self.scroll if tweaks else self.empty)

    def _clear(self) -> None:
        self.cards = {}
        while self.column.count() > 1:
            widget = self.column.takeAt(0).widget()
            widget.setParent(None)
            widget.deleteLater()

    def _more(self) -> None:
        self.limit += SHOWN_AT_ONCE
        feed = self.feed
        self._clear()
        self.scroll.follow = False
        self.show_feed(feed)


class HistoryCombo(QComboBox):
    """Fills itself only when opened, so hundreds of past jobs cost nothing while work runs."""
    opening = Signal()

    def showPopup(self) -> None:
        self.opening.emit()
        super().showPopup()


class LivePage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.feeds: dict[str, JobFeed] = {}
        self.selected = ""
        self.pinned = False                       # the user picked the job; stay on it
        self._shown = None
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Live", "title"))
        head.addStretch(1)
        head.addWidget(label("Look back at", "muted"))
        self.history = HistoryCombo()
        self.history.setAccessibleName("Look back at a past job")
        self.history.setMinimumWidth(300)
        self.history.setPlaceholderText("Pick a past job")
        self.history.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.history.opening.connect(self.fill_history)
        self.history.activated.connect(self._picked_history)
        head.addWidget(self.history)
        box.addLayout(head)

        self.cards = QListWidget()
        self.cards.setObjectName("cards")
        self.cards.setFlow(QListView.LeftToRight)
        self.cards.setWrapping(False)
        self.cards.setFixedHeight(96)
        self.cards.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.cards.setTextElideMode(Qt.ElideRight)
        self.cards.setAccessibleName("Jobs in progress")
        self.cards.setFrameShape(QFrame.NoFrame)
        self.cards.itemClicked.connect(self._picked_card)
        self.cards.currentItemChanged.connect(lambda item, _: item and self._picked_card(item))
        box.addWidget(self.cards)

        left = QWidget()
        side = QVBoxLayout(left)
        side.setContentsMargins(0, 0, 0, 0)
        self.company = label("", "heading", wrap=True, selectable=True)
        self.job_title = label("", "muted", wrap=True)
        self.stage = label("", "strong", wrap=True)
        self.score_caption = label("Score after each review", "caption")
        self.score = label("", "count", wrap=True)
        self.steps = QListWidget()
        self.steps.setWordWrap(True)
        self.steps.setAccessibleName("Steps")
        self.steps.setSelectionMode(QAbstractItemView.NoSelection)
        self.steps.setResizeMode(QListView.Adjust)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for w in (self.company, self.job_title, self.stage):
            side.addWidget(w)
        side.addSpacing(6)
        side.addWidget(self.score_caption)
        side.addWidget(self.score)
        side.addSpacing(6)
        side.addWidget(label("Steps", "strong"))
        side.addWidget(self.steps, 1)
        left.setMinimumWidth(220)

        self.tabs = QTabWidget()
        self.tweaks = TweakFeed()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        self.tabs.addTab(self.tweaks, "Changes")
        self.tabs.addTab(self.log, "Details")

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 780])
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)

        self.empty = EmptyState(
            "Nothing is being worked on",
            "Turn on Auto create, or choose jobs on the Jobs page and press Create documents. "
            "To read what happened earlier, pick a job under Look back at.",
            button("Go to Jobs", lambda: app.goto("Jobs"), primary=True))
        self.body = QStackedWidget()
        self.body.addWidget(split)
        self.body.addWidget(self.empty)
        box.addWidget(self.body, 1)
        self.body.setCurrentWidget(self.empty)

    # ---------- data ----------

    def feed(self, key: str) -> JobFeed:
        if key not in self.feeds:
            feed = self.feeds[key] = JobFeed(key)
            for ev in self.app.engine.hub.history(key):
                feed.add(ev)
        return self.feeds[key]

    def on_events(self, events) -> None:
        for ev in events:
            if not ev.key:
                continue
            self.feed(ev.key).add(ev)

    def active_keys(self, data) -> list[str]:
        keys = [k for k in data.status.get("building", []) if k in data.by_key]
        keys += [r.key for r in data.jobs if r.stage in WORKING]
        return list(dict.fromkeys(keys))

    def count(self, data) -> int:
        return len(self.active_keys(data))

    def select(self, key: str) -> None:
        self.selected, self.pinned = key, True
        self.refresh(self.app.data)

    def _picked_card(self, item) -> None:
        key = item.data(Qt.UserRole)
        if key != self.selected:
            self.select(key)

    def _picked_history(self, index: int) -> None:
        key = self.history.itemData(index)
        if key:
            self.select(key)

    def fill_history(self) -> None:
        root = self.app.engine.hub.root
        done = {p.stem for p in root.glob("*.jsonl")} if root.exists() else set()
        records = sorted((r for r in self.app.data.jobs if r.key in done),
                         key=lambda r: r.updated, reverse=True)
        self.history.clear()
        for r in records:
            self.history.addItem(f"{r.listing.get('company', '')}: {r.listing.get('title', '')}", r.key)
        if not records:
            self.history.addItem("No past jobs yet", "")
        self.history.setCurrentIndex(max(0, self.history.findData(self.selected)))

    def refresh(self, data, visible: bool = True) -> None:
        if not visible:
            return
        active = self.active_keys(data)
        if self.selected not in data.by_key:
            self.selected, self.pinned = "", False
        if not self.selected or (not self.pinned and self.selected not in active and active):
            self.selected = active[0] if active else self.selected
        self._refresh_cards(data, active)
        if not self.selected:
            self.body.setCurrentIndex(1)
            return
        self.body.setCurrentIndex(0)
        self._refresh_detail(data.by_key[self.selected])

    def _refresh_cards(self, data, active) -> None:
        keys = active + ([self.selected] if self.selected and self.selected not in active else [])
        self.cards.setVisible(bool(keys))
        self.cards.blockSignals(True)
        have = [self.cards.item(i).data(Qt.UserRole) for i in range(self.cards.count())]
        if have != keys:
            self.cards.clear()
            for key in keys:
                item = QListWidgetItem()
                item.setData(Qt.UserRole, key)
                self.cards.addItem(item)
        width = max(230, min(360, (self.cards.width() - 8) // max(1, len(keys))))
        for i, key in enumerate(keys):
            rec, feed, item = data.by_key[key], self.feed(key), self.cards.item(i)
            doing = feed.step if rec.stage in WORKING else stage_text(rec.stage)
            changes = sum(1 for t in feed.tweaks.values() if t.get("state") == "applied")
            tail = [f"{changes} changes" if changes else "",
                    f"score {number(feed.scores[max(feed.scores)], 1)}" if feed.scores else ""]
            text = "\n".join([rec.listing.get("company", ""), doing or stage_text(rec.stage),
                              "  ·  ".join(t for t in tail if t) or " "])
            if item.text() != text:
                item.setText(text)
                item.setToolTip(tip(f"{rec.listing.get('title', '')}\n{doing}"))
            size = item.sizeHint()
            if size.width() != width:
                size.setWidth(width)
                size.setHeight(78)
                item.setSizeHint(size)
            if key == self.selected and self.cards.currentRow() != i:
                self.cards.setCurrentRow(i)
        self.cards.blockSignals(False)

    def _refresh_detail(self, rec) -> None:
        feed = self.feed(rec.key)
        stamp = (rec.key, rec.stage, rec.note, feed.version, theme.colors["add"])
        if stamp == self._shown:
            return
        switched = self._shown is None or self._shown[0] != rec.key
        self._shown = stamp
        self.company.setText(rec.listing.get("company", ""))
        self.job_title.setText(rec.listing.get("title", ""))
        self.stage.setText(stage_text(rec.stage))
        scores = feed.trajectory() or "   →   ".join(number(s, 1) for s in rec.scores)
        self.score.setText(scores or "–")
        bar = self.steps.verticalScrollBar()
        at_end = switched or bar.value() >= bar.maximum() - 4
        if switched or self.steps.count() > len(feed.steps):
            self.steps.clear()
        for at, text in feed.steps[self.steps.count():]:
            self.steps.addItem(f"{when(at)}   {text}")
        if at_end:
            self.steps.scrollToBottom()
        self.tweaks.show_feed(feed)
        lines = [f"{when(at)}   {text}" for at, text in feed.logs]
        if self.log.toPlainText() != "\n".join(lines[-1000:]):
            self.log.setPlainText("\n".join(lines[-1000:]))
        self.tabs.setTabText(0, f"Changes ({len(feed.tweaks)})" if feed.tweaks else "Changes")
        if switched:
            self.tabs.setCurrentIndex(0)
