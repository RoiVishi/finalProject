"""e3_features: the percentile inside the project (version B of the E3 features)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from e3_features import (FEATURE_VERSIONS, RAW_FEATURES, VERSION_A, VERSION_B, add_relative_features,  # noqa: E402
                         log1p_nonneg, mid_rank_percentile)


def test_percentile_is_share_smaller_plus_half_share_equal():
    # 4 activities: 1 < 2 = 2 < 10.  For "2": one smaller, two equal (itself included) -> (1 + 0.5 * 2) / 4
    assert mid_rank_percentile([1, 2, 2, 10]).tolist() == [0.125, 0.5, 0.5, 0.875]
    assert mid_rank_percentile([7, 7, 7]).tolist() == [0.5, 0.5, 0.5]      # a value shared by all says nothing
    assert mid_rank_percentile([3]).tolist() == [0.5]


def test_percentile_stays_strictly_between_0_and_1_and_ignores_units():
    v = np.random.default_rng(0).gamma(2.0, 3.0, 200)
    p = mid_rank_percentile(v)
    assert p.min() > 0 and p.max() < 1
    assert np.allclose(p, mid_rank_percentile(v * 8))                      # days or hours: the same percentile
    assert np.allclose(p, mid_rank_percentile(np.log(v)))                  # any increasing change of scale


def test_missing_values_stay_missing_and_are_not_counted():
    p = mid_rank_percentile([1, np.nan, 2])
    assert p[0] == 0.25 and np.isnan(p[1]) and p[2] == 0.75


def test_computed_inside_each_project_over_the_rows_given():
    plan = pd.DataFrame({"project": ["a"] * 3 + ["b"] * 2, "rel_position": 0.5,
                         **{f: [1, 2, 3, 100, 200] for f in RAW_FEATURES if f != "rel_position"}})
    out = add_relative_features(plan)
    assert np.allclose(out["pct_n_succ"], [1 / 6, 0.5, 5 / 6, 0.25, 0.75])    # project b is ranked on its own
    assert list(plan.columns) == [c for c in out.columns if not c.startswith("pct_")]   # the input is not changed


def test_the_whole_plan_and_the_labelled_rows_give_different_features():
    # the reason for the condition in the plan: the labelled activities are the short ones
    dur = pd.Series(range(1, 11), dtype=float)
    whole = mid_rank_percentile(dur)[:3]                                   # the three shortest, in the whole plan
    alone = mid_rank_percentile(dur[:3])                                   # the same three, ranked among themselves
    assert whole.max() < 0.3 and alone.max() > 0.8


def test_the_two_versions():
    assert VERSION_A == RAW_FEATURES and len(VERSION_B) == 6 and VERSION_B[0] == "rel_position"
    assert all(f.startswith("pct_") for f in VERSION_B[1:]) and set(FEATURE_VERSIONS) == {"A", "B"}
    for removed in ("proj_n_tasks", "proj_span_days", "total_float_hr", "free_float_hr", "task_type"):
        assert not any(removed in f for f in VERSION_A + VERSION_B)       # items 1 and 5 of the advisor


def test_log_clips_at_zero():
    assert np.allclose(log1p_nonneg(np.array([-3.0, 0.0, np.e - 1])), [0.0, 0.0, 1.0])
