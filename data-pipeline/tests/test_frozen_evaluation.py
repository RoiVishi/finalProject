"""frozen_evaluation: one opening, its guards, the units, the reading rules. Made-up projects only.

No test reads a real frozen project: every table here is generated, and the "frozen set" of the tests is a
made-up list in a temporary file.
"""
import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import buildings as B  # noqa: E402
import e3_model as M  # noqa: E402
import frozen_evaluation as F  # noqa: E402
from e3_dataset import eligible_binary, project_table  # noqa: E402
from e3_features import RAW_FEATURES  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs"
# family -> projects. "T04" holds four projects, as the family C2016-11..15 does in the real frozen set.
FROZEN_WORLD = {"T01": ["X01"], "T02": ["X02"], "T03": ["X03"], "T04": ["X04", "X05", "X06", "X07"], "T05": ["C2023-04"],
                "T06": ["X09"]}
DEV_WORLD = {"D01": ["Y01", "Y02"], "D02": ["Y03"], "D03": ["Y04"]}
SIZES = {"X09": 20, "C2023-04": 40}                       # X09 is too small to be eligible


def _tasks(seed=0):
    """A made-up table in the shape of outputs/dslib_labeled_tasks.csv."""
    rng = np.random.default_rng(seed)
    rows, fam = [], {}
    for world in (FROZEN_WORLD, DEV_WORLD):
        for family, projects in world.items():
            for name in projects:
                n = SIZES.get(name, int(rng.integers(60, 120)))
                succ = rng.integers(0, 4, n).astype(float)
                planned = rng.choice([5.0, 10.0, 20.0], n)
                z = 0.9 * (succ - 1.5) + rng.normal(0, 1.3, n)
                grew = (z > np.quantile(z, 0.7)).astype(float)
                actual = planned + grew * rng.choice([1.0, 3.0, 8.0], n) - (1 - grew) * rng.choice([0.0, 0.0, 1.0], n)
                fam[f"dslib::{name}"] = family
                rows.append(pd.DataFrame({
                    "project": name, "sector_group": B.DSLIB_BUILDING_GROUP, "auth_tracking": B.DSLIB_AUTHENTIC_FLAG,
                    "task_id": np.arange(1, n + 1), "planned_duration_days": planned * 1.4, "rel_position": np.sort(rng.random(n)),
                    "n_pred": rng.integers(0, 3, n).astype(float), "n_succ": succ,
                    "upstream_cnt": rng.integers(0, 20, n).astype(float), "downstream_cnt": succ * 3,
                    "proj_n_tasks": float(n), "proj_span_days": 300.0, "planned_duration_wd": planned,
                    "actual_duration_wd": actual, "grew": grew}))
    return pd.concat(rows, ignore_index=True), fam


