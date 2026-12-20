"""e3_rule_description: the lift, the share decided by the tie-break, the position ranking; made-up plans only."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import e3_model as M  # noqa: E402
import e3_rule_description as D  # noqa: E402
from e3_synthetic import synthetic_folds, synthetic_plan  # noqa: E402


def _project(n_succ, grew, pos=None, running=None, duration=None):
    n = len(n_succ)
    return pd.DataFrame({"project": "syn::one", "source": "own", "family": "S00", "task_id": np.arange(n),
                         "n_succ": np.asarray(n_succ, dtype=float), "grew": np.asarray(grew, dtype=float),
                         "rel_position": np.linspace(0, 1, n) if pos is None else np.asarray(pos, dtype=float),
                         "planned_duration_days": np.ones(n) if duration is None else np.asarray(duration, dtype=float),
                         "running_overrun": np.zeros(n, bool) if running is None else np.asarray(running, bool)})


def test_lift_is_the_top_10_percent_rate_over_the_project_rate():
    # 20 activities, 4 of them grew (20%); the two with the most successors both grew -> top 10% rate 1.0, lift 5
    g = _project([9, 8] + [1] * 18, [1, 1, 1, 1] + [0] * 16)
    d = D.describe(g, D.SCORES["successors"](g))
    assert d["top10_size"] == 2 and d["top10_grew_rate"] == 1.0 and d["lift"] == pytest.approx(5.0)
    assert d["tied_on_cut"] == 0 and d["share_of_top10_decided_by_tie_break"] == 0.0


def test_share_decided_by_the_tie_break():
    # every activity has one successor: the rule says nothing, the whole top 10% is the two earliest activities
    g = _project([1] * 20, [0, 1] + [0] * 17 + [1])
    d = D.describe(g, D.SCORES["successors"](g))
    assert d["tied_on_cut"] == 20 and d["tied_above_cut"] == 2 and d["share_of_top10_decided_by_tie_break"] == 1.0
    assert d["top10_grew_rate"] == 0.5                                    # activities 0 and 1: the earliest two
    # one clear leader, then a tie for the second place: half of the top 10% is decided by position
    g = _project([5] + [1] * 19, [1] + [0] * 19)
    d = D.describe(g, D.SCORES["successors"](g))
    assert d["tied_above_cut"] == 1 and d["share_of_top10_decided_by_tie_break"] == 0.5


def test_position_alone_ranks_the_earliest_first():
    # the early activities grew: a ranking by position alone gets the whole lift, with no successors involved
    g = _project([1] * 20, [1, 1] + [0] * 18)
    assert D.describe(g, D.SCORES["position"](g))["lift"] == pytest.approx(10.0)
    late = _project([1] * 20, [0] * 18 + [1, 1])
    assert D.describe(late, D.SCORES["position"](late))["lift"] == 0.0
    assert D.describe(g, D.SCORES["successors"](g))["lift"] == pytest.approx(10.0)   # all of it from the tie-break


def test_plan_view_counts_who_is_in_the_high_band():
    # 30 plan activities, the 3 longest: one labelled (did not grow), one running overrun, one not started
    grew = [0.0, np.nan, np.nan] + [1.0] * 10 + [0.0] * 10 + [np.nan] * 7
    running = [False, True, False] + [False] * 27
    g = _project([1] * 30, grew, running=running, duration=[90, 80, 70] + [5] * 27)
    b = D.describe(g, D.SCORES["duration"](g))["plan"]
    assert b["high_band_size"] == 3 and b["labelled_in_band"] == 1 and b["running_overruns_in_band"] == 1
    assert b["other_unlabelled_in_band"] == 1 and b["grew_rate_in_band"] == 0.0 and b["ratio_to_project_rate"] == 0.0
    assert b["share_of_band_decided_by_tie_break"] == 0.0


def test_interval_flag():
    assert D.with_interval(pd.Series([0.2, 0.9, 1.1, 3.0, 0.5, 1.4]), against=1.0)["interval_includes_1"] is True
    assert D.with_interval(pd.Series([2.0, 2.1, 2.2, 2.3, 2.4, 2.5]), against=1.0)["interval_includes_1"] is False


@pytest.fixture(scope="module")
def e3_run():
    plan = synthetic_plan(n_families=8, seed=3)
    folds = synthetic_folds(plan, n_repeats=1)
    old, M.N_TREES = M.N_TREES, 5
    try:
        res = M.run_analysis(plan, "grew", folds, jobs=1, describe=False, with_c_index=False)
        _, table = M.report(res, folds["project_family"], 1, "grew", main=False)
    finally:
        M.N_TREES = old
    return plan, table.assign(analysis="main")


def test_the_two_rules_agree_with_the_e3_output_and_a_change_is_caught(e3_run):
    plan, e3 = e3_run
    table = D.project_table(plan)
    assert D.check_against_e3(table, e3)["values_compared"] == 2 * 7 * plan["project"].nunique()
    broken = e3.copy()
    row = broken.index[(broken["variant"] == "successors")][0]
    broken.loc[row, "top10_rate"] += 0.01
    with pytest.raises(AssertionError, match="e3_per_project.csv"):
        D.check_against_e3(table, broken)


def test_whole_description_on_made_up_plans(e3_run):
    plan, e3 = e3_run
    out = D.run(plan, e3)
    c = out["c_top10_lift_labelled_view"]
    assert set(c) == {"successors", "duration", "position", "model_from_e3_per_project_csv"}
    n = len(out["eligible_projects"])
    assert c["successors"]["all"]["n"] == n and "interval_includes_1" in c["successors"]["all"]
    assert c["successors"]["all"]["median"] > 1                           # the made-up plans carry a signal in n_succ
    t = out["ties_1_share_decided_by_tie_break"]["successors"]["plan_view_share_of_high_band"]
    assert 0 <= t["all"]["median"] <= 1 and t["projects_with_any"] <= n
    assert out["rule_shown"] == "successors" and len(out["per_project"]) == 3 * plan["project"].nunique()
    assert not any(k.startswith("_") for k in c["successors"]["all"])     # no unrounded helper value is written
    d = out["d_long_activities_in_bhd"]
    for r in d["per_project"]:
        assert r["labelled_among_them"] + r["running_overruns_among_them"] + r["other_unlabelled_among_them"] == r["longest_10pct_of_the_plan"]


def test_a_frozen_project_is_refused(e3_run):
    from frozen import frozen_projects
    plan, e3 = e3_run
    bad = plan.copy()
    bad.loc[bad.index[0], "project"] = sorted(frozen_projects())[0]
    with pytest.raises(AssertionError, match="frozen"):
        D.run(bad, e3)
