"""E4, before any model: the time cuts of the development DSLIB projects, and which of them E4 measures.

E4 (advisor item 2) asks whether, on a running project, a model that also sees the project's own
finished activities ranks the activities that have not started yet better than a model that never
saw the project. This script fixes, from counts only, where that can be measured. No model is
fitted and no model result is read. The frozen projects are not read.

A time cut is one tracking period of a project, other than its last one. At a cut every activity
is finished, running or not started, as the tracking period records it.

  eligible cut    its not-started activities meet the rule of D1 for a within-project AUC
                  (at least 30 activities and at least 5 in each class of `grew`)
  measured cut    an eligible cut with at least MIN_FINISHED finished activities
  fixed cut       the first measured cut of a project; the main result of E4 rests on these
  later cuts      the other measured cuts; description only (plan entry of 20.12.2026)

Also written, because the plan entry quotes them:
  - how many labelled development activities of other families each "new project" model is
    trained on, and what share of the training rows the project's own finished activities are;
  - a check that the duration of a finished activity, as recorded at the cut, equals its final
    duration, so that its label was known at the cut.

Inputs:  outputs/e3_plan_dev.csv (python src/e3_dataset.py; not in git),
         outputs/dslib_snapshots.csv (the DSLIB ETL; not in git).
Output:  outputs/e4_cuts.json (committed).     Run:  python src/e4_cuts.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from e3_dataset import PLAN_FILE, eligible_binary  # noqa: E402
from frozen import FROZEN_FILE, assert_no_frozen  # noqa: E402

OUT = HERE.parent / "outputs"
SNAPSHOT_FILE = "dslib_snapshots.csv"
OUTPUT_FILE = "e4_cuts.json"
EXCLUDED = ["C2013-12"]          # its tracking periods look rebuilt afterwards (check of 17.11.2026)
MIN_FINISHED = 20                # decision 3 of the plan entry; chosen from the counts below
THRESHOLDS = [10, 20, 30]        # the alternatives that were counted before the choice
STATUSES = ["finished", "in_progress", "not_started"]


def short(project: str) -> str:
    """'dslib::C2013-06' -> 'C2013-06' (the snapshot file uses the short name)."""
    return project.split("::", 1)[-1]


# ---------------------------------------------------------------- the activities at every cut
def activities(plan: pd.DataFrame, frozen_file: Path = FROZEN_FILE) -> pd.DataFrame:
    """The labelled DSLIB development activities of the plan table, without the excluded projects."""
    assert_no_frozen(plan, "e4_cuts", frozen_file)
    a = plan[(plan["source"] == "dslib") & plan["labelled"].astype(bool)].copy()
    a["name"] = a["project"].map(short)
    return a[~a["name"].isin(EXCLUDED)]


def at_cuts(acts: pd.DataFrame, snap: pd.DataFrame) -> pd.DataFrame:
    """One row per project x cut x activity: the status at the cut next to the final label.

    The last tracking period of a project is not a cut: nothing happens after it."""
    unknown = sorted(set(snap["status"]) - set(STATUSES))
    if unknown:
        raise ValueError(f"unknown status in the snapshot file: {unknown}")
    cols = ["name", "project", "family", "task_id", "grew", "planned_wd", "actual_wd", "n_succ"]
    m = snap.merge(acts[cols], left_on=["project", "task_id"], right_on=["name", "task_id"],
                   suffixes=("_snap", ""))
    return m[m["tp"] < m.groupby("name")["tp"].transform("max")]


def cut_table(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per project x cut: how many activities are in each state and how many of them grew."""
    out = []
    for (name, tp), g in rows.groupby(["name", "tp"], sort=True):
        fin, run, ns = (g[g["status"] == s] for s in STATUSES)
        out.append({"project": name, "family": g["family"].iloc[0], "tp": int(tp),
                    "status_date": str(g["status_date"].iloc[0])[:10], "activities": len(g),
                    "finished": len(fin), "finished_grew": int(fin["grew"].sum()),
                    "running": len(run), "running_grew": int(run["grew"].sum()),
                    "not_started": len(ns), "not_started_grew": int(ns["grew"].sum()),
                    "successor_values_among_not_started": int(ns["n_succ"].nunique()),
                    "eligible": bool(eligible_binary(ns["grew"])),
                    "eligible_if_running_were_tested": bool(eligible_binary(g.loc[g["status"] != "finished", "grew"]))})
    return pd.DataFrame(out)


def measured_cuts(cuts: pd.DataFrame, min_finished: int = MIN_FINISHED) -> pd.DataFrame:
    """The eligible cuts with at least `min_finished` finished activities, in time order."""
    m = cuts[cuts["eligible"] & (cuts["finished"] >= min_finished)]
    return m.sort_values(["project", "tp"]).reset_index(drop=True)