def _frozen_names():
    return sorted(f"dslib::{p}" for ps in FROZEN_WORLD.values() for p in ps)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A folder that looks like outputs/ before the opening: tables, a model file, the freeze file, a passed rehearsal."""
    monkeypatch.setattr(M, "N_TREES", 20)
    monkeypatch.setattr(F, "S3_PROJECT", "dslib::C2023-04")
    ds, fam = _tasks()
    frozen = _frozen_names()
    plan = F.build_table(frozen, ds, fam)
    table = project_table(plan)
    lab = plan[plan["labelled"]]
    ds.to_csv(tmp_path / "dslib_labeled_tasks.csv", index=False)
    lab[["project", "task_id", *RAW_FEATURES, "grew"]].to_csv(tmp_path / "corpus_v4.csv", index=False)
    (tmp_path / "families.json").write_text(json.dumps(fam))
    (tmp_path / "e2c.json").write_text(json.dumps({"per_project": table[
        ["project", "eligible_grew", "eligible_tolerance", "eligible_ratio_B", "with_ratio", "comparable_pairs"]].to_dict("records")}))
    (tmp_path / "frozen.json").write_text(json.dumps({"frozen": {
        "projects": frozen, "n_projects": len(frozen), "n_families": len(FROZEN_WORLD), "families": sorted(FROZEN_WORLD),
        "activities": int(len(lab)), "grew_rate": round(float(lab["grew"].mean()), 3),
        "n_eligible_grew": int(table["eligible_grew"].sum()), "eligible_grew": sorted(table.loc[table["eligible_grew"], "project"]),
        "n_eligible_tolerance": int(table["eligible_tolerance"].sum()), "n_eligible_ratio_B": int(table["eligible_ratio_B"].sum())}}))
    # a small model of the candidate that the log names, trained on the made-up development projects only
    dev = F.build_table(sorted(f"dslib::{p}" for ps in DEV_WORLD.values() for p in ps), ds, fam)
    cand = next(c for c in M.candidates() if c.id == F.MODEL_CANDIDATE)
    y = dev["grew"].to_numpy(dtype=float)
    model = M.make_estimator(cand).fit(M.matrix(dev, cand.version), y.astype(int))
    artifact = {"model": model, "calibrator": M.fit_platt(M.predict(model, cand, dev), y), "candidate": cand.id,
                "feature_version": cand.version, "features": list(RAW_FEATURES), "label": "grew"}
    joblib.dump(artifact, tmp_path / M.MODEL_FILE)
    (tmp_path / M.MODEL_CHECKSUM_FILE).write_text(json.dumps({
        "file": M.MODEL_FILE, "sha256": hashlib.sha256((tmp_path / M.MODEL_FILE).read_bytes()).hexdigest(),
        "candidate": cand.id, "trained_on": {"projects": int(dev["project"].nunique()), "activities": int(len(dev))}}))
    (tmp_path / F.REHEARSAL_FILE).write_text(json.dumps({"passed": True, "code": F.code_fingerprint()}))
    return {"dir": tmp_path, "files": {"frozen_file": tmp_path / "frozen.json", "families_file": tmp_path / "families.json",
                                       "e2c_file": tmp_path / "e2c.json"},
            "plan": plan, "artifact": artifact, "cand": cand, "fam": fam}


def _result_files(d):
    return [f for f in (F.RESULT_FILE, F.PER_PROJECT_FILE, F.ACTIVITIES_FILE) if (d / f).exists()]


# ---------------------------------------------------------------- one opening
def test_the_made_up_frozen_set_is_what_the_tests_assume(world):
    table = project_table(world["plan"]).set_index("project")
    assert not table.loc["dslib::X09", "eligible_grew"]                     # 20 activities
    eligible = sorted(table.index[table["eligible_grew"]])
    assert {"dslib::X04", "dslib::X05", "dslib::X06", "dslib::X07"} <= set(eligible) and len(eligible) == 8
    assert len({world["fam"][p] for p in eligible}) == 5                    # 8 projects, 5 units, as in the real set


def test_the_opening_from_end_to_end(world, capsys):
    result = F.open_once(world["dir"], **world["files"])
    assert capsys.readouterr().out == ""                                    # open_once itself prints nothing
    assert sorted(_result_files(world["dir"])) == sorted([F.RESULT_FILE, F.PER_PROJECT_FILE, F.ACTIVITIES_FILE])
    assert json.loads((world["dir"] / F.RESULT_FILE).read_text()) == json.loads(json.dumps(result))
    m, plan, cand = result["main"], world["plan"], world["cand"]
    assert len(m["eligible_projects"]) == 8 and m["units"] == 5 and result["rule_shown"] == "successors"
    assert result["model"]["candidate"] == F.MODEL_CANDIDATE and len(result["model"]["sha256"]) == 64
    assert "_lower" not in json.dumps(result) and '"_' not in json.dumps(result)
    # every number of one project, recomputed here from the table alone
    for p in m["eligible_projects"]:
        g = plan[plan["project"] == p]
        y = g["grew"].astype(int).to_numpy()
        assert m["within_project_auc"]["successors"]["per_project"][p] == pytest.approx(roc_auc_score(y, g["n_succ"]), abs=1e-6)
        assert m["within_project_auc"]["duration"]["per_project"][p] == pytest.approx(
            roc_auc_score(y, g["planned_duration_days"]), abs=1e-6)
        s = world["artifact"]["model"].predict_proba(M.matrix(g, cand.version))[:, 1]
        assert m["within_project_auc"]["model"]["per_project"][p] == pytest.approx(roc_auc_score(y, s), abs=1e-6)
        # top 10% by the number of successors, ties broken by the earlier planned position, then the task id
        order = g.sort_values(["n_succ", "rel_position", "task_id"], ascending=[False, True, True])
        k = max(1, round(0.10 * len(g)))
        lift = order["grew"].head(k).mean() / g["grew"].mean()
        assert m["top10_lift"]["successors"]["per_project"][p] == pytest.approx(lift, abs=1e-6)
        earliest = g.sort_values(["rel_position", "task_id"]).head(k)
        assert m["top10_lift"]["position"]["per_project"][p] == pytest.approx(earliest["grew"].mean() / g["grew"].mean(), abs=1e-6)
    # the family of four counts once, by the median of its projects
    unit = next(u for u in m["within_project_auc"]["successors"]["per_unit"] if u["unit"] == "T04")
    four = [m["within_project_auc"]["successors"]["per_project"][f"dslib::X0{i}"] for i in (4, 5, 6, 7)]
    assert unit["projects"] == [f"dslib::X0{i}" for i in (4, 5, 6, 7)] and unit["value"] == pytest.approx(np.median(four), abs=1e-6)
    assert m["within_project_auc"]["successors"]["projects"]["n"] == 8 and m["within_project_auc"]["successors"]["units"]["n"] == 5
    # the check of the plan: the model's median over the units against the rule's
    chk = m["model_against_the_rule"]["check_over_units"]
    assert chk["model_at_least_the_rule"] == (chk["model_median"] >= chk["rule_median"])
    assert len(m["model_against_the_rule"]["difference_per_unit"]) == 5
    # pooled, with and without the flagged project
    lab = plan[plan["labelled"]]
    pool, s3 = result["pooled_secondary"]["all_projects"], result["pooled_secondary"]["S3_without_C2023-04"]
    assert (pool["projects"], pool["activities"]) == (9, len(lab)) and s3["projects"] == 8
    assert s3["activities"] == len(lab) - int((lab["project"] == "dslib::C2023-04").sum())
    assert pool["pooled_auc"]["successors"] == pytest.approx(roc_auc_score(lab["grew"].astype(int), lab["n_succ"]), abs=1e-6)
    cal = pool["calibration_report_only"]
    assert 0 <= cal["mean_predicted_calibrated"] <= 1 and cal["observed_rate"] == pytest.approx(lab["grew"].mean(), abs=1e-6)
    # S1 has its own eligibility and its own readings; the C-index only under `grew`
    assert "c_index_on_the_ratio" in m and "c_index_on_the_ratio" not in result["S1_tolerance_label"]
    assert set(result["S1_against_main"]) == {"conclusions_that_differ", "reading"}


def test_the_opening_cannot_be_run_twice_and_verify_writes_nothing(world):
    F.open_once(world["dir"], **world["files"])
    before = {f: (world["dir"] / f).read_bytes() for f in _result_files(world["dir"])}
    with pytest.raises(FileExistsError, match="has been opened"):
        F.open_once(world["dir"], **world["files"])
    assert F.verify(world["dir"], **world["files"]) == []
    assert {f: (world["dir"] / f).read_bytes() for f in _result_files(world["dir"])} == before
    # a value changed in the committed file is found; a change below the tolerance is not
    committed = json.loads((world["dir"] / F.RESULT_FILE).read_text())
    committed["main"]["within_project_auc"]["successors"]["units"]["median"] += 1e-6
    committed["main"]["top10_lift"]["successors"]["units"]["median"] += 5e-10
    (world["dir"] / F.RESULT_FILE).write_text(json.dumps(committed))
    diffs = F.verify(world["dir"], **world["files"])
    assert [d["where"] for d in diffs] == ["/main/within_project_auc/successors/units/median"]
    t = pd.read_csv(world["dir"] / F.PER_PROJECT_FILE)
    t.loc[3, "auc"] = 0.123456
    t.to_csv(world["dir"] / F.PER_PROJECT_FILE, index=False)
    assert any("row 5, auc" in d["where"] for d in F.verify(world["dir"], **world["files"]))


def test_verify_needs_a_result(world):
    with pytest.raises(FileNotFoundError, match="nothing to verify"):
        F.verify(world["dir"], **world["files"])


# ---------------------------------------------------------------- nothing is seen when a check fails
@pytest.mark.parametrize("field", ["activities", "n_eligible_grew", "n_eligible_tolerance", "grew_rate"])
def test_a_table_that_differs_from_the_freeze_file_stops_before_any_result(world, capsys, field):
    meta = json.loads(world["files"]["frozen_file"].read_text())
    meta["frozen"][field] += 1
    world["files"]["frozen_file"].write_text(json.dumps(meta))
    with pytest.raises(AssertionError, match="differs from frozen.json"):
        F.open_once(world["dir"], **world["files"])
    assert _result_files(world["dir"]) == [] and capsys.readouterr().out == ""


def test_other_inputs_that_stop_the_opening(world, capsys):
    d, files = world["dir"], world["files"]
    passed = (d / F.REHEARSAL_FILE).read_text()
    (d / F.REHEARSAL_FILE).write_text(json.dumps({"passed": False, "code": F.code_fingerprint()}))
    with pytest.raises(AssertionError, match="has not passed"):
        F.open_once(d, **files)
    (d / F.REHEARSAL_FILE).unlink()
    with pytest.raises(AssertionError, match="has not passed"):
        F.open_once(d, **files)
    (d / F.REHEARSAL_FILE).write_text(passed)
    # the model file is not the one whose checksum was recorded
    good = (d / M.MODEL_CHECKSUM_FILE).read_text()
    meta = json.loads(good)
    (d / M.MODEL_CHECKSUM_FILE).write_text(json.dumps({**meta, "sha256": "0" * 64}))
    with pytest.raises(AssertionError, match="is not the file E3 committed"):
        F.open_once(d, **files)
    (d / M.MODEL_CHECKSUM_FILE).write_text(json.dumps({**meta, "candidate": "lr|A|C=0.01"}))
    with pytest.raises(AssertionError, match="the log names"):
        F.open_once(d, **files)
    (d / M.MODEL_CHECKSUM_FILE).write_text(good)
    # a label in the table that is not the one of corpus v4
    corpus = pd.read_csv(d / "corpus_v4.csv")
    changed = corpus.copy()
    changed.loc[0, "n_succ"] += 1
    changed.to_csv(d / "corpus_v4.csv", index=False)
    with pytest.raises(AssertionError, match="differs between the plan table and corpus v4"):
        F.open_once(d, **files)
    corpus.to_csv(d / "corpus_v4.csv", index=False)
    assert _result_files(d) == [] and capsys.readouterr().out == ""
    F.open_once(d, **files)                                                 # with every input restored it runs
    assert (d / F.RESULT_FILE).exists()


def test_the_opening_refuses_code_that_changed_after_the_rehearsal(world, capsys):
    d, files = world["dir"], world["files"]
    code = F.code_fingerprint()
    assert "frozen_evaluation.py" in code and "e3_rule_description.py" in code and "e3_metrics.py" in code
    assert all(len(v) == 64 for v in code.values())
    # one file of the code is not the one the rehearsal ran
    (d / F.REHEARSAL_FILE).write_text(json.dumps({"passed": True, "code": {**code, "e3_metrics.py": "0" * 64}}))
    with pytest.raises(AssertionError, match=r"the code changed after the rehearsal \(e3_metrics.py\)"):
        F.open_once(d, **files)
    # a rehearsal file from before the checksums were recorded
    (d / F.REHEARSAL_FILE).write_text(json.dumps({"passed": True}))
    with pytest.raises(AssertionError, match="the code changed after the rehearsal"):
        F.open_once(d, **files)
    # a file the rehearsal ran that is no longer part of the code
    (d / F.REHEARSAL_FILE).write_text(json.dumps({"passed": True, "code": {**code, "gone.py": "1" * 64}}))
    with pytest.raises(AssertionError, match=r"\(gone.py\)"):
        F.open_once(d, **files)
    assert _result_files(d) == [] and capsys.readouterr().out == ""


def test_a_stop_in_the_checks_names_what_differs_and_no_result(world):
    meta = json.loads(world["files"]["frozen_file"].read_text())
    meta["frozen"]["activities"] += 1
    world["files"]["frozen_file"].write_text(json.dumps(meta))
    with pytest.raises(AssertionError) as e:
        F.open_once(world["dir"], **world["files"])
    message = str(e.value)
    assert "'activities'" in message and message.count("'") == 2          # one field only, with its two counts
    assert not any(word in message for word in ("auc", "lift", "median", "score", "top10"))


def test_a_crash_before_the_files_are_written_leaves_nothing_and_the_run_can_be_repeated(world, monkeypatch, capsys):
    real = F.evaluate

    def broken(plan, artifact):
        real(plan, artifact)                                                # everything is computed in memory ...
        raise RuntimeError("the disk is full")                              # ... and then something fails

    monkeypatch.setattr(F, "evaluate", broken)
    with pytest.raises(RuntimeError):
        F.open_once(world["dir"], **world["files"])
    assert _result_files(world["dir"]) == [] and capsys.readouterr().out == ""
    monkeypatch.setattr(F, "evaluate", real)
    F.open_once(world["dir"], **world["files"])
    assert (world["dir"] / F.RESULT_FILE).exists()


def test_main_prints_only_after_the_result_file_exists(world, monkeypatch, capsys):
    seen = {}
    real_write, real_open = F.write_once, F.open_once

    def recording(result, per_project, acts, out_dir):
        seen["printed_before_writing"] = capsys.readouterr().out
        real_write(result, per_project, acts, out_dir)

    monkeypatch.setattr(F, "write_once", recording)
    monkeypatch.setattr(F, "open_once", lambda: real_open(world["dir"], **world["files"]))    # main() uses the real folders
    monkeypatch.setattr(sys, "argv", ["frozen_evaluation.py"])
    assert F.main() == 0
    assert seen["printed_before_writing"] == ""
    out = capsys.readouterr().out
    assert '"readings"' in out and '"rule_auc_per_unit"' in out


def test_an_invalid_model_score_stops_the_run(world):
    class Broken:
        def predict_proba(self, x):
            p = np.full(len(x), 0.4)
            p[0] = np.nan
            return np.column_stack([1 - p, p])

    with pytest.raises(AssertionError, match="invalid score"):
        F.model_scores({**world["artifact"], "model": Broken()}, world["plan"])


def test_the_table_must_hold_exactly_the_requested_projects(world):
    ds, fam = _tasks()
    with pytest.raises(AssertionError, match="every requested project"):
        F.build_table(["dslib::X01", "dslib::nowhere"], ds, fam)
    with pytest.raises(AssertionError, match="every requested project"):
        F.build_table(["dslib::X01"], ds, {})                               # no family for the project
    ds.loc[ds["project"] == "X01", "n_succ"] = np.nan
    with pytest.raises(AssertionError, match="feature value is missing"):
        F.build_table(["dslib::X01"], ds, fam)
    meta = json.loads(world["files"]["frozen_file"].read_text())
    meta["frozen"]["projects"] = meta["frozen"]["projects"][:-1]            # the freeze file names one project fewer
    world["files"]["frozen_file"].write_text(json.dumps(meta))
    with pytest.raises(AssertionError, match="exactly the frozen projects"):
        F.check_frozen_table(world["plan"], pd.read_csv(world["dir"] / "corpus_v4.csv"), world["files"]["frozen_file"],
                             world["files"]["e2c_file"])


def test_the_rehearsal_refuses_a_table_with_a_real_frozen_project(tmp_path):
    made_up = pd.DataFrame({"project": ["dslib::C2013-09"] * 3, "task_id": [1, 2, 3]})
    made_up.to_csv(tmp_path / F.PLAN_FILE, index=False)
    with pytest.raises(AssertionError, match="frozen test projects reached the rehearsal"):
        F.rehearsal(tmp_path, write_to=tmp_path)
    assert not (tmp_path / F.REHEARSAL_FILE).exists()


def test_the_constants_are_the_ones_of_the_log():
    assert F.RULE_SHOWN == "successors" and F.TOLERANCE == 1e-9 and F.S3_PROJECT == "dslib::C2023-04"
    assert F.LABELS == {"main": "grew", "S1_tolerance_label": "tol"}
    assert json.loads((OUT / M.MODEL_CHECKSUM_FILE).read_text())["candidate"] == F.MODEL_CANDIDATE


# ---------------------------------------------------------------- units and reading rules, on numbers written by hand
FAMILY = {"a": "U1", "b": "U2", "c": "U3", "d": "U4", "e": "U5", "f": "U5", "g": "U5", "h": "U5"}


def _per_project(auc, lift, model_auc=None, eligible=None):
    """Eight projects in five units, with the AUC and the lift of the rule written by hand."""
    rows = []
    for i, p in enumerate(FAMILY):
        for ranking in ("successors", "duration", "position", "model"):
            if ranking == "model" and model_auc is None:
                continue
            a = model_auc[i] if ranking == "model" else auc[i] if ranking == "successors" else 0.5
            rows.append({"project": p, "family": FAMILY[p], "label": "grew", "ranking": ranking, "labelled": 50,
                         "eligible": True if eligible is None else eligible[i], "auc": a,
                         "lift": lift[i] if ranking == "successors" else 1.0, "c_index": 0.5,
                         "share_of_top10_decided_by_tie_break": [0.0, 0.5, 1.0, 0.2, 0.0, 0.0, 0.6, 1.0][i],
                         "plan_share_of_band_decided_by_tie_break": 0.0, "tied_at_10": i, "tied_at_20": 2 * i})
    return pd.DataFrame(rows)


def test_a_family_counts_once_and_five_units_give_the_range_as_their_interval():
    values = pd.Series({"a": 0.52, "b": 0.61, "c": 0.47, "d": 0.70, "e": 0.40, "f": 0.50, "g": 0.60, "h": 0.90})
    s = F.spread(values, FAMILY, against=0.5)
    assert s["projects"]["n"] == 8 and s["units"]["n"] == 5
    u5 = next(u for u in s["per_unit"] if u["unit"] == "U5")
    assert u5["value"] == pytest.approx(0.55) and u5["projects"] == ["e", "f", "g", "h"]      # the median of 0.4, 0.5, 0.6, 0.9
    assert s["units"]["median"] == pytest.approx(0.55)                      # 0.47, 0.52, 0.55, 0.61, 0.70
    assert s["units"]["ci95"] == [0.47, 0.70]                               # with five values: the smallest and the largest
    assert not F.lower_bound_above(s, 0.5) and F.lower_bound_above(s, 0.46)


def test_reading_rules_follow_the_five_units():
    high = [0.55, 0.60, 0.58, 0.70, 0.30, 0.56, 0.62, 0.90]                # U5: the median of 0.30, 0.56, 0.62, 0.90 = 0.59
    r = F.summarise_label(_per_project(high, [1.5] * 8), FAMILY, with_model=False, with_c_index=True)["readings"]
    assert r["rule_auc_against_0.5"].startswith("on the frozen DSLIB projects the rule ranks above guessing")
    assert r["rule_top10_lift_against_1"].startswith("on the frozen DSLIB projects the rule's top 10% overruns more often")
    assert r["the_two_readings_agree"]
    # the units decide, not the projects: every unit is above 0.5 (the family's median is 0.525), although two of its
    # four projects are far below and the interval over the 8 projects reaches below 0.5
    mixed = [0.51, 0.52, 0.53, 0.54, 0.20, 0.45, 0.60, 0.95]
    out = F.summarise_label(_per_project(mixed, [1.5] * 8), FAMILY, with_model=False, with_c_index=True)
    assert out["within_project_auc"]["successors"]["units"]["ci95"][0] > 0.5
    assert out["within_project_auc"]["successors"]["projects"]["ci95"][0] < 0.5
    assert out["readings"]["_rule_auc_above"] is True
    one_low = [0.49, 0.60, 0.58, 0.70, 0.30, 0.56, 0.62, 0.90]             # one unit of the five below 0.5
    out = F.summarise_label(_per_project(one_low, [1.5] * 8), FAMILY, with_model=False, with_c_index=True)
    assert out["readings"]["rule_auc_against_0.5"] == "on the frozen set too, the rule was not found better than guessing"
    assert not out["readings"]["the_two_readings_agree"]                    # the lift says one thing, the AUC another
    assert out["readings"]["if_they_disagree"] == "both are reported and neither overrides the other"
    assert out["within_project_auc"]["successors"]["projects"]["n"] == 8
    # a project of the family of four below 0.5 does not decide: the family counts by its median
    assert F.summarise_label(_per_project(high, [1.0] * 8), FAMILY, False, True)["readings"]["_rule_lift_above"] is False
    assert out["ties"]["successors"]["projects_with_any"] == 5 and out["ties"]["successors"]["projects_with_all_of_it"] == 2
    assert out["ties"]["successors"]["projects_with_half_or_more"] == 4
    assert out["ties"]["successors"]["tied_at_the_20pct_cut"]["h"] == 14


def test_the_model_against_the_rule_is_read_over_the_units():
    rule = [0.55, 0.60, 0.58, 0.70, 0.30, 0.56, 0.62, 0.90]               # units: 0.55 0.60 0.58 0.70 0.59 -> median 0.59
    better = [0.56, 0.59, 0.60, 0.71, 0.90, 0.90, 0.90, 0.90]             # units: 0.56 0.59 0.60 0.71 0.90 -> median 0.60
    out = F.summarise_label(_per_project(rule, [1.2] * 8, model_auc=better), FAMILY, with_model=True, with_c_index=True)
    c = out["model_against_the_rule"]
    assert c["check_over_units"] == {"model_median": pytest.approx(0.60), "rule_median": pytest.approx(0.59),
                                     "model_at_least_the_rule": True}
    assert "it has still not passed" in out["readings"]["model_against_the_rule"]
    assert [d["unit"] for d in c["difference_per_unit"]] == ["U1", "U2", "U3", "U4", "U5"]
    assert c["difference_per_unit"][1]["model_minus_rule"] == pytest.approx(-0.01)
    assert c["paired_over_units"]["n"] == 5 and c["paired_over_projects"]["n"] == 8
    equal = F.summarise_label(_per_project(rule, [1.2] * 8, model_auc=rule), FAMILY, with_model=True, with_c_index=True)
    assert equal["model_against_the_rule"]["check_over_units"]["model_at_least_the_rule"]      # equal medians: "at least"
    worse = [0.50] * 8
    out = F.summarise_label(_per_project(rule, [1.2] * 8, model_auc=worse), FAMILY, with_model=True, with_c_index=True)
    assert out["readings"]["model_against_the_rule"] == "the model is below the rule here too"
    assert out["readings"]["in_every_case"].startswith("the rule shown does not change")


def test_only_eligible_projects_enter_the_summary():
    auc = [0.55, 0.60, 0.58, 0.70, 0.59, 0.56, 0.62, 0.90]
    eligible = [True, True, True, False, True, True, True, True]           # the only project of unit U4 is not eligible
    out = F.summarise_label(_per_project(auc, [1.2] * 8, eligible=eligible), FAMILY, with_model=False, with_c_index=False)
    assert out["eligible_projects"] == ["a", "b", "c", "e", "f", "g", "h"] and out["units"] == 4
    assert "c_index_on_the_ratio" not in out


def test_the_conclusion_can_depend_on_the_label():
    def block(auc_above, lift_above, model=None):
        r = {"_rule_auc_above": auc_above, "_rule_lift_above": lift_above}
        if model is not None:
            r["_model_at_least_the_rule"] = model
        return {"readings": r}

    same = F.depends_on_the_label(block(False, False, True), block(False, False, True))
    assert same["conclusions_that_differ"] == [] and same["reading"] == "the conclusions are the same under both labels"
    d = F.depends_on_the_label(block(True, False, True), block(False, False, False))
    assert d["conclusions_that_differ"] == ["rule_auc_against_0.5", "model_against_the_rule"]
    assert d["reading"].startswith("the conclusion depends on the definition of the label")


def test_differences_use_the_tolerance_and_report_everything_else():
    a = {"x": 0.5, "y": [1, {"z": "text"}], "flag": True, "n": 8}
    assert F.differences(a, {"x": 0.5 + 5e-10, "y": [1, {"z": "text"}], "flag": True, "n": 8}) == []
    d = F.differences(a, {"x": 0.5 + 2e-9, "y": [1, {"z": "other"}], "flag": False, "extra": 1})
    assert [x["where"] for x in d] == ["/extra", "/flag", "/n", "/x", "/y/1/z"]
    assert d[2] == {"where": "/n", "committed": 8, "here": "<absent>"}


def test_what_is_written_has_no_helper_values_and_no_nan():
    raw = {"a": {"median": 0.123456789, "_lower": 0.1, "list": [{"_x": 1, "v": np.float64(np.nan)}]}, "n": np.int64(3),
           "ok": np.bool_(True)}
    assert F.clean(raw) == {"a": {"median": 0.123457, "list": [{"v": None}]}, "n": 3, "ok": True}


def test_measure_under_the_tolerance_label_uses_that_label(world):
    plan = world["plan"]
    t = F.measure(plan, F.rule_scores(plan), "tol", with_c_index=False)
    for r in t[(t["ranking"] == "successors")].itertuples():
        g = plan[plan["project"] == r.project]
        y = g["tol"].dropna()
        assert r.labelled == len(y) and r.eligible == eligible_binary(y)
        if r.eligible:
            assert r.auc == pytest.approx(roc_auc_score(y.astype(int), g.loc[y.index, "n_succ"]))
        else:
            assert np.isnan(r.auc)
    assert "c_index" not in t.columns
    with_c = F.measure(plan, F.rule_scores(plan), "grew", with_c_index=True)
    assert with_c["c_index"].notna().any()
