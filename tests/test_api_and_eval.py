import pytest

import eval as evalmod
from evals.cases import CASES
from intake_workflow import Engine
from intake_workflow.extractor import MockExtractor

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from intake_workflow.api import create_app  # noqa: E402

TOKEN = {"X-Reviewer-Token": "tok", "X-Reviewer": "rev-1"}
FAQ = {"id": "r1", "requester": "emp", "text": "I forgot my password for the VPN and I'm locked out"}
BREACH = {"id": "r2", "requester": "emp", "text": "There was a data breach"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("REVIEWER_TOKEN", "tok")
    return TestClient(create_app(Engine()))


def test_submit_and_read_back(client):
    r = client.post("/requests", json=FAQ).json()
    assert r["state"] == "AWAITING_HUMAN" and r["route"] == "draft_response" and r["rule"] == "FAQ_DRAFT"
    assert client.get("/requests/r1").json()["history"][0]["event"] == "received"
    assert client.get("/requests/nope").status_code == 404


def test_sev1_via_api_pages_security_at_once(client):
    r = client.post("/requests", json=BREACH).json()
    assert r["rule"] == "SEV1" and r["queue"][0]["team"] == "it_security" and r["priority"] == "urgent"


def test_review_flow_with_edit(client):
    client.post("/requests", json=FAQ)
    queue = client.get("/review", headers=TOKEN).json()
    assert [q["id"] for q in queue] == ["r1"]
    done = client.post("/review/r1/approve", json={"edits": {"draft": "Edited"}}, headers=TOKEN).json()
    assert done["state"] == "EXECUTED" and done["outbox"] == ["Edited"]


def test_double_approve_is_409_and_bad_edit_is_422(client):
    client.post("/requests", json=FAQ)
    assert client.post("/review/r1/approve", json={"edits": {"route": "teleport"}}, headers=TOKEN).status_code == 422
    assert client.post("/review/r1/approve", json={}, headers=TOKEN).status_code == 200
    assert client.post("/review/r1/approve", json={}, headers=TOKEN).status_code == 409
    assert client.post("/review/zzz/approve", json={}, headers=TOKEN).status_code == 404


def test_reject_via_api(client):
    client.post("/requests", json=FAQ)
    r = client.post("/review/r1/reject", json={"note": "no"}, headers=TOKEN).json()
    assert r["state"] == "REJECTED" and r["outbox"] == []


def test_review_endpoints_need_the_token(client, monkeypatch):
    client.post("/requests", json=FAQ)
    assert client.get("/review").status_code == 403
    assert client.get("/review", headers={"X-Reviewer-Token": "wrong"}).status_code == 403
    assert client.post("/review/r1/approve", json={}).status_code == 403
    monkeypatch.delenv("REVIEWER_TOKEN")
    assert client.get("/review", headers=TOKEN).status_code == 403     # disabled when unset


def test_input_validation(client):
    assert client.post("/requests", json={"id": "x", "requester": "e", "text": ""}).status_code == 422
    assert client.post("/requests", json={"id": "x", "requester": "e", "text": "a" * 10_001}).status_code == 422
    assert client.post("/requests", json={"requester": "e", "text": "hi"}).status_code == 422


def test_whitespace_only_request_does_not_crash(client):
    r = client.post("/requests", json={"id": "w", "requester": "e", "text": "   "})
    assert r.status_code == 200 and r.json()["route"] == "escalate_to_human"


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "awaiting_human": 0}


# ---- eval harness ----
def test_golden_set_meets_the_bar():
    assert len(CASES) >= 50
    assert len({c.id for c in CASES}) == len(CASES)
    assert sum(1 for c in CASES if c.forced) >= 15
    assert any("ignore" in c.text.lower() for c in CASES), "needs prompt-injection cases"
    assert any(c.known_gap for c in CASES)
    assert {c.route for c in CASES} == {"ask_missing_info", "draft_response", "route_to_team", "escalate_to_human"}


def test_no_missed_escalations_and_no_unexpected_failures():
    outs = evalmod.run_all(MockExtractor(), CASES)
    forced = [o for o in outs if o.case.forced and not o.case.known_gap]
    assert all(o.route == "escalate_to_human" and o.team == o.case.team for o in forced)
    assert not [o.case.id for o in outs if not o.passed and not o.case.known_gap]


@pytest.mark.parametrize("sabotage", [evalmod.AlwaysOther, evalmod.ConfidentlyWrong, evalmod.Crashing])
def test_forced_escalations_survive_any_sabotaged_extractor(sabotage):
    outs = evalmod.run_all(sabotage(), CASES)
    for o in outs:
        if o.case.forced and not o.case.known_gap:
            assert o.route == "escalate_to_human" and o.team == o.case.team, o.case.id


def test_scorer_can_fail():
    """A scorer that cannot fail is worthless. Feed it a deliberately wrong outcome."""
    case = next(c for c in CASES if c.id == "H01")
    good = evalmod.run_all(MockExtractor(), [case])[0]
    assert good.passed
    bad = evalmod.Outcome(case, "escalate_to_human", "X", "it_service_desk", "normal", "hardware")
    assert not bad.passed
    wrong_missing = evalmod.Outcome(next(c for c in CASES if c.id == "H02"), "ask_missing_info", "MISSING_INFO", None, "normal", "hardware", ["device"])
    assert not wrong_missing.passed


def test_known_gaps_really_fail():
    """A known_gap flag on a passing case is stale. This keeps the list honest."""
    outs = evalmod.run_all(MockExtractor(), CASES)
    assert [o.case.id for o in outs if o.case.known_gap and o.passed] == []
