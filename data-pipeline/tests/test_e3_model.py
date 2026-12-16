"""e3_model on made-up plans: the candidates and the tie rule, selection without leakage, the frozen guard,
and the whole procedure end to end. No real project is read."""
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import e3_model as M  # noqa: E402
from e3_features import RELATIVE_OF, VERSION_A  # noqa: E402
from e3_metrics import cut_sizes  # noqa: E402
from e3_synthetic import synthetic_folds, synthetic_plan  # noqa: E402
from frozen import frozen_projects  # noqa: E402


@pytest.fixture(autouse=True)
def small_models(monkeypatch):
    monkeypatch.setattr(M, "N_TREES", 5)                                   # the logic is tested, not the accuracy


@pytest.fixture(scope="module")
def data():
    plan = synthetic_plan(n_families=10, seed=0)
    return plan, synthetic_folds(plan, n_repeats=2)


@pytest.fixture(scope="module")
def analysis(data):
    plan, folds = data
    old, M.N_TREES = M.N_TREES, 5
    try:
        res = M.run_analysis(plan, "grew", folds, jobs=1, describe=True, with_c_index=True)
        rep, table = M.report(res, folds["project_family"], folds["n_repeats"], "grew", main=True)
    finally:
        M.N_TREES = old
    return res, rep, table


# ---------------------------------------------------------------- candidates and the tie rule
def test_the_26_candidates_in_order_of_simplicity():
    c = M.candidates()
    ids = [x.id for x in c]
    assert len(c) == 26 and len(set(ids)) == 26
    assert [x.algo for x in c] == ["lr"] * 6 + ["rf"] * 8 + ["xgb"] * 12
    assert [x.version for x in c[:6]] == ["A"] * 3 + ["B"] * 3            # version A before B inside an algorithm
    assert ids[:3] == ["lr|A|C=0.01", "lr|A|C=0.1", "lr|A|C=1.0"]         # the more regularised first
    assert ids[6:10] == ["rf|A|min_samples_leaf=20,max_depth=4", "rf|A|min_samples_leaf=20,max_depth=None",
                         "rf|A|min_samples_leaf=5,max_depth=4", "rf|A|min_samples_leaf=5,max_depth=None"]
    assert ids[14:20] == [f"xgb|A|max_depth={d},min_child_weight={w}" for d in (2, 3, 4) for w in (20, 5)]


def test_candidate_settings_reach_the_estimators():
    by_id = {c.id: c for c in M.candidates()}
    rf = M.make_estimator(by_id["rf|B|min_samples_leaf=5,max_depth=None"])
    assert rf.min_samples_leaf == 5 and rf.max_depth is None and rf.n_estimators == 5 and rf.class_weight is None
    xgb = M.make_estimator(by_id["xgb|A|max_depth=3,min_child_weight=20"])
    assert (xgb.max_depth, xgb.min_child_weight, xgb.learning_rate, xgb.subsample) == (3, 20, 0.05, 0.8)
    lr_a, lr_b = M.make_estimator(by_id["lr|A|C=0.1"]), M.make_estimator(by_id["lr|B|C=0.1"])
    assert lr_a.named_steps["model"].C == 0.1 and "log" in lr_a.named_steps and "log" not in lr_b.named_steps


def test_logistic_regression_version_a_takes_the_log_of_five_features_only():
    lr = M.make_estimator(M.candidates()[0])
    x = np.array([[np.e - 1, 0.25, 0.0, np.e - 1, 0.0, np.e ** 2 - 1]])   # VERSION_A order; rel_position = 0.25
    out = lr.named_steps["log"].fit_transform(x)[0]
    assert VERSION_A.index("rel_position") == 1 and len(RELATIVE_OF) == 5
    assert np.allclose(out, [1.0, 0.0, 1.0, 0.0, 2.0, 0.25])              # five logs, then rel_position untouched


def test_tie_rule_takes_the_simplest_within_0_02_of_the_best():
    c = M.candidates()
    scores = {x.id: 0.50 for x in c}
    scores[c[25].id] = 0.600                                              # the most complex candidate is the best
    assert M.select(scores, c) == c[25]                                   # nothing else is within 0.02
    scores[c[7].id] = 0.585                                               # a Random Forest within 0.02
    assert M.select(scores, c) == c[7]
    scores[c[2].id] = 0.580                                               # a logistic regression exactly 0.02 away
    assert M.select(scores, c) == c[2]
    scores[c[0].id] = 0.5799                                              # just outside: not chosen
    assert M.select(scores, c) == c[2]


