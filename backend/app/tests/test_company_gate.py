"""The company gate: industry accounts act only once they and their company are verified."""
import pytest
from fastapi import HTTPException

from app.db.postgres import PostgresDB
from app.services.company_gate import company_status, require_company_verified
from app.tests.test_verifications import (  # noqa: F401
    BASE, decide, organisation, people, person, send_company, send_organisation, sql,
)


async def status(user, organisation_id=None):
    async with PostgresDB.get_pool().acquire() as conn:
        row = await conn.fetchrow("SELECT id, user_type FROM users WHERE id = $1", user["id"])
        return await company_status(conn, dict(row), organisation_id)


async def gate_from_api(client, user):
    res = await client.get(f"{BASE}/verifications/mine", headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()["company_gate"]


async def test_everyone_else_passes(people):
    for who in ("patient", "org_admin", "security", "admin"):
        result = await status(people[who])
        assert (result.is_industry, result.allowed, result.missing) == (False, True, [])


async def test_industry_needs_their_account_and_their_company_verified(client, people):
    rep = people["rep"]
    assert (await status(rep)).missing == ["account", "company"]
    assert await gate_from_api(client, rep) == {
        "is_industry": True, "allowed": False, "missing": ["account", "company"], "organisation_name": None,
    }

    # Account approved, company not yet
    org_id = await organisation(admin=people["org_admin"])
    request = (await send_company(client, rep, org_id)).json()
    assert (await status(rep)).missing == ["account", "company"]
    await decide(client, people["security"], request["verification_id"], "approved")
    result = await status(rep)
    assert (result.allowed, result.missing, result.organisation_name) == (False, ["company"], "Health Pharma")

    # Company approved too: through
    org_request = (await send_organisation(client, people["org_admin"], org_id)).json()
    await decide(client, people["security"], org_request["verification_id"], "approved")
    assert (await status(rep)).allowed is True
    assert (await gate_from_api(client, rep))["allowed"] is True

    # Revoking either one closes the gate again, straight away
    await decide(client, people["security"], org_request["verification_id"], "revoked", notes="Registration expired")
    assert (await status(rep)).missing == ["company"]


async def test_industry_can_only_act_for_the_company_they_are_verified_for(client, people):
    rep = people["rep"]
    mine = await organisation("Mine Pharma", admin=people["org_admin"])
    other = await organisation("Other Pharma")
    for org_id in (mine, other):
        await sql("UPDATE organizations SET verification_status = 'verified' WHERE org_id = $1", org_id)
    request = (await send_company(client, rep, mine)).json()
    await decide(client, people["security"], request["verification_id"], "approved")

    assert (await status(rep, mine)).allowed is True
    assert (await status(rep, other)).missing == ["membership"]


async def test_acting_for_a_corporate_organisation_needs_it_verified_and_a_membership(client, people):
    """Someone who isn't an industry account, posting for a company (for example a health worker it employs)."""
    patient, org_admin = people["patient"], people["org_admin"]
    company = await organisation("Big Pharma", "corporate", admin=org_admin)
    charity = await organisation("Patients First", "patient_group")

    assert (await status(org_admin, company)).missing == ["company"]
    assert (await status(patient, company)).missing == ["company", "membership"]
    await sql("UPDATE organizations SET verification_status = 'verified' WHERE org_id = $1", company)
    assert (await status(org_admin, company)).allowed is True
    assert (await status(patient, company)).missing == ["membership"]

    # Other kinds of organisation are not behind the gate
    assert (await status(patient, charity)).allowed is True


async def test_the_refusal_says_what_is_missing(people):
    async with PostgresDB.get_pool().acquire() as conn:
        user = dict(await conn.fetchrow("SELECT id, user_type FROM users WHERE id = $1", people["rep"]["id"]))
        with pytest.raises(HTTPException) as refused:
            await require_company_verified(conn, user)
    assert refused.value.status_code == 403
    detail = refused.value.detail
    assert (detail["code"], detail["missing"]) == ("COMPANY_NOT_VERIFIED", ["account", "company"])
    assert "company account" in detail["message"]


async def test_the_gate_status_is_only_sent_to_industry_accounts(client, people):
    assert await gate_from_api(client, people["patient"]) is None
