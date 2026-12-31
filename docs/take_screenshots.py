"""Take the README's screenshots again: python docs/take_screenshots.py

Demo mode only: made-up jobs and a made-up student, in a temporary folder. Each picture is the app's own
window drawn by Qt, so nothing else on the screen can get in. Look at every picture before committing it.
To add a page, add a function to SHOTS and use the picture in README.md.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "screenshots"
os.environ.update(QT_QPA_PLATFORM="windows", QT_ENABLE_HIGHDPI_SCALING="0", QT_SCALE_FACTOR="1.25",
                  SKILLS2MARKET_DATA=tempfile.mkdtemp(prefix="skills2market-shots-"))
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from skills2market.gui import theme  # noqa: E402
from skills2market.gui.demo import FakeEngine  # noqa: E402
from skills2market.gui.window import MainWindow  # noqa: E402


def job(window, company: str) -> str:
    return next(r.key for r in window.data.jobs if r.listing["company"] == company)


def setup(window) -> None:
    window.goto("Set up")


def jobs(window) -> None:
    window.goto("Jobs", job(window, "Halyard Maps"))


def live(window) -> None:
    window.goto("Live", job(window, "Northwind Transit"))


def questions(window) -> None:
    window.goto("Questions")


def skill_gaps(window) -> None:
    window.goto("Your profile")
    window.profile_page.tabs.setCurrentIndex(0)


def review(window) -> None:
    window.goto("Your profile")
    page = window.profile_page
    page.tabs.setCurrentIndex(1)
    page.add_tab.table.selectRow(next(i for i, x in enumerate(page.add_tab.items) if x.state == "review"))
    page.add_tab.review_button.click()


SHOTS = {"setup": setup, "jobs": jobs, "live": live, "questions": questions, "skill-gaps": skill_gaps, "review": review}


def main() -> None:
    app = QApplication([])
    theme.install(app)
    theme.apply(app, dark=False)
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="skills2market-shots-", ignore_cleanup_errors=True) as tmp:
        engine = FakeEngine(root=Path(tmp))
        window = MainWindow(engine, demo=True, store=QSettings(str(Path(tmp) / "w.ini"), QSettings.IniFormat))
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.resize(1280, 800)
        window.show()
        engine.advance(14.5)                     # far enough into the script for the first changes to show
        for name, go in SHOTS.items():
            go(window)
            for _ in range(3):
                window.refresh()
                window.profile_page.wait()
                app.processEvents()
            window.grab().save(str(OUT / f"{name}.png"))
            print(f"docs/screenshots/{name}.png")
        window.confirm = lambda *a, **k: True    # closing asks first while the demo is "working"
        window.close()


if __name__ == "__main__":
    main()
