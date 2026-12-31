"""Is this PC ready? The checks behind the Check setup page and `python -m skills2market doctor`.

Nothing here installs or changes anything, except `install_missing_packages`, which the user asks for by name.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from skills2market import claude
from skills2market.config import REPO_ROOT

OK, WARN, FIX = "ok", "warn", "fix"

CLAUDE_HELP = "https://code.claude.com/docs/en/setup"
PLANS = "https://claude.com/pricing"
API_KEYS = "https://platform.claude.com/settings/keys"
GIT_DOWNLOAD = "https://git-scm.com/downloads/win"
MIKTEX_DOWNLOAD = "https://miktex.org/download"

EXAMPLES = REPO_ROOT / "kit" / "resume_builder" / "examples" / "output"       # a made-up person's documents
TEMPLATES = REPO_ROOT / "kit" / "resume_builder" / "templates"


@dataclass
class Check:
    name: str
    state: str                              # OK, WARN (works, but read this) or FIX (packages can't be made)
    text: str
    links: tuple[tuple[str, str], ...] = ()       # (button text, official page)
    command: str = ""                       # what to paste into PowerShell
    action: tuple[str, str] | None = None   # (button text, "sign_in" or "miktex_packages")


def check_claude(settings) -> Check:
    name = "Claude Code"
    try:
        found = claude.version(settings)
    except claude.ClaudeError:
        return Check(name, FIX, "Not installed. It writes and scores your documents. Paste this command into PowerShell "
                     "to run Anthropic's own installer, or open the guide.",
                     (("Open the install guide", CLAUDE_HELP),), "irm https://claude.ai/install.ps1 | iex")
    except (OSError, subprocess.TimeoutExpired):
        found = ""
    if not found:
        return Check(name, FIX, "Installed, but it didn't start. Install it again with this command.",
                     (("Open the install guide", CLAUDE_HELP),), "irm https://claude.ai/install.ps1 | iex")
    if claude.version_key(found) < claude.version_key(claude.TESTED):
        return Check(name, WARN, f"Version {found} is older than the one Skills2Market was tested with "
                     f"({claude.TESTED}). Update it with this command.", command="claude update")
    if found == claude.TESTED:
        return Check(name, OK, f"Version {found}, the one Skills2Market was tested with.")
    try:
        bare = claude.bare_by_default(settings)
    except (OSError, subprocess.TimeoutExpired):
        bare = False
    if bare:
        return Check(name, FIX, f"Version {found} no longer uses your Claude plan when another app starts it, so "
                     f"documents can't be made. Look for a newer Skills2Market. Until then, this command puts back "
                     f"version {claude.TESTED}, which works.", command=f"claude install {claude.TESTED}")
    return Check(name, OK, f"Version {found}. Skills2Market was tested with {claude.TESTED}, and newer ones "
                 "usually work. If documents fail, send a test message below.")


def check_sign_in(settings) -> Check:
    name = "Claude sign-in"
    try:
        info = claude.sign_in(settings)
    except claude.ClaudeError:
        return Check(name, FIX, "Install Claude Code first, then sign in.")
    except (OSError, subprocess.TimeoutExpired):
        info = {}
    if not info:
        return Check(name, WARN, "Claude Code didn't say whether you are signed in. Send a test message below to find out.")
    method, plan = info.get("authMethod"), str(info.get("subscriptionType") or "")
    if not info.get("loggedIn"):
        return Check(name, FIX, "Not signed in. The button opens Claude Code's own sign-in in a new window. "
                     "Skills2Market never sees your password. You need a paid Claude plan, or an API key (below).",
                     (("See Claude plans", PLANS),), "claude auth login", ("Sign in to Claude", "sign_in"))
    if claude.saved_key():
        if method == "api_key":
            return Check(name, OK, "Using the API key you saved. Anthropic bills it by use, separately from any Claude plan.")
        return Check(name, WARN, "You saved an API key, but Claude Code is set up to use another account first.")
    if method == "claude.ai":
        if plan.lower() == "free":
            return Check(name, FIX, "Signed in, but the free Claude plan doesn't include Claude Code.",
                         (("See Claude plans", PLANS),))
        return Check(name, OK, f"Signed in with your Claude {plan.capitalize() + ' ' if plan else ''}plan. "
                     "Documents use that plan's limits.")
    if method == "oauth_token":
        return Check(name, OK, "Signed in with a Claude token set on this PC.")
    return Check(name, WARN, "Signed in, but not with a Claude plan. What you make may be billed by use.")


def git_bash() -> Path | None:
    """bash.exe from Git for Windows, looked for where Claude Code looks."""
    if chosen := os.environ.get("CLAUDE_CODE_GIT_BASH_PATH"):
        if Path(chosen).is_file():
            return Path(chosen)
    roots = []
    if os.name == "nt":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\GitForWindows") as key:
                    roots.append(Path(winreg.QueryValueEx(key, "InstallPath")[0]))
            except OSError:
                pass
    if git := shutil.which("git"):
        roots.append(Path(git).resolve().parent.parent)              # Git\cmd\git.exe
    return next((r / "bin" / "bash.exe" for r in roots if (r / "bin" / "bash.exe").is_file()), None)


def check_git() -> Check:
    if git_bash():
        return Check("Git for Windows", OK, "Installed. Claude Code uses its Bash to run the document checks.")
    return Check("Git for Windows", FIX, "Not installed. Claude Code needs the Bash that comes with it to make and check "
                 "your documents. The installer's own choices are fine. You don't need a GitHub account.",
                 (("Get Git for Windows", GIT_DOWNLOAD),))


def _initexmf(*args: str) -> str:
    p = subprocess.run([shutil.which("initexmf"), *args], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL, creationflags=claude.NO_WINDOW)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[-300:] or "MiKTeX didn't accept the change")
    return p.stdout.strip()


def check_latex() -> Check:
    name = "MiKTeX"
    if not shutil.which("pdflatex"):
        return Check(name, FIX, "Not installed. It turns your documents into PDFs. In its installer, set \"Install missing "
                     "packages on-the-fly\" to Always. Afterwards, open MiKTeX Console and install its updates.",
                     (("Get MiKTeX", MIKTEX_DOWNLOAD),))
    if not shutil.which("initexmf"):
        return Check(name, OK, "Another LaTeX program is installed. Make the test documents below to check that it "
                     "has everything.")
    try:
        always = _initexmf("--show-config-value=[MPM]AutoInstall") == "1"
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        always = False
    if not always:
        return Check(name, FIX, "Installed, but it isn't set to add missing packages by itself, so making a PDF can stop "
                     "halfway. The button turns that on. Packages come from MiKTeX's own servers.",
                     action=("Turn it on", "miktex_packages"))
    return Check(name, OK, "Installed, and it adds missing packages by itself.")


def install_missing_packages() -> None:
    """MiKTeX's own "install missing packages: always" setting, for this Windows user."""
    _initexmf("--set-config-value=[MPM]AutoInstall=1")


