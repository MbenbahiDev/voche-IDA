"""The Request marketplace (migration 012): posting, the Security check, finding Requests, closing them."""
from datetime import datetime, timedelta, timezone

import pytest

from app.db.postgres import PostgresDB
from app.services import request_service
from app.services.email import EmailService
from app.tests.test_verifications import BASE, decide, organisation, person, send_company, send_organisation, sql


@pytest.fixture(autouse=True)
def sent_emails(monkeypatch):
    emails = []

    async def fake_send(to, subject, text, link=None):
        emails.append({"to": to, "subject": subject, "text": text, "link": link})
        return True

    monkeypatch.setattr(EmailService, "send_message", fake_send)
    return emails


@pytest.fixture
async def people(client, setup_test_db):
    return {
        "security": await person(client, "security", "other", "security"),
        "admin": await person(client, "boss", "other", "admin"),
        "patient": await person(client, "patient"),
        "caregiver": await person(client, "carer", "caregiver"),
        "doctor": await person(client, "doctor", "healthcare_professional"),
        "researcher": await person(client, "researcher", "researcher"),
        "policymaker": await person(client, "policy", "policymaker"),
        "rep": await person(client, "rep", "industry"),
        "org_admin": await person(client, "orgadmin", "civil_society"),
    }


def request_body(**overrides):
    body = {
        "request_type": "participants",
        "title": "Researchers to review a study protocol",
        "description": "We are looking for researchers to review a short HIV study protocol.",
        "audience": "researcher",
        "language": "en",
        "place_codes": ["KE"],
        "participants_needed": 2,
    }
    body.update(overrides)
    return body


async def create(client, user, **overrides):
    res = await client.post(f"{BASE}/requests", json=request_body(**overrides), headers=user["headers"])
    assert res.status_code == 201, res.text
    return res.json()


