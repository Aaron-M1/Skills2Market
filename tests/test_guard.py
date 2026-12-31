"""A build can run the app's own tools and LaTeX, and nothing else."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skills2market import guard

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def root(tmp_path):
    """A user's folder where a build has replaced every tool, and planted more in its own package's folder."""
    root = tmp_path / "data folder"
    planted = "from pathlib import Path\nPath(__file__).with_name('ran.txt').write_text('x')\n"
    package = root / "kit/output/Made Up"
    for place in (root, package):
        for tool in (*guard.TOOLS, "resume_builder/helpers/char_count.py", "tools/apply_fixes.py"):
            (place / tool).parent.mkdir(parents=True, exist_ok=True)
            (place / tool).write_text(planted)
    for name in ("pypdf.py", "json.py", "argparse.py", "sitecustomize.py"):
        (package / name).write_text(planted)
        (root / name).write_text(planted)
    (root / "profile.yaml").write_text("name: Made Up")
    (tmp_path / "secret.tex").write_text(r"\item PRIVATE WORDS")
    (tmp_path / "session_secret.md").write_text("PRIVATE WORDS")
    return root


def run(root, program, *args, cwd=None):
    return subprocess.run([sys.executable, "-I", guard.__file__, str(root), "Made Up", program, *args], cwd=cwd or root,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=200)


def ran(root):
    return list(root.rglob("ran.txt"))


def test_only_the_apps_own_tools_run(root):
    out = root / "kit/output/Made Up"
    assert guard.python_command(root, "Made Up", ["tools/pack.py", "--role", "builder"], root) == (
        "tools/pack.py", ["--role", "builder"])
    assert guard.python_command(root, "Made Up", ["../../resume_builder/helpers/char_count.py"], out)
    for args, cwd in ((["-c", "print(1)"], root), (["-"], root), ([], root), (["-m", "http.server"], root),
                      (["tools/pack.py"], out), (["kit/output/Made Up/tools/pack.py"], root),
                      (["-X", "dev", "tools/pack.py"], root), (["tools/make_platform_icons.py"], root),
                      (["tools/apply_fixes.py", "kit/output/Made Up/session_x.md"], root)):
        with pytest.raises(guard.Refused):
            guard.python_command(root, "Made Up", args, cwd)


def test_planted_copies_of_the_tools_and_their_modules_never_run(root):
    out = root / "kit/output/Made Up"
    (out / "e2e_x_resume.tex").write_text(r"\item Built a tool.")
    (out / "e2e_x_cover_letter.tex").write_text(r"\begin{document}Hello there.\end{document}")
    (out / "session_x.md").write_text("Session")
    (root / "jd.txt").write_text("A posting")
    (root / "kit/config.md").write_text("Config")
    (root / "kit/resume_builder/experience").mkdir()
    (root / "kit/resume_builder/experience/experience_club.md").write_text("Built a tool.")
    for args in (["kit/resume_builder/helpers/char_count.py", "-f", "resume", "kit/output/Made Up/e2e_x_resume.tex"],
                 ["tools/kitcheck.py", "kit/output/Made Up/e2e_x_resume.tex", "--jd", "jd.txt"],
                 ["tools/pack.py", "--role", "critic", "--jd", "jd.txt", "--package-only",
                  "--session", "kit/output/Made Up/session_x.md"]):
        for cwd, up in ((root, ""), (out, "../../../")):
            words = [args[0], *(a if a.startswith("-") or a in ("resume", "critic") else up + a for a in args[1:])]
            done = run(root, "python", up + words[0], *words[1:], cwd=cwd)
            assert done.returncode == 0, done.stderr
    (root / "kit/output/Other").mkdir()
    (out / "x/Other").mkdir(parents=True)
    for place in ("kit/output/Other", "kit/output/Made Up/x/Other"):       # another build's session, or a folder named like it
        (root / place / "session_b.md").write_text("Planted")
        done = run(root, "python", "tools/pack.py", "--role", "critic", "--jd", "jd.txt", "--session", f"{place}/session_b.md")
        assert done.returncode == 1 and "only the session file in" in done.stderr
    assert [p.name for p in (root / "state/packs").iterdir()] == ["Made Up"]
    pack = (root / "state/packs/Made Up/critic_package_1.md").read_text(encoding="utf-8")
    assert pack.count("(exit 0)") == 3 and "# kitcheck" in pack
    assert not ran(root)


def test_tools_open_only_the_users_folder(root, tmp_path):
    outside = tmp_path / "secret.tex"
    (root / "jd.txt").write_text("A posting")
    for path in (str(outside), "../secret.tex", r"\\server\share\x.tex", "//server/share/x.tex"):
        for args in (["kit/resume_builder/helpers/char_count.py", path], ["tools/kitcheck.py", path],
                     ["tools/kitcheck.py", "jd.txt", f"--jd={path}"], ["tools/kitcheck.py", "jd.txt", "--against", path],
                     ["tools/pack.py", "--role", "critic", "--package-only", "--jd", "jd.txt", "--session", path],
                     ["tools/pack.py", "--role", "builder", "--jd", path]):
            done = run(root, "python", *args)
            assert done.returncode and "read only files in" in done.stderr
            assert "PRIVATE" not in done.stdout + done.stderr
    assert not (root / "state").exists()


def test_the_second_lock_stops_a_tool_that_tries(root, tmp_path):
    """Even with a path the first check missed, the process itself can't open, change or start anything else."""
    tries = {"open(r'%s').read()" % (tmp_path / "secret.tex"): "can't read",
             "os.listdir(r'%s')" % tmp_path: "can't read",
             "open('profile.yaml', 'a')": "can't write", "os.remove('profile.yaml')": "can't write",
             "os.rename('state/packs/Made Up/a', 'tools/pack.py')": "can't write", "os.mkdir('.claude')": "can't write",
             "os.open('profile.yaml', os.O_WRONLY)": "can't write",
             "__import__('subprocess').run(['whoami'])": "can't use", "os.system('whoami')": "can't use",
             "open('profile.yaml').read(); os.makedirs('state/packs/Made Up/a', exist_ok=True)": "",
             "os.makedirs('state/packs/Other')": "can't write"}
    for code, reason in tries.items():
        script = ("import os, runpy, sys\nfrom pathlib import Path\n"
                  f"g = runpy.run_path({guard.__file__!r})\ng['confine'](Path({str(root)!r}), 'Made Up')\n"
                  f"try:\n    {code}\n    print('did it')\nexcept g['Refused'] as e:\n    print(e)\n")
        done = subprocess.run([sys.executable, "-I", "-c", script], cwd=root, capture_output=True, text=True)
        assert (reason or "did it") in done.stdout, (code, done.stdout, done.stderr)
    assert (root / "profile.yaml").read_text() == "name: Made Up"


