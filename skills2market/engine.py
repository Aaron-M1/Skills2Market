"""Runs the desktop app: finds listings and builds packages. The candidate applies by hand.

No Qt here. Public methods return at once; the work happens on these threads:
  scheduler  decides what to start next (once a second)
  builders   one thread per package, up to `packages_at_once`
Everything worth showing goes through `hub`, `jobs` and `questions` (skills2market.store).
"""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from skills2market import claude, platforms, workspace
from skills2market.config import Candidate, Settings, ensure_state_dir
from skills2market.models import Listing
from skills2market.policy import ai_policy
from skills2market.store import FINAL_STAGES, Hub, JobRecord, JobStore, QuestionStore, norm_question, read_json, regenerable
from skills2market.scoring import CRITERIA, RECOMMENDED_WEIGHTS
from skills2market.tracker import Tracker, kit_past_sessions, looks_like_past_application

log = logging.getLogger(__name__)

AUTO_DISCOVER_RETRY = timedelta(minutes=30)
LIMIT_RETRY_MIN = 20
FAILS_BEFORE_REST = 3    # builds failing in a row: the network or Claude is down, not one job
REST = timedelta(minutes=30)
SETTING_KEYS = {"term", "packages_at_once", "packages_per_day", "min_fit", "scoring_weights"}


