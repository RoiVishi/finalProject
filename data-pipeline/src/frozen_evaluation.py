"""The single evaluation on the frozen test set (advisor item 9; log entry "Plan — 22.12.2026 — The frozen evaluation").

This is the only script that reads the frozen projects. It fits nothing: the model is the file that
E3 committed, loaded and checked against its checksum. Everything that is measured was fixed in the
log before this script existed (entries of 15.11, 2.12, 16.12 and 20.12.2026).

Three ways to run it:

  python src/frozen_evaluation.py --rehearsal   on the DEVELOPMENT projects only. Builds the table of
        the development DSLIB projects with the same code that will build the frozen table, measures
        the simple rules with the same code, and stops unless the numbers equal the ones already in
        the log (E3 outputs). Loads the model file, checks its checksum and that it gives a valid
        score for every activity; the scores are never compared with a label. Writes
        outputs/frozen_rehearsal.json.
  python src/frozen_evaluation.py               THE OPENING. Once. Refuses to run if its result file
        exists, if the rehearsal has not passed, or if any file of the code has changed since the
        rehearsal (the rehearsal records a checksum of each). Checks every input first, computes everything in
        memory, writes the result files at the end and only then prints. If it stops before the
        files are written, nobody has seen a result: the fault is fixed, the fix is recorded in the
        log, and it is run again.
  python src/frozen_evaluation.py --verify      the same computation, compared with the committed
        result file; writes nothing. Two values are the same if they are equal to 9 decimals.
        This is the second student's check of the one run, not a second opening.

What is measured, each on the 8 eligible projects and on the 5 units (the family C2016-11..15 counted
once, by the median of its projects), with a 95% bootstrap interval and the value of each unit:

  the rule shown by the platform (number of successors) against 0.5, by within-project AUC   central
  its top-10% lift, with the platform's tie-break, against 1                                  central
  ties: activities tied on the 10% and 20% cut-offs, the share of the top band that the
        tie-break decides, and the lift of a ranking by planned position alone               description
  planned duration: the same numbers                                                         description
  the final model of E3: its AUC and top 10%, and the check against the rule (its median over
        the 5 units at least equal to the rule's). The model failed the gate on the development
        projects, so this is description only and cannot change what the platform shows.
  every headline result again with the tolerance label (S1), and the C-index (D1)
  pooled results over all 19 projects, with and without C2023-04 (S3)

Reading rules, computed here so that nothing is read by eye: see `readings`.

Inputs (not in git): outputs/dslib_labeled_tasks.csv, outputs/corpus_v4.csv; for the rehearsal also
outputs/e3_plan_dev.csv. Committed inputs: frozen_test_set.json, project_families.json,
e2c_eligibility.json, e3_final_model.joblib and its checksum, and for the rehearsal the E3 outputs.
Outputs: outputs/frozen_evaluation.json, outputs/frozen_evaluation_per_project.csv (committed),
outputs/frozen_evaluation_activities.csv (not in git; for the check by hand).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import e3_model as M  # noqa: E402
import e3_rule_description as D  # noqa: E402
from e3_dataset import (PLAN_FILE, add_labels, check_against_corpus, check_against_e2c, dslib_plan,  # noqa: E402
                        eligible_binary, eligible_ratio, project_table)
from e3_features import RAW_FEATURES, add_relative_features  # noqa: E402
from e3_metrics import auc, c_index, cut_sizes, family_once, paired, public, ties_at_cut  # noqa: E402
from frozen import FROZEN_FILE, assert_no_frozen, frozen_projects  # noqa: E402

OUT = HERE.parent / "outputs"
RESULT_FILE, PER_PROJECT_FILE = "frozen_evaluation.json", "frozen_evaluation_per_project.csv"
ACTIVITIES_FILE, REHEARSAL_FILE = "frozen_evaluation_activities.csv", "frozen_rehearsal.json"
MODEL_CANDIDATE = "rf|A|min_samples_leaf=20,max_depth=4"      # the final model of E3, named in the log before the opening
RULE_SHOWN = "successors"                                     # the advisor's decision of 16.12.2026; not changed after the opening
RULES = ["successors", "duration", "position"]                # position: the tie-break alone, description only
S3_PROJECT = "dslib::C2023-04"
LABELS = {"main": "grew", "S1_tolerance_label": "tol"}
TOLERANCE = 1e-9                                              # verify mode: equal to 9 decimals
ENTRIES = ["F1 — 15.11.2026", "D1 — 15.11.2026 (decisions 2 and 3)", "Plan — 2.12.2026 — E3 (section 8)",
           "Decisions — 16.12.2026 (changes 2, 3, 4, 6)", "Decisions — 20.12.2026 (a, b)",
           "Plan — 22.12.2026 — The frozen evaluation"]


# ---------------------------------------------------------------- the table
def build_table(projects: list[str], ds: pd.DataFrame, families: dict) -> pd.DataFrame:
    """Work activities with a planned duration above zero in the given DSLIB projects, with the labels.

    The same function builds the development table of the rehearsal and the frozen table of the opening."""
    plan = add_labels(dslib_plan(sorted(projects), ds))
    plan.insert(2, "family", plan["project"].map(families))
    plan = add_relative_features(plan)
    plan = plan.sort_values(["project", "task_id"], kind="stable").reset_index(drop=True)
    if set(plan["project"]) != set(projects) or plan["family"].isna().any():
        raise AssertionError("the table must hold every requested project, each with a family")
    if plan[RAW_FEATURES].isna().any().any():
        raise AssertionError("a feature value is missing in the table")
    return plan


def check_frozen_table(plan: pd.DataFrame, corpus: pd.DataFrame, frozen_file: Path, e2c_file: Path) -> dict:
    """Before any result: the table must be the frozen set as it was drawn on 15.11.2026."""
    meta = json.loads(Path(frozen_file).read_text())["frozen"]
    if set(plan["project"]) != set(meta["projects"]):
        raise AssertionError("the table does not hold exactly the frozen projects")
    table = project_table(plan)
    lab = plan[plan["labelled"]]
    got = {"n_projects": int(plan["project"].nunique()), "n_families": int(plan["family"].nunique()),
           "activities": int(len(lab)), "grew_rate": round(float(lab["grew"].mean()), 3),
           "n_eligible_grew": int(table["eligible_grew"].sum()),
           "n_eligible_tolerance": int(table["eligible_tolerance"].sum()),
           "n_eligible_ratio_B": int(table["eligible_ratio_B"].sum())}
    diff = {k: (meta[k], v) for k, v in got.items() if meta[k] != v}
    if sorted(table.loc[table["eligible_grew"], "project"]) != sorted(meta["eligible_grew"]):
        diff["eligible_grew"] = "the list of eligible projects differs"
    if sorted(set(plan["family"])) != sorted(meta["families"]):
        diff["families"] = "the list of families differs"
    if diff:
        raise AssertionError(f"the table differs from {Path(frozen_file).name} (file, here): {diff}")
    return {"same_as_the_frozen_file": got, "corpus_v4": check_against_corpus(plan, corpus),
            "e2c": check_against_e2c(table, e2c_file),
            "plan_activities": int(len(plan)), "unlabelled_plan_activities": int((~plan["labelled"]).sum())}


# ---------------------------------------------------------------- the model file
def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_fingerprint() -> dict[str, str]:
    """The checksum of every module of src/ that this script has loaded, itself included.

    The rehearsal records it; the opening refuses to run if any of these files has changed since."""
    files = sorted({Path(m.__file__).resolve() for m in list(sys.modules.values())
                    if getattr(m, "__file__", None) and Path(m.__file__).resolve().parent == HERE})
    return {f.name: sha256(f) for f in files}


def check_rehearsal(out_dir: Path) -> None:
    """The opening needs a rehearsal that passed, on the code as it is now."""
    f = Path(out_dir) / REHEARSAL_FILE
    recorded = json.loads(f.read_text()) if f.exists() else {}
    if not recorded.get("passed"):
        raise AssertionError("the rehearsal on the development projects has not passed: run --rehearsal first")
    now, then = code_fingerprint(), recorded.get("code") or {}
    changed = sorted(k for k in set(now) | set(then) if now.get(k) != then.get(k))
    if changed:
        raise AssertionError(f"the code changed after the rehearsal ({', '.join(changed)}): run --rehearsal again")


def load_model(out_dir: Path) -> tuple[dict, dict]:
    """The model that E3 committed. Stops unless the file is the one whose checksum E3 recorded."""
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / M.MODEL_CHECKSUM_FILE).read_text())
    got = sha256(out_dir / meta["file"])
    if got != meta["sha256"]:
        raise AssertionError(f"{meta['file']} is not the file E3 committed: sha256 {got[:12]}…, expected {meta['sha256'][:12]}…")
    artifact = joblib.load(out_dir / meta["file"])
    if artifact["candidate"] != MODEL_CANDIDATE or meta["candidate"] != MODEL_CANDIDATE:
        raise AssertionError(f"the model file holds {artifact['candidate']}, the log names {MODEL_CANDIDATE}")
    return artifact, {"file": meta["file"], "sha256": meta["sha256"], "candidate": artifact["candidate"],
                      "features": artifact["features"], "trained_on": meta.get("trained_on")}


def model_scores(artifact: dict, plan: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(score, calibrated probability) for every row of the table. Stops on an invalid score."""
    cand = next(c for c in M.candidates() if c.id == artifact["candidate"])
    def valid(v: np.ndarray, name: str) -> np.ndarray:
        v = np.asarray(v, dtype=float)
        if len(v) != len(plan) or not np.isfinite(v).all() or v.min() < 0 or v.max() > 1:
            raise AssertionError(f"the model gave an invalid {name}")
        return v

    s = valid(M.predict(artifact["model"], cand, plan), "score")
    p = valid(artifact["calibrator"].predict_proba(M.log_odds(s))[:, 1], "calibrated probability")
    return s, p