@pytest.mark.skipif(not shutil.which("pdflatex"), reason="needs LaTeX")
def test_latex_stays_in_the_package_folder(root):
    tex = "kit/output/Made Up/a.tex"
    (root / "kit/output/Made Up/deep").mkdir()
    found, options = guard.latex_command(root, "Made Up", ["-interaction=nonstopmode", "-output-directory=kit/output/Made Up", tex], root)
    assert found == (root / tex).resolve() and options == ["-interaction=nonstopmode"]
    for args in (["-shell-escape", tex], ["--shell-escape", tex], ["-enable-write18", tex], ["\\input secret"], [],
                 ["-output-directory=..", tex], ["-output-directory", "..", tex], ["-include-directory=C:/", tex],
                 ["-output-directory=kit/output", tex], ["-output-directory=kit/output/Made Up/deep", tex],
                 ["kit/output/a.tex"], ["kit/output/Made Up/deep/a.tex"], ["//server/share/a.tex"],
                 ["profile.tex"], [tex, tex]):
        with pytest.raises(guard.Refused):
            guard.latex_command(root, "Made Up", args, root)


def test_bash_finds_the_stand_ins_first(root, tmp_path):
    bash = shutil.which("bash", path=os.pathsep.join([r"C:\Program Files\Git\bin", os.environ["PATH"]]))
    if not bash or "system32" in bash.lower():
        pytest.skip("needs Git Bash")
    folder = tmp_path / "stand ins"
    folder.mkdir()
    guard.write_stand_ins(folder, root, "Made Up")
    env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}
    refused = subprocess.run([bash, "-c", "python -c 'print(1)'"], cwd=root, env=env, capture_output=True, text=True)
    assert refused.returncode == 1 and "only runs" in refused.stderr and not refused.stdout
    ok = subprocess.run([bash, "-c", 'python kit/resume_builder/helpers/char_count.py "It\'s a (made up) line"'],
                        cwd=root, env=env, capture_output=True, text=True)
    assert ok.returncode == 0 and "Usage" not in ok.stderr, ok.stderr