# ---------------------------------------------------------------- no leakage inside the selection
def test_inner_predictions_come_from_models_that_did_not_see_the_family(data, monkeypatch):
    plan, folds = data
    train = plan[plan["grew"].notna() & (plan["family"].map(folds["outer"][0]) != 0)].reset_index(drop=True)
    seen = []
    real_fit, real_predict = M.fit, M.predict

    def spy_fit(c, tr, y):
        model = real_fit(c, tr, y)
        model._families = set(tr["family"])
        return model

    def spy_predict(model, c, df):
        seen.append((model._families, set(df["family"])))
        return real_predict(model, c, df)

    monkeypatch.setattr(M, "fit", spy_fit)
    monkeypatch.setattr(M, "predict", spy_predict)
    cands = M.candidates()[:2]
    oof = M.inner_predictions(train, train["grew"].to_numpy(), train["family"].map(folds["inner"][0][0]).to_numpy(), cands)
    assert len(seen) == 4 * 2 and all(not (fit_on & predicted) for fit_on, predicted in seen)
    assert all(not np.isnan(v).any() for v in oof.values())               # every training row got a prediction


def test_inner_score_is_the_median_within_project_auc_over_eligible_projects():
    rng = np.random.default_rng(0)
    y = np.r_[np.tile([0, 1], 20), np.tile([0, 1], 20), [0, 1] * 5]       # two eligible projects and a small one
    s = np.r_[y[:40] + rng.normal(0, 0.01, 40), 1 - y[40:80], rng.random(10)]
    p = np.r_[["a"] * 40, ["b"] * 40, ["tiny"] * 10]
    assert M.inner_score(y, s, p) == 0.5                                  # median of 1.0 and 0.0; 'tiny' is not eligible


def test_split_keeps_families_apart_and_measures_whole_test_projects(data):
    plan, folds = data
    out = M.run_split(plan, "grew", 0, 0, folds, describe=False, with_c_index=False)
    test_families = {f for f, k in folds["outer"][0].items() if k == 0}
    tested = {r["project"] for r in out["proj"]}
    assert tested == set(plan.loc[plan["family"].isin(test_families), "project"])
    assert out["sel"]["train_projects"] == plan["project"].nunique() - len(tested)
    assert {r["variant"] for r in out["proj"]} == {"model", "duration", "successors", "project_only", "source"}
    described = M.run_split(plan, "grew", 0, 0, folds, describe=True, with_c_index=False)
    assert len({r["variant"] for r in described["proj"]}) == 5 + 26       # every candidate, for the description
    same = lambda o: sorted((r["project"], r["auc"]) for r in o["proj"] if r["variant"] == "model")  # noqa: E731
    assert same(described) == same(out)                                   # describing changes nothing in the model
    assert out["sel"]["inner_score_best"] - out["sel"]["inner_score_chosen"] <= M.TIE + 1e-12


# ---------------------------------------------------------------- guards
def test_a_frozen_project_cannot_reach_a_fit(data):
    plan, _ = data
    train = plan[plan["grew"].notna()].head(200).copy()
    train.loc[train.index[0], "project"] = sorted(frozen_projects())[0]
    with pytest.raises(AssertionError, match="frozen"):
        M.fit(M.candidates()[0], train, train["grew"].to_numpy())


def test_a_missing_feature_value_stops_the_run(data):
    plan, _ = data
    broken = plan.head(50).copy()
    broken.loc[broken.index[3], "n_succ"] = np.nan
    with pytest.raises(AssertionError, match="missing"):
        M.matrix(broken, "A")


# ---------------------------------------------------------------- the whole procedure, end to end
def _helper_keys(d) -> list:
    if isinstance(d, dict):
        return [k for k in d if k.startswith("_")] + [x for v in d.values() for x in _helper_keys(v)]
    return [x for v in d for x in _helper_keys(v)] if isinstance(d, list) else []


def test_every_project_is_tested_once_per_repeat(analysis, data):
    res, _, table = analysis
    plan, folds = data
    per_repeat = res["proj"][res["proj"]["variant"] == "model"].groupby("repeat")["project"]
    assert all(sorted(p) == sorted(plan["project"].unique()) for _, p in per_repeat)
    assert set(table["variant"]) == set(M.MAIN_VARIANTS) and len(table) == 5 * plan["project"].nunique()