def rule_scores(plan: pd.DataFrame) -> dict[str, np.ndarray]:
    return {r: D.SCORES[r](plan) for r in RULES}


# ---------------------------------------------------------------- per project
def measure(plan: pd.DataFrame, scores: dict[str, np.ndarray], label: str, with_c_index: bool) -> pd.DataFrame:
    """One row per project and ranking. `plan` has a clean 0..n-1 index; every score has one value per row."""
    rows = []
    for p, g in plan.groupby("project", sort=True):
        idx = g.index.to_numpy()
        g = g.reset_index(drop=True)
        gl = g if label == "grew" else g.assign(grew=g[label])
        lab = gl["grew"].notna().to_numpy()
        y = gl["grew"].to_numpy(dtype=float)[lab]
        elig, n = eligible_binary(y), int(lab.sum())
        ratio = g["ratio"].to_numpy(dtype=float)
        has_ratio = lab & ~np.isnan(ratio)
        for name, s_all in scores.items():
            s = np.asarray(s_all, dtype=float)[idx]
            d = D.describe(gl, s) if n else None
            row = {"project": p, "family": g["family"].iloc[0], "label": label, "ranking": name,
                   "plan_activities": int(len(g)), "labelled": n, "eligible": elig,
                   "base_rate": float(y.mean()) if n else np.nan,
                   "auc": auc(y, s[lab]) if elig else np.nan}
            if d is not None:
                t20, t20_above = ties_at_cut(s[lab], cut_sizes(n)[1])
                row.update(top10_size=d["top10_size"], top10_grew_rate=d["top10_grew_rate"],
                           lift=np.nan if d["lift"] is None else d["lift"],
                           tied_at_10=d["tied_on_cut"], tied_at_10_above=d["tied_above_cut"],
                           tied_at_20=t20, tied_at_20_above=t20_above,
                           share_of_top10_decided_by_tie_break=d["share_of_top10_decided_by_tie_break"],
                           plan_high_band_size=d["plan"]["high_band_size"],
                           plan_labelled_in_band=d["plan"]["labelled_in_band"],
                           plan_grew_in_band=d["plan"]["grew_in_band"],
                           plan_share_of_band_decided_by_tie_break=d["plan"]["share_of_band_decided_by_tie_break"])
            if with_c_index:
                row["c_index"] = (c_index(ratio[has_ratio], s[has_ratio])
                                  if eligible_ratio(ratio[has_ratio]) else np.nan)
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- summaries
def spread(values: pd.Series, family: dict, against: float | None = None) -> dict:
    """A per-project value over the projects and over the units (each family once), with the value of each unit."""
    v = pd.Series(values, dtype=float).dropna()
    u = family_once(v, family)
    members = {f: sorted(p for p in v.index if family[p] == f) for f in u.index}
    return {"projects": D.with_interval(v, against), "units": D.with_interval(u, against),
            "per_unit": [{"unit": f, "projects": members[f], "value": round(float(u[f]), 6)} for f in sorted(u.index)],
            "per_project": {p: round(float(x), 6) for p, x in v.sort_index().items()}}


