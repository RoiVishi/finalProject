"""E3 measures: everything that turns scores into the numbers of the plan. No model code here.

Plan entry of 2.12.2026 (sections 7, 9, 10, 11) as changed by the decisions entry of 16.12.2026
(the paired gate, the tie-break in every top-10% measure, the tie counts).

  within-project AUC      the headline; a tie in the score counts as half (the usual AUC)
  the platform's order    score, highest first; ties by earlier rel_position; what is still tied, by
                          task id, only so that the order is the same on every machine
  bands                   high = the top 10% of the activities, medium = the next 10%
  ties at a cut-off       how many activities share the score that sits on the cut-off
  median with interval    bootstrap over projects (5,000 resamples, fixed seed), percentile 95%
  paired difference       per project, a - b; median of the differences, same bootstrap
  the gate (PRED-22)      lower bound of the model's interval above 0.5, AND lower bound of the
                          interval of the median paired difference (model - rule) above 0
  C-index                 inside a project, over the pairs with different ratios: the share ranked in
                          the right order, a tie in the score counting as half
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

SEED = 42
N_BOOT = 5000
HIGH_SHARE, FLAGGED_SHARE = 0.10, 0.20
RULES = ["successors", "duration"]            # the order matters: successors wins a tie (section 7)


# ---------------------------------------------------------------- order, bands, ties
def platform_order(score, rel_position, task_id) -> np.ndarray:
    """Positions of the activities from first to last as the platform lists them."""
    t = pd.DataFrame({"s": np.asarray(score, dtype=float), "p": np.asarray(rel_position, dtype=float),
                      "t": np.asarray(task_id)})
    return t.sort_values(["s", "p", "t"], ascending=[False, True, True], kind="stable").index.to_numpy()


def cut_sizes(n: int) -> tuple[int, int]:
    """How many activities are 'high' (top 10%) and how many are flagged at all (top 20%)."""
    k10 = max(1, int(round(HIGH_SHARE * n)))
    return k10, max(k10, int(round(FLAGGED_SHARE * n)))


def bands(score, rel_position, task_id) -> np.ndarray:
    """'high' / 'medium' / 'low' for every activity, by rank inside the rows given."""
    n = len(score)
    k10, k20 = cut_sizes(n)
    out = np.full(n, "low", dtype=object)
    order = platform_order(score, rel_position, task_id)
    out[order[:k10]] = "high"
    out[order[k10:k20]] = "medium"
    return out


def ties_at_cut(score, k: int) -> tuple[int, int]:
    """(activities sharing the score on the cut-off, how many of them are above it).
    (0, 0) when the k-th and the (k+1)-th activity have different scores: the cut-off splits no tie."""
    s = np.sort(np.asarray(score, dtype=float))[::-1]
    if k <= 0 or k >= len(s) or s[k - 1] != s[k]:
        return 0, 0
    same = s == s[k - 1]
    return int(same.sum()), int(same[:k].sum())


def top_rate(y, order: np.ndarray, k: int) -> float:
    return float(np.asarray(y, dtype=float)[order[:k]].mean())


# ---------------------------------------------------------------- per-project measures
def auc(y, score) -> float:
    return float(roc_auc_score(np.asarray(y).astype(int), np.asarray(score, dtype=float)))


def c_index(ratio, score) -> float:
    """Share of the pairs with different ratios that the score ranks in the right order."""
    r, s = np.asarray(ratio, dtype=float), np.asarray(score, dtype=float)
    higher = r[:, None] > r[None, :]                      # every unordered pair with different ratios, once
    right = (s[:, None] > s[None, :]) & higher
    tied = (s[:, None] == s[None, :]) & higher
    return float((right.sum() + 0.5 * tied.sum()) / higher.sum())


# ---------------------------------------------------------------- summaries over projects
def boot_median(values, seed: int = SEED) -> dict:
    """Median over the units given, with a 95% bootstrap interval over the units."""
    x = np.asarray(pd.Series(values, dtype=float).dropna())
    if len(x) == 0:
        return {"n": 0, "median": None, "ci95": None}
    meds = np.median(np.random.default_rng(seed).choice(x, size=(N_BOOT, len(x)), replace=True), axis=1)
    lo, hi = np.quantile(meds, [0.025, 0.975])
    return {"n": int(len(x)), "median": round(float(np.median(x)), 4), "ci95": [round(float(lo), 4), round(float(hi), 4)],
            "_lower": float(lo)}


def family_once(values: pd.Series, family: dict) -> pd.Series:
    """One value per family: the median of its projects. `values` is indexed by project."""
    v = pd.Series(values, dtype=float).dropna()
    return v.groupby(v.index.map(family)).median()


def paired(a: pd.Series, b: pd.Series, seed: int = SEED) -> dict:
    """Per project a - b; the median of the differences with its interval, and where a is better."""
    d = (pd.Series(a, dtype=float) - pd.Series(b, dtype=float)).dropna()
    out = boot_median(d, seed)
    return {"n": out["n"], "median_diff": out["median"], "ci95": out["ci95"], "a_better": int((d > 0).sum()),
            "equal": int((d == 0).sum()), "_lower": out.get("_lower")}


def stronger_rule(by_rule: dict[str, pd.Series]) -> str:
    """The rule with the higher median within-project AUC; number of successors when they are equal."""
    med = {r: float(pd.Series(by_rule[r], dtype=float).median()) for r in RULES}
    return max(RULES, key=lambda r: med[r])        # max keeps the first of equal values: successors


def gate(model: pd.Series, rule: pd.Series) -> dict:
    """PRED-22 as fixed on 16.12.2026. Both series are indexed by project, eligible projects only."""
    own = boot_median(model)
    diff = paired(model, rule)
    a = own["_lower"] is not None and own["_lower"] > 0.5
    b = diff["_lower"] is not None and diff["_lower"] > 0.0
    return {"passes": bool(a and b),
            "a_model_lower_bound_above_0.5": bool(a), "a_model_median": own["median"], "a_model_ci95": own["ci95"],
            "b_paired_lower_bound_above_0": bool(b), "b_median_diff": diff["median_diff"], "b_ci95": diff["ci95"],
            "b_projects_model_better": diff["a_better"], "n_projects": own["n"]}


def public(d: dict) -> dict:
    """Drops the unrounded helper values before a summary is written to a file."""
    return {k: (public(v) if isinstance(v, dict) else v) for k, v in d.items() if not k.startswith("_")}
