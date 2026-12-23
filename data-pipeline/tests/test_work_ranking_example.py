"""work_ranking_example: the shared example of PRED-23 is what the experiment code gives, and it is
sharp enough to tell the likely mistakes of a second implementation apart. Made-up plans only."""
import json
import re
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import work_ranking_example as W  # noqa: E402
from e3_metrics import cut_sizes, platform_order  # noqa: E402

COMMITTED = json.loads(W.EXAMPLE_FILE.read_text(encoding="utf-8"))
PLANS = {p["name"]: p for p in COMMITTED["plans"]}


# ---------------------------------------------------------------- a second implementation, plain Python
def _top10(n: int, half_up: bool = False) -> int:
    """A tenth of n, a half rounded to the even number, in whole numbers only."""
    q, r = divmod(n, 10)
    up = r >= 5 if half_up else r > 5 or (r == 5 and q % 2 == 1)
    return max(1, q + up)


def _top20(n: int, k10: int) -> int:
    q, r = divmod(n, 5)                    # a fifth of n is never exactly a half
    return max(k10, q + (r >= 3))


def _downstream(start: str, successors_of: dict) -> int:
    seen, todo = set(), [start]
    while todo:
        for s in successors_of[todo.pop()]:
            if s not in seen:
                seen.add(s)
                todo.append(s)
    return len(seen)


def plain(activities, mistake: str | None = None) -> dict:
    """The ranking written a second time without numpy or pandas, the way a server would write it.
    `mistake` switches on one wrong reading of the rule."""
    successors_of = {a["id"]: [] for a in activities}
    for a in activities:
        for p in a["predecessors"]:
            successors_of[p].append(a["id"])
    n_succ = {i: len(s) for i, s in successors_of.items()}
    if mistake == "counts predecessors":
        n_succ = {a["id"]: len(a["predecessors"]) for a in activities}
    if mistake == "counts everything downstream":
        n_succ = {i: _downstream(i, successors_of) for i in successors_of}

    def key(a):
        undated = a["planned_start"] is None
        start = 0 if undated else date.fromisoformat(a["planned_start"]).toordinal()
        text = a["name"]
        if mistake == "later start first":
            start = -start
        if mistake == "ignores the start":
            undated = start = 0
        if mistake == "undated first":
            undated = not undated
        if mistake == "ignores letter case":
            text = text.lower()
        if mistake == "reads digits as numbers":
            text = [(0, int(c), "") if c.isdigit() else (1, 0, c) for c in re.split(r"(\d+)", text)]
        if mistake == "orders by the id alone":
            return (-n_succ[a["id"]], undated, start, a["id"])
        zone = "" if mistake == "ignores the zone" else a["zone"]
        return (-n_succ[a["id"]], undated, start, text, zone, "" if mistake == "ignores the id" else a["id"])

    order = sorted(activities, key=key)
    n = len(order)
    k10 = _top10(n, half_up=mistake == "rounds a half up")
    k20 = k10 + k10 if mistake == "next 10% is another tenth" else _top20(n, k10)
    marks = ["top10"] * k10 + ["next10"] * (k20 - k10) + ["none"] * (n - k20)
    if mistake != "marks an activity with no successors":
        marks = [m if n_succ[a["id"]] else "none" for a, m in zip(order, marks)]
    return {"top10": k10, "top20": k20,
            "order": [{"id": a["id"], "rank": r, "successors": n_succ[a["id"]], "mark": m}
                      for r, (a, m) in enumerate(zip(order, marks), start=1)]}


MISTAKES = ["counts predecessors", "counts everything downstream", "later start first", "ignores the start",
            "undated first", "ignores letter case", "reads digits as numbers", "orders by the id alone",
            "ignores the zone", "ignores the id", "rounds a half up", "next 10% is another tenth",
            "marks an activity with no successors"]


# ---------------------------------------------------------------- the file and the code
def test_the_committed_file_is_exactly_what_the_code_gives():
    assert W.EXAMPLE_FILE.read_text(encoding="utf-8") == W.text(W.build())


def test_the_one_line_layout_does_not_change_the_content():
    assert json.loads(W.text(W.build())) == W.build()


