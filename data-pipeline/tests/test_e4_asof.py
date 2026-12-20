"""e4_asof: the guards of the plan entry, the reading rules, and one run from end to end; made-up projects only."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import e3_model as M  # noqa: E402
import e4_asof as E  # noqa: E402
import e4_cuts as C  # noqa: E402
from e3_features import RAW_FEATURES  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs"
SEEDS = [1, 2, 3]
# family -> (source, sizes of its projects). S01 holds three projects, as F15 does in the real data.
WORLD = {"S01": ("dslib", [70, 80, 150]), "S02": ("dslib", [160]), "S03": ("dslib", [140]), "S04": ("dslib", [45]),
         "S05": ("own", [300]), "S06": ("own", [250])}
FINISHED_BY_TP = [8, 24, 40, 60, 90, 10_000]      # finished activities at each tracking period (the last: all)
RUNNING = 3


def _world(seed=0):
    """A plan table with both sources, and tracking periods for the DSLIB projects. Nothing here is real."""
    rng = np.random.default_rng(seed)
    plans, snaps, pid = [], [], 0
    for family, (source, sizes) in WORLD.items():
        for n in sizes:
            succ = rng.poisson(1.5, n).astype(float)
            z = 1.2 * (succ - 1.5) + rng.normal(0, 1.5, n)
            grew = (z > np.quantile(z, 0.7)).astype(float)
            p = pd.DataFrame({"project": f"{source}::p{pid:02d}", "source": source, "family": family,
                              "task_id": np.arange(n), "planned_duration_days": np.round(rng.gamma(2, 5, n)) + 1,
                              "rel_position": np.sort(rng.random(n)), "n_pred": rng.poisson(1.5, n).astype(float),
                              "n_succ": succ, "upstream_cnt": rng.poisson(8, n).astype(float),
                              "downstream_cnt": succ * 3 + rng.poisson(2, n), "labelled": True, "grew": grew,
                              "planned_wd": 10.0, "actual_wd": 10.0 + 5.0 * grew})
            plans.append(p)
            if source == "dslib":
                for tp, k in enumerate(FINISHED_BY_TP, start=1):
                    k = min(k, n)
                    status = np.where(np.arange(n) < k, "finished",
                                      np.where(np.arange(n) < k + RUNNING, "in_progress", "not_started"))
                    snaps.append(pd.DataFrame({"project": f"p{pid:02d}", "tp": tp, "status_date": f"2020-{tp:02d}-01",
                                               "task_id": np.arange(n), "status": status,
                                               "actual_duration_wd": np.where(status == "finished", p["actual_wd"], 0.0)}))
            pid += 1
    return pd.concat(plans, ignore_index=True), pd.concat(snaps, ignore_index=True)


@pytest.fixture()
def frozen(tmp_path):
    f = tmp_path / "frozen.json"
    f.write_text(json.dumps({"frozen": {"projects": ["dslib::never"]}}))
    return f


@pytest.fixture()
def world(frozen, monkeypatch):
    monkeypatch.setattr(M, "N_TREES", 15)
    plan, snap = _world()
    return plan, snap, C.summarise(plan, snap, frozen)


def _one_cut(plan, snap, cuts, frozen, which=0):
    """The pieces of one fixed cut, as run_project builds them."""
    cut = cuts["fixed_cuts"][which]
    labelled = E.labelled_rows(plan)
    rows = C.at_cuts(C.activities(plan, frozen), snap)
    base = E.base_rows(labelled, cut["family"])
    at_cut = E.project_at_cut(labelled, rows, cut["project"], cut["tp"])
    return cut, base, at_cut


# ---------------------------------------------------------------- the made-up world is what the tests assume
def test_the_made_up_world_has_fixed_and_later_cuts(world):
    _, _, cuts = world
    fixed = {c["project"]: c["tp"] for c in cuts["fixed_cuts"]}
    assert fixed == {"p00": 2, "p01": 2, "p02": 2, "p03": 2, "p04": 2}      # p05 has 45 activities: never eligible
    assert cuts["measured_cuts_per_project"] == {"p00": 1, "p01": 2, "p02": 4, "p03": 4, "p04": 4}
    assert all(c["finished"] == 24 and c["running"] == RUNNING for c in cuts["fixed_cuts"])


# ---------------------------------------------------------------- guards on the rows
def test_no_project_of_the_same_family_is_in_the_training_rows(world, frozen):
    plan, snap, cuts = world
    cut, base, at_cut = _one_cut(plan, snap, cuts, frozen)                  # p00, family S01 with p01 and p02
    assert cut["family"] == "S01" and set(base["family"]) == {"S02", "S03", "S04", "S05", "S06"}
    assert set(base["source"]) == {"dslib", "own"}                          # both sources, as in E3
    assert len(base) == cut["training_rows_other_families"] == 160 + 140 + 45 + 300 + 250
    own, tested = E.split_cut(at_cut)
    E.check_rows(base, own, tested, at_cut)
    labelled = E.labelled_rows(plan)
    with pytest.raises(AssertionError, match="a project of its family"):
        E.check_rows(labelled[labelled["project"] != at_cut["project"].iloc[0]], own, tested, at_cut)
    with pytest.raises(AssertionError, match="a project of its family"):
        E.check_rows(labelled, own, tested, at_cut)


def test_only_finished_activities_are_trained_on_and_only_not_started_ones_are_tested(world, frozen):
    plan, snap, cuts = world
    cut, base, at_cut = _one_cut(plan, snap, cuts, frozen)
    own, tested = E.split_cut(at_cut)
    assert (len(own), len(tested)) == (cut["finished"], cut["not_started"])
    assert len(own) + len(tested) + RUNNING == len(at_cut)                  # the running ones are in neither
    assert own["task_id"].max() < tested["task_id"].min()
    running = at_cut[at_cut["status"] == "in_progress"]
    with pytest.raises(AssertionError, match="not finished at the cut"):
        E.check_rows(base, pd.concat([own, running]), tested, at_cut)
    with pytest.raises(AssertionError, match="not finished at the cut"):
        E.check_rows(base, pd.concat([own, tested.head(1)]), tested.iloc[1:], at_cut)
    with pytest.raises(AssertionError, match="has started is in the tested set"):
        E.check_rows(base, own, pd.concat([tested, running]), at_cut)
    with pytest.raises(AssertionError, match="has started is in the tested set"):
        E.check_rows(base, own.iloc[1:], pd.concat([tested, own.head(1)]), at_cut)
    # the same activity on both sides, with a status that hides it from the two checks above
    with pytest.raises(AssertionError, match="both trained on and tested"):
        E.check_rows(base, pd.concat([own, tested.head(1).assign(status="finished")]), tested, at_cut)


def test_measure_cut_stops_when_a_running_activity_would_be_trained_on(world, frozen, monkeypatch):
    plan, snap, cuts = world
    cut, base, at_cut = _one_cut(plan, snap, cuts, frozen)
    monkeypatch.setattr(E, "split_cut", lambda a: (a[a["status"] != "not_started"], a[a["status"] == "not_started"]))
    with pytest.raises(AssertionError, match="not finished at the cut"):
        E.measure_cut(cut, base, at_cut, {}, SEEDS, frozen)


def test_the_two_models_are_trained_on_the_same_rows_except_the_added_ones(world, frozen, monkeypatch):
    plan, snap, cuts = world
    calls = []
    real = E.fit_model

    def recording(train, y, seed, frozen_file=E.FROZEN_FILE):
        calls.append((train.copy(), np.asarray(y).copy(), seed))
        return real(train, y, seed, frozen_file)

    monkeypatch.setattr(E, "fit_model", recording)
    name = "p03"                                                            # family S02, four measured cuts
    project_cuts = [c for c in cuts["measured_cuts"] if c["project"] == name]
    labelled = E.labelled_rows(plan)
    rows = C.at_cuts(C.activities(plan, frozen), snap)
    recs, _, _ = E.run_project(name, project_cuts, labelled, rows, SEEDS, frozen)
    base = E.base_rows(labelled, "S02")
    new_fits = [c for c in calls if len(c[0]) == len(base)]
    upd_fits = [c for c in calls if len(c[0]) > len(base)]
    assert len(new_fits) == len(SEEDS)                                      # the new model: once per seed, reused
    assert len(upd_fits) == len(SEEDS) * len(project_cuts)
    assert sorted(c[2] for c in new_fits) == SEEDS
    features = ["project", "task_id", *RAW_FEATURES, "grew"]
    for train, y, _ in new_fits:
        assert "dslib::p03" not in set(train["project"])
        pd.testing.assert_frame_equal(train[features].reset_index(drop=True), base[features].reset_index(drop=True))
    finished_at = {c["tp"]: c["finished"] for c in project_cuts}
    for train, y, _ in upd_fits:
        head, added = train.iloc[:len(base)], train.iloc[len(base):]
        pd.testing.assert_frame_equal(head[features].reset_index(drop=True), base[features].reset_index(drop=True))
        assert set(added["project"]) == {"dslib::p03"} and len(added) in finished_at.values()
        assert added["task_id"].tolist() == list(range(len(added)))         # the first k activities: the finished ones
        assert (y[len(base):] == added["grew"].to_numpy()).all()
    assert [r["training_rows_updating"] - r["training_rows_new"] for r in recs] == [24, 40, 60, 90]


def test_what_happens_after_the_cut_does_not_reach_any_score(world, frozen):
    """Flip the final label of every activity that is not finished at the cut: no score may move."""
    plan, snap, cuts = world
    cut, base, at_cut = _one_cut(plan, snap, cuts, frozen, which=3)
    new_models = {s: E.fit_model(base, base["grew"].astype(int).to_numpy(), s, frozen) for s in SEEDS}
    _, before = E.measure_cut(cut, base, at_cut, new_models, SEEDS, frozen)
    flipped = at_cut.copy()
    later = flipped["status"] != "finished"
    flipped.loc[later, "grew"] = 1.0 - flipped.loc[later, "grew"]
    flipped.loc[later, "actual_wd"] = 10.0 + 5.0 * flipped.loc[later, "grew"]
    rec, after = E.measure_cut(cut, base, flipped, new_models, SEEDS, frozen)
    np.testing.assert_array_equal(before["score_new_mean"].to_numpy(), after["score_new_mean"].to_numpy())
    np.testing.assert_array_equal(before["score_updating_mean"].to_numpy(), after["score_updating_mean"].to_numpy())
    assert (before["grew"].to_numpy() != after["grew"].to_numpy()).all()    # the labels did change
    assert not np.array_equal(before["score_new_mean"].to_numpy(), before["score_updating_mean"].to_numpy())


def test_the_label_of_a_finished_activity_is_the_one_recorded_at_the_cut(world, frozen):
    plan, snap, cuts = world
    cut = cuts["fixed_cuts"][0]
    proj = plan[plan["project"] == "dslib::p00"]
    grown = int(proj[(proj["task_id"] < cut["finished"]) & (proj["grew"] == 1)]["task_id"].iloc[0])
    # at the cut the tracking period still showed the planned duration for an activity that grew in the end
    snap.loc[(snap["project"] == "p00") & (snap["tp"] == cut["tp"]) & (snap["task_id"] == grown), "actual_duration_wd"] = 10.0
    with pytest.raises(AssertionError, match="label at the cut that differs from the final one"):
        E.run(plan, snap, cuts, seeds=SEEDS, frozen_file=frozen)


def test_the_script_stops_when_its_counts_differ_from_the_cuts_file(world, frozen):
    plan, snap, cuts = world
    for field in ("finished", "not_started_grew", "training_rows_other_families"):
        changed = json.loads(json.dumps(cuts))
        changed["measured_cuts"][0][field] += 1
        with pytest.raises(AssertionError, match="counts differ"):
            E.run(plan, snap, changed, seeds=SEEDS, frozen_file=frozen)


def test_a_frozen_project_stops_the_run(world, tmp_path):
    plan, snap, cuts = world
    f = tmp_path / "frozen_with_one.json"
    f.write_text(json.dumps({"frozen": {"projects": ["own::p06"]}}))        # a project that would only be trained on
    with pytest.raises(AssertionError, match="frozen"):
        E.run(plan, snap, cuts, seeds=SEEDS, frozen_file=f)
    with pytest.raises(AssertionError, match="frozen"):
        E.fit_model(E.labelled_rows(plan), E.labelled_rows(plan)["grew"].to_numpy(), 1, f)


def test_the_candidate_is_the_final_model_of_e3(tmp_path):
    E.check_candidate(OUT)                                                  # the committed file of E3
    assert E.candidate().id == E.CANDIDATE_ID and E.candidate().algo == "rf" and E.candidate().version == "A"
    assert dict(E.candidate().params) == {"min_samples_leaf": 20, "max_depth": 4}
    (tmp_path / M.MODEL_CHECKSUM_FILE).write_text(json.dumps({"candidate": "xgb|A|max_depth=2,min_child_weight=20"}))
    with pytest.raises(AssertionError, match="the plan entry of E4 names"):
        E.check_candidate(tmp_path)


def test_the_constants_are_the_ones_of_the_plan_entry():
    assert E.SEEDS == list(range(42, 52)) and E.MIN_SEEDS_ABOVE == 8 and E.MIN_PROJECTS == 3
    assert E.RULES == {"successors": "n_succ", "duration": "planned_duration_days"}


def test_every_fit_uses_its_own_seed(world, frozen):
    plan, _, _ = world
    base = E.base_rows(E.labelled_rows(plan), "S01")
    y = base["grew"].astype(int).to_numpy()
    a, a_again, b = (E.fit_model(base, y, s, frozen) for s in (1, 1, 2))
    assert a.random_state == 1 and b.random_state == 2 and a.n_estimators == 15 and a.class_weight is None
    np.testing.assert_array_equal(E.scores(a, base), E.scores(a_again, base))
    assert not np.array_equal(E.scores(a, base), E.scores(b, base))


# ---------------------------------------------------------------- one run from end to end
def test_one_run_from_end_to_end(world, frozen):
    plan, snap, cuts = world
    result, table, listing, acts = E.run(plan, snap, cuts, seeds=SEEDS, frozen_file=frozen)
    again, _, _, _ = E.run(plan, snap, cuts, seeds=SEEDS, frozen_file=frozen)
    assert json.dumps(E.rounded(result)) == json.dumps(E.rounded(again))    # the same run gives the same numbers
    per_cut = result["per_cut"]
    assert len(per_cut) == len(cuts["measured_cuts"]) == 15 and sum(r["fixed_cut"] for r in per_cut) == 5
    assert len(table) == 15 and "auc_new_by_seed" not in table.columns
    for r in per_cut:
        assert r["training_rows_updating"] == r["training_rows_new"] + r["finished"]
        assert len(r["auc_new_by_seed"]) == len(r["auc_updating_by_seed"]) == len(SEEDS) == r["seeds"]
        d = np.array(r["auc_updating_by_seed"]) - np.array(r["auc_new_by_seed"])     # paired by seed
        assert r["diff_mean"] == pytest.approx(d.mean()) and r["diff_min"] == pytest.approx(d.min())
        assert r["diff_max"] == pytest.approx(d.max()) and r["seeds_above_zero"] == int((d > 0).sum())
        assert r["auc_new"] == pytest.approx(np.mean(r["auc_new_by_seed"]))
        # the rule, recomputed here from the plan table alone
        p = plan[plan["project"] == "dslib::" + r["project"]]
        tested = p[p["task_id"] >= r["finished"] + RUNNING]
        assert (len(tested), int(tested["grew"].sum())) == (r["tested"], r["tested_grew"])
        assert r["auc_successors"] == pytest.approx(roc_auc_score(tested["grew"].astype(int), tested["n_succ"]))
        assert r["auc_duration"] == pytest.approx(roc_auc_score(tested["grew"].astype(int), tested["planned_duration_days"]))
    m = result["main"]
    assert (m["projects"], m["families"]) == (5, 3) and set(m["better"]) == {"p00", "p01", "p02", "p03", "p04"}
    assert m["median_each_family_once"]["units"] == 3
    assert result["later_cuts"]["cuts"] == 15 and result["later_cuts"]["later_cuts"] == 10
    assert set(result["later_cuts"]["per_project"]) == {"p01", "p02", "p03", "p04"}   # p00 has its fixed cut only
    # the list for the check by hand: every activity of the five projects at its fixed cut, scores for the tested ones
    assert set(listing["project"]) == {f"dslib::p0{i}" for i in range(5)} and len(listing) == 70 + 80 + 150 + 160 + 140
    assert listing["score_new_mean"].notna().sum() == sum(r["tested"] for r in per_cut if r["fixed_cut"])
    assert listing.loc[listing["status"] != "not_started", "score_updating_mean"].isna().all()


def test_write_and_read_back(world, frozen, tmp_path):
    plan, snap, cuts = world
    result, table, listing, _ = E.run(plan, snap, cuts, seeds=SEEDS, frozen_file=frozen)
    E.write(result, table, listing, tmp_path)
    back = json.loads((tmp_path / E.RESULTS_FILE).read_text())
    assert back["candidate"] == E.CANDIDATE_ID and back["seeds"] == SEEDS and back["weights"] == "none"
    assert len(pd.read_csv(tmp_path / E.PER_CUT_FILE)) == 15 and (tmp_path / E.ACTIVITIES_FILE).exists()


# ---------------------------------------------------------------- reading rules, on numbers written by hand
def _rec(project, family, diff, seeds_above, tp=1, new=0.55, succ=0.52, **more):
    return {"project": project, "family": family, "tp": tp, "diff_mean": diff, "seeds_above_zero": seeds_above,
            "seeds": 10, "auc_new": new, "auc_updating": new + diff, "auc_successors": succ, "auc_duration": 0.5,
            "tested": 40, "tested_grew": 10, **more}


def test_better_in_a_project_needs_the_mean_and_eight_of_the_ten_seeds():
    assert E.better(_rec("a", "F1", 0.01, 8)) and E.better(_rec("a", "F1", 0.0001, 10))
    assert not E.better(_rec("a", "F1", 0.01, 7))                           # the mean is up, the seeds disagree
    assert not E.better(_rec("a", "F1", -0.001, 9))                         # nine small gains, one large loss
    assert not E.better(_rec("a", "F1", 0.0, 0))                            # no difference at all is not "better"


def test_main_reading_rule_three_of_five():
    recs = [_rec("a", "F1", 0.02, 9), _rec("b", "F2", 0.01, 8), _rec("c", "F2", 0.03, 10),
            _rec("d", "F2", -0.01, 2), _rec("e", "F3", 0.02, 7)]
    m = E.summarise_main(recs)
    assert m["better"] == {"a": True, "b": True, "c": True, "d": False, "e": False} and m["better_in"] == 3
    assert m["reading"] == "a sign that the project's history may help" and not m["better_projects_are_one_family"]
    assert m["median"]["diff_mean"] == pytest.approx(0.02)
    # each family once: F1 0.02; F2 the median of 0.01, 0.03, -0.01 = 0.01; F3 0.02 -> median 0.02
    assert m["median_each_family_once"] == pytest.approx({"units": 3, "auc_new": 0.55, "auc_updating": 0.57,
                                                          "diff_mean": 0.02, "auc_successors": 0.52, "auc_duration": 0.5})
    assert m["above_the_successors_rule"] == {"new": 5, "updating": 5}
    recs[0] = _rec("a", "F1", 0.02, 7)
    m = E.summarise_main(recs)
    assert m["better_in"] == 2 and m["reading"] == "no improvement in these data"


def test_main_reading_says_when_the_better_projects_are_one_family():
    recs = [_rec("a", "F1", -0.04, 1), _rec("b", "F2", 0.01, 8), _rec("c", "F2", 0.03, 10),
            _rec("d", "F2", 0.01, 9), _rec("e", "F3", 0.0, 5, new=0.50, succ=0.52)]
    m = E.summarise_main(recs)
    assert m["better_in"] == 3 and m["better_projects_are_one_family"]
    # the rule is at 0.52. a: 0.55 falls to 0.51 with the update; e: 0.50 both ways; b, c, d stay above
    assert m["above_the_successors_rule"] == {"new": 4, "updating": 3}


def test_later_cuts_rule_needs_every_project():
    fixed = {("a", 1), ("b", 1), ("c", 1), ("d", 1)}
    cuts = [_rec("a", "F1", 0.00, 5, tp=1), _rec("a", "F1", 0.01, 6, tp=2), _rec("a", "F1", 0.03, 9, tp=3),
            _rec("b", "F2", 0.01, 8, tp=1), _rec("b", "F2", 0.02, 10, tp=2),
            _rec("c", "F3", -0.01, 3, tp=1), _rec("c", "F3", 0.005, 8, tp=4),
            _rec("d", "F4", 0.05, 10, tp=1)]                                # d has no later cut: it takes no part
    later = E.summarise_later(cuts, fixed)
    assert set(later["per_project"]) == {"a", "b", "c"} and all(v["holds"] for v in later["per_project"].values())
    assert later["per_project"]["a"]["last_tp"] == 3 and later["per_project"]["a"]["diff_at_last_cut"] == 0.03
    assert later["reading"] == "a sign worth checking in future with more data"
    assert (later["cuts"], later["later_cuts"]) == (8, 4)
    cuts[4] = _rec("b", "F2", 0.008, 10, tp=2)                              # above zero, but smaller than at the fixed cut
    later = E.summarise_later(cuts, fixed)
    assert not later["per_project"]["b"]["holds"] and later["reading"] == "no pattern"
    cuts[4] = _rec("b", "F2", 0.02, 7, tp=2)                                # larger, but only 7 of the 10 seeds
    assert E.summarise_later(cuts, fixed)["reading"] == "no pattern"
    assert E.summarise_later([_rec("d", "F4", 0.05, 10, tp=1)], {("d", 1)})["reading"] == "no pattern"


def test_later_cuts_stop_if_the_first_measured_cut_is_not_the_fixed_one():
    with pytest.raises(AssertionError, match="not its fixed cut"):
        E.summarise_later([_rec("a", "F1", 0.0, 5, tp=1), _rec("a", "F1", 0.01, 9, tp=2)], {("a", 2)})


def test_main_on_made_up_files(world, tmp_path, monkeypatch, capsys):
    """The command line from end to end: the files are read from the output folder and three files are written."""
    plan, snap, cuts = world
    plan.to_csv(tmp_path / E.PLAN_FILE, index=False)
    snap.to_csv(tmp_path / C.SNAPSHOT_FILE, index=False)
    (tmp_path / C.OUTPUT_FILE).write_text(json.dumps(cuts))
    (tmp_path / M.MODEL_CHECKSUM_FILE).write_text(json.dumps({"candidate": E.CANDIDATE_ID}))
    monkeypatch.setattr(E, "OUT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["e4_asof.py", "--jobs", "1", "--data", str(tmp_path), "--write-to", str(tmp_path)])
    assert E.main() == 0
    printed = capsys.readouterr().out
    assert printed.count("seeds above zero") == 5 and '"reading"' in printed
    back = json.loads((tmp_path / E.RESULTS_FILE).read_text())
    assert back["seeds"] == E.SEEDS and len(back["per_cut"]) == 15
    assert all(r["seeds"] == 10 for r in back["per_cut"])
