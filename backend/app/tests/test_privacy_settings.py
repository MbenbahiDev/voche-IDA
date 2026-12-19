"""Privacy settings that change what other people see (migration 016).
Who can message me is tested in test_connections.py."""
import pytest

from app.tests.test_requests import people  # noqa: F401  (a fixture)
from app.tests.test_verifications import BASE, organisation, sql


async def working_group(org_id, *members):
    group_id = await sql(
        "INSERT INTO working_groups (name, organization_id, type, privacy_level) "
        "VALUES ('Data group', $1, 'research', 'public') RETURNING group_id", org_id, fetch="fetchval",
    )
    for user in members:
        await sql("INSERT INTO working_group_members (group_id, user_id, role, status) "
                  "VALUES ($1, $2, 'member', 'approved')", group_id, user["id"])
    return str(group_id)


async def listed(client, path):
    """The members anyone can see, signed in or not."""
    res = await client.get(f"{BASE}/organizations/{path}")
    assert res.status_code == 200, res.text
    return {member["user_id"] for member in res.json()["members"]}


async def show_my_organisations(client, user, show):
    return await client.patch(f"{BASE}/users/me", json={"show_organization": show}, headers=user["headers"])


async def test_members_can_leave_the_public_member_lists(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    org = await organisation("TB Network", "ngo", admin=doctor, member=researcher)
    group = f"working-groups/{await working_group(org, doctor, researcher)}"
    both = {doctor["id"], researcher["id"]}

    # Everyone is listed until they say otherwise
    me = await client.get(f"{BASE}/users/me", headers=researcher["headers"])
    assert me.json()["show_organization"] is True
    assert await listed(client, org) == both and await listed(client, group) == both

    res = await show_my_organisations(client, researcher, False)
    assert res.status_code == 200 and res.json()["show_organization"] is False
    assert await listed(client, org) == {doctor["id"]} and await listed(client, group) == {doctor["id"]}

    # Saved with the account, and other profile changes leave it alone
    await client.patch(f"{BASE}/users/me", json={"bio": "TB research"}, headers=researcher["headers"])
    me = await client.get(f"{BASE}/auth/me", headers=researcher["headers"])
    assert me.json()["show_organization"] is False

    assert (await show_my_organisations(client, researcher, True)).json()["show_organization"] is True
    assert await listed(client, org) == both and await listed(client, group) == both


async def test_organisation_admins_still_see_hidden_members(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    org = await organisation("TB Network", "ngo", admin=doctor, member=researcher)
    group = await working_group(org, researcher)
    await show_my_organisations(client, researcher, False)

    for path in (org, f"working-groups/{group}"):
        res = await client.get(f"{BASE}/organizations/{path}/requests", params={"status": "approved"}, headers=doctor["headers"])
        assert res.status_code == 200, res.text
        assert researcher["id"] in {member["user_id"] for member in res.json()["data"]}

    # It is still their organisation: only the public lists change
    me = await client.get(f"{BASE}/users/me", headers=researcher["headers"])
    assert me.json()["is_org_member"] is True


async def test_an_account_without_a_profile_row_can_leave_the_lists(client, people):
    doctor = people["doctor"]
    org = await organisation("TB Network", "ngo", admin=doctor)
    await sql("DELETE FROM user_profiles WHERE user_id = $1", doctor["id"])
    assert await listed(client, org) == {doctor["id"]}
    me = await client.get(f"{BASE}/users/me", headers=doctor["headers"])
    assert me.json()["show_organization"] is True

    assert (await show_my_organisations(client, doctor, False)).status_code == 200
    assert await listed(client, org) == set()


async def test_the_setting_is_on_or_off(client, people):
    doctor = people["doctor"]
    for value in (None, "sometimes"):
        assert (await show_my_organisations(client, doctor, value)).status_code == 422
    assert (await client.patch(f"{BASE}/users/me", json={"show_organization": False})).status_code in (401, 403)


async def test_public_member_lists_never_show_email_addresses(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    org = await organisation("TB Network", "ngo", admin=doctor, member=researcher)
    group = f"working-groups/{await working_group(org, doctor, researcher)}"

    for path in (org, group):
        for headers in ({}, researcher["headers"]):
            res = await client.get(f"{BASE}/organizations/{path}", headers=headers)
            assert res.status_code == 200 and len(res.json()["members"]) == 2
            assert "user_email" not in res.text and "researcher@example.com" not in res.text
            assert all(member["user_name"] for member in res.json()["members"])

        # The people who decide on requests still see them
        res = await client.get(f"{BASE}/organizations/{path}/requests", headers=doctor["headers"])
        assert "researcher@example.com" in {member["user_email"] for member in res.json()["data"]}


@pytest.mark.parametrize("action, told", [
    ("accept", "approved"), ("approved", "approved"), ("refuse", "refused"), ("rejected", "refused"),
])
async def test_people_are_told_when_their_request_to_join_is_decided(client, people, action, told):
    doctor, patient = people["doctor"], people["patient"]
    org = await organisation("TB Network", "ngo", admin=doctor)
    group = await working_group(org, doctor)
    await sql("INSERT INTO organization_members (org_id, user_id, role, status) VALUES ($1, $2, 'member', 'pending')",
              org, patient["id"])
    await sql("INSERT INTO working_group_members (group_id, user_id, role, status) VALUES ($1, $2, 'member', 'pending')",
              group, patient["id"])

    for path in (org, f"working-groups/{group}"):
        res = await client.post(f"{BASE}/organizations/{path}/members/{patient['id']}/decide",
                                json={"action": action}, headers=doctor["headers"])
        assert res.status_code == 200, res.text

    notices = await sql("SELECT message, link FROM notifications WHERE user_id = $1 AND type = 'org_request_update'",
                        patient["id"], fetch="fetch")
    assert {n["message"] for n in notices} == {
        f"Your request to join TB Network has been {told}.", f"Your request to join Data group has been {told}.",
    }
    # There is no organisations page to open
    assert all(n["link"] is None for n in notices)
