"""The acceptance checklist of the Developer 2 plan, one part per line:

1. Request lifecycle: a verified company drafts a paid Request for patients, Security approves it, a patient
   answers, they match, it closes, and both rate each other.
2. Corporate safety firewall: a company gets a 403 when it writes to a patient or caregiver, whatever their settings.
3. Trust and audit integrity: sponsored Requests show the company's conflicts of interest, private files open only
   through links that expire, and every Security and admin action is in the audit log.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.main import app
from app.tests.test_connections import FIREWALL, set_permission
from app.tests.test_moderation import make_community, make_post
from app.tests.test_request_answers import answered, decide as choose, rate, request_page
from app.tests.test_requests import create, open_request, people, review, sent_emails, submit  # noqa: F401
from app.tests.test_shared_blocks import make_event, make_resource, make_trial
from app.tests.test_surveys_phase2 import builder_body
from app.tests.test_verifications import BASE, decide as verify, organisation, send_company, send_organisation, sql


async def company_rep(client, people, conflicts="Makes HIV medicines"):  # noqa: F811
    """An industry member whose own account and company Security verified."""
    company = await organisation("Health Pharma", "corporate", admin=people["org_admin"])
    account = (await send_company(client, people["rep"], company)).json()
    await verify(client, people["security"], account["verification_id"], "approved")
    sent = (await send_organisation(client, people["org_admin"], company, conflicts_of_interest=conflicts)).json()
    await verify(client, people["security"], sent["verification_id"], "approved")
    return people["rep"]


async def recorded():
    return {r["action"] for r in await sql("SELECT DISTINCT action FROM audit_logs", fetch="fetch")}


# ----------------------------------------------------------------------
# 1. Request lifecycle
# ----------------------------------------------------------------------
async def test_a_paid_company_request_from_draft_to_two_way_feedback(client, people):  # noqa: F811
    rep, patient, security = await company_rep(client, people), people["patient"], people["security"]
    draft = await create(
        client, rep, request_type="patient_input", audience="patient", participants_needed=1,
        title="Patients to review a medicine leaflet",
        description="A 30-minute call about whether our HIV medicine leaflet is easy to understand.",
        compensation_amount=40, compensation_currency="USD", compensation_details="Paid within two weeks of the call.",
    )
    assert draft["status"] == "draft"
    request_id = draft["id"]
    assert (await submit(client, rep, request_id))["status"] == "pending_security_check"

    # Nobody can answer before Security has checked the purpose and the pay
    assert (await client.get(f"{BASE}/requests/{request_id}", headers=patient["headers"])).status_code == 404
    res = await review(client, security, request_id, "approve", note="40 USD for 30 minutes is fair; clear purpose.")
    assert res.status_code == 200 and res.json()["status"] == "open"
    assert "request.approved" in await recorded()

    seen = await request_page(client, patient, request_id)
    assert seen["is_sponsored"] and seen["trust_label"] == "sponsored"
    assert seen["organisation"]["conflicts_of_interest"] == "Makes HIV medicines"
    answer = await answered(client, patient, request_id, pitch="I take this medicine and can join a call in the evening.")
    res = await choose(client, rep, request_id, answer["id"], "match")
    assert res.status_code == 200 and res.json()["status"] == "matched"
    assert (await request_page(client, rep, request_id))["status"] == "closed"  # the only place is filled

    assert (await rate(client, rep, request_id, patient, 5, "Very helpful.")).status_code == 201
    assert (await rate(client, patient, request_id, rep, 4, "Clear and on time.")).status_code == 201
    assert (await request_page(client, rep, request_id))["status"] == "feedback_completed"


# ----------------------------------------------------------------------
# 2. Corporate safety firewall
# ----------------------------------------------------------------------
@pytest.mark.parametrize("patient_side", ["patient", "caregiver"])
async def test_a_company_gets_a_403_whatever_the_persons_settings(client, people, patient_side):  # noqa: F811
    rep, other = await company_rep(client, people), people[patient_side]
    await set_permission(client, other, "everyone")
    await set_permission(client, rep, "everyone")
    for sender, receiver in ((rep, other), (other, rep)):
        for path in ("/messaging/chats/direct", "/connections"):
            res = await client.post(f"{BASE}{path}", json={"user_id": receiver["id"]}, headers=sender["headers"])
            assert res.status_code == 403, f"{path}: {res.text}"
            assert FIREWALL in res.text
    assert await sql("SELECT COUNT(*) FROM chat_channels", fetch="fetchval") == 0


# ----------------------------------------------------------------------
# 3. Trust and audit integrity
# ----------------------------------------------------------------------
async def test_private_files_open_only_through_links_that_expire(client, people):  # noqa: F811
    org_id = await organisation(admin=people["org_admin"])
    sent = (await send_organisation(client, people["org_admin"], org_id)).json()
    link = (await client.get(f"{BASE}/verifications/{sent['verification_id']}/document",
                             headers=people["security"]["headers"])).json()
    left = datetime.fromisoformat(link["expires_at"].replace("Z", "+00:00")) - datetime.now(timezone.utc)
    assert timedelta(0) < left <= timedelta(minutes=15)
    assert (await client.get(link["url"])).status_code == 200

    # The link is signed: with another token it opens nothing, and the storage key alone is no address
    folder, token, name = link["url"].rsplit("/", 2)
    assert (await client.get(f"{folder}/{'A' * len(token)}/{name}")).status_code in (403, 404)
    key = await sql("SELECT document_url FROM verifications WHERE verification_id = $1", sent["verification_id"], fetch="fetchval")
    assert key not in link["url"]
    assert (await client.get(f"{BASE}/files/{key}")).status_code in (403, 404)


async def test_every_kind_of_team_action_is_in_the_audit_log(client, people):  # noqa: F811
    security, admin, patient = people["security"], people["admin"], people["patient"]

    async def call(method, path, user, expected=(200, 201), **kwargs):
        res = await client.request(method, f"{BASE}{path}", headers=user["headers"], **kwargs)
        assert res.status_code in expected, f"{method} {path}: {res.status_code} {res.text}"
        return res.json()

    # Verifications, with a private file opened on the way
    org_id = await organisation(admin=people["org_admin"])
    sent = (await send_organisation(client, people["org_admin"], org_id)).json()
    await call("GET", f"/verifications/{sent['verification_id']}/document", security)
    await verify(client, security, sent["verification_id"], "approved")

    # Requests: the Security check and a suggested answer
    request = await open_request(client, people, audience="patient", title="Patients to review a study leaflet")
    answer = await answered(client, patient, request["id"], pitch="I would like to read the leaflet and comment on it.")
    await call("POST", f"/requests/{request['id']}/responses/{answer['id']}/suggest", security)

    # Resources and events: reviews, and an admin's own event, which needs none
    resource_id, event_id = await make_resource("pending"), await make_event(patient["id"], "pending")
    await call("PATCH", f"/resources/{resource_id}/approval", security, json={"decision": "approve"})
    await call("PATCH", f"/events/{event_id}/approval", security, json={"decision": "reject", "reason": "Not about health"})
    await call("POST", "/events/", admin, json={
        "title": "Open day for members", "description": "Meet the VOCHE Team and ask your questions.",
        "type": "webinar", "organizer": "VOCHE", "event_date": (date.today() + timedelta(days=30)).isoformat(),
        "event_time": "15:00:00", "timezone": "Europe/Paris", "virtual_link": "https://meet.example.com/open-day",
    })

    # Moderation, escalations, and an admin editing someone else's post
    community_id = await make_community()
    post = await make_post(client, community_id, patient)
    report = await call("POST", "/moderation/reports", people["doctor"],
                        json={"target_type": "post", "target_id": post["post_id"], "reason": "other"})
    await call("POST", f"/moderation/reports/{report['report_id']}/escalation", security, json={"escalation": "legal"})
    await call("POST", f"/moderation/reports/{report['report_id']}/escalation/sent", security, json={"note": "Legal desk"})
    await call("POST", f"/moderation/reports/{report['report_id']}/decide", security,
               json={"action": "warn_user", "reason": "Please check the guidelines"})
    await call("PATCH", f"/community/{community_id}/posts/{post['post_id']}", admin, json={"title": "Edited by the team"})

    # Trials, surveys, an organisation's members, announcements and exports
    trial_id = await make_trial()
    await call("PATCH", f"/trials/{trial_id}/manager", admin, json={"hcp_email": None})
    await call("POST", "/surveys/", admin, json=builder_body())
    await sql("INSERT INTO organization_members (org_id, user_id, role, status) VALUES ($1, $2, 'member', 'pending')",
              org_id, people["researcher"]["id"])
    await call("POST", f"/organizations/{org_id}/members/{people['researcher']['id']}/decide", admin, json={"action": "accept"})
    await call("POST", "/system/announce", admin, json={"title": "Maintenance", "message": "VOCHE is down on Sunday morning."})
    res = await client.get(f"{BASE}/system/audit-logs/export", headers=admin["headers"])
    assert res.status_code == 200

    assert await recorded() >= {
        "file.opened", "verification.approved", "request.approved", "request.answer_suggested",
        "resource.approved", "event.rejected", "event.published",
        "moderation.escalation_set", "moderation.escalation_sent", "moderation.warn_user", "moderation.post_edited",
        "trial_manager_changed", "survey.created", "organisation.member_decided",
        "system.announcement_sent", "audit.exported",
    }
    # Each of them says who did it
    team = {security["id"], admin["id"]}
    actors = {str(r["user_id"]) for r in await sql("SELECT DISTINCT user_id FROM audit_logs", fetch="fetch")}
    assert actors == team


# Every route only the VOCHE Team can call that changes something, and what it records
STAFF_CHECKS = {"admin_required", "team_required", "_require_team", "_security_only"}
RECORDED_AS = {
    ("PATCH", "/api/v1/trials/{trial_id}/manager"): "trial_manager_changed",
    ("POST", "/api/v1/trials/sync"): "trial_sync_triggered",
    ("POST", "/api/v1/moderation/reports/{report_id}/escalation"): "moderation.escalation_set / _removed",
    ("POST", "/api/v1/moderation/reports/{report_id}/escalation/sent"): "moderation.escalation_sent",
    ("POST", "/api/v1/moderation/reports/{report_id}/decide"): "moderation.<action>",
    ("PATCH", "/api/v1/verifications/{verification_id}"): "verification.<decision>",
    ("POST", "/api/v1/requests/{request_id}/review"): "request.<decision>",
    ("POST", "/api/v1/requests/{request_id}/responses/{response_id}/suggest"): "request.answer_suggested",
    ("PATCH", "/api/v1/resources/{resource_id}/approval"): "resource.<decision>",
    ("PATCH", "/api/v1/events/{event_id}/approval"): "event.<decision>",
}


def test_a_new_staff_route_must_say_what_it_records():
    """If this fails, you added a route for Security or admins: write to the audit log in it (AuditService),
    then add it to RECORDED_AS."""
    def checks(dependant):
        for dependency in dependant.dependencies:
            yield getattr(dependency.call, "__name__", "")
            yield from checks(dependency)

    found = {
        (method, route.path)
        for route in app.routes if hasattr(route, "dependant") and STAFF_CHECKS & set(checks(route.dependant))
        for method in route.methods - {"GET", "HEAD", "OPTIONS"}
    }
    assert found == set(RECORDED_AS)
