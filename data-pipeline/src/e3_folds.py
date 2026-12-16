"""E3 folds: one fixed plan, written to a committed file and reused by every model and baseline.

Plan entry of 2.12.2026, section 2 (outer folds) and section 4 (selection inside the training folds).

  outer         10 repeats x 5 folds by family over the 25 development families. A family is whole in
                one fold, so no schedule family is ever on both sides of a split (advisor item 4).
  inner         for every outer split, the training families are divided into 4 folds by family.
                The candidates are compared on these folds only.
  final_inner   4 folds by family over all 25 families, for the final model (the same selection
                procedure run once on all the development projects).

The plan of E2b cannot be reused: it was drawn over the 44 families of all 66 projects.

Why a file and not only a seed: numpy does not promise that a generator gives the same permutation in
every version. The file is the plan; the code only shows how it was made. It is generated once.

Inputs (committed): outputs/frozen_test_set.json ("development" block), outputs/project_families.json.
Output (committed): outputs/e3_fold_plan.json.   Run:  python src/e3_folds.py   (refuses to overwrite)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from frozen import FROZEN_FILE, frozen_projects  # noqa: E402

OUT = HERE.parent / "outputs"
FOLD_FILE = OUT / "e3_fold_plan.json"
SEED = 42                                   # the seed of the project (train_compare.SEED)
N_REPEATS, N_OUTER, N_INNER = 10, 5, 4


def development_families(frozen_file: Path = FROZEN_FILE, family_file: Path = OUT / "project_families.json") -> dict:
    """project -> family for the development projects only."""
    dev = json.loads(Path(frozen_file).read_text())["development"]
    fam = json.loads(Path(family_file).read_text())
    projects = sorted(dev["dslib"]["projects"]) + sorted(dev["bhd_projects"])
    return {p: fam[p] for p in projects}


def _assign(families: list[str], n_folds: int, seed: int) -> dict[str, int]:
    perm = np.random.default_rng(seed).permutation(sorted(families))
    return {str(f): i % n_folds for i, f in enumerate(perm)}


def make_plan(project_family: dict[str, str], n_repeats: int = N_REPEATS) -> dict:
    families = sorted(set(project_family.values()))
    outer, inner = [], []
    for r in range(n_repeats):
        o = _assign(families, N_OUTER, SEED + r)            # the construction of E2b, over the development families
        outer.append(o)
        inner.append([_assign([f for f in families if o[f] != k], N_INNER, SEED + 1000 * (r + 1) + k)
                      for k in range(N_OUTER)])
    return {"what": "E3 fold plan: family -> fold. Generated once by src/e3_folds.py; never regenerated.",
            "seed": SEED, "n_repeats": n_repeats, "n_outer_folds": N_OUTER, "n_inner_folds": N_INNER,
            "n_families": len(families), "project_family": dict(sorted(project_family.items())),
            "outer": outer, "inner": inner, "final_inner": _assign(families, N_INNER, SEED + 100_000)}


def load_plan(path: Path = FOLD_FILE) -> dict:
    if not Path(path).exists():
        raise FileNotFoundError(f"{path} is missing: it is a committed file; restore it from git")
    return json.loads(Path(path).read_text())


def check_plan(plan: dict, frozen_file: Path = FROZEN_FILE) -> None:
    """Structure of the plan: whole families, balanced folds, nothing frozen, inner folds inside training."""
    pf = plan["project_family"]
    families = sorted(set(pf.values()))
    leaked = sorted(set(pf) & frozen_projects(frozen_file))
    if leaked:
        raise AssertionError(f"frozen projects in the fold plan: {leaked}")
    if len(plan["outer"]) != plan["n_repeats"] or len(plan["inner"]) != plan["n_repeats"]:
        raise AssertionError("wrong number of repeats")
    for r, o in enumerate(plan["outer"]):
        if sorted(o) != families or set(o.values()) != set(range(plan["n_outer_folds"])):
            raise AssertionError(f"repeat {r}: every family must be in exactly one of the outer folds")
        for k, inn in enumerate(plan["inner"][r]):
            train = sorted(f for f in families if o[f] != k)
            if sorted(inn) != train or set(inn.values()) != set(range(plan["n_inner_folds"])):
                raise AssertionError(f"repeat {r}, fold {k}: the inner folds must cover the training families only")
    if sorted(plan["final_inner"]) != families:
        raise AssertionError("final_inner must cover every development family")


def main() -> int:
    if FOLD_FILE.exists():
        check_plan(load_plan())
        print(f"{FOLD_FILE} exists and is well formed; it is not regenerated.")
        return 0
    plan = make_plan(development_families())
    check_plan(plan)
    FOLD_FILE.write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {FOLD_FILE}: {plan['n_families']} families, {plan['n_repeats']} x {plan['n_outer_folds']} outer folds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
