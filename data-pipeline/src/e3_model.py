"""E3 — the first model under the new protocol. Development projects only; the frozen set is not read.

Everything here follows two log entries and nothing else:
  "Plan — 2.12.2026 — E3" and "Decisions — 16.12.2026 — The advisor's answers on the E3 plan".
Where the two differ the second holds (the paired gate, the tie-break, the tie counts).

The model is a PROCEDURE, not one algorithm (plan, section 4):
  26 candidates = 13 settings x 2 feature versions (A: the six features as they are; B: percentile
  inside the project). Inside the training families of each outer fold, 4 folds by family give
  every training project a prediction from a model that did not see it. A candidate's inner score is
  the headline measure on those predictions: the median within-project AUC over the eligible
  training projects. Among the candidates within 0.02 of the best inner score the SIMPLEST is chosen
  (logistic regression < Random Forest < XGBoost; version A before B; the more regularised setting
  first). It is refitted on all the training projects and scores the test projects.
  The results of single candidates on the outer folds are written as description only.

What is measured on the outer folds (10 repeats x 5 folds by family, outputs/e3_fold_plan.json):
  - within-project AUC per project, averaged over the 10 repeats; the median over the eligible
    projects with a bootstrap interval over projects; also per source and with each family once;
  - the four baselines of E2b on the same folds: planned duration, number of successors, a model
    with the two project-level features only, the source. The last two are constant inside a
    project, so their within-project AUC is 0.5 by construction;
  - the rule the platform shows while no model passes: the better of the first two by median
    within-project AUC on the eligible development projects; number of successors if equal;
  - the gate (PRED-22): see e3_metrics.gate;
  - top-10% measures with the platform's tie-break, and the number of activities tied at the 10%
    and 20% cut-offs, in two views: ranking the labelled activities only (as the top-10% table of
    E2b), and ranking the whole plan as the platform does (bands), read on the labelled ones;
  - calibration, for reporting only: one Platt curve for both sources, fitted on the inner
    predictions of the chosen candidate, measured on the test projects of the outer fold;
  - the C-index on the continuous ratio, from the same scores;
  - pooled AUC, as a secondary measure.

Sensitivities fixed in advance: S1 the whole comparison with the tolerance label; S2 with the BHD
running overruns labelled 1; S4 the main results without rehab-2 (reported, not retrained).
S3 belongs to the frozen evaluation and is not here.

The final model is the same procedure run once on all 32 development projects. It is saved with its
checksum and is never refitted: the frozen evaluation will load this file.

Details the log does not fix, decided before the run and written here so they can be checked:
  - logistic regression, version A: log(1 + x) is taken of the five features other than
    rel_position (after clipping at 0), then every input is standardised;
  - the Platt curve is a logistic curve fitted to the log-odds of the candidate's score;
  - no feature value is missing in the development plans (e3_dataset.py checks it), so there is no
    imputation; the script stops if a missing value appears;
  - the "project features only" baseline is XGBoost with the v6 settings, as in E1-E2b;
  - with each family once, a family's value is the median of its eligible projects (for the paired
    result: the median of its projects' differences).

Inputs:  outputs/e3_plan_dev.csv (python src/e3_dataset.py; not in git), outputs/e3_fold_plan.json.
Outputs: outputs/e3_results.json, outputs/e3_per_project.csv, outputs/e3_final_model.joblib and its
         checksum in outputs/e3_final_model.json.

Run:  python src/e3_model.py            (about 15 minutes on 8 cores, an hour on 2; --jobs N sets the cores)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
from xgboost import XGBClassifier

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from e3_dataset import PLAN_FILE, PROJECT_FEATURES, eligible_binary, eligible_ratio  # noqa: E402
from e3_features import FEATURE_VERSIONS, RELATIVE_OF, VERSION_A, log1p_nonneg  # noqa: E402
from e3_folds import check_plan, load_plan  # noqa: E402
from e3_metrics import (RULES, SEED, auc, bands, boot_median, c_index, cut_sizes, family_once, gate, paired,  # noqa: E402
                        platform_order, public, stronger_rule, ties_at_cut, top_rate)
from frozen import assert_no_frozen  # noqa: E402

OUT = HERE.parent / "outputs"
N_TREES = 300
TIE = 0.02                                   # candidates within this of the best inner score count as equal
V6_PARAMS = dict(n_estimators=300, max_depth=6, learning_rate=0.05, subsample=0.8)   # the project-only baseline
BASELINES = ["duration", "successors", "project_only", "source"]
MAIN_VARIANTS = ["model", *BASELINES]
ANALYSES = {"main": "grew", "S1_tolerance_label": "tol", "S2_running_overruns": "grew_s2"}
S4_EXCLUDED = {"own::rehab-2"}
BAND_NAMES = ["high", "medium", "low"]
MODEL_FILE, MODEL_CHECKSUM_FILE = "e3_final_model.joblib", "e3_final_model.json"


# ---------------------------------------------------------------- candidates
@dataclass(frozen=True)
class Candidate:
    algo: str                                # "lr", "rf", "xgb"
    version: str                             # "A" or "B"
    params: tuple                            # ((name, value), ...)

    @property
    def id(self) -> str:
        return f"{self.algo}|{self.version}|" + ",".join(f"{k}={v}" for k, v in self.params)


def candidates() -> list[Candidate]:
    """The 26 candidates, the simplest first. This order IS the tie rule of section 4."""
    settings = {
        "lr": [(("C", c),) for c in (0.01, 0.1, 1.0)],                                  # smaller C first
        "rf": [(("min_samples_leaf", leaf), ("max_depth", d)) for leaf in (20, 5) for d in (4, None)],
        "xgb": [(("max_depth", d), ("min_child_weight", w)) for d in (2, 3, 4) for w in (20, 5)],
    }
    return [Candidate(a, v, p) for a in ("lr", "rf", "xgb") for v in ("A", "B") for p in settings[a]]


def make_estimator(c: Candidate):
    p = dict(c.params)
    if c.algo == "lr":
        steps = []
        if c.version == "A":                 # log(1 + x) of the five features other than rel_position
            cols = [VERSION_A.index(f) for f in RELATIVE_OF]
            steps.append(("log", ColumnTransformer([("log", FunctionTransformer(log1p_nonneg), cols)],
                                                   remainder="passthrough")))
        steps += [("scale", StandardScaler()), ("model", LogisticRegression(C=p["C"], max_iter=5000))]
        return Pipeline(steps)
    if c.algo == "rf":
        return RandomForestClassifier(n_estimators=N_TREES, min_samples_leaf=p["min_samples_leaf"],
                                      max_depth=p["max_depth"], random_state=SEED, n_jobs=1)
    return XGBClassifier(n_estimators=N_TREES, learning_rate=0.05, subsample=0.8, max_depth=p["max_depth"],
                         min_child_weight=p["min_child_weight"], random_state=SEED, n_jobs=1,
                         tree_method="hist", eval_metric="logloss")


def matrix(df: pd.DataFrame, version: str) -> np.ndarray:
    x = df[FEATURE_VERSIONS[version]].to_numpy(dtype=float)
    if np.isnan(x).any():
        raise AssertionError("a feature value is missing; the plan has no imputation step")
    return x


def fit(c: Candidate, train: pd.DataFrame, y: np.ndarray):
    assert_no_frozen(train, f"the fit of {c.id}")
    return make_estimator(c).fit(matrix(train, c.version), y.astype(int))


def predict(model, c: Candidate, df: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(matrix(df, c.version))[:, 1]


# ---------------------------------------------------------------- selection inside the training folds
def inner_score(y: np.ndarray, score: np.ndarray, project: np.ndarray) -> float:
    """The headline measure on the inner predictions: median within-project AUC, eligible projects."""
    t = pd.DataFrame({"y": y, "s": score, "p": project})
    aucs = [auc(g["y"], g["s"]) for _, g in t.groupby("p") if eligible_binary(g["y"])]
    if not aucs:
        raise AssertionError("no eligible training project: the inner score is undefined")
    return float(np.median(aucs))


def select(scores: dict[str, float], cands: list[Candidate]) -> Candidate:
    """The simplest candidate whose inner score is within TIE of the best one."""
    best = max(scores.values())
    return next(c for c in cands if scores[c.id] >= best - TIE - 1e-12)


def inner_predictions(train: pd.DataFrame, y: np.ndarray, fold: np.ndarray, cands: list[Candidate]) -> dict[str, np.ndarray]:
    """For every candidate, a prediction for every training row from a model that did not see its family."""
    oof = {c.id: np.full(len(train), np.nan) for c in cands}
    for j in sorted(set(fold)):
        tr, te = fold != j, fold == j
        for c in cands:
            oof[c.id][te] = predict(fit(c, train[tr], y[tr]), c, train[te])
    return oof


def choose(train: pd.DataFrame, label: str, inner_fold: dict, cands: list[Candidate]):
    y = train[label].to_numpy(dtype=float)
    fold = train["family"].map(inner_fold)
    if fold.isna().any():
        raise AssertionError("a training family has no inner fold in the fold plan")
    oof = inner_predictions(train, y, fold.to_numpy(dtype=int), cands)
    scores = {c.id: inner_score(y, oof[c.id], train["project"].to_numpy()) for c in cands}
    chosen = select(scores, cands)
    return chosen, scores, oof[chosen.id]


# ---------------------------------------------------------------- calibration (report only)
def log_odds(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def fit_platt(inner_scores: np.ndarray, y: np.ndarray) -> LogisticRegression:
    return LogisticRegression(C=1e6, max_iter=5000).fit(log_odds(inner_scores), y.astype(int))


# ---------------------------------------------------------------- baselines
def baseline_scores(name: str, train: pd.DataFrame, label: str, target: pd.DataFrame) -> np.ndarray:
    if name == "duration":
        return target["planned_duration_days"].to_numpy(dtype=float)
    if name == "successors":
        return target["n_succ"].to_numpy(dtype=float)
    if name == "source":
        return target["source"].map(train.groupby("source")[label].mean()).fillna(train[label].mean()).to_numpy(dtype=float)
    if name == "project_only":
        m = XGBClassifier(random_state=SEED, n_jobs=1, eval_metric="logloss", tree_method="hist", **V6_PARAMS)
        m.fit(train[PROJECT_FEATURES].to_numpy(dtype=float), train[label].to_numpy(dtype=int))
        return m.predict_proba(target[PROJECT_FEATURES].to_numpy(dtype=float))[:, 1]
    raise ValueError(name)


# ---------------------------------------------------------------- measures for one test project
def measure_project(g: pd.DataFrame, score: np.ndarray, label: str, with_c_index: bool) -> dict:
    """g: every plan row of one test project; score: one value per row of g."""
    lab = g[label].notna().to_numpy()
    y, s = g[label].to_numpy(dtype=float)[lab], score[lab]
    pos, tid = g["rel_position"].to_numpy()[lab], g["task_id"].to_numpy()[lab]
    n, elig = int(lab.sum()), eligible_binary(y)
    out = {"n": n, "plan_n": int(len(g)), "eligible": elig, "base_rate": float(y.mean()),
           "auc": auc(y, s) if elig else np.nan}
    # view 1: the labelled activities ranked among themselves (the top-10% table of E2b)
    order, (k10, k20) = platform_order(s, pos, tid), cut_sizes(n)
    out.update(top10_rate=top_rate(y, order, k10), top20_rate=top_rate(y, order, k20))
    for name, k in (("10", k10), ("20", k20)):
        out[f"tied_at_{name}"], out[f"tied_at_{name}_above"] = ties_at_cut(s, k)
    # view 2: the whole plan ranked as the platform does; the bands are read on the labelled activities
    b = bands(score, g["rel_position"].to_numpy(), g["task_id"].to_numpy())[lab]
    for name in BAND_NAMES:
        out[f"n_{name}"], out[f"grew_{name}"] = int((b == name).sum()), float(y[b == name].sum())
    for name, k in zip(("10", "20"), cut_sizes(len(g))):
        out[f"plan_tied_at_{name}"], out[f"plan_tied_at_{name}_above"] = ties_at_cut(score, k)
    if with_c_index:
        r = g["ratio"].to_numpy(dtype=float)[lab]
        ok = ~np.isnan(r)
        out["c_index"] = c_index(r[ok], s[ok]) if eligible_ratio(r[ok]) else np.nan
    return out


# ---------------------------------------------------------------- one outer split
def run_split(plan: pd.DataFrame, label: str, r: int, k: int, folds: dict, describe: bool, with_c_index: bool) -> dict:
    cands = candidates()
    pop = plan[plan[label].notna()]
    outer = folds["outer"][r]
    train = pop[pop["family"].map(outer) != k].reset_index(drop=True)
    target = plan[plan["family"].map(outer) == k].reset_index(drop=True)      # the whole plan of the test projects
    if set(train["family"]) & set(target["family"]):
        raise AssertionError("a family is on both sides of the split")
    y = train[label].to_numpy(dtype=float)
    chosen, scores, inner = choose(train, label, folds["inner"][r][k], cands)

    out_scores: dict[str, np.ndarray] = {}
    for c in (cands if describe else [chosen]):
        s = predict(fit(c, train, y), c, target)
        if describe:                                     # single candidates: for the description of the main run only
            out_scores[f"cand:{c.id}"] = s
        if c == chosen:
            out_scores["model"] = s
    for b in BASELINES:
        out_scores[b] = baseline_scores(b, train, label, target)

    proj, pooled = [], []
    lab = target[label].notna().to_numpy()
    for v, s in out_scores.items():
        full = not v.startswith("cand:")
        for p, idx in target.groupby("project", sort=True).indices.items():
            g = target.iloc[idx]
            if g[label].notna().sum() == 0:
                continue
            if full:
                m = measure_project(g, s[idx], label, with_c_index and v in ("model", *RULES))
            else:                                                             # a single candidate: the AUC only
                gl = g[label].notna().to_numpy()
                yy = g[label].to_numpy(dtype=float)[gl]
                m = {"eligible": eligible_binary(yy), "auc": auc(yy, s[idx][gl]) if eligible_binary(yy) else np.nan}
            proj.append({"repeat": r, "fold": k, "variant": v, "project": p, "source": g["source"].iloc[0],
                         "family": g["family"].iloc[0], **m})
        if full:
            t = target[lab].assign(_s=s[lab])
            for src, g in [("all", t), *t.groupby("source")]:
                if g[label].nunique() == 2:
                    pooled.append({"repeat": r, "fold": k, "variant": v, "source": src, "auc": auc(g[label], g["_s"])})

    p_cal = fit_platt(inner, y).predict_proba(log_odds(out_scores["model"][lab]))[:, 1]
    t = target[lab].assign(_raw=out_scores["model"][lab], _cal=p_cal)
    calib = [{"repeat": r, "fold": k, "source": src, "n": int(len(g)), "sum_calibrated": float(g["_cal"].sum()),
              "sum_raw": float(g["_raw"].sum()), "sum_observed": float(g[label].sum())} for src, g in t.groupby("source")]
    sel = {"repeat": r, "fold": k, "chosen": chosen.id, "algo": chosen.algo, "version": chosen.version,
           "inner_score_chosen": scores[chosen.id], "inner_score_best": max(scores.values()),
           "within_tie_of_best": int(sum(v >= max(scores.values()) - TIE - 1e-12 for v in scores.values())),
           "train_projects": int(train["project"].nunique()), "train_rows": int(len(train))}
    return {"proj": proj, "pooled": pooled, "calib": calib, "sel": sel}


def run_analysis(plan: pd.DataFrame, label: str, folds: dict, jobs: int, describe: bool, with_c_index: bool) -> dict:
    tasks = [(r, k) for r in range(folds["n_repeats"]) for k in range(folds["n_outer_folds"])]
    parts = joblib.Parallel(n_jobs=jobs, verbose=5)(
        joblib.delayed(run_split)(plan, label, r, k, folds, describe, with_c_index) for r, k in tasks)
    return {"proj": pd.DataFrame([x for p in parts for x in p["proj"]]),
            "pooled": pd.DataFrame([x for p in parts for x in p["pooled"]]),
            "calib": pd.DataFrame([x for p in parts for x in p["calib"]]),
            "sel": pd.DataFrame([p["sel"] for p in parts])}


# ---------------------------------------------------------------- from the splits to the reported numbers
def per_project(proj: pd.DataFrame, n_repeats: int) -> pd.DataFrame:
    """One row per variant and project: the mean over the repeats (a project is tested once per repeat)."""
    counts = proj.groupby(["variant", "project"]).size()
    if not (counts == n_repeats).all():
        raise AssertionError("every project must be tested exactly once in every repeat")
    num = [c for c in proj.columns if c not in ("repeat", "fold", "variant", "project", "source", "family", "eligible")]
    out = proj.groupby(["variant", "project", "source", "family"], as_index=False)[num].mean()
    elig = proj.groupby(["variant", "project"])["eligible"].agg(["min", "max"])
    if not (elig["min"] == elig["max"]).all():
        raise AssertionError("eligibility of a project must not change between repeats")
    return out.merge(elig["max"].rename("eligible").reset_index(), on=["variant", "project"])


def paired_family_once(a: pd.Series, b: pd.Series, fam: dict) -> dict:
    d = family_once((a - b).dropna(), fam)
    return paired(d, pd.Series(0.0, index=d.index))


def summarise_bands(t: pd.DataFrame) -> dict:
    """t: the per-project rows of one variant. Bands set on the whole plan, read on the labelled activities."""
    n = float(t["n"].sum())
    out = {"labelled_activities": int(round(n)), "grew_rate": round(float((t["base_rate"] * t["n"]).sum() / n), 3),
           "share_flagged": round(float((t["n_high"].sum() + t["n_medium"].sum()) / n), 3)}
    for b in BAND_NAMES:
        nb = float(t[f"n_{b}"].sum())
        rate = t[f"grew_{b}"] / t[f"n_{b}"].where(t[f"n_{b}"] > 0)
        ratio = (rate / t["base_rate"].where(t["base_rate"] > 0)).dropna()
        out[b] = {"share_of_labelled": round(nb / n, 3),
                  "grew_rate": round(float(t[f"grew_{b}"].sum() / nb), 3) if nb else None,
                  "median_ratio_to_project_rate": round(float(ratio.median()), 2) if len(ratio) else None,
                  "projects_with_the_band": int(len(ratio))}
    return out


def top10_table(pp: pd.DataFrame, variants: list[str]) -> list[dict]:
    rows = []
    for p, g in pp[pp["variant"].isin(variants)].groupby("project", sort=True):
        first = g.iloc[0]
        row = {"project": p, "source": first["source"], "labelled": int(round(first["n"])),
               "plan_activities": int(round(first["plan_n"])), "eligible": bool(first["eligible"]),
               "grew_rate": round(float(first["base_rate"]), 3)}
        for v in variants:
            x = g[g["variant"] == v].iloc[0]
            row[v] = {"top10_grew_rate": round(float(x["top10_rate"]), 3),
                      "lift": round(float(x["top10_rate"] / x["base_rate"]), 2) if x["base_rate"] > 0 else None,
                      "tied_at_10_cut": round(float(x["tied_at_10"]), 1), "tied_at_20_cut": round(float(x["tied_at_20"]), 1),
                      "plan_tied_at_10_cut": round(float(x["plan_tied_at_10"]), 1),
                      "plan_tied_at_20_cut": round(float(x["plan_tied_at_20"]), 1)}
        rows.append(row)
    return rows


def summarise(pp: pd.DataFrame, fam: dict, exclude: frozenset = frozenset()) -> dict:
    """Headline, the rule, the gate and the paired results. `pp` is per_project() of one analysis."""
    kept = pp[~pp["project"].isin(exclude)]
    elig = kept[kept["eligible"]]
    a = {v: elig[elig["variant"] == v].set_index("project")["auc"] for v in MAIN_VARIANTS}
    of_model = elig[elig["variant"] == "model"].set_index("project")
    src, n_act = of_model["source"], of_model["n"]

    def block(v: str, projects) -> dict:                 # every number with the projects and activities behind it
        return {**boot_median(a[v][projects]), "activities": int(round(n_act[projects].sum()))}
    headline = {v: {"all": block(v, src.index),
                    "by_source": {("bhd" if s == "own" else s): block(v, src[src == s].index) for s in sorted(src.unique())},
                    "each_family_once": boot_median(family_once(a[v], fam))} for v in MAIN_VARIANTS}
    rule = stronger_rule({r: a[r] for r in RULES})
    strongest = max(["successors", "duration", "project_only", "source"], key=lambda b: float(a[b].median()))
    lower = headline["model"]["all"]["_lower"]
    return {"eligible_projects": sorted(a["model"].index), "eligible_families": int(a["model"].index.map(fam).nunique()),
            "within_project_auc": headline,
            "rule": {"chosen": rule, "medians": {r: headline[r]["all"]["median"] for r in RULES},
                     "how": "higher median within-project AUC of the two rules; number of successors if equal"},
            "gate": gate(a["model"], a[rule]),
            "gate_as_written_on_2_12_description_only": {
                "what": "the unpaired wording that the entry of 16.12.2026 replaced: the lower bound of the model's "
                        "interval above 0.5 and above the median of the strongest of the four baselines",
                "strongest_baseline": strongest, "its_median": headline[strongest]["all"]["median"],
                "model_lower_bound": round(lower, 4),
                "would_pass": bool(lower > 0.5 and lower > float(a[strongest].median()))},
            "paired": {f"model - {r}": {"projects": paired(a["model"], a[r]),
                                        "each_family_once": paired_family_once(a["model"], a[r], fam)} for r in RULES}}


def report(res: dict, fam: dict, n_repeats: int, label: str, main: bool) -> tuple[dict, pd.DataFrame]:
    pp = per_project(res["proj"], n_repeats)
    full = pp[pp["variant"].isin(MAIN_VARIANTS)]
    out = {"label": label, "projects": int(full["project"].nunique()),
           "labelled_activities": int(round(full.loc[full["variant"] == "model", "n"].sum())),
           **summarise(full, fam)}
    rule = out["rule"]["chosen"]
    sel = res["sel"]
    out["selection"] = {
        "splits": int(len(sel)), "by_algorithm": dict(Counter(sel["algo"]).most_common()),
        "by_feature_version": dict(Counter(sel["version"]).most_common()),
        "by_candidate": dict(Counter(sel["chosen"]).most_common()),
        "inner_score_chosen_median": round(float(sel["inner_score_chosen"].median()), 4),
        "inner_score_best_median": round(float(sel["inner_score_best"].median()), 4),
        "candidates_within_tie_of_best_median": float(sel["within_tie_of_best"].median())}
    pooled = res["pooled"]
    out["pooled_auc_median_over_splits"] = {
        v: {("bhd" if s == "own" else s): round(float(g["auc"].median()), 4) for s, g in pooled[pooled["variant"] == v].groupby("source")}
        for v in MAIN_VARIANTS}
    cal = res["calib"].groupby("source")[["n", "sum_calibrated", "sum_raw", "sum_observed"]].sum()
    out["calibration_report_only"] = {
        ("bhd" if s == "own" else s): {"mean_predicted_calibrated": round(float(x.sum_calibrated / x.n), 3),
                                        "mean_predicted_uncalibrated": round(float(x.sum_raw / x.n), 3),
                                        "observed_rate": round(float(x.sum_observed / x.n), 3)} for s, x in cal.iterrows()}
    out["top10_per_project"] = top10_table(full, ["model", *RULES])
    out["bands_on_the_whole_plan"] = {
        v: {"all": summarise_bands(full[full["variant"] == v]),
            **{("bhd" if s == "own" else s): summarise_bands(g) for s, g in full[full["variant"] == v].groupby("source")}}
        for v in ["model", rule]}
    if main:
        cand = pp[pp["variant"].str.startswith("cand:") & pp["eligible"]]
        chosen = Counter(sel["chosen"])
        out["single_candidates_description_only"] = [
            {"candidate": c.id, "median_within_project_auc": round(float(cand.loc[cand["variant"] == f"cand:{c.id}", "auc"].median()), 4),
             "times_chosen": int(chosen.get(c.id, 0))} for c in candidates()]
        ci = full[full["c_index"].notna()]
        out["c_index_on_the_ratio"] = {v: boot_median(ci.loc[ci["variant"] == v, "c_index"]) for v in ["model", *RULES]}
        out["S4_without_rehab2"] = summarise(full, fam, frozenset(S4_EXCLUDED))
    return public(out), full


# ---------------------------------------------------------------- the final model
def fit_final(plan: pd.DataFrame, folds: dict, label: str = "grew") -> tuple[dict, dict]:
    """The same selection procedure, once, on all the development projects. Never refitted."""
    cands = candidates()
    pop = plan[plan[label].notna()].reset_index(drop=True)
    y = pop[label].to_numpy(dtype=float)
    chosen, scores, inner = choose(pop, label, folds["final_inner"], cands)
    artifact = {"model": fit(chosen, pop, y), "calibrator": fit_platt(inner, y), "candidate": chosen.id,
                "feature_version": chosen.version, "features": FEATURE_VERSIONS[chosen.version], "label": label}
    best = max(scores.values())
    meta = {"candidate": chosen.id, "algorithm": chosen.algo, "feature_version": chosen.version,
            "features": FEATURE_VERSIONS[chosen.version], "trained_on": {"projects": int(pop["project"].nunique()),
                                                                           "activities": int(len(pop))},
            "inner_score_chosen": round(scores[chosen.id], 4), "inner_score_best": round(best, 4),
            "inner_scores": {c.id: round(scores[c.id], 4) for c in cands},
            "candidates_within_tie_of_best": [c.id for c in cands if scores[c.id] >= best - TIE - 1e-12]}
    return artifact, meta


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- main
def load_plan_table(path: Path, folds: dict) -> pd.DataFrame:
    plan = pd.read_csv(path, low_memory=False)
    assert_no_frozen(plan, "the E3 plan table")
    pf = folds["project_family"]
    if set(plan["project"]) != set(pf) or not (plan["project"].map(pf) == plan["family"]).all():
        raise AssertionError("the plan table and the fold plan do not describe the same projects and families")
    return plan


def config(folds: dict) -> dict:
    import sklearn
    import xgboost
    return {"entries": ["Plan — 2.12.2026 — E3", "Decisions — 16.12.2026 — The advisor's answers on the E3 plan"],
            "folds": f"{folds['n_repeats']} x {folds['n_outer_folds']} by family (outputs/e3_fold_plan.json); "
                     f"{folds['n_inner_folds']} inner folds by family",
            "candidates": [c.id for c in candidates()], "tie_rule": f"simplest within {TIE} of the best inner score",
            "trees": N_TREES, "seed": SEED, "bootstrap": "5,000 resamples over projects, percentile 95%",
            "eligibility": ">= 30 labelled activities and >= 5 in each class",
            "versions": {"numpy": np.__version__, "pandas": pd.__version__, "scikit-learn": sklearn.__version__,
                         "xgboost": xgboost.__version__}}


def run_all(plan: pd.DataFrame, folds: dict, dest: Path, jobs: int) -> dict:
    """The three analyses and the final model; writes the output files and returns the results."""
    fam = folds["project_family"]
    result, tables = {"config": config(folds)}, []
    for name, label in ANALYSES.items():
        print(f"[{name}] label = {label}", flush=True)
        main_run = name == "main"
        res = run_analysis(plan, label, folds, jobs, describe=main_run, with_c_index=main_run)
        result[name], table = report(res, fam, folds["n_repeats"], label, main_run)
        tables.append(table.assign(analysis=name))

    print("[final model]", flush=True)
    artifact, meta = fit_final(plan, folds)
    model_file = Path(dest) / MODEL_FILE
    joblib.dump(artifact, model_file, compress=3)
    result["final_model"] = {**meta, "file": MODEL_FILE,
                             "note": "the selection procedure run once on all the development projects; never refitted"}
    # the checksum is kept apart: the bytes of a saved model can differ between machines even when every
    # number agrees, and e3_results.json has to be comparable between the two runs (Roi's and Shira's)
    (Path(dest) / MODEL_CHECKSUM_FILE).write_text(json.dumps(
        {"file": MODEL_FILE, "sha256": sha256(model_file), "candidate": meta["candidate"],
         "trained_on": meta["trained_on"]}, indent=1) + "\n")
    pd.concat(tables, ignore_index=True).round(6).to_csv(Path(dest) / "e3_per_project.csv", index=False)
    (Path(dest) / "e3_results.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="E3: nested selection, baselines, the gate; development projects only")
    ap.add_argument("--jobs", type=int, default=-1, help="cores for the outer splits (default: all)")
    ap.add_argument("--data", default=str(OUT), help="folder that holds e3_plan_dev.csv")
    ap.add_argument("--write-to", default=str(OUT))
    args = ap.parse_args()
    folds = load_plan()
    check_plan(folds)
    plan = load_plan_table(Path(args.data) / PLAN_FILE, folds)
    result = run_all(plan, folds, Path(args.write_to), args.jobs)
    m = result["main"]
    print(json.dumps({"within_project_auc": {v: m["within_project_auc"][v]["all"] for v in MAIN_VARIANTS},
                      "rule": m["rule"], "gate": m["gate"], "selection": m["selection"]["by_algorithm"],
                      "final_model": result["final_model"]["candidate"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
