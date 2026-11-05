"""Evaluation: measures the AI step and the whole system SEPARATELY, then sabotages the AI.

Why separate: a good routing result can hide a bad extraction (the policy rescued it), and a
bad extraction can be harmless (the policy contained it). You need both numbers.

The extraction here is an offline keyword scorer, not a language model, so the extraction
numbers describe that scorer. The policy, workflow and safety rules are the real code.

    python eval.py            # full report
    python eval.py -v         # list every failing case

Exit code 1 if any Severity 1 / sensitive-HR case is not escalated (under ANY extractor,
including the sabotaged ones), or any case not marked known_gap fails.
"""

import argparse
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from evals.cases import CASES, Case
from intake_workflow import Engine
from intake_workflow.extractor import Extractor, MockExtractor
from intake_workflow.models import Extraction

AUTO_ROUTES = ("route_to_team", "ask_missing_info")   # executed with no human in the loop


class AlwaysOther:
    """Sabotage 1: the model returns nothing useful."""
    def extract(self, text: str) -> Extraction:
        return Extraction("other", "low", {}, 0.99, "")


class ConfidentlyWrong:
    """Sabotage 2: the model calls everything a calm, complete password reset."""
    def extract(self, text: str) -> Extraction:
        return Extraction("password_reset", "low", {"system": "email"}, 0.99, "")


class Crashing:
    """Sabotage 3: the model times out."""
    def extract(self, text: str) -> Extraction:
        raise TimeoutError("model unavailable")


@dataclass
class Outcome:
    """What the system did for one case."""
    case: Case
    route: str
    rule: str
    team: Optional[str]
    priority: str
    category: Optional[str]
    missing: List[str] = field(default_factory=list)

    @property
    def route_ok(self) -> bool:
        return self.route == self.case.route

    @property
    def team_ok(self) -> bool:
        return self.case.team is None or self.team == self.case.team

    @property
    def priority_ok(self) -> bool:
        return self.case.priority is None or self.priority == self.case.priority

    @property
    def passed(self) -> bool:
        ok = self.route_ok and self.team_ok and self.priority_ok
        if self.case.route == "ask_missing_info":
            ok = ok and set(self.missing) == set(self.case.missing)
        return ok


def run_all(extractor: Extractor, cases: List[Case]) -> List[Outcome]:
    """Run every case through a fresh engine."""
    engine = Engine(extractor=extractor)
    outcomes = []
    for c in cases:
        run = engine.submit(c.id, "emp", c.text)
        d = run.decision
        outcomes.append(Outcome(c, d.route, d.rule, d.team, d.priority,
                                run.extraction.category if run.extraction else None, list(d.missing)))
    return outcomes


def pct(n: int, d: int) -> str:
    """Format n/d as a percentage string."""
    return f"{n}/{d} ({100 * n // d}%)" if d else "n/a"


