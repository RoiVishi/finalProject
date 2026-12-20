"""E4 (advisor item 2): on a running project, does the project's own history help?

Plan entry of 20.12.2026, written before this script existed. At a time cut T of a project (one
of its tracking periods) two models rank the activities that have not started yet:

  new        the candidate that E3 selected, trained on the labelled development activities of
             the other families (both sources). It never saw the tested project.
  updating   the same candidate, trained on the same rows plus the tested project's activities
             that are finished at T. No weights.

Only the not-started activities are tested. Running activities are neither trained on nor tested.
The two models differ in one thing only: the added activities of the project itself.

The cuts are not chosen here. They are read from outputs/e4_cuts.json (src/e4_cuts.py), which was
committed with the plan entry, and the script stops if its own counts differ from that file.

Every model is fitted with each of ten seeds (section 9 of the entry, choice 1): a Random Forest
draws its trees at random, and one added training row changes every draw. Reported per cut: the
mean AUC of each model over the seeds, the difference updating - new (mean, smallest, largest,
and in how many seeds it is above zero), and the AUC of the two simple rules.

Reading rules (sections 7 and 8 of the entry), computed here so that nothing is decided by eye:
  better in a project   mean difference above zero AND above zero in at least 8 of the 10 seeds
  main result           the five fixed cuts; "a sign that history may help" if better in at
                        least 3 of the 5 projects, otherwise "no improvement in these data"
  later cuts            description only; "a sign worth checking" only if in every project with
                        later cuts the difference at the last cut is "better" as above and larger
                        than at the fixed cut, otherwise "no pattern"
No interval, no gate. Nothing in the system changes after E4. The frozen projects are not read.

Guards, each with a test on made-up data:
  - no activity of the tested project that is not finished at T is in the training rows;
  - no project of the tested project's family is in the training rows of the "new" model;
  - the two models are trained on the same rows except the added ones;
  - only not-started activities are in the tested set;
  - the label of a finished activity is the one that the tracking period at T records;
  - no frozen project anywhere.

Inputs:  outputs/e3_plan_dev.csv (python src/e3_dataset.py; not in git),
         outputs/dslib_snapshots.csv (the DSLIB ETL; not in git),
         outputs/e4_cuts.json, outputs/e3_final_model.json (committed).
Outputs: outputs/e4_results.json, outputs/e4_per_cut.csv (committed),
         outputs/e4_fixed_cut_activities.csv (not in git; for the check by hand).
Run:     python src/e4_asof.py            (250 fits of a small forest; a few minutes)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import e3_model as M  # noqa: E402
import e4_cuts as C  # noqa: E402
from e3_dataset import PLAN_FILE, eligible_binary  # noqa: E402
from e3_metrics import SEED, auc, family_once  # noqa: E402
from frozen import FROZEN_FILE, assert_no_frozen  # noqa: E402

OUT = HERE.parent / "outputs"
CANDIDATE_ID = "rf|A|min_samples_leaf=20,max_depth=4"     # the final model of E3 (decision 4)
SEEDS = list(range(SEED, SEED + 10))                       # 42 .. 51
MIN_SEEDS_ABOVE = 8                                        # of the 10 seeds
MIN_PROJECTS = 3                                           # of the 5 projects
RULES = {"successors": "n_succ", "duration": "planned_duration_days"}
RESULTS_FILE, PER_CUT_FILE, ACTIVITIES_FILE = "e4_results.json", "e4_per_cut.csv", "e4_fixed_cut_activities.csv"
COUNTS = ["finished", "finished_grew", "running", "running_grew", "not_started", "not_started_grew",
          "training_rows_other_families"]


# ---------------------------------------------------------------- the model
def candidate() -> M.Candidate:
    return next(c for c in M.candidates() if c.id == CANDIDATE_ID)


def check_candidate(out_dir: Path) -> None:
    """The candidate must be the one that E3 selected and committed."""
    got = json.loads((out_dir / M.MODEL_CHECKSUM_FILE).read_text())["candidate"]
    if got != CANDIDATE_ID:
        raise AssertionError(f"the final model of E3 is {got}, the plan entry of E4 names {CANDIDATE_ID}")


def fit_model(train: pd.DataFrame, y: np.ndarray, seed: int, frozen_file: Path = FROZEN_FILE):
    """One fit of the candidate with one seed. Every fit of E4 goes through here."""
    assert_no_frozen(train, "a fit of E4", frozen_file)
    c = candidate()
    est = M.make_estimator(c)
    est.set_params(random_state=seed)
    return est.fit(M.matrix(train, c.version), np.asarray(y).astype(int))


def scores(model, df: pd.DataFrame) -> np.ndarray:
    return M.predict(model, candidate(), df)


# ---------------------------------------------------------------- the rows of one cut
def labelled_rows(plan: pd.DataFrame) -> pd.DataFrame:
    return plan[plan["labelled"].astype(bool)].reset_index(drop=True)


def base_rows(labelled: pd.DataFrame, family: str) -> pd.DataFrame:
    """The training rows of the "new" model: every labelled development activity of the other families."""
    return labelled[labelled["family"] != family]


def project_at_cut(labelled: pd.DataFrame, rows: pd.DataFrame, name: str, tp: int) -> pd.DataFrame:
    """The labelled activities of one project with their status at the cut and the duration recorded there."""
    proj = labelled[labelled["project"].map(C.short) == name]
    at = rows[(rows["name"] == name) & (rows["tp"] == tp)]
    if at["task_id"].duplicated().any():
        raise AssertionError(f"{name} TP{tp}: an activity appears twice in the tracking period")
    m = proj.merge(at[["task_id", "status", "actual_duration_wd"]].rename(
        columns={"actual_duration_wd": "duration_at_cut"}), on="task_id", how="left")
    if m["status"].isna().any():
        raise AssertionError(f"{name} TP{tp}: {int(m['status'].isna().sum())} activities have no status at the cut")
    return m


def label_at_cut(own: pd.DataFrame) -> np.ndarray:
    """The label of a finished activity as the tracking period itself records it (choice 5 of the entry).

    Stops if it differs from the final label: then the label was not known at the cut."""
    y = (own["duration_at_cut"] > own["planned_wd"] + 1e-9).astype(int).to_numpy()
    wrong = int((y != own["grew"].astype(int).to_numpy()).sum())
    if wrong:
        raise AssertionError(f"{wrong} finished activities have a label at the cut that differs from the final one")
    return y


def split_cut(at_cut: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(own, tested): the finished activities, and the ones that have not started. Running ones are in neither."""
    return at_cut[at_cut["status"] == "finished"], at_cut[at_cut["status"] == "not_started"]


