"""The contract shared by every block (docs/contracts/shared-blocks.md): tags, trust labels and reports."""
import uuid
from datetime import date, time

import pytest
from pydantic import ValidationError

from app.models.moderation_model import REPORTABLE
from app.schemas.blocks import Audience, BlockLabels, BlockTags, Language, TrustLabel
from app.schemas.community import ReportReason
from app.schemas.moderation import ModerationActionType, ReportTargetType
from app.tests.test_moderation import (
    BASE, decide, fetchrow, make_post, make_user, notifications_for, queue, setup,  # noqa: F401
)


# ----------------------------------------------------------------------
# Tags and trust labels (no database)
# ----------------------------------------------------------------------
def test_a_block_without_tags_is_for_everyone_everywhere():
    tags = BlockTags()
    assert (tags.topic_ids, tags.place_codes) == ([], [])
    assert tags.language == Language.en
    assert tags.audience == Audience.everyone


def test_place_codes_are_cleaned_and_repeats_removed():
    tags = BlockTags(place_codes=[" ke ", "KE", "us-ca", "east_africa", "EUROPE"])
    assert tags.place_codes == ["KE", "US-CA", "EAST_AFRICA", "EUROPE"]


@pytest.mark.parametrize("code", ["", "K", "KEN", "Kenya!", "KE-", "EAST AFRICA", "_AFRICA", "A" * 21])
def test_wrong_place_codes_are_refused(code):
    with pytest.raises(ValidationError):
        BlockTags(place_codes=[code])


def test_repeated_topics_are_removed():
    topic = uuid.uuid4()
    assert BlockTags(topic_ids=[topic, topic]).topic_ids == [topic]


@pytest.mark.parametrize("field, value", [("audience", "doctors"), ("language", "de")])
def test_unknown_audience_and_language_are_refused(field, value):
    with pytest.raises(ValidationError):
        BlockTags(**{field: value})


def test_a_published_block_always_has_a_trust_label():
    with pytest.raises(ValidationError):
        BlockLabels()
    assert BlockLabels(trust_label="sponsored").trust_label == TrustLabel.sponsored


# ----------------------------------------------------------------------
# Reports on any content
# ----------------------------------------------------------------------
async def send(client, user, target_type, target_id, reason="spam", **extra):
    return await client.post(
        f"{BASE}/moderation/reports",
        json={"target_type": target_type, "target_id": str(target_id), "reason": reason, **extra},
        headers=user["headers"] if user else None,
    )


async def make_trial(status="Recruiting"):
    return (await fetchrow(
        """
        INSERT INTO clinical_trials (title, summary, disease_area, phase, status, sponsor)
        VALUES ('Malaria vaccine study', 'Tests a vaccine', 'Malaria', 'Phase 2', $1, 'Health Org')
        RETURNING trial_id
        """, status,
    ))["trial_id"]


async def make_event(created_by=None, approval_status="approved"):
    return (await fetchrow(
        """
        INSERT INTO events (title, description, type, organizer, event_date, event_time, created_by, approval_status)
        VALUES ('TB webinar', 'About TB', 'webinar', 'WHO', $1, $2, $3, $4) RETURNING event_id
        """, date(2030, 1, 1), time(14, 0), created_by, approval_status,
    ))["event_id"]


async def make_resource(approval_status="approved"):
    return (await fetchrow(
        """
        INSERT INTO resources (title, type, category, description, approval_status)
        VALUES ('HIV guide', 'document', 'HIV', 'Living with HIV', $1) RETURNING resource_id
        """, approval_status,
    ))["resource_id"]


async def make_organisation():
    return (await fetchrow(
        """
        INSERT INTO organizations (org_name, org_type, country, contact_email, description)
        VALUES ('Health Org', 'corporate', 'Kenya', 'hello@example.com', 'We make medicines') RETURNING org_id
        """
    ))["org_id"]


async def test_every_content_type_of_today_can_be_reported(client, setup):  # noqa: F811
    post = await make_post(client, setup["community_id"], setup["author"])
    targets = {
        "post": post["post_id"],
        "user": setup["author"]["id"],
        "trial": await make_trial(),
        "event": await make_event(created_by=setup["author"]["id"]),
        "resource": await make_resource(),
        "organisation": await make_organisation(),
    }
    assert set(targets) - {"post"} <= set(REPORTABLE)
    for target_type, target_id in targets.items():
        res = await send(client, setup["other"], target_type, target_id)
        assert res.status_code == 201, f"{target_type}: {res.text}"
        assert res.json()["target_type"] == target_type

    items = {i["target_type"]: i for i in await queue(client, setup["admin"])}
    assert set(items) == set(targets)
    assert items["trial"]["target_title"] == "Malaria vaccine study"
    assert items["trial"]["target_link"] == f"/trials/{targets['trial']}"
    assert items["trial"]["reported_content"] == items["trial"]["current_content"] == "Tests a vaccine"
    assert items["trial"]["author_id"] is None
    assert items["organisation"]["target_title"] == "Health Org"
    # The member behind an event or a profile is shown with their record
    assert items["event"]["author_id"] == setup["author"]["id"]
    assert items["event"]["author_name"]
    assert items["user"]["author_history"]["reports_received"] == 2  # the post and the profile


