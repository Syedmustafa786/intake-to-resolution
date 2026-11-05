"""The workflow: receive -> extract -> decide (policy) -> [human checkpoint] -> execute.

Two promises:
  * Escalations are executed by code the moment they are decided. A person being
    away never delays a Severity 1 page.
  * Anything a person must approve is persisted as AWAITING_HUMAN. They can approve,
    edit, or reject; execution happens exactly once.
"""

import logging
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import policy
from .extractor import Extractor, MockExtractor
from .models import (AWAITING_HUMAN, EXECUTED, REJECTED, ROUTES, TEAMS, Decision, Extraction, Run)
from .store import Store

log = logging.getLogger("intake")


class InvalidTransition(RuntimeError):
    """The run is not in a state that allows this action (e.g. already executed)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Engine:
    """Runs requests through the workflow and handles human review."""

    def __init__(self, store: Optional[Store] = None, extractor: Optional[Extractor] = None,
                 review_all: bool = False) -> None:
        self.store = store or Store()
        self.extractor: Extractor = extractor or MockExtractor()
        self.review_all = review_all   # supervised mode: a person approves every action

    # --- intake ---
    def submit(self, run_id: str, requester: str, text: str) -> Run:
        """Process a request. Submitting the same id again returns the existing run (idempotent)."""
        existing = self.store.get(run_id)
        if existing:
            return existing
        run = Run(run_id, requester, text)
        self._log(run, "received", f"{len(text)} chars")

        extraction: Optional[Extraction]
        try:
            extraction = self.extractor.extract(text)
            run.extraction = extraction
            self._log(run, "extracted", f"{extraction.category} / {extraction.urgency} / conf {extraction.confidence:.2f}")
        except Exception as exc:   # a broken model must not break routing
            extraction = None
            self._log(run, "extraction_failed", f"{type(exc).__name__}: {exc}")

        decision = policy.decide(text, extraction)
        run.decision = decision
        self._log(run, "decided", f"{decision.route} by rule {decision.rule}: {decision.reason}")

        if decision.route == "escalate_to_human":
            self._execute(run, decision)                 # page NOW, by code
            run.state = AWAITING_HUMAN                   # a person owns the follow-up
        elif decision.needs_review or self.review_all:
            run.state = AWAITING_HUMAN                   # nothing sent until a person approves
        else:
            self._execute(run, decision)
            run.final = decision
            run.state = EXECUTED
        self.store.save(run)
        return run

    # --- human review ---
    def pending(self) -> List[Run]:
        """Runs waiting for a person."""
        return self.store.in_state(AWAITING_HUMAN)

    def approve(self, run_id: str, reviewer: str, edits: Optional[Dict[str, Any]] = None) -> Run:
        """Resume a paused run, optionally editing the action first.

        Editable keys: route, team, draft, priority. Invalid edits raise ValueError
        before anything changes. Raises InvalidTransition if the run is not waiting.
        """
        run = self._waiting(run_id)
        assert run.decision is not None
        final = self._apply_edits(run.decision, edits or {})
        if not self.store.compare_and_set_state(run_id, AWAITING_HUMAN, EXECUTED):
            raise InvalidTransition(f"{run_id} is no longer awaiting a human")
        run = self.store.get(run_id)                      # reload after winning the race
        assert run is not None
        unchanged_page = (run.decision.route == "escalate_to_human" and final.route == "escalate_to_human"
                          and final.team == run.decision.team)
        if not unchanged_page:
            self._execute(run, final)                     # re-route / send; plain acknowledgement does nothing new
        run.final = final
        self._log(run, "approved", f"by {reviewer}" + (f" with edits {sorted(edits)}" if edits else ""))
        self.store.save(run)
        return run

    def reject(self, run_id: str, reviewer: str, note: str = "") -> Run:
        """Close a paused run without sending anything. (An escalation page already went out.)"""
        self._waiting(run_id)
        if not self.store.compare_and_set_state(run_id, AWAITING_HUMAN, REJECTED):
            raise InvalidTransition(f"{run_id} is no longer awaiting a human")
        run = self.store.get(run_id)
        assert run is not None
        self._log(run, "rejected", f"by {reviewer}: {note}")
        self.store.save(run)
        return run

    # --- internals ---
    def _waiting(self, run_id: str) -> Run:
        run = self.store.get(run_id)
        if run is None:
            raise KeyError(run_id)
        if run.state != AWAITING_HUMAN:
            raise InvalidTransition(f"{run_id} is {run.state}, not {AWAITING_HUMAN}")
        return run

    @staticmethod
    def _apply_edits(decision: Decision, edits: Dict[str, Any]) -> Decision:
        unknown = set(edits) - {"route", "team", "draft", "priority"}
        if unknown:
            raise ValueError(f"cannot edit: {sorted(unknown)}")
        final = replace(decision, **edits)
        if final.route not in ROUTES:
            raise ValueError(f"unknown route: {final.route}")
        if final.team is not None and final.team not in TEAMS:
            raise ValueError(f"unknown team: {final.team}")
        if final.route in ("route_to_team", "escalate_to_human") and not final.team:
            raise ValueError("a team is required for this route")
        if final.route == "draft_response" and not final.draft:
            raise ValueError("a draft is required")
        return final

    def _execute(self, run: Run, d: Decision) -> None:
        """Perform the side effects of a decision on the mock downstream systems."""
        if d.route in ("route_to_team", "escalate_to_human"):
            self.store.enqueue(run.id, d.team or "it_service_desk", d.priority, d.reason)
            self._log(run, "queued", f"{d.team} priority={d.priority}")
        elif d.route == "ask_missing_info":
            self.store.send(run.id, run.requester,
                            "Thanks for your request. To help, please tell us: " + ", ".join(d.missing) + ".")
            self._log(run, "asked_requester", ", ".join(d.missing))
        elif d.route == "draft_response":
            self.store.send(run.id, run.requester, d.draft or "")
            self._log(run, "sent_draft", "")

    def _log(self, run: Run, event: str, detail: str) -> None:
        run.history.append({"at": _now(), "event": event, "detail": detail})
        log.info("run=%s event=%s %s", run.id, event, detail)
