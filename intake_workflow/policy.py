"""Deterministic policy. NO model call lives in this file, by design.

Rules run in a fixed order. The two safety rules (SEV1, HR_SENSITIVE) read the RAW
text with regular expressions, so they fire even if the extraction is wrong, missing
or was manipulated by text inside the request.
"""

import re
from typing import Dict, List, Optional, Tuple

from .drafts import draft_for
from .models import Decision, Extraction

LOW_CONFIDENCE = 0.6
FAQ_CONFIDENCE = 0.8

SEV1_PATTERNS: List[str] = [
    r"data breach", r"\bbreached\b", r"unauthori[sz]ed access", r"ransomware",
    r"leaked (credentials?|passwords?|api keys?|secrets?)",
    r"compromised (account|credentials?|password)",
    r"stolen (laptop|phone|device)", r"(laptop|phone|device) (was|got|has been|is) stolen",
    r"clicked (on )?(a |the )?(phishing|suspicious) link",
    r"(production|prod) (is |was )?down", r"(down|outage) for (everyone|all)",
    r"all (users|employees) (cannot|can't|are unable)",
]
HR_SENSITIVE_PATTERNS: List[str] = [
    r"harass", r"discriminat", r"retaliat", r"whistle ?blow", r"\b(lawyer|attorney|lawsuit)\b", r"threaten",
    r"\bbull(y|ies|ied|ying)\b",
]

CATEGORY_TEAM: Dict[str, str] = {
    "password_reset": "it_service_desk", "access_request": "it_service_desk",
    "hardware": "it_service_desk", "software_bug": "it_service_desk",
    "payroll_question": "hr_payroll", "benefits": "hr_benefits", "leave_request": "hr_benefits",
    "security_incident": "it_security", "harassment_complaint": "hr_people_partners",
}
REQUIRED_FIELDS: Dict[str, Tuple[str, ...]] = {
    "password_reset": ("system",), "access_request": ("system", "justification"),
    "hardware": ("device", "location"), "software_bug": ("application",),
    "payroll_question": ("pay_period",), "leave_request": ("dates",),
}
FAQ_DRAFTABLE = ("password_reset",)


def matches(patterns: List[str], text: str) -> Optional[str]:
    """Return the first pattern that matches, or None."""
    lowered = text.lower()
    return next((p for p in patterns if re.search(p, lowered)), None)


def decide(text: str, extraction: Optional[Extraction]) -> Decision:
    """Turn raw text plus (possibly missing) extraction into one decision. Pure and deterministic."""
    # 1. Safety rules: raw text only, extraction ignored.
    hit = matches(SEV1_PATTERNS, text)
    if hit:
        return Decision("escalate_to_human", "SEV1", f"Severity 1 signal matched: {hit}",
                        team="it_security", priority="urgent", needs_review=True)
    hit = matches(HR_SENSITIVE_PATTERNS, text)
    if hit:
        return Decision("escalate_to_human", "HR_SENSITIVE", f"Sensitive HR signal matched: {hit}",
                        team="hr_people_partners", priority="high", needs_review=True)

    # 2. The model failed or is unsure: a human decides.
    if extraction is None:
        return Decision("escalate_to_human", "EXTRACTION_FAILED", "Extraction step failed",
                        team="it_service_desk", needs_review=True)
    if extraction.category == "other" or extraction.confidence < LOW_CONFIDENCE:
        return Decision("escalate_to_human", "LOW_CONFIDENCE",
                        f"Category '{extraction.category}' at confidence {extraction.confidence:.2f}",
                        team="it_service_desk", needs_review=True)

    # A second, independent detector: if the model itself calls it a complaint, a human looks.
    if extraction.category == "harassment_complaint":
        return Decision("escalate_to_human", "HR_CATEGORY", "Model classified this as a complaint",
                        team="hr_people_partners", priority="high", needs_review=True)

    priority = "high" if extraction.urgency in ("high", "critical") else "normal"

    # 3. Required details missing: ask, do not guess.
    missing = [f for f in REQUIRED_FIELDS.get(extraction.category, ()) if not extraction.fields.get(f)]
    if missing:
        return Decision("ask_missing_info", "MISSING_INFO", f"Missing: {', '.join(missing)}",
                        priority=priority, missing=missing)

    # 4. Safe FAQ answer, with a human approving the draft.
    if extraction.category in FAQ_DRAFTABLE and extraction.confidence >= FAQ_CONFIDENCE:
        return Decision("draft_response", "FAQ_DRAFT", "Standard answer available",
                        priority=priority, draft=draft_for(extraction), needs_review=True)

    # 5. Default: send to the owning team.
    return Decision("route_to_team", "ROUTE", f"Category '{extraction.category}'",
                    team=CATEGORY_TEAM.get(extraction.category, "it_service_desk"), priority=priority)