def test_the_rule_scores_match_an_independent_computation(analysis, data):
    _, _, table = analysis
    plan, _ = data
    lab = plan[plan["grew"].notna()]
    for rule, col in (("successors", "n_succ"), ("duration", "planned_duration_days")):
        t = table[table["variant"] == rule].set_index("project")
        for p, g in lab.groupby("project"):
            assert abs(t.loc[p, "auc"] - roc_auc_score(g["grew"].astype(int), g[col])) < 1e-9   # the same in every repeat
            k = cut_sizes(len(g))[0]
            top = g.sort_values([col, "rel_position", "task_id"], ascending=[False, True, True]).head(k)
            assert abs(t.loc[p, "top10_rate"] - top["grew"].mean()) < 1e-9                      # the platform's tie-break


def test_constant_baselines_are_at_0_5_inside_a_project(analysis):
    _, rep, _ = analysis
    for v in ("project_only", "source"):
        assert rep["within_project_auc"][v]["all"]["median"] == 0.5


def test_report_has_what_the_plan_asks_for(analysis, data):
    _, rep, _ = analysis
    plan, folds = data
    n_proj = plan["project"].nunique()
    assert rep["projects"] == n_proj and rep["labelled_activities"] == int(plan["grew"].notna().sum())
    h = rep["within_project_auc"]["model"]
    assert h["all"]["n"] == len(rep["eligible_projects"]) and set(h["by_source"]) == {"dslib", "bhd"}
    assert h["each_family_once"]["n"] == rep["eligible_families"] < h["all"]["n"]     # some families have two projects
    assert h["all"]["median"] > 0.6                                       # the made-up plans carry a real signal
    assert rep["rule"]["chosen"] == "successors"                          # by construction of the made-up plans
    g = rep["gate"]
    assert set(g) >= {"passes", "a_model_lower_bound_above_0.5", "b_paired_lower_bound_above_0", "b_ci95"}
    assert g["passes"] == (g["a_model_lower_bound_above_0.5"] and g["b_paired_lower_bound_above_0"])
    assert set(rep["paired"]) == {"model - successors", "model - duration"}
    assert rep["paired"]["model - successors"]["projects"]["ci95"] == g["b_ci95"]     # the gate uses this very number
    sel = rep["selection"]
    assert sel["splits"] == 10 and sum(sel["by_algorithm"].values()) == 10 and sum(sel["by_feature_version"].values()) == 10
    assert len(rep["single_candidates_description_only"]) == 26
    assert sum(c["times_chosen"] for c in rep["single_candidates_description_only"]) == 10
    assert set(rep["calibration_report_only"]) == {"dslib", "bhd"} and set(rep["c_index_on_the_ratio"]) == {"model", "successors", "duration"}
    assert len(rep["top10_per_project"]) == n_proj and "gate" in rep["S4_without_rehab2"]
    assert h["all"]["activities"] == sum(h["by_source"][s]["activities"] for s in ("dslib", "bhd")) <= rep["labelled_activities"]
    old = rep["gate_as_written_on_2_12_description_only"]
    assert old["strongest_baseline"] == "successors" and isinstance(old["would_pass"], bool)
    assert not _helper_keys(rep)                                           # no unrounded helper value was written


def test_bands_are_set_on_the_whole_plan_and_read_on_the_labelled_activities(analysis, data):
    _, rep, table = analysis
    plan, _ = data
    b = rep["bands_on_the_whole_plan"]["successors"]
    assert b["dslib"]["share_flagged"] == pytest.approx(0.2, abs=0.02)    # every dslib activity is labelled
    t = table[table["variant"] == "successors"].set_index("project")
    for p, g in plan.groupby("project"):
        k10, k20 = cut_sizes(len(g))                                      # the cut-offs count the whole plan
        order = g.sort_values(["n_succ", "rel_position", "task_id"], ascending=[False, True, True])
        assert t.loc[p, "n_high"] == order.head(k10)["grew"].notna().sum()
        assert t.loc[p, "n_medium"] == order.iloc[k10:k20]["grew"].notna().sum()
        assert t.loc[p, "n_high"] + t.loc[p, "n_medium"] + t.loc[p, "n_low"] == g["grew"].notna().sum()
    assert any(r["successors"]["plan_tied_at_10_cut"] > 0 for r in rep["top10_per_project"])   # n_succ has ties


def test_sensitivity_s2_adds_the_running_overruns(data):
    plan, folds = data
    assert plan["running_overrun"].sum() > 0
    main = M.run_split(plan, "grew", 0, 1, folds, describe=False, with_c_index=False)
    s2 = M.run_split(plan, "grew_s2", 0, 1, folds, describe=False, with_c_index=False)
    n = lambda out: sum(r["n"] for r in out["proj"] if r["variant"] == "model")  # noqa: E731
    test_families = {f for f, k in folds["outer"][0].items() if k == 1}
    added = int(plan.loc[plan["family"].isin(test_families), "running_overrun"].sum())
    assert n(s2) == n(main) + added and s2["sel"]["train_rows"] > main["sel"]["train_rows"]


