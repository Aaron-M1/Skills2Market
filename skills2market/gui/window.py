"""The main window: the switch and status along the top, the pages down the left."""
from __future__ import annotations

import os
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from skills2market.gui import theme
from skills2market.gui.bridge import Bridge
from skills2market.gui.check_page import CheckPage
from skills2market.gui.common import Banner, Switch, button, label, tip, waiting_for_you, waiting_text, when
from skills2market.gui.jobs import JobsPage
from skills2market.gui.live import LivePage
from skills2market.gui.profile_page import ProfilePage
from skills2market.gui.questions import QuestionsPage
from skills2market.gui.settings_page import ActivityPage, SettingsPage
from skills2market.gui.setup_page import SetupPage
from skills2market.gui.templates_page import TemplatesPage
from skills2market.store import regenerable

AUTO_CREATE_HELP = "Makes documents for new matches, up to a daily limit."


@dataclass
class Snapshot:
    """What the engine holds right now."""
    jobs: list = field(default_factory=list)
    by_key: dict = field(default_factory=dict)
    questions: list = field(default_factory=list)      # open ones
    status: dict = field(default_factory=dict)
    regenerable: set = field(default_factory=set)      # keys: questions finished, answers not in the documents


class MainWindow(QMainWindow):
    def __init__(self, engine, demo: bool = False, store: QSettings | None = None):
        super().__init__()
        self.engine = engine
        self.demo = demo
        self.data = Snapshot()
        self.store = store or QSettings("Skills2Market", "demo" if demo else "desktop")
        self.setWindowTitle("Skills2Market (demo: made-up jobs)" if demo else "Skills2Market")
        self.setWindowIcon(theme.app_icon())
        self.bridge = Bridge(engine, self)

        root = QWidget()
        root.setObjectName("page")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._top_bar())
        outer.addWidget(self._status_line())
        self.banner = Banner()
        holder = QHBoxLayout()
        holder.setContentsMargins(12, 0, 12, 0)
        holder.addWidget(self.banner)
        outer.addLayout(holder)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(168)
        self.nav.setAccessibleName("Pages")
        self.stack = QStackedWidget()
        self.jobs_page = JobsPage(self)
        self.applied_page = JobsPage(self, applied=True)
        self.live_page = LivePage(self)
        self.questions_page = QuestionsPage(self)
        self.profile_page = ProfilePage(self)
        self.templates_page = TemplatesPage(self)
        self.settings_page = SettingsPage(self)
        self.activity_page = ActivityPage(self)
        self.check_page = CheckPage(self)
        self.setup_page = SetupPage(self)
        self.bridge.allow = self.setup_page.allow
        self.pages = {"Jobs": self.jobs_page, "Applied": self.applied_page, "Live": self.live_page,
                      "Questions": self.questions_page, "Your profile": self.profile_page,
                      "Activity": self.activity_page, "Settings": self.settings_page,
                      "Templates": self.templates_page, "Set up": self.setup_page,
                      "Check setup": self.check_page}
        for i, (name, page) in enumerate(self.pages.items()):
            page.setObjectName("page")
            self.stack.addWidget(page)
            item = QListWidgetItem(name)
            item.setToolTip(f"Ctrl+{i + 1}")
            self.nav.addItem(item)
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda n=name: self.goto(n))
        self.nav.currentRowChanged.connect(self._page_changed)
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable() and not os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.tray = QSystemTrayIcon(theme.app_icon(), self)
            self.tray.setToolTip("Skills2Market")
            self.tray.activated.connect(lambda _: self._bring_up())
            self.tray.messageClicked.connect(self._bring_up)
            self.tray.show()
        self.notified: list[str] = []            # what the last notifications said (also used by tests)
        self._waiting: set | None = None

        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(120)
        self._soon.timeout.connect(self.refresh)
        self._poll = QTimer(self)                 # catches changes that come with no event
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self.refresh)
        self._poll.start()
        self.bridge.events.connect(self._on_events)
        self.bridge.failed.connect(self.show_message)
        self.bridge.idle.connect(self._soon.start)

        self.setMinimumSize(900, 560)
        geometry = self.store.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self.resize(1280, 800)
        self.nav.setCurrentRow(0)
        self.refresh()
        self.jobs_page.table.setFocus()
        if not self.setup_page.ready():
            self.goto("Set up")

    # ---------- top bar ----------

    def _top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("topbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(10)

        def switch_block(title: str, help_text: str, slot) -> Switch:
            switch = Switch(title, help_text)
            switch.clicked.connect(slot)
            box = QVBoxLayout()
            box.setSpacing(0)
            name = label(title, "strong")
            name.setBuddy(switch)
            description = label(help_text, "caption", wrap=True)
            description.setMinimumWidth(150)
            description.setMaximumWidth(230)
            description.setMinimumHeight(description.fontMetrics().lineSpacing() * 2 + 2)
            description.setAlignment(Qt.AlignTop)
            box.addWidget(name)
            box.addWidget(description)
            row.addWidget(switch, 0, Qt.AlignTop)
            row.addLayout(box)
            row.addSpacing(14)
            return switch

        self.create_switch = switch_block("Auto create", AUTO_CREATE_HELP, self._toggle_create)
        row.addStretch(1)
        counter = QVBoxLayout()
        counter.setSpacing(0)
        self.count_label = label("0 of 0", "count")
        self.count_label.setAlignment(Qt.AlignRight)
        caption = label("made today", "caption")
        caption.setAlignment(Qt.AlignRight)
        counter.addWidget(self.count_label)
        counter.addWidget(caption)
        row.addLayout(counter)
        row.addSpacing(10)
        self.pause_button = button("Pause", self._toggle_pause, tip="Stop starting anything new")
        self.find_button = button("Find listings", lambda: self.bridge.call("discover"), primary=True,
                                  tip="Look for new internships now (Ctrl+F5)")
        self.pause_button.setMinimumWidth(78)
        row.addWidget(self.pause_button)
        row.addWidget(self.find_button)
        QShortcut(QKeySequence("Ctrl+F5"), self, activated=self.find_button.click)
        return bar

    def _status_line(self) -> QWidget:
        line = QFrame()
        line.setObjectName("statusline")
        box = QVBoxLayout(line)
        box.setContentsMargins(16, 5, 16, 6)
        box.setSpacing(4)
        row = QHBoxLayout()
        self.status_label = label("Starting", "muted", wrap=True)
        row.addWidget(self.status_label, 1)
        box.addLayout(row)
        usage_row = QHBoxLayout()
        usage_row.setSpacing(8)
        self.token_label = label("", "caption")
        self.token_bar = QProgressBar()
        self.token_bar.setObjectName("tokenUsage")
        self.token_bar.setTextVisible(False)
        self.token_bar.setRange(0, 100)
        self.token_bar.setFixedWidth(180)
        self.token_bar.setFixedHeight(8)
        self.token_bar.setAccessibleName("Claude session token usage")
        usage_row.addWidget(self.token_label)
        usage_row.addWidget(self.token_bar)
        usage_row.addStretch(1)
        box.addLayout(usage_row)
        self.token_label.hide()
        self.token_bar.hide()
        return line

    def confirm(self, title: str, text: str, yes: str, no: str = "Cancel") -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Question)
        box.setText(tip(title))
        box.setInformativeText(tip(text))
        accept = box.addButton(yes, QMessageBox.AcceptRole)
        refuse = box.addButton(no, QMessageBox.RejectRole)
        box.setDefaultButton(refuse)
        box.setEscapeButton(refuse)
        box.exec()
        return box.clickedButton() is accept

    def _set_property(self, name: str, value: bool) -> None:
        try:
            setattr(self.engine, name, value)
        except Exception as e:
            traceback.print_exc()
            self.show_message(f"Couldn't change {name.replace('_', ' ')}: {e}")
        self.refresh()

    def _toggle_create(self) -> None:
        self._set_property("auto_create", self.create_switch.isChecked())

    def _toggle_pause(self) -> None:
        self.bridge.call("unpause" if self.data.status.get("paused") else "pause")

    # ---------- keeping up with the engine ----------

    def _on_events(self, events: list) -> None:
        try:
            self.live_page.on_events(events)
            self.activity_page.on_events(events)
            self.jobs_page.on_events(events)
            self.applied_page.on_events(events)
        except Exception as e:
            traceback.print_exc()
            self.show_message(f"Couldn't show an update: {e}")
        if not self._soon.isActive():
            self._soon.start()

    def refresh(self) -> None:
        try:
            jobs = self.engine.jobs.all()
            questions = self.engine.questions.all()
            self.data = Snapshot(jobs, {r.key: r for r in jobs}, [q for q in questions if q.status == "open"],
                                 self.engine.status(), regenerable(jobs, questions))
            self._refresh_top()
            for page in self.pages.values():
                page.refresh(self.data, visible=page is self.stack.currentWidget())
            self._refresh_nav()
            self._notify()
        except Exception as e:
            traceback.print_exc()
            self.show_message(f"Couldn't refresh the window: {e}")

    def _refresh_top(self) -> None:
        s = self.data.status
        self.create_switch.setChecked(bool(self.engine.auto_create))
        self.count_label.setText(f"{s.get('built_today', 0)} of {s.get('cap', 0)}")
        self.pause_button.setText("Resume" if s.get("paused") else "Pause")
        self.find_button.setEnabled(not s.get("discovering"))
        self.find_button.setText("Finding…" if s.get("discovering") else "Find listings")
        usage = s.get("token_usage") or {}
        latest = next(reversed(usage.values()), None) if usage else None
        if latest:
            used = max(0, int(latest.get("used", 0)))
            limit = max(1, int(latest.get("context_window", 200_000)))
            self.token_label.setText(f"Claude session  {used:,} / {limit:,} tokens")
            self.token_bar.setValue(min(100, round(100 * used / limit)))
            self.token_bar.setToolTip(f"{used:,} of {limit:,} context tokens")
            self.token_label.show()
            self.token_bar.show()
        else:
            self.token_label.hide()
            self.token_bar.hide()
        self.status_label.setText(self.status_text())

    def status_text(self) -> str:
        s, jobs = self.data.status, self.data.by_key

        def names(keys) -> str:
            found = [jobs[k].listing.get("company", "a job") for k in keys if k in jobs]
            if not found:
                return f"{len(keys)} job{'s' if len(keys) != 1 else ''}"
            return ", ".join(found[:3]) + (f" and {len(found) - 3} more" if len(found) > 3 else "")

        parts = []
        if s.get("discovering"):
            parts.append("Looking for new listings")
        if s.get("building"):
            parts.append(f"Creating documents for {names(s['building'])}")
        running = "  ·  ".join(parts)
        lead = []
        if s.get("paused"):
            lead.append("Paused: nothing new will start until you press Resume")
        if s.get("limit_until"):
            lead.append(f"Claude usage limit reached, carrying on at {when(s['limit_until'])}")
        if s.get("idle_note"):
            lead.append(s["idle_note"])
        if not lead and not running:
            return "Nothing is running."
        return "  ·  ".join(lead + ([running] if running else []))

    def _refresh_nav(self) -> None:
        for i, (name, page) in enumerate(self.pages.items()):
            n = page.count(self.data)
            text = f"{name}   {n}" if n else name
            item = self.nav.item(i)
            if item.text() != text:
                item.setText(text)

    def _page_changed(self, row: int) -> None:
        if row < 0:
            return
        self.stack.setCurrentIndex(row)
        page = self.stack.currentWidget()
        page.refresh(self.data, visible=True)

    def goto(self, page: str, key: str = "") -> None:
        self.nav.setCurrentRow(list(self.pages).index(page))
        if key:
            self.pages[page].select(key)

    # ---------- telling the user ----------

    def show_message(self, message: str) -> None:
        self.banner.show_message(message)

    def _notify(self) -> None:
        """One Windows notification when something new starts waiting for the user."""
        waiting = waiting_for_you(self.data.jobs)
        if self._waiting is None:                  # what was already waiting at start is on screen
            self._waiting = set(waiting)
            return
        fresh = [waiting[k] for k in waiting.keys() - self._waiting]
        self._waiting = set(waiting)
        if not fresh:
            return
        text = waiting_text(fresh)
        self.notified = (self.notified + [text])[-20:]
        if self.tray:
            self.tray.showMessage("Skills2Market needs you", text, theme.app_icon(), 8000)
        QApplication.alert(self)

    def _bring_up(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def regenerate(self, keys: list[str]) -> None:
        """Make these jobs' documents again with the user's answers."""
        for key in keys:
            self.bridge.call("regenerate", key)

    def open_file(self, path: str) -> None:
        if not path or not Path(path).exists():
            self.show_message(f"That file isn't there any more: {path or '(none)'}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve())))

    def open_url(self, url: str) -> None:
        if not url.lower().startswith(("http://", "https://")):
            self.show_message("This listing has no web address.")
            return
        QDesktopServices.openUrl(QUrl(url))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.nav.scheduleDelayedItemsLayout()      # rows measured before the style sheet applied

    # ---------- closing ----------

    def working(self) -> bool:
        s = self.data.status
        return bool(s.get("discovering") or s.get("building"))

    def closeEvent(self, event) -> None:
        self.refresh()
        if not self.templates_page.can_leave():
            event.ignore()
            return
        if self.working() and not self.confirm(
                "Close while work is running?",
                f"{self.status_text()}\n\nClosing stops it. Finished documents and answers are kept.",
                "Close Skills2Market", "Keep it open"):
            event.ignore()
            return
        self.store.setValue("geometry", self.saveGeometry())
        self._poll.stop()
        self._soon.stop()
        self.hide()
        if self.tray:
            self.tray.hide()
        self.bridge.close()
        try:
            self.engine.shutdown()
        except Exception:
            traceback.print_exc()
        event.accept()