def training_sets(base: pd.DataFrame, own: pd.DataFrame, y_own: np.ndarray) -> tuple:
    """(rows of new, labels of new, rows of updating, labels of updating). The base rows come first in both."""
    y_base = base["grew"].astype(int).to_numpy()
    return base, y_base, pd.concat([base, own[base.columns]], ignore_index=True), np.concatenate([y_base, y_own])


def check_rows(base: pd.DataFrame, own: pd.DataFrame, tested: pd.DataFrame, at_cut: pd.DataFrame) -> None:
    """The guards of the plan entry on the rows of one cut. Raises on any breach."""
    project, family = at_cut["project"].iloc[0], at_cut["family"].iloc[0]
    if (base["family"] == family).any():
        raise AssertionError(f"{project}: a project of its family ({family}) is in the training rows")
    if (base["project"] == project).any():
        raise AssertionError(f"{project}: its own activities are in the training rows of the new model")
    if not (own["status"] == "finished").all() or not (own["project"] == project).all():
        raise AssertionError(f"{project}: an activity that is not finished at the cut would be trained on")
    if not (tested["status"] == "not_started").all() or not (tested["project"] == project).all():
        raise AssertionError(f"{project}: an activity that has started is in the tested set")
    if set(own["task_id"]) & set(tested["task_id"]):
        raise AssertionError(f"{project}: an activity is both trained on and tested")
    if not base["labelled"].all() or not own["labelled"].all() or not tested["labelled"].all():
        raise AssertionError(f"{project}: an activity without a label reached the analysis")


