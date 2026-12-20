"""E3, after the results: what a simple rule shows the user. No model is trained and E3 is not rerun.

Why. E3 chose the rule the platform shows by the median within-project AUC, and planned duration won by
0.0023. On 16.12.2026 the advisor decided that the rule shown is the number of successors (a departure
from the plan, taken after the results; see the decisions entry in the log), and asked for descriptive
numbers on the development projects before E4 and before the frozen set is opened:

  c  the interval of the top-10% lift of the successors rule. If it includes 1, this rule too was
     not found better than guessing in what the user sees.
  d  facts that bear on her explanation of the duration rule's result in BHD (survivorship: most of
     the long activities there are not labelled). A hypothesis, not a finding.
  ties, 1  in each project, the share of the "high" band that is decided by the tie-break (earlier
           planned position) and not by the rule;
  ties, 2  the lift of a ranking by planned position alone, earliest first. It is not a candidate
           and changes no choice; it shows what the tie-break alone would give.

The same numbers will be computed on the frozen set when it is opened (by the frozen evaluation).

Two views, as in E3 (code entry of 16.12.2026, choice 6):
  labelled   the labelled activities ranked among themselves; lift = `grew` rate of the top 10%
             divided by the project's rate. The view of the lifts quoted in the results entry.
  plan       the whole plan ranked as the platform does; the "high" band is the top 10% of the plan,
             and its `grew` rate is read on the labelled activities in it.
In DSLIB every plan activity is labelled, so the two views are the same there.

Every number of the two E3 rules is checked against outputs/e3_per_project.csv (the E3 output), so
this script cannot drift from E3. The frozen projects are not read.

Inputs:  outputs/e3_plan_dev.csv (python src/e3_dataset.py; not in git), outputs/e3_per_project.csv.
Output:  outputs/e3_rule_description.json (committed).     Run:  python src/e3_rule_description.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from e3_dataset import PLAN_FILE, eligible_binary  # noqa: E402
from e3_metrics import boot_median, cut_sizes, family_once, platform_order, public, ties_at_cut, top_rate  # noqa: E402
from frozen import assert_no_frozen  # noqa: E402

OUT = HERE.parent / "outputs"
OUTPUT_FILE = "e3_rule_description.json"
RULE_SHOWN = "successors"                    # the advisor's decision of 16.12.2026
SCORES = {                                   # higher score = higher in the list
    "successors": lambda g: g["n_succ"].to_numpy(dtype=float),
    "duration": lambda g: g["planned_duration_days"].to_numpy(dtype=float),
    "position": lambda g: -g["rel_position"].to_numpy(dtype=float),      # earliest first, as the tie-break
}
E3_RULES = ["successors", "duration"]        # the rules that E3 measured; "position" is description only


# ---------------------------------------------------------------- one project, one rule
def describe(g: pd.DataFrame, score: np.ndarray) -> dict:
    """g: every plan row of one project. Both views for one score."""
    lab = g["grew"].notna().to_numpy()
    y = g["grew"].to_numpy(dtype=float)
    pos, tid = g["rel_position"].to_numpy(dtype=float), g["task_id"].to_numpy()
    n, base = int(lab.sum()), float(np.nanmean(y))
    # the labelled activities ranked among themselves
    k10 = cut_sizes(n)[0]
    rate = top_rate(y[lab], platform_order(score[lab], pos[lab], tid[lab]), k10)
    tied, above = ties_at_cut(score[lab], k10)
    out = {"top10_size": k10, "top10_grew_rate": rate, "lift": rate / base if base > 0 else None,
           "tied_on_cut": tied, "tied_above_cut": above, "share_of_top10_decided_by_tie_break": above / k10}
    # the whole plan ranked as the platform does
    big = cut_sizes(len(g))[0]
    high = platform_order(score, pos, tid)[:big]
    in_band = lab[high]
    n_lab, grew = int(in_band.sum()), float(np.nansum(y[high]))
    tied, above = ties_at_cut(score, big)
    running = g["running_overrun"].to_numpy(dtype=bool)[high]
    band_rate = grew / n_lab if n_lab else None
    out["plan"] = {"high_band_size": big, "labelled_in_band": n_lab, "grew_in_band": grew,
                   "grew_rate_in_band": band_rate,
                   "ratio_to_project_rate": band_rate / base if band_rate is not None and base > 0 else None,
                   "running_overruns_in_band": int(running.sum()),
                   "other_unlabelled_in_band": int(big - n_lab - running.sum()),
                   "tied_on_cut": tied, "tied_above_cut": above, "share_of_band_decided_by_tie_break": above / big}
    return out


def project_table(plan: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for p, g in plan.groupby("project", sort=True):
        g = g.reset_index(drop=True)
        lab = g["grew"].notna()
        head = {"project": p, "source": g["source"].iloc[0], "family": g["family"].iloc[0],
                "plan_activities": int(len(g)), "labelled": int(lab.sum()),
                "labelled_share": float(lab.mean()), "grew_rate": float(g["grew"].mean()),
                "eligible": eligible_binary(g["grew"])}
        for rule, score in SCORES.items():
            rows.append({**head, "rule": rule, **describe(g, score(g))})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- against the E3 output
def check_against_e3(table: pd.DataFrame, e3: pd.DataFrame) -> dict:
    """The two E3 rules, project by project, must give what e3_per_project.csv holds (main analysis)."""
    ref = e3[(e3["analysis"] == "main") & e3["variant"].isin(E3_RULES)].set_index(["variant", "project"])
    pairs = {"top10_grew_rate": "top10_rate", "tied_on_cut": "tied_at_10", "tied_above_cut": "tied_at_10_above"}
    plan_pairs = {"labelled_in_band": "n_high", "grew_in_band": "grew_high", "tied_on_cut": "plan_tied_at_10",
                  "tied_above_cut": "plan_tied_at_10_above"}
    compared = 0
    for r in table[table["rule"].isin(E3_RULES)].itertuples():
        x = ref.loc[(r.rule, r.project)]
        mine = {**{b: getattr(r, a) for a, b in pairs.items()}, **{b: r.plan[a] for a, b in plan_pairs.items()}}
        for col, value in mine.items():
            if abs(float(value) - float(x[col])) > 1e-5:
                raise AssertionError(f"{r.rule}, {r.project}, {col}: {value} here, {x[col]} in e3_per_project.csv")
            compared += 1
    return {"same_as_e3_per_project_csv": True, "values_compared": compared}


# ---------------------------------------------------------------- summaries
def with_interval(values: pd.Series, against: float | None = None) -> dict:
    out = boot_median(values)
    if against is not None and out["ci95"] is not None:
        out[f"interval_includes_{against:g}"] = bool(out["ci95"][0] <= against <= out["ci95"][1])
    return out


def by_group(values: pd.Series, source: pd.Series, fam: dict, against: float | None = None) -> dict:
    """values and source are indexed by project (eligible projects only)."""
    values = values.dropna()
    return {"all": with_interval(values, against),
            "by_source": {("bhd" if s == "own" else s): with_interval(values[source[values.index] == s], against)
                          for s in sorted(source[values.index].unique())},
            "each_family_once": with_interval(family_once(values, fam), against)}


def summarise(table: pd.DataFrame, e3: pd.DataFrame) -> dict:
    el = table[table["eligible"]]
    src = el.drop_duplicates("project").set_index("project")["source"]
    fam = el.drop_duplicates("project").set_index("project")["family"].to_dict()

    def col(rule: str, name: str, plan: bool = False) -> pd.Series:
        t = el[el["rule"] == rule].set_index("project")
        return (t["plan"].map(lambda d: d[name]) if plan else t[name]).astype(float)

    lift = {rule: by_group(col(rule, "lift"), src, fam, against=1.0) for rule in SCORES}
    m = e3[(e3["analysis"] == "main") & (e3["variant"] == "model") & e3["eligible"]].set_index("project")
    lift["model_from_e3_per_project_csv"] = by_group(m["top10_rate"] / m["base_rate"], src, fam, against=1.0)

    ties = {}
    for rule in E3_RULES:
        share_plan = col(rule, "share_of_band_decided_by_tie_break", plan=True)
        share_lab = col(rule, "share_of_top10_decided_by_tie_break")
        ties[rule] = {
            "plan_view_share_of_high_band": {
                **by_group(share_plan, src, fam), "projects_with_any": int((share_plan > 0).sum()),
                "projects_with_half_or_more": int((share_plan >= 0.5).sum()),
                "projects_with_all_of_it": int((share_plan == 1).sum())},
            "labelled_view_share_of_top10": {
                **by_group(share_lab, src, fam), "projects_with_any": int((share_lab > 0).sum()),
                "projects_with_half_or_more": int((share_lab >= 0.5).sum()),
                "projects_with_all_of_it": int((share_lab == 1).sum())}}

    return {"eligible_projects": sorted(src.index), "rule_shown": RULE_SHOWN,
            "c_top10_lift_labelled_view": lift,
            "high_band_ratio_to_project_rate_plan_view": {
                rule: by_group(col(rule, "ratio_to_project_rate", plan=True), src, fam, against=1.0) for rule in SCORES},
            "ties_1_share_decided_by_tie_break": ties,
            "ties_2_position_alone": {"what": "ranking by planned position alone, earliest first; description only, not a candidate",
                                      "top10_lift_labelled_view": lift["position"]}}


def long_activities_bhd(table: pd.DataFrame) -> dict:
    """Facts for hypothesis d: who sits in the top 10% of the plan by planned duration, in BHD."""
    t = table[(table["rule"] == "duration") & (table["source"] == "own")]
    rows, tot = [], {"band": 0, "lab": 0, "run": 0, "other": 0, "plan": 0, "labelled": 0}
    for r in t.itertuples():
        b = r.plan
        rows.append({"project": r.project, "eligible": bool(r.eligible), "plan_activities": r.plan_activities,
                     "labelled_share_of_the_plan": round(r.labelled_share, 3),
                     "longest_10pct_of_the_plan": b["high_band_size"],
                     "labelled_among_them": b["labelled_in_band"],
                     "labelled_share_among_them": round(b["labelled_in_band"] / b["high_band_size"], 3),
                     "running_overruns_among_them": b["running_overruns_in_band"],
                     "other_unlabelled_among_them": b["other_unlabelled_in_band"],
                     "grew_rate_of_the_labelled_among_them": None if b["grew_rate_in_band"] is None else round(b["grew_rate_in_band"], 3),
                     "grew_rate_of_the_project": round(r.grew_rate, 3)})
        tot["band"] += b["high_band_size"]
        tot["lab"] += b["labelled_in_band"]
        tot["run"] += b["running_overruns_in_band"]
        tot["other"] += b["other_unlabelled_in_band"]
        tot["plan"] += r.plan_activities
        tot["labelled"] += r.labelled
    return {"what": "the top 10% of each BHD plan by planned duration (the duration rule's 'high' band)",
            "all_bhd": {"plan_activities": tot["plan"], "labelled_share_of_the_plan": round(tot["labelled"] / tot["plan"], 3),
                        "longest_10pct": tot["band"], "labelled_among_them": tot["lab"],
                        "labelled_share_among_them": round(tot["lab"] / tot["band"], 3),
                        "running_overruns_among_them": tot["run"], "other_unlabelled_among_them": tot["other"]},
            "per_project": rows,
            "reading": "a hypothesis is described, not tested: the labelled long activities are the ones that had "
                       "finished by the data date"}


def rounded(table: pd.DataFrame) -> list[dict]:
    def r(v):
        return round(v, 4) if isinstance(v, float) else v
    rows = []
    for x in table.to_dict("records"):
        rows.append({k: ({a: r(b) for a, b in v.items()} if isinstance(v, dict) else r(v)) for k, v in x.items()})
    return rows


def run(plan: pd.DataFrame, e3: pd.DataFrame) -> dict:
    assert_no_frozen(plan, "the description of the rules")
    table = project_table(plan)
    return public({
        "what": "what the simple rules show the user, on the development projects; no model; E3 is not rerun",
        "asked_by": "the advisor's answer of 16.12.2026 (data-pipeline/advisor/2026-12-16_answer_on_the_rule.md)",
        "checks": {"e3": check_against_e3(table, e3)},
        **summarise(table, e3),
        "d_long_activities_in_bhd": long_activities_bhd(table),
        "per_project": rounded(table)})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(OUT), help="folder that holds e3_plan_dev.csv")
    ap.add_argument("--write-to", default=str(OUT))
    args = ap.parse_args()
    plan = pd.read_csv(Path(args.data) / PLAN_FILE, low_memory=False)
    result = run(plan, pd.read_csv(OUT / "e3_per_project.csv"))
    (Path(args.write_to) / OUTPUT_FILE).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    c = result["c_top10_lift_labelled_view"]
    print(json.dumps({"checks": result["checks"], "lift_successors": c["successors"], "lift_position": c["position"],
                      "tie_break_share_successors_plan_view": result["ties_1_share_decided_by_tie_break"]["successors"]["plan_view_share_of_high_band"],
                      "long_activities_bhd": result["d_long_activities_in_bhd"]["all_bhd"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