def lower_bound_above(block: dict, threshold: float) -> bool:
    """The reading follows the 5 units: the lower bound of the interval over the units is above the threshold.

    With 5 values the interval of the median runs from the smallest value to the largest, so this is true
    exactly when every unit is above the threshold."""
    lo = block["units"].get("_lower")
    return bool(lo is not None and lo > threshold)


def summarise_label(per_project: pd.DataFrame, family: dict, with_model: bool, with_c_index: bool) -> dict:
    el = per_project[per_project["eligible"]]

    def col(ranking: str, name: str) -> pd.Series:
        return el[el["ranking"] == ranking].set_index("project")[name].astype(float)

    rankings = [r for r in [*RULES, "model"] if r in set(el["ranking"])]
    names = sorted(el["project"].unique())
    out = {"eligible_projects": names, "units": int(len({family[p] for p in names})),
           "labelled_activities_in_them": int(el.drop_duplicates("project")["labelled"].sum()),
           "within_project_auc": {r: spread(col(r, "auc"), family, against=0.5) for r in rankings if r != "position"},
           "top10_lift": {r: spread(col(r, "lift"), family, against=1.0) for r in rankings},
           "ties": {}}
    for r in ("successors", "duration"):
        share = col(r, "share_of_top10_decided_by_tie_break")
        out["ties"][r] = {"share_of_top10_decided_by_tie_break": spread(share, family),
                          "plan_view_share_of_high_band": spread(col(r, "plan_share_of_band_decided_by_tie_break"), family),
                          "projects_with_any": int((share > 0).sum()), "projects_with_half_or_more": int((share >= 0.5).sum()),
                          "projects_with_all_of_it": int((share == 1).sum()),
                          "tied_at_the_10pct_cut": {p: int(x) for p, x in col(r, "tied_at_10").sort_index().items()},
                          "tied_at_the_20pct_cut": {p: int(x) for p, x in col(r, "tied_at_20").sort_index().items()}}
    if with_c_index:
        # its own eligibility (D1, decision 3): every project with enough comparable pairs, eligible for the AUC or not
        out["c_index_on_the_ratio"] = {
            r: spread(per_project[per_project["ranking"] == r].set_index("project")["c_index"], family, against=0.5)
            for r in rankings if r != "position"}
    rule_auc, rule_lift = out["within_project_auc"][RULE_SHOWN], out["top10_lift"][RULE_SHOWN]
    auc_above, lift_above = lower_bound_above(rule_auc, 0.5), lower_bound_above(rule_lift, 1.0)
    readings = {
        "rule_auc_against_0.5": ("on the frozen DSLIB projects the rule ranks above guessing; limited evidence, from 5 units"
                                 if auc_above else "on the frozen set too, the rule was not found better than guessing"),
        "rule_top10_lift_against_1": ("on the frozen DSLIB projects the rule's top 10% overruns more often than the project; "
                                      "limited evidence, from 5 units" if lift_above
                                      else "on the frozen set too, the rule's top 10% was not found better than guessing"),
        "the_two_readings_agree": auc_above == lift_above,
        "if_they_disagree": "both are reported and neither overrides the other",
        "_rule_auc_above": auc_above, "_rule_lift_above": lift_above}
    if with_model:
        a, b = col("model", "auc"), col(RULE_SHOWN, "auc")
        mu, ru = family_once(a, family), family_once(b, family)
        ok = bool(float(mu.median()) >= float(ru.median()))
        out["model_against_the_rule"] = {
            "what": "description only: the model failed the gate on the development projects (E3)",
            "check_over_units": {"model_median": round(float(mu.median()), 6), "rule_median": round(float(ru.median()), 6),
                                 "model_at_least_the_rule": ok},
            "difference_per_unit": [{"unit": f, "model_minus_rule": round(float(x), 6)}
                                    for f, x in family_once(a - b, family).sort_index().items()],
            "paired_over_units": paired(mu, ru), "paired_over_projects": paired(a, b)}
        readings["model_against_the_rule"] = (
            "the model is not below the rule in this check; it has still not passed, because it failed the gate on the "
            "development projects" if ok else "the model is below the rule here too")
        readings["_model_at_least_the_rule"] = ok
    readings["in_every_case"] = "the rule shown does not change, nothing is retrained, and no further variant is run"
    out["readings"] = readings
    return out