def fixed_cuts(cuts: pd.DataFrame, min_finished: int = MIN_FINISHED) -> pd.DataFrame:
    """Per project, the first measured cut. A project without one is not in the table."""
    return measured_cuts(cuts, min_finished).groupby("project", sort=True).head(1).reset_index(drop=True)


# ---------------------------------------------------------------- what the plan entry quotes
def training_rows(plan: pd.DataFrame, family: str) -> int:
    """Labelled development activities of the other families, both sources: the "new project" model's rows."""
    return int((plan["labelled"].astype(bool) & (plan["family"] != family)).sum())


def label_known_at_cut(rows: pd.DataFrame, measured: pd.DataFrame) -> dict:
    """For the finished activities at the measured cuts: is the duration recorded there the final one?"""
    keys = measured[["project", "tp"]].rename(columns={"project": "name"})
    f = rows.merge(keys, on=["name", "tp"])
    f = f[f["status"] == "finished"]
    same_duration = np.isclose(f["actual_duration_wd"], f["actual_wd"])
    label_at_cut = (f["actual_duration_wd"] > f["planned_wd"] + 1e-9).astype(int)
    return {"finished_rows": int(len(f)),
            "duration_differs_from_final": int((~same_duration).sum()),
            "label_differs_from_final": int((label_at_cut != f["grew"].astype(int)).sum())}


def summarise(plan: pd.DataFrame, snap: pd.DataFrame, frozen_file: Path = FROZEN_FILE) -> dict:
    acts = activities(plan, frozen_file)
    rows = at_cuts(acts, snap)
    cuts = cut_table(rows)
    el = cuts[cuts["eligible"]]
    measured, fixed = measured_cuts(cuts), fixed_cuts(cuts)

    def with_share(t: pd.DataFrame) -> list[dict]:
        t = t.drop(columns=["eligible", "eligible_if_running_were_tested"]).copy()
        t["training_rows_other_families"] = [training_rows(plan, f) for f in t["family"]]
        t["share_of_training_rows"] = (t["finished"] / (t["training_rows_other_families"] + t["finished"])).round(6)
        return t.to_dict("records")

    by_threshold = {}
    for k in THRESHOLDS:
        fx = fixed_cuts(cuts, k)
        by_threshold[str(k)] = {"projects": int(len(fx)), "families": int(fx["family"].nunique()),
                                "which": fx["project"].tolist()}
    not_finished = cuts[cuts["eligible_if_running_were_tested"]]
    return {
        "what": "E4 time cuts from counts only; no model is fitted and no frozen project is read",
        "excluded_projects": EXCLUDED,
        "min_finished": MIN_FINISHED,
        "projects": int(acts["name"].nunique()),
        "activities": int(len(acts)),
        "cuts": int(len(cuts)),
        "eligible_cuts": {"cuts": int(len(el)), "projects": int(el["project"].nunique()),
                          "families": int(el["family"].nunique()),
                          "per_project": {p: int(n) for p, n in el.groupby("project").size().items()},
                          "median_share_running": round(float((el["running"] / el["activities"]).median()), 4)},
        "eligible_cuts_if_running_were_tested": {"cuts": int(len(not_finished)),
                                                 "projects": int(not_finished["project"].nunique())},
        "fixed_cut_by_threshold": by_threshold,
        "fixed_cuts": with_share(fixed),
        "measured_cuts": with_share(measured),
        "measured_cuts_per_project": {p: int(n) for p, n in measured.groupby("project").size().items()},
        "label_known_at_cut": label_known_at_cut(rows, measured),
    }


def run(out_dir: Path = OUT) -> dict:
    return summarise(pd.read_csv(out_dir / PLAN_FILE), pd.read_csv(out_dir / SNAPSHOT_FILE))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, default=OUT, help="folder with the two input files")
    ap.add_argument("--no-write", action="store_true", help="print only, do not write the output file")
    a = ap.parse_args()
    res = run(a.data)
    if not a.no_write:
        (OUT / OUTPUT_FILE).write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    e = res["eligible_cuts"]
    print(f"projects: {res['projects']}  cuts: {res['cuts']}  eligible: {e['cuts']} in {e['projects']} projects, "
          f"{e['families']} families")
    for k, v in res["fixed_cut_by_threshold"].items():
        print(f"at least {k} finished: {v['projects']} projects, {v['families']} families")
    for c in res["fixed_cuts"]:
        print(f"fixed cut  {c['project']} {c['family']} TP{c['tp']} {c['status_date']}  finished {c['finished']} "
              f"({c['finished_grew']})  running {c['running']} ({c['running_grew']})  not started "
              f"{c['not_started']} ({c['not_started_grew']})  share {100 * c['share_of_training_rows']:.2f}%")
    print(f"measured cuts: {len(res['measured_cuts'])} {res['measured_cuts_per_project']}")
    print(f"label known at the cut: {res['label_known_at_cut']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
