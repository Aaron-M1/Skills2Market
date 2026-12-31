"""What `python` and `pdflatex` mean inside a build.

While it writes documents, Claude reads postings written by strangers, and one could carry hidden instructions.
So a build's PATH starts with a folder holding stand-ins for both programs. They run this file:

- `python` starts only the app's own check tools, always from the program's folder and never from the user's, where a
  build could have put another file with the same name. They can open only what is in the user's folder.
- `pdflatex` goes through latex.py, which checks the document and works on a copy.

Both work only for the package that is being made, so one build can't change what another one reads.
"""
from __future__ import annotations

import importlib.util
import os
import shlex
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
TOOLS = ("tools/pack.py", "tools/kitcheck.py", "kit/resume_builder/helpers/char_count.py")
PACKS = "state/packs"                     # the only place a tool may write
LATEX_OPTIONS = {"interaction", "output-directory", "halt-on-error", "file-line-error"}

if not __package__:                       # started as a file, by the stand-ins
    sys.path.insert(0, str(SOURCE))
from skills2market import latex  # noqa: E402
from skills2market.latex import Refused  # noqa: E402


def write_stand_ins(folder: Path, root: Path, package: str = "") -> None:
    """`package` is the folder in kit/output that is being made. Without one, both programs refuse everything.
    Shell scripts, because Claude Code's Bash tool is Git Bash on Windows."""
    for name in ("python", "python3", "py", "pdflatex"):
        words = [Path(sys.executable).as_posix(), "-I", Path(__file__).resolve().as_posix(), root.resolve().as_posix(),
                 package or "-", "pdflatex" if name == "pdflatex" else "python"]
        path = folder / name
        path.write_text("#!/bin/sh\nexec " + " ".join(shlex.quote(w) for w in words) + ' "$@"\n',
                        encoding="utf-8", newline="\n")
        path.chmod(0o755)


def within(path, folder: Path, cwd: Path) -> bool:
    """Is it in the folder? The spelling is checked first: only asking about \\\\server\\x already contacts the server."""
    full = os.path.abspath(os.path.join(cwd, path))
    return Path(full).is_relative_to(folder) and Path(os.path.realpath(full)).is_relative_to(os.path.realpath(folder))


# ---------- python ----------

def python_command(root: Path, package: str, args: list[str], cwd: Path) -> tuple[str, list[str]]:
    """The tool a command means, and its arguments."""
    allowed = f"In a build, python only runs: {', '.join(TOOLS)}. Use the Edit tool to change files."
    if not args or args[0].startswith("-"):
        raise Refused(allowed)
    script = Path(os.path.abspath(cwd / args[0]))
    name = next((t for t in TOOLS if script == root / t), None)
    if not name:
        raise Refused(allowed)
    for arg in args[1:]:
        value = arg.partition("=")[2] if arg.startswith("-") else arg
        if name == TOOLS[2] and not value.endswith(".tex"):
            continue                                     # a bullet's text, not a file
        if value and not within(value, root, cwd):
            raise Refused(f"In a build, the tools read only files in {root.name}, not {value}")
        if name == TOOLS[0] and Path(value).name.startswith("session_") and (
                Path(os.path.realpath(cwd / value)).parent != root / "kit" / "output" / package):
            raise Refused(f"In this build, pack.py takes only the session file in kit/output/{package}")
    return name, args[1:]


def confine(root: Path, package: str) -> None:
    """From here on, this process opens only files under root, writes only this package's pack and starts nothing."""
    program = {Path(os.path.realpath(p)) for p in (SOURCE, sys.prefix, sys.base_prefix, *sys.path) if p}
    root = Path(os.path.realpath(root))
    packs = root / PACKS / package
    changes = {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.link", "os.symlink", "os.truncate", "os.chmod",
               "os.utime", "shutil.move", "shutil.rmtree"}
    forbidden = ("subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork",
                 "_winapi.CreateProcess", "socket.connect", "socket.getaddrinfo", "winreg.")

    def check(path, writing: bool) -> None:
        if isinstance(path, int) or path is None:
            return
        path, cwd = os.fsdecode(path), Path(os.getcwd())
        if within(path, packs if writing else root, cwd):
            return
        if writing and Path(os.path.abspath(path)) in (root / "state", root / PACKS):
            return                                       # made on the way there
        if not writing and any(within(path, p, cwd) for p in program):
            return
        raise Refused(f"In a build, the tools can't {'write' if writing else 'read'} {path}")

    def hook(event: str, args: tuple) -> None:
        if event == "open":
            path, mode, flags = args
            writing = any(c in mode for c in "wax+") if isinstance(mode, str) else bool(
                (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            check(path, writing)
        elif event in ("os.listdir", "os.scandir"):
            check(args[0], False)
        elif event in changes:
            check(args[0], True)
            if event in ("os.rename", "os.link", "os.symlink", "shutil.move"):
                check(args[1], True)
        elif event.startswith(forbidden):
            raise Refused(f"In a build, the tools can't use {event}")

    sys.addaudithook(hook)


def run_tool(root: Path, package: str, name: str, args: list[str]) -> int:
    sys.dont_write_bytecode = True
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    spec = importlib.util.spec_from_file_location(Path(name).stem, SOURCE / name)
    tool = importlib.util.module_from_spec(spec)
    sys.argv = [name, *args]
    confine(root, package)
    spec.loader.exec_module(tool)
    if name == "tools/pack.py":
        return tool.main(args, root=root, out=root / PACKS / package)
    if name == "tools/kitcheck.py":
        return tool.main([*args, "--kit", str(root / "kit")])
    return tool.main() or 0


# ---------- pdflatex ----------

def latex_command(root: Path, package: str, args: list[str], cwd: Path) -> tuple[Path, list[str]]:
    """The document a command means, and the options to pass on."""
    folder, files = root / "kit" / "output" / package, [a for a in args if not a.startswith("-")]
    if (len(files) != 1 or not files[0].endswith(".tex") or not within(files[0], folder, cwd)
            or Path(os.path.realpath(cwd / files[0])).parent != folder):
        raise Refused(f"In this build, pdflatex takes one .tex file in kit/output/{package}. Write options as -name=value.")
    options = []
    for arg in args:
        name, _, value = arg.lstrip("-").partition("=")
        if not arg.startswith("-"):
            continue
        if name not in LATEX_OPTIONS:
            raise Refused(f"In a build, pdflatex doesn't take {arg}")
        if name != "output-directory":
            options.append(arg)
        elif not within(value, folder, cwd) or Path(os.path.realpath(cwd / value)) != folder:
            raise Refused("In a build, -output-directory must be the folder the .tex file is in.")
    return Path(os.path.realpath(cwd / files[0])), options


def main(argv: list[str]) -> int:
    root, package, program, args = Path(os.path.realpath(argv[0])), argv[1], argv[2], argv[3:]
    cwd = Path(os.path.realpath(Path.cwd()))
    try:
        if package == "-" or Path(package).name != package:
            raise Refused("No package is being made, so nothing can run.")
        if program != "pdflatex":
            return run_tool(root, package, *python_command(root, package, args, cwd))
        tex, options = latex_command(root, package, args, cwd)
        done = latex.compile_document(tex, root / "kit/resume_builder/templates", options)
        sys.stdout.buffer.write(done.stdout + done.stderr)
        return done.returncode
    except Refused as e:
        print(e, file=sys.stderr)
    except subprocess.TimeoutExpired:
        print(f"pdflatex was stopped after {latex.SECONDS} seconds.", file=sys.stderr)
    except OSError as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