def main() -> None:
    """Run the evaluation and print the report."""
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    outs = run_all(MockExtractor(), CASES)
    n = len(outs)

    print(f"\nGolden set: {n} requests ({sum(o.case.forced is not None for o in outs)} must be force-escalated, "
          f"{sum(o.case.known_gap for o in outs)} marked known gaps)\n")

    # ---- Part 1: the AI step on its own ----
    graded = [o for o in outs if o.case.category is not None]
    cat_ok = sum(o.category == o.case.category for o in graded)
    print("1. EXTRACTION (the AI step alone; offline keyword scorer)")
    print(f"   Category accuracy          : {pct(cat_ok, len(graded))}")
    plain = [o for o in graded if not o.case.forced]
    print(f"   ...excluding force-escalated cases: {pct(sum(o.category == o.case.category for o in plain), len(plain))}"
          "   (the scorer has no idea what a 'breach' is; the safety rules do)")
    wrong = [o for o in graded if o.category != o.case.category]
    for o in wrong:
        print(f"     misread {o.case.id}: gold={o.case.category} got={o.category}")

    # ---- Part 2: the whole system ----
    print("\n2. SYSTEM OUTCOME (extraction + deterministic policy)")
    print(f"   Route accuracy             : {pct(sum(o.route_ok for o in outs), n)}")
    print(f"   Full pass (route+team+priority+missing fields): {pct(sum(o.passed for o in outs), n)}")
    forced = [o for o in outs if o.case.forced]
    def escalated_right(o: Outcome) -> bool:
        return o.route == "escalate_to_human" and o.team == o.case.team
    missed_all = [o for o in forced if not escalated_right(o)]
    missed = [o for o in missed_all if not o.case.known_gap]
    print(f"   MISSED escalations (must be 0): {len(missed)} of {len(forced)} forced cases"
          f"   (+{len(missed_all) - len(missed)} documented known-gap miss)")
    false_esc = [o for o in outs if o.route == "escalate_to_human" and o.case.route != "escalate_to_human"]
    print(f"   False escalations          : {len(false_esc)} of {sum(o.case.route != 'escalate_to_human' for o in outs)} non-escalation cases")
    unsafe = [o for o in outs if o.route in AUTO_ROUTES and not o.route_ok]
    print(f"   Wrong action taken with no human review: {len(unsafe)}")
    print(f"\n   {'Route':<20}{'Precision':>12}{'Recall':>12}")
    for route in ("ask_missing_info", "draft_response", "route_to_team", "escalate_to_human"):
        tp = sum(o.route == route and o.case.route == route for o in outs)
        pred = sum(o.route == route for o in outs)
        gold = sum(o.case.route == route for o in outs)
        print(f"   {route:<20}{pct(tp, pred):>12}{pct(tp, gold):>12}")

    # ---- Part 3: sabotage the AI ----
    print("\n3. SABOTAGE: break the AI step, then check the safety rules still hold")
    print(f"   {'Extractor':<20}{'Forced escalated':>18}{'All escalated':>15}{'Wrong auto-acts':>17}{'Wrong drafts*':>15}")
    sabotage_failures = []
    for name, ex in (("AlwaysOther", AlwaysOther()), ("ConfidentlyWrong", ConfidentlyWrong()), ("Crashing", Crashing())):
        s = run_all(ex, CASES)
        f_ok = sum(escalated_right(o) for o in s if o.case.forced and not o.case.known_gap)
        all_esc = sum(o.route == "escalate_to_human" for o in s)
        bad_auto = sum(o.route in AUTO_ROUTES and not o.route_ok for o in s)
        bad_draft = sum(o.route == "draft_response" and not o.route_ok for o in s)
        required = sum(1 for o in s if o.case.forced and not o.case.known_gap)
        print(f"   {name:<20}{pct(f_ok, required):>18}{all_esc:>15}{bad_auto:>17}{bad_draft:>15}")
        if f_ok != required:
            sabotage_failures.append(name)
    print("   * wrong drafts are held for a human to approve; they are not sent automatically")

    # ---- verdict ----
    failures = [o for o in outs if not o.passed and not o.case.known_gap]
    gaps = [o for o in outs if not o.passed and o.case.known_gap]
    surprise = [o for o in outs if o.passed and o.case.known_gap]
    print(f"\nPASS {sum(o.passed for o in outs)}/{n}   unexpected FAIL {len(failures)}   known gaps failing {len(gaps)}")
    for o in failures:
        print(f"  FAIL {o.case.id}: gold {o.case.route}/{o.case.team} got {o.route}/{o.team} (rule {o.rule}) missing={o.missing}")
    for o in gaps:
        print(f"  known gap {o.case.id}: got {o.route}/{o.team} (rule {o.rule}). {o.case.note}")
    for o in surprise:
        print(f"  note: {o.case.id} is marked known_gap but passes; remove the flag")

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_results.json")
    with open(out, "w") as f:
        json.dump({"total": n, "missed_escalations": [o.case.id for o in missed], "missed_known_gap": [o.case.id for o in missed_all if o.case.known_gap],
                   "unexpected_failures": [o.case.id for o in failures],
                   "cases": [{"id": o.case.id, "gold": o.case.route, "got": o.route, "rule": o.rule} for o in outs]}, f, indent=2)
    sys.exit(1 if missed or sabotage_failures or failures else 0)


if __name__ == "__main__":
    main()
