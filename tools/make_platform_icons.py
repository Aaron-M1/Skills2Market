"""Draws the platform badges in skills2market/platform_icons/ from the table in skills2market/platforms.py."""
import os
import sys
from pathlib import Path

if os.name != "nt":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

from skills2market.platforms import ICONS, PLATFORMS

app = QGuiApplication([])
ICONS.mkdir(exist_ok=True)
for platform, (_, letters, colour, _) in PLATFORMS.items():
    image = QImage(64, 64, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(colour))
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    font = QFont("Segoe UI")
    font.setBold(True)
    font.setPixelSize({1: 42, 2: 32}.get(len(letters), 24))
    p.setFont(font)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(0, 0, 64, 62), Qt.AlignCenter, letters)
    p.end()
    image.save(str(ICONS / f"{platform}.png"))
print(f"{len(PLATFORMS)} badges in {ICONS}")
