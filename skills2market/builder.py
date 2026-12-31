"""Make one application package headless, and
report every text change as it happens.

kit-builder -> kit-critic (pass 1) -> tools/apply_fixes.py -> kit-editor for failed fixes ->
kit-critic (pass 2) -> apply once more -> check the PDFs.

Progress is kept in output/<Folder>/_skills2market/build.json, so a stopped or failed build carries on
from the last finished step. Safe to run several at once on different listings.

A package made again after its questions were answered (JobRecord.regenerating) starts over from its
finished files. The earlier ones stay in _skills2market/earlier/, and `restore` puts them back.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import shutil
import threading
from pathlib import Path
from urllib.parse import urlparse

from skills2market import claude, kit, sources
from skills2market.claude import Stopped
from skills2market.config import Candidate
from skills2market.latex import Refused
from skills2market.models import norm_company, norm_title
from skills2market.policy import ai_policy
from skills2market.sources.enrich import ensure_description
from skills2market.store import Hub, JobRecord, Question, QuestionStore, read_json, write_json
from skills2market.scoring import default_snapshots, prompt_block, snapshot as scoring_snapshot, weights_from
from tools import apply_fixes

log = logging.getLogger(__name__)

__all__ = ["build", "restore", "Stopped", "NeedsCandidate"]

KINDS = ("resume", "cover_letter")
TOOLS = claude.KIT_TOOLS
# Agents may write only in their own package's folder (`writes`); whatever isn't allowed is refused. These come on top,
# for the app's notes on the package and for files that Claude Code itself would follow as rules. Each path starts with
# "/", the folder Claude was started in. One that starts with "./" would move when an agent uses `cd`.
DENIED = ["Bash(git:*)"] + [f"Edit(/{p})" for p in (
    "tools/**", "briefs/**", ".claude/**", "state/**", "profile.yaml", "settings.yaml",
    "kit/knowledge_base/**", "kit/resume_builder/**", "kit/JDs/**", "kit/.claude/**", "kit/config.md",
    "kit/output/*/_skills2market/**", "kit/output/**/.claude/**", "**/CLAUDE.md", "**/CLAUDE.local.md")]


def writes(folder: Path) -> list[str]:
    """The permission to write in one package's folder. An unusual character in its name matches as any character."""
    return [f"Edit(/kit/output/{re.sub(r'[^A-Za-z0-9_.-]', '?', folder.name)}/**)"]

REPORT = """

After your report, end your reply with one fenced json block and nothing after it:
```json
{{{fields}}}
```
`questions` are only for facts about the candidate that nobody else can know."""
ASK = '"questions": [{"question": "...", "why": "what it changes"}]'
UNMET = '"unmet_requirements": ["a requirement stated in the posting that the candidate plainly does not meet"]'
BUILDER_FIELDS = ('"status": "BUILT | NEEDS_CANDIDATE | FAILED", "message": "", ' + ASK + ", " + UNMET +
                  ', "concerns": ["what the student should check before applying: a claim you are unsure about, an '
                  'eligibility rule. One plain sentence each, without tool, file or rule names"]')
CRITIC_FIELDS = ('"score": 0.0, "unsupported": ["claims still unsupported or overstated that your fix '
                 'file does NOT fix"], ' + ASK + ", " + UNMET)
EDITOR_FIELDS = '"applied": ["id"], "skipped": [{"id": "", "reason": ""}], ' + ASK

_claim_lock = threading.Lock()


class NeedsCandidate(Exception):
    """The package can't be written truthfully without an answer only the candidate has."""

    def __init__(self, message: str, questions: list[Question] | None = None):
        super().__init__(message)
        self.questions = questions or []


# ---------- reading the agents' reports ----------

def parse_report(text: str) -> dict:
    """The final JSON block of a report; falls back to reading the plain text."""
    text = text or ""
    for block in reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            data["_json"] = True
            data["questions"] = [_question(q) for q in _listed(data.get("questions"))]
            data["questions"] = [q for q in data["questions"] if q["question"]]
            return data
    out: dict = {"_json": False, "questions": _text_questions(text)}
    if m := re.search(r"STATUS:\W*(BUILT|NEEDS_CANDIDATE|FAILED)", text):
        out["status"] = m.group(1)
    return out


def _listed(v) -> list:
    return v if isinstance(v, list) else [v] if v else []


