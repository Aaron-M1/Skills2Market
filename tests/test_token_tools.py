"""The scripts that cut token use: input packs, scripted fixes, repeats."""
import json
import shutil

import pytest

from tools import apply_fixes, kitcheck, pack


def test_pack_splits_without_losing_text():
    parts = [("a.md", "x\n" * 40), ("b.md", "y\n" * 40), ("big.md", "z\n" * 300)]
    chunks = pack.split(parts, limit=200)
    assert all(len(c) <= 200 + 60 for c in chunks)
    joined = "".join(chunks)
    assert (joined.count("x"), joined.count("y"), joined.count("z")) == (40, 40, 300)


def letter(folder, name, sentence):
    (folder / name).mkdir(parents=True)
    f = folder / name / f"e2e_{name}_cover_letter.tex"
    f.write_text("\\begin{document}\n\\makelettertitle\n" + sentence + "\n\n\\makeletterclosing\n\\end{document}\n")
    return f


def test_copied_sentence_is_found(tmp_path):
    shared = "I wrote a small tool that checked every shuttle time before publishing it."
    letter(tmp_path, "old", shared)
    new = letter(tmp_path, "new", shared + " This other sentence belongs only to the new letter here.")
    assert kitcheck.repeats(new, tmp_path) == [(shared, "old")]


latex = pytest.mark.skipif(not shutil.which("pdflatex"), reason="pdflatex not installed")


def package(tmp_path, fixes):
    kit = tmp_path / "kit"
    (kit / "resume_builder" / "support").mkdir(parents=True)
    (kit / "resume_builder" / "experience").mkdir()
    (kit / "resume_builder" / "support" / "ai_fingerprint_rules.md").write_text(
        "## 1. Banned Words\n**Banned Adverbs:** seamlessly\n## 2. Phrases\n## 3. Rules\n")
    (kit / "resume_builder" / "experience" / "facts.md").write_text("The team used GDB on the board.\n")
    folder = kit / "output" / "Acme"
    folder.mkdir(parents=True)
    tex = folder / "e2e_acme_resume.tex"
    tex.write_bytes(b"\\documentclass{article}\r\n\\begin{document}\r\nBuilt a tool.\r\n\r\n"
                    b"Same line. Same line.\r\n\\end{document}\r\n")
    session = folder / "session_acme.md"
    session.write_text("# s\n")
    (folder / "fixes_acme.json").write_text(json.dumps(fixes))
    return kit, session, tex


def fix(old, new, fid="T1", **kw):
    return {"id": fid, "tier": 1, "file": "resume", "old": old, "new": new, **kw}


@latex
def test_good_fix_is_applied_with_a_current_pdf(tmp_path):
    kit, session, tex = package(tmp_path, [fix("Built a tool.", "Debugged a tool with GDB.",
                                               source_file="resume_builder/experience/facts.md", source_quote="used GDB on the board")])
    assert apply_fixes.apply(session, kit) == (["T1"], {})
    assert b"Debugged a tool with GDB.\r\n" in tex.read_bytes()
    assert tex.with_suffix(".pdf").stat().st_mtime >= tex.stat().st_mtime
    assert "Critique: STALE" in session.read_text()


@latex
@pytest.mark.parametrize("bad,reason", [
    (fix("Same line.", "Other line."), "appears 2 times"),
    (fix("Built a tool.", "Used GDB.", source_file="resume_builder/experience/facts.md", source_quote="flew it to orbit"), "not in resume_builder/experience/facts.md"),
    (fix("Built a tool.", "Built a tool in Rust."), "no source"),
    (fix("Built a tool.", "Built a tool seamlessly."), "banned word"),
    (fix("Built a tool.", "Built a tool.\\newpage more"), "2 pages"),
])
def test_bad_fix_leaves_the_original_alone(tmp_path, bad, reason):
    kit, session, tex = package(tmp_path, [bad])
    before = tex.read_bytes()
    applied, failed = apply_fixes.apply(session, kit)
    assert applied == [] and reason in failed["T1"]
    assert tex.read_bytes() == before


@latex
def test_one_bad_fix_does_not_block_the_good_one(tmp_path):
    kit, session, tex = package(tmp_path, [fix("Built a tool.", "Built a tool\\newpage more.", "T1"),
                                           fix("Same line. Same line.", "One line.", "T2")])
    applied, failed = apply_fixes.apply(session, kit)
    assert applied == ["T2"] and "2 pages" in failed["T1"]
    assert b"One line." in tex.read_bytes() and b"newpage" not in tex.read_bytes()


def test_new_names_need_a_source_wherever_they_stand():
    for new, names in ((r"\item Boeing sponsored the club.", ["Boeing"]), ("I built it. Google used it.", ["Google"]),
                       ("Tools: Kubernetes, and a tool.", ["Kubernetes"]), (r"\textbf{Lockheed} tool.", ["Lockheed"]),
                       (r"\textbf{Led 57 engineers at Boeing:} cart.", ["57", "Boeing"]), (r"\textbf{Programming Languages:} tool", []),
                       ("Écolab liked it, by fifty engineers and ninety percent.", ["fifty", "ninety", "percent", "Écolab"]),
                       (r"Cut it by 2\%.", ["2%"]), (r"\vspace{3pt}Built a tool", []), (r"\item Tested the tool. During the club I built it.", []), ("Built a tool for 40 people.", ["40"])):
        assert apply_fixes.new_facts(new, "the tool, tools, a club") == names, new


def test_a_source_must_be_the_candidates_own_facts_and_cover_every_new_name(tmp_path):
    kit = tmp_path / "kit"
    for name in ("resume_builder/experience/facts.md", "output/Acme/notes.md", "JDs/acme.txt", "output/profile.yaml"):
        (kit / name).parent.mkdir(parents=True, exist_ok=True)
        (kit / name).write_text("The team used GDB.")
    (tmp_path / "profile.yaml").write_text("name: Made Up\nskills: used GDB")
    (tmp_path / "other.md").write_text("The team used GDB.")

    def why(source, new="Used GDB."):
        return apply_fixes.check_fix(fix("Built a tool.", new, source_file=source, source_quote="used GDB"),
                                     {"resume": "Built a tool."}, kit, "Built a tool.")
    assert why("resume_builder/experience/facts.md") is None and why("../profile.yaml") is None
    for source in ("output/Acme/notes.md", "JDs/acme.txt", "../other.md", str(tmp_path / "other.md"),
                   "resume_builder/experience/../../output/Acme/notes.md", "//server/share/facts.md", "output/profile.yaml"):
        assert "not a file of the candidate's facts" in why(source), source
    assert "Rust" in why("../profile.yaml", "Used GDB and Rust.")


def test_only_what_a_reader_sees_counts_as_already_there():
    shown = apply_fixes.visible("\\usepackage[margin=0.5in]{geometry}\n\\begin{document}\n% Boeing 57\n\\vspace{3cm}Built \\textbf{2} tools.")
    assert apply_fixes.new_facts("Built 3 tools for Boeing in 0.5 days", shown) == ["0.5", "3", "Boeing"]
    assert apply_fixes.new_facts("Built 2 tools", shown) == []
