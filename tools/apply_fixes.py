"""Apply a critique's exact-text fixes without a model.

The app calls `apply` after each review. It reads fixes_<name>.json beside the session file. A Tier 1 or 2 fix is applied only when `old` appears
exactly once, any `source_quote` is really in `source_file`, and new names or numbers have a source.
The result is compiled on copies; the originals are replaced only if both PDFs keep to their page limit
with no new check failure. What can't be applied is left for kit-editor.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from skills2market import latex

TOOLS = Path(__file__).resolve().parent
KINDS = ("resume", "cover_letter")
MAX_LETTER_WORDS = 400
FACT_FOLDERS = ("resume_builder/experience", "resume_builder/support", "resume_builder/bundles", "knowledge_base")
# Words that can open a bullet or a sentence. Any other new capitalised word there may be a name, so it needs a source.
OPENERS = frozenset("""
a about above across after all along also although among an and another any are around as at automated balanced because
before being beyond both built but by can could did do does during each earlier every few finally first for from further
given had has have having he her here his how however i if in instead is it its just last later like many meanwhile more
most much my near next no nor not now of on once one only or other our over rather same second several she since so some
soon still such than that the their then there these they third this those though through throughout to today together
too two under until up upon us was we were what when where whether which while who whose why will with within without
would yes yet you your
achieved acted adapted added addressed adjusted administered advised aided aligned analyzed answered applied approved
arranged assembled assessed assigned assisted attended audited authored began boosted briefed brought calculated
calibrated captured cared carried charted checked clarified cleaned closed coached coded collaborated collected combined
communicated compared compiled completed composed computed condensed conducted configured connected constructed
contributed controlled converted coordinated corrected counted counseled created cut debugged decreased defined
delivered demonstrated deployed derived described designed detailed detected determined developed devised diagnosed
directed discovered displayed distributed documented doubled drafted drew drove earned edited educated eliminated
enabled encouraged engineered enhanced ensured entered established estimated evaluated examined executed expanded
explained explored extended extracted facilitated fielded filed fixed followed formatted formed formulated found founded
gained gathered gave generated greeted grew guided handled helped hosted identified illustrated implemented improved
increased informed initiated inspected installed instructed integrated interpreted interviewed introduced investigated
joined kept labeled launched learned led logged machined made maintained managed mapped measured mentored merged met
modeled modified monitored moved negotiated observed operated optimized ordered organized oversaw packed paired
participated performed planned posted practiced prepared presented prevented priced processed produced programmed
promoted proposed prototyped proved provided published purchased raised ran ranked reached read received recommended
reconciled recorded recruited redesigned reduced refactored refined repaired replaced reported represented researched
resolved responded restocked reviewed revised reworked rewrote routed saved scheduled scored screened scripted secured
selected separated served set shaped shared shipped shot showed simplified simulated sold solved sorted sourced spoke
standardized started stocked streamlined strengthened studied submitted summarized supervised supplied supported
surveyed sustained synthesized taught teamed tested tracked trained transformed translated traveled treated trimmed
troubleshot tuned turned tutored updated upgraded used validated verified visualized volunteered welcomed won worked wrote
building creating designing developing growing helping joining keeping leading learning making running seeing studying
supporting taking teaching testing using watching working writing
""".split())


def squash(s: str) -> str:
    return " ".join(s.split())


NUMBER = re.compile(r"\b\d(?:[\d,.]*\d)?(?:\s*\\?%)?")
NUMBER_WORDS = frozenset("""two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen
eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred hundreds thousand thousands million millions
billion dozen dozens percent""".split())
# The headings of a skills line, such as \textbf{Programming Languages:}, name no fact.
HEADINGS = frozenset("""activities additional analysis and awards business certifications communication computer core coursework data
databases design development engineering equipment field finance frameworks general hardware interests interpersonal lab laboratory
languages leadership libraries marketing math mathematics media methods office operating operations other platforms practices
programming projects relevant research science skills software spoken systems teamwork technical technologies testing tools web
writing""".split())


def numbers(text: str) -> set[str]:
    return {re.sub(r"[\s\\]", "", n) for n in NUMBER.findall(text)}


def visible(tex: str) -> str:
    """What a reader sees of a document: no preamble, comments, sizes or command names."""
    tex = tex.partition(r"\begin{document}")[2] or tex
    tex = re.sub(r"(?<!\\)%.*", "", tex)
    tex = re.sub(r"\\(?:[vh]space\*?|begin|end|setlength\s*\{[^{}]*\}|color)\s*\{[^{}]*\}|\\\\\s*\[[^\]]*\]", " ", tex)
    return re.sub(r"\\[A-Za-z]+\*?", " ", tex)


def new_facts(new: str, existing: str) -> list[str]:
    """Numbers and capitalised names in `new` that neither document has yet. A name in small letters looks like any
    other word, so this can't see it."""
    seen = {w.lower() for w in re.findall(r"[\w+#]+", existing)}
    known = numbers(existing)
    new = re.sub(r"\\textbf\{([A-Za-z &/,]*):\}", lambda m: " ".join(
        w for w in re.findall(r"[A-Za-z]+", m[1]) if w.lower() not in HEADINGS) + ": ", new)
    new = re.sub(r"\\item\s+", ". ", new)            # a bullet's first word starts a sentence
    new = visible(new)
    found = numbers(new) - known | {w for w in re.findall(r"[a-z]+", new.lower()) if w in NUMBER_WORDS}
    for m in re.finditer(r"(?<![^\W_])[^\W\d_][\w+#]*", new):
        if not m.group()[0].isupper():
            continue
        starts = not (before := new[:m.start()].rstrip(" \t\n{}")) or before[-1] in ".!?:"
        if m.group() != "I" and not (starts and m.group().lower() in OPENERS):
            found.add(m.group())
    return sorted(w for w in found if w.lower() not in seen)


