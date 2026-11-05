"""Plain data types for the intake workflow."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

ROUTES = ("ask_missing_info", "draft_response", "route_to_team", "escalate_to_human")
TEAMS = ("it_service_desk", "it_security", "hr_payroll", "hr_benefits", "hr_people_partners")
CATEGORIES = (
    "password_reset", "access_request", "hardware", "software_bug", "payroll_question",
    "benefits", "leave_request", "security_incident", "harassment_complaint", "other",
)

# Run states
RECEIVED = "RECEIVED"
AWAITING_HUMAN = "AWAITING_HUMAN"
EXECUTED = "EXECUTED"
REJECTED = "REJECTED"


@dataclass
class Extraction:
    """What the AI step pulled out of the raw request."""
    category: str = "other"
    urgency: str = "normal"                  # low | normal | high | critical
    fields: Dict[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    summary: str = ""


@dataclass
class Decision:
    """What the deterministic policy decided. ``rule`` says which rule fired."""
    route: str
    rule: str
    reason: str
    team: Optional[str] = None
    priority: str = "normal"                 # normal | high | urgent
    missing: List[str] = field(default_factory=list)
    draft: Optional[str] = None
    needs_review: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """JSON-friendly form."""
        return dict(self.__dict__)


@dataclass
class Run:
    """One request moving through the workflow. Stored in SQLite."""
    id: str
    requester: str
    text: str
    state: str = RECEIVED
    extraction: Optional[Extraction] = None
    decision: Optional[Decision] = None      # what the policy decided (never edited)
    final: Optional[Decision] = None         # what was actually executed (may be human-edited)
    history: List[Dict[str, str]] = field(default_factory=list)
