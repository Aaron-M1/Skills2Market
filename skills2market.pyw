"""Double-click to open the skills2market window."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from skills2market.gui import main
    sys.exit(main())
except ImportError as e:            # usually a missing package: say which, since there is no console
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, f"{e}\n\nRun setup.ps1 in this folder, then open Skills2Market from the Start menu.",
        "skills2market could not start", 0x10)
    sys.exit(1)
