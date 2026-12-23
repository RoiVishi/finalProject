"""PRED-23: the shared example of the ranking the platform shows. Made-up plans only, no data, no model.

The platform shows the rule of the experiments (number of direct successors) from the backend, where
it is written again in TypeScript (backend/src/tasks/work-ranking.ts). This script writes one file,
work_ranking_example.json at the top of the repository: a few made-up plans and the ranking that the
experiment code (e3_metrics: platform_order, bands, cut_sizes) gives each of them. The test here pins
the committed file to this code; a test in the backend can rank the same plans and compare.

What the file holds
  cut_sizes   for every plan size from 1 to 3000 (the largest plan in the corpus has 2035
              activities): how many activities are in the first 10% and how many in the first 20%
  plans       the made-up plans, and next to each the expected order: the number of successors of
              every activity, its place and its mark

The rule, as the experiments measured it (plan entry of 2.12.2026, sections 9 and 10; 16.12.2026)
  score       how many activities of the list name this one as a predecessor
  order       score, highest first; then the earlier planned start
  first 10%   max(1, round(0.10 n)) activities; round is Python's: a half goes to the even number,
              so 25 activities give 2 and not 3
  first 20%   max(first 10%, round(0.20 n)); the next 10% are the activities between the two

What the platform adds (Roi and Shira, 23.12.2026; PRs 84 and 85)
  - a tie on the start too goes to the name, then the zone, then the id, as plain text by character
    code. The experiments used the activity's number in the plan, which the platform does not have.
  - an activity with no planned start comes after the dated ones of the same score. The experiments
    had none.
  - an activity with no successors is never marked, and its place is not given to another.

Not decided here (waits for the advisor): whether completed activities are ranked. The example ranks
the list it is given.

Run:  python3 src/work_ranking_example.py            writes the file
      python3 src/work_ranking_example.py --check    writes nothing; fails if the file differs
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from e3_metrics import bands, cut_sizes, platform_order  # noqa: E402

EXAMPLE_FILE = HERE.parents[1] / "work_ranking_example.json"
LARGEST_N = 3000
DAY_ZERO = date(2027, 1, 4)                                   # a Monday; any date would do
MARKS = {"high": "top10", "medium": "next10", "low": "none"}  # the experiments' names -> neutral names


# ---------------------------------------------------------------- the made-up plans
def _act(i: str, day: int | None, preds=(), name: str | None = None, zone: str = "floor-1/zone-1") -> dict:
    return {"id": i, "name": i if name is None else name, "zone": zone,
            "planned_start": None if day is None else (DAY_ZERO + timedelta(days=day)).isoformat(),
            "predecessors": sorted(preds)}


def _building() -> list[dict]:
    """Four floors, six activities a floor; a floor's frame waits for the frame below."""
    out = []
    for f in range(1, 5):
        s = (f - 1) * 56
        out += [_act(f"f{f}-frame", s, [f"f{f - 1}-frame"] if f > 1 else []),
                _act(f"f{f}-plumbing", s + 48, [f"f{f}-frame"]),
                _act(f"f{f}-electrical", s + 48, [f"f{f}-frame"]),
                _act(f"f{f}-drywall", s + 80, [f"f{f}-plumbing", f"f{f}-electrical"]),
                _act(f"f{f}-hvac", s + 108, [f"f{f}-drywall"]),
                _act(f"f{f}-finishing", s + 128, [f"f{f}-hvac"])]
    return out


BUILDING_STILL_OPEN = ["f2-hvac", "f2-finishing", "f3-plumbing", "f3-electrical", "f3-drywall", "f3-hvac",
                       "f3-finishing", "f4-frame", "f4-plumbing", "f4-electrical", "f4-drywall", "f4-hvac",
                       "f4-finishing"]


def _building_open() -> list[dict]:
    """The thirteen activities of the building that are still open half-way, as a list of their own."""
    keep = set(BUILDING_STILL_OPEN)
    return [{**a, "predecessors": [p for p in a["predecessors"] if p in keep]}
            for a in _building() if a["id"] in keep]


def _twenty_five() -> list[dict]:
    """25 activities: s01 has 5 successors, s02 4, s03 3, s04 2, s05..s10 one each, the rest none."""
    pred = {}
    for first, last, p in [(6, 10, 1), (11, 14, 2), (15, 17, 3), (18, 19, 4), (20, 20, 5)]:
        pred.update({i: [p] for i in range(first, last + 1)})
    pred.update({i: [i - 15] for i in range(21, 26)})
    return [_act(f"s{i:02d}", 2 * (i - 1), [f"s{p:02d}" for p in pred.get(i, [])]) for i in range(1, 26)]


