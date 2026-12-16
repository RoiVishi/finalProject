"""E3 data: the plans of the development projects as one table. No model is trained here.

Why a new table. corpus_v4.csv holds the labelled activities only. E3 needs more than that:
  - version B of the features is a percentile inside the project over ALL the work activities of the
    plan with a planned duration above zero, labelled or not (plan entry of 2.12.2026, section 3);
  - the bands the platform shows are set by rank over the whole plan (section 9);
  - sensitivity S2 adds the BHD activities that were still running and had already passed their
    planned duration, which are not in the corpus (decision D2);
  - sensitivity S1 and the C-index need the working-day durations (decision D1).

One row per work activity with a planned duration above zero, in the 32 development projects:
  project, source, family, task_id
  the six features (as in corpus v4) and pct_<feature> for five of them (e3_features.py)
  proj_n_tasks, proj_span_days      only for the "project features only" baseline
  labelled      the row is in corpus v4 (a completed activity with all four dates)
  grew          the label of corpus v4; empty when not labelled
  tol           tolerance label: overrun of more than 20% and at least 2 working days (S1)
  ratio         actual / planned duration in working days (C-index)
  grew_s2       grew, and 1 for a running overrun (S2)
  running_overrun

The frozen projects are never read into this table: the list of projects comes from the
"development" block of outputs/frozen_test_set.json, and the result is checked with assert_no_frozen.

Checks made on every run (the script fails if one does not hold):
  - the labelled rows are exactly the development rows of corpus v4, with the same six features and
    the same label;
  - the eligibility of every project under the tolerance label and under the ratio is the one
    written in outputs/e2c_eligibility.json (E2c), which was computed by other code.

Inputs (none in git): outputs/corpus_v4.csv, outputs/labeled_tasks.csv, outputs/dslib_labeled_tasks.csv,
the raw BHD tables in data_bhd/. Committed inputs: frozen_test_set.json, project_families.json,
e2c_eligibility.json.
Outputs: outputs/e3_plan_dev.csv (not in git) and outputs/e3_dataset_summary.json (committed).

Run:  python src/e3_dataset.py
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
from buildings import dslib_buildings  # noqa: E402
from e2_data_audit import WORK_TYPES, read_bhd  # noqa: E402
from e2b_followups import tolerance_label  # noqa: E402
from e3_features import RAW_FEATURES, add_relative_features  # noqa: E402
from frozen import FROZEN_FILE, assert_no_frozen  # noqa: E402
from p6_calendar import load_calendars, working_days  # noqa: E402

OUT = HERE.parent / "outputs"
RAW_BHD = HERE.parent / "data_bhd" / "Buildings Data"
PLAN_FILE = "e3_plan_dev.csv"
SUMMARY_FILE = "e3_dataset_summary.json"
PROJECT_FEATURES = ["proj_n_tasks", "proj_span_days"]
MIN_ACTIVITIES, MIN_CLASS = 30, 5                       # eligibility for a within-project AUC (D1, decision 4)
MIN_PAIRS = MIN_CLASS * (MIN_ACTIVITIES - MIN_CLASS)    # 125: eligibility for the C-index (D1, decision 3)


# ---------------------------------------------------------------- eligibility (pure)
def eligible_binary(y: pd.Series) -> bool:
    """>= 30 labelled activities and >= 5 in each class."""
    y = pd.Series(y).dropna()
    pos = int(y.sum())
    return bool(len(y) >= MIN_ACTIVITIES and min(pos, len(y) - pos) >= MIN_CLASS)


def comparable_pairs(values: pd.Series) -> int:
    """Pairs of activities with different values = all pairs minus the pairs tied on the value."""
    v = pd.Series(values).dropna()
    n = len(v)
    return n * (n - 1) // 2 - int(sum(c * (c - 1) // 2 for c in v.value_counts()))


def eligible_ratio(r: pd.Series) -> bool:
    """>= 30 activities with a ratio and >= 125 comparable pairs (rule B of E2c)."""
    r = pd.Series(r).dropna()
    return bool(len(r) >= MIN_ACTIVITIES and comparable_pairs(r) >= MIN_PAIRS)


# ---------------------------------------------------------------- the two sources
def development_projects(frozen_file: Path = FROZEN_FILE) -> list[str]:
    dev = json.loads(Path(frozen_file).read_text())["development"]
    return sorted(dev["dslib"]["projects"]) + sorted(dev["bhd_projects"])


def bhd_plan(project: str, etl: pd.DataFrame, raw_dir: Path) -> pd.DataFrame:
    """Work activities with planned hours > 0 of one BHD project. `etl` is outputs/labeled_tasks.csv."""
    name = project.removeprefix("own::")
    b = read_bhd(name, raw_dir)
    work = b[b["task_type"].isin(WORK_TYPES) & (b["planned_hr"] > 0)]
    feats = etl.loc[etl["project"] == name, ["task_id", *RAW_FEATURES, *PROJECT_FEATURES]]
    m = work.merge(feats, on="task_id", how="left", validate="one_to_one", suffixes=("_raw", ""))
    if m[RAW_FEATURES].isna().any().any():
        raise AssertionError(f"{project}: a plan activity has no features in labeled_tasks.csv")
    if not np.allclose(m["rel_position"], m["rel_position_raw"]):
        raise AssertionError(f"{project}: rel_position differs between the ETL and the raw table")
    cals = load_calendars(Path(raw_dir) / name / "CALENDAR.csv")
    planned_wd = working_days(m["target_start_date"], m["target_end_date"], m["clndr_id"], cals)
    actual_wd = working_days(m["act_start_date"], m["act_end_date"], m["clndr_id"], cals)
    out = m[["task_id", *RAW_FEATURES, *PROJECT_FEATURES]].copy()
    out.insert(0, "source", "own")
    out.insert(0, "project", project)
    out["grew"] = m["grew"]
    out["planned_wd"], out["actual_wd"] = planned_wd, actual_wd
    out["running_overrun"] = m["running_overrun_known"].astype(bool)
    return out


def dslib_plan(projects: list[str], ds: pd.DataFrame) -> pd.DataFrame:
    """Leaf activities with planned working days > 0. `ds` is outputs/dslib_labeled_tasks.csv."""
    d = dslib_buildings(ds).copy()
    d["project"] = "dslib::" + d["project"].astype(str)
    d = d[d["project"].isin(projects) & (d["planned_duration_wd"] > 0)]
    out = d[["project", "task_id", *RAW_FEATURES, *PROJECT_FEATURES, "grew"]].copy()
    out.insert(1, "source", "dslib")
    out["planned_wd"], out["actual_wd"] = d["planned_duration_wd"], d["actual_duration_wd"]
    out["running_overrun"] = False
    return out


def add_labels(plan: pd.DataFrame) -> pd.DataFrame:
    """tol, ratio and grew_s2, defined as in E2c and D2."""
    p = plan.copy()
    p["labelled"] = p["grew"].notna()
    if (p["labelled"] & p["running_overrun"]).any():
        raise AssertionError("an activity is both completed and running")
    ok = p["labelled"] & (p["planned_wd"] > 0) & p["actual_wd"].notna()
    p["tol"] = tolerance_label(p["actual_wd"], p["planned_wd"]).where(ok)
    p["ratio"] = (p["actual_wd"] / p["planned_wd"]).where(ok)
    p["grew_s2"] = p["grew"].where(~p["running_overrun"], 1.0)
    return p


def build(out_dir: Path = OUT, raw_dir: Path = RAW_BHD, frozen_file: Path = FROZEN_FILE) -> pd.DataFrame:
    out_dir = Path(out_dir)
    projects = development_projects(frozen_file)
    fam = json.loads((OUT / "project_families.json").read_text())
    etl = pd.read_csv(out_dir / "labeled_tasks.csv", low_memory=False)
    ds = pd.read_csv(out_dir / "dslib_labeled_tasks.csv", low_memory=False)
    own = [bhd_plan(p, etl, raw_dir) for p in projects if p.startswith("own::")]
    plan = pd.concat([dslib_plan([p for p in projects if p.startswith("dslib::")], ds), *own], ignore_index=True)
    plan = add_labels(plan)
    plan.insert(2, "family", plan["project"].map(fam))
    plan = add_relative_features(plan)
    plan = plan.sort_values(["project", "task_id"], kind="stable").reset_index(drop=True)
    assert_no_frozen(plan, "the E3 plan table", frozen_file)
    if set(plan["project"]) != set(projects) or plan["family"].isna().any():
        raise AssertionError("the plan table must hold every development project, each with a family")
    return plan


# ---------------------------------------------------------------- checks and summary
def check_against_corpus(plan: pd.DataFrame, corpus: pd.DataFrame, frozen_file: Path = FROZEN_FILE) -> dict:
    """The labelled rows must be the development rows of corpus v4: same keys, features and label."""
    dev = corpus[corpus["project"].isin(set(plan["project"]))]
    lab = plan[plan["labelled"]]
    m = dev.merge(lab, on=["project", "task_id"], how="outer", suffixes=("_v4", ""), indicator=True, validate="one_to_one")
    if not (m["_merge"] == "both").all():
        raise AssertionError(f"labelled rows differ from corpus v4: {m['_merge'].value_counts().to_dict()}")
    for f in [*RAW_FEATURES, "grew"]:
        if not np.allclose(m[f + "_v4"].astype(float), m[f].astype(float)):
            raise AssertionError(f"{f} differs between the plan table and corpus v4")
    return {"labelled_rows": int(len(lab)), "corpus_v4_development_rows": int(len(dev)),
            "same_keys_features_and_label": True}


def project_table(plan: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for p, g in plan.groupby("project", sort=True):
        lab = g[g["labelled"]]
        rows.append({
            "project": p, "source": g["source"].iloc[0], "family": g["family"].iloc[0],
            "plan_activities": int(len(g)), "labelled": int(len(lab)),
            "labelled_share": round(float(len(lab) / len(g)), 3),
            "grew_rate": round(float(lab["grew"].mean()), 3) if len(lab) else None,
            "eligible_grew": eligible_binary(lab["grew"]),
            "with_tolerance_label": int(lab["tol"].notna().sum()), "eligible_tolerance": eligible_binary(lab["tol"]),
            "with_ratio": int(lab["ratio"].notna().sum()), "comparable_pairs": comparable_pairs(lab["ratio"]),
            "eligible_ratio_B": eligible_ratio(lab["ratio"]),
            "running_overruns": int(g["running_overrun"].sum()),
            "eligible_grew_s2": eligible_binary(g["grew_s2"])})
    return pd.DataFrame(rows)


def check_against_e2c(table: pd.DataFrame, e2c_file: Path) -> dict:
    """Eligibility under the tolerance label and the ratio, against E2c (computed by other code)."""
    e2c = pd.DataFrame(json.loads(Path(e2c_file).read_text())["per_project"]).set_index("project")
    t = table.set_index("project")
    cols = {"eligible_grew": "eligible_grew", "eligible_tolerance": "eligible_tolerance",
            "eligible_ratio_B": "eligible_ratio_B", "with_ratio": "with_ratio", "comparable_pairs": "comparable_pairs"}
    bad = {c: sorted(t.index[t[c] != e2c.loc[t.index, e]]) for c, e in cols.items()}
    bad = {c: v for c, v in bad.items() if v}
    if bad:
        raise AssertionError(f"eligibility differs from outputs/e2c_eligibility.json: {bad}")
    return {"same_as_e2c_eligibility_json": True, "columns_compared": sorted(cols)}


def summarise(plan: pd.DataFrame, table: pd.DataFrame, checks: dict) -> dict:
    def block(t: pd.DataFrame) -> dict:
        return {"projects": int(len(t)), "families": int(t["family"].nunique()),
                "plan_activities": int(t["plan_activities"].sum()), "labelled": int(t["labelled"].sum()),
                "labelled_share": round(float(t["labelled"].sum() / t["plan_activities"].sum()), 3),
                "running_overruns": int(t["running_overruns"].sum()),
                "eligible_grew": int(t["eligible_grew"].sum()), "eligible_tolerance": int(t["eligible_tolerance"].sum()),
                "eligible_ratio_B": int(t["eligible_ratio_B"].sum()), "eligible_grew_s2": int(t["eligible_grew_s2"].sum())}
    elig = table[table["eligible_grew"]]
    return {
        "what": "work activities with a planned duration above zero in the development projects; no model",
        "by_source": {("bhd" if s == "own" else s): block(t) for s, t in table.groupby("source")},
        "all": block(table),
        "eligible_grew_projects": sorted(elig["project"]),
        "eligible_grew_families": int(elig["family"].nunique()),
        "missing_feature_values": int(plan[RAW_FEATURES].isna().sum().sum()),
        "checks": checks,
        "per_project": table.to_dict("records"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(OUT), help="folder with corpus_v4.csv, labeled_tasks.csv, dslib_labeled_tasks.csv")
    ap.add_argument("--raw-bhd", default=str(RAW_BHD))
    ap.add_argument("--write-to", default=None, help="folder for the two outputs (default: the --data folder)")
    args = ap.parse_args()
    data, dest = Path(args.data), Path(args.write_to or args.data)
    plan = build(data, Path(args.raw_bhd))
    table = project_table(plan)
    checks = {"corpus_v4": check_against_corpus(plan, pd.read_csv(data / "corpus_v4.csv", low_memory=False)),
              "e2c": check_against_e2c(table, OUT / "e2c_eligibility.json")}
    summary = summarise(plan, table, checks)
    plan.to_csv(dest / PLAN_FILE, index=False)
    (dest / SUMMARY_FILE).write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: summary[k] for k in ("by_source", "all", "eligible_grew_projects", "checks")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
