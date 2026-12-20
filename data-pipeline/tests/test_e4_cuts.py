"""e4_cuts: the time cuts, which of them are measured, and the guards; made-up projects only."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import e4_cuts as C  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs"


def _plan(name, n, grew, family="S00", source="dslib", labelled=None, planned=10.0):
    """n activities of one project; `grew` is the final label, the final duration follows from it."""
    grew = np.asarray(grew, dtype=float)
    return pd.DataFrame({"project": f"{source}::{name}", "source": source, "family": family, "task_id": np.arange(n),
                         "labelled": np.ones(n, bool) if labelled is None else np.asarray(labelled, bool),
                         "grew": grew, "planned_wd": planned, "actual_wd": planned + 5.0 * grew,
                         "n_succ": np.arange(n) % 4})


def _snap(plan, finished_by_tp, running_by_tp=None):
    """One tracking period per entry: the first k activities are finished, the next r are running."""
    name = plan["project"].iloc[0].split("::")[1]
    running_by_tp = running_by_tp or [0] * len(finished_by_tp)
    rows = []
    for tp, (k, r) in enumerate(zip(finished_by_tp, running_by_tp), start=1):
        for i, (task, final) in enumerate(zip(plan["task_id"], plan["actual_wd"])):
            status = "finished" if i < k else "in_progress" if i < k + r else "not_started"
            rows.append({"project": name, "tp": tp, "status_date": f"2020-{tp:02d}-01 17:00:00", "task_id": task,
                         "status": status, "actual_duration_wd": final if status == "finished" else 0.0})
    return pd.DataFrame(rows)


def _frozen(tmp_path, projects=()):
    f = tmp_path / "frozen.json"
    f.write_text(json.dumps({"frozen": {"projects": list(projects)}}))
    return f


def _cuts(plan, snap, tmp_path):
    return C.cut_table(C.at_cuts(C.activities(plan, _frozen(tmp_path)), snap))


def test_the_last_tracking_period_is_not_a_cut_and_the_counts_are_per_state(tmp_path):
    # 60 activities; every third one grew. TP1: 6 finished, 2 running. TP2: 30 finished. TP3 is the last.
    plan = _plan("one", 60, [1, 0, 0] * 20)
    cuts = _cuts(plan, _snap(plan, [6, 30, 60], [2, 0, 0]), tmp_path)
    assert cuts["tp"].tolist() == [1, 2]
    a = cuts.iloc[0]
    assert (a["finished"], a["finished_grew"]) == (6, 2)             # activities 0..5: 0 and 3 grew
    assert (a["running"], a["running_grew"]) == (2, 1)               # activities 6 and 7: 6 grew
    assert (a["not_started"], a["not_started_grew"]) == (52, 17)     # 20 grew in all, 3 of them above
    assert a["status_date"] == "2020-01-01" and a["activities"] == 60
    assert a["successor_values_among_not_started"] == 4              # the made-up plans use 0, 1, 2, 3 successors


def test_eligibility_is_judged_on_the_not_started_activities_only(tmp_path):
    # after TP1, 29 activities have not started (too few) and 6 are running: eligible only if running were tested
    plan = _plan("one", 45, [1, 0, 0] * 15)
    cuts = _cuts(plan, _snap(plan, [10, 45], [6, 0]), tmp_path)
    assert cuts["not_started"].tolist() == [29]
    assert not cuts["eligible"].iloc[0] and cuts["eligible_if_running_were_tested"].iloc[0]
    # enough activities, but only 4 of the not-started ones grew: not eligible either
    plan = _plan("two", 60, [1, 1, 1, 1] + [0] * 16 + [1, 1, 1, 1] + [0] * 36)
    cuts = _cuts(plan, _snap(plan, [20, 60]), tmp_path)
    assert (cuts["not_started"].iloc[0], cuts["not_started_grew"].iloc[0]) == (40, 4)
    assert not cuts["eligible"].iloc[0]


def test_the_fixed_cut_is_the_first_eligible_cut_with_enough_finished_activities(tmp_path):
    big = _plan("big", 120, [1, 0, 0] * 40, family="S01")
    small = _plan("small", 40, [1, 0] * 20, family="S02")           # never 20 finished with 30 still to start
    late = _plan("late", 60, [0] * 30 + [1, 0, 0] * 10, family="S03")
    plan = pd.concat([big, small, late], ignore_index=True)
    snap = pd.concat([_snap(big, [10, 19, 25, 60, 100, 120]),
                      _snap(small, [5, 12, 40]),
                      _snap(late, [20, 35, 60])], ignore_index=True)   # at 35 finished only 25 are left
    cuts = _cuts(plan, snap, tmp_path)
    fixed = C.fixed_cuts(cuts, 20)
    assert fixed[["project", "tp", "finished"]].values.tolist() == [["big", 3, 25], ["late", 1, 20]]
    measured = C.measured_cuts(cuts, 20)
    assert measured.groupby("project").size().to_dict() == {"big": 2, "late": 1}    # big: TP3 and TP4; TP5 leaves 20
    assert C.fixed_cuts(cuts, 10)["project"].tolist() == ["big", "late"]            # small: 12 finished, 28 left
    assert C.fixed_cuts(cuts, 30)[["project", "tp"]].values.tolist() == [["big", 4]]


def test_a_duration_that_changed_after_the_cut_is_reported(tmp_path):
    plan = _plan("one", 90, [1, 0, 0] * 30)
    snap = _snap(plan, [30, 90])
    rows = C.at_cuts(C.activities(plan, _frozen(tmp_path)), snap)
    measured = C.measured_cuts(C.cut_table(rows), 20)
    assert C.label_known_at_cut(rows, measured) == {"finished_rows": 30, "duration_differs_from_final": 0,
                                                    "label_differs_from_final": 0}
    # activity 0 grew in the end (15 days against 10 planned) but the cut still showed 10 days: its label was not known
    snap.loc[(snap["tp"] == 1) & (snap["task_id"] == 0), "actual_duration_wd"] = 10.0
    # activity 3 grew and its duration was recorded longer at the cut than in the end: the label is the same
    snap.loc[(snap["tp"] == 1) & (snap["task_id"] == 3), "actual_duration_wd"] = 16.0
    rows = C.at_cuts(C.activities(plan, _frozen(tmp_path)), snap)
    assert C.label_known_at_cut(rows, measured) == {"finished_rows": 30, "duration_differs_from_final": 2,
                                                    "label_differs_from_final": 1}


def test_excluded_unlabelled_and_other_source_rows_are_left_out(tmp_path):
    kept = _plan("kept", 40, [1, 0] * 20, family="S01", labelled=[True] * 38 + [False] * 2)
    excluded = _plan(C.EXCLUDED[0], 40, [1, 0] * 20, family="S02")
    own = _plan("site", 40, [1, 0] * 20, family="S03", source="own")
    acts = C.activities(pd.concat([kept, excluded, own], ignore_index=True), _frozen(tmp_path))
    assert set(acts["name"]) == {"kept"} and len(acts) == 38


def test_a_frozen_project_stops_the_script(tmp_path):
    plan = _plan("secret", 40, [1, 0] * 20)
    with pytest.raises(AssertionError, match="frozen"):
        C.activities(plan, _frozen(tmp_path, ["dslib::secret"]))


def test_an_unknown_status_stops_the_script(tmp_path):
    plan = _plan("one", 40, [1, 0] * 20)
    snap = _snap(plan, [10, 40])
    snap.loc[0, "status"] = "paused"
    with pytest.raises(ValueError, match="unknown status"):
        C.at_cuts(C.activities(plan, _frozen(tmp_path)), snap)


def test_training_rows_are_the_labelled_activities_of_the_other_families_in_both_sources():
    plan = pd.concat([_plan("a", 50, [0] * 50, family="S01"),
                      _plan("b", 30, [0] * 30, family="S01"),                       # same family: stays out
                      _plan("c", 40, [0] * 40, family="S02", labelled=[True] * 35 + [False] * 5),
                      _plan("site", 100, [0] * 100, family="S03", source="own")], ignore_index=True)
    assert C.training_rows(plan, "S01") == 135
    assert C.training_rows(plan, "S03") == 115


def test_summary_on_made_up_projects(tmp_path):
    big = _plan("big", 120, [1, 0, 0] * 40, family="S01")
    other = _plan("other", 80, [0] * 80, family="S02")
    plan = pd.concat([big, other], ignore_index=True)
    snap = pd.concat([_snap(big, [25, 60, 120], [5, 0, 0]), _snap(other, [10, 80])], ignore_index=True)
    s = C.summarise(plan, snap, _frozen(tmp_path))
    assert (s["projects"], s["activities"], s["cuts"]) == (2, 200, 3)
    assert s["eligible_cuts"]["per_project"] == {"big": 2}
    assert s["measured_cuts_per_project"] == {"big": 2}
    first = s["fixed_cuts"][0]
    assert (first["project"], first["tp"], first["finished"], first["running"], first["not_started"]) == ("big", 1, 25, 5, 90)
    assert first["training_rows_other_families"] == 80
    assert first["share_of_training_rows"] == pytest.approx(25 / 105, abs=1e-6)
    assert s["label_known_at_cut"]["finished_rows"] == 85


def test_the_committed_output_names_the_cuts_of_the_plan_entry():
    """The plan entry of 20.12.2026 lists these cuts. If the output changes, the entry must be amended first."""
    s = json.loads((OUT / C.OUTPUT_FILE).read_text())
    assert s["min_finished"] == 20 and s["excluded_projects"] == ["C2013-12"]
    assert [(c["project"], c["tp"]) for c in s["fixed_cuts"]] == [
        ("C2013-06", 6), ("C2015-04", 3), ("C2015-05", 2), ("C2015-06", 2), ("C2015-29", 3)]
    assert s["measured_cuts_per_project"] == {"C2013-06": 10, "C2015-04": 1, "C2015-05": 1, "C2015-06": 5, "C2015-29": 3}
    assert s["label_known_at_cut"]["duration_differs_from_final"] == 0
