"""The Settings and Activity pages."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit, QScrollArea,
                               QSlider, QSpinBox, QVBoxLayout, QWidget)

from skills2market.config import BUGS_URL, FEEDBACK_URL
from skills2market.gui import startup
from skills2market.gui.common import DOC_TEXT, button, label, number, stage_line, when
from skills2market.scoring import CRITERIA, RECOMMENDED_NAME, snapshot as scoring_snapshot, weights_from

# key, label, help, default, range (None for text)
SETTINGS = [
    ("Finding and creating", [
        ("term", "Internship term", "The season to look for, such as Summer 2027.", "Summer 2027", None),
        ("min_fit", "Lowest fit to keep", "Listings that score below this (out of 100) are left out.", 70, (0, 100)),
        ("packages_at_once", "Documents at the same time",
         "More is faster and uses your Claude limit faster.", 3, (1, 6)),
        ("packages_per_day", "Auto create, jobs per day",
         "Auto create stops here each day. Jobs you pick yourself aren't limited.", 10, (1, 100)),
    ]),
]


class Number(QSpinBox):
    """Scrolling the page must not change a number it passes over."""

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, event) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class SettingsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.editors: dict[str, QWidget] = {}
        self.scoring_sliders: dict[str, QSlider] = {}
        self.scoring_values = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 0, 0)
        outer.addWidget(label("Settings", "title"))
        scroll = QScrollArea()
        scroll.setObjectName("plainscroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 4, 16, 16)
        column.setSpacing(12)
        for heading, rows in SETTINGS:
            card = QFrame()
            card.setProperty("role", "card")
            form = QFormLayout(card)
            form.setContentsMargins(18, 14, 18, 14)
            form.setHorizontalSpacing(24)
            form.setVerticalSpacing(12)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            form.addRow(label(heading, "heading"))
            for key, name, help_text, _default, limits in rows:
                if limits:
                    editor = Number()
                    editor.setRange(*limits)
                    editor.setKeyboardTracking(False)
                    editor.setFixedWidth(100)
                    editor.valueChanged.connect(lambda v, k=key: self._set(k, v))
                else:
                    editor = QLineEdit()
                    editor.setFixedWidth(200)
                    editor.editingFinished.connect(
                        lambda k=key, w=editor: w.isModified() and self._set(k, w.text().strip()))
                editor.setAccessibleName(name)
                editor.setAccessibleDescription(help_text)
                self.editors[key] = editor
                title = QWidget()
                stack = QVBoxLayout(title)
                stack.setContentsMargins(0, 0, 0, 0)
                stack.setSpacing(1)
                stack.addWidget(label(name, "strong"))
                stack.addWidget(label(help_text, "caption", wrap=True))
                title.setMinimumWidth(380)
                title.setMaximumWidth(460)
                form.addRow(title, editor)
            column.addWidget(card)

        scoring_card = QFrame()
        scoring_card.setProperty("role", "card")
        scoring_box = QVBoxLayout(scoring_card)
        scoring_box.setContentsMargins(18, 14, 18, 14)
        scoring_box.addWidget(label("Resume scoring", "heading"))
        scoring_box.addWidget(label("Adjust the influence of each existing critique criterion. Weights are "
                                    "normalized to a 100 point score when they do not add to 100.",
                                    "muted", wrap=True))
        scoring_row = QHBoxLayout()
        self.scoring_name = label(RECOMMENDED_NAME, "strong")
        scoring_row.addWidget(self.scoring_name)
        scoring_row.addStretch(1)
        scoring_row.addWidget(button("Restore recommended default", lambda: self.app.bridge.call(
            "use_recommended_scoring_weights")))
        scoring_box.addLayout(scoring_row)
        for key, title, _default in CRITERIA:
            row = QHBoxLayout()
            name = label(title, "strong")
            name.setMinimumWidth(190)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 100)
            slider.setAccessibleName(f"{title} weight")
            value = label("", "strong")
            value.setMinimumWidth(42)
            slider.valueChanged.connect(lambda _v, k=key: self._set_scoring_weights())
            row.addWidget(name)
            row.addWidget(slider, 1)
            row.addWidget(value)
            scoring_box.addLayout(row)
            self.scoring_sliders[key] = slider
            self.scoring_values[key] = value
        column.addWidget(scoring_card)

        help_card = QFrame()
        help_card.setProperty("role", "card")
        help_box = QVBoxLayout(help_card)
        help_box.setContentsMargins(18, 14, 18, 14)
        help_box.addWidget(label("Feedback and bugs", "heading"))
        help_box.addWidget(label("Both open in your browser, and the app sends nothing itself. Bug reports are public: "
                                 "leave out your resume, personal details and any screenshot you haven't checked.",
                                 "muted", wrap=True))
        help_row = QHBoxLayout()
        self.feedback = button("Send feedback", lambda: self.app.open_url(FEEDBACK_URL))
        self.report_bug = button("Report a bug", lambda: self.app.open_url(BUGS_URL))
        help_row.addWidget(self.feedback)
        help_row.addWidget(self.report_bug)
        help_row.addStretch(1)
        help_box.addLayout(help_row)
        column.addWidget(help_card)

        self.start = QCheckBox("Open Skills2Market when I sign in to Windows")
        self.start.clicked.connect(self._startup)
        self.start.setVisible(startup.supported() and not app.demo)
        column.addWidget(self.start)
        column.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    def count(self, data) -> int:
        return 0

    def refresh(self, data, visible: bool = True) -> None:
        if not visible:
            return
        if startup.supported():
            self.start.setChecked(startup.is_on())
        settings = self.app.engine.settings
        weights = weights_from(settings)
        selected = scoring_snapshot(weights)
        self.scoring_name.setText(selected["name"])
        for key, slider in self.scoring_sliders.items():
            slider.blockSignals(True)
            slider.setValue(weights[key])
            slider.blockSignals(False)
            self.scoring_values[key].setText(f"{weights[key]}%")
        for _, rows in SETTINGS:
            for key, _name, _help, default, limits in rows:
                editor = self.editors[key]
                if editor.hasFocus():
                    continue
                value = settings.get(key, default)
                editor.blockSignals(True)
                if limits:
                    editor.setValue(int(value))
                elif editor.text() != str(value):
                    editor.setText(str(value))
                editor.blockSignals(False)

    def _set(self, key: str, value) -> None:
        if value == "":
            return
        self.app.bridge.call("set_setting", key, value)

    def _set_scoring_weights(self) -> None:
        weights = {key: slider.value() for key, slider in self.scoring_sliders.items()}
        for key, value in weights.items():
            self.scoring_values[key].setText(f"{value}%")
        self.scoring_name.setText(scoring_snapshot(weights)["name"])
        self.app.bridge.call("set_setting", "scoring_weights", weights)

    def _startup(self, on: bool) -> None:
        try:
            startup.turn(on)
        except OSError as e:
            self.app.show_message(f"Couldn't change the Windows startup list: {e}")
        self.refresh(self.app.data)


class ActivityPage(QWidget):
    """A plain running log of everything the app did."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 14)
        head = QHBoxLayout()
        head.addWidget(label("Activity", "title"))
        head.addStretch(1)
        head.addWidget(button("Check postings are still open", lambda: app.bridge.call("recheck")))
        box.addLayout(head)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(3000)
        self.text.setPlaceholderText("Nothing has happened yet since you opened the app. "
                                     "What Skills2Market does is listed here as it happens.")
        self.text.setAccessibleName("Activity log")
        box.addWidget(self.text, 1)

    def count(self, data) -> int:
        return 0

    def refresh(self, data, visible: bool = True) -> None:
        pass

    def line(self, ev) -> str:
        d = ev.data
        if ev.kind in ("log", "step"):
            text = d.get("text", "")
        elif ev.kind == "stage":
            text = stage_line(d.get("stage", ""), d.get("note", ""))
        elif ev.kind == "score":
            text = f"Score {number(d.get('score'), 1)}"
        elif ev.kind == "tweak" and d.get("state") == "failed":
            text = f"A change to the {DOC_TEXT.get(d.get('doc'), 'document').lower()} could not be applied"
        else:
            return ""
        if not text:
            return ""
        rec = self.app.data.by_key.get(ev.key)
        who = f"{rec.listing.get('company', '')}: " if rec else ""
        return f"{when(ev.at)}   {who}{' '.join(str(text).split())}"

    def on_events(self, events) -> None:
        lines = [line for line in map(self.line, events[-500:]) if line]
        if lines:
            self.text.appendPlainText("\n".join(lines))
