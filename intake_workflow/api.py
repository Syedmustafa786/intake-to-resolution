"""FastAPI layer. Run: REVIEWER_TOKEN=... uvicorn intake_workflow.api:app

SECURITY NOTE: POST /requests trusts the ``requester`` in the body (demo shortcut; a real
deployment takes it from a verified session). Review endpoints need X-Reviewer-Token and
are disabled when REVIEWER_TOKEN is unset.
"""

import hmac
import os
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .engine import Engine, InvalidTransition
from .models import Run


class NewRequest(BaseModel):
    """Body of POST /requests."""
    id: str = Field(min_length=1, max_length=64)
    requester: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=10_000)


class Approval(BaseModel):
    """Body of POST /review/{id}/approve."""
    edits: Optional[Dict[str, Any]] = None


class Rejection(BaseModel):
    """Body of POST /review/{id}/reject."""
    note: str = ""


def _view(run: Run, engine: Engine) -> Dict[str, Any]:
    d = run.decision
    return {
        "id": run.id, "state": run.state,
        "category": run.extraction.category if run.extraction else None,
        "route": d.route if d else None, "rule": d.rule if d else None,
        "team": d.team if d else None, "priority": d.priority if d else None,
        "reason": d.reason if d else None, "draft": d.draft if d else None, "missing": d.missing if d else [],
        "final_route": run.final.route if run.final else None,
        "queue": engine.store.queue_for(run.id), "outbox": engine.store.outbox_for(run.id),
        "history": run.history,
    }


def create_app(engine: Optional[Engine] = None) -> FastAPI:
    """Build the app around an Engine (defaults to mock extractor, in-memory store)."""
    eng = engine or Engine()
    app = FastAPI(title="Intake to Resolution")

    def require_reviewer(token: str) -> None:
        expected = os.environ.get("REVIEWER_TOKEN", "")
        if not expected:
            raise HTTPException(403, "review endpoints are disabled (REVIEWER_TOKEN not set)")
        if not hmac.compare_digest(token, expected):
            raise HTTPException(403, "bad reviewer token")

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "awaiting_human": len(eng.pending())}

    @app.post("/requests")
    def submit(body: NewRequest) -> Dict[str, Any]:
        return _view(eng.submit(body.id, body.requester, body.text), eng)

    @app.get("/requests/{run_id}")
    def show(run_id: str) -> Dict[str, Any]:
        run = eng.store.get(run_id)
        if run is None:
            raise HTTPException(404, "unknown request")
        return _view(run, eng)

    @app.get("/review")
    def review_queue(x_reviewer_token: str = Header(default="")) -> List[Dict[str, Any]]:
        require_reviewer(x_reviewer_token)
        return [_view(r, eng) for r in eng.pending()]

    @app.post("/review/{run_id}/approve")
    def approve(run_id: str, body: Approval, x_reviewer_token: str = Header(default=""),
                x_reviewer: str = Header(default="reviewer")) -> Dict[str, Any]:
        require_reviewer(x_reviewer_token)
        try:
            return _view(eng.approve(run_id, x_reviewer, body.edits), eng)
        except KeyError:
            raise HTTPException(404, "unknown request")
        except InvalidTransition as exc:
            raise HTTPException(409, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    @app.post("/review/{run_id}/reject")
    def reject(run_id: str, body: Rejection, x_reviewer_token: str = Header(default=""),
               x_reviewer: str = Header(default="reviewer")) -> Dict[str, Any]:
        require_reviewer(x_reviewer_token)
        try:
            return _view(eng.reject(run_id, x_reviewer, body.note), eng)
        except KeyError:
            raise HTTPException(404, "unknown request")
        except InvalidTransition as exc:
            raise HTTPException(409, str(exc))

    return app


app = create_app()
