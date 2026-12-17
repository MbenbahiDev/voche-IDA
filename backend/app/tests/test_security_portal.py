"""The Security portal (milestone 2.4): flagging possible side effects and medical advice,
escalation tags, and an audit log that can only grow."""
import asyncpg
import pytest

from app.services.audit_service import AuditService
from app.services.moderation_service import score_content
from app.db.postgres import PostgresDB
from app.tests.test_moderation import make_community, make_post
from app.tests.test_requests import create, submit
from app.tests.test_verifications import BASE, person, sql

SIDE_EFFECT_TEXT = "Since starting the new pills I got a rash and felt dizzy every morning."
MEDICAL_ADVICE_TEXT = "You should double your dose if the pain comes back, it worked for me."
ESCALATION_NOTICE = "Possible side effect to pass on"


@pytest.fixture
async def team(client, setup_test_db):
    return {
        "security": await person(client, "security", "other", "security"),
        "admin": await person(client, "boss", "other", "admin"),
        "patient": await person(client, "patient"),
        "other": await person(client, "other", "caregiver"),
        "researcher": await person(client, "researcher", "researcher"),
    }


async def report(client, user, target_type, target_id, reason):
    res = await client.post(f"{BASE}/moderation/reports", json={
        "target_type": target_type, "target_id": target_id, "reason": reason,
    }, headers=user["headers"])
    assert res.status_code == 201, res.text
    return res.json()


