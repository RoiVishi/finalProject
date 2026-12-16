"""e3_folds: whole families, inner folds inside the training side, nothing frozen, and the committed file."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from e3_folds import FOLD_FILE, check_plan, development_families, load_plan, make_plan  # noqa: E402
from frozen import frozen_projects  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "outputs"


def _families(n=11):
    pf = {f"syn::p{i:02d}": f"S{i:02d}" for i in range(n)}
    pf["syn::twin"] = "S00"                                               # one family with two projects
    return pf


def test_plan_is_deterministic_and_well_formed():
    pf = _families()
    plan = make_plan(pf, n_repeats=3)
    assert plan == make_plan(pf, n_repeats=3)
    check_plan(plan)
    assert plan["n_families"] == 11 and len(plan["outer"]) == 3 and len(plan["inner"][0]) == 5
    assert plan["outer"][0] != plan["outer"][1]                           # the repeats differ


def test_no_family_on_both_sides_and_inner_folds_stay_inside_training():
    pf = _families()
    plan = make_plan(pf, n_repeats=2)
    for r, outer in enumerate(plan["outer"]):
        assert outer[pf["syn::twin"]] == outer[pf["syn::p00"]]            # the two projects of S00 go together
        for k in range(5):
            test = {f for f, fold in outer.items() if fold == k}
            inner = plan["inner"][r][k]
            assert not (set(inner) & test)                                # no test family in the selection folds
            assert set(inner) | test == set(outer)
            assert set(inner.values()) == {0, 1, 2, 3}


def test_check_plan_rejects_a_broken_plan():
    plan = make_plan(_families(), n_repeats=1)
    leaky = json.loads(json.dumps(plan))
    test_family = next(f for f, fold in leaky["outer"][0].items() if fold == 0)
    leaky["inner"][0][0][test_family] = 0                                 # a test family slips into the selection
    with pytest.raises(AssertionError):
        check_plan(leaky)
    frozen = json.loads(json.dumps(plan))
    frozen["project_family"][sorted(frozen_projects())[0]] = "S00"
    with pytest.raises(AssertionError):
        check_plan(frozen)


def test_the_committed_plan():
    plan = load_plan()
    check_plan(plan)
    dev = json.loads((OUT / "frozen_test_set.json").read_text())["development"]
    projects = set(dev["dslib"]["projects"]) | set(dev["bhd_projects"])
    assert set(plan["project_family"]) == projects and len(projects) == 32
    assert plan["n_families"] == 25 and plan["n_repeats"] == 10 and plan["n_outer_folds"] == 5
    assert not (set(plan["project_family"]) & frozen_projects())
    assert all(sorted(o.values()).count(k) == 5 for o in plan["outer"] for k in range(5))   # 25 families, 5 per fold
    assert plan["project_family"] == development_families()


def test_the_committed_plan_is_what_the_code_gives():
    """Holds under the pinned numpy of requirements.txt; the FILE is the plan if a later numpy differs."""
    assert make_plan(development_families()) == load_plan(FOLD_FILE)
