"""
Who someone is (user_type) and what they may do on the platform (platform_role).

The values match the CHECK constraints in migration 013 and schema.sql.
"""
from typing import Optional

USER_TYPES = (
    "patient",
    "caregiver",
    "healthcare_professional",
    "researcher",
    "student",
    "civil_society",
    "policymaker",
    "industry",
    "other",
)

# The same mapping is the users.audience column (migration 013)
AUDIENCE_FOR_USER_TYPE = {
    "patient": "patient",
    "caregiver": "patient",
    "healthcare_professional": "health_worker",
    "researcher": "researcher",
    "student": "researcher",
    "industry": "corporate",
    "civil_society": "everyone",
    "policymaker": "everyone",
    "other": "everyone",
}

# The VOCHE Team. Never shown as "superuser".
PLATFORM_ROLES = ("user", "security", "admin")

HEALTH_WORKER = "healthcare_professional"


def audience_for(user_type: Optional[str]) -> Optional[str]:
    return AUDIENCE_FOR_USER_TYPE.get(user_type) if user_type else None


def is_admin(user: Optional[dict]) -> bool:
    return bool(user) and user.get("platform_role") == "admin"


def is_security(user: Optional[dict]) -> bool:
    """Security staff. Admins can do everything Security can."""
    return bool(user) and user.get("platform_role") in ("security", "admin")


def is_health_worker(user: Optional[dict]) -> bool:
    return bool(user) and user.get("user_type") == HEALTH_WORKER
