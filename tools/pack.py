"""Put what a builder or critic has to read into a few files, so it doesn't search for it.

    python tools/pack.py --role builder --jd kit/JDs/x.txt
    python tools/pack.py --role critic --jd <jd> --session <session file>
    python tools/pack.py --role critic --jd <jd> --session <session file> --package-only   (pass 2)

profile.yaml comes first and wins over the kit's config.md, whose unfilled lines are left out. Parts a new
user doesn't have yet (bundles, voice guide, publications) are named as missing instead of failing the pack.
Every other file goes in whole. A role's files are split so each stays under one Read call.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 58_000
SR = "resume_builder"

EXPERIENCE = f"{SR}/experience/*.md"
FACTS = ["config.md", EXPERIENCE, f"{SR}/support/skills_taxonomy.md",
         "knowledge_base/notes/skills2market_answers.md", f"{SR}/support/pub_metadata.md"]
OPTIONAL = {                       # what the kit's own setup commands write; {pattern: name for the agent}
    f"{SR}/support/skills_taxonomy.md": "skills list (use the skills in the experience files)",
    "knowledge_base/notes/skills2market_answers.md": "recorded answers",
    f"{SR}/support/pub_metadata.md": "publications",
    f"{SR}/support/achievement_reframing_guide.md": "achievement reframing guide",
    f"{SR}/support/significance_*.md": "significance files",
    f"{SR}/bundles/bundle_*.md": "role bundles",
    f"{SR}/support/cl_voice.md": "voice guide",
    "knowledge_base/notes/cover_letter_*.md": "sample cover letters",
}
RULES = {
    "builder": ["CLAUDE.md", ".claude/skills/make-resume/SKILL.md", ".claude/skills/make-cl/SKILL.md",
                f"{SR}/reference/shared_ops.md", f"{SR}/reference/resume_reference.md",
                f"{SR}/reference/cl_reference.md", f"{SR}/reference/critical_rules.md",
                f"{SR}/reference/session_file_template.md", f"{SR}/support/ai_fingerprint_rules.md",
                f"{SR}/support/achievement_reframing_guide.md", f"{SR}/support/significance_*.md"],
    "critic": ["CLAUDE.md", ".claude/skills/critique/SKILL.md", f"{SR}/reference/critique_framework.md",
               f"{SR}/reference/shared_ops.md", f"{SR}/support/ai_fingerprint_rules.md",
               f"{SR}/support/cl_voice.md"],
}
POSTING = [f"{SR}/bundles/bundle_*.md", f"{SR}/support/cl_voice.md",
           "knowledge_base/notes/cover_letter_*.md", f"{SR}/templates/student_resume_template.tex",
           f"{SR}/templates/student_letter_template.tex"]


class PackError(RuntimeError):
    pass


def expand(kit: Path, patterns: list[str]) -> list[tuple[str, str]]:
    out = []
    for pat in patterns:
        hits = sorted(kit.glob(pat))
        if not hits and pat in OPTIONAL:
            continue
        if pat == EXPERIENCE and not any(p.name != "education.md" for p in hits):
            raise PackError("the knowledge base has no experience files yet")
        if not hits:
            raise PackError(f"nothing matches {pat} in {kit}")
        out += [(p.relative_to(kit).as_posix(), p.read_text(encoding="utf-8-sig", errors="replace"))
                for p in hits]
    return out


def filled_in(config: str) -> str:
    """config.md without the lines still holding a [placeholder] or an _Example_ row."""
    keep = [line for line in config.splitlines()
            if not re.search(r"\[[^\]\n]+\](?!\()", line) and not re.match(r"\|\s*_", line)]
    return "\n".join(keep) + "\n"


def facts_of(root: Path, kit: Path) -> list[tuple[str, str]]:
    profile = root / "profile.yaml"
    if not profile.exists():
        raise PackError(f"missing {profile}")
    facts = [(name, filled_in(text) if name == "config.md" else text) for name, text in expand(kit, FACTS)]
    missing = [name for pat, name in OPTIONAL.items() if not any(kit.glob(pat))]
    note = "Not set up for this candidate: " + (", ".join(missing) or "nothing is missing") + ".\n"
    return [("what this candidate doesn't have", note),
            ("../profile.yaml (wins over every other file)", profile.read_text(encoding="utf-8-sig")), *facts]


def split(parts: list[tuple[str, str]], limit: int = LIMIT) -> list[str]:
    """Join whole files into chunks under the limit; a file that is itself too big is cut on lines."""
    pieces = []
    for name, text in parts:
        head = f"\n\n===== {name} =====\n"
        block = head + text
        while len(block) > limit:
            cut = block.rfind("\n", len(head), limit) + 1 or limit
            pieces.append(block[:cut])
            block = f"\n\n===== {name} (continued) =====\n" + block[cut:]
        pieces.append(block)
    chunks = [""]
    for piece in pieces:
        if chunks[-1] and len(chunks[-1]) + len(piece) > limit:
            chunks.append("")
        chunks[-1] += piece
    return chunks


def run(script: str, args: list[str]) -> str:
    """What one of the check scripts beside this one prints. The copy in the user's folder is never run."""
    spec = importlib.util.spec_from_file_location(Path(script).stem, ROOT / script)
    tool = importlib.util.module_from_spec(spec)
    out, before, code = io.StringIO(), sys.argv, 0
    sys.argv = [script, *args]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            spec.loader.exec_module(tool)
            code = tool.main() or 0
    except SystemExit as e:
        code = e.code or 0
    except Exception as e:                      # the critic sees that a check failed, and the pack still gets made
        out.write(f"{type(e).__name__}: {e}\n")
        code = 1
    finally:
        sys.argv = before
    return f"$ {script} {' '.join(args)}\n{out.getvalue()}(exit {code})\n"