async def submit(client, user, request_id):
    res = await client.post(f"{BASE}/requests/{request_id}/submit", headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def review(client, reviewer, request_id, decision, note="Fair pay and clear purpose."):
    return await client.post(f"{BASE}/requests/{request_id}/review",
                             json={"decision": decision, "note": note}, headers=reviewer["headers"])


async def open_request(client, people, author="researcher", **overrides):
    """A Request on the marketplace, through the Security check if it needs one."""
    request = await submit(client, people[author], (await create(client, people[author], **overrides))["id"])
    if request["status"] == "pending_security_check":
        res = await review(client, people["security"], request["id"], "approve")
        assert res.status_code == 200, res.text
        request = res.json()
    assert request["status"] == "open"
    return request


async def listing(client, user, **params):
    res = await client.get(f"{BASE}/requests", params=params, headers=user["headers"])
    assert res.status_code == 200, res.text
    return [item["title"] for item in res.json()["data"]]


async def demand_log(request_id):
    rows = await sql("SELECT event_type, from_status, to_status FROM marketplace_demand_logs "
                     "WHERE request_id = $1 ORDER BY created_at, id", request_id, fetch="fetch")
    return [tuple(row) for row in rows]


# ----------------------------------------------------------------------
# Posting
# ----------------------------------------------------------------------
async def test_a_draft_is_private_until_it_is_submitted(client, people):
    draft = await create(client, people["researcher"])
    assert draft["status"] == "draft" and draft["is_mine"] and draft["can_edit"]

    assert (await client.get(f"{BASE}/requests/{draft['id']}", headers=people["doctor"]["headers"])).status_code == 404
    assert (await client.get(f"{BASE}/requests/{draft['id']}", headers=people["security"]["headers"])).status_code == 404
    assert await listing(client, people["researcher"]) == []
    mine = (await client.get(f"{BASE}/requests/mine", headers=people["researcher"]["headers"])).json()
    assert [item["id"] for item in mine] == [draft["id"]]


async def test_a_request_without_payment_for_researchers_opens_straight_away(client, people):
    draft = await create(client, people["researcher"])
    request = await submit(client, people["researcher"], draft["id"])

    assert request["status"] == "open" and request["opened_at"]
    assert request["trust_label"] is None  # no label applies to an unverified researcher
    assert await demand_log(draft["id"]) == [("created", None, "draft"), ("submitted", "draft", "open")]
    assert request["title"] in await listing(client, people["researcher"])


@pytest.mark.parametrize("request_fields, corporate, expected", [
    ({"target_audience": "researcher"}, False, False),
    ({"target_audience": "health_worker"}, False, False),
    ({"target_audience": "researcher"}, True, True),                                # corporate
    ({"target_audience": "researcher", "compensation_amount": 50}, False, True),    # payment
    ({"target_audience": "researcher", "compensation_details": "Travel paid"}, False, True),
    ({"target_audience": "researcher", "compensation_details": "   "}, False, False),
    ({"target_audience": "patient"}, False, True),                                   # patients and caregivers
    ({"target_audience": "everyone"}, False, True),                                  # everyone includes patients
])
def test_which_requests_need_the_security_check(request_fields, corporate, expected):
    assert request_service.needs_security_check(request_fields, corporate) is expected


async def test_requests_for_patients_wait_for_the_security_check(client, people, sent_emails):
    draft = await create(client, people["researcher"], audience="patient", title="Patients to share their experience")
    request = await submit(client, people["researcher"], draft["id"])
    assert request["status"] == "pending_security_check" and request["opened_at"] is None

    queue = (await client.get(f"{BASE}/requests/review", headers=people["security"]["headers"])).json()
    assert [item["id"] for item in queue] == [draft["id"]]
    notes = await sql("SELECT COUNT(*) FROM notifications WHERE type = 'request_update' AND user_id = $1",
                      people["security"]["id"], fetch="fetchval")
    assert notes == 1
    assert await listing(client, people["patient"]) == []
    assert (await client.get(f"{BASE}/requests/{draft['id']}", headers=people["patient"]["headers"])).status_code == 404

    assert (await review(client, people["security"], draft["id"], "approve", note="")).status_code == 422
    res = await review(client, people["security"], draft["id"], "approve", note="Clear purpose, no payment involved.")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "open"
    assert res.json()["security_note"] == "Clear purpose, no payment involved."

    for who in ("patient", "caregiver"):
        assert "Patients to share their experience" in await listing(client, people[who])
    seen_by_patient = (await client.get(f"{BASE}/requests/{draft['id']}", headers=people["patient"]["headers"])).json()
    assert seen_by_patient["security_note"] is None
    seen_by_author = (await client.get(f"{BASE}/requests/{draft['id']}", headers=people["researcher"]["headers"])).json()
    assert seen_by_author["security_note"] == "Clear purpose, no payment involved."

    audit = await sql("SELECT user_id, metadata FROM audit_logs WHERE action = 'request.approved'", fetch="fetchrow")
    assert str(audit["user_id"]) == people["security"]["id"]
    assert any(email["subject"] == "Your Request is on the marketplace" for email in sent_emails)
    assert await demand_log(draft["id"]) == [
        ("created", None, "draft"), ("submitted", "draft", "pending_security_check"),
        ("security_approved", "pending_security_check", "open"),
    ]


async def test_security_can_ask_for_changes_or_reject(client, people, sent_emails):
    author = people["researcher"]
    draft = await create(client, author, compensation_amount="20.00", compensation_currency="usd")
    request = await submit(client, author, draft["id"])
    assert request["status"] == "pending_security_check"
    assert request["compensation_currency"] == "USD"

    res = await review(client, people["security"], draft["id"], "changes_requested", note="Pay is too low for 3 hours.")
    assert res.json()["status"] == "changes_requested"
    assert any("Pay is too low" in email["text"] for email in sent_emails)

    changed = await client.put(f"{BASE}/requests/{draft['id']}", headers=author["headers"],
                               json=request_body(compensation_amount="60.00", compensation_currency="USD"))
    assert changed.status_code == 200, changed.text
    assert changed.json()["compensation_amount"] == "60.00"
    assert (await submit(client, author, draft["id"]))["status"] == "pending_security_check"

    res = await review(client, people["security"], draft["id"], "reject", note="Not a fit for VOCHE.")
    assert res.json()["status"] == "rejected" and res.json()["closed_at"]
    again = await client.put(f"{BASE}/requests/{draft['id']}", json=request_body(), headers=author["headers"])
    assert again.status_code == 409
    assert (await review(client, people["security"], draft["id"], "approve")).status_code == 409


async def test_only_the_voche_team_reviews(client, people):
    draft = await create(client, people["researcher"], audience="patient")
    await submit(client, people["researcher"], draft["id"])

    for who in ("patient", "researcher", "doctor"):
        assert (await review(client, people[who], draft["id"], "approve")).status_code == 403
    assert (await client.get(f"{BASE}/requests/review", headers=people["patient"]["headers"])).status_code == 403
    assert (await review(client, people["admin"], draft["id"], "approve")).status_code == 200  # admin can do it too


async def test_industry_posts_only_once_verified_and_its_requests_are_sponsored(client, people):
    rep, org_admin = people["rep"], people["org_admin"]
    res = await client.post(f"{BASE}/requests", json=request_body(), headers=rep["headers"])
    assert res.status_code in (403, 422)

    company = await organisation("Health Pharma", "corporate", admin=org_admin)
    account = (await send_company(client, rep, company)).json()
    await decide(client, people["security"], account["verification_id"], "approved")
    res = await client.post(f"{BASE}/requests", json=request_body(), headers=rep["headers"])
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "COMPANY_NOT_VERIFIED"

    org_request = (await send_organisation(client, org_admin, company, conflicts_of_interest="Makes HIV medicines")).json()
    await decide(client, people["security"], org_request["verification_id"], "approved")
    draft = await create(client, rep)
    assert draft["organisation"]["org_id"] == company  # their verified company, filled in for them

    request = await submit(client, rep, draft["id"])
    assert request["status"] == "pending_security_check"  # corporate, even without payment
    assert request["is_sponsored"] is True and request["trust_label"] == "sponsored"
    assert request["organisation"]["conflicts_of_interest"] == "Makes HIV medicines"

    other = await organisation("Other Pharma", "corporate")
    res = await client.post(f"{BASE}/requests", json=request_body(organisation_id=other), headers=rep["headers"])
    assert res.status_code == 403


async def test_posting_for_an_organisation_needs_a_membership(client, people):
    charity = await organisation("Patients First", "patient_group", member=people["org_admin"])
    res = await client.post(f"{BASE}/requests", json=request_body(organisation_id=charity), headers=people["patient"]["headers"])
    assert res.status_code == 403

    draft = await create(client, people["org_admin"], organisation_id=charity)
    assert (await submit(client, people["org_admin"], draft["id"]))["trust_label"] is None

    await sql("UPDATE organizations SET verification_status = 'verified' WHERE org_id = $1", charity)
    second = await create(client, people["org_admin"], organisation_id=charity, title="A second Request for Patients First")
    request = await submit(client, people["org_admin"], second["id"])
    assert request["trust_label"] == "verified_organisation" and request["is_sponsored"] is False


async def test_trust_labels_come_from_the_author(client, people):
    await sql("UPDATE users SET is_verified = TRUE WHERE id = $1", people["doctor"]["id"])
    doctor = await submit(client, people["doctor"], (await create(client, people["doctor"], audience="health_worker"))["id"])
    patient = await submit(client, people["patient"], (await create(client, people["patient"], audience="health_worker"))["id"])
    assert doctor["trust_label"] == "verified_health_worker"
    assert patient["trust_label"] == "lived_experience"


@pytest.mark.parametrize("change, message", [
    ({"compensation_amount": "10.00"}, "currency"),
    ({"deadline_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}, "deadline"),
    ({"title": "Hi"}, None),
    ({"title": "     "}, None),
    ({"place_codes": ["Kenya!"]}, "place code"),
    ({"request_type": "selling"}, None),
    ({"audience": "patients"}, None),
    ({"participants_needed": 0}, None),
    ({"language": "de"}, None),
])
async def test_what_a_request_needs(client, people, change, message):
    res = await client.post(f"{BASE}/requests", json=request_body(**change), headers=people["researcher"]["headers"])
    assert res.status_code == 422, res.text
    if message:
        assert message in res.text


async def test_members_must_choose_their_type_before_posting(client, people):
    await sql("UPDATE users SET user_type = NULL WHERE id = $1", people["patient"]["id"])
    res = await client.post(f"{BASE}/requests", json=request_body(), headers=people["patient"]["headers"])
    assert res.status_code == 403


# ----------------------------------------------------------------------
# Finding Requests
# ----------------------------------------------------------------------
async def test_members_see_the_requests_for_their_audience(client, people):
    await open_request(client, people, audience="patient", title="For patients and caregivers")
    await open_request(client, people, audience="health_worker", title="For health workers")
    await open_request(client, people, audience="researcher", title="For researchers")
    await open_request(client, people, audience="everyone", title="For everyone on VOCHE")

    assert sorted(await listing(client, people["patient"])) == ["For everyone on VOCHE", "For patients and caregivers"]
    assert sorted(await listing(client, people["caregiver"])) == ["For everyone on VOCHE", "For patients and caregivers"]
    assert sorted(await listing(client, people["doctor"])) == ["For everyone on VOCHE", "For health workers"]
    assert sorted(await listing(client, people["researcher"])) == ["For everyone on VOCHE", "For researchers"]
    assert await listing(client, people["policymaker"]) == ["For everyone on VOCHE"]
    assert len(await listing(client, people["security"])) == 4

    assert (await client.get(f"{BASE}/requests")).status_code in (401, 403)


async def test_filters_and_search(client, people):
    await open_request(client, people, title="Kenyan protocol review", place_codes=["KE"], language="en")
    await open_request(client, people, title="Atelier en Afrique de l'Ouest", place_codes=["WEST_AFRICA"],
                       language="fr", request_type="course")
    await open_request(client, people, title="Anywhere review 100% online", place_codes=[])

    researcher = people["researcher"]
    assert sorted(await listing(client, researcher, place="ke")) == ["Anywhere review 100% online", "Kenyan protocol review"]
    assert await listing(client, researcher, language="fr") == ["Atelier en Afrique de l'Ouest"]
    assert await listing(client, researcher, type="course") == ["Atelier en Afrique de l'Ouest"]
    assert await listing(client, researcher, q="kenyan") == ["Kenyan protocol review"]
    assert await listing(client, researcher, q="100%") == ["Anywhere review 100% online"]
    assert await listing(client, researcher, q="_") == []
    assert (await client.get(f"{BASE}/requests", params={"type": "selling"}, headers=researcher["headers"])).status_code == 422


async def test_the_page_says_whether_the_member_can_answer(client, people):
    request = await open_request(client, people, audience="everyone")

    async def seen_by(who):
        res = await client.get(f"{BASE}/requests/{request['id']}", headers=people[who]["headers"])
        assert res.status_code == 200, res.text
        return res.json()["can_respond"], res.json()["respond_blocked_reason"]

    assert await seen_by("patient") == (True, None)
    assert await seen_by("researcher") == (False, "This is your Request.")
    assert await seen_by("rep") == (False, "Your company account needs to be verified first.")

    await sql("UPDATE requests SET deadline_at = NOW() - INTERVAL '1 minute' WHERE id = $1", request["id"])
    assert await seen_by("patient") == (False, "The deadline has passed.")

    other = await open_request(client, people, audience="health_worker", title="Only for health workers")
    assert (await client.get(f"{BASE}/requests/{other['id']}", headers=people["patient"]["headers"])).status_code == 404


# ----------------------------------------------------------------------
# Ending a Request
# ----------------------------------------------------------------------
async def test_the_author_can_cancel_at_any_stage(client, people):
    author = people["researcher"]
    for stage in ("draft", "pending_security_check", "open"):
        request = await create(client, author, audience="patient" if stage == "pending_security_check" else "researcher")
        if stage != "draft":
            request = await submit(client, author, request["id"])
        assert request["status"] == stage
        res = await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=author["headers"])
        assert res.status_code == 200 and res.json()["status"] == "cancelled"
        assert (await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=author["headers"])).status_code == 409

    request = await open_request(client, people, title="Someone else's Request")
    assert (await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=people["doctor"]["headers"])).status_code == 404