def pooled(plan: pd.DataFrame, scores: dict[str, np.ndarray], calibrated: np.ndarray | None, without: str | None = None) -> dict:
    """Every labelled activity of the set as one pool (secondary), optionally without one project (S3)."""
    keep = plan["labelled"].to_numpy(dtype=bool) & (plan["project"] != without).to_numpy()
    y = plan["grew"].to_numpy(dtype=float)[keep]
    out = {"projects": int(plan.loc[keep, "project"].nunique()), "activities": int(keep.sum()), "grew_rate": float(y.mean()),
           "pooled_auc": {r: auc(y, np.asarray(s, dtype=float)[keep]) for r, s in scores.items() if r != "position"}}
    if calibrated is not None:
        out["calibration_report_only"] = {"mean_predicted_calibrated": float(calibrated[keep].mean()),
                                          "mean_predicted_uncalibrated": float(np.asarray(scores["model"])[keep].mean()),
                                          "observed_rate": float(y.mean())}
    return out


def depends_on_the_label(main: dict, s1: dict) -> dict:
    """D1's reading rule: does a conclusion differ between `grew` and the tolerance label?"""
    keys = {"rule_auc_against_0.5": "_rule_auc_above", "rule_top10_lift_against_1": "_rule_lift_above",
            "model_against_the_rule": "_model_at_least_the_rule"}
    differs = [k for k, flag in keys.items()
               if flag in main["readings"] and flag in s1["readings"] and main["readings"][flag] != s1["readings"][flag]]
    return {"conclusions_that_differ": differs,
            "reading": ("the conclusion depends on the definition of the label; both are reported" if differs
                        else "the conclusions are the same under both labels")}


