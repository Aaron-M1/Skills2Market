from skills2market.config import Settings
from skills2market.scoring import (CRITERIA, RECOMMENDED_NAME, RECOMMENDED_WEIGHTS,
                            prompt_block, snapshot, weights_from)
from skills2market.store import JobRecord, JobStore


def test_recommended_weights_match_framework_and_are_named():
    weights = weights_from(Settings({}))
    assert weights == RECOMMENDED_WEIGHTS
    assert sum(weights.values()) == 100
    assert snapshot(weights)["name"] == RECOMMENDED_NAME
    assert len(CRITERIA) == 8


def test_prompt_uses_custom_weights_and_normalizes_total():
    weights = dict(RECOMMENDED_WEIGHTS, bullet_quality=40)
    prompt = prompt_block(weights)
    assert "Custom weights" in prompt
    assert "Weights total: 115%" in prompt
    assert "| Bullet Quality | 40% |" in prompt


def test_scores_keep_their_weights_across_a_restart(tmp_path):
    path = tmp_path / "jobs.json"
    JobStore(path).put(JobRecord("a", {}, scores=[71.0], score_weight_sets=[snapshot(RECOMMENDED_WEIGHTS)]))
    record = JobStore(path).get("a")
    assert record.scores == [71.0] and record.score_weight_sets[0]["name"] == RECOMMENDED_NAME
