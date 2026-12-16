"""e3_dataset: eligibility, the three extra labels, the checks against the corpus, and the committed summary."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from e3_dataset import (MIN_PAIRS, add_labels, check_against_corpus, comparable_pairs, eligible_binary,  # noqa: E402
                        eligible_ratio, project_table)
from e3_features import RAW_FEATURES  # noqa: E402
from e3_synthetic import synthetic_plan  # noqa: E402
from train_compare import eligibility  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs"


def test_eligibility_is_the_rule_used_since_e1():
    for n, pos in [(30, 5), (30, 4), (29, 10), (200, 195), (200, 196), (50, 25)]:
        y = pd.Series([1.0] * pos + [0.0] * (n - pos))
        assert eligible_binary(y) == (eligibility(pd.DataFrame({"grew": y})) is None)
    assert not eligible_binary(pd.Series([np.nan] * 40 + [1.0, 0.0]))     # activities without a label do not count


def test_comparable_pairs_and_the_ratio_rule():
    assert comparable_pairs(pd.Series([1.0, 1.0, 2.0, np.nan])) == 2      # 3 pairs, one of them tied
    assert MIN_PAIRS == 125
    assert eligible_ratio(pd.Series(np.arange(30.0))) and not eligible_ratio(pd.Series([1.0] * 29 + [2.0]))


def _rows():
    return pd.DataFrame({
        "grew": [1.0, 1.0, 0.0, np.nan, np.nan, 1.0],
        "planned_wd": [10.0, 10.0, 10.0, 10.0, 10.0, 0.0],
        "actual_wd": [13.0, 11.0, 10.0, np.nan, np.nan, 3.0],
        "running_overrun": [False, False, False, True, False, False]})


def test_labels_for_s1_s2_and_the_ratio():
    p = add_labels(_rows())
    assert p["labelled"].tolist() == [True, True, True, False, False, True]
    assert p["tol"].tolist()[:3] == [1.0, 0.0, 0.0]                       # +30% and 3 days; +10% is inside the tolerance
    assert p["ratio"].tolist()[:3] == [1.3, 1.1, 1.0]
    assert p[["tol", "ratio"]].iloc[3:].isna().all().all()                # running, not started, or nothing planned
    assert p["grew_s2"].tolist()[:4] == [1.0, 1.0, 0.0, 1.0] and np.isnan(p["grew_s2"].iloc[4])
    assert p["grew"].isna().iloc[3]                                       # the main label is not touched


def test_an_activity_cannot_be_both_completed_and_running():
    rows = _rows()
    rows.loc[0, "running_overrun"] = True
    with pytest.raises(AssertionError):
        add_labels(rows)


def test_labelled_rows_must_be_the_corpus_rows():
    plan = synthetic_plan(n_families=4, seed=2)
    corpus = plan.loc[plan["labelled"], ["project", "source", "task_id", *RAW_FEATURES, "grew"]].copy()
    assert check_against_corpus(plan, corpus)["labelled_rows"] == len(corpus)
    with pytest.raises(AssertionError):
        check_against_corpus(plan, corpus.iloc[1:])                       # a labelled row the corpus does not have
    changed = corpus.copy()
    changed.loc[changed.index[0], "n_succ"] += 1
    with pytest.raises(AssertionError):
        check_against_corpus(plan, changed)                               # a feature value that differs
    flipped = corpus.copy()
    flipped.loc[flipped.index[0], "grew"] = 1 - flipped.loc[flipped.index[0], "grew"]
    with pytest.raises(AssertionError):
        check_against_corpus(plan, flipped)                               # a label that differs


def test_project_table_counts_the_plan_and_the_labelled_rows():
    plan = synthetic_plan(n_families=4, seed=2)
    t = project_table(plan).set_index("project")
    for p, g in plan.groupby("project"):
        assert t.loc[p, "plan_activities"] == len(g) and t.loc[p, "labelled"] == g["grew"].notna().sum()
        assert t.loc[p, "running_overruns"] == g["running_overrun"].sum()


def test_the_committed_summary_agrees_with_the_freeze_and_the_fold_plan():
    s = json.loads((OUT / "e3_dataset_summary.json").read_text())
    dev = json.loads((OUT / "frozen_test_set.json").read_text())["development"]
    folds = json.loads((OUT / "e3_fold_plan.json").read_text())
    t = pd.DataFrame(s["per_project"]).set_index("project")
    assert set(t.index) == set(folds["project_family"]) and t["family"].to_dict() == folds["project_family"]
    assert s["all"]["projects"] == 32 and s["all"]["families"] == 25 and s["all"]["labelled"] == 6408
    assert s["by_source"]["dslib"]["labelled"] == dev["dslib"]["activities"] == 1564
    assert sorted(p for p in s["eligible_grew_projects"] if p.startswith("dslib::")) == sorted(dev["dslib"]["eligible_grew"])
    assert len(s["eligible_grew_projects"]) == 14 and s["eligible_grew_families"] == 11
    assert s["by_source"]["dslib"]["eligible_tolerance"] == dev["dslib"]["n_eligible_tolerance"]
    assert s["by_source"]["dslib"]["eligible_ratio_B"] == dev["dslib"]["n_eligible_ratio_B"]
    assert s["by_source"]["dslib"]["labelled_share"] == 1.0               # DSLIB projects are complete
    assert s["by_source"]["bhd"]["running_overruns"] == 1731              # the number of decision D2
    assert s["missing_feature_values"] == 0 and all(c for c in (s["checks"]["corpus_v4"]["same_keys_features_and_label"],
                                                               s["checks"]["e2c"]["same_as_e2c_eligibility_json"]))