def evaluate(plan: pd.DataFrame, artifact: dict | None) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Everything that is measured on one table. Without a model (the rehearsal) only the rules are measured."""
    family = plan.drop_duplicates("project").set_index("project")["family"].to_dict()
    scores = rule_scores(plan)
    calibrated = None
    if artifact is not None:
        scores["model"], calibrated = model_scores(artifact, plan)
    per_label, blocks = [], {}
    for name, label in LABELS.items():
        t = measure(plan, scores, label, with_c_index=(label == "grew"))
        per_label.append(t)
        blocks[name] = summarise_label(t, family, with_model=artifact is not None, with_c_index=(label == "grew"))
    result = {**blocks, "S1_against_main": depends_on_the_label(blocks["main"], blocks["S1_tolerance_label"]),
              "pooled_secondary": {"all_projects": pooled(plan, scores, calibrated),
                                   "S3_without_C2023-04": pooled(plan, scores, calibrated, without=S3_PROJECT)}}
    acts = plan[["project", "family", "task_id", "labelled", "grew", "tol", "ratio", "rel_position",
                 "n_succ", "planned_duration_days"]].copy()
    if artifact is not None:
        acts["model_score"] = scores["model"]
    return result, pd.concat(per_label, ignore_index=True), acts


# ---------------------------------------------------------------- writing and comparing
def rounded(o, digits: int = 6):
    if isinstance(o, (float, np.floating)):
        return None if np.isnan(o) else round(float(o), digits)
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, dict):
        return {k: rounded(v, digits) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [rounded(v, digits) for v in o]
    return o


def clean(result: dict) -> dict:
    """What is written: no unrounded helper values, floats to six decimals."""
    def drop(o):
        if isinstance(o, dict):
            return {k: drop(v) for k, v in o.items() if not str(k).startswith("_")}
        if isinstance(o, list):
            return [drop(v) for v in o]
        return o
    return rounded(drop(public(result)))


def flatten(o, path: str = "") -> dict:
    if isinstance(o, dict):
        return {k: v for key, val in o.items() for k, v in flatten(val, f"{path}/{key}").items()}
    if isinstance(o, list):
        return {k: v for i, val in enumerate(o) for k, v in flatten(val, f"{path}/{i}").items()}
    return {path: o}


def differences(a: dict, b: dict, tolerance: float = TOLERANCE) -> list[dict]:
    """Every value that differs between two results. Numbers are the same when equal to 9 decimals."""
    fa, fb = flatten(a), flatten(b)
    out = []
    for k in sorted(set(fa) | set(fb)):
        x, y = fa.get(k, "<absent>"), fb.get(k, "<absent>")
        num = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y))
        if (abs(x - y) > tolerance) if num else (x != y):
            out.append({"where": k, "committed": x, "here": y})
    return out


def write_once(result: dict, per_project: pd.DataFrame, acts: pd.DataFrame, out_dir: Path) -> None:
    """The result files, written at the end and never over an existing result."""
    out_dir = Path(out_dir)
    if (out_dir / RESULT_FILE).exists():
        raise FileExistsError(f"{RESULT_FILE} exists: the frozen set has been opened; use --verify")
    acts.round(6).to_csv(out_dir / ACTIVITIES_FILE, index=False)
    tmp_csv, tmp_json = out_dir / (PER_PROJECT_FILE + ".tmp"), out_dir / (RESULT_FILE + ".tmp")
    per_project.round(6).to_csv(tmp_csv, index=False)
    tmp_json.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp_csv, out_dir / PER_PROJECT_FILE)
    os.replace(tmp_json, out_dir / RESULT_FILE)                 # the result file comes last: it marks the opening as done


# ---------------------------------------------------------------- the opening and its check
def compute_opening(out_dir: Path, frozen_file: Path = FROZEN_FILE, families_file: Path | None = None,
                    e2c_file: Path | None = None) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Every check first, then every number, in memory. Prints nothing and writes nothing."""
    out_dir = Path(out_dir)
    families = json.loads(Path(families_file or OUT / "project_families.json").read_text())
    artifact, model_meta = load_model(out_dir)
    ds = pd.read_csv(out_dir / "dslib_labeled_tasks.csv", low_memory=False)
    corpus = pd.read_csv(out_dir / "corpus_v4.csv", low_memory=False)
    plan = build_table(sorted(frozen_projects(frozen_file)), ds, families)
    checks = check_frozen_table(plan, corpus, frozen_file, Path(e2c_file or OUT / "e2c_eligibility.json"))
    measured, per_project, acts = evaluate(plan, artifact)
    result = clean({
        "what": "the single evaluation on the frozen test set: the simple rule the platform shows, and the final "
                "model of E3; nothing was fitted",
        "entries": ENTRIES, "rule_shown": RULE_SHOWN, "model": model_meta, "the_frozen_set": checks,
        "bootstrap": "5,000 resamples over projects or over units, percentile 95%, fixed seed",
        **measured})
    return result, per_project, acts


