"""A document can't make LaTeX read, write or start anything it shouldn't."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skills2market import guard, latex

REPO = Path(__file__).resolve().parent.parent
TEMPLATES = REPO / "kit/resume_builder/templates"
RESUME = (TEMPLATES / "student_resume_template.tex").read_text(encoding="utf-8")
LETTER = (TEMPLATES / "student_letter_template.tex").read_text(encoding="utf-8")
needs_latex = pytest.mark.skipif(not shutil.which("pdflatex"), reason="needs LaTeX")


def doc(body: str, first: str = "") -> str:
    return "\n".join((r"\documentclass{article}", first, r"\begin{document}", body, r"\end{document}"))


def reads(path: str) -> list[str]:
    """Ways to make TeX open a file."""
    return [rf"\input{{{path}}}", rf"\input {path} ", rf'\input "{path}" ', rf"\include{{{path}}}", rf"\InputIfFileExists{{{path}}}{{}}{{}}",
            rf"\newread\r\openin\r={path} \read\r to\x\typeout{{\x}}\x", rf"\csname input\endcsname {path} ", rf"\begin{{input}}{path} ",
            rf"^^5cinput {path} ", rf"\catcode`\!=0 !input {path} ", rf"\def\a{{\input}}\a {path} ", rf"\pagenumbering{{input}} {path} ",
            rf"\expandafter\input\expandafter{{{path}}}", rf"\usepackage{{{path}}}", rf"\verbatiminput{{{path}}}",
            rf"\pdffiledump length 20 {{{path}}}", rf"\immediate\pdfobj stream file {{{path}}}", rf"\includegraphics{{{path}}}",
            rf"\begin {{input}} {path} ", "\\begin%\n{input}" + path, "% \\\\\n\\input " + path, "%\\\n\\input " + path,
            rf"\end{{input}}{path} ", rf"\@@input {path} ", rf"\tex_input:D {path} ", rf"\font\x={path} \x a", rf"\photo[1pt]{{{path}}}"]


def test_the_templates_and_example_documents_are_allowed():
    for text in (RESUME, LETTER, *(p.read_text(encoding="utf-8") for p in REPO.glob("kit/resume_builder/examples/**/*student*.tex"))):
        latex.check(text, TEMPLATES)
    latex.check(doc("It\\'s 40\\% \\& \\textbf{C\\#}, \\emph{fast} \\\\[2pt] $\\sim$3 \\ldots\n"
                    "\\begin{itemize}[leftmargin=1em]\\item a\\end{itemize}\\href{https://example.com/a_b}{x} \\ce{H2O} \\'Ecole"), TEMPLATES)


def test_other_commands_are_refused_and_named():
    for body in [*reads("C:/x.txt"), r"\immediate\write18{whoami}", r"\newwrite\f\openout\f=x", r"\directlua{x}", r"\let\a\b", r"\loop\repeat",
                 r"\newcommand{\a}{b}", r"\special{x}", r"\csname x\endcsname", "a\x00b", r"\usepackage{shellesc}", r"\AtEndDocument{x}"]:
        with pytest.raises(latex.Refused):
            latex.check(doc(body), TEMPLATES)
    with pytest.raises(latex.Refused, match=r"Line 5: .*\\openin"):
        latex.check(doc("fine\n\\openin3=x"), TEMPLATES)


def test_a_users_own_template_brings_its_commands_but_not_the_dangerous_ones(tmp_path):
    (tmp_path / "mine.tex").write_text("\\newcommand{\\badge}[1]{\\fbox{#1}}\n\\input{glyphtounicode}\n\\begin{document}\\badge{x}\\dotfill")
    latex.check("\\newcommand{\\badge}[1]{\\fbox{#1}}\n  \\input{glyphtounicode}\nA \\badge{y} \\dotfill", tmp_path)
    for text in (r"\input{other}", r"\newcommand{\badge}[1]{x}", r"x \input{glyphtounicode}"):
        with pytest.raises(latex.Refused):
            latex.check(text, tmp_path)


@needs_latex
def test_files_outside_are_never_returned_even_without_the_command_list(tmp_path, monkeypatch):
    """The second lock by itself: LaTeX's own list of what it opened."""
    monkeypatch.setattr(latex, "check", lambda *a: None)
    package = tmp_path / "package"
    package.mkdir()
    (tmp_path / "secret.txt").write_text("PRIVATE WORDS\n")
    secret = (tmp_path / "secret.txt").as_posix()
    forge = r"\newcount\m\newwrite\f\immediate\openout\f=\jobname.fls \loop\advance\m by1 \immediate\write\f{INPUT a.tex}\ifnum\m<900 \repeat "
    bodies = [*reads(secret), *(forge + b for b in reads(secret)[:6]), *(b + forge for b in reads(secret)[:6]), forge]
    tex = package / "a.tex"
    returned = 0
    for body in bodies:
        tex.write_text(doc(body), encoding="utf-8")
        try:
            done = latex.compile_document(tex, TEMPLATES, ["-interaction=nonstopmode"])
        except latex.Refused:
            assert [p.name for p in package.iterdir()] == ["a.tex"], body
            continue
        returned += 1
        assert b"PRIVATE" not in done.stdout + done.stderr, body
        if (pdf := package / "a.pdf").exists():
            from pypdf import PdfReader
            assert "PRIVATE" not in "".join(p.extract_text() for p in PdfReader(pdf).pages), body
        assert "PRIVATE" not in (package / "a.log").read_text(encoding="latin-1"), body
    assert 0 < returned < len(bodies)