def check_against_cuts_file(cut: dict, base: pd.DataFrame, at_cut: pd.DataFrame) -> None:
    """The counts of this cut must be the ones committed with the plan entry."""
    g = {s: at_cut[at_cut["status"] == s] for s in C.STATUSES}
    got = {"finished": len(g["finished"]), "finished_grew": int(g["finished"]["grew"].sum()),
           "running": len(g["in_progress"]), "running_grew": int(g["in_progress"]["grew"].sum()),
           "not_started": len(g["not_started"]), "not_started_grew": int(g["not_started"]["grew"].sum()),
           "training_rows_other_families": len(base)}
    diff = {k: (cut[k], got[k]) for k in COUNTS if cut[k] != got[k]}
    if diff:
        raise AssertionError(f"{cut['project']} TP{cut['tp']}: counts differ from {C.OUTPUT_FILE} (file, here): {diff}")
    if not eligible_binary(g["not_started"]["grew"]):
        raise AssertionError(f"{cut['project']} TP{cut['tp']}: the tested activities are not an eligible set")


# ---------------------------------------------------------------- one project
def measure_cut(cut: dict, base: pd.DataFrame, at_cut: pd.DataFrame, new_models: dict, seeds: list[int],
                frozen_file: Path = FROZEN_FILE) -> tuple[dict, pd.DataFrame]:
    """Both models and the two rules on the not-started activities of one cut."""
    own, tested = split_cut(at_cut)
    check_rows(base, own, tested, at_cut)
    _, _, train_upd, y_upd = training_sets(base, own, label_at_cut(own))
    y = tested["grew"].astype(int).to_numpy()
    s_new = {s: scores(new_models[s], tested) for s in seeds}
    s_upd = {s: scores(fit_model(train_upd, y_upd, s, frozen_file), tested) for s in seeds}
    a_new = np.array([auc(y, s_new[s]) for s in seeds])
    a_upd = np.array([auc(y, s_upd[s]) for s in seeds])
    d = a_upd - a_new
    rec = {"project": cut["project"], "family": cut["family"], "tp": int(cut["tp"]), "status_date": cut["status_date"],
           "finished": len(own), "finished_grew": int(own["grew"].sum()),
           "tested": len(tested), "tested_grew": int(y.sum()),
           "training_rows_new": len(base), "training_rows_updating": len(train_upd),
           "auc_new": float(a_new.mean()), "auc_updating": float(a_upd.mean()),
           "diff_mean": float(d.mean()), "diff_min": float(d.min()), "diff_max": float(d.max()),
           "seeds_above_zero": int((d > 0).sum()), "seeds": len(seeds),
           "auc_new_by_seed": [float(v) for v in a_new], "auc_updating_by_seed": [float(v) for v in a_upd]}
    for rule, col in RULES.items():
        rec[f"auc_{rule}"] = auc(y, tested[col].to_numpy(dtype=float))
    acts = tested[["project", "task_id", "status", "grew", "n_succ", "planned_duration_days"]].copy()
    acts.insert(1, "tp", int(cut["tp"]))
    acts["score_new_mean"] = np.mean([s_new[s] for s in seeds], axis=0)
    acts["score_updating_mean"] = np.mean([s_upd[s] for s in seeds], axis=0)
    return rec, acts


def run_project(name: str, cuts: list[dict], labelled: pd.DataFrame, rows: pd.DataFrame, seeds: list[int],
                frozen_file: Path = FROZEN_FILE) -> tuple[list[dict], list[pd.DataFrame], pd.DataFrame]:
    """Every measured cut of one project. The "new" model is fitted once per seed and reused at every cut."""
    family = cuts[0]["family"]
    base = base_rows(labelled, family)
    new_models = {s: fit_model(base, base["grew"].astype(int).to_numpy(), s, frozen_file) for s in seeds}
    recs, acts, lists = [], [], []
    for cut in cuts:
        at_cut = project_at_cut(labelled, rows, name, int(cut["tp"]))
        check_against_cuts_file(cut, base, at_cut)
        rec, a = measure_cut(cut, base, at_cut, new_models, seeds, frozen_file)
        recs.append(rec)
        acts.append(a)
        listing = at_cut[["project", "task_id", "status", "grew", "n_succ"]].copy()
        listing.insert(1, "tp", int(cut["tp"]))
        lists.append(listing)
    return recs, acts, pd.concat(lists, ignore_index=True)


