"""Plain wording, text helpers and the small widgets every page uses."""
from __future__ import annotations

import difflib
import html
import re
from datetime import datetime

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

from skills2market.gui import theme

STAGE_TEXT = {
    "found": "New match", "queued": "Waiting to create", "building": "Creating documents",
    "ready": "Documents ready", "needs_you": "Needs you", "handed_off": "You applied",
    "skipped": "Skipped", "closed": "Posting closed", "failed": "Something went wrong",
}
WORKING = ("building",)
DOC_TEXT = {"resume": "Resume", "cover_letter": "Cover letter"}


def stage_text(stage: str) -> str:
    return STAGE_TEXT.get(stage, stage.replace("_", " ").capitalize())


def stage_line(stage: str, note: str = "") -> str:
    """One line for a change of stage: 'Needs you: ...' without saying it twice."""
    text = stage_text(stage)
    if not note:
        return text
    return note if note.startswith(text) else f"{text}: {note}"


def number(value, digits: int = 0) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def when(stamp: str) -> str:
    """'3:40 PM' today, 'Jun 3, 3:40 PM' otherwise. Anything unreadable is shown as it is."""
    try:
        t = datetime.fromisoformat(stamp)
    except (ValueError, TypeError):
        return stamp or ""
    clock = t.strftime("%I:%M %p").lstrip("0")
    return clock if t.date() == datetime.now().date() else f"{t:%b} {t.day}, {clock}"


def plain_tex(text: str) -> str:
    """Make a line of LaTeX readable: drop the markup, keep the words."""
    s = text or ""
    s = re.sub(r"\\href\{[^{}]*\}", "", s)
    s = re.sub(r"\\(?:vspace|hspace)\*?\{[^{}]*\}", "", s)
    for _ in range(3):
        s = re.sub(r"\\(?:textbf|textit|emph|underline|mbox|text|texttt|textsc)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\item\b\s*", "", s)
    s = s.replace(r"$\sim$", "~\0").replace(r"\textasciitilde{}", "~\0").replace(r"$\mu$", "µ")
    s = s.replace(r"$\times$", "×").replace(r"\textbar{}", "|").replace(r"$|$", "|")
    s = re.sub(r"\\([%&$#_{}])", r"\1", s)
    s = re.sub(r"~(?!\0)", " ", s).replace("\0", "")
    return s.replace("---", "—").replace("--", "–").replace("``", '"').replace("''", '"').strip()


def diff_parts(old: str, new: str) -> tuple[list, list]:
    """(before, after), each a list of (words, whether they changed)."""
    a, b = plain_tex(old).split(), plain_tex(new).split()
    before: list[tuple[str, bool]] = []
    after: list[tuple[str, bool]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        for out, words in ((before, a[i1:i2]), (after, b[j1:j2])):
            if words:
                out.append((" ".join(words), op != "equal"))
    return before, after


def word_diff(old: str, new: str) -> tuple[str, str]:
    """(before, after) as rich text. Removed words are struck through, added words underlined."""
    marks = (f"background-color:{theme.colors['remove']}; text-decoration:line-through;",
             f"background-color:{theme.colors['add']}; text-decoration:underline; font-weight:600;")
    return tuple(" ".join(f'<span style="{mark}">{html.escape(text)}</span>' if changed else html.escape(text)
                          for text, changed in side) for side, mark in zip(diff_parts(old, new), marks))


def waiting_for_you(jobs) -> dict:
    """Jobs that need the user now."""
    return {r.key: r for r in jobs if r.stage == "needs_you"}


def waiting_text(fresh: list) -> str:
    """One notification for what has just started waiting."""
    first = fresh[0]
    text = f"{first.listing.get('company', '')}: {first.note or 'needs you'}"
    return text + (f" ({len(fresh) - 1} more waiting)" if len(fresh) > 1 else "")


def label(text: str = "", role: str = "", wrap: bool = False, selectable: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    if role:
        w.setProperty("role", role)
    if wrap:
        w.setWordWrap(True)
        w.setMinimumWidth(1)
    if selectable:
        w.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return w


def tip(text: str) -> str:
    """Tooltip text as it is written. Qt would show a tag in a job title or an answer as formatting."""
    return f"<qt>{html.escape(text).replace(chr(10), '<br>')}</qt>" if text else ""


def button(text: str, slot=None, primary: bool = False, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if primary:
        b.setProperty("role", "primary")
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(lambda _=False: slot())
    return b


def set_role(widget: QWidget, role: str) -> None:
    """Change which style-sheet rule a widget follows."""
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if widget := item.widget():
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


class Switch(QAbstractButton):
    """An on/off switch that works with the keyboard (Space) and screen readers."""

    def __init__(self, name: str, description: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(name)
        self.setAccessibleDescription(description)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, _) -> None:
        c = theme.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QRectF(3, 3, 40, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"] if self.isChecked() else c["off"]))
        p.drawRoundedRect(track, 10, 10)
        p.setBrush(QColor(c["on_accent"] if self.isChecked() else "#ffffff"))
        x = track.right() - 17 if self.isChecked() else track.left() + 3
        p.drawEllipse(QRectF(x, track.top() + 3, 14, 14))
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c["accent"]), 1.5))
            p.drawRoundedRect(QRectF(1, 1, 44, 24), 12, 12)


class EmptyState(QWidget):
    """What a page shows when it has nothing: what that means and what to do next."""

    def __init__(self, title: str, text: str, action: QPushButton | None = None):
        super().__init__()
        box = QVBoxLayout(self)
        box.addStretch(1)
        self.title = label(title, "heading", wrap=True)
        self.text = label(text, "muted", wrap=True)
        for w in (self.title, self.text):
            w.setAlignment(Qt.AlignCenter)
        box.addWidget(self.title)
        box.addWidget(self.text)
        if action:
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(action)
            row.addStretch(1)
            box.addSpacing(8)
            box.addLayout(row)
        box.addStretch(2)
        box.setContentsMargins(40, 20, 40, 20)


class Banner(QFrame):
    """A message that doesn't stop anything; closes with its button."""

    def __init__(self):
        super().__init__()
        self.setProperty("role", "warn")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 8, 8)
        self.text = label(wrap=True, selectable=True)
        row.addWidget(self.text, 1)
        row.addWidget(button("Dismiss", self.hide), 0, Qt.AlignTop)
        self._lines: list[str] = []
        self.hide()

    def show_message(self, message: str) -> None:
        if not self.isVisible():
            self._lines.clear()
        if message not in self._lines:
            self._lines = (self._lines + [message])[-3:]
        self.text.setText("\n".join(self._lines))
        self.show()