def run_all(settings) -> list[Check]:
    claude.add_known_folders()
    return [check_claude(settings), check_sign_in(settings), check_git(), check_latex()]


def make_test_documents(timeout: float = 900) -> None:
    """Turn the made-up example resume and letter into PDFs. Raises RuntimeError when one can't be made.

    The first run can take minutes: MiKTeX downloads the fonts and packages the templates use."""
    claude.add_known_folders()
    if not shutil.which("pdflatex"):
        raise RuntimeError("MiKTeX isn't installed yet.")
    with tempfile.TemporaryDirectory(prefix="skills2market-check-", ignore_cleanup_errors=True) as tmp:
        shutil.copy2(TEMPLATES / "resume.cls", tmp)
        for name, title in (("resume", "resume"), ("cover_letter", "cover letter")):
            source = next(EXAMPLES.glob(f"*_{name}.tex"))
            shutil.copy2(source, tmp)
            try:
                p = subprocess.run([shutil.which("pdflatex"), "-no-shell-escape", "-interaction=nonstopmode",
                                    "-halt-on-error", source.name],
                                   cwd=tmp, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                   creationflags=claude.NO_WINDOW)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"The test {title} took too long. Check your internet connection and try again.")
            if p.returncode or not (Path(tmp) / source.name).with_suffix(".pdf").is_file():
                errors = [line for line in p.stdout.decode("utf-8", "replace").splitlines() if line.startswith("!")]
                raise RuntimeError(f"The test {title} couldn't be made. Open MiKTeX Console, choose Check for updates, "
                                   f"install them, then try again.{' MiKTeX said: ' + errors[0][1:].strip() if errors else ''}")
