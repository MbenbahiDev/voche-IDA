"""
The labels and tags every public block carries (requests, trials, guides, stories, people...).

Shared between developers: docs/contracts/shared-blocks.md describes it, and
frontend/src/types/blocks.ts mirrors it. Change the three together.
"""
import re
from enum import Enum
from typing import List
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class TrustLabel(str, Enum):
    """One per block. Set by the platform, never sent by the user."""
    verified_health_worker = "verified_health_worker"
    verified_organisation = "verified_organisation"
    lived_experience = "lived_experience"
    expert_reviewed = "expert_reviewed"
    sponsored = "sponsored"
    automated_feed = "automated_feed"


class Audience(str, Enum):
    patient = "patient"                # patients and caregivers
    health_worker = "health_worker"
    researcher = "researcher"
    corporate = "corporate"
    everyone = "everyone"


class Language(str, Enum):
    en = "en"
    fr = "fr"
    es = "es"
    ar = "ar"


# KE (ISO 3166 country), US-CA (ISO 3166 subdivision) or EAST_AFRICA (region)
_PLACE_CODE = re.compile(r"[A-Z]{2}(-[A-Z0-9]{1,3})?|[A-Z]{4,}(_[A-Z]+)*")
MAX_PLACE_CODE = 20


class BlockTags(BaseModel):
    """The 4 tags: topics, places, language and audience. Extend it in a block's create schema."""
    topic_ids: List[UUID] = Field(default_factory=list, max_length=10)
    place_codes: List[str] = Field(
        default_factory=list, max_length=50,
        description="ISO 3166 codes or regions, e.g. KE, US-CA, EAST_AFRICA. Empty means anywhere.",
    )
    language: Language = Language.en
    audience: Audience = Audience.everyone

    @field_validator("topic_ids")
    @classmethod
    def unique_topics(cls, value: List[UUID]) -> List[UUID]:
        return list(dict.fromkeys(value))

    @field_validator("place_codes")
    @classmethod
    def clean_place_codes(cls, value: List[str]) -> List[str]:
        codes = list(dict.fromkeys(code.strip().upper() for code in value))
        for code in codes:
            if len(code) > MAX_PLACE_CODE or not _PLACE_CODE.fullmatch(code):
                raise ValueError(f"'{code}' is not a place code. Use codes like KE, US-CA or EAST_AFRICA")
        return codes


class BlockLabels(BlockTags):
    """The 4 tags and the trust label. Extend it in a block's response schema."""
    trust_label: TrustLabel