def test_final_model_is_chosen_by_the_same_rule_and_can_be_saved_and_loaded(data, tmp_path):
    plan, folds = data
    artifact, meta = M.fit_final(plan, folds)
    ids = [c.id for c in M.candidates()]
    assert meta["candidate"] == meta["candidates_within_tie_of_best"][0]  # the simplest of those within the tie
    assert sorted(meta["candidates_within_tie_of_best"], key=ids.index) == meta["candidates_within_tie_of_best"]
    assert meta["trained_on"] == {"projects": plan["project"].nunique(), "activities": int(plan["grew"].notna().sum())}
    f = tmp_path / "model.joblib"
    joblib.dump(artifact, f, compress=3)
    loaded = joblib.load(f)
    x = plan[loaded["features"]].to_numpy(dtype=float)
    assert np.allclose(loaded["model"].predict_proba(x)[:, 1], artifact["model"].predict_proba(x)[:, 1])
    assert len(M.sha256(f)) == 64 and M.sha256(f) == M.sha256(f)
    p = loaded["calibrator"].predict_proba(M.log_odds(loaded["model"].predict_proba(x)[:, 1]))[:, 1]
    assert ((p > 0) & (p < 1)).all()


def test_a_sensitivity_run_over_two_repeats_reports_without_the_single_candidates(data):
    plan, folds = data
    res = M.run_analysis(plan, "tol", folds, jobs=1, describe=False, with_c_index=False)
    rep, table = M.report(res, folds["project_family"], folds["n_repeats"], "tol", main=False)
    assert rep["label"] == "tol" and set(table["variant"]) == set(M.MAIN_VARIANTS)
    assert rep["selection"]["splits"] == 10 and "c_index_on_the_ratio" not in rep and "S4_without_rehab2" not in rep
    assert rep["labelled_activities"] == int(plan["tol"].notna().sum())


def test_s4_leaves_a_project_out_of_the_summaries_only(analysis, data):
    _, rep, table = analysis
    _, folds = data
    out_project = rep["eligible_projects"][0]
    s4 = M.public(M.summarise(table, folds["project_family"], frozenset({out_project})))
    assert s4["eligible_projects"] == rep["eligible_projects"][1:]
    assert s4["within_project_auc"]["model"]["all"]["n"] == rep["within_project_auc"]["model"]["all"]["n"] - 1
    assert M.S4_EXCLUDED == {"own::rehab-2"}


def test_per_project_refuses_a_project_tested_twice_in_a_repeat(analysis):
    res, _, _ = analysis
    doubled = pd.concat([res["proj"], res["proj"].head(1)], ignore_index=True)
    with pytest.raises(AssertionError):
        M.per_project(doubled, 2)


def test_run_all_writes_the_three_files_for_main_s1_and_s2(tmp_path):
    import json
    plan = synthetic_plan(n_families=10, seed=1)
    folds = synthetic_folds(plan, n_repeats=1)
    result = M.run_all(plan, folds, tmp_path, jobs=1)
    written = json.loads((tmp_path / "e3_results.json").read_text())
    assert written == json.loads(json.dumps(result)) and not _helper_keys(written)
    assert set(written) == {"config", "main", "S1_tolerance_label", "S2_running_overruns", "final_model"}
    assert [written[a]["label"] for a in M.ANALYSES] == ["grew", "tol", "grew_s2"]
    assert written["S2_running_overruns"]["labelled_activities"] == written["main"]["labelled_activities"] + int(plan["running_overrun"].sum())
    assert "single_candidates_description_only" not in written["S1_tolerance_label"]      # description is for the main run
    assert len(written["config"]["candidates"]) == 26
    table = pd.read_csv(tmp_path / "e3_per_project.csv")
    assert set(table["analysis"]) == set(M.ANALYSES) and set(table["variant"]) == set(M.MAIN_VARIANTS)
    final, check = written["final_model"], json.loads((tmp_path / M.MODEL_CHECKSUM_FILE).read_text())
    assert "sha256" not in final and check["sha256"] == M.sha256(tmp_path / final["file"])
    assert joblib.load(tmp_path / final["file"])["candidate"] == final["candidate"] == check["candidate"]
