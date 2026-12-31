"""Edit the LaTeX sources used for newly generated resumes and cover letters."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QMessageBox, QPlainTextEdit,
                               QVBoxLayout, QWidget)

from skills2market.gui.common import button, label


TEMPLATES = (
    ("Resume template", "resume_builder/templates/student_resume_template.tex"),
    ("Cover letter template", "resume_builder/templates/student_letter_template.tex"),
    ("Long research resume template", "resume_builder/templates/resume_template.tex"),
    ("Resume layout (resume.cls)", "resume_builder/templates/resume.cls"),
    ("CV template", "resume_builder/templates/cv_template.tex"),
    ("CV layout (cv.cls)", "resume_builder/templates/cv.cls"),
    ("Research cover letter template", "resume_builder/templates/coverletter_template.tex"),
)
PREVIEW_SOURCE = {
    "resume_builder/templates/resume.cls": "resume_builder/templates/resume_template.tex",
    "resume_builder/templates/cv.cls": "resume_builder/templates/cv_template.tex",
}


class TemplatesPage(QWidget):
    """A persistent editor for the kit's actual document templates and layouts."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.path: Path | None = None
        self.saved_text = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(10)
        outer.addWidget(label("Templates", "title"))
        outer.addWidget(label(
            "Edit the LaTeX template and layout files used for new resumes, CVs, and cover letters. "
            "Changes are saved permanently in your resume kit.", "muted", wrap=True))

        card = QFrame()
        card.setProperty("role", "card")
        box = QVBoxLayout(card)
        box.setContentsMargins(14, 12, 14, 14)
        box.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(label("File", "strong"))
        self.selector = QComboBox()
        self.selector.setAccessibleName("Template file")
        self.selector.setMinimumWidth(280)
        for name, rel in TEMPLATES:
            self.selector.addItem(name, rel)
        self.selector.currentIndexChanged.connect(self._select)
        row.addWidget(self.selector)
        row.addStretch(1)
        self.status = label("", "muted")
        row.addWidget(self.status)
        box.addLayout(row)

        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Template source")
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setTabStopDistance(32)
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.editor.textChanged.connect(self._changed)
        box.addWidget(self.editor, 1)

        actions = QHBoxLayout()
        self.preview_button = button("Preview", self._preview)
        actions.addWidget(self.preview_button)
        self.reload_button = button("Reload saved file", self._reload)
        actions.addWidget(self.reload_button)
        actions.addStretch(1)
        self.save_button = button("Save changes", self._save, primary=True)
        actions.addWidget(self.save_button)
        box.addLayout(actions)
        outer.addWidget(card, 1)
        self._load()

    def count(self, data) -> int:
        return 0

    def refresh(self, data, visible: bool = True) -> None:
        pass

    def _file_path(self, index: int | None = None) -> Path:
        index = self.selector.currentIndex() if index is None else index
        return self.app.engine.settings.kit_path / self.selector.itemData(index)

    def _where(self) -> str:
        return str(self.selector.currentData() or "")

    def _is_dirty(self) -> bool:
        return self.editor.toPlainText() != self.saved_text

    def _changed(self) -> None:
        dirty = self._is_dirty()
        self.save_button.setEnabled(dirty)
        self.status.setText("Unsaved changes" if dirty else self._where())

    def _confirm_discard(self) -> bool:
        if not self._is_dirty():
            return True
        answer = QMessageBox.question(
            self, "Unsaved template changes", "Save your changes before switching files?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self._save()
        return answer == QMessageBox.Discard

    def _select(self, index: int) -> None:
        if index < 0:
            return
        if self.path is not None and not self._confirm_discard():
            self.selector.blockSignals(True)
            self.selector.setCurrentIndex(next(
                i for i in range(self.selector.count()) if self._file_path(i) == self.path))
            self.selector.blockSignals(False)
            return
        self._load()

    def _load(self) -> None:
        self.path = self._file_path()
        try:
            self.saved_text = self.path.read_text(encoding="utf-8")
        except OSError as e:
            self.saved_text = ""
            self.app.show_message(f"Couldn't read {self.path.name}: {e}")
        self.editor.blockSignals(True)
        self.editor.setPlainText(self.saved_text)
        self.editor.blockSignals(False)
        self.save_button.setEnabled(False)
        self.status.setText(self._where())

    def _reload(self) -> None:
        if self._confirm_discard():
            self._load()

    def _save(self) -> bool:
        if self.path is None:
            return False
        try:
            self.path.write_text(self.editor.toPlainText(), encoding="utf-8", newline="\n")
        except OSError as e:
            self.app.show_message(f"Couldn't save {self.path.name}: {e}")
            return False
        self.saved_text = self.editor.toPlainText()
        self._changed()
        self.status.setText(f"Saved {self._where()}")
        return True

    def _preview(self) -> None:
        """Compile the selected LaTeX source in an isolated temp folder and open its PDF."""
        source = self._file_path()
        if source.suffix != ".tex":
            rel = PREVIEW_SOURCE.get(str(self.selector.currentData()))
            if not rel:
                self.app.show_message("Choose a resume, CV, or cover letter template to preview its layout.")
                return
            source = self.app.engine.settings.kit_path / rel
        if self._is_dirty():
            if not self._save():
                return
        preview_dir = Path(tempfile.gettempdir()) / "skills2market-preview"
        preview_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="preview-", dir=preview_dir))
        shutil.copy2(source, work / source.name)
        cls_name = "cv.cls" if "cv_template" in source.name else "resume.cls"
        cls_path = source.parent / cls_name
        if cls_path.exists():
            shutil.copy2(cls_path, work / cls_name)
        try:
            result = subprocess.run(["pdflatex", "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error",
                                     source.name],
                                    cwd=work, capture_output=True, text=True, timeout=45, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.app.show_message(f"Couldn't build the preview: {e}")
            return
        pdf = work / source.with_suffix(".pdf").name
        if result.returncode or not pdf.exists():
            log = work / source.with_suffix(".log").name
            details = log.read_text(encoding="utf-8", errors="replace")[-1800:] if log.exists() else result.stderr[-1800:]
            self.app.show_message(f"Preview couldn't compile. Check the LaTeX source.\n{details}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))

    def can_leave(self) -> bool:
        return self._confirm_discard()