# ---------------------------------------------------------------- reading rules
def better(rec: dict) -> bool:
    """Section 7: the mean difference is above zero, and the difference is above zero in at least 8 of 10 seeds."""
    return bool(rec["diff_mean"] > 0 and rec["seeds_above_zero"] >= MIN_SEEDS_ABOVE)


def summarise_main(fixed: list[dict]) -> dict:
    t = pd.DataFrame(fixed).set_index("project")
    family = t["family"].to_dict()
    cols = ["auc_new", "auc_updating", "diff_mean", *[f"auc_{r}" for r in RULES]]
    is_better = {p: better(r) for p, r in zip(t.index, fixed)}
    names = [p for p, b in is_better.items() if b]
    return {
        "projects": len(t), "families": int(t["family"].nunique()),
        "tested_activities": int(t["tested"].sum()), "tested_grew": int(t["tested_grew"].sum()),
        "median": {c: float(t[c].median()) for c in cols},
        "median_each_family_once": {"units": int(t["family"].nunique()),
                                    **{c: float(family_once(t[c], family).median()) for c in cols}},
        "better": is_better,
        "better_in": len(names),
        "better_projects_are_one_family": bool(names) and len({family[p] for p in names}) == 1,
        "reading": "a sign that the project's history may help" if len(names) >= MIN_PROJECTS
        else "no improvement in these data",
        "above_the_successors_rule": {"new": int((t["auc_new"] > t["auc_successors"]).sum()),
                                      "updating": int((t["auc_updating"] > t["auc_successors"]).sum())},
    }


def summarise_later(per_cut: list[dict], fixed_keys: set) -> dict:
    """Section 8. Only the projects that have a cut after the fixed one take part."""
    by_project: dict[str, list[dict]] = {}
    for r in sorted(per_cut, key=lambda r: (r["project"], r["tp"])):
        by_project.setdefault(r["project"], []).append(r)
    rule = {}
    for p, cs in by_project.items():
        if len(cs) < 2:
            continue
        first, last = cs[0], cs[-1]
        if (first["project"], first["tp"]) not in fixed_keys:
            raise AssertionError(f"{p}: its first measured cut is not its fixed cut")
        rule[p] = {"cuts": len(cs), "fixed_tp": first["tp"], "last_tp": last["tp"],
                   "diff_at_fixed_cut": first["diff_mean"], "diff_at_last_cut": last["diff_mean"],
                   "seeds_above_zero_at_last_cut": last["seeds_above_zero"],
                   "tested_at_last_cut": last["tested"], "tested_grew_at_last_cut": last["tested_grew"],
                   "holds": bool(better(last) and last["diff_mean"] > first["diff_mean"])}
    holds = bool(rule) and all(v["holds"] for v in rule.values())
    return {"what": "description only; nothing is concluded here that the main result does not show",
            "cuts": len(per_cut), "later_cuts": len(per_cut) - len(fixed_keys), "per_project": rule,
            "reading": "a sign worth checking in future with more data" if holds else "no pattern"}


