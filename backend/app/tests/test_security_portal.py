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


# ----------------------------------------------------------------------
# What Security can do in the portal (milestone 2.4, part b)
# ----------------------------------------------------------------------
async def decide(client, user, report_id, **body):
    return await client.post(f"{BASE}/moderation/reports/{report_id}/decide", json=body, headers=user["headers"])


async def test_security_reviews_the_queue_but_only_admins_ban(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    first = await report(client, team["other"], "post", post["post_id"], "spam")
    assert (await client.get(f"{BASE}/moderation/queue", headers=team["patient"]["headers"])).status_code == 403

    res = await decide(client, team["security"], first["report_id"], action="ban_user", reason="Spam")
    assert res.status_code == 403
    assert res.json()["detail"]["error"]["code"] == "ADMIN_ONLY"
    res = await decide(client, team["security"], first["report_id"], action="hide_content", reason="Spam")
    assert res.status_code == 200, res.text
    assert await sql("SELECT moderation_status FROM forum_posts WHERE post_id = $1", post["post_id"], fetch="fetchval") == "hidden"

    second = await report(client, team["other"], "user", team["patient"]["id"], "harassment")
    res = await decide(client, team["security"], second["report_id"], action="suspend_user",
                       reason="Repeated spam", duration_hours=24)
    assert res.status_code == 200, res.text


async def test_only_admins_act_on_voche_team_accounts(client, team):
    colleague = await person(client, "colleague", "other", "security")
    report_id = (await report(client, team["patient"], "user", colleague["id"], "harassment"))["report_id"]
    res = await decide(client, team["security"], report_id, action="warn_user", reason="Rude reply")
    assert res.status_code == 400
    assert res.json()["detail"]["error"]["code"] == "TEAM_ACCOUNT"
    assert (await decide(client, team["admin"], report_id, action="warn_user", reason="Rude reply")).status_code == 200


async def test_flags_and_member_reports_are_listed_apart(client, team):
    community_id = await make_community()
    flagged = await make_post(client, community_id, team["patient"], content=SIDE_EFFECT_TEXT)
    clean = await make_post(client, community_id, team["patient"])
    await report(client, team["other"], "post", clean["post_id"], "spam")

    flags = await queue(client, team["security"], source="auto_filter")
    member_reports = await queue(client, team["security"], source="user")
    assert [i["target_id"] for i in flags] == [flagged["post_id"]]
    assert [i["target_id"] for i in member_reports] == [clean["post_id"]]


async def test_security_reviews_resources_and_events(client, team):
    resource_id = await sql(
        """INSERT INTO resources (title, description, type, category, language, approval_status, submitted_by)
           VALUES ('A guide waiting', 'A guide that waits for the VOCHE Team to review it.', 'document', 'General', 'en',
                   'pending', $1) RETURNING resource_id""",
        team["researcher"]["id"], fetch="fetchval",
    )
    assert (await client.get(f"{BASE}/resources/pending", headers=team["patient"]["headers"])).status_code == 403
    pending = (await client.get(f"{BASE}/resources/pending", headers=team["security"]["headers"])).json()["data"]
    assert [str(r["resource_id"]) for r in pending] == [str(resource_id)]
    assert (await client.get(f"{BASE}/resources/{resource_id}", headers=team["security"]["headers"])).status_code == 200
    res = await client.patch(f"{BASE}/resources/{resource_id}/approval", json={"decision": "approve"},
                             headers=team["security"]["headers"])
    assert res.status_code == 200, res.text
    assert (await client.get(f"{BASE}/events/pending", headers=team["security"]["headers"])).status_code == 200


async def test_the_overview_counts_what_waits_in_each_tab(client, team):
    community_id = await make_community()
    await make_post(client, community_id, team["patient"], content=SIDE_EFFECT_TEXT)
    clean = await make_post(client, community_id, team["patient"])
    await report(client, team["other"], "post", clean["post_id"], "medical_advice")

    assert (await client.get(f"{BASE}/system/admin/overview", headers=team["patient"]["headers"])).status_code == 403
    res = await client.get(f"{BASE}/system/admin/overview", headers=team["security"]["headers"])
    assert res.status_code == 200, res.text
    queues = res.json()["queues"]
    assert queues["open_flags"] == 1
    assert queues["open_member_reports"] == 1
    assert queues["escalations_waiting"] == 2


# ----------------------------------------------------------------------
# The audit log: filters for the team, an export for admins
# ----------------------------------------------------------------------
async def audit(client, user, **params):
    res = await client.get(f"{BASE}/system/audit-logs", params=params, headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def test_the_team_reads_and_filters_the_audit_log(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    report_id = (await report(client, team["other"], "post", post["post_id"], "spam"))["report_id"]
    await escalate(client, team["security"], report_id, "legal", note="=HYPERLINK(\"http://x\")")
    await decide(client, team["admin"], report_id, action="approve_content", reason="Fine")
    async with PostgresDB.get_pool().acquire() as conn:
        await AuditService(conn).log_action(user_id=team["patient"]["id"], action="trial_consent_signed",
                                            target_type="trial", target_id=post["post_id"])

    assert (await client.get(f"{BASE}/system/audit-logs", headers=team["patient"]["headers"])).status_code == 403
    everything = await audit(client, team["security"])
    assert "legal sign-off" in everything["meta"]["retention"]
    assert {e["action"] for e in everything["data"]} >= {
        "moderation.escalation_set", "moderation.approve_content", "trial_consent_signed",
    }

    team_only = await audit(client, team["security"], team_only="true")
    assert {e["action"] for e in team_only["data"]} == {"moderation.escalation_set", "moderation.approve_content"}
    assert {e["actor_role"] for e in team_only["data"]} == {"security", "admin"}

    mine = await audit(client, team["security"], actor_id=team["security"]["id"])
    assert [e["action"] for e in mine["data"]] == ["moderation.escalation_set"]
    assert [e["action"] for e in (await audit(client, team["security"], category="trial"))["data"]] == ["trial_consent_signed"]
    assert len((await audit(client, team["security"], search="HYPERLINK"))["data"]) == 1
    assert (await audit(client, team["security"], date_to="2000-01-01"))["meta"]["total"] == 0
    res = await client.get(f"{BASE}/system/audit-logs", params={"date_from": "2030-01-02", "date_to": "2030-01-01"},
                           headers=team["security"]["headers"])
    assert res.status_code == 422


async def test_only_admins_export_the_audit_log_and_the_export_is_logged(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    report_id = (await report(client, team["other"], "post", post["post_id"], "spam"))["report_id"]
    await escalate(client, team["security"], report_id, "legal", note="=cmd|' /C calc'!A0")

    url = f"{BASE}/system/audit-logs/export"
    assert (await client.get(url, headers=team["security"]["headers"])).status_code == 403
    res = await client.get(url, params={"team_only": "true"}, headers=team["admin"]["headers"])
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/csv")
    assert "voche-audit-log-" in res.headers["content-disposition"]
    lines = res.text.lstrip("﻿").splitlines()
    assert lines[0] == "time,person,role,action,target_type,target_id,details"
    assert len(lines) == 2 and "moderation.escalation_set" in lines[1]
    assert "Security" in lines[1] and "security" in lines[1]

    [export] = await sql("SELECT user_id, metadata FROM audit_logs WHERE action = 'audit.exported'", fetch="fetch")
    assert str(export["user_id"]) == team["admin"]["id"]
    assert '"rows": 1' in export["metadata"] and '"team_only": "True"' in export["metadata"]


def test_csv_cells_cant_run_as_formulas():
    from app.services.admin_service import _cell
    assert _cell("=SUM(A1)") == "'=SUM(A1)"
    assert _cell("@foo") == "'@foo"
    assert _cell("plain text") == "plain text"
    assert _cell(None) == ""


# ----------------------------------------------------------------------
# Staff actions that are now recorded
# ----------------------------------------------------------------------
async def actions(user_id):
    return [r["action"] for r in await sql(
        "SELECT action FROM audit_logs WHERE user_id = $1 ORDER BY created_at", user_id, fetch="fetch",
    )]


async def test_opening_someone_elses_private_file_is_recorded(client, team):
    from app.tests.test_verifications import organisation, send_organisation
    org_id = await organisation("Patients United", "patient_group", admin=team["other"])
    verification = (await send_organisation(client, team["other"], org_id)).json()
    url = f"{BASE}/verifications/{verification['verification_id']}/document"

    assert (await client.get(url, headers=team["other"]["headers"])).status_code == 200  # their own: not recorded
    assert await actions(team["other"]["id"]) == []
    assert (await client.get(url, headers=team["security"]["headers"])).status_code == 200
    row = await sql("SELECT target_type, target_id, metadata FROM audit_logs WHERE action = 'file.opened'", fetch="fetchrow")
    assert row["target_type"] == "verification" and str(row["target_id"]) == verification["verification_id"]
    assert '"file": "verification_document"' in row["metadata"]
    assert team["other"]["id"] in row["metadata"]


async def test_an_admin_changing_someone_elses_post_is_recorded(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    base = f"{BASE}/community/{community_id}"
    res = await client.patch(f"{base}/posts/{post['post_id']}", json={"title": "Edited by the team"},
                             headers=team["admin"]["headers"])
    assert res.status_code == 200, res.text
    res = await client.patch(f"{base}/posts/{post['post_id']}", json={"title": "Edited by me again"},
                             headers=team["patient"]["headers"])
    assert res.status_code == 200, res.text
    assert (await client.delete(f"{base}/posts/{post['post_id']}", headers=team["admin"]["headers"])).status_code == 200

    assert await actions(team["admin"]["id"]) == ["moderation.post_edited", "moderation.post_deleted"]
    assert await actions(team["patient"]["id"]) == []


async def test_announcements_are_recorded(client, team):
    res = await client.post(f"{BASE}/system/announce", json={
        "title": "Planned maintenance", "message": "VOCHE will be unavailable on Sunday from 2 to 3 am.",
    }, headers=team["admin"]["headers"])
    assert res.status_code == 200, res.text
    row = await sql("SELECT action, metadata FROM audit_logs WHERE user_id = $1", team["admin"]["id"], fetch="fetchrow")
    assert row["action"] == "system.announcement_sent"
    assert '"scope": "global"' in row["metadata"]


async def test_the_escalations_view_lists_tagged_reports_whatever_the_decision(client, team):
    community_id = await make_community()
    post = await make_post(client, community_id, team["patient"])
    side = await report(client, team["other"], "post", post["post_id"], "side_effect")
    await decide(client, team["security"], side["report_id"], action="approve_content", reason="Nothing to hide")

    assert await queue(client, team["security"], escalation="waiting") == []  # open reports only
    [item] = await queue(client, team["security"], escalation="waiting", status="all")
    assert item["report_id"] == side["report_id"] and item["status"] == "dismissed"
