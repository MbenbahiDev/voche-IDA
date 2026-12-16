"""Verifications reviewed by Security: health workers, organisations and company reps (migration 013)."""
import pytest

from app.db.postgres import PostgresDB

BASE = "/api/v1"
PASSWORD = "StrongPassword123!"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def sql(query, *args, fetch="execute"):
    async with PostgresDB.get_pool().acquire() as conn:
        return await getattr(conn, fetch)(query, *args)


async def person(client, name, user_type="patient", role="user"):
    email = f"{name}@example.com"
    await client.post(f"{BASE}/auth/register", json={
        "email": email, "password": PASSWORD, "first_name": name.title(), "last_name": "Test", "user_type": user_type,
    })
    user_id = await sql("UPDATE users SET platform_role = $2 WHERE email = $1 RETURNING id", email, role, fetch="fetchval")
    res = await client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    return {"id": str(user_id), "headers": {"Authorization": f"Bearer {res.json()['access_token']}"}}


async def organisation(name="Health Pharma", org_type="corporate", admin=None, member=None):
    org_id = await sql(
        "INSERT INTO organizations (org_name, org_type, country, contact_email) VALUES ($1, $2, 'Kenya', 'hi@example.com') RETURNING org_id",
        name, org_type, fetch="fetchval",
    )
    for user, role in ((admin, "admin"), (member, "member")):
        if user:
            await sql("INSERT INTO organization_members (org_id, user_id, role, status) VALUES ($1, $2, $3, 'approved')",
                      org_id, user["id"], role)
    return str(org_id)


def document():
    return {"file": ("proof.png", PNG, "image/png")}


async def send_organisation(client, user, org_id, **extra):
    data = {"registration_number": "REG-123", "issuing_authority": "Kenya Business Registry", **extra}
    return await client.post(f"{BASE}/verifications/organisations/{org_id}", data=data, files=document(), headers=user["headers"])


async def send_company(client, user, org_id, **extra):
    data = {"organisation_id": org_id, "role_title": "Medical affairs lead", "registration_number": "EMP-9",
            "issuing_authority": "Health Pharma HR", **extra}
    return await client.post(f"{BASE}/verifications/company", data=data, files=document(), headers=user["headers"])


async def decide(client, reviewer, verification_id, decision, **extra):
    return await client.patch(f"{BASE}/verifications/{verification_id}",
                              json={"decision": decision, **extra}, headers=reviewer["headers"])


async def queue(client, reviewer, **params):
    res = await client.get(f"{BASE}/verifications", params=params, headers=reviewer["headers"])
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture
async def people(client, setup_test_db):
    return {
        "security": await person(client, "security", "other", "security"),
        "admin": await person(client, "boss", "other", "admin"),
        "patient": await person(client, "patient"),
        "rep": await person(client, "rep", "industry"),
        "org_admin": await person(client, "orgadmin", "civil_society"),
    }


# ----------------------------------------------------------------------
# Organisations
# ----------------------------------------------------------------------
async def test_an_organisation_is_verified_by_security(client, people):
    org_id = await organisation(admin=people["org_admin"])
    res = await send_organisation(client, people["org_admin"], org_id, conflicts_of_interest="Funded by Health Pharma Ltd")
    assert res.status_code == 201, res.text
    request = res.json()
    assert (request["target_type"], request["status"], request["has_document"]) == ("organisation", "pending", True)
    assert await sql("SELECT verification_status FROM organizations WHERE org_id = $1", org_id, fetch="fetchval") == "pending"
    assert (await send_organisation(client, people["org_admin"], org_id)).status_code == 409

    # Security was told, and sees it in the queue
    titles = [r["title"] for r in await sql("SELECT title FROM notifications WHERE user_id = $1", people["security"]["id"], fetch="fetch")]
    assert "New organisation to verify" in titles
    assert [i["organisation_name"] for i in await queue(client, people["security"], target_type="organisation")] == ["Health Pharma"]

    res = await decide(client, people["security"], request["verification_id"], "approved", is_ida_member=True)
    assert res.status_code == 200, res.text
    org = (await client.get(f"{BASE}/organizations/{org_id}")).json()
    assert (org["verification_status"], org["trust_label"], org["is_ida_member"]) == ("verified", "verified_organisation", True)
    assert org["conflicts_of_interest"] == "Funded by Health Pharma Ltd"

    mine = (await client.get(f"{BASE}/verifications/mine", headers=people["org_admin"]["headers"])).json()
    assert mine["organisations"][0]["trust_label"] == "verified_organisation"
    assert mine["organisations"][0]["latest_request"]["status"] == "approved"
    logged = await sql("SELECT action FROM audit_logs WHERE target_id = $1", request["verification_id"], fetch="fetchval")
    assert logged == "verification.approved"


async def test_only_the_organisations_admins_can_send_it(client, people):
    org_id = await organisation(admin=people["org_admin"], member=people["patient"])
    assert (await send_organisation(client, people["patient"], org_id)).status_code == 403
    assert (await send_organisation(client, people["rep"], org_id)).status_code == 403


