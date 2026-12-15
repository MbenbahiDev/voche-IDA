"""
The trust label of a person or an organisation (docs/contracts/shared-blocks.md).
Blocks such as Requests or stories have their own trust_label column.
"""
from typing import Optional

from app.core.roles import HEALTH_WORKER


def person_trust_label(user_type: Optional[str], is_verified: Optional[bool]) -> Optional[str]:
    """Health workers whose licence Security approved. Nobody else has a label yet."""
    if user_type == HEALTH_WORKER and is_verified:
        return "verified_health_worker"
    return None


def organisation_trust_label(verification_status: Optional[str]) -> Optional[str]:
    return "verified_organisation" if verification_status == "verified" else None