def open_once(out_dir: Path = OUT, frozen_file: Path = FROZEN_FILE, **files) -> dict:
    out_dir = Path(out_dir)
    if (out_dir / RESULT_FILE).exists():
        raise FileExistsError(f"{RESULT_FILE} exists: the frozen set has been opened; use --verify")
    check_rehearsal(out_dir)
    result, per_project, acts = compute_opening(out_dir, frozen_file, **files)
    write_once(result, per_project, acts, out_dir)
    return result


def verify(out_dir: Path = OUT, frozen_file: Path = FROZEN_FILE, **files) -> list[dict]:
    """Recompute and compare with the committed files. Writes nothing."""
    out_dir = Path(out_dir)
    if not (out_dir / RESULT_FILE).exists():
        raise FileNotFoundError(f"{RESULT_FILE} does not exist: nothing to verify")
    committed = json.loads((out_dir / RESULT_FILE).read_text())
    result, per_project, _ = compute_opening(out_dir, frozen_file, **files)
    diffs = differences(committed, json.loads(json.dumps(result)))
    old = pd.read_csv(out_dir / PER_PROJECT_FILE)
    new = pd.read_csv(io.StringIO(per_project.round(6).to_csv(index=False)))
    if list(old.columns) != list(new.columns) or len(old) != len(new):
        diffs.append({"where": PER_PROJECT_FILE, "committed": f"{old.shape}", "here": f"{new.shape}"})
    else:
        for c in old.columns:
            if pd.api.types.is_numeric_dtype(old[c]) and pd.api.types.is_numeric_dtype(new[c]):
                bad = ~np.isclose(old[c].astype(float), new[c].astype(float), rtol=0, atol=TOLERANCE, equal_nan=True)
            else:
                bad = (old[c].astype(str) != new[c].astype(str)).to_numpy()
            for i in np.flatnonzero(bad):
                diffs.append({"where": f"{PER_PROJECT_FILE} row {i + 2}, {c}", "committed": old[c].iloc[i], "here": new[c].iloc[i]})
    return diffs


