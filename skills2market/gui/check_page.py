"""The Check setup page: what is installed, what is missing, and the official place to get it."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from skills2market import checks, claude
from skills2market.checks import FIX, OK, WARN, Check
from skills2market.gui.common import button, clear_layout, label

STATE = {OK: ("Ready", "badge"), WARN: ("Read this", "badge-applied"), FIX: ("Needs fixing", "badge-failed")}
DEMO = [       # made up, so a picture of the demo shows nothing about the PC it was taken on
    Check("Claude Code", OK, f"Version {claude.TESTED}, the one Skills2Market was tested with."),
    Check("Claude sign-in", OK, "Signed in with your Claude Pro plan. Documents use that plan's limits."),
    Check("Git for Windows", OK, "Installed. Claude Code uses its Bash to run the document checks."),
    Check("MiKTeX", FIX, "Not installed. It turns your documents into PDFs. In its installer, set \"Install missing "
          "packages on-the-fly\" to Always. Afterwards, open MiKTeX Console and install its updates.",
          (("Get MiKTeX", checks.MIKTEX_DOWNLOAD),)),
]


class Task(QObject):
    """Runs one function on its own thread; `done` arrives on the window's thread."""
    done = Signal(object, object, object)          # callback, result, error

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self.done.connect(self._deliver, Qt.QueuedConnection)

    def run(self, fn, callback) -> None:
        threading.Thread(target=self._work, args=(fn, callback), name="check-setup", daemon=True).start()

    def _work(self, fn, callback) -> None:
        result = error = None
        try:
            result = fn()
        except Exception as e:                    # shown on the page
            if not isinstance(e, (claude.ClaudeError, RuntimeError, ValueError)):
                traceback.print_exc()
            error = e
        try:
            self.done.emit(callback, result, error)
        except RuntimeError:                      # the window has already gone
            pass

    @Slot(object, object, object)
    def _deliver(self, callback, result, error) -> None:
        callback(result, error)


class CheckPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.found: list[Check] = []
        self.checking = False
        self.task = Task(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 16, 0)
        head.addWidget(label("Check setup", "title"))
        head.addStretch(1)
        self.again = button("Check again", self.check, primary=True)
        head.addWidget(self.again)
        outer.addLayout(head)
        self.summary = label("", "muted", wrap=True)
        outer.addWidget(self.summary)

        scroll = QScrollArea()
        scroll.setObjectName("plainscroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 4, 16, 16)
        column.setSpacing(12)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(12)
        column.addLayout(self.rows)
        column.addWidget(self._tests_card())
        column.addWidget(self._key_card())
        column.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        if app.demo:
            self._show(DEMO, None)
        else:
            self.summary.setText("Checking…")
            QTimer.singleShot(0, self.check)

    # ---------- the cards ----------

    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setProperty("role", "card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(8)
        return card, box

    def _check_card(self, c: Check) -> QFrame:
        card, box = self._card()
        head = QHBoxLayout()
        head.addWidget(label(c.name, "heading"))
        head.addStretch(1)
        text, role = STATE[c.state]
        head.addWidget(label(text, role))
        box.addLayout(head)
        box.addWidget(label(c.text, wrap=True, selectable=True))
        if c.command:
            row = QHBoxLayout()
            line = QLineEdit(c.command)
            line.setReadOnly(True)
            line.setAccessibleName(f"Command for {c.name}")
            row.addWidget(line, 1)
            row.addWidget(button("Copy", lambda t=c.command: QApplication.clipboard().setText(t),
                                 tip="Copy, then paste into PowerShell and press Enter"))
            box.addLayout(row)
        if c.links or c.action:
            row = QHBoxLayout()
            if c.action:
                name, key = c.action
                row.addWidget(button(name, lambda k=key: self.act(k), primary=True))
            for name, url in c.links:
                row.addWidget(button(name, lambda u=url: self.app.open_url(u), tip=url))
            row.addStretch(1)
            box.addLayout(row)
        return card

    def _tests_card(self) -> QFrame:
        card, box = self._card()
        box.addWidget(label("Try it", "heading"))
        self.pdf_button, self.pdf_result = self._test_row(
            box, "Make test documents", self.test_pdf,
            "Makes a PDF resume and letter for a made-up person. The first time can take a few minutes, "
            "because MiKTeX downloads the fonts it needs.")
        self.claude_button, self.claude_result = self._test_row(
            box, "Send a test message", self.test_claude,
            "Sends Claude one short message, to prove that your sign-in works. It uses a tiny part of your limit.")
        return card

    def _test_row(self, box, name: str, slot, text: str):
        row = QHBoxLayout()
        b = button(name, slot)
        b.setMinimumWidth(170)
        row.addWidget(b, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.addWidget(label(text, "muted", wrap=True))
        result = label("", "strong", wrap=True, selectable=True)
        result.hide()
        words.addWidget(result)
        row.addLayout(words, 1)
        box.addLayout(row)
        return b, result

    def _key_card(self) -> QFrame:
        card, box = self._card()
        box.addWidget(label("Use an API key instead of a plan (optional)", "heading"))
        box.addWidget(label("Most people don't need this. Anthropic bills an API key by use, and one resume and letter can "
                            "cost several dollars. The key is kept in Windows Credential Manager on this PC and "
                            "is given only to Claude Code.", "muted", wrap=True))
        row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setPlaceholderText("sk-ant-…")
        self.key_edit.setAccessibleName("Anthropic API key")
        self.key_edit.returnPressed.connect(self.save_key)
        self.key_save = button("Save key", self.save_key)
        self.key_remove = button("Remove key", self.remove_key)
        row.addWidget(self.key_edit, 1)
        row.addWidget(self.key_save)
        row.addWidget(self.key_remove)
        row.addWidget(button("Get a key", lambda: self.app.open_url(checks.API_KEYS), tip=checks.API_KEYS))
        box.addLayout(row)
        self.key_result = label("", "strong", wrap=True)
        self.key_result.hide()
        box.addWidget(self.key_result)
        self.key_remove.hide()
        return card

    # ---------- checking ----------

    def check(self) -> None:
        if self.checking:
            return
        if self.app.demo:
            self._show(DEMO, None)
            return
        self.checking = True
        self.again.setEnabled(False)
        self.again.setText("Checking…")
        settings = self.app.engine.settings

        def look():
            return checks.run_all(settings), bool(claude.saved_key())
        self.task.run(look, self._checked)

    def _checked(self, result, error) -> None:
        self.checking = False
        self.again.setEnabled(True)
        self.again.setText("Check again")
        if error:
            self.summary.setText(f"The check didn't finish: {error}")
            return
        found, has_key = result
        self.key_remove.setVisible(has_key)
        first = not self.found
        self._show(found, first)

    def _show(self, found: list[Check], first: bool | None) -> None:
        self.found = found
        clear_layout(self.rows)
        for c in found:
            self.rows.addWidget(self._check_card(c))
        names = [c.name for c in found if c.state == FIX]
        if self.app.demo:
            text = "Demo: these results are made up. Open Skills2Market without the demo to check this PC."
        elif names:
            text = f"Fix {' and '.join(names) if len(names) < 3 else ', '.join(names)}, then choose Check again."
        else:
            text = "Everything needed is here. Try both tests below once before you make your first documents."
        self.summary.setText(text)
        if first and names and self.app.stack.currentWidget() is not self:
            self.app.show_message(f"Before you can make documents: {', '.join(names)}. Open Check setup to see what to do.")

    # ---------- buttons ----------

    def act(self, key: str) -> None:
        """A fix the user chose."""
        settings = self.app.engine.settings
        if key == "sign_in":
            self.task.run(lambda: claude.open_sign_in(settings), self._acted)
            self.summary.setText("Finish signing in in the new window, then choose Check again.")
        elif key == "miktex_packages":
            self.task.run(checks.install_missing_packages, lambda r, e: (self._acted(r, e), self.check()))

    def _acted(self, _result, error) -> None:
        if error:
            self.app.show_message(f"That didn't work: {error}")

    def _test(self, b, result, fn, good: str) -> None:
        if self.app.demo:
            self._say(result, "Demo: nothing was run.")
            return
        b.setEnabled(False)
        self._say(result, "Working…")

        def finish(_r, error) -> None:
            b.setEnabled(True)
            self._say(result, f"Didn't work. {error}" if error else good)
        self.task.run(fn, finish)

    def test_pdf(self) -> None:
        self._test(self.pdf_button, self.pdf_result, checks.make_test_documents, "Both test documents were made.")

    def test_claude(self) -> None:
        settings = self.app.engine.settings
        self._test(self.claude_button, self.claude_result, lambda: claude.send_test(settings), "Claude answered.")

    @staticmethod
    def _say(where, text: str) -> None:
        where.setText(text)
        where.show()

    def save_key(self) -> None:
        key = self.key_edit.text()
        self.key_edit.clear()                      # it isn't kept on screen, even when saving fails
        if self.app.demo:
            self._say(self.key_result, "Demo: nothing was saved.")
            return
        self.task.run(lambda: claude.save_key(key), lambda r, e: self._key_changed("Key saved.", e))

    def remove_key(self) -> None:
        self.task.run(claude.forget_key, lambda r, e: self._key_changed("Key removed.", e))

    def _key_changed(self, good: str, error) -> None:
        if error and not isinstance(error, ValueError):
            error = "Windows Credential Manager refused it."
        self._say(self.key_result, str(error or good))
        if not error:
            self.check()

    # ---------- what the window asks of a page ----------

    def count(self, data) -> int:
        return 0 if self.app.demo else sum(c.state == FIX for c in self.found)

    def refresh(self, data, visible: bool = True) -> None:
        pass