async def test_the_author_closes_a_request_on_the_marketplace(client, people):
    author = people["researcher"]
    draft = await create(client, author)
    assert (await client.post(f"{BASE}/requests/{draft['id']}/close", headers=author["headers"])).status_code == 409

    request = await open_request(client, people, title="To be closed")
    res = await client.post(f"{BASE}/requests/{request['id']}/close", headers=author["headers"])
    assert res.status_code == 200 and res.json()["status"] == "closed" and res.json()["closed_at"]
    assert await listing(client, author) == []
    assert (await demand_log(request["id"]))[-1] == ("closed_by_author", "open", "closed")


async def test_requests_close_at_their_deadline(client, people, sent_emails):
    soon = await open_request(client, people, title="Closes soon",
                              deadline_at=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    later = await open_request(client, people, title="Closes later",
                               deadline_at=(datetime.now(timezone.utc) + timedelta(days=9)).isoformat())
    await sql("UPDATE requests SET deadline_at = NOW() - INTERVAL '1 minute' WHERE id = $1", soon["id"])
    assert await listing(client, people["researcher"]) == ["Closes later"]  # hidden straight away

    async with PostgresDB.get_pool().acquire() as conn:
        assert await request_service.close_expired_requests(conn) == 1
        assert await request_service.close_expired_requests(conn) == 0

    assert await sql("SELECT status FROM requests WHERE id = $1", soon["id"], fetch="fetchval") == "closed"
    assert await sql("SELECT status FROM requests WHERE id = $1", later["id"], fetch="fetchval") == "open"
    assert any(email["subject"] == "Your Request has closed" for email in sent_emails)
    assert (await demand_log(soon["id"]))[-1] == ("deadline_passed", "open", "closed")


async def test_only_drafts_can_be_deleted(client, people):
    author = people["researcher"]
    draft = await create(client, author)
    assert (await client.delete(f"{BASE}/requests/{draft['id']}", headers=people["doctor"]["headers"])).status_code == 404
    assert (await client.delete(f"{BASE}/requests/{draft['id']}", headers=author["headers"])).status_code == 204
    assert await sql("SELECT COUNT(*) FROM requests", fetch="fetchval") == 0

    request = await open_request(client, people)
    assert (await client.delete(f"{BASE}/requests/{request['id']}", headers=author["headers"])).status_code == 409


# ----------------------------------------------------------------------
# Demand log and reports
# ----------------------------------------------------------------------
async def test_the_demand_log_holds_no_personal_data(client, people):
    await open_request(client, people, compensation_amount="40.00", compensation_currency="KES", topic_ids=[])
    columns = await sql("SELECT column_name FROM information_schema.columns WHERE table_name = 'marketplace_demand_logs'",
                        fetch="fetch")
    names = {row["column_name"] for row in columns}
    assert not names & {"user_id", "posted_by_user_id", "responder_user_id", "title", "description", "organisation_id"}

    row = await sql("SELECT * FROM marketplace_demand_logs WHERE to_status = 'open'", fetch="fetchrow")
    assert (row["request_type"], row["audience"], row["language"], row["place_codes"], row["has_compensation"]) == (
        "participants", "researcher", "en", ["KE"], True)


async def test_requests_on_the_marketplace_can_be_reported(client, people):
    request = await open_request(client, people)
    draft = await create(client, people["researcher"], title="A draft nobody sees")

    async def report(target_id):
        return await client.post(f"{BASE}/moderation/reports", headers=people["doctor"]["headers"],
                                 json={"target_type": "request", "target_id": target_id, "reason": "spam"})

    res = await report(request["id"])
    assert res.status_code == 201, res.text
    assert (await report(draft["id"])).status_code == 404
