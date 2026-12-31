"""The desktop window over skills2market. `python -m skills2market.gui` (add --demo to try it with made-up jobs)."""
from __future__ import annotations

import logging
import os
import sys
import traceback


def _log_to_file() -> None:
    """A double-clicked .pyw has no console: send output and errors to state/app/gui.log instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from skills2market.config import ensure_state_dir
    folder = ensure_state_dir() / "app"
    folder.mkdir(parents=True, exist_ok=True)
    stream = open(folder / "gui.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream
    logging.basicConfig(stream=stream, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv: list[str] | None = None) -> int:
    """Build the engine, show the window, run until it is closed."""
    argv = list(sys.argv[1:] if argv is None else argv)
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    _log_to_file()
    from PySide6.QtWidgets import QApplication, QMessageBox

    from skills2market.gui import theme
    from skills2market.gui.window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Skills2Market")
    theme.install(app)
    demo = "--demo" in argv
    try:
        if demo:
            from skills2market.gui.demo import FakeEngine
            engine = FakeEngine()
        else:
            from skills2market.engine import Engine
            engine = Engine()
        engine.start()                         # raises if the app is already open elsewhere
        window = MainWindow(engine, demo=demo)
        window.show()
    except Exception as e:                     # no console to show it on, so say it in a box
        traceback.print_exc()
        QMessageBox.critical(None, "Skills2Market could not start", f"{type(e).__name__}: {e}")
        return 1

    def report(kind, value, tb) -> None:
        traceback.print_exception(kind, value, tb)
        window.show_message(f"Something went wrong in the window: {kind.__name__}: {value}")

    sys.excepthook = report
    return app.exec()
