"""E3 features: the six plan-time features as they are (version A) and as a percentile inside the
project (version B). Plan entry of 2.12.2026, section 3; advisor item 1e.

This module has no heavy imports on purpose: the service has to compute version B with the same
function, on the customer's whole plan (a parity test compares the two once the service does).

Version B. The percentile of an activity is the share of the plan's activities with a smaller value,
plus half the share with an equal value. The activity itself is one of the "equal" ones, so a value
shared by every activity gives 0.5, and the result is always strictly between 0 and 1.
It must be computed over ALL the work activities of the plan with a planned duration above zero,
labelled or not: in BHD only about a fifth of them are labelled, mostly early and short ones, so a
percentile over the labelled rows alone would be a different feature from the one the service sees.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RAW_FEATURES = ["planned_duration_days", "rel_position", "n_pred", "n_succ", "upstream_cnt", "downstream_cnt"]
RELATIVE_OF = [f for f in RAW_FEATURES if f != "rel_position"]       # rel_position is already relative
PCT_PREFIX = "pct_"
VERSION_A = list(RAW_FEATURES)
VERSION_B = ["rel_position"] + [PCT_PREFIX + f for f in RELATIVE_OF]
FEATURE_VERSIONS = {"A": VERSION_A, "B": VERSION_B}


def log1p_nonneg(x):
    """log(1 + x) after clipping at 0. Lives here, not in e3_model.py, so that a saved model can be loaded
    from any script (a function defined in the script that was run cannot be found again)."""
    return np.log1p(np.clip(x, 0, None))


def mid_rank_percentile(values) -> np.ndarray:
    """(number smaller + half the number equal, itself included) / number of values.
    Missing values stay missing and are not counted."""
    v = pd.Series(values, dtype=float).reset_index(drop=True)
    n = int(v.notna().sum())
    if n == 0:
        return np.full(len(v), np.nan)
    return ((v.rank(method="average") - 0.5) / n).to_numpy()


def add_relative_features(plan: pd.DataFrame, by: str = "project") -> pd.DataFrame:
    """Adds pct_<feature> for the five non-relative features, computed inside each project over the
    rows given. The caller must pass the whole plan (see the module docstring)."""
    out = plan.copy()
    for f in RELATIVE_OF:
        out[PCT_PREFIX + f] = plan.groupby(by, sort=False)[f].transform(mid_rank_percentile)
    return out
