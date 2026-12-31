"""The pages people read first: their links lead somewhere, and match the ones in the app."""
import re
from pathlib import Path

import yaml

from skills2market.config import BUGS_URL, FEEDBACK_URL

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / n for n in ("README.md", "PRIVACY.md", "SECURITY.md", "CONTRIBUTING.md")]
GITHUB = sorted((ROOT / ".github").rglob("*.*"))


def anchors(text: str) -> set[str]:
    return {re.sub(r"[^a-z0-9 -]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", text, re.M)}


def test_links_between_pages_and_pictures_exist():
    for page in PAGES:
        for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
            if link.startswith("https://"):
                continue
            file, _, anchor = link.partition("#")
            target = page.parent / file if file else page
            assert target.exists(), f"{page.name}: {link}"
            if anchor:
                assert anchor in anchors(target.read_text(encoding="utf-8")), f"{page.name}: {link}"


def test_feedback_and_bug_addresses_match_the_app():
    for path in PAGES + GITHUB:
        text = path.read_text(encoding="utf-8")
        assert set(re.findall(r"https://docs\.google\.com/[^\s)]+", text)) <= {FEEDBACK_URL}, path.name
        for url in re.findall(r"https://github\.com/Aaron-M1/[^\s)]+", text):
            assert url.startswith(BUGS_URL.removesuffix("/issues") + "/"), f"{path.name}: {url}"
    readme = PAGES[0].read_text(encoding="utf-8")
    assert f"]({FEEDBACK_URL})" in readme and f"]({BUGS_URL})" in readme


def test_the_workflow_can_only_read_and_its_actions_are_pinned():
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert yaml.safe_load(text)["permissions"] == {"contents": "read"} and "secrets." not in text
    assert (used := re.findall(r"uses: (\S+)", text)) and all(re.search(r"@[0-9a-f]{40}$", u) for u in used)
    for form in (ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml"):
        assert yaml.safe_load(form.read_text(encoding="utf-8"))