def _question(q) -> dict:
    if isinstance(q, dict):
        return {"question": str(q.get("question", "")).strip(), "why": str(q.get("why", "")).strip()}
    text = str(q).strip()
    if re.fullmatch(r"(none|no|n/?a)\.?", text, re.I):
        return {"question": "", "why": ""}
    if m := re.match(r"(.*\?)\s*(.*)", text, re.S):
        return {"question": m.group(1), "why": re.sub(r"^\(?(would change:?)?\s*|\)$", "", m.group(2).strip())}
    return {"question": text, "why": ""}


def _text_questions(text: str) -> list[dict]:
    """Lines under a "Questions for the candidate" heading (or written on it)."""
    out, inside = [], False
    for line in text.splitlines():
        if m := re.match(r"\W*questions?(?: for the candidate)?\b[^:?]*:\**\s*(.*)$", line, re.I):
            inside = True
            line = m.group(1)
            if not line.strip():
                continue
        elif not inside:
            continue
        elif not re.match(r"\s*(?:[-*•]|\d+[.)])\s+", line):
            if line.strip() or out:
                inside = False
            continue
        q = _question(re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line))
        if q["question"]:
            out.append(q)
    return out


# ---------- LaTeX and critique text ----------

def plain(tex: str) -> str:
    """LaTeX with the markup noise removed; the words stay as written."""
    s = re.sub(r"(?<!\\)%.*", "", tex or "")
    s = re.sub(r"\\href\{[^{}]*\}", "", s)
    for _ in range(4):
        s = re.sub(r"\\(?:textbf|textit|emph|mbox|underline|textsc|text)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\([%&$#_{}])", "\x00\\1", s)
    s = s.replace("---", "—").replace("--", "–").replace("~", " ").replace("\\\\", "\n")
    s = re.sub(r"\\(?:item|noindent|small|hfill|par)\b", " ", s)
    s = re.sub(r"(?<!\x00)\$\\?(sim|times|approx)?\$?", lambda m: {"sim": "~", "times": "×", "approx": "≈"}
               .get(m.group(1), ""), s)
    s = re.sub(r"\\[a-zA-Z]+\*?", " ", s)
    s = re.sub(r"(?<!\x00)[{}]", " ", s).replace("\x00", "")
    return "\n".join(" ".join(line.split()) for line in s.splitlines() if line.strip())


def why_for(critique: str, fix_id: str) -> str:
    """What the critique says next to this fix id."""
    lines = critique.splitlines()
    mark = re.compile(rf"(?<![\w-]){re.escape(fix_id)}(?![\w-]|\.\d)")
    hits = [i for i, line in enumerate(lines) if mark.search(line)]
    hits.sort(key=lambda i: lines[i].lstrip().startswith("|"))      # its own entry explains more than a table row
    for i in hits:
        line = lines[i]
        if line.lstrip().startswith("|"):
            text = " — ".join(c.strip() for c in line.strip().strip("|").split("|")
                              if c.strip() and not mark.fullmatch(c.strip(" *")))
        else:
            block = [line]
            for more in lines[i + 1:i + 8]:
                if not more.strip() or re.match(r"\s*(#|\||[-*]?\s*\**[A-Z]\d-\d)", more):
                    break
                block.append(more)
            text = " ".join(block)
        text = mark.sub("", text).replace("**", "")
        text = re.sub(r"\((?:about )?[+±][\d.]+[^()]*\)|\(\s*\)", "", " ".join(text.split()))
        text = re.sub(r"^[\s,.:;|#*—–-]*(?:(?:the )?(?:resume|cover letter|letter)\b[\s,.:;—–-]*)?", "", text)
        text = re.sub(r"\s+([,.;:])", r"\1", text).strip(" #-*:|—,")
        return (text[:1].upper() + text[1:])[:400]
    return ""