@needs_latex
def test_writes_stay_in_the_temporary_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(latex, "check", lambda *a: None)
    package = tmp_path / "kit/output/P"
    package.mkdir(parents=True)
    (tmp_path / "profile.yaml").write_text("name: Made Up")
    for path in ("profile.yaml", "../../../profile.yaml", (tmp_path / "profile.yaml").as_posix(), "other.tex", "resume.cls"):
        (package / "a.tex").write_text(doc(rf"\newwrite\f\immediate\openout\f={path} \immediate\write\f{{CHANGED}}\immediate\write18{{echo x > ran.txt}}Text"))
        try:
            latex.compile_document(package / "a.tex", TEMPLATES, ["-interaction=nonstopmode"])
        except latex.Refused:
            pass
    assert (tmp_path / "profile.yaml").read_text() == "name: Made Up"
    assert {p.name for p in tmp_path.rglob("*") if p.is_file()} <= {"profile.yaml", *("a" + e for e in (".tex", *latex.RESULTS))}


@needs_latex
def test_the_layout_and_the_pdf_are_the_apps_own(tmp_path):
    from pypdf import PdfReader
    tex = tmp_path / "a.tex"
    tex.write_text(RESUME, encoding="utf-8")
    (tmp_path / "resume.cls").write_text((TEMPLATES / "resume.cls").read_text() + "\n\\AtEndDocument{FALSE AWARD}\n")
    (tmp_path / "a.pdf").write_bytes(b"planted")
    latex.compile_document(tex, TEMPLATES, ["-interaction=nonstopmode"])
    text = "".join(p.extract_text() for p in PdfReader(tmp_path / "a.pdf").pages)
    assert "Honors" in text and "FALSE" not in text
    assert (tmp_path / "a.pdf").stat().st_mtime >= tex.stat().st_mtime
    tex.write_text(RESUME.replace(r"\begin{document}", "\\begin{document}\n\\input{x}"), encoding="utf-8")
    with pytest.raises(latex.Refused):
        latex.compile_document(tex, TEMPLATES)
    assert not (tmp_path / "a.pdf").exists()


@needs_latex
def test_the_stand_in_makes_a_pdf_or_says_what_is_wrong(tmp_path):
    package = tmp_path / "kit/output/P"
    package.mkdir(parents=True)
    shutil.copytree(TEMPLATES, tmp_path / "kit/resume_builder/templates")

    def run(text):
        (package / "a.tex").write_text(text, encoding="utf-8")
        return subprocess.run([sys.executable, "-I", guard.__file__, str(tmp_path), "P", "pdflatex", "-interaction=nonstopmode",
                               "-output-directory=kit/output/P", "kit/output/P/a.tex"], cwd=tmp_path, capture_output=True, text=True, errors="replace")
    done = run(LETTER)
    assert done.returncode == 0 and "Output written on a.pdf (1 page" in done.stdout and (package / "a.pdf").exists()
    done = run(LETTER.replace(r"\begin{document}", "\\begin{document}\n\\openin3=C:/Windows/win.ini "))
    assert done.returncode == 1 and r"can't use \openin" in done.stderr and not done.stdout and not (package / "a.pdf").exists()