class Engine:
    def __init__(self, settings: Settings | None = None, hub: Hub | None = None,
                 jobs: JobStore | None = None, questions: QuestionStore | None = None):
        self.settings = settings or Settings.load()
        self.hub = hub or Hub()
        self.jobs = jobs or JobStore()
        self.questions = questions or QuestionStore()
        self._lock = threading.RLock()          # guards the fields below
        self._tracker_lock = threading.Lock()
        self._builds: dict[str, threading.Event] = {}
        self._threads: list[threading.Thread] = []
        self._retried: set[str] = set()
        self._picked_by_auto: set[str] = set()  # chosen by Auto create, not by the candidate
        self._discovering = False
        self._discover_failed: datetime | None = None
        self._discover_error = ""
        self._fails_in_a_row = 0
        self._rest_until: datetime | None = None
        self._limit_until: datetime | None = None
        self._paused = False
        self._quit = threading.Event()
        self._lockfile = None
        self._awake = False

    # ---------- switches and settings ----------

    @property
    def auto_create(self) -> bool:
        return bool(self.settings.get("auto_create", False))

    @auto_create.setter
    def auto_create(self, on: bool) -> None:
        self._set("auto_create", bool(on))
        self._log(f"Auto create is {'on' if on else 'off'}.")

    def set_setting(self, key: str, value) -> None:
        if key not in SETTING_KEYS:
            raise ValueError(f"Unknown setting: {key}")
        if key == "scoring_weights":
            if not isinstance(value, dict) or set(value) != {row[0] for row in CRITERIA}:
                raise ValueError("Scoring weights must include all scoring criteria.")
            value = {name: max(0, min(100, int(weight))) for name, weight in value.items()}
        self._set(key, value)

    def use_recommended_scoring_weights(self) -> None:
        self._set("scoring_weights", dict(RECOMMENDED_WEIGHTS))

    def _set(self, key: str, value) -> None:
        with self._lock:
            self.settings.set_value(key, value)
        self.hub.emit("settings", data_key=key)

    def status(self) -> dict:
        with self._lock:
            until = self._limit_until
            return {"discovering": self._discovering, "building": list(self._builds),
                    "built_today": self._built_today(), "cap": self._per_day(), "paused": self._paused,
                    "limit_until": until.strftime("%I:%M %p").lstrip("0") if until else "",
                    "token_usage": self.hub.token_usage, "idle_note": self._idle_note()}

    def _idle_note(self) -> str:
        """Why nothing is being made, other than a usage limit or a pause, and when it is tried again."""
        def clock(t: datetime) -> str:
            return t.strftime("%I:%M %p").lstrip("0")
        if rest := self._rest_until:
            return f"{FAILS_BEFORE_REST} packages in a row failed, so new ones wait until {clock(rest)}."
        if self._discovering:
            return ""
        if failed := self._discover_failed:
            again = f" Auto create tries again at {clock(failed + AUTO_DISCOVER_RETRY)}." if self.auto_create else ""
            return f"Finding listings failed at {clock(failed)}: {self._discover_error}.{again}"
        if not self.auto_create or self.jobs.in_stage("queued", "building"):
            return ""
        if self._built_today() >= self._per_day():
            return f"Auto create has made today's {self._per_day()} packages. It carries on tomorrow"
        last = self._last_discover()
        if last and not self.jobs.in_stage("found"):
            return ("Auto create has no new matches to work on. "
                    f"It searches again at {clock(max(last + AUTO_DISCOVER_RETRY, datetime.now()))}")
        return ""

    # ---------- lifecycle ----------

    def start(self) -> None:
        self._single_instance()
        workspace.prepare()
        self._recover()
        self._add_found([Listing.from_dict(d) for d in read_json(ensure_state_dir() / "shortlist.json", [])])
        for target in (self._scheduler, self._find_platforms):
            t = threading.Thread(target=target, name=target.__name__, daemon=True)
            t.start()
            self._threads.append(t)

    def shutdown(self, timeout: float = 25) -> None:
        self._quit.set()
        with self._lock:
            for stop in self._builds.values():
                stop.set()
        deadline = time.time() + timeout
        for t in self._threads:
            t.join(max(0.1, deadline - time.time()))
        self._keep_awake(False)
        if self._lockfile:
            self._lockfile.close()
            self._lockfile = None

    def _single_instance(self) -> None:
        """Two copies would overwrite each other's files."""
        path = ensure_state_dir() / "app" / "app.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "a+")
        try:
            if sys.platform.startswith("win"):
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            raise RuntimeError("The app is already running in another window.")
        self._lockfile = f

    def _recover(self) -> None:
        """Put jobs back in line that were in progress when the app last closed."""
        for r in self.jobs.all():
            if r.stage == "building":
                self.jobs.update(r.key, stage="queued", note="Continues where it stopped.")

    def _add_found(self, listings: list[Listing]) -> int:
        # Name matching is loose ("Acme Robotics" ~ "Acme Dental"), so it is only for sessions
        # without a record here; the others are compared by posting.
        known = {Path(r.session_file).stem.removeprefix("session_") for r in self.jobs.all() if r.session_file}
        past = [n for n in kit_past_sessions(self.settings.kit_path) if n not in known]
        with self._tracker_lock:
            handled = {k for k, r in Tracker().rows.items() if r.get("status") not in ("failed", "")}
        new = []
        seen = {fp: r for r in self.jobs.all() if (fp := _fingerprint(r.listing.get("description")))}
        for job in sorted(listings, key=lambda j: j.ats == "other"):      # a direct link beats a short one
            if self.jobs.get(job.key) or job.key in handled:
                continue
            rec = JobRecord(key=job.key, listing=job.to_dict(), check=_policy_check(job.description))
            fp = _fingerprint(job.description)
            twin = seen.setdefault(fp, rec) if fp else rec
            if twin is not rec:                  # lists carry one posting under two company names
                rec.stage, rec.note = "skipped", (f"Same posting as {twin.listing['company']} | "
                                                  f"{twin.listing['title']}.")
            elif (dup := looks_like_past_application(job, past)):
                rec.stage, rec.note = "skipped", f"Looks like an earlier package ({dup})."
            new.append(rec)
        self.jobs.put_many(new)
        return sum(r.stage == "found" for r in new)

    # ---------- things the candidate asks for ----------

    def discover(self) -> None:
        with self._lock:
            if self._discovering:
                return
            self._discovering = True
        threading.Thread(target=self._discover, name="discover", daemon=True).start()

    def _discover(self) -> None:
        from skills2market.pipeline import discover
        try:
            with self._tracker_lock:
                tracker = Tracker()
            short = discover(self.settings, tracker, lambda m: self._log(str(m).strip()))
            self._log(f"{self._add_found(short)} new matches.")
            (ensure_state_dir() / "app" / "last_discover.txt").write_text(datetime.now().isoformat(), encoding="utf-8")
            self._discover_failed = None
        except Exception as e:
            log.exception("discover failed")
            self._discover_error = str(e)[:200].rstrip(".")
            self._discover_failed = datetime.now()
            self._log(f"Finding listings failed: {e}")
        finally:
            with self._lock:
                self._discovering = False
            self.hub.emit("status")
        if not self._discover_failed:
            self._find_platforms()

    def _find_platforms(self) -> None:
        """Follow the lists' short links, so each job can show the platform its application is on."""
        links = {r.key: link for r in self.jobs.all() if (link := platforms.short_link(r.listing))}
        if not links:
            return
        from skills2market.sources import http
        session, found = http(), {}
        for i, (key, link) in enumerate(links.items(), 1):
            if self._quit.is_set():
                break
            if url := platforms.follow(session, link):
                found[key] = url
            if found and (len(found) >= 10 or i == len(links)):
                self.jobs.set_final_urls(found)
                self.hub.emit("status")
                found = {}
        if found:
            self.jobs.set_final_urls(found)

    def create(self, keys: list[str]) -> None:
        for k in keys:
            if (r := self.jobs.get(k)) and r.stage in ("found", "failed", "skipped"):
                self._stage(k, "queued", "Waiting to be built.")

    def regenerate(self, key: str) -> None:
        """Make the documents again, now that the questions about them are answered."""
        r = self.jobs.get(key)
        with self._lock:
            if not r or key in self._builds or key not in regenerable([r], self.questions.all(job_key=key)):
                raise ValueError("this job has unanswered document questions, no new answers, or is being worked on.")
        if not r.session_file or not Path(r.session_file).exists():
            raise ValueError("the package folder is missing.")
        self._retried.discard(key)
        self._picked_by_auto.discard(key)
        stage = r.stage
        self.jobs.update(key, regenerating=datetime.now().isoformat())
        if not self.jobs.move(key, stage, "queued"):             # something else took it up at the same moment
            self.jobs.update(key, regenerating="")
            raise ValueError("this job is being worked on. Try again when it stops.")
        self._stage(key, "queued", "Waiting for its documents to be made again with your answers.")

    def _put_back(self, key: str) -> bool:
        """End a regeneration that won't finish: the earlier documents return. False if a file is locked."""
        r = self.jobs.get(key)
        if not r or not r.regenerating:
            return True
        from skills2market import builder
        try:
            builder.restore(Path(r.session_file).parent, r.regenerating)
        except OSError:
            log.exception("couldn't put the earlier documents back")
            return False
        self.jobs.update(key, regenerating="")
        return True

    def _keep_earlier(self, key: str, why: str) -> None:
        if self._put_back(key):
            self._stage(key, "ready", f"{why} Your earlier documents are kept.")
        else:
            self._stage(key, "failed", f"{why} The earlier documents couldn't be put back. Close any of this "
                                       "job's files you have open, then choose Try again.")

    def resume(self, key: str) -> None:
        """Continue after the candidate answered what `note` asked."""
        r = self.jobs.get(key)
        if r and r.stage == "needs_you":
            self._stage(key, "queued", "Waiting to be built.")

    def skip(self, key: str) -> None:
        self._leave(key, "skipped", "declined", "Skipped by you.")

    def mark_applied(self, key: str) -> None:
        self._leave(key, "handed_off", "handed_off", "You applied yourself.")

    def _leave(self, key: str, stage: str, status: str, note: str) -> None:
        r = self.jobs.get(key)
        if not r:
            return
        self.stop_job(key)
        self._stage(key, stage, note)
        with self._lock:
            building = key in self._builds       # then its thread puts them back once it has stopped
        if not building:
            self._put_back(key)
        self._track(r.job, status, notes=note)

    def requeue_found(self, key: str) -> None:
        r = self.jobs.get(key)
        if r and r.stage in ("skipped", "handed_off", "closed"):
            with self._lock:
                stopping = key in self._builds
            if stopping or not self._put_back(key):
                raise ValueError("its earlier documents aren't back yet. Close any of its files you have open, "
                                 "then try again.")
            self._stage(key, "ready" if r.resume_pdf else "found", "")
            self._track(r.job, "generated" if r.resume_pdf else "found", notes="")

    def retry(self, key: str) -> None:
        """Build the documents again after an error or a question."""
        r = self.jobs.get(key)
        if r and r.stage in ("failed", "needs_you"):
            self._retried.discard(key)
            self._stage(key, "queued", "Waiting to be built.")

    def describe(self, key: str, text: str) -> None:
        """The posting's text, pasted by the candidate because its site doesn't let the app read it."""
        from skills2market.sources.enrich import MAX_CHARS, is_full
        text = text.strip()
        if not is_full(text):
            raise ValueError("That is too short to be the whole posting. Copy everything from the job title to the end.")
        r = self.jobs.get(key)
        if not r or r.stage != "needs_you" or r.waiting_for != "description":
            raise ValueError("This job isn't waiting for its description any more.")
        listing = {**r.listing, "description": text[:MAX_CHARS]}
        self._stage(key, "queued", "Waiting to be built.", listing=listing, check=_policy_check(text), waiting_for="build")

    def stop_job(self, key: str) -> None:
        with self._lock:
            if key in self._builds:
                self._builds[key].set()
                return
        r = self.jobs.get(key)
        if r and r.stage == "queued" and r.regenerating:
            self._keep_earlier(key, "Stopped.")
        elif r and r.stage == "queued":
            self._stage(key, "found", "")

    def answer(self, qid: str, text: str) -> None:
        q = self.questions.answer(qid, text, self.settings.kit_path)
        self.hub.emit("question", q.job_key, id=qid)
        self._continue_answered()

    def dismiss(self, qid: str) -> None:
        self.questions.dismiss(qid)
        self.hub.emit("question", self.questions.get(qid).job_key, id=qid)

    def _continue_answered(self) -> None:
        for r in self.jobs.in_stage("needs_you"):
            if r.waiting_for == "build" and not self.questions.all("open", r.key):
                self.resume(r.key)

    def pause(self) -> None:
        self._paused = True
        self.hub.emit("status")

    def unpause(self) -> None:
        self._paused = False
        self._limit_until = self._rest_until = None
        self.hub.emit("status")

    def recheck(self) -> None:
        threading.Thread(target=self._recheck, name="recheck", daemon=True).start()

    def _recheck(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        recs = self.jobs.in_stage("ready", "needs_you")
        self._log(f"Checking whether {len(recs)} postings are still open.")
        with ThreadPoolExecutor(8) as ex:
            states = list(ex.map(self._posting_status, recs))
        closed = 0
        for r, state in zip(recs, states):
            if state == "closed" and self.jobs.get(r.key).stage == r.stage:
                self._closed(r)
                closed += 1
        self._log(f"{closed} closed, {states.count('unknown')} could not be checked.")

    # ---------- scheduler ----------

    def _scheduler(self) -> None:
        while not self._quit.wait(1.0):
            try:
                self._tick()
            except Exception:
                log.exception("scheduler")

    def _tick(self) -> None:
        with self._lock:
            if self._limit_until and datetime.now() >= self._limit_until:
                self._limit_until = None
            if self._rest_until and datetime.now() >= self._rest_until:
                self._rest_until = None
            busy = bool(self._builds or self._discovering)
            idle = self._paused or self._limit_until is not None
        self._keep_awake(busy)
        if idle:
            return
        if self.auto_create:
            self._auto_create()
        queued = sorted(self.jobs.in_stage("queued"), key=lambda r: -(r.listing.get("fit") or 0))
        for r in queued if self._rest_until is None else ():
            with self._lock:
                if len(self._builds) >= int(self.settings.get("packages_at_once", 3)):
                    break
                self._builds[r.key] = stop = threading.Event()
            t = threading.Thread(target=self._build, args=(r.key, stop), name=f"build-{r.key}", daemon=True)
            self._threads = [x for x in self._threads if x.is_alive()] + [t]
            t.start()

    def _auto_create(self) -> None:
        found = self.jobs.in_stage("found")
        pending = self.jobs.in_stage("queued", "building")
        if not found and not pending and not self._discovering and self._discover_due():
            self.discover()
        if pending:
            return
        room = self._per_day() - self._built_today()
        if found and room > 0:
            found.sort(key=lambda r: -(r.listing.get("fit") or 0))
            keys = [r.key for r in found[:min(room, int(self.settings.get("packages_at_once", 3)))]]
            self._picked_by_auto.update(keys)
            self.create(keys)

    def _per_day(self) -> int:
        """The most packages Auto create makes in a day. Ones the candidate asks for aren't limited."""
        return int(self.settings.get("packages_per_day", 10))

    def _built_today(self) -> int:
        with self._tracker_lock:
            return Tracker().built_today()

    def _discover_due(self) -> bool:
        """Refresh exhausted auto-create queues periodically, even after a recent manual search."""
        failed = self._discover_failed
        if failed and datetime.now() - failed < AUTO_DISCOVER_RETRY:
            return False
        last = self._last_discover()
        return last is None or datetime.now() - last > AUTO_DISCOVER_RETRY

    @staticmethod
    def _last_discover() -> datetime | None:
        try:
            return datetime.fromisoformat((ensure_state_dir() / "app" / "last_discover.txt").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # ---------- building ----------

    def _build(self, key: str, stop: threading.Event) -> None:
        from skills2market import builder
        from skills2market.sources.enrich import DescriptionError
        rec = self._stage(key, "building", "Writing the resume and cover letter.")
        job = rec.job
        try:
            if self._posting_status(rec) == "closed":
                self._closed(rec)
                return
            rec = self._describe(rec)
            if key in self._picked_by_auto and (why := self._cannot_apply(rec)):
                self._stage(key, "skipped", why)
                return
            pkg = builder.build(self.settings, rec, self.hub, self.questions, stop)
            self._fails_in_a_row = 0
            if self.jobs.get(key).stage != "building":       # skipped, or applied by hand, meanwhile
                return
            self._track(job, "generated", score=f"{pkg.score:.1f}" if pkg.score is not None else "",
                        folder=str(pkg.session_file), built=date.today().isoformat(), notes="")
            self._stage(key, "ready", "Ready to apply.", session_file=str(pkg.session_file), check=pkg.check,
                        resume_pdf=str(pkg.resume_pdf or ""), cover_letter_pdf=str(pkg.cover_letter_pdf or ""),
                        scores=list(pkg.scores), score_weight_sets=list(pkg.score_weight_sets), cost_usd=pkg.cost_usd,
                        answers_used=list(pkg.answers_used), regenerating="")
        except builder.Stopped:
            if self.jobs.get(key).stage != "building":
                pass
            elif rec.regenerating and not self._quit.is_set():
                self._keep_earlier(key, "Stopped.")
            else:
                self._stage(key, "queued" if self._quit.is_set() else "found", "Stopped. Finished steps are kept.")
        except builder.NeedsCandidate as e:
            asked = self.questions.all("open", key)
            self._stage(key, "needs_you", "Needs your answers before the documents can be written." if asked else str(e),
                        waiting_for="build")
        except claude.UsageLimitError as e:
            self._hit_limit(e)
            self._stage(key, "queued", "Continues when your Claude usage resets.")
        except DescriptionError as e:
            log.warning("%s", e)
            if self.jobs.get(key).stage != "building":
                return
            self.hub.emit("log", key, text=f"Error: {str(e)[:600]}")
            why = ("The company's site doesn't let apps read its postings" if e.blocked
                   else "The job description couldn't be read from the posting")
            self._stage(key, "needs_you", f"{why}. Open the listing, copy the whole posting, then choose Paste description.",
                        waiting_for="description")
        except Exception as e:
            log.exception("build failed")
            if self.jobs.get(key).stage != "building":
                return
            with self._lock:
                self._fails_in_a_row += 1
                if self._fails_in_a_row >= FAILS_BEFORE_REST:
                    self._fails_in_a_row, self._rest_until = 0, datetime.now() + REST
            again = key not in self._retried
            self._retried.add(key)
            if rec.regenerating and not again:
                self._keep_earlier(key, f"Making the documents again failed: {str(e)[:400].rstrip('.')}.")
            else:
                if not again:
                    self._track(job, "failed", built=date.today().isoformat(), notes=str(e)[:300])
                self._stage(key, "queued" if again else "failed",
                            "Trying once more after an error." if again else f"Building failed: {str(e)[:400]}")
            self.hub.emit("log", key, text=f"Error: {str(e)[:600]}")
        finally:
            if self.jobs.get(key).stage in FINAL_STAGES:         # closed, skipped or applied to meanwhile
                self._put_back(key)
            with self._lock:
                self._builds.pop(key, None)
            self.hub.emit("status")

    def _describe(self, rec: JobRecord) -> JobRecord:
        """Keep the full posting text with the job, and note what it says about using AI."""
        from skills2market import sources
        from skills2market.sources.enrich import ensure_description
        job = ensure_description(sources.http(), rec.job)
        if rec.regenerating:                     # its check still describes the earlier documents
            return self.jobs.update(rec.key, listing=job.to_dict())
        return self.jobs.update(rec.key, listing=job.to_dict(), check=_policy_check(job.description))

    def _cannot_apply(self, rec: JobRecord) -> str:
        """The posting's own rule that the candidate doesn't meet, so Auto create spends nothing on it."""
        from skills2market import eligibility
        self.hub.emit("step", rec.key, text="checking the posting's requirements")
        try:
            unmet = eligibility.unmet(self.settings, Candidate.load(), rec.job.description)
        except claude.UsageLimitError:
            raise
        except Exception as e:                   # the builder and the critic check this again
            log.warning("eligibility check failed: %s", e)
            return ""
        if (rec.listing.get("fit") or 0) >= float(self.settings.get("strong_fit", 85)):
            unmet = [u for u in unmet if u["kind"] != "class_standing"]     # a strong fit applies anyway
        return f"The posting says: \"{unmet[0]['quote']}\" ({unmet[0]['reason'].rstrip('.')})." if unmet else ""

    def _hit_limit(self, e: Exception) -> None:
        reset = claude.limit_reset_epoch(str(e))
        until = datetime.fromtimestamp(reset + 60) if reset else datetime.now() + timedelta(minutes=LIMIT_RETRY_MIN)
        with self._lock:
            self._limit_until = max(until, datetime.now() + timedelta(minutes=1))
        self._log(f"Claude usage limit reached. Trying again at {self._limit_until:%I:%M %p}.")

    # ---------- small helpers ----------

    def _posting_status(self, rec: JobRecord) -> str:
        from skills2market import sources
        from skills2market.sources.enrich import posting_status
        try:
            return posting_status(sources.http(), rec.job)
        except Exception:
            return "unknown"

    def _closed(self, rec: JobRecord) -> None:
        self._stage(rec.key, "closed", "The posting has closed.")
        self._track(rec.job, "closed", notes="posting closed before applying")

    def _stage(self, key: str, stage: str, note: str = "", **changes) -> JobRecord:
        rec = self.jobs.update(key, stage=stage, note=note, **changes)
        self.hub.emit("stage", key, stage=stage, note=note)
        return rec

    def _track(self, job: Listing, status: str, **kw) -> None:
        with self._tracker_lock:
            Tracker().update(job, status, **kw)

    def _log(self, text: str) -> None:
        if text:
            self.hub.emit("log", text=text)

    def _keep_awake(self, on: bool) -> None:
        """Stop Windows from going to sleep while something is running (the screen may still turn off)."""
        if on == self._awake or not sys.platform.startswith("win"):
            return
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))
        self._awake = on


POLICY = "The posting limits applicants' use of AI:"


def _policy_check(description: str | None) -> str:
    policy = ai_policy(description)
    return f'{POLICY} "{policy}"' if policy else ""


def _fingerprint(description: str | None) -> str:
    text = norm_question(description or "")
    return text if len(text) > 500 else ""