# ---------------------------------------------------------------- the whole experiment
def run(plan: pd.DataFrame, snap: pd.DataFrame, cuts_file: dict, seeds: list[int] | None = None, jobs: int = 1,
        frozen_file: Path = FROZEN_FILE) -> tuple[dict, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    seeds = SEEDS if seeds is None else seeds
    assert_no_frozen(plan, "E4", frozen_file)
    labelled = labelled_rows(plan)
    rows = C.at_cuts(C.activities(plan, frozen_file), snap)
    measured = sorted(cuts_file["measured_cuts"], key=lambda c: (c["project"], c["tp"]))
    fixed_keys = {(c["project"], c["tp"]) for c in cuts_file["fixed_cuts"]}
    by_project: dict[str, list[dict]] = {}
    for c in measured:
        by_project.setdefault(c["project"], []).append(c)
    parts = joblib.Parallel(n_jobs=jobs)(
        joblib.delayed(run_project)(p, cs, labelled, rows, seeds, frozen_file) for p, cs in by_project.items())
    per_cut = [r for recs, _, _ in parts for r in recs]
    for r in per_cut:
        r["fixed_cut"] = (r["project"], r["tp"]) in fixed_keys
    fixed = [r for r in per_cut if r["fixed_cut"]]
    if {(r["project"], r["tp"]) for r in fixed} != fixed_keys:
        raise AssertionError("not every fixed cut of the cuts file was measured")
    acts = pd.concat([a for _, al, _ in parts for a in al], ignore_index=True)
    listing = pd.concat([li for _, _, li in parts], ignore_index=True)
    def at_fixed(t: pd.DataFrame) -> pd.Series:
        return pd.Series([k in fixed_keys for k in zip(t["project"].map(C.short), t["tp"])], index=t.index, dtype=bool)

    acts_fixed, listing_fixed = acts[at_fixed(acts)], listing[at_fixed(listing)]
    listing_fixed = listing_fixed.merge(acts_fixed[["project", "tp", "task_id", "score_new_mean", "score_updating_mean"]],
                                        on=["project", "tp", "task_id"], how="left")
    result = {
        "what": "E4: at a time cut, the candidate of E3 with and without the project's own finished activities; "
                "tested on the not-started activities. Development DSLIB projects only; no gate, no interval.",
        "candidate": CANDIDATE_ID, "trees": M.N_TREES, "seeds": seeds, "weights": "none",
        "better_in_a_project": f"mean difference above zero and above zero in at least {MIN_SEEDS_ABOVE} of the "
                               f"{len(seeds)} seeds",
        "main": summarise_main(fixed),
        "later_cuts": summarise_later(per_cut, fixed_keys),
        "per_cut": per_cut,
    }
    table = pd.DataFrame(per_cut).drop(columns=["auc_new_by_seed", "auc_updating_by_seed"])
    return result, table, listing_fixed, acts


def rounded(o, digits: int = 6):
    if isinstance(o, float):
        return round(o, digits)
    if isinstance(o, dict):
        return {k: rounded(v, digits) for k, v in o.items()}
    if isinstance(o, list):
        return [rounded(v, digits) for v in o]
    return o


def write(result: dict, table: pd.DataFrame, listing: pd.DataFrame, out_dir: Path) -> None:
    (out_dir / RESULTS_FILE).write_text(json.dumps(rounded(result), indent=1, ensure_ascii=False) + "\n")
    table.round(6).to_csv(out_dir / PER_CUT_FILE, index=False)
    listing.round(6).to_csv(out_dir / ACTIVITIES_FILE, index=False)


def main() -> int:
    ap = argparse.ArgumentParser(description="E4: as-of comparison on the development DSLIB projects")
    ap.add_argument("--jobs", type=int, default=-1, help="cores, one project each (default: all)")
    ap.add_argument("--data", default=str(OUT), help="folder that holds e3_plan_dev.csv and dslib_snapshots.csv")
    ap.add_argument("--write-to", default=str(OUT))
    args = ap.parse_args()
    check_candidate(OUT)
    cuts_file = json.loads((OUT / C.OUTPUT_FILE).read_text())
    plan = pd.read_csv(Path(args.data) / PLAN_FILE)
    snap = pd.read_csv(Path(args.data) / C.SNAPSHOT_FILE)
    result, table, listing, _ = run(plan, snap, cuts_file, jobs=args.jobs)
    write(result, table, listing, Path(args.write_to))
    m = result["main"]
    for r in result["per_cut"]:
        if r["fixed_cut"]:
            print(f"{r['project']} TP{r['tp']}  tested {r['tested']} ({r['tested_grew']})  new {r['auc_new']:.3f}  "
                  f"updating {r['auc_updating']:.3f}  diff {r['diff_mean']:+.4f} [{r['diff_min']:+.4f}, {r['diff_max']:+.4f}]  "
                  f"seeds above zero {r['seeds_above_zero']}/{r['seeds']}  successors {r['auc_successors']:.3f}")
    print(json.dumps(rounded({"median": m["median"], "better_in": m["better_in"], "reading": m["reading"],
                              "later_cuts": result["later_cuts"]["reading"]}, 4), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