def _same_start() -> list[dict]:
    """One planned start and no successors but one: the name, the zone and the id order the rest."""
    names = ["a9", "a10", "B-2", "Z1", "_x", "A1", "\u05d1", "\u05d0", "0z", "a"]
    out = [_act(f"n{9 - k}", 0, name=x) for k, x in enumerate(names)]
    return out + [_act("m1", 0, name="same", zone="floor-2/zone-1"), _act("m2", 0, name="same", zone="floor-1/zone-2"),
                  _act("m7", 0, name="same"), _act("m6", 0, name="same"), _act("last", 0, ["n0"])]


def _undated() -> list[dict]:
    """Two activities with no planned start: last among those of their score, not last of all."""
    return [_act("dated-late", 205), _act("undated", None), _act("undated-hub", None), _act("dated-hub", 200),
            _act("x1", 210, ["undated-hub", "dated-hub"]), _act("x2", 220, ["undated-hub", "dated-hub"]),
            _act("x3", 230, ["dated-late", "undated"])]


def _uuid_ids() -> list[dict]:
    """Eight activities whose ids look like the platform's; a later activity has the most successors."""
    u = {k: f"00000000-0000-4000-8000-0000000000{v}" for k, v in
         {"site": "c1", "dig": "0b", "base": "a7", "walls": "3e", "roof": "9d", "pipes": "5f", "wires": "2a",
          "paint": "e4"}.items()}
    return [_act(u["site"], 0), _act(u["dig"], 5, [u["site"]]), _act(u["base"], 12, [u["dig"]]),
            _act(u["walls"], 30, [u["base"]]), _act(u["roof"], 60, [u["walls"]]),
            _act(u["pipes"], 60, [u["walls"]]), _act(u["wires"], 60, [u["walls"]]),
            _act(u["paint"], 90, [u["pipes"], u["wires"]])]


def _three() -> list[dict]:
    return [_act("demolish", 0), _act("rewire", 5, ["demolish"]), _act("paint", 10, ["rewire"])]


def plans() -> list[dict]:
    made = [
        ("building_24", "The 10% cut-off passes through three frames with 3 successors: the two earlier ones "
                        "are in. The 20% cut-off passes through activities with 1 successor and the same "
                        "start: the name decides.", _building()),
        ("building_open_13", "The 13 activities of building_24 that are still open half-way, ranked as a "
                             "list of their own. Successors are counted inside the list.", _building_open()),
        ("twenty_five", "25 activities: the first 10% are 2 activities, not 3 (a half is rounded to the "
                        "even number). The third activity is in the next 10%.", _twenty_five()),
        ("same_start", "One planned start: the name orders the activities of one score, then the zone, then "
                       "the id, as plain text by character code. Only the first is marked: the rest of the "
                       "first 20% have no successors.", _same_start()),
        ("undated", "An activity with no planned start comes after the dated ones of the same score, and "
                    "before every activity of a lower score.", _undated()),
        ("uuid_ids", "Ids that look like the platform's. The activity with the most successors starts "
                     "late: the number of successors comes before the date.", _uuid_ids()),
        ("three", "Three activities in a chain: one is marked and there is no next 10%.", _three()),
        ("one", "One activity: nothing depends on it, so it is not marked.", [_act("only", 0)]),
    ]
    # The order inside the file says nothing about the ranking: it follows a checksum of the id.
    return [{"name": n, "what_it_shows": w,
             "activities": sorted(a, key=lambda x: hashlib.sha256(x["id"].encode()).hexdigest())}
            for n, w, a in made]


# ---------------------------------------------------------------- the ranking, by the experiment code
def successors(activities: list[dict]) -> dict[str, int]:
    """How many activities of the list name each activity as a predecessor."""
    ids = [a["id"] for a in activities]
    if len(set(ids)) != len(ids):
        raise ValueError("an id appears twice")
    n = dict.fromkeys(ids, 0)
    for a in activities:
        if len(set(a["predecessors"])) != len(a["predecessors"]):
            raise ValueError(f"{a['id']}: a predecessor is listed twice")
        for p in a["predecessors"]:
            if p not in n:
                raise ValueError(f"{a['id']}: predecessor {p} is not in the list")
            n[p] += 1
    return n


def positions(activities: list[dict]) -> np.ndarray:
    """Planned position as the ETL computes it: days from the earliest planned start over the span.
    An activity with no planned start is placed after every dated one."""
    days = np.array([np.inf if a["planned_start"] is None else date.fromisoformat(a["planned_start"]).toordinal()
                     for a in activities], dtype=float)
    dated = days[np.isfinite(days)]
    return days if not len(dated) else (days - dated.min()) / max(dated.max() - dated.min(), 1.0)


