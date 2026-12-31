"""Command line: python -m skills2market <command>"""
from __future__ import annotations

import argparse
import logging
import sys

from skills2market import workspace
from skills2market.config import Candidate, Settings


def cmd_term(s: Settings, a) -> None:
    if a.value:
        s.set_value("term", a.value)
    print(f"Term: {s.term}")


def cmd_discover(s: Settings, a) -> None:
    from skills2market.pipeline import discover
    from skills2market.policy import ai_policy
    from skills2market.tracker import Tracker
    workspace.prepare()
    short = discover(s, Tracker(), max_score=a.score)
    print(f"\n{len(short)} good-fit listings for {s.term} (state/shortlist.csv):\n")
    print("   #  fit   age  company                title")
    for i, j in enumerate(short[: a.show], 1):
        age = f"{j.age_days:.0f}d" if j.age_days is not None else "?"
        flag = " *standing" if j.extra.get("standing_issue") else ""
        flag += " *AI policy" if ai_policy(j.description) else ""
        print(f"{i:>4} {j.fit:>4.0f}  {age:>4}  {j.company[:22]:<22} {j.title[:60]:<60} {j.ats}{flag}")
        if a.verbose:
            print(f"            {j.fit_reason}\n            {j.url}")


def cmd_recheck(s: Settings, a) -> None:
    from skills2market.pipeline import recheck
    from skills2market.tracker import Tracker
    out = recheck(Tracker())
    print(f"\n{sum(1 for _, st in out if st == 'closed')} closed, "
          f"{sum(1 for _, st in out if st == 'unknown')} to check by hand, of {len(out)} packages.")


def cmd_status(s: Settings, a) -> None:
    from skills2market.tracker import Tracker
    rows = sorted(Tracker().rows.values(), key=lambda r: r.get("updated", ""), reverse=True)
    for r in rows[: a.show]:
        print(f"{r['updated'][:16]}  {r['status']:<11} fit {r['fit'] or '-':>3}  score {r['score'] or '-':>5}  "
              f"{r['company'][:20]:<20} {r['title'][:55]}")


def cmd_profile(s: Settings, a) -> None:
    import json
    from skills2market import profile
    workspace.prepare()
    p = profile.load_or_build(s, force=a.rebuild)
    print(json.dumps({k: v for k, v in p.items() if not k.startswith("_")}, indent=2))


def cmd_sources(s: Settings, a) -> None:
    from skills2market import sources
    from skills2market.sources import ashby, github_lists, greenhouse, lever, workday
    fns = {"github_lists": github_lists.fetch, "greenhouse": greenhouse.fetch, "lever": lever.fetch,
           "ashby": ashby.fetch, "workday": workday.fetch}
    sess = sources.http()
    for kind, fn in fns.items():
        for entry in s.get(f"sources.{kind}", []) or []:
            name = entry if isinstance(entry, str) else entry.get("company")
            try:
                n = len(fn(sess, entry, s))
                print(f"OK    {kind:<12} {name}: {n} internship postings")
            except Exception as e:
                print(f"FAIL  {kind:<12} {name}: {str(e)[:120]}")


def cmd_app(s: Settings, a) -> None:
    from skills2market.gui import main as gui
    gui(["--demo"] if a.demo else [])


def cmd_doctor(s: Settings, a) -> None:
    """The Check setup page as text, for when the window doesn't open."""
    from importlib.util import find_spec

    from skills2market import checks
    from skills2market.checks import FIX, OK, WARN, Check

    workspace.prepare()
    found = [Check("Python", OK if sys.version_info >= (3, 11) else FIX,
                   f"Version {sys.version.split()[0]}. Skills2Market needs 3.11 or newer.")]
    missing = [m for m in ("requests", "yaml", "pypdf", "PySide6", "keyring") if not find_spec(m)]
    found.append(Check("Python packages", FIX if missing else OK,
                       f"Missing: {', '.join(missing)}. Run setup.ps1 again." if missing else "Installed."))
    if not s.kit_path.joinpath("CLAUDE.md").exists():
        found.append(Check("Document rules", FIX, "The kit is missing. Download Skills2Market again."))
    found += checks.run_all(s)
    if not Candidate.load().name:
        found.append(Check("Your profile", WARN, "Not filled in yet."))
    for c in found:
        print(f"{ {OK: 'OK  ', WARN: 'NOTE', FIX: 'FIX '}[c.state]}  {c.name}: {c.text}")
        for line in [c.command] + [url for _, url in c.links]:
            if line:
                print(f"        {line}")
    print("\nFix the items above, then run doctor again." if any(c.state == FIX for c in found) else "\nReady.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="skills2market", description="Finds internships and writes a resume and "
                                                                  "cover letter for each one")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("app", help="open the desktop app")
    sp.add_argument("--demo", action="store_true", help="made-up jobs; nothing is saved or sent")
    sp.set_defaults(fn=cmd_app)

    sp = sub.add_parser("term", help='show or set the term, e.g. "Fall 2027"')
    sp.add_argument("value", nargs="?")
    sp.set_defaults(fn=cmd_term)

    sp = sub.add_parser("discover", help="list good-fit listings")
    sp.add_argument("--show", type=int, default=40)
    sp.add_argument("--score", type=int, help="how many new postings to score this run (default 60)")
    sp.set_defaults(fn=cmd_discover)

    sp = sub.add_parser("recheck", help="check that postings with finished packages are still open")
    sp.set_defaults(fn=cmd_recheck)

    sp = sub.add_parser("status", help="recent packages")
    sp.add_argument("--show", type=int, default=30)
    sp.set_defaults(fn=cmd_status)

    sp = sub.add_parser("profile", help="show the profile that listings are matched against")
    sp.add_argument("--rebuild", action="store_true")
    sp.set_defaults(fn=cmd_profile)

    sp = sub.add_parser("sources", help="check every configured source")
    sp.add_argument("action", choices=["check"])
    sp.set_defaults(fn=cmd_sources)

    sp = sub.add_parser("doctor", help="check this PC is set up")
    sp.set_defaults(fn=cmd_doctor)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    try:
        a.fn(Settings.load(), a)
    except KeyboardInterrupt:
        print("\nStopped. Finished steps are saved; run the same command to continue.")
        return 130
    return 0