async def test_a_rejected_organisation_can_try_again(client, people):
    org_id = await organisation(admin=people["org_admin"])
    request = (await send_organisation(client, people["org_admin"], org_id)).json()
    assert (await decide(client, people["security"], request["verification_id"], "rejected")).status_code == 422
    res = await decide(client, people["security"], request["verification_id"], "rejected", notes="The registration number does not match")
    assert res.status_code == 200
    assert await sql("SELECT verification_status FROM organizations WHERE org_id = $1", org_id, fetch="fetchval") == "rejected"
    assert (await send_organisation(client, people["org_admin"], org_id)).status_code == 201


# ----------------------------------------------------------------------
# Company reps
# ----------------------------------------------------------------------
async def test_a_company_rep_is_verified_then_revoked(client, people):
    org_id = await organisation()
    assert (await send_company(client, people["patient"], org_id)).status_code == 403
    res = await send_company(client, people["rep"], org_id)
    assert res.status_code == 201, res.text
    request = res.json()
    assert (await send_company(client, people["rep"], org_id)).status_code == 409

    res = await decide(client, people["admin"], request["verification_id"], "approved")
    assert res.status_code == 200, res.text
    assert await sql("SELECT is_verified FROM users WHERE id = $1", people["rep"]["id"], fetch="fetchval") is True
    member = await sql("SELECT status FROM organization_members WHERE org_id = $1 AND user_id = $2",
                       org_id, people["rep"]["id"], fetch="fetchval")
    assert member == "approved"

    assert (await decide(client, people["security"], request["verification_id"], "revoked")).status_code == 422
    res = await decide(client, people["security"], request["verification_id"], "revoked", notes="No longer works there")
    assert res.status_code == 200
    assert await sql("SELECT is_verified FROM users WHERE id = $1", people["rep"]["id"], fetch="fetchval") is False
    notes = [r["title"] for r in await sql("SELECT title FROM notifications WHERE user_id = $1", people["rep"]["id"], fetch="fetch")]
    assert "Your company account is no longer verified" in notes


async def test_only_pending_can_be_decided_and_only_approved_revoked(client, people):
    request = (await send_company(client, people["rep"], await organisation())).json()
    assert (await decide(client, people["security"], request["verification_id"], "revoked", notes="x")).status_code == 409
    await decide(client, people["security"], request["verification_id"], "approved")
    assert (await decide(client, people["security"], request["verification_id"], "approved")).status_code == 409
    res = await decide(client, people["security"], request["verification_id"], "rejected", notes="x")
    assert res.status_code == 409


async def test_ida_membership_is_only_set_on_an_organisation(client, people):
    request = (await send_company(client, people["rep"], await organisation())).json()
    res = await decide(client, people["security"], request["verification_id"], "approved", is_ida_member=True)
    assert res.status_code == 400


# ----------------------------------------------------------------------
# Health workers: same queue
# ----------------------------------------------------------------------
async def test_a_licence_is_in_the_same_queue_and_security_can_approve_it(client, people):
    doctor = await person(client, "doctor", "healthcare_professional")
    res = await client.post(f"{BASE}/doctors/verification/upload", data={
        "license_number": "MD-1", "institution": "General Hospital", "country": "Kenya", "specialization": "Oncology",
    }, files=document(), headers=doctor["headers"])
    assert res.status_code == 201, res.text
    item = (await queue(client, people["security"], target_type="health_worker"))[0]
    assert (item["display_name"], item["specialization"]) == ("Doctor Test", "Oncology")

    assert (await decide(client, people["security"], item["verification_id"], "approved")).status_code == 200
    me = (await client.get(f"{BASE}/users/me", headers=doctor["headers"])).json()
    assert (me["is_verified"], me["trust_label"]) == (True, "verified_health_worker")

    # The old doctor routes are open to Security too
    assert (await client.get(f"{BASE}/doctors/verifications/pending", headers=people["security"]["headers"])).status_code == 200


async def test_members_cannot_see_the_queue_or_decide(client, people):
    request = (await send_company(client, people["rep"], await organisation())).json()
    assert (await client.get(f"{BASE}/verifications", headers=people["patient"]["headers"])).status_code == 403
    assert (await decide(client, people["rep"], request["verification_id"], "approved")).status_code == 403


# ----------------------------------------------------------------------
# Documents
# ----------------------------------------------------------------------
async def test_who_can_open_a_document(client, people):
    other_admin = await person(client, "otheradmin", "civil_society")
    org_id = await organisation(admin=people["org_admin"])
    await sql("INSERT INTO organization_members (org_id, user_id, role, status) VALUES ($1, $2, 'admin', 'approved')",
              org_id, other_admin["id"])
    request = (await send_organisation(client, people["org_admin"], org_id)).json()
    url = f"{BASE}/verifications/{request['verification_id']}/document"

    for who in (people["org_admin"], other_admin, people["security"], people["admin"]):
        res = await client.get(url, headers=who["headers"])
        assert res.status_code == 200
        opened = await client.get(res.json()["url"])
        assert opened.status_code == 200 and opened.content == PNG
        assert opened.headers["cache-control"] == "private, no-store"
    for who in (people["patient"], people["rep"]):
        assert (await client.get(url, headers=who["headers"])).status_code == 403