# ---------------------------------------------------------------- the rehearsal (development projects only)
def rehearsal(out_dir: Path = OUT, frozen_file: Path = FROZEN_FILE, write_to: Path = OUT) -> dict:
    """The same code on the development projects; the rules must give the numbers already in the log.

    `out_dir` holds the two input tables that are not in git; the committed inputs are read from outputs/."""
    out_dir = Path(out_dir)
    families = json.loads((OUT / "project_families.json").read_text())
    dev = pd.read_csv(out_dir / PLAN_FILE, low_memory=False)
    assert_no_frozen(dev, "the rehearsal", frozen_file)
    ds = pd.read_csv(out_dir / "dslib_labeled_tasks.csv", low_memory=False)
    dslib_dev = sorted(p for p in dev["project"].unique() if p.startswith("dslib::"))
    built = build_table(dslib_dev, ds, families)
    assert_no_frozen(built, "the rehearsal", frozen_file)
    compared, worst = 0, 0.0

    def same(mine, ref, what: str, tol: float = 1e-5) -> None:
        nonlocal compared, worst
        if (mine is None or (isinstance(mine, float) and np.isnan(mine))) and (ref is None or (isinstance(ref, float) and np.isnan(ref))):
            compared += 1
            return
        d = abs(float(mine) - float(ref))
        if d > tol:
            raise AssertionError(f"rehearsal: {what}: {mine} here, {ref} in the committed outputs")
        compared, worst = compared + 1, max(worst, d)

    # 1. the table built here is the DSLIB part of the E3 plan table
    ref = dev[dev["project"].isin(dslib_dev)].sort_values(["project", "task_id"], kind="stable").reset_index(drop=True)
    if len(ref) != len(built) or not (ref[["project", "task_id"]].to_numpy() == built[["project", "task_id"]].to_numpy()).all():
        raise AssertionError("rehearsal: the table built here does not hold the activities of the E3 plan table")
    for c in [*RAW_FEATURES, "grew", "tol", "ratio", "planned_wd", "actual_wd"]:
        if not np.allclose(ref[c].astype(float), built[c].astype(float), equal_nan=True):
            raise AssertionError(f"rehearsal: {c} differs from the E3 plan table")
        compared += int(len(built))
    if not (ref["family"].to_numpy() == built["family"].to_numpy()).all():
        raise AssertionError("rehearsal: the families differ from the E3 plan table")

    # 2. the rules on all the development projects (DSLIB rows built here, BHD rows from the E3 plan table)
    plan = pd.concat([built, dev[~dev["project"].isin(dslib_dev)][built.columns]], ignore_index=True)
    plan = plan.sort_values(["project", "task_id"], kind="stable").reset_index(drop=True)
    measured, per_project, _ = evaluate(plan, None)
    if "model" in set(per_project["ranking"]):
        raise AssertionError("rehearsal: the model must not be measured on the development projects")
    e3 = pd.read_csv(OUT / "e3_per_project.csv")
    pairs = {"auc": "auc", "top10_grew_rate": "top10_rate", "tied_at_10": "tied_at_10", "tied_at_10_above": "tied_at_10_above",
             "tied_at_20": "tied_at_20", "tied_at_20_above": "tied_at_20_above", "base_rate": "base_rate"}
    for analysis, label in LABELS.items():
        ref_rows = e3[(e3["analysis"] == analysis) & e3["variant"].isin(["successors", "duration"])].set_index(["variant", "project"])
        mine = per_project[(per_project["label"] == label) & per_project["ranking"].isin(["successors", "duration"])]
        for r in mine.itertuples():
            x = ref_rows.loc[(r.ranking, r.project)]
            if bool(x["eligible"]) != bool(r.eligible):
                raise AssertionError(f"rehearsal: eligibility of {r.project} under {label} differs from E3")
            for a, b in pairs.items():
                same(getattr(r, a), x[b], f"{analysis}, {r.ranking}, {r.project}, {a}")
            if label == "grew":
                same(r.c_index, x["c_index"], f"{analysis}, {r.ranking}, {r.project}, c_index")
    # 3. the summaries: medians and intervals over the 14 projects and over the 11 units
    res = json.loads((OUT / "e3_results.json").read_text())["main"]
    desc = json.loads((OUT / "e3_rule_description.json").read_text())
    main = measured["main"]
    if sorted(main["eligible_projects"]) != sorted(desc["eligible_projects"]) or main["units"] != res["eligible_families"]:
        raise AssertionError("rehearsal: the eligible projects or the number of units differ from E3")

    def same_block(mine: dict, ref_all: dict, ref_units: dict, what: str) -> None:
        for part, ref_part in (("projects", ref_all), ("units", ref_units)):
            same(mine[part]["n"], ref_part["n"], f"{what}, {part}, n")
            same(mine[part]["median"], ref_part["median"], f"{what}, {part}, median", 1e-4)
            for i in (0, 1):
                same(mine[part]["ci95"][i], ref_part["ci95"][i], f"{what}, {part}, interval", 1e-4)

    for r in ("successors", "duration"):
        a = res["within_project_auc"][r]
        same_block(main["within_project_auc"][r], a["all"], a["each_family_once"], f"AUC of {r}")
        t = desc["ties_1_share_decided_by_tie_break"][r]
        same_block(main["ties"][r]["share_of_top10_decided_by_tie_break"], t["labelled_view_share_of_top10"]["all"],
                   t["labelled_view_share_of_top10"]["each_family_once"], f"tie-break share of {r}, labelled view")
        same_block(main["ties"][r]["plan_view_share_of_high_band"], t["plan_view_share_of_high_band"]["all"],
                   t["plan_view_share_of_high_band"]["each_family_once"], f"tie-break share of {r}, plan view")
    for r in RULES:
        b = desc["c_top10_lift_labelled_view"][r]
        same_block(main["top10_lift"][r], b["all"], b["each_family_once"], f"top-10% lift of {r}")

    # 4. the model file: loaded, checksum checked, a valid score for every activity. No score meets a label.
    artifact, model_meta = load_model(OUT)
    s, _ = model_scores(artifact, plan)
    out = {"what": "the frozen-evaluation code on the development projects: the rules against the numbers already in the "
                   "log; the model is loaded and scored but never measured; no frozen project was read",
           "passed": True, "values_compared": compared,
           "tolerance": "1e-5 for a value of one project (the E3 file is rounded to six decimals), 1e-4 for a median or an "
                        "interval bound (rounded to four)",
           "development_projects": int(plan["project"].nunique()), "dslib_projects_built_here": len(dslib_dev),
           "eligible_projects": len(main["eligible_projects"]), "units": main["units"],
           "model": {**model_meta, "activities_scored": int(len(s)), "scores_valid": True,
                     "compared_with_labels": False},
           "code": code_fingerprint()}
    (Path(write_to) / REHEARSAL_FILE).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return {**out, "largest_difference": worst}


