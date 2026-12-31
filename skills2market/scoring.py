"""The critique framework's scoring dimensions and reusable weight sets."""
from __future__ import annotations

from copy import deepcopy

CRITERIA = (
    ("ats_keyword_match", "ATS Keyword Match", 15),
    ("summary", "Summary", 10),
    ("skills_section", "Skills Section", 10),
    ("bullet_quality", "Bullet Quality", 25),
    ("publication_selection", "Publication Selection", 10),
    ("narrative_coherence", "Narrative Coherence", 15),
    ("page_fill_visual", "Page Fill & Visual", 5),
    ("credibility_signals", "Credibility Signals", 10),
)
RECOMMENDED_NAME = "Recommended default"
CUSTOM_NAME = "Custom weights"
RECOMMENDED_WEIGHTS = {key: weight for key, _label, weight in CRITERIA}


def weights_from(settings) -> dict[str, int]:
    raw = settings.get("scoring_weights", {}) or {}
    result = {}
    for key, _label, default in CRITERIA:
        try:
            result[key] = max(0, min(100, int(raw.get(key, default))))
        except (TypeError, ValueError):
            result[key] = default
    return result


def snapshot(weights: dict[str, int]) -> dict:
    clean = {key: int(weights[key]) for key, _label, _default in CRITERIA}
    return {"name": RECOMMENDED_NAME if clean == RECOMMENDED_WEIGHTS else CUSTOM_NAME,
            "weights": clean}


def prompt_block(weights: dict[str, int]) -> str:
    rows = "\n".join(f"| {label} | {weights[key]}% |" for key, label, _default in CRITERIA)
    total = sum(weights.values())
    return ("\n\nSCORING WEIGHT SET (authoritative for this score):\n"
            f"Name: {snapshot(weights)['name']}\n"
            f"Weights total: {total}% (normalize by this total when computing the overall score; "
            "if all weights are zero, use equal weights).\n"
            "Use these exact eight criteria and weights in Part 2 and the critique score table; "
            "do not substitute the reference framework's hard-coded weights.\n"
            "| Dimension | Weight |\n|---|---:|\n" + rows + "\n")


def default_snapshots(count: int) -> list[dict]:
    return [deepcopy(snapshot(RECOMMENDED_WEIGHTS)) for _ in range(max(0, count))]
