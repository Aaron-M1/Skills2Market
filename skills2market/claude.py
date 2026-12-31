"""Run Claude Code headless (`claude -p`) on this PC.

The user's own installed Claude Code does the work, signed in to their own plan. This app never
reads, stores or asks for that login. Instead of a plan, the user can save an API key: it is kept in
Windows Credential Manager and handed only to the Claude Code processes started here.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from skills2market import guard, latex

log = logging.getLogger(__name__)

# The desktop app has no console, so each command would flash one up.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# What a build may do. Reading inside the working folder needs no entry here, and outside it is refused. The one folder
# it may write in is added for each build (builder.writes). `python` and `pdflatex` are the stand-ins from guard.py, not the real programs.
KIT_TOOLS = ["WebSearch", "WebFetch", "TodoWrite",
             "Bash(pdflatex:*)", "Bash(python:*)", "Bash(python3:*)", "Bash(py:*)"]

# The version Skills2Market was last tested with. Claude Code updates itself, so users often have a newer one.
TESTED = "2.1.352"

# ---------- the optional API key ----------

KEY_SERVICE, KEY_USER = "Skills2Market", "Anthropic API key"


def _credentials():
    """Windows Credential Manager itself, so a key can never end up in some other keyring's file."""
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


def saved_key() -> str:
    if os.name != "nt":
        return ""
    try:
        return _credentials().get_password(KEY_SERVICE, KEY_USER) or ""
    except Exception as e:                    # never log the value; the type is enough
        log.warning("couldn't read Windows Credential Manager: %s", type(e).__name__)
        return ""


def save_key(key: str) -> None:
    key = key.strip()
    if not key.startswith("sk-ant-") or len(key) < 20 or re.search(r"\s", key):
        raise ValueError("That doesn't look like an Anthropic API key. They start with sk-ant-.")
    _credentials().set_password(KEY_SERVICE, KEY_USER, key)


def forget_key() -> None:
    if saved_key():
        _credentials().delete_password(KEY_SERVICE, KEY_USER)


# ---------- the environment Claude Code runs in ----------