def fact_file(kit: Path, name: str) -> Path | None:
    """The candidate's own fact files, and not a posting or something a build wrote."""
    path = Path(os.path.abspath(kit / name))
    ours = path == Path(os.path.abspath(kit.parent / "profile.yaml")) or path == Path(os.path.abspath(kit / "config.md"))
    ours = ours or any(path.is_relative_to(os.path.abspath(kit / d)) for d in FACT_FOLDERS)
    return path if ours and path.is_file() else None


def check_fix(fix: dict, docs: dict[str, str], kit: Path, both: str) -> str | None:
    """Why this fix can't be applied, or None."""
    if fix.get("file") not in docs:
        return f"unknown file {fix.get('file')!r}"
    old, new = fix.get("old") or "", fix.get("new")
    if not old or new is None:
        return "needs both old and new"
    n = docs[fix["file"]].count(old.replace("\r\n", "\n"))
    if n != 1:
        return f"old text appears {n} times, not once"
    quote, src = fix.get("source_quote"), fix.get("source_file")
    if quote or src:
        path = fact_file(kit, str(src))
        if not quote or not path:
            return f"not a file of the candidate's facts: {src!r}"
        source = path.read_text(encoding="utf-8", errors="replace")
        if squash(quote) not in squash(source):
            return f"source_quote is not in {src}"
        both += "\n" + quote                # only the words it quotes, not all the file says
    if facts := new_facts(new, both):
        return "new names or numbers with no source: " + ", ".join(facts)
    return None


def load_fixes(path: Path) -> list[dict]:
    """The Tier 1 and 2 fixes. One review item can need two changes, so a repeated id gets a number: T1-1, T1-1#2."""
    out, count = [], {}
    for i, fix in enumerate(f for f in json.loads(path.read_text(encoding="utf-8-sig")) if f.get("tier") in (1, 2)):
        fid = str(fix.get("id") or f"#{i + 1}")
        count[fid] = count.get(fid, 0) + 1
        out.append({**fix, "id": fid if count[fid] == 1 else f"{fid}#{count[fid]}"})
    return out


def swap(docs: dict[str, str], fix: dict) -> dict[str, str]:
    old, new = (fix[k].replace("\r\n", "\n") for k in ("old", "new"))
    return {**docs, fix["file"]: docs[fix["file"]].replace(old, new, 1)}


def run(cmd: list[str], cwd: Path) -> str:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}, timeout=180,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.stdout + p.stderr