def verdict(state: dict, standing: bool = False, policy: str = "") -> str:
    """What to look at before applying, the serious points first."""
    first, then = [], []
    if policy:
        first.append(f'The posting limits applicants\' use of AI: "{policy}"')
    reports = [state.get(k) or {} for k in ("builder", "pass1", "pass2")]
    last = state.get("pass2") or state.get("pass1") or {}
    # the latest report that names any: builder and critic word the same requirement differently
    unmet = next((us for r in reversed(reports) if (us := [str(u) for u in _listed(r.get("unmet_requirements"))])), [])
    if standing:
        first.append("The posting asks for higher class standing than yours.")
    first += [f"Posting requirement you don't meet: {u}" for u in unmet]
    if not last.get("read", False):
        first.append("The critic's last report couldn't be read; check the critique file.")
    first += [f"Claim the critic still calls unsupported or overstated: {u}"
             for u in _listed(last.get("unsupported"))]
    for key, label in (("fix1", "pass1"), ("fix2", "pass2")):
        rnd = state.get(key) or {}
        final = key == "fix2" or not state.get("pass2")       # no later pass looked at the result
        for fid, info in (rnd.get("failed") or {}).items():
            note = f"Fix {fid} from {label} was not applied: {info['reason']}"
            (first if final and info.get("tier") == 1 else then).append(note)
    then += [str(c) for c in _listed((state.get("builder") or {}).get("concerns"))]
    if (state.get("fix2") or {}).get("applied") or (not state.get("pass2") and (state.get("fix1") or {}).get("applied")):
        then.append("The last fixes came after the score, and the critic hasn't checked them. Read both documents again.")
    return "\n".join(first + then)


# ---------- one build ----------

def build(settings, rec: JobRecord, hub: Hub, questions: QuestionStore,
          stop: threading.Event) -> kit.Package:
    return _Build(settings, rec, hub, questions, stop).run()


def _keep(folder: Path, state: dict) -> None:
    """Copy a finished package aside. The suffix hides the copies from everything that looks for packages."""
    earlier = folder / "_skills2market" / "earlier"
    shutil.rmtree(earlier, ignore_errors=True)
    earlier.mkdir(parents=True, exist_ok=True)
    for p in folder.iterdir():
        if p.is_file() and p.suffix in (".tex", ".pdf", ".md", ".json"):
            shutil.copy2(p, earlier / f"{p.name}.bak")
    write_json(earlier / "build.json.bak", state)


def restore(folder: Path, token: str) -> None:
    """Put back the documents from before regeneration `token`. Does nothing if it hadn't touched them.
    Raises OSError when a file can't be replaced (open in a PDF reader); it can then be called again."""
    progress = folder / "_skills2market" / "build.json"
    if not token or read_json(progress, {}).get("regenerating") != token:
        return
    earlier = folder / "_skills2market" / "earlier"
    for p in earlier.glob("*.bak"):
        target = folder / p.name.removesuffix(".bak")
        if p.name != "build.json.bak" and not (target.exists() and target.read_bytes() == p.read_bytes()):
            shutil.copy2(p, target)
    write_json(progress, read_json(earlier / "build.json.bak", {}))      # last: until then this can be repeated