def known_folders() -> list[str]:
    """Where the installers put the programs, including PATH changes made since this app was opened."""
    home, local = Path.home(), Path(os.environ.get("LOCALAPPDATA") or Path.home())
    programs = Path(os.environ.get("ProgramFiles") or "C:/Program Files")
    found = []
    if os.name == "nt":
        import winreg
        for root, name in ((winreg.HKEY_CURRENT_USER, "Environment"),
                           (winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, name) as key:
                    found += os.path.expandvars(winreg.QueryValueEx(key, "Path")[0]).split(";")
            except OSError:
                pass
    return found + [str(p) for p in (
        home / ".local/bin", local / "Programs/MiKTeX/miktex/bin/x64", programs / "MiKTeX/miktex/bin/x64",
        local / "Programs/Git/cmd", programs / "Git/cmd")]


def add_known_folders() -> None:
    """Add those folders to this app's own PATH, so a newly installed program is found without a restart."""
    have = os.environ.get("PATH", "").split(os.pathsep)
    seen = {os.path.normcase(os.path.normpath(p)) for p in have if p}
    for folder in known_folders():
        norm = os.path.normcase(os.path.normpath(folder)) if folder else ""
        if norm and norm not in seen and os.path.isdir(folder):
            seen.add(norm)
            have.append(folder)
    os.environ["PATH"] = os.pathsep.join(have)


def child_env(stand_ins: str = "") -> dict[str, str]:
    """The environment for a Claude Code process.

    `python` there is the one running this app, which has the packages the kit's tools need. An API key the user
    has in their own environment is left out: `claude -p` would use it without asking and bill it."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.update(latex.ENV)
    env["PATH"] = os.pathsep.join([stand_ins or str(Path(sys.executable).parent), env.get("PATH", "")])
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("CLAUDE_CODE_SIMPLE", None)       # the same as --bare, which ignores the plan's login and our agents
    if key := saved_key():
        env.pop("ANTHROPIC_AUTH_TOKEN", None)              # it would be used before the key
        env["ANTHROPIC_API_KEY"] = key
        env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] = "1"      # keeps the key from commands Claude runs
    return env


class ClaudeError(RuntimeError):
    pass


class UsageLimitError(ClaudeError):
    """Claude plan usage ran out and didn't come back within the wait window."""


LIMIT_RE = re.compile(r"usage limit|hit your .{0,30}limit|limit reached|limit will reset|resets? (at|in)|rate.?limit|"
                      r"out of (extra )?usage|credit balance is too low|quota", re.I)
BUSY_RE = re.compile(r"overloaded|529|503|ECONNRESET|socket hang up|network error", re.I)


def limit_reset_epoch(text: str) -> float | None:
    """Claude Code has reported limits as 'Claude AI usage limit reached|<epoch>'."""
    m = re.search(r"limit reached\|(\d{10})", text or "")
    return float(m.group(1)) if m else None


@dataclass
class ClaudeResult:
    text: str
    cost_usd: float = 0.0
    session_id: str = ""
    raw: dict | None = None


def claude_bin(settings) -> str:
    cmd = settings.get("claude.command", "claude") or "claude"
    found = shutil.which(cmd)
    if not found:
        add_known_folders()
        found = shutil.which(cmd)
    if not found:
        raise ClaudeError("Claude Code isn't installed. The Check setup page shows how to get it.")
    return found


def explain(message: str) -> str:
    """Add what to do to the sign-in errors Claude Code gives."""
    if re.search(r"not logged in|invalid api key|failed to authenticate|please run /login|oauth token (has )?expired", message, re.I):
        return f"{message}. Open the Check setup page to fix the sign-in."
    return message


# ---------- checks (the Check setup page and `doctor`) ----------

def ask_cli(settings, *args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    """Run a Claude Code command that doesn't use the model, such as --version."""
    return subprocess.run([*claude_argv(settings), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=child_env(),
                          creationflags=NO_WINDOW)


def version(settings) -> str:
    """'2.1.352', or '' when it doesn't say."""
    m = re.search(r"\d+\.\d+\.\d+", ask_cli(settings, "--version").stdout or "")
    return m.group(0) if m else ""


def version_key(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in text.split("."))


def sign_in(settings) -> dict:
    """How Claude Code is signed in. Only these fields are kept: the reply also holds the account's email."""
    try:
        data = json.loads(ask_cli(settings, "auth", "status").stdout)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict) or "loggedIn" not in data:
        return {}
    return {k: data.get(k) for k in ("loggedIn", "authMethod", "subscriptionType")}


def bare_by_default(settings) -> bool:
    """Does `claude -p` act as if --bare were given? Claude Code's docs say a later version will.

    Bare runs ignore the plan's login and the agents in .claude/agents, so packages can't be built. This starts one
    run in an empty folder with an empty, signed-out configuration, so it can't reach a model or use the plan, and
    looks at whether the start-up line lists the agent put there."""
    with tempfile.TemporaryDirectory(prefix="skills2market-check-", ignore_cleanup_errors=True) as tmp:
        work, config = Path(tmp) / "work", Path(tmp) / "config"
        (work / ".claude" / "agents").mkdir(parents=True)
        config.mkdir()
        (work / ".claude" / "agents" / "setup-check.md").write_text(
            "---\nname: setup-check\ndescription: Checks that agents load\n---\nReply with OK.\n", encoding="utf-8")
        env = {k: v for k, v in child_env().items() if not k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_"))
               and k != "CLAUDE_CODE_OAUTH_TOKEN"}
        proc = subprocess.run([*claude_argv(settings), "-p", "--output-format", "stream-json", "--verbose",
                               "--strict-mcp-config", "--tools", ""], cwd=work, input="Reply with OK.",
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                              env={**env, "CLAUDE_CONFIG_DIR": str(config)}, creationflags=NO_WINDOW)
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("subtype") == "init" and isinstance(ev.get("agents"), list):
            return "setup-check" not in ev["agents"]
    return False                              # it doesn't say: the test message will tell


def send_test(settings) -> None:
    """Send one very short message, to prove that the sign-in works. Raises ClaudeError when it doesn't."""
    with tempfile.TemporaryDirectory(prefix="skills2market-check-", ignore_cleanup_errors=True) as tmp:
        _run_once(settings, "Reply with the word OK.", Path(tmp), tools=[], timeout_min=2,
                  model=light_model(settings))


def open_sign_in(settings) -> None:
    """Claude Code's own sign-in, in its own window. This app sees nothing of it."""
    subprocess.Popen([*claude_argv(settings), "auth", "login"], env=child_env(),
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def run(settings, prompt: str, cwd: Path, **kw) -> ClaudeResult:
    """Run Claude; if the plan's usage limit is hit, wait for it to reset and retry."""
    retry_min = float(settings.get("usage_limit.retry_minutes", 15))
    max_wait = float(settings.get("usage_limit.max_wait_hours", 6)) * 3600
    waited = 0.0
    busy_tries = 0
    while True:
        try:
            return _run_once(settings, prompt, cwd, **kw)
        except ClaudeError as e:
            msg = str(e)
            if BUSY_RE.search(msg) and not LIMIT_RE.search(msg) and busy_tries < 3:
                busy_tries += 1
                time.sleep(60 * busy_tries)
                continue
            if not LIMIT_RE.search(msg):
                raise
            reset = limit_reset_epoch(msg)
            pause = max(60.0, reset - time.time() + 60) if reset else retry_min * 60
            if waited + pause > max_wait:
                raise UsageLimitError(msg) from e
            until = time.strftime("%I:%M %p", time.localtime(time.time() + pause))
            print(f"\n  Claude usage limit reached. Waiting until about {until}, then retrying "
                  f"(Ctrl+C to stop; rerunning later picks up from the last finished step).")
            time.sleep(pause)
            waited += pause


def _run_once(settings, prompt: str, cwd: Path, *, tools: list[str] | None = None,
              timeout_min: float | None = None, model: str = "") -> ClaudeResult:
    # The prompt goes in on stdin: Windows caps a command line at ~32k chars.
    args = claude_argv(settings) + ["-p", "--output-format", "json"]
    if tools:
        args += ["--allowedTools", ",".join(tools)]
    elif tools is not None:                # [] = no tools at all, for prompts that carry text from a website
        args += ["--strict-mcp-config", "--tools", ""]
    model = model or settings.get("claude.model", "")
    if model:
        args += ["--model", model]
    timeout = 60 * (timeout_min or float(settings.get("claude.timeout_minutes", 40)))
    log.debug("claude in %s: %s", cwd, prompt[:120])
    try:
        proc = subprocess.run(args, cwd=str(cwd), input=prompt, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, env=child_env(),
                              creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise ClaudeError(f"Claude Code timed out after {timeout/60:.0f} min") from e
    out = proc.stdout.strip()
    try:
        data = json.loads(out.splitlines()[-1] if out else "{}")
    except json.JSONDecodeError:
        data = {"result": out}
    if proc.returncode != 0 or data.get("is_error"):
        raise ClaudeError(f"Claude Code failed ({proc.returncode}): "
                          f"{explain(str(data.get('result') or proc.stderr.strip()[:800]))}")
    return ClaudeResult(text=data.get("result", ""), cost_usd=data.get("total_cost_usd", 0.0),
                        session_id=data.get("session_id", ""), raw=data)


ANSWERS_NOTE = "knowledge_base/notes/skills2market_answers.md"


def record_answers(kit: Path, qa: list[tuple[str, str]], context: str) -> None:
    """Keep answers in the kit so later runs (and the kit itself) reuse them."""
    from datetime import date
    path = kit / ANSWERS_NOTE
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", encoding="utf-8") as f:
        if new:
            f.write("# Answers the candidate gave in Skills2Market\n\n"
                    "The candidate wrote these, so they count as evidence. An empty answer "
                    "means the fact is unknown: leave it out.\n")
        f.write(f"\n## {date.today().isoformat()} | {context}\n")
        for q, a in qa:
            f.write(f"- **Q:** {q}\n  **A:** {a or '(unknown: leave it out)'}\n")


def critique_model(settings) -> str:
    """Model that scores packages. Empty = claude.model."""
    return str(settings.get("claude.critique_model", "") or "")


def light_model(settings) -> str:
    """Model for small lookups . Empty = default model."""
    return str(settings.get("claude.light_model", "") or "")


def ask_json(settings, prompt: str, cwd: Path, tools: list[str] | None = None, light: bool = False):
    """One-shot question whose answer must be JSON. Tolerates code fences."""
    res = run(settings, prompt + "\n\nReply with JSON only, no prose.", cwd,
              tools=tools, timeout_min=15, model=light_model(settings) if light else "")
    return extract_json(res.text)


def extract_json(text: str):
    m = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    body = m.group(1) if m else text
    start = min([i for i in (body.find("{"), body.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ClaudeError(f"No JSON in Claude reply: {text[:300]}")
    end = max(body.rfind("}"), body.rfind("]"))
    return json.loads(body[start:end + 1])


# ---------- streaming runs (desktop app) ----------

class Stopped(Exception):
    """The candidate stopped this job."""


CONTINUE_PROMPT = "The run was cut off by a usage limit or a server error. Continue the task you were given."


def claude_argv(settings) -> list[str]:
    return [claude_bin(settings)]


def kill_tree(proc: subprocess.Popen) -> None:
    """End Claude and everything it started (pdflatex, python, ...)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def run_stream(settings, prompt: str, cwd: Path, *, stop: threading.Event | None = None,
               on_event=None, on_limit=None, resume: str = "", **kw) -> ClaudeResult:
    """Like run(), but hands each stream-json line to on_event as it arrives. Setting `stop` kills
    the process tree and raises Stopped, also during a usage-limit wait. on_limit(until) is called
    before waiting and on_limit("") after. Extra arguments go to _stream_once."""
    stop = stop or threading.Event()
    retry_min = float(settings.get("usage_limit.retry_minutes", 15))
    max_wait = float(settings.get("usage_limit.max_wait_hours", 6)) * 3600
    waited, busy, seen = 0.0, 0, {"id": ""}

    def watch(ev: dict) -> None:
        seen["id"] = ev.get("session_id") or seen["id"]
        if on_event:
            on_event(ev)

    while True:
        if stop.is_set():
            raise Stopped()
        try:
            return _stream_once(settings, prompt, cwd, stop=stop, on_event=watch, resume=resume, **kw)
        except ClaudeError as e:
            msg = str(e)
            limited = bool(LIMIT_RE.search(msg))
            if not limited and BUSY_RE.search(msg) and busy < 3:
                busy += 1
                pause = 60.0 * busy
            elif limited:
                reset = limit_reset_epoch(msg)
                pause = max(60.0, reset - time.time() + 60) if reset else retry_min * 60
                if waited + pause > max_wait:
                    raise UsageLimitError(msg) from e
                waited += pause
                if on_limit:
                    on_limit(time.strftime("%I:%M %p", time.localtime(time.time() + pause)))
            else:
                raise
            if stop.wait(pause):
                raise Stopped()
            if limited and on_limit:
                on_limit("")
            if seen["id"]:                  # carry on in the same session instead of paying twice
                resume, prompt = seen["id"], CONTINUE_PROMPT


def _stream_once(settings, prompt: str, cwd: Path, *, stop: threading.Event, on_event,
                 agent: str = "", model: str = "", resume: str = "", tools: list[str] | None = None,
                 disallowed: list[str] | None = None, package: str = "", timeout_min: float | None = None) -> ClaudeResult:
    args = claude_argv(settings) + ["-p", "--output-format", "stream-json", "--verbose",
                                    "--strict-mcp-config", "--permission-mode", "default",
                                    "--setting-sources", "project"]     # not the user's own rules, which may allow more
    for flag, value in (("--agent", agent), ("--model", model), ("--resume", resume),
                        ("--allowedTools", ",".join(tools or [])),
                        ("--disallowedTools", ",".join(disallowed or []))):
        if value:
            args += [flag, value]
    timeout = 60 * (timeout_min or float(settings.get("claude.timeout_minutes", 40)))
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    lines: queue.Queue = queue.Queue()
    result: dict | None = None
    rejected = None                       # when a rate_limit_event says the plan is out
    with (tempfile.TemporaryFile() as err,
          tempfile.TemporaryDirectory(prefix="skills2market-run-", ignore_cleanup_errors=True) as stand_ins):
        guard.write_stand_ins(Path(stand_ins), cwd, package)
        proc = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, text=True, encoding="utf-8", errors="replace",
                                env=child_env(stand_ins), **extra)

        def pump() -> None:
            try:
                for line in proc.stdout:
                    lines.put(line)
            except (OSError, ValueError):
                pass
            lines.put(None)

        try:
            threading.Thread(target=pump, daemon=True).start()
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except OSError:
                pass                      # it exited at once; the exit code and stderr say why
            deadline, exited = time.monotonic() + timeout, None
            while True:
                if stop.is_set():
                    raise Stopped()
                if time.monotonic() > deadline:
                    raise ClaudeError(f"Claude Code timed out after {timeout / 60:.0f} min")
                try:
                    line = lines.get(timeout=0.2)
                except queue.Empty:
                    # a leftover grandchild can hold the pipe open after Claude itself has exited
                    if proc.poll() is not None:
                        exited = exited or time.monotonic()
                        if result or time.monotonic() - exited > 5:
                            break
                    continue
                if line is None:
                    break
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") == "result":
                    result = ev
                elif ev.get("type") == "rate_limit_event":
                    info = ev.get("rate_limit_info") or {}
                    if info.get("status") == "rejected":
                        rejected = info.get("resetsAt")
                on_event(ev)
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                pass
        finally:
            if proc.poll() is None:
                kill_tree(proc)
        err.seek(0)
        stderr = err.read().decode("utf-8", "replace").strip()[:800]
    data = result or {}
    if not result or data.get("is_error") or proc.returncode not in (0, None):
        msg = data.get("result") or "; ".join(map(str, data.get("errors") or [])) or stderr or "no result"
        if rejected or data.get("api_error_status") == 429:
            msg += f" (usage limit reached|{int(rejected)})" if rejected else " (rate limit)"
        raise ClaudeError(f"Claude Code failed ({proc.returncode}): {explain(msg)}")
    return ClaudeResult(text=data.get("result", ""), cost_usd=data.get("total_cost_usd", 0.0),
                        session_id=data.get("session_id", ""), raw=data)
