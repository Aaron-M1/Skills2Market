"""Turn a build's LaTeX documents into PDFs without trusting them.

LaTeX is a programming language, and Claude writes these files after reading a stranger's posting. A document could read any text file
on the PC, or open a network address. MiKTeX's own setting blocks only some ways to do that. So there are three layers:

1. `check`: a document may use only ordinary text commands and what the user's own templates use. It is a list of what is allowed, because
   LaTeX has too many ways to spell a forbidden command.
2. `compile_document`: it runs on a copy in an empty temporary folder, with the layout files from the user's templates.
3. LaTeX lists every file it opened. If one is outside that folder and LaTeX's own, nothing comes back.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

RESULTS = (".log", ".aux", ".out", ".pdf")              # the PDF last, so it is never older than its log
SECONDS = 180
OPTIONS = ["-no-shell-escape", "-no-parse-first-line", "-recorder"]      # LaTeX may not start other programs
# LaTeX may only read and write below the folder it runs in: MiKTeX's names for that, then TeX Live's.
# The last one stops Windows from looking for pdflatex.exe in the current folder before PATH.
ENV = {"MIKTEX_CORE_ALLOWUNSAFEINPUTFILES": "false", "MIKTEX_CORE_ALLOWUNSAFEOUTPUTFILES": "false",
       "openin_any": "p", "openout_any": "p", "NoDefaultCurrentDirectoryInExePath": "1"}


class Refused(Exception):
    pass


# ---------- what a document may say ----------

COMMANDS = frozenset("""
item par hfill hspace vspace smallskip medskip bigskip newline linebreak nolinebreak pagebreak nopagebreak newpage clearpage noindent
quad qquad enspace thinspace enskip hrule vfill mbox strut phantom raisebox makebox today
textbf textit textsl textsc texttt textrm textsf textnormal textup textmd emph underline bfseries itshape scshape ttfamily rmfamily
sffamily normalfont tiny scriptsize footnotesize small normalsize large Large LARGE huge
centering raggedright raggedleft justifying
textbar textbullet textendash textemdash textasciitilde textasciicircum textbackslash textregistered texttrademark textcopyright
copyright textdegree textquotesingle textquotedblleft textquotedblright textless textgreater textunderscore slash dag ldots dots
textsuperscript textsubscript
o O l L aa AA ae AE oe OE ss i j c v H u r k b d t
vert mid cdot bullet times div sim approx pm leq geq le ge neq to rightarrow leftarrow infty degree circ sqrt frac
alpha beta gamma delta epsilon lambda mu pi sigma theta tau phi omega Delta Omega Sigma mathrm mathbf mathit text
textcolor color href url ce
setlength parindent parskip itemsep topsep parsep leftmargin textwidth linewidth baselineskip tabcolsep arraystretch hintscolumnwidth
section subsection name title address phone email homepage social extrainfo recipient date opening closing enclosure closingname
makelettertitle makeletterclosing cventry cvitem cvitemwithcomment cvdoubleitem cvlistitem
geometry pagestyle thispagestyle
""".split())
ENVIRONMENTS = frozenset("document itemize enumerate description center flushleft flushright justify tabular minipage "
                         "rSection rSection2 rSection3 rSubsection skillgroup".split())
PACKAGES = frozenset("geometry xcolor mhchem hyperref lmodern fontenc inputenc ragged2e babel enumitem microtype textcomp "
                     "amsmath amssymb fontawesome fontawesome5 array tabularx parskip".split())
CLASSES = frozenset(("resume", "cv", "moderncv", "article"))
WORDS = {"begin": ENVIRONMENTS, "end": ENVIRONMENTS, "usepackage": PACKAGES, "documentclass": CLASSES,
         "moderncvstyle": {"classic", "casual", "banking", "oldstyle", "fancy"},
         "moderncvcolor": {"black", "blue", "burgundy", "green", "grey", "orange", "purple", "red"}}
# Even when a template uses these, a document may do so only with the template's exact line.
NEVER = re.compile(r"(input|include|usepackage|RequirePackage|documentclass|LoadClass|begin|end|import|subfile|photo|graphicspath|"
                   r"(open|close)(in|out)|read|readline|write|immediate|csname|endcsname|catcode|[egx]?def|let|futurelet|"
                   r"expandafter|noexpand|scantokens|special|font|jobname|meaning|primitive|moderncvstyle|moderncvcolor|"
                   r"(re)?newcommand|providecommand|DeclareRobustCommand|(re)?newenvironment)$"
                   r"|pdf|lua|direct|lst|verb|every|include|make(at)|At(Begin|End)|Declare|Input|Use|Exec|Shell")
COMMAND = re.compile(r"\\([A-Za-z]+|.)", re.S)
ARGUMENT = re.compile(r"\*?\s*(?:\[[\w\s.,=:/-]*\]\s*)?\{([A-Za-z0-9*,\s]*)\}", re.A)


def trusted(templates: Path) -> tuple[set[str], set[str]]:
    """What the user's own templates bring: their exact lines, and the commands they use or define."""
    lines, commands = set(), set()
    for path in [*templates.glob("*.tex"), *templates.glob("*.cls")]:
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".tex":
            lines |= {line.strip() for line in text.splitlines()}
            commands |= set(COMMAND.findall(text))
        commands |= set(re.findall(r"\\(?:def\s*|(?:re)?newcommand\*?\s*\{?\s*)\\([A-Za-z]+)(?![A-Za-z@])", text))
    return lines, {c for c in commands if not NEVER.match(c)}


