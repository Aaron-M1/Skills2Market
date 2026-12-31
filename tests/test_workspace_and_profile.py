"""The user's folder: shipped files put there and updated, settings laid over the defaults, profile.yaml."""
from skills2market import workspace
from skills2market.config import DATA_DIR, REPO_ROOT, Candidate, Settings


def ship(root, **files):
    for name, text in files.items():
        path = root / "kit" / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_an_update_replaces_what_the_user_left_alone(tmp_path):
    source, root = tmp_path / "program", tmp_path / "data"
    ship(source, rules="v1", template="v1")
    workspace.prepare(root, source)
    (root / "kit" / "template.md").write_text("mine", encoding="utf-8")
    (root / "kit" / "added.md").write_text("mine", encoding="utf-8")
    ship(source, rules="v2", template="v2", new="v2")
    workspace.prepare(root, source)
    read = lambda name: (root / "kit" / f"{name}.md").read_text(encoding="utf-8")
    assert [read(n) for n in ("rules", "template", "new", "added")] == ["v2", "mine", "v2", "mine"]


def test_the_shipped_files_land_where_the_agents_look(tmp_path):
    workspace.prepare(tmp_path)
    for name in ("kit/config.md", "kit/CLAUDE.md", "tools/apply_fixes.py", ".claude/agents/kit-builder.md"):
        assert (tmp_path / name).exists(), name
    assert not list(tmp_path.rglob("*.pyc"))


def test_the_users_data_is_not_in_the_program_folder():
    assert REPO_ROOT not in DATA_DIR.parents and DATA_DIR != REPO_ROOT


def test_settings_lie_over_the_shipped_defaults(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("# mine\nmin_fit: 75   # higher\nclaude: {critique_model: pinned}\n", encoding="utf-8")
    s = Settings.load(path)
    assert s.get("min_fit") == 75 and s.get("claude.critique_model") == "pinned"
    assert s.get("claude.light_model") == "haiku" and s.get("packages_per_day") == 10
    s.set_value("min_fit", 80)
    s.set_value("term", "Fall 2027")
    text = path.read_text(encoding="utf-8")
    assert "min_fit: 80   # higher" in text and "# mine" in text
    assert Settings.load(path).term == "Fall 2027"


def test_nothing_runs_by_itself_until_it_is_turned_on(tmp_path):
    assert Settings.load(tmp_path / "none.yaml").get("auto_create") is False


def test_profile(candidate, tmp_path):
    assert candidate.name == "Jordan Example" and candidate.pages("resume") == 1
    assert candidate.target_roles[0] == "Data Science Intern"
    empty = Candidate.load(tmp_path / "none.yaml")
    assert empty.name == "" and empty.target_roles == [] and empty.pages("cover_letter") == 1
    assert Candidate.load(REPO_ROOT / "profile.example.yaml").name == ""