def test_the_expected_ranking_comes_from_the_experiment_code():
    """Every plan again, straight from platform_order and cut_sizes, without the script's own rank().
    The experiments' third key is a number; the place by name, zone and id stands in for it."""
    for p in COMMITTED["plans"]:
        acts = sorted(p["activities"], key=lambda a: (a["name"], a["zone"], a["id"]))
        succ = [W.successors(acts)[a["id"]] for a in acts]
        order = platform_order(succ, W.positions(acts), range(len(acts)))
        k10, k20 = cut_sizes(len(acts))
        e = p["expected"]
        assert [o["id"] for o in e["order"]] == [acts[j]["id"] for j in order], p["name"]
        assert (e["top10"], e["top20"]) == (k10, k20), p["name"]
        band = ["top10"] * k10 + ["next10"] * (k20 - k10) + ["none"] * (len(acts) - k20)
        assert [o["mark"] for o in e["order"]] == [b if o["successors"] else "none" for b, o in zip(band, e["order"])]


def test_a_second_plain_implementation_gives_the_same_ranking():
    for p in COMMITTED["plans"]:
        assert plain(p["activities"]) == p["expected"], p["name"]


@pytest.mark.parametrize("mistake", MISTAKES)
def test_the_example_catches_this_mistake(mistake):
    wrong = [p["name"] for p in COMMITTED["plans"] if plain(p["activities"], mistake) != p["expected"]]
    assert wrong, f"no plan of the example tells '{mistake}' apart from the rule"


# ---------------------------------------------------------------- the cut sizes
def test_the_cut_table_is_the_experiment_code_for_every_size():
    t = COMMITTED["cut_sizes"]
    assert (t["n_from"], t["n_to"]) == (1, W.LARGEST_N) and len(t["top10"]) == len(t["top20"]) == W.LARGEST_N
    for n in range(1, W.LARGEST_N + 1):
        assert (t["top10"][n - 1], t["top20"][n - 1]) == cut_sizes(n), n


def test_the_cut_sizes_in_whole_numbers():
    """The same sizes without decimal fractions: the formula a server can use."""
    for n in range(1, W.LARGEST_N + 1):
        k10 = _top10(n)
        assert (k10, _top20(n, k10)) == cut_sizes(n), n


def test_rounding_a_half_up_differs_at_25_and_every_20_after():
    t = COMMITTED["cut_sizes"]
    assert t["top10_differs_from_rounding_a_half_up_at"] == list(range(25, W.LARGEST_N + 1, 20))
    assert t["top10"][25 - 1] == 2 and t["top10"][45 - 1] == 4 and t["top10"][35 - 1] == 4
    assert all(round(0.20 * n) == int(0.20 * n + 0.5) for n in range(1, W.LARGEST_N + 1))   # the 20% cut never differs


# ---------------------------------------------------------------- the plans
def test_the_plans_are_well_formed():
    for p in COMMITTED["plans"]:
        acts, e = p["activities"], p["expected"]
        ids = [a["id"] for a in acts]
        start = {a["id"]: a["planned_start"] for a in acts}
        assert len(set(ids)) == len(ids), p["name"]
        assert p["name"] == "undated" or all(start.values()), p["name"]
        for a in acts:
            assert all(q in start and (not start[q] or start[q] <= start[a["id"]]) for q in a["predecessors"]), a["id"]
        assert [o["rank"] for o in e["order"]] == list(range(1, len(acts) + 1))
        assert sorted(o["id"] for o in e["order"]) == sorted(ids)
        if len(acts) > 1:
            assert ids != [o["id"] for o in e["order"]], f"{p['name']}: the file lists the activities in ranked order"


