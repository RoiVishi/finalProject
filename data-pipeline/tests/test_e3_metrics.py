"""e3_metrics: the order the platform shows, ties, the bootstrap, the paired gate, the C-index."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from e3_metrics import (auc, bands, boot_median, c_index, cut_sizes, family_once, gate, paired,  # noqa: E402
                        platform_order, public, stronger_rule, ties_at_cut, top_rate)


# ---------------------------------------------------------------- order, bands, ties
def test_platform_order_breaks_ties_by_earlier_position_then_task_id():
    score = [2, 5, 2, 2, 5]
    pos = [0.9, 0.5, 0.1, 0.1, 0.2]
    tid = [10, 11, 13, 12, 14]
    # the two 5s: the earlier one (0.2) first; the three 2s: 0.1 before 0.9, and the two at 0.1 by task id
    assert platform_order(score, pos, tid).tolist() == [4, 1, 3, 2, 0]


def test_cut_sizes_and_bands():
    assert cut_sizes(100) == (10, 20) and cut_sizes(5) == (1, 1) and cut_sizes(38) == (4, 8)
    n = 50
    b = bands(np.arange(n), np.zeros(n), np.arange(n))
    assert (b == "high").sum() == 5 and (b == "medium").sum() == 5 and (b == "low").sum() == 40
    assert set(b[-5:]) == {"high"} and set(b[-10:-5]) == {"medium"}       # the highest scores are 'high'


def test_a_tie_on_the_cut_off_is_decided_by_position_so_the_rule_is_two_step():
    # ten activities share the top score; the cut-off takes 2 of them: the two earliest in the plan
    score = np.r_[np.ones(10), np.zeros(10)]
    pos = np.r_[np.linspace(0.9, 0.0, 10), np.full(10, 0.5)]
    b = bands(score, pos, np.arange(20))
    assert sorted(np.where(b == "high")[0].tolist()) == [8, 9]
    assert ties_at_cut(score, 2) == (10, 2)                               # 10 tied on the cut-off, 2 of them above it


def test_ties_at_cut_is_zero_when_the_cut_off_splits_no_tie():
    assert ties_at_cut([5, 4, 3, 2, 1], 2) == (0, 0)
    assert ties_at_cut([5, 4, 4, 2, 1], 2) == (2, 1)
    assert ties_at_cut([5, 4, 4, 2, 1], 3) == (0, 0)                      # both 4s are above the cut-off
    assert ties_at_cut([1, 1, 1], 3) == (0, 0) and ties_at_cut([1, 1, 1], 0) == (0, 0)


def test_top_rate_uses_the_order_given():
    y = np.array([1, 0, 1, 0])
    assert top_rate(y, np.array([2, 0, 1, 3]), 2) == 1.0 and top_rate(y, np.array([1, 3, 0, 2]), 2) == 0.0


# ---------------------------------------------------------------- AUC and C-index, by counting pairs
def _auc_by_pairs(y, s):
    pos, neg = [a for a, b in zip(s, y) if b == 1], [a for a, b in zip(s, y) if b == 0]
    return sum(1.0 if p > q else 0.5 if p == q else 0.0 for p in pos for q in neg) / (len(pos) * len(neg))


def test_auc_counts_a_tie_as_half():
    y, s = [1, 1, 0, 0, 0], [3, 1, 1, 1, 0]
    # pairs (positive, negative): 3 beats all three; 1 ties with two and beats one -> (3 + 1 + 0.5 + 0.5) / 6
    assert auc(y, s) == _auc_by_pairs(y, s) == 5 / 6
    rng = np.random.default_rng(3)
    y, s = rng.integers(0, 2, 60), rng.integers(0, 4, 60)                 # a score with few values, like n_succ
    assert abs(auc(y, s) - _auc_by_pairs(y, s)) < 1e-12
    assert auc([0, 1, 0, 1], [7, 7, 7, 7]) == 0.5                         # a constant score: 0.5 by construction


def test_c_index_counts_only_pairs_with_different_ratios():
    ratio, score = [1.0, 1.0, 2.0, 3.0], [0.1, 0.9, 0.5, 0.5]
    # different-ratio pairs: (2.0 vs each 1.0), (3.0 vs each 1.0), (3.0 vs 2.0) = 5 pairs
    # 2.0 (0.5) vs 1.0 (0.1) right, vs 1.0 (0.9) wrong; same for 3.0; 3.0 vs 2.0 tied in score -> 2 + 0.5
    assert c_index(ratio, score) == 2.5 / 5
    assert c_index([1, 2, 3], [1, 2, 3]) == 1.0 and c_index([1, 2, 3], [3, 2, 1]) == 0.0


# ---------------------------------------------------------------- summaries over projects
def test_boot_median_is_fixed_by_the_seed_and_contains_the_median():
    x = [0.52, 0.55, 0.49, 0.61, 0.58, 0.50, 0.47, 0.66]
    a, b = boot_median(x), boot_median(x)
    assert a == b and a["n"] == 8 and a["median"] == round(float(np.median(x)), 4)
    assert a["ci95"][0] <= a["median"] <= a["ci95"][1]
    assert boot_median([])["median"] is None


def test_family_once_takes_the_median_of_a_family():
    v = pd.Series({"p1": 0.4, "p2": 0.6, "p3": 0.8, "q": 0.5})
    out = family_once(v, {"p1": "F", "p2": "F", "p3": "F", "q": "G"})
    assert out.to_dict() == {"F": 0.6, "G": 0.5}


def test_the_rule_is_the_higher_median_and_successors_on_a_tie():
    s = pd.Series([0.50, 0.60, 0.70])
    assert stronger_rule({"successors": s, "duration": s + 0.01}) == "duration"
    assert stronger_rule({"successors": s, "duration": s - 0.01}) == "successors"
    assert stronger_rule({"successors": s, "duration": s.copy()}) == "successors"


def _projects(values):
    return pd.Series(values, index=[f"p{i:02d}" for i in range(len(values))])


def test_the_paired_gate_passes_a_model_that_is_better_in_every_project():
    # the advisor's point (15.12.2026): projects differ a lot in how hard they are, so the model's interval is
    # wide and its lower bound falls below the rule's median, although the model is better everywhere
    rule = _projects([0.40, 0.45, 0.50, 0.52, 0.55, 0.58, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.52, 0.62])
    model = rule + 0.05
    g = gate(model, rule)
    assert g["passes"] and g["b_projects_model_better"] == 14 and g["n_projects"] == 14
    assert abs(g["b_median_diff"] - 0.05) < 1e-9 and g["b_ci95"][0] > 0
    assert g["a_model_ci95"][0] < float(rule.median())                     # the unpaired gate of 2.12 would have failed
    assert not gate(model - 0.20, rule - 0.20)["a_model_lower_bound_above_0.5"]   # condition (a) still stands alone


def test_the_gate_fails_without_a_consistent_advantage():
    rule = _projects([0.50, 0.52, 0.55, 0.58, 0.60, 0.62, 0.65, 0.57, 0.59, 0.61, 0.63, 0.56, 0.54, 0.66])
    assert not gate(rule.copy(), rule)["passes"]                           # equal: the difference is 0, not above 0
    noise = np.random.default_rng(1).normal(0, 0.03, len(rule))
    g = gate(rule + noise, rule)
    assert not g["passes"] and g["b_ci95"][0] <= 0 <= g["b_ci95"][1]
    better_but_guessing = _projects([0.44] * 14)                           # beats a rule at 0.40, but is below 0.5
    g = gate(better_but_guessing, better_but_guessing - 0.04)
    assert g["b_paired_lower_bound_above_0"] and not g["a_model_lower_bound_above_0.5"] and not g["passes"]


def test_paired_reports_the_median_difference_and_who_is_better():
    a, b = _projects([0.6, 0.5, 0.7, 0.4]), _projects([0.5, 0.5, 0.6, 0.6])
    p = paired(a, b)
    assert p["n"] == 4 and p["a_better"] == 2 and p["equal"] == 1 and abs(p["median_diff"] - 0.05) < 1e-9
    assert "_lower" in p and "_lower" not in public(p)                    # helper values never reach a file