def inspect_docs(kit: Path, work: Path, files: dict[str, Path]) -> dict:
    """Compile the .tex copies in `work` and collect everything that could count as a failure."""
    from pypdf import PdfReader
    result = {"pages": {}, "issues": set(), "over": 0, "overfull": 0, "words": 0, "errors": []}
    for kind, tex in files.items():
        try:
            latex.compile_document(tex, kit / "resume_builder" / "templates", ["-interaction=nonstopmode", "-halt-on-error"],
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (latex.Refused, subprocess.TimeoutExpired) as e:
            result["errors"].append(f"{kind} did not compile: {e}")
            continue
        pdf, log = tex.with_suffix(".pdf"), tex.with_suffix(".log")
        if not pdf.exists():
            result["errors"].append(f"{kind} did not compile")
            continue
        result["pages"][kind] = len(PdfReader(str(pdf)).pages)
        result["overfull"] += log.read_text(encoding="latin-1", errors="replace").count("Overfull")
        out = run([sys.executable, str(TOOLS / "kitcheck.py"), str(tex), "--kit", str(kit)], TOOLS)
        result["issues"] |= {f"{kind}: {re.sub(r'[0-9]+', 'N', l[4:40])}" for l in out.splitlines()
                             if l.startswith("  - ") and not l.startswith("  - check:")}
        if m := re.search(r"Words \(body\): (\d+)", out):
            result["words"] = int(m.group(1))
        if kind == "resume":
            counter = TOOLS.parent / "kit" / "resume_builder" / "helpers" / "char_count.py"    # never the user's copy
            result["over"] = run([sys.executable, str(counter), "-f", "resume", str(tex)], TOOLS).count("| OVER")
    return result


def failures(before: dict, after: dict, limits: dict[str, int]) -> list[str]:
    out = list(after["errors"])
    out += [f"{k} is {n} pages" for k, n in after["pages"].items() if n > limits.get(k, 1)]
    if after["over"] > before["over"]:
        out.append("a bullet is now over the character limit")
    if after["overfull"] > before["overfull"]:
        out.append("new overfull box")
    if after["words"] > max(MAX_LETTER_WORDS, before["words"]):
        out.append(f"letter is {after['words']} words")
    out += [f"new check failure: {i}" for i in sorted(after["issues"] - before["issues"])]
    return out


def apply(session: Path, kit: Path, limits: dict[str, int] | None = None) -> tuple[list[str], dict[str, str]]:
    """`limits` is the most pages each document may have, 1 by default. Returns (applied ids, {failed id: reason})."""
    limits = limits or {}
    folder, name = session.parent, session.stem.removeprefix("session_")
    fixes = load_fixes(folder / f"fixes_{name}.json")
    paths = {k: folder / f"e2e_{name}_{k}.tex" for k in KINDS}
    paths = {k: p for k, p in paths.items() if p.exists()}
    raw = {k: p.read_bytes().decode("utf-8") for k, p in paths.items()}
    docs = {k: t.replace("\r\n", "\n") for k, t in raw.items()}
    both = "\n".join(map(visible, docs.values()))

    original = dict(docs)
    failed: dict[str, str] = {}
    usable = []
    for fix in fixes:
        fid = fix["id"]
        if why := check_fix(fix, docs, kit, both):
            failed[fid] = why
            continue
        docs = swap(docs, fix)
        usable.append((fid, fix))
    if not usable:
        return [], failed

    with tempfile.TemporaryDirectory() as tmp:
        def state(contents, label):
            work = Path(tmp) / label
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(folder, work, ignore=shutil.ignore_patterns("*.pdf", "*.log", "*.aux", "*.out"))
            files = {k: work / p.name for k, p in paths.items()}
            for k, f in files.items():
                f.write_bytes(contents[k].encode("utf-8"))
            return inspect_docs(kit, work, files)

        before = state(original, "before")
        applied = [fid for fid, _ in usable]
        if failures(before, state(docs, "after"), limits):
            # One bad fix shouldn't send the good ones to a model: add them one at a time.
            docs, applied = original, []
            for fid, fix in usable:
                if docs[fix["file"]].count(fix["old"].replace("\r\n", "\n")) != 1:
                    failed[fid] = "old text is gone once the other fixes are applied"
                elif problems := failures(before, state(swap(docs, fix), "one"), limits):
                    failed[fid] = "; ".join(problems)
                else:
                    docs = swap(docs, fix)
                    applied.append(fid)
            if not applied:
                return [], failed
            state(docs, "after")
        for k, p in paths.items():
            if docs[k] == raw[k].replace("\r\n", "\n"):
                continue
            text = docs[k].replace("\n", "\r\n") if "\r\n" in raw[k] else docs[k]
            p.write_bytes(text.encode("utf-8"))
            # written after the .tex, so the finishing check sees a current PDF
            for ext in (".pdf", ".log"):
                shutil.copyfile(Path(tmp) / "after" / p.with_suffix(ext).name, p.with_suffix(ext))

    with session.open("a", encoding="utf-8") as f:
        f.write(f"\n### Edit 1 ({date.today()}): fixes applied by tools/apply_fixes.py\n"
                f"- Applied: {', '.join(applied)}\n"
                + "".join(f"- Not applied: {k} ({v})\n" for k, v in failed.items())
                + "- Critique: STALE\n")
    return applied, failed