class _Build:
    def __init__(self, settings, rec, hub, questions, stop):
        self.settings, self.rec, self.hub, self.questions, self.stop = settings, rec, hub, questions, stop
        self.kit = Path(settings.kit_path).resolve()
        self.root = self.kit.parent          # the working folder (skills2market.workspace)
        self.candidate = Candidate.load()
        self.job = rec.job
        self.shadow: dict[str, str | None] = {}
        self.pending: dict[str, tuple[str, dict]] = {}        # tool_use id -> (tool, input)
        self.fixes: list[dict] = []          # the editor's failed fixes, to keep their tweak ids
        self.last_step = ""

    # ----- events -----

    def emit(self, kind: str, **data) -> None:
        self.hub.emit(kind, self.rec.key, **data)

    def step(self, text: str) -> None:
        if text != self.last_step:
            self.last_step = text
            self.emit("step", text=text)

    def tweak(self, tid: str, doc: str, state: str, old: str, new: str, why: str = "",
              tier: int = 0, source: str = "") -> None:
        a, b = plain(old), plain(new)
        if a == b:
            a, b = old, new                  # a layout-only change: show the markup
        self.emit("tweak", id=tid, doc=doc, state=state, old=a, new=b, why=why, tier=tier, source=source)

    def check_stop(self) -> None:
        if self.stop.is_set():
            raise Stopped()

    # ----- files -----

    def tex(self, doc: str) -> Path:
        return self.folder / f"e2e_{self.name}_{doc}.tex"

    def read(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        except OSError:
            return None

    def save(self) -> None:
        write_json(self.folder / "_skills2market" / "build.json", self.state)

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    @property
    def session(self) -> Path:
        return self.folder / f"session_{self.name}.md"

    @property
    def critique(self) -> Path:
        return self.folder / f"critique_{self.name}.md"

    @property
    def fix_file(self) -> Path:
        return self.folder / f"fixes_{self.name}.json"

    def start_over(self) -> None:
        """The candidate answered this package's questions: make it again from its finished files."""
        session, token = Path(self.rec.session_file), self.rec.regenerating
        if not self.rec.session_file or not session.exists():
            raise claude.ClaudeError("the package folder is missing")
        self.folder, self.name = session.parent, session.stem.removeprefix("session_")
        self.state = read_json(self.folder / "_skills2market" / "build.json", {})
        if self.state.get("regenerating") == token:              # carries on where it stopped
            return
        if self.state.get("name") != self.name:                  # its progress file is gone
            self.state = {"jd": self.jd.name, "name": self.name, "built": True}
        _keep(self.folder, self.state)
        self.state = {"jd": self.jd.name, "name": self.name, "built": False, "regenerating": token,
                      "cost_usd": self.state.get("cost_usd", 0.0)}
        self.save()
        for old in (self.critique, self.fix_file):               # they describe the earlier documents
            old.unlink(missing_ok=True)

    def locate(self) -> None:
        """Find this listing's package, or claim a new folder and session name for it."""
        out = self.kit / "output"
        out.mkdir(exist_ok=True)
        with _claim_lock:
            for f in sorted(out.glob("*/_skills2market/build.json")):
                state = read_json(f, {})
                if state.get("jd") == self.jd.name:
                    self.folder, self.name, self.state = f.parent.parent, state["name"], state
                    return
            company = "".join(w.title() for w in norm_company(self.job.company).split()[:3]) or "Company"
            if re.fullmatch(r"con|prn|aux|nul|(com|lpt)\d", company, re.I):      # names Windows keeps for itself
                company += "Co"
            options = [company, self.job.slug()] + [f"{self.job.slug()}_{i}" for i in range(2, 50)]
            for folder in options:
                try:
                    (out / folder).mkdir()
                    break
                except FileExistsError:
                    continue
            else:
                raise claude.ClaudeError(f"no free output folder for {company}")
            self.folder = out / folder
            taken = {p.stem.removeprefix("session_") for p in out.glob("**/session_*.md")}
            taken |= {read_json(f, {}).get("name") for f in out.glob("*/_skills2market/build.json")}
            words = norm_company(self.job.company).split()[:2] + norm_title(self.job.title).split()[:4]
            base = "_".join(re.sub(r"[^a-z0-9]", "", w) for w in words if re.sub(r"[^a-z0-9]", "", w))
            base = base or "package"
            self.name, n = base, 1
            while self.name in taken:
                n += 1
                self.name = f"{base}_{n}"
            self.state = {"jd": self.jd.name, "name": self.name, "built": False}
            self.save()

    # ----- running an agent -----

    def agent(self, agent: str, prompt: str, *, model: str = "", resume: str = "") -> claude.ClaudeResult:
        self.check_stop()
        self.pending.clear()

        def on_limit(until: str) -> None:
            self.emit("log", text=f"Claude usage limit reached; waiting until about {until}." if until
                      else "Trying again after the usage limit.", limit_until=until)

        try:
            return claude.run_stream(self.settings, prompt, self.root, stop=self.stop,
                                     on_event=self.watch, on_limit=on_limit, agent=agent,
                                     model=model, resume=resume, tools=TOOLS + writes(self.folder), disallowed=DENIED, package=self.folder.name)
        finally:
            if agent != "kit-critic":
                self.sync()
            self.save()

    def watch(self, ev: dict) -> None:
        """Showing progress must never stop a build."""
        try:
            self.on_stream(ev)
        except Exception:
            log.exception("couldn't show a stream event")

    def on_stream(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "result":
            self.state["cost_usd"] = self.state.get("cost_usd", 0.0) + float(ev.get("total_cost_usd") or 0)
            model_usage = ev.get("modelUsage") or {}
            if model_usage:
                model = next(iter(model_usage.values())) if isinstance(model_usage, dict) else {}
                if isinstance(model, dict) and model.get("contextWindow"):
                    usage = self.hub.token_usage.get(self.rec.key, {})
                    if usage:
                        self.emit("token_usage", **{**usage, "context_window": int(model["contextWindow"])})
            return
        message = ev.get("message")              # a dict, except in some system events
        if kind == "assistant" and isinstance(message, dict):
            usage = message.get("usage") or {}
            used = sum(int(usage.get(name) or 0) for name in
                       ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            if used:
                self.emit("token_usage", used=used, context_window=200_000,
                          session_id=ev.get("session_id", ""), model=message.get("model", ""))
        content = message.get("content") if isinstance(message, dict) else None
        if kind not in ("assistant", "user") or not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                tool, args = block.get("name", ""), block.get("input") or {}
                self.pending[block.get("id", "")] = (tool, args)
                if text := self.describe(tool, args):
                    self.step(text)
            elif block.get("type") == "tool_result":
                tid = block.get("tool_use_id", "")
                tool, args = self.pending.pop(tid, ("", {}))
                if tool in ("Edit", "Write") and not block.get("is_error"):
                    self.changed(tid, tool, args)

    def describe(self, tool: str, args: dict) -> str:
        path = str(args.get("file_path", "")).replace("\\", "/")
        name = path.rsplit("/", 1)[-1]
        if tool == "Read":
            if "/JDs/" in path:
                return "reading the posting"
            if "/packs/" in path:
                return "reading the facts and rules"
            return "looking at the finished PDF" if name.endswith(".pdf") else ""
        if tool == "WebSearch":
            return f"checking a company fact: {args.get('query', '')}"
        if tool == "WebFetch":
            return f"reading {urlparse(str(args.get('url', ''))).netloc}"
        if tool == "Bash":
            cmd = str(args.get("command", ""))
            if "pdflatex" in cmd:
                return "compiling the " + ("cover letter" if "cover_letter" in cmd else "resume")
            if "pack.py" in cmd:
                return "gathering the facts and rules"
            if "kitcheck" in cmd or "char_count" in cmd:
                return "running the mechanical checks"
        if tool in ("Write", "Edit"):
            for start, text in (("session_", "writing the session notes"), ("critique_", "writing the critique"),
                                ("fixes_", "writing the list of fixes")):
                if name.startswith(start):
                    return text
        return ""

    def doc_of(self, file_path: str) -> str:
        p = Path(file_path.replace("\\", "/"))
        if p.parent.name == self.folder.name:
            for doc in KINDS:
                if p.name == self.tex(doc).name:
                    return doc
        return ""

    def changed(self, tid: str, tool: str, args: dict) -> None:
        """A successful Edit or Write of one of the two documents."""
        doc = self.doc_of(str(args.get("file_path", "")))
        if not doc:
            return
        before = self.shadow.get(doc)
        if tool == "Write":
            self.compare(doc, str(args.get("content", "")).replace("\r\n", "\n"), tid)
            return
        old = str(args.get("old_string", "")).replace("\r\n", "\n")
        new = str(args.get("new_string", "")).replace("\r\n", "\n")
        fix = next((f for f in self.fixes if f["doc"] == doc and old and f["old"]
                    and (f["old"] in old or old in f["old"])), None)
        self.tweak(fix["tid"] if fix else f"e:{tid}", doc, "applied", old, new,
                   *((fix["why"], fix["tier"], fix["source"]) if fix else ()))
        if before is not None and old in before:
            self.shadow[doc] = before.replace(old, new, -1 if args.get("replace_all") else 1)
        else:
            self.shadow[doc] = self.read(self.tex(doc))

    def compare(self, doc: str, after: str, tid: str) -> None:
        """Line by line tweaks between what has been shown and `after`."""
        before, self.shadow[doc] = self.shadow.get(doc), after
        if before is None:
            self.step(f"wrote the first draft of the {doc.replace('_', ' ')}")
            return
        a = [line for line in before.splitlines() if line.strip()]
        b = [line for line in after.splitlines() if line.strip()]
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        for n, (op, i1, i2, j1, j2) in enumerate(op_ for op_ in ops if op_[0] != "equal"):
            self.tweak(f"w:{tid}:{n}", doc, "applied", "\n".join(a[i1:i2]), "\n".join(b[j1:j2]))

    def sync(self) -> None:
        """Show changes that didn't come through Edit or Write (a copy, a script)."""
        for doc in KINDS:
            now = self.read(self.tex(doc))
            if now is not None and now != self.shadow.get(doc):
                stamp = hashlib.sha1(now.encode()).hexdigest()[:8]
                self.compare(doc, now, stamp)

    def ask(self, items: list[dict], why: str = "") -> list[Question]:
        qs = [Question(q["question"], company=self.job.company, title=self.job.title,
                       job_key=self.rec.key, why=q["why"] or why) for q in items]
        for q in self.questions.add(*qs):
            self.emit("question", id=q.id)
        return qs

    # ----- steps -----

    def ready(self) -> None:
        """What every package needs. Checked first, so nothing is spent on a build that can't work."""
        if not self.candidate.name:
            raise NeedsCandidate("Add your name in Your profile, then create this again.")
        files = (self.kit / "resume_builder" / "experience").glob("*.md")
        if not any(p.name != "education.md" for p in files):           # Set up writes that one from the form
            raise NeedsCandidate("Add your experience in Your profile, then create this again.")

    def run(self) -> kit.Package:
        self.check_stop()
        self.ready()
        self.step("reading the posting")
        ensure_description(sources.http(), self.job)
        self.jd = kit.save_jd(self.kit, self.job)
        self.policy = ai_policy(kit.jd_body(self.jd))
        self.start_over() if self.rec.regenerating else self.locate()
        self.shadow = {d: self.read(self.tex(d)) for d in KINDS}
        self.add_class()
        try:
            if not self.state.get("built"):
                self.make()
            passes = int(self.settings.get("score_loop.max_passes", 2))
            if not self.state.get("pass1"):
                self.pass1()
            self.apply_round("fix1", "pass1")
            if passes >= 2:
                if not self.state.get("pass2"):
                    self.pass2()
                if self.state["pass2"].get("new_fixes"):
                    self.apply_round("fix2", "pass2")
            return self.finish()
        finally:
            self.save()

    def add_class(self) -> None:
        """The layout file, for a user who makes the PDF again by hand. The app itself always uses the template's."""
        cls = self.kit / "resume_builder" / "templates" / "resume.cls"
        if cls.exists():
            shutil.copyfile(cls, self.folder / "resume.cls")

    def make(self) -> None:
        self.step("building the resume and cover letter")
        notes = []
        if self.job.extra.get("standing_issue"):
            notes.append("The posting asks for higher class standing than the candidate's, who applies anyway.")
        if self.policy:
            notes.append(f'The posting limits applicants\' use of AI: "{self.policy}"')
        answered = self.questions.all("answered", self.rec.key)
        if self.state.get("regenerating"):
            notes.append("This package was finished, and is made again because the candidate has now answered its questions. "
                         "Revise the files already in the output folder: work in each answer that makes them "
                         "stronger for this posting, keep what is still right, and run every check again. The answers:"
                         + "".join(f"\n- {q.question} -> {q.answer or 'Not known: leave it out.'}"
                                   for q in answered))
        elif any(self.folder.glob("e2e_*.tex")) or self.session.exists():
            notes.append("An earlier run stopped part way: finish the files already in the output folder.")
        prompt = (f"JD file: {self.rel(self.jd)}\nOutput folder: {self.folder.name}\n"
                  f"Session name: {self.name}\nTerm: {self.settings.term}\n"
                  f"Notes on this listing: {' '.join(notes) or 'none'}" + REPORT.format(fields=BUILDER_FIELDS))
        report = parse_report(self.agent("kit-builder", prompt).text)
        asked = self.ask(report["questions"])
        status = str(report.get("status", "")).upper()
        message = str(report.get("message") or "")
        if status.startswith("NEEDS"):
            if not asked:
                asked = self.ask([{"question": message or "The builder needs a fact about you; see the "
                                   f"session file {self.session.name}.", "why": "the package can't be written"}])
            raise NeedsCandidate(message or "The package needs an answer from you.", asked)
        files = all(self.tex(d).exists() for d in KINDS) and self.session.exists()
        if status.startswith("FAIL") or not files:
            raise claude.ClaudeError("kit-builder failed: " + (message or "the documents were not written"))
        self.state["builder"] = {k: report.get(k) for k in ("concerns", "unmet_requirements")}
        self.state["answers_used"] = [q.id for q in answered]
        self.state["built"] = True
        self.save()

    def review(self, key: str, pass_no: int, prompt: str, resume: str = "") -> None:
        """One critic pass: run it, and keep its score and report."""
        before = self.read(self.critique)
        weights = weights_from(self.settings)
        res = self.agent("kit-critic", prompt + prompt_block(weights) + REPORT.format(fields=CRITIC_FIELDS),
                         model=claude.critique_model(self.settings), resume=resume)
        report = parse_report(res.text)
        self.ask(report["questions"], "asked by the critic")
        text = self.read(self.critique)
        if not text or text == before or (pass_no == 1 and not self.fix_file.exists()):
            raise claude.ClaudeError(f"kit-critic didn't save its review (pass {pass_no})")   # its fixes would be lost
        score = kit.parse_score(text)
        if score is None:
            score = kit.parse_score(res.text)
        if score is None and isinstance(report.get("score"), (int, float)) and report["score"] > 0:
            score = float(report["score"])
        if score is None:
            raise claude.ClaudeError(f"kit-critic pass {pass_no} gave no score")
        self.state[key] = {"score": float(score), "read": report["_json"], "session": res.session_id,
                           "scoring": scoring_snapshot(weights),
                           "unsupported": _listed(report.get("unsupported")),
                           "unmet_requirements": report.get("unmet_requirements")}
        self.emit("score", score=float(score), pass_no=pass_no, weight_set=scoring_snapshot(weights))

    def pass1(self) -> None:
        self.step("critic: scoring, pass 1")
        for old in (self.critique, self.fix_file):               # from a pass that broke off
            old.unlink(missing_ok=True)
        self.review("pass1", 1, f"Pass 1\nSession file: {self.rel(self.session)}\n"
                                f"JD file: {self.rel(self.jd)}")
        self.save()

    def pass2(self) -> None:
        self.step("critic: scoring again, pass 2")
        before = self.state.setdefault("fixes_hash", self.fix_hash())
        self.save()
        files = f"Session file: {self.rel(self.session)}\nJD file: {self.rel(self.jd)}"
        first = self.state["pass1"].get("session", "")
        fresh = (f"Pass 2. You were not the pass 1 critic.\n{files}\n"
                 f"Pass 1 critique: {self.rel(self.critique)}")
        if first:
            try:
                self.review("pass2", 2, f"Pass 2: re-score the edited package.\n{files}", resume=first)
            except claude.UsageLimitError:
                raise
            except claude.ClaudeError as e:
                self.emit("log", text=f"Couldn't continue the pass 1 critic ({e}); starting a fresh one.")
                self.review("pass2", 2, fresh)
        else:
            self.review("pass2", 2, fresh)
        self.state["pass2"]["new_fixes"] = self.fix_hash() not in ("", before)
        self.save()

    def fix_hash(self) -> str:
        text = self.read(self.fix_file)
        return hashlib.sha1(text.encode()).hexdigest() if text else ""

    def load_fixes(self, pass_key: str) -> list[dict]:
        critique = self.read(self.critique) or ""
        out = []
        for f in apply_fixes.load_fixes(self.fix_file):
            fid = f["id"]
            out.append({"id": fid, "tid": f"{pass_key}:{fid}", "tier": f["tier"],
                        "doc": str(f.get("file")), "old": str(f.get("old") or "").replace("\r\n", "\n"),
                        "new": str(f.get("new") or "").replace("\r\n", "\n"),
                        "source": str(f.get("source_file") or ""), "why": why_for(critique, fid.partition("#")[0] or fid)})
        return out

    def show(self, fix: dict, state: str, reason: str = "") -> None:
        why = f"{fix['why']} (not applied: {reason})".strip() if reason else fix["why"]
        self.tweak(fix["tid"], fix["doc"], state, fix["old"], fix["new"], why, fix["tier"], fix["source"])

    def apply_round(self, key: str, pass_key: str) -> None:
        """Apply one critique's fixes by script, then give the editor what the script couldn't do."""
        rnd = self.state.get(key)
        if rnd is None:
            if not self.fix_file.exists():
                return
            self.check_stop()
            self.step("applying the critic's fixes")
            try:
                fixes = self.load_fixes(pass_key)
                for f in fixes:
                    self.show(f, "proposed")
                applied, failed = apply_fixes.apply(self.session, self.kit, {d: self.candidate.pages(d) for d in KINDS})
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
                self.state[key] = {"applied": [], "edited": True,
                                   "failed": {"file": {"tier": 1, "reason": f"the fix list couldn't be read: {e}"}}}
                self.save()
                return
            byid = {f["id"]: f for f in fixes}
            for fid in applied:
                self.show(byid[fid], "applied")
            for fid, reason in failed.items():
                self.show(byid[fid], "failed", reason)
            self.shadow = {d: self.read(self.tex(d)) for d in KINDS}
            rnd = self.state[key] = {"applied": applied, "edited": not failed, "failed": {
                fid: {"tier": byid[fid]["tier"], "reason": reason} for fid, reason in failed.items()}}
            self.save()
        if rnd["edited"]:
            return
        self.step("editor: applying the fixes the script couldn't")
        self.fixes = [f for f in self.load_fixes(pass_key) if f["id"] in rnd["failed"]]
        ids = "\n".join(f"- {fid}: {info['reason']}" for fid, info in rnd["failed"].items())
        prompt = (f"Session file: {self.rel(self.session)}\nJD file: {self.rel(self.jd)}\n"
                  f"FAILED ids from tools/apply_fixes.py:\n{ids}" + REPORT.format(fields=EDITOR_FIELDS))
        report = parse_report(self.agent("kit-editor", prompt).text)
        self.ask(report["questions"], "asked by the editor")
        skipped = {str(s.get("id")): str(s.get("reason", "")) for s in _listed(report.get("skipped"))
                   if isinstance(s, dict)}
        for f in self.fixes:
            text = " ".join((self.read(self.tex(f["doc"])) or "").split()) if f["doc"] in KINDS else ""
            new, old = " ".join(f["new"].split()), " ".join(f["old"].split())
            done = f["id"] not in skipped and bool(text) and (
                f["id"] in map(str, _listed(report.get("applied"))) or
                (new in text if new else old not in text))
            if done:
                rnd["failed"].pop(f["id"])
                rnd["applied"].append(f["id"])
                self.show(f, "applied")
            else:
                reason = skipped.get(f["id"]) or rnd["failed"][f["id"]]["reason"]
                rnd["failed"][f["id"]]["reason"] = reason
                self.show(f, "failed", reason)
        rnd["edited"] = True
        self.fixes = []
        self.save()

    def finish(self) -> kit.Package:
        self.check_stop()
        self.step("checking the PDFs")
        from pypdf import PdfReader
        self.add_class()
        for doc in KINDS:
            tex = self.tex(doc)
            pdf, why = None, ""
            try:
                pdf = kit.compile_tex(tex, self.kit / "resume_builder" / "templates") if tex.exists() else None
            except Refused as e:
                why = f" ({e})"
            if not pdf:
                problem = f"no PDF for the {doc.replace('_', ' ')}{why}"
            elif (pages := len(PdfReader(str(pdf)).pages)) > self.candidate.pages(doc):
                problem = f"the {doc.replace('_', ' ')} is {pages} pages, over your limit of {self.candidate.pages(doc)}"
            else:
                continue
            # let the next run repair and re-score it instead of failing here again
            self.state = {"jd": self.jd.name, "name": self.name, "built": False,
                          "cost_usd": self.state.get("cost_usd", 0.0),
                          "regenerating": self.state.get("regenerating", "")}
            raise claude.ClaudeError(f"Package check failed: {problem}")
        scores = [self.state[k]["score"] for k in ("pass1", "pass2") if self.state.get(k)]
        score_sets = [self.state[k].get("scoring", default_snapshots(1)[0])
                      for k in ("pass1", "pass2") if self.state.get(k)]
        check = verdict(self.state, bool(self.job.extra.get("standing_issue")), self.policy)
        pkg = kit.Package(folder=self.folder, session_file=self.session, name=self.name,
                          scores=scores, score_weight_sets=score_sets, score=scores[-1] if scores else None,
                          critique_file=self.critique if self.critique.exists() else None,
                          cost_usd=round(self.state.get("cost_usd", 0.0), 4),
                          check=check,
                          answers_used=list(self.state.get("answers_used") or []))
        kit.finalize_pdfs(pkg)
        self.step("package ready")
        return pkg
