"""The 9 user types, the audience worked out from them, and VOCHE Team roles (migration 013)."""
import json
from pathlib import Path

import pytest

from app.core.roles import AUDIENCE_FOR_USER_TYPE, USER_TYPES
from app.db.postgres import PostgresDB
from app.scripts.make_admin import make_admin

BASE = "/api/v1"
PASSWORD = "StrongPassword123!"
MIGRATION_013 = Path(__file__).resolve().parent.parent / "db" / "migrations" / "013_trust_and_organisations.sql"


async def sql(query, *args, fetch="execute"):
    async with PostgresDB.get_pool().acquire() as conn:
        return await getattr(conn, fetch)(query, *args)


async def sign_up(client, email, user_type="patient"):
    return await client.post(f"{BASE}/auth/register", json={
        "email": email, "password": PASSWORD, "first_name": "Test", "last_name": "User", "user_type": user_type,
    })


async def headers_for(client, email):
    res = await client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def me(client, headers):
    res = await client.get(f"{BASE}/users/me", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


# ----------------------------------------------------------------------
# Signing up
# ----------------------------------------------------------------------
@pytest.mark.parametrize("user_type", USER_TYPES)
async def test_each_type_can_sign_up_and_gets_its_audience(client, setup_test_db, user_type):
    email = f"{user_type}@example.com"
    assert (await sign_up(client, email, user_type)).status_code == 201
    profile = await me(client, await headers_for(client, email))
    assert profile["user_type"] == user_type
    assert profile["audience"] == AUDIENCE_FOR_USER_TYPE[user_type]
    assert profile["platform_role"] == "user"
    assert profile["user_type_needs_review"] is False


@pytest.mark.parametrize("user_type", ["hcp", "org_member", "admin", "security", ""])
async def test_old_types_and_roles_cannot_be_chosen(client, setup_test_db, user_type):
    assert (await sign_up(client, "x@example.com", user_type)).status_code == 422


def test_every_type_has_an_audience_and_the_database_agrees():
    assert set(AUDIENCE_FOR_USER_TYPE) == set(USER_TYPES)
    for user_type, audience in AUDIENCE_FOR_USER_TYPE.items():
        assert f"WHEN '{user_type}' THEN '{audience}'" in MIGRATION_013.read_text(encoding="utf-8")


# ----------------------------------------------------------------------
# The VOCHE Team
# ----------------------------------------------------------------------
async def test_admin_access_comes_from_the_platform_role_not_the_type(client, setup_test_db):
    await sign_up(client, "team@example.com", "researcher")
    headers = await headers_for(client, "team@example.com")
    assert (await client.get(f"{BASE}/moderation/queue", headers=headers)).status_code == 403

    async with PostgresDB.get_pool().acquire() as conn:
        assert await make_admin(conn, "team@example.com")
    assert (await client.get(f"{BASE}/moderation/queue", headers=headers)).status_code == 200
    profile = await me(client, headers)
    assert (profile["user_type"], profile["platform_role"]) == ("researcher", "admin")


async def test_security_uses_the_portal_but_is_not_admin(client, setup_test_db):
    await sign_up(client, "security@example.com", "other")
    await sql("UPDATE users SET platform_role = 'security' WHERE email = $1", "security@example.com")
    headers = await headers_for(client, "security@example.com")
    assert (await client.get(f"{BASE}/moderation/queue", headers=headers)).status_code == 200
    assert (await client.get(f"{BASE}/system/audit-logs/export", headers=headers)).status_code == 403


async def test_an_unknown_platform_role_is_refused_by_the_database(setup_test_db):
    await sql("INSERT INTO users (email, display_name, user_type) VALUES ('a@example.com', 'A', 'patient')")
    with pytest.raises(Exception, match="check_platform_role"):
        await sql("UPDATE users SET platform_role = 'superuser' WHERE email = 'a@example.com'")


# ----------------------------------------------------------------------
# Organisation members: no special type any more
# ----------------------------------------------------------------------
async def test_approved_organisation_members_manage_surveys_whatever_their_type(client, setup_test_db):
    await sign_up(client, "member@example.com", "civil_society")
    headers = await headers_for(client, "member@example.com")
    assert (await client.get(f"{BASE}/surveys/manage", headers=headers)).status_code == 403

    org_id = await sql(
        "INSERT INTO organizations (org_name, org_type, country, contact_email) "
        "VALUES ('Patients First', 'patient_group', 'Kenya', 'hi@example.com') RETURNING org_id",
        fetch="fetchval",
    )
    await sql(
        "INSERT INTO organization_members (org_id, user_id, role, status) "
        "SELECT $1, id, 'member', 'approved' FROM users WHERE email = 'member@example.com'", org_id,
    )
    assert (await client.get(f"{BASE}/surveys/manage", headers=headers)).status_code == 200
    assert (await me(client, headers))["is_org_member"] is True


async def test_former_organisation_members_choose_their_type_once(client, setup_test_db):
    await sign_up(client, "former@example.com", "other")
    await sql("UPDATE users SET user_type_needs_review = TRUE WHERE email = 'former@example.com'")
    headers = await headers_for(client, "former@example.com")
    assert (await me(client, headers))["user_type_needs_review"] is True

    done = f"{BASE}/users/onboarding/complete"
    res = await client.post(done, json={"user_type": "policymaker"}, headers=headers)
    assert res.status_code == 200, res.text
    profile = await me(client, headers)
    assert (profile["user_type"], profile["audience"], profile["user_type_needs_review"]) == ("policymaker", "everyone", False)

    # After that, the type is set
    res = await client.post(done, json={"user_type": "industry"}, headers=headers)
    assert res.status_code == 400


# ----------------------------------------------------------------------
# Accounts from before migration 013
# ----------------------------------------------------------------------
async def test_migration_013_converts_old_accounts_and_surveys(setup_test_db):
    async with PostgresDB.get_pool().acquire() as conn:
        await conn.execute("ALTER TABLE users DROP CONSTRAINT check_user_type")
        for email, old_type in [("doc@example.com", "hcp"), ("org@example.com", "org_member"),
                                ("boss@example.com", "admin"), ("pat@example.com", "patient")]:
            await conn.execute(
                "INSERT INTO users (email, display_name, user_type) VALUES ($1, $1, $2)", email, old_type
            )
        survey_id = await conn.fetchval(
            "INSERT INTO surveys (title, description, status, target_audience) VALUES ('Old', 'Old survey', 'active', $1::jsonb) RETURNING survey_id",
            json.dumps(["hcp", "org_member", "patient"]),
        )

        # Run it twice: a database from before run-once tracking gets it one more time
        for _ in range(2):
            await conn.execute(MIGRATION_013.read_text(encoding="utf-8"))

        rows = {r["email"]: dict(r) for r in await conn.fetch(
            "SELECT email, user_type, platform_role, audience, user_type_needs_review FROM users"
        )}
        target = json.loads(await conn.fetchval("SELECT target_audience FROM surveys WHERE survey_id = $1", survey_id))

    assert rows["doc@example.com"] == {"email": "doc@example.com", "user_type": "healthcare_professional",
                                       "platform_role": "user", "audience": "health_worker", "user_type_needs_review": False}
    assert rows["org@example.com"]["user_type"] == "other" and rows["org@example.com"]["user_type_needs_review"] is True
    assert (rows["boss@example.com"]["user_type"], rows["boss@example.com"]["platform_role"]) == ("other", "admin")
    assert rows["pat@example.com"]["audience"] == "patient"
    assert sorted(target) == ["healthcare_professional", "other", "patient"]
