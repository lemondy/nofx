from __future__ import annotations

from pathlib import Path
from scripts.factor_mining import alpha_skills, ast_novelty, llm_memory


def test_ast_novelty_catches_smoothing_and_window_rewrites() -> None:
    a = ast_novelty.canonical_signature_set("Mean(($high/$low), 20)")
    b = ast_novelty.canonical_signature_set("EMA(($high/$low), 30)")
    c = ast_novelty.canonical_signature_set("CSRank(Skew($ret, 10))")
    assert ast_novelty.jaccard_similarity(a, b) == 1.0
    assert ast_novelty.jaccard_similarity(a, c) < 0.25


def test_ast_novelty_separates_median_from_mean_twins() -> None:
    f_mean = ast_novelty.canonical_signature_set("Mean(Sqrt(Mean(Power(Less($ret,0),2),30)),90)")
    f_med = ast_novelty.canonical_signature_set("Mean(Sqrt(Median(Power(Less($ret,0),2),20)),90)")
    assert ast_novelty.jaccard_similarity(f_mean, f_med) < ast_novelty.DEFAULT_MAX_SIM


def test_alpha_skills_distills_train_only_memory(tmp_path: Path) -> None:
    items = [
        {"expr": "Mean($ret, 20)", "horizon": 3, "train_t": 3.5, "train_ic": 0.04, "train_screen": "pass"},
        {"expr": "EMA($ret, 14)", "horizon": 3, "train_t": 3.1, "train_ic": 0.03, "train_screen": "pass"},
        {"expr": "Mean($ret, 10)", "horizon": 3, "train_t": 0.5, "train_ic": 0.01, "train_screen": "fail:train_t_below_threshold"},
        {"expr": "Kurt($ret, 30)", "horizon": 3, "train_t": -1.2, "train_ic": -0.02, "train_screen": "fail:train_ic_not_positive"},
        {"expr": "Kurt($ret, 20)", "horizon": 3, "train_t": -0.8, "train_ic": -0.01, "train_screen": "fail:train_ic_not_positive"},
        {"expr": "Kurt($ret, 14)", "horizon": 3, "train_t": -0.3, "train_ic": -0.01, "train_screen": "fail:train_t_below_threshold"},
    ]
    llm_memory.record_batch(tmp_path, "crypto", "run-1", 0, items)
    skills = alpha_skills.distill_train_skills(tmp_path, "crypto", current_run_id="run-2")
    assert skills["total_items"] == 6
    assert skills["pass_items"] == 2
    avoid = {x["op"] for x in skills["avoid_ops"]}
    assert "Kurt" in avoid
    block = alpha_skills.format_skill_prompt_block(skills)
    assert "TRAIN-ONLY ALPHA SKILLS" in block
    assert "Kurt" in block
