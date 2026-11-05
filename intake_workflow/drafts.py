"""Fixed reply templates. A person approves every draft before it is sent."""

from .models import Extraction

PASSWORD_RESET = (
    "Hello,\n\nTo reset your {system} password, use the 'Forgot password' link on the sign-in page. "
    "You will get an email with a reset link that is valid for 30 minutes. "
    "If you do not receive it, reply to this message and we will help.\n\nIT Service Desk"
)


def draft_for(extraction: Extraction) -> str:
    """Return the reply text for a draftable category."""
    return PASSWORD_RESET.format(system=extraction.fields.get("system", "account"))