async def queue(client, user, **params):
    res = await client.get(f"{BASE}/moderation/queue", params=params, headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()["data"]


async def escalate(client, user, report_id, escalation, note=None):
    return await client.post(f"{BASE}/moderation/reports/{report_id}/escalation",
                             json={"escalation": escalation, "note": note}, headers=user["headers"])


async def mark_sent(client, user, report_id, note):
    return await client.post(f"{BASE}/moderation/reports/{report_id}/escalation/sent",
                             json={"note": note}, headers=user["headers"])


async def notices(user_id, title):
    return await sql("SELECT COUNT(*) FROM notifications WHERE user_id = $1 AND title = $2",
                     user_id, title, fetch="fetchval")


# ----------------------------------------------------------------------
# The filter (no database)
# ----------------------------------------------------------------------
def test_side_effects_and_medical_advice_are_flagged_and_never_held():
    side = score_content(SIDE_EFFECT_TEXT)
    assert side.needs_review and not side.held
    assert side.category == "side_effect"
    assert side.escalation == "pharmacovigilance"
    assert side.priority == "high"

    advice = score_content(MEDICAL_ADVICE_TEXT)
    assert advice.needs_review and not advice.held
    assert advice.category == "medical_advice"
    assert advice.escalation == "legal"

    both = score_content(SIDE_EFFECT_TEXT, MEDICAL_ADVICE_TEXT)
    assert both.escalation == "pharmacovigilance"  # the one with a possible reporting deadline comes first
    assert not both.held

    # Asking about side effects is not describing one
    assert not score_content("What are the side effects of PrEP? I'm thinking about starting it.").needs_review


def test_flag_only_categories_dont_push_content_over_the_hold_line():
    hostile = "Nobody cares about you, so shut up."
    alone = score_content(hostile)
    assert alone.needs_review and not alone.held

    with_advice = score_content(hostile, MEDICAL_ADVICE_TEXT)
    assert with_advice.score >= 0.7          # the total still shows everything that matched
    assert not with_advice.held               # but medical advice can't hold content
    assert with_advice.escalation == "legal"


# ----------------------------------------------------------------------
# Flags reach the VOCHE Team with their tag
# ----------------------------------------------------------------------
async def test_a_post_describing_a_side_effect_is_published_and_tagged(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"], content=SIDE_EFFECT_TEXT)
    assert post["moderation_status"] == "approved"

    [item] = await queue(client, team["admin"], escalation="pharmacovigilance")
    assert item["target_id"] == post["post_id"]
    assert item["source"] == "auto_filter"
    assert item["priority"] == "high"
    assert item["escalation_sent_at"] is None

    # Security and admins are told once, not at every edit
    assert await notices(team["security"]["id"], ESCALATION_NOTICE) == 1
    assert await notices(team["admin"]["id"], ESCALATION_NOTICE) == 1
    res = await client.patch(f"{BASE}/community/{community_id}/posts/{post['post_id']}",
                             json={"content": SIDE_EFFECT_TEXT + " It stopped after a week."},
                             headers=team["patient"]["headers"])
    assert res.status_code == 200, res.text
    assert await notices(team["security"]["id"], ESCALATION_NOTICE) == 1
    assert len(await queue(client, team["admin"], escalation="pharmacovigilance")) == 1


async def test_member_reports_get_the_tag_of_their_reason(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    side = await report(client, team["other"], "post", post["post_id"], "side_effect")
    advice = await report(client, team["researcher"], "post", post["post_id"], "medical_advice")
    spam = await report(client, team["security"], "post", post["post_id"], "spam")

    tags = {r["report_id"]: r["escalation"] for r in await queue(client, team["admin"])}
    assert tags[side["report_id"]] == "pharmacovigilance"
    assert tags[advice["report_id"]] == "legal"
    assert tags[spam["report_id"]] is None


async def test_requests_are_checked_when_they_are_sent(client, team):
    draft = await create(client, team["researcher"],
                         description="We need reviewers. " + MEDICAL_ADVICE_TEXT)
    assert await sql("SELECT COUNT(*) FROM content_reports", fetch="fetchval") == 0  # drafts are private

    sent = await submit(client, team["researcher"], draft["id"])
    assert sent["status"] == "open"  # flagged, never held
    row = await sql("SELECT target_type, source, escalation FROM content_reports WHERE target_id = $1",
                    draft["id"], fetch="fetchrow")
    assert dict(row) == {"target_type": "request", "source": "auto_filter", "escalation": "legal"}


# ----------------------------------------------------------------------
# The team tags reports and records when they passed them on
# ----------------------------------------------------------------------
async def test_the_team_tags_and_passes_on_reports(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    report_id = (await report(client, team["other"], "post", post["post_id"], "other"))["report_id"]

    assert (await escalate(client, team["patient"], report_id, "legal")).status_code == 403

    res = await escalate(client, team["security"], report_id, "legal", note="Reads like dosing advice")
    assert res.status_code == 200, res.text
    assert res.json()["data"]["escalation"] == "legal"
    res = await escalate(client, team["security"], report_id, None)
    assert res.json()["data"]["escalation"] is None
    res = await escalate(client, team["security"], report_id, "pharmacovigilance")
    assert res.json()["data"]["escalation"] == "pharmacovigilance"
    assert await notices(team["admin"]["id"], ESCALATION_NOTICE) == 1

    assert (await mark_sent(client, team["security"], report_id, "")).status_code == 422
    res = await mark_sent(client, team["security"], report_id, "Sent to the safety desk, ref PV-1042")
    assert res.status_code == 200, res.text
    sent = res.json()["data"]
    assert sent["escalation_sent_at"] and sent["escalation_sent_by"] == team["security"]["id"]
    assert sent["escalation_note"] == "Sent to the safety desk, ref PV-1042"

    # Once passed on, it stays as it is
    assert (await escalate(client, team["admin"], report_id, None)).status_code == 409
    assert (await mark_sent(client, team["admin"], report_id, "Again")).status_code == 409

    actions = [r["action"] for r in await sql(
        "SELECT action FROM audit_logs WHERE metadata->>'report_id' = $1 ORDER BY created_at", report_id, fetch="fetch",
    )]
    assert actions == [
        "moderation.escalation_set", "moderation.escalation_removed",
        "moderation.escalation_set", "moderation.escalation_sent",
    ]


async def test_a_report_without_a_tag_cant_be_passed_on(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    report_id = (await report(client, team["other"], "post", post["post_id"], "spam"))["report_id"]
    res = await mark_sent(client, team["security"], report_id, "To legal")
    assert res.status_code == 400
    assert res.json()["detail"]["error"]["code"] == "NOT_ESCALATED"


async def test_the_queue_filters_by_tag(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    side = await report(client, team["other"], "post", post["post_id"], "side_effect")
    advice = await report(client, team["researcher"], "post", post["post_id"], "medical_advice")
    await report(client, team["security"], "post", post["post_id"], "spam")
    await mark_sent(client, team["security"], advice["report_id"], "Legal team, by email")

    def ids(items):
        return {i["report_id"] for i in items}

    assert ids(await queue(client, team["admin"], escalation="any")) == {side["report_id"], advice["report_id"]}
    assert ids(await queue(client, team["admin"], escalation="waiting")) == {side["report_id"]}
    assert ids(await queue(client, team["admin"], escalation="legal")) == {advice["report_id"]}


# ----------------------------------------------------------------------
# The audit log can only grow
# ----------------------------------------------------------------------
async def test_the_audit_log_can_only_grow(client, team):
    async with PostgresDB.get_pool().acquire() as conn:
        entry = await AuditService(conn).log_action(
            user_id=team["security"]["id"], action="moderation.escalation_set",
            target_type="post", target_id=team["patient"]["id"], metadata={"note": "test"},
        )
        log_id = entry["log_id"]
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("UPDATE audit_logs SET action = 'changed' WHERE log_id = $1", log_id)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            # Clearing the account link is only allowed if nothing else changes
            await conn.execute("UPDATE audit_logs SET metadata = '{}'::jsonb, user_id = NULL WHERE log_id = $1", log_id)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("DELETE FROM audit_logs WHERE log_id = $1", log_id)

        # Deleting an account keeps its entries, without the link to the account
        await conn.execute("DELETE FROM users WHERE id = $1", team["security"]["id"])
        row = await conn.fetchrow("SELECT user_id, action, metadata FROM audit_logs WHERE log_id = $1", log_id)
    assert row["user_id"] is None
    assert row["action"] == "moderation.escalation_set"
