"""Light and dark colours and the style sheet. Follows the Windows setting."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle

LIGHT = dict(window="#f5f6f8", base="#ffffff", alt="#f7f8fa", text="#1b2027", muted="#566170", border="#d5dae1",
             hover="#eaeef4", accent="#1c5fc4", on_accent="#ffffff", select="#dbe8fc", add="#cdeed5",
             remove="#fadada", warn="#fff2cc", warn_border="#b98207", bad="#b3261e", off="#aab2bd")
DARK = dict(window="#1b1d21", base="#24272c", alt="#292d33", text="#e8eaee", muted="#a7b0bc", border="#3a4048",
            hover="#31363e", accent="#6ea8ff", on_accent="#0c1626", select="#2b4368", add="#1e4d2e",
            remove="#5c2a2d", warn="#42361a", warn_border="#c99a2e", bad="#ff8a80", off="#59616c")

colors: dict[str, str] = dict(LIGHT)


def stylesheet(c: dict) -> str:
    return f"""
QWidget {{ color: {c['text']}; }}
QMainWindow, QDialog, #page {{ background: {c['window']}; }}
QToolTip {{ background: {c['base']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}

#topbar {{ background: {c['base']}; border-bottom: 1px solid {c['border']}; }}
#statusline {{ background: {c['alt']}; border-bottom: 1px solid {c['border']}; }}
#nav {{ background: {c['window']}; border: none; border-right: 1px solid {c['border']}; padding: 8px 6px; outline: 0; }}
#nav::item {{ padding: 9px 10px; border-radius: 6px; margin: 1px 0; }}
#nav::item:hover {{ background: {c['hover']}; }}
#nav::item:selected {{ background: {c['select']}; color: {c['text']}; font-weight: 600; }}

QLabel[role="title"] {{ font-size: 16pt; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: 12pt; font-weight: 600; }}
QLabel[role="strong"] {{ font-weight: 600; }}
QLabel[role="muted"] {{ color: {c['muted']}; }}
QLabel[role="caption"] {{ color: {c['muted']}; font-size: 9pt; }}
QLabel[role="count"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="badge"] {{ border: 1px solid {c['border']}; border-radius: 4px; padding: 1px 7px; font-size: 9pt; }}
QLabel[role="badge-applied"] {{ border: 1px solid {c['accent']}; background: {c['select']}; border-radius: 4px;
    padding: 1px 7px; font-size: 9pt; font-weight: 600; }}
QLabel[role="badge-failed"] {{ border: 2px dashed {c['bad']}; color: {c['bad']}; border-radius: 4px;
    padding: 0px 6px; font-size: 9pt; font-weight: 600; }}

QFrame[role="card"] {{ background: {c['base']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QFrame[role="warn"] {{ background: {c['warn']}; border: 1px solid {c['warn_border']}; border-radius: 6px; }}
QFrame[role="warn"] QLabel {{ background: transparent; border: none; }}
QFrame[role="card"] QLabel[role="muted"], QFrame[role="card"] QLabel[role="caption"] {{ border: none; }}

QPushButton {{ background: {c['base']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 6px 13px; }}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:pressed {{ background: {c['select']}; }}
QPushButton:focus {{ border: 2px solid {c['accent']}; padding: 5px 12px; }}
QPushButton:disabled {{ color: {c['off']}; background: transparent; }}
QPushButton[role="primary"] {{ background: {c['accent']}; border-color: {c['accent']}; color: {c['on_accent']};
    font-weight: 600; }}
QPushButton[role="primary"]:hover {{ border-color: {c['text']}; }}
QPushButton[role="primary"]:focus {{ border: 2px solid {c['text']}; }}
QPushButton[role="primary"]:disabled {{ background: {c['alt']}; border-color: {c['border']}; color: {c['off']}; }}
QPushButton::menu-indicator {{ width: 0px; }}

QLineEdit, QPlainTextEdit {{ background: {c['base']}; border: 1px solid {c['border']};
    border-radius: 6px; padding: 5px 8px; selection-background-color: {c['accent']};
    selection-color: {c['on_accent']}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {c['accent']}; }}

QTableView, QListWidget, QTextBrowser, QScrollArea[role="box"] {{ background: {c['base']};
    border: 1px solid {c['border']}; border-radius: 8px; }}
QProgressBar#tokenUsage {{ background: {c['base']}; border: 1px solid {c['border']}; border-radius: 4px; }}
QProgressBar#tokenUsage::chunk {{ background: {c['accent']}; border-radius: 4px; }}
QTableView {{ gridline-color: transparent; alternate-background-color: {c['alt']};
    selection-background-color: {c['select']}; selection-color: {c['text']}; }}
QTableView::item {{ padding: 3px 6px; }}
QTableView:focus, QListWidget:focus, QTextBrowser:focus {{ border: 1px solid {c['accent']}; }}
QHeaderView::section {{ background: {c['base']}; color: {c['muted']}; border: none;
    border-bottom: 1px solid {c['border']}; padding: 6px; font-weight: 600; }}
QListWidget {{ outline: 0; padding: 3px; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 5px; }}
QListWidget::item:selected {{ background: {c['select']}; color: {c['text']}; }}
#nav:focus {{ border: none; border-right: 1px solid {c['border']}; }}
#cards, #cards:focus {{ background: transparent; border: none; padding: 0; }}
#cards::item {{ background: {c['base']}; border: 1px solid {c['border']}; margin: 3px; padding: 7px 10px; }}
#cards::item:selected {{ background: {c['select']}; border: 2px solid {c['accent']}; padding: 6px 9px; }}
#plainscroll, #plainscroll > QWidget > QWidget {{ background: transparent; border: none; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; padding: 6px 12px;
    color: {c['muted']}; }}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom: 2px solid {c['accent']}; font-weight: 600; }}
QTabBar::tab:focus {{ background: {c['hover']}; }}
QSplitter::handle {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle {{ background: {c['off']}; border-radius: 4px; min-height: 28px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenu {{ background: {c['base']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['select']}; }}
QMenu::item:disabled {{ color: {c['off']}; }}
"""


class Indicators(QProxyStyle):
    """Tick boxes and radio buttons with an edge that shows in dark mode too."""

    def drawPrimitive(self, element, option, painter, widget=None) -> None:
        radio = element == QStyle.PE_IndicatorRadioButton
        if not radio and element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorItemViewItemCheck):
            return super().drawPrimitive(element, option, painter, widget)
        on = bool(option.state & QStyle.State_On)
        enabled = bool(option.state & QStyle.State_Enabled)
        r = QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        focused = bool(option.state & QStyle.State_HasFocus)
        edge = colors["accent"] if on or focused else colors["muted" if enabled else "off"]
        painter.setPen(QPen(QColor(edge), 2.0 if focused else 1.2))
        painter.setBrush(QColor(colors["accent"] if on and not radio else colors["base"]))
        painter.drawEllipse(r) if radio else painter.drawRoundedRect(r, 3, 3)
        if on and radio:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(colors["accent"]))
            painter.drawEllipse(r.center(), r.width() / 4, r.height() / 4)
        elif on:
            painter.setPen(QPen(QColor(colors["on_accent"]), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline([QPointF(r.left() + r.width() * x, r.top() + r.height() * y)
                                  for x, y in ((0.22, 0.52), (0.43, 0.72), (0.78, 0.3))])
        painter.restore()


def apply(app: QApplication, dark: bool) -> None:
    colors.clear()
    colors.update(DARK if dark else LIGHT)
    c = colors
    pal = QPalette()
    for role, name in [(QPalette.Window, "window"), (QPalette.WindowText, "text"), (QPalette.Base, "base"),
                       (QPalette.AlternateBase, "alt"), (QPalette.Text, "text"), (QPalette.Button, "base"),
                       (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"),
                       (QPalette.HighlightedText, "on_accent"), (QPalette.ToolTipBase, "base"),
                       (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "muted"),
                       (QPalette.Link, "accent"), (QPalette.Accent, "accent")]:
        pal.setColor(role, QColor(c[name]))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor(c["off"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(c))


def system_is_dark(app: QApplication) -> bool:
    return app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def install(app: QApplication) -> None:
    app.setStyle(Indicators("Fusion"))
    font = QFont("Segoe UI")
    font.setPointSizeF(10)
    app.setFont(font)
    apply(app, system_is_dark(app))
    app.styleHints().colorSchemeChanged.connect(lambda _: apply(app, system_is_dark(app)))


def app_icon() -> QIcon:
    """A sheet of paper with a tick, drawn here so there is no image file to ship."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(LIGHT["accent"]))
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(17, 11, 30, 42), 4, 4)
    p.setPen(QPen(QColor(LIGHT["accent"]), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(23, 33), QPointF(30, 40), QPointF(41, 25)])
    p.end()
    return QIcon(pix)