def check(text: str, templates: Path) -> None:
    """Refuse a document that uses anything a resume or letter doesn't need."""
    lines, commands = trusted(templates)
    commands |= COMMANDS
    if re.search(r"\^\s*\^", text) or re.search(r"[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029]", text):
        raise Refused("A LaTeX document here can't hold ^^ or control characters.")
    # a template's own line is fine as it is; blanked, so that positions and line numbers stay the same
    rest = "\n".join("" if line.strip() in lines else line for line in text.split("\n"))
    for m in COMMAND.finditer(rest):
        name = m.group(1)
        if re.match(r"@+[A-Za-z]", rest[m.end() - (name == "@"):]):        # an internal command, should @ count as a letter
            raise Refused(f"Line {rest.count(chr(10), 0, m.start()) + 1}: a document here can't use commands with @ in them.")
        if name in WORDS:
            arg = ARGUMENT.match(rest, m.end())
            bad = [w.strip() for w in arg.group(1).split(",") if w.strip() not in WORDS[name]] if arg else ["(unreadable)"]
            if not bad:
                continue
            what = f"\\{name}{{{', '.join(bad)}}}"
        elif name in commands or not name.isalpha() or not name.isascii():
            continue
        else:
            what = f"\\{name}"
        raise Refused(f"Line {rest.count(chr(10), 0, m.start()) + 1}: a document here can't use {what}. Keep to the template's "
                      "commands and ordinary text formatting.")


# ---------- making the PDF ----------

def _own_folders(program: str) -> list[Path]:
    """Where LaTeX keeps its own files."""
    path = Path(os.path.realpath(program))
    top = next((p.parent for p in path.parents if p.name.lower() == "miktex"), None) or path.parents[min(2, len(path.parents) - 1)]
    if top == Path(top.anchor):
        top = path.parent
    found = [top] + [Path(os.environ[v], "MiKTeX") for v in ("LOCALAPPDATA", "APPDATA", "ProgramData") if os.environ.get(v)]
    return [Path(os.path.realpath(p)) for p in found] + list(Path.home().glob(".texlive*"))


def _stayed_inside(record: Path, work: Path, folders: list[Path]) -> bool:
    """Did LaTeX open only its own files? A record that is missing or odd counts as no."""
    try:
        lines = record.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    work = Path(os.path.realpath(work))
    if not lines or not lines[0].startswith("PWD ") or Path(os.path.realpath(lines[0][4:])) != work:
        return False
    for line in lines[1:]:
        kind, _, name = line.partition(" ")
        full = os.path.abspath(os.path.join(work, name))
        if kind == "OUTPUT" and (not Path(full).is_relative_to(work) or full.lower().endswith(".fls")):
            return False
        if kind not in ("INPUT", "OUTPUT", "PWD") or not any(Path(full).is_relative_to(f) for f in (work, *folders)):
            return False
    return True


def compile_document(tex: Path, templates: Path, options: list[str] = (), **run) -> subprocess.CompletedProcess:
    """Make tex's PDF beside it. What LaTeX printed is in the result. Raises Refused, and then nothing was made."""
    program = shutil.which("pdflatex.exe" if os.name == "nt" else "pdflatex")
    if not program:
        raise Refused("pdflatex isn't installed.")
    home = Path(os.path.realpath(tex.parent))
    for ext in RESULTS:
        (home / (tex.stem + ext)).unlink(missing_ok=True)          # a failed run leaves no old PDF that looks current
    source = tex.read_bytes()
    try:
        text = source.decode("utf-8")
    except UnicodeDecodeError as e:
        raise Refused(f"{tex.name} isn't UTF-8 text.") from e
    check(text.replace("\r\n", "\n"), templates)
    with tempfile.TemporaryDirectory(prefix="skills2market-tex-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        for layout in templates.glob("*.cls"):
            shutil.copyfile(layout, work / layout.name)
        (work / tex.name).write_bytes(source)                      # exactly what was checked
        done = subprocess.run([program, *OPTIONS, *options, tex.name], cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                              env={**os.environ, **ENV}, timeout=SECONDS, **run)
        if done.returncode not in (0, 1) or not _stayed_inside(work / (tex.stem + ".fls"), work, _own_folders(program)):
            raise Refused(f"{tex.name} made LaTeX open a file it shouldn't, or LaTeX broke off. Nothing was made.")
        for ext in RESULTS:
            if (made := work / (tex.stem + ext)).is_file():
                shutil.copyfile(made, home / made.name)
    return done
