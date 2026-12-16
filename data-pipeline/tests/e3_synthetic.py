"""Made-up plans for the E3 tests. Nothing here comes from a real project."""
import numpy as np
import pandas as pd

from e3_dataset import add_labels
from e3_features import add_relative_features
from e3_folds import make_plan


def synthetic_plan(n_families=12, seed=0, signal=1.5, labelled_share=0.7) -> pd.DataFrame:
    """Two sources; some families hold two projects; the label depends on n_succ and on the duration
    relative to the project, so both a rule and a model have something to find."""
    rng = np.random.default_rng(seed)
    rows, pid = [], 0
    for f in range(n_families):
        for _ in range(2 if f % 4 == 0 else 1):
            n = int(rng.integers(60, 140))
            scale = float(rng.choice([1, 5, 20]))                         # projects differ in their units
            dur = np.round(rng.gamma(2.0, 3.0, n) * scale) + 1
            succ = rng.poisson(1.5, n).astype(float)
            pos = np.sort(rng.random(n))
            z = signal * (succ - 1.5) / 1.2 + 0.8 * (np.log(dur / scale) - 1.5) + rng.normal(0, 1.5, n)
            grew = (z > np.quantile(z, 0.6)).astype(float)
            labelled = rng.random(n) < (1.0 if f % 2 == 0 else labelled_share)
            running = ~labelled & (rng.random(n) < 0.2) & (f % 2 == 1)
            planned_wd = np.maximum(1.0, np.round(dur / scale))
            actual_wd = planned_wd * np.where(grew == 1, rng.choice([1.1, 1.5, 3.0], n), rng.choice([0.8, 1.0], n))
            rows.append(pd.DataFrame({
                "project": f"syn::p{pid:02d}", "source": "dslib" if f % 2 == 0 else "own", "family": f"S{f:02d}",
                "task_id": np.arange(n), "planned_duration_days": dur, "rel_position": pos,
                "n_pred": rng.poisson(1.5, n).astype(float), "n_succ": succ,
                "upstream_cnt": rng.poisson(8, n).astype(float), "downstream_cnt": succ * 3 + rng.poisson(2, n),
                "proj_n_tasks": float(n), "proj_span_days": float(n * scale),
                "grew": np.where(labelled, grew, np.nan), "planned_wd": planned_wd,
                "actual_wd": np.where(labelled, np.round(actual_wd), np.nan), "running_overrun": running}))
            pid += 1
    return add_relative_features(add_labels(pd.concat(rows, ignore_index=True)))


def synthetic_folds(plan: pd.DataFrame, n_repeats=2) -> dict:
    pf = plan.drop_duplicates("project").set_index("project")["family"].to_dict()
    return make_plan(pf, n_repeats=n_repeats)