def package(root: Path, kit: Path, jd: Path, session: Path) -> list[tuple[str, str]]:
    folder = session.parent
    name = session.stem.removeprefix("session_")
    resume, letter = folder / f"e2e_{name}_resume.tex", folder / f"e2e_{name}_cover_letter.tex"
    parts = [(p.name, p.read_text(encoding="utf-8", errors="replace"))
             for p in (jd, session, resume, letter) if p.exists()]
    if not resume.exists():
        raise PackError(f"missing {resume}")
    checks = run("kit/resume_builder/helpers/char_count.py", ["-f", "resume", str(resume)])
    check, against = "tools/kitcheck.py", ["--jd", str(jd), "--kit", str(kit)]
    checks += run(check, [str(resume), *against])
    if letter.exists():
        checks += run(check, [str(letter), *against, "--resume", str(resume)])
    return parts + [("mechanical checks", checks)]


def build(root: Path, role: str, jd: Path, session: Path | None = None,
          package_only: bool = False, bundles: list[str] | None = None, out: Path | None = None) -> list[Path]:
    kit = root / "kit"
    facts = facts_of(root, kit)
    if role == "builder":
        posting = [(jd.name, jd.read_text(encoding="utf-8", errors="replace"))]
        bundles = [b for b in bundles or [] if b != "none"]      # what Set up writes for a role without a bundle
        patterns = POSTING if not bundles else [f"{SR}/bundles/bundle_{b}.md" for b in bundles] + POSTING[1:]
        posting += expand(kit, patterns)
        groups = {"facts": facts, "rules": expand(kit, RULES[role]), "posting": posting}
    else:
        if session is None:
            raise PackError("the critic pack needs --session")
        groups = {"package": package(root, kit, jd, session)}
        if not package_only:
            groups = {"facts": facts, "rules": expand(kit, RULES[role]), **groups}
    out = out or root / "state" / "packs" / (session.parent.name if session else jd.stem)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for group, parts in groups.items():
        for old in out.glob(f"{role}_{group}_*.md"):
            old.unlink()
        for i, chunk in enumerate(split(parts), 1):
            f = out / f"{role}_{group}_{i}.md"
            f.write_text(chunk, encoding="utf-8")
            written.append(f)
    return written


def main(argv: list[str] | None = None, root: Path = ROOT, out: Path | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--role", choices=["builder", "critic"])
    ap.add_argument("--jd", type=Path)
    ap.add_argument("--session", type=Path)
    ap.add_argument("--package-only", action="store_true")
    ap.add_argument("--bundle", action="append", help="builder: only these role bundles (default all)")
    a = ap.parse_args(argv)
    if not a.role or not a.jd:
        ap.error("--role and --jd are required")
    try:
        files = build(root, a.role, a.jd.resolve(), a.session.resolve() if a.session else None,
                      a.package_only, a.bundle, out)
    except (PackError, FileNotFoundError) as e:
        print(f"pack failed: {e}", file=sys.stderr)
        return 1
    for f in files:
        print(f"{f.as_posix()}  ({f.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