def main() -> int:
    ap = argparse.ArgumentParser(description="The single evaluation on the frozen test set")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--rehearsal", action="store_true", help="development projects only; no frozen project is read")
    g.add_argument("--verify", action="store_true", help="recompute and compare with the committed result; writes nothing")
    ap.add_argument("--data", default=str(OUT), help="rehearsal only: folder with e3_plan_dev.csv and dslib_labeled_tasks.csv")
    args = ap.parse_args()
    if args.rehearsal:
        r = rehearsal(Path(args.data))
        print(f"rehearsal passed: {r['values_compared']} values compared, largest difference {r['largest_difference']:.1e}; "
              f"model file checked, {r['model']['activities_scored']} activities scored, no score compared with a label")
        return 0
    if args.verify:
        diffs = verify()
        print(f"verify: {len(diffs)} values differ from {RESULT_FILE}")
        for d in diffs:
            print(f"  {d['where']}: committed {d['committed']}, here {d['here']}")
        return 0
    result = open_once()
    m = result["main"]
    print(json.dumps({"eligible_projects": len(m["eligible_projects"]), "units": m["units"],
                      "rule_auc": m["within_project_auc"][RULE_SHOWN]["units"],
                      "rule_auc_per_unit": m["within_project_auc"][RULE_SHOWN]["per_unit"],
                      "rule_top10_lift": m["top10_lift"][RULE_SHOWN]["units"],
                      "model_against_the_rule": m["model_against_the_rule"]["check_over_units"],
                      "readings": m["readings"], "S1_against_main": result["S1_against_main"]}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