def test_the_plans_hold_the_cases_they_are_there_for():
    def across(name, k):                      # the last activity inside the cut and the first one outside
        o = PLANS[name]["expected"]["order"]
        start = {a["id"]: a["planned_start"] for a in PLANS[name]["activities"]}
        a, b = o[k - 1], o[k]
        return a["successors"] == b["successors"], start[a["id"]] == start[b["id"]]

    b = PLANS["building_24"]["expected"]
    assert across("building_24", b["top10"]) == (True, False)       # the planned start decides
    assert across("building_24", b["top20"]) == (True, True)        # the name decides
    assert [o["id"] for o in b["order"][:5]] == ["f1-frame", "f2-frame", "f3-frame", "f4-frame", "f1-electrical"]

    t = PLANS["twenty_five"]["expected"]
    assert len(PLANS["twenty_five"]["activities"]) == 25 and (t["top10"], t["top20"]) == (2, 5)
    assert [o["mark"] for o in t["order"][:3]] == ["top10", "top10", "next10"]
    assert [o["successors"] for o in t["order"][:3]] == [5, 4, 3]   # no tie on the 10% cut: only rounding decides

    same = PLANS["same_start"]
    name = {a["id"]: a["name"] for a in same["activities"]}
    order = [o["id"] for o in same["expected"]["order"]]
    assert [name[i] for i in order] == ["a", "0z", "A1", "B-2", "Z1", "_x", "a10", "a9", "last"] + ["same"] * 4 + ["\u05d0", "\u05d1"]
    assert order[9:13] == ["m6", "m7", "m2", "m1"]                  # one name: the zone, then the id
    assert [o["mark"] for o in same["expected"]["order"][:3]] == ["top10", "none", "none"] and same["expected"]["top20"] == 3

    assert [(o["id"], o["successors"]) for o in PLANS["undated"]["expected"]["order"]] == \
        [("dated-hub", 2), ("undated-hub", 2), ("dated-late", 1), ("undated", 1), ("x1", 0), ("x2", 0), ("x3", 0)]

    u = PLANS["uuid_ids"]
    first = u["expected"]["order"][0]["id"]
    starts = sorted(a["planned_start"] for a in u["activities"])
    assert next(a for a in u["activities"] if a["id"] == first)["planned_start"] == starts[3]   # not an early one

    assert [(o["id"], o["mark"]) for o in PLANS["three"]["expected"]["order"]] == \
        [("demolish", "top10"), ("rewire", "none"), ("paint", "none")]
    assert PLANS["one"]["expected"]["order"][0]["mark"] == "none"      # nothing depends on it


def test_the_open_part_of_the_building_is_ranked_as_its_own_list():
    whole = {a["id"]: a for a in PLANS["building_24"]["activities"]}
    part = PLANS["building_open_13"]
    assert sorted(a["id"] for a in part["activities"]) == sorted(W.BUILDING_STILL_OPEN)
    for a in part["activities"]:
        assert a["planned_start"] == whole[a["id"]]["planned_start"]
        assert a["predecessors"] == [q for q in whole[a["id"]]["predecessors"] if q in W.BUILDING_STILL_OPEN]
    # an open activity keeps all its successors: whatever waits for it is open as well
    n_whole = {o["id"]: o["successors"] for o in PLANS["building_24"]["expected"]["order"]}
    assert all(o["successors"] == n_whole[o["id"]] for o in part["expected"]["order"])
    assert [o["id"] for o in part["expected"]["order"] if o["mark"] != "none"] == ["f4-frame", "f3-electrical", "f3-plumbing"]


def test_the_planned_position_orders_like_the_planned_start():
    for p in COMMITTED["plans"]:
        acts = [a for a in p["activities"] if a["planned_start"]]
        succ, ids = W.successors(p["activities"]), np.array([a["id"] for a in acts])
        score = [succ[i] for i in ids]
        days = [date.fromisoformat(a["planned_start"]).toordinal() for a in acts]
        assert list(platform_order(score, W.positions(acts), ids)) == list(platform_order(score, days, ids))


# ---------------------------------------------------------------- what the script refuses
def test_the_script_refuses_a_plan_it_does_not_define():
    a, b = W._act("a", 0), W._act("b", 1, ["a"])
    assert W.rank([a, b])["order"][0]["id"] == "a"
    with pytest.raises(ValueError, match="twice"):
        W.rank([a, dict(a)])
    with pytest.raises(ValueError, match="not in the list"):
        W.rank([b])
    with pytest.raises(ValueError, match="listed twice"):
        W.rank([a, {**b, "predecessors": ["a", "a"]}])


def test_the_file_says_what_it_leaves_open():
    assert "completed activities" in COMMITTED["not_decided_here"]
    assert "do not edit by hand" in COMMITTED["about"]
