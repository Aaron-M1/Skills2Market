"""The setup checks, the optional API key, the Check setup page and setup.ps1, without the real programs."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from skills2market import checks, claude, cli
from skills2market.checks import FIX, OK, WARN
from skills2market.config import Settings

REPO = Path(__file__).resolve().parent.parent
KEY = "sk-ant-made-up-key-for-tests"
real_saved_key = claude.saved_key                # conftest replaces it in every test
windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")

FAKE = '''
import json, os, sys
from pathlib import Path
mode, args = os.environ.get("FAKE_MODE", ""), sys.argv[1:]
if args == ["--version"]:
    print(os.environ.get("FAKE_VERSION", "") + " (Claude Code)")
elif args[:2] == ["auth", "status"]:
    reply = json.loads(os.environ["FAKE_STATUS"])
    if os.environ.get("ANTHROPIC_API_KEY"):
        reply = {"loggedIn": True, "authMethod": "api_key"}
    print(json.dumps(reply))
    sys.exit(0 if reply.get("loggedIn") else 1)
elif "-p" in args:
    Path(os.environ["FAKE_LOG"]).write_text(json.dumps(dict(os.environ)))
    agents = [] if mode == "bare" else [p.stem for p in Path(".claude/agents").glob("*.md")]
    if "stream-json" in args:
        print(json.dumps({"type": "system", "subtype": "init", "agents": agents}))
    bad = mode in ("bare", "signed_out")
    print(json.dumps({"type": "result", "is_error": bad,
                      "result": "Not logged in \\u00b7 Please run /login" if bad else "OK"}))
    sys.exit(1 if bad else 0)
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(claude, "claude_argv", lambda s: [sys.executable, str(script)])
    monkeypatch.setattr(claude, "add_known_folders", lambda: None)
    monkeypatch.setenv("FAKE_VERSION", claude.TESTED)
    monkeypatch.setenv("FAKE_STATUS", '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "pro", '
                                      '"email": "someone@example.com"}')
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "env.json"))
    return tmp_path


def test_versions(fake, monkeypatch):
    s = Settings({})
    assert checks.check_claude(s).state == OK
    monkeypatch.setenv("FAKE_VERSION", "2.0.9")
    old = checks.check_claude(s)
    assert old.state == WARN and old.command == "claude update"
    monkeypatch.setenv("FAKE_VERSION", "99.0.0")
    assert checks.check_claude(s).state == OK
    monkeypatch.setenv("FAKE_VERSION", "")
    assert checks.check_claude(s).state == FIX


def test_a_version_that_ignores_the_plan_is_caught(fake, monkeypatch):
    """What happens when --bare becomes the default for `claude -p`."""
    monkeypatch.setenv("FAKE_VERSION", "99.0.0")
    monkeypatch.setenv("FAKE_MODE", "bare")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "made-up")
    c = checks.check_claude(Settings({}))
    assert c.state == FIX and c.command == f"claude install {claude.TESTED}"
    used = (fake / "env.json").read_text()
    assert "ANTHROPIC_AUTH_TOKEN" not in used and "CLAUDE_CONFIG_DIR" in used      # it can't reach a model
    with pytest.raises(claude.ClaudeError, match="Check setup page"):
        claude.send_test(Settings({}))


def test_not_installed(monkeypatch):
    monkeypatch.setattr(claude, "add_known_folders", lambda: None)
    s = Settings({"claude": {"command": "no-such-program-here"}})
    c = checks.check_claude(s)
    assert c.state == FIX and "claude.ai/install.ps1" in c.command and checks.check_sign_in(s).state == FIX


@pytest.mark.parametrize("status, state, words", [
    ('{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}', OK, "Claude Max plan"),
    ('{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "free"}', FIX, "free Claude plan"),
    ('{"loggedIn": false, "authMethod": "none"}', FIX, "Not signed in"),
    ('{"loggedIn": true, "authMethod": "third_party"}', WARN, "billed by use"),
    ('{}', WARN, "test message")])
def test_sign_in(fake, monkeypatch, status, state, words):
    monkeypatch.setenv("FAKE_STATUS", status)
    c = checks.check_sign_in(Settings({}))
    assert c.state == state and words in c.text


def test_the_account_is_not_kept(fake):
    assert claude.sign_in(Settings({})) == {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}


def test_the_key_goes_only_to_claude_code(fake, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-the-users-own-environment")
    monkeypatch.setenv("CLAUDE_CODE_SIMPLE", "1")
    env = claude.child_env()
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_SIMPLE" not in env
    assert env["PATH"].split(os.pathsep)[0] == str(Path(sys.executable).parent)
    monkeypatch.setattr(claude, "saved_key", lambda: KEY)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "other")
    env = claude.child_env()
    assert env["ANTHROPIC_API_KEY"] == KEY and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"
    assert KEY not in os.environ.values()
    c = checks.check_sign_in(Settings({}))
    assert c.state == OK and "API key" in c.text


@windows
def test_key_is_saved_and_removed(monkeypatch):
    """One clearly named entry in the real Credential Manager, deleted at the end."""
    monkeypatch.setattr(claude, "saved_key", real_saved_key)
    monkeypatch.setattr(claude, "KEY_SERVICE", "Skills2Market TEST (safe to delete)")
    try:
        with pytest.raises(ValueError):
            claude.save_key("hello")
        assert claude.saved_key() == ""
        claude.save_key(f"  {KEY}\n")
        assert claude.saved_key() == KEY
    finally:
        claude.forget_key()
    assert claude.saved_key() == ""
    claude.forget_key()                          # nothing there: no error


def test_new_programs_are_found_without_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "old"))
    (tmp_path / "new").mkdir()
    monkeypatch.setattr(claude, "known_folders", lambda: ["", str(tmp_path / "gone"), str(tmp_path / "new")] * 2)
    claude.add_known_folders()
    assert os.environ["PATH"].split(os.pathsep) == [str(tmp_path / "old"), str(tmp_path / "new")]


def test_latex(monkeypatch):
    have = {}
    monkeypatch.setattr(checks.shutil, "which", have.get)
    assert checks.check_latex().state == FIX and "Always" in checks.check_latex().text
    have["pdflatex"] = "x"
    assert checks.check_latex().state == OK      # another LaTeX program
    have["initexmf"] = "x"
    for value, state in (("1", OK), ("2", FIX), ("", FIX)):
        monkeypatch.setattr(checks, "_initexmf", lambda *a, v=value: v)
        c = checks.check_latex()
        assert c.state == state and bool(c.action) == (state == FIX)


@windows
def test_git_needs_its_bash(tmp_path, monkeypatch):
    import winreg

    def nothing(*a, **k):
        raise OSError
    monkeypatch.setattr(winreg, "OpenKey", nothing)
    monkeypatch.delenv("CLAUDE_CODE_GIT_BASH_PATH", raising=False)
    git = tmp_path / "Git" / "cmd" / "git.exe"
    git.parent.mkdir(parents=True)
    git.touch()
    monkeypatch.setattr(checks.shutil, "which", lambda name: str(git))
    assert checks.check_git().state == FIX       # some other git, without Bash
    (tmp_path / "Git" / "bin").mkdir()
    (tmp_path / "Git" / "bin" / "bash.exe").touch()
    assert checks.check_git().state == OK


def test_test_documents(monkeypatch):
    monkeypatch.setattr(claude, "add_known_folders", lambda: None)
    monkeypatch.setattr(checks.shutil, "which", lambda name: name)
    made = []

    def run(args, cwd, **kw):
        made.append(args[-1])
        assert (Path(cwd) / "resume.cls").is_file()
        if len(made) == 3:
            return subprocess.CompletedProcess(args, 1, stdout=b"...\n! Font missing.\n")
        (Path(cwd) / args[-1]).with_suffix(".pdf").touch()
        return subprocess.CompletedProcess(args, 0, stdout=b"")
    monkeypatch.setattr(checks.subprocess, "run", run)
    checks.make_test_documents()
    assert len(made) == 2
    with pytest.raises(RuntimeError, match="MiKTeX said: Font missing"):
        checks.make_test_documents()


def test_doctor(fake, monkeypatch, capsys):
    monkeypatch.setattr(checks, "run_all", lambda s: [checks.Check("MiKTeX", FIX, "Not installed.",
                                                                   (("Get MiKTeX", checks.MIKTEX_DOWNLOAD),))])
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "FIX   MiKTeX: Not installed." in out and checks.MIKTEX_DOWNLOAD in out and "Fix the items above" in out


# ---------- the page ----------

@pytest.fixture
def window(tmp_path, monkeypatch, request):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from skills2market.gui.demo import FakeEngine
    from skills2market.gui.window import MainWindow
    app = QApplication.instance() or QApplication([])
    results = [checks.Check("MiKTeX", FIX, "Not set.", action=("Turn it on", "miktex_packages"))]
    monkeypatch.setattr(checks, "run_all", lambda s: list(results))
    engine = FakeEngine(root=tmp_path / "demo")
    w = MainWindow(engine, demo=getattr(request, "param", False),
                   store=QSettings(str(tmp_path / "w.ini"), QSettings.IniFormat))
    w.results, w.app = results, app
    w.show()
    yield w
    w.close()


def until(window, done):
    end = time.monotonic() + 10
    while not done():
        assert time.monotonic() < end, "it didn't happen"
        window.app.processEvents()
        time.sleep(0.01)


def test_page_checks_at_start_and_after_a_fix(window, monkeypatch):
    page = window.check_page
    until(window, lambda: page.found)
    window.refresh()
    assert window.nav.item(window.nav.count() - 1).text() == "Check setup   1"
    assert "MiKTeX" in window.banner.text.text() and window.banner.isVisible()
    monkeypatch.setattr(checks, "install_missing_packages",
                        lambda: window.results.__setitem__(0, checks.Check("MiKTeX", OK, "Installed.")))
    page.act("miktex_packages")
    until(window, lambda: page.found[0].state == OK and not page.checking)
    window.refresh()
    assert window.nav.item(window.nav.count() - 1).text() == "Check setup"


def test_page_key_and_tests(window, monkeypatch):
    page, saved = window.check_page, []
    until(window, lambda: page.found)
    monkeypatch.setattr(claude, "save_key", saved.append)
    page.key_edit.setText(KEY)
    page.save_key()
    assert page.key_edit.text() == ""
    until(window, lambda: page.key_result.text() == "Key saved.")
    assert saved == [KEY]

    def refuse(settings):
        raise claude.ClaudeError("Not logged in")
    monkeypatch.setattr(claude, "send_test", refuse)
    page.test_claude()
    until(window, lambda: page.claude_button.isEnabled())
    assert page.claude_result.text() == "Didn't work. Not logged in"


@pytest.mark.parametrize("window", [True], indirect=True)
def test_the_demo_touches_nothing(window, monkeypatch):
    page = window.check_page
    for owner, name in ((claude, "save_key"), (claude, "send_test"), (checks, "make_test_documents")):
        monkeypatch.setattr(owner, name, lambda *a: pytest.fail("the demo ran something"))
    page.key_edit.setText(KEY)
    page.save_key()
    page.test_pdf()
    page.test_claude()
    page.check()
    assert "made up" in page.summary.text() and page.count(None) == 0


# ---------- setup.ps1 ----------

def powershell(script: Path, *args, **kw):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                          capture_output=True, text=True, timeout=120, **kw)


@windows
def test_setup_says_what_it_does_and_stops_on_no(tmp_path):
    for name in ("setup.ps1", "requirements.txt"):
        (tmp_path / name).write_bytes((REPO / name).read_bytes())
    p = powershell(tmp_path / "setup.ps1", "-ShortcutFolder", str(tmp_path / "menu"), input="n\n")
    assert p.returncode == 1 and "pypi.org" in p.stdout and "keyring" in p.stdout and "Nothing was installed" in p.stdout
    assert not (tmp_path / ".venv").exists() and not (tmp_path / "menu").exists()


@windows
def test_setup_without_python_points_to_python_org(tmp_path):
    for name in ("setup.ps1", "requirements.txt"):
        (tmp_path / name).write_bytes((REPO / name).read_bytes())
    system = os.environ["SystemRoot"]
    env = {**os.environ, "PATH": f"{system}\\System32;{system}\\System32\\WindowsPowerShell\\v1.0",
           "LOCALAPPDATA": str(tmp_path), "ProgramFiles": str(tmp_path)}
    p = powershell(tmp_path / "setup.ps1", "-Yes", "-ShortcutFolder", str(tmp_path / "menu"), env=env)
    assert p.returncode == 1 and "python.org/downloads" in p.stdout and not (tmp_path / ".venv").exists()


def test_setup_is_plain_ascii():
    (REPO / "setup.ps1").read_bytes().decode("ascii")          # Windows PowerShell misreads anything else