def third_key(activities: list[dict]) -> np.ndarray:
    """The number that stands in for the plan's activity number: the place by name, zone and id."""
    by_text = sorted(range(len(activities)), key=lambda j: tuple(activities[j][k] for k in ("name", "zone", "id")))
    out = np.empty(len(activities), dtype=int)
    out[by_text] = np.arange(len(activities))
    return out


def rank(activities: list[dict]) -> dict:
    """What the experiment code gives a list of activities, with the platform's three additions."""
    n_succ = successors(activities)
    score = np.array([n_succ[a["id"]] for a in activities], dtype=float)
    pos, third = positions(activities), third_key(activities)
    mark = bands(score, pos, third)
    k10, k20 = cut_sizes(len(activities))
    return {"top10": k10, "top20": k20,
            "order": [{"id": activities[j]["id"], "rank": r, "successors": int(score[j]),
                       "mark": MARKS[str(mark[j])] if score[j] > 0 else "none"}
                      for r, j in enumerate(platform_order(score, pos, third), start=1)]}


def cut_table(largest: int = LARGEST_N) -> dict:
    sizes = [cut_sizes(n) for n in range(1, largest + 1)]
    half_up = [max(1, int(0.10 * n + 0.5)) for n in range(1, largest + 1)]
    return {"n_from": 1, "n_to": largest, "top10": [a for a, _ in sizes], "top20": [b for _, b in sizes],
            "top10_differs_from_rounding_a_half_up_at": [n for n, (s, h) in enumerate(zip(sizes, half_up), 1)
                                                         if s[0] != h]}


def build() -> dict:
    return {
        "about": "PRED-23. Made-up plans and the ranking the experiment code gives them. Written by "
                 "data-pipeline/src/work_ranking_example.py; do not edit by hand. The backend should "
                 "rank these plans the same way.",
        "rule": {"score": "the number of activities of the list that name this one as a predecessor",
                 "order": ["successors, highest first", "planned_start, earliest first, null last",
                           "name, then zone, then id, as plain text by character code"],
                 "top10": "max(1, round(0.10 n)), a half rounded to the even number",
                 "top20": "max(top10, round(0.20 n))",
                 "mark": "top10 = the first top10 activities of the order; next10 = from there to top20; "
                         "none = the rest, and every activity with no successors"},
        "not_decided_here": "whether completed activities are ranked; the example ranks the list it is given",
        "cut_sizes": cut_table(),
        "plans": [{**p, "expected": rank(p["activities"])} for p in plans()],
    }


# ---------------------------------------------------------------- the file
_FLAT_LIST = re.compile(r'\[\s+((?:(?:"[^"\\]*"|-?\d+),\s+)*(?:"[^"\\]*"|-?\d+))\s+\]')
_FLAT_DICT = re.compile(r'\{\s+((?:"[^"\\]*": (?:"[^"\\]*"|-?\d+|null),\s+)*'
                        r'"[^"\\]*": (?:"[^"\\]*"|-?\d+|null))\s+\}')


def text(example: dict) -> str:
    """The file's text: one line for a list or an object that holds only plain values."""
    def one_line(m: re.Match) -> str:
        return m.group(0)[0] + re.sub(r",\s+", ", ", m.group(1)) + m.group(0)[-1]
    t = json.dumps(example, indent=1, ensure_ascii=True)
    return _FLAT_DICT.sub(one_line, _FLAT_LIST.sub(one_line, t)) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="write nothing; fail if the committed file differs")
    a = ap.parse_args()
    new = text(build())
    if a.check:
        same = EXAMPLE_FILE.exists() and EXAMPLE_FILE.read_text(encoding="utf-8") == new
        print(f"{EXAMPLE_FILE.name}: {'unchanged' if same else 'DIFFERS from what the code gives'}")
        return 0 if same else 1
    EXAMPLE_FILE.write_text(new, encoding="utf-8", newline="\n")
    ex = json.loads(new)
    for p in ex["plans"]:
        e = p["expected"]
        marked = [f"{o['id']} ({o['successors']})" for o in e["order"] if o["mark"] != "none"]
        print(f"{p['name']:<17} {len(p['activities']):>3} activities  first 10%: {e['top10']}  first 20%: {e['top20']}"
              f"  marked: {', '.join(marked)}")
    d = ex["cut_sizes"]["top10_differs_from_rounding_a_half_up_at"]
    print(f"cut sizes for 1..{LARGEST_N} activities; a half rounded up would differ at {len(d)} sizes: "
          f"{', '.join(map(str, d[:5]))}, ...")
    print(f"written: {EXAMPLE_FILE.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