async def test_reporting_needs_a_login_and_works_once_per_person(client, setup):  # noqa: F811
    trial_id = await make_trial()
    assert (await send(client, None, "trial", trial_id)).status_code in (401, 403)
    assert (await send(client, setup["other"], "trial", trial_id)).status_code == 201
    repeat = await send(client, setup["other"], "trial", trial_id, reason="other")
    assert repeat.status_code == 409
    assert (await send(client, setup["author"], "trial", trial_id)).status_code == 201


async def test_only_public_content_can_be_reported(client, setup):  # noqa: F811
    hidden = [
        ("trial", await make_trial(status="Draft")),
        ("event", await make_event(approval_status="pending")),
        ("resource", await make_resource(approval_status="rejected")),
        ("trial", uuid.uuid4()),
        ("user", uuid.uuid4()),
        ("comment", uuid.uuid4()),
    ]
    for target_type, target_id in hidden:
        assert (await send(client, setup["other"], target_type, target_id)).status_code == 404, target_type


async def test_types_that_do_not_exist_yet_are_refused_clearly(client, setup):  # noqa: F811
    res = await send(client, setup["other"], "experience_review", uuid.uuid4())
    assert res.status_code == 400
    assert res.json()["detail"]["error"]["code"] == "NOT_REPORTABLE"
    assert (await send(client, setup["other"], "banana", uuid.uuid4())).status_code == 422


async def test_you_cannot_report_yourself(client, setup):  # noqa: F811
    res = await send(client, setup["other"], "user", setup["other"]["id"])
    assert res.status_code == 400
    assert res.json()["detail"]["error"]["code"] == "OWN_ACCOUNT"


async def test_side_effects_and_self_harm_go_ahead_of_other_reports(client, setup):  # noqa: F811
    trial_id, event_id, resource_id = await make_trial(), await make_event(), await make_resource()
    await send(client, setup["other"], "resource", resource_id, reason="spam")
    await send(client, setup["other"], "trial", trial_id, reason="side_effect")
    await send(client, setup["other"], "event", event_id, reason="self_harm")
    priorities = [(i["reason"], i["priority"]) for i in await queue(client, setup["admin"])]
    assert priorities == [("self_harm", "critical"), ("side_effect", "high"), ("spam", "normal")]
    assert [n["title"] for n in await notifications_for(setup["admin"])] == [
        "Possible side effect to pass on", "Urgent report: possible self-harm",
    ]


async def test_a_resolved_report_closes_every_report_on_that_content(client, setup):  # noqa: F811
    trial_id = await make_trial()
    first = (await send(client, setup["other"], "trial", trial_id)).json()
    await send(client, setup["author"], "trial", trial_id)

    # A trial can't be hidden from the queue, and closing the report needs a note
    assert (await decide(client, setup["admin"], first["report_id"], action="hide_content")).status_code == 400
    assert (await decide(client, setup["admin"], first["report_id"], action="resolve_report")).status_code == 422

    res = await decide(client, setup["admin"], first["report_id"], action="resolve_report", reason="Sponsor fixed it")
    assert res.status_code == 200, res.text
    assert res.json()["data"]["report_status"] == "actioned"
    assert res.json()["data"]["reports_closed"] == 2
    assert await queue(client, setup["admin"]) == []
    closed = await queue(client, setup["admin"], status="closed", target_type="trial")
    assert {i["resolution_notes"] for i in closed} == {"Sponsor fixed it"}
    logged = await fetchrow("SELECT action FROM audit_logs WHERE action LIKE 'moderation.%'")
    assert logged["action"] == "moderation.resolve_report"


async def test_the_member_behind_an_event_can_be_warned(client, setup):  # noqa: F811
    event_id = await make_event(created_by=setup["author"]["id"])
    report = (await send(client, setup["other"], "event", event_id)).json()
    res = await decide(client, setup["admin"], report["report_id"], action="warn_user", reason="Please check the date")
    assert res.status_code == 200, res.text
    assert [n["title"] for n in await notifications_for(setup["author"])] == ["Warning from the moderators"]


async def test_posts_are_hidden_or_deleted_not_resolved(client, setup):  # noqa: F811
    post = await make_post(client, setup["community_id"], setup["author"])
    report = (await send(client, setup["other"], "post", post["post_id"])).json()
    res = await decide(client, setup["admin"], report["report_id"], action="resolve_report", reason="Done")
    assert res.status_code == 400


async def test_the_old_community_report_routes_are_gone(client, setup):  # noqa: F811
    post = await make_post(client, setup["community_id"], setup["author"])
    body = {"target_type": "post", "target_id": post["post_id"], "reason": "spam"}
    old = f"{BASE}/community/{setup['community_id']}/report"
    assert (await client.post(old, json=body, headers=setup["other"]["headers"])).status_code in (404, 405)
    res = await client.get(f"{BASE}/community/admin/reports", headers=setup["admin"]["headers"])
    assert res.status_code in (404, 405, 422)
    assert (await send(client, setup["other"], "post", post["post_id"])).status_code == 201


async def test_the_database_accepts_every_value_of_the_contract(client, setup):  # noqa: F811
    async def allowed(constraint):
        definition = (await fetchrow(
            "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conname = $1", constraint
        ))["d"]
        return set(definition.split("'")[1::2])

    assert await allowed("check_target_type") == {t.value for t in ReportTargetType}
    assert await allowed("check_report_reason") == {r.value for r in ReportReason}
    assert await allowed("check_moderation_action_type") == {a.value for a in ModerationActionType}
