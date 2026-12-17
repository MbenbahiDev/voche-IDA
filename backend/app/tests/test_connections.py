"""Connections, blocks, who can message me, and the company–patient firewall (migration 014, step 5a)."""
import pytest

from app.tests.test_request_answers import answered
from app.tests.test_requests import (  # noqa: F401  (people and sent_emails are fixtures)
    create, open_request, people, review, sent_emails, submit,
)
from app.tests.test_verifications import BASE, decide as verify, organisation, send_company, send_organisation, sql

FIREWALL = "Companies and patients or caregivers can only be in touch through a Request the VOCHE Team approved."


async def ask(client, user, other):
    return await client.post(f"{BASE}/connections", json={"user_id": other["id"]}, headers=user["headers"])


async def relationship(client, user, other, **params):
    res = await client.get(f"{BASE}/messaging/people/{other['id']}", params=params, headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def names(client, user, path="/connections"):
    res = await client.get(f"{BASE}{path}", headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def set_permission(client, user, permission):
    res = await client.put(f"{BASE}/messaging/settings", json={"message_permission": permission}, headers=user["headers"])
    assert res.status_code == 200, res.text


def subjects_to(sent_emails, email):
    return [mail["subject"] for mail in sent_emails if mail["to"] == email]


# ----------------------------------------------------------------------
# Connections
# ----------------------------------------------------------------------
async def test_asking_and_accepting_a_connection(client, people, sent_emails):
    doctor, researcher = people["doctor"], people["researcher"]
    res = await ask(client, doctor, researcher)
    assert res.status_code == 201, res.text
    asked = res.json()
    assert (asked["status"], asked["direction"]) == ("pending", "outgoing")
    assert asked["person"]["id"] == researcher["id"]
    assert "New connection request" in subjects_to(sent_emails, "researcher@example.com")

    waiting = await names(client, researcher, "/connections/requests")
    assert [c["person"]["id"] for c in waiting["incoming"]] == [doctor["id"]] and waiting["outgoing"] == []
    assert (await ask(client, doctor, researcher)).status_code == 409  # already asked

    res = await client.post(f"{BASE}/connections/{asked['id']}/accept", headers=researcher["headers"])
    assert res.status_code == 200 and res.json()["status"] == "accepted"
    assert "Connection accepted" in subjects_to(sent_emails, "doctor@example.com")
    assert [c["person"]["id"] for c in await names(client, doctor)] == [researcher["id"]]
    assert [c["person"]["id"] for c in await names(client, researcher)] == [doctor["id"]]
    assert (await relationship(client, doctor, researcher))["connection"] == "accepted"


async def test_asking_someone_who_asked_you_accepts_it(client, people):
    await ask(client, people["doctor"], people["researcher"])
    res = await ask(client, people["researcher"], people["doctor"])
    assert res.status_code == 201 and res.json()["status"] == "accepted"


async def test_only_the_person_asked_answers(client, people):
    asked = (await ask(client, people["doctor"], people["researcher"])).json()
    for user in ("doctor", "patient"):
        res = await client.post(f"{BASE}/connections/{asked['id']}/accept", headers=people[user]["headers"])
        assert res.status_code == 404


async def test_someone_who_declined_you_cant_be_asked_again_but_can_ask_you(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    asked = (await ask(client, doctor, researcher)).json()
    res = await client.post(f"{BASE}/connections/{asked['id']}/decline", headers=researcher["headers"])
    assert res.status_code == 200 and res.json()["status"] == "declined"

    again = await ask(client, doctor, researcher)
    assert again.status_code == 409 and "can't ask again" in again.json()["detail"]
    assert (await relationship(client, doctor, researcher))["can_connect"] is False

    res = await ask(client, researcher, doctor)
    assert res.status_code == 201 and (res.json()["status"], res.json()["direction"]) == ("pending", "outgoing")


async def test_taking_back_a_request_and_ending_a_connection(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    asked = (await ask(client, doctor, researcher)).json()
    # The person asked declines instead of removing
    assert (await client.delete(f"{BASE}/connections/{asked['id']}", headers=researcher["headers"])).status_code == 409
    assert (await client.delete(f"{BASE}/connections/{asked['id']}", headers=doctor["headers"])).status_code == 204
    assert (await names(client, researcher, "/connections/requests"))["incoming"] == []

    asked = (await ask(client, doctor, researcher)).json()
    await client.post(f"{BASE}/connections/{asked['id']}/accept", headers=researcher["headers"])
    assert (await client.delete(f"{BASE}/connections/{asked['id']}", headers=people["patient"]["headers"])).status_code == 404
    assert (await client.delete(f"{BASE}/connections/{asked['id']}", headers=researcher["headers"])).status_code == 204
    assert await names(client, doctor) == []


async def test_you_cant_connect_with_yourself(client, people):
    res = await ask(client, people["doctor"], people["doctor"])
    assert res.status_code == 403 and res.json()["detail"] == "That's you."


# ----------------------------------------------------------------------
# Blocks
# ----------------------------------------------------------------------
async def test_blocking_ends_the_connection_and_stops_contact_both_ways(client, people):
    doctor, researcher = people["doctor"], people["researcher"]
    await set_permission(client, doctor, "everyone")
    await set_permission(client, researcher, "everyone")
    asked = (await ask(client, doctor, researcher)).json()
    await client.post(f"{BASE}/connections/{asked['id']}/accept", headers=researcher["headers"])

    res = await client.post(f"{BASE}/connections/blocks", json={"user_id": doctor["id"]}, headers=researcher["headers"])
    assert res.status_code == 204
    assert await names(client, doctor) == [] and await names(client, researcher) == []

    # Neither side can ask or write, and the blocked person isn't told why
    for me, other in ((doctor, researcher), (researcher, doctor)):
        res = await ask(client, me, other)
        assert res.status_code == 403 and res.json()["detail"] == "You can't contact this person."
        seen = await relationship(client, me, other)
        assert not seen["can_message"] and seen["message_refusal"] == "You can't contact this person."
    assert (await relationship(client, researcher, doctor))["blocked_by_me"] is True
    assert (await relationship(client, doctor, researcher))["blocked_by_me"] is False
    assert [b["person"]["id"] for b in await names(client, researcher, "/connections/blocks")] == [doctor["id"]]

    assert (await client.delete(f"{BASE}/connections/blocks/{doctor['id']}", headers=researcher["headers"])).status_code == 204
    assert (await client.delete(f"{BASE}/connections/blocks/{doctor['id']}", headers=researcher["headers"])).status_code == 404
    assert (await ask(client, doctor, researcher)).status_code == 201


# ----------------------------------------------------------------------
# Who can message me
# ----------------------------------------------------------------------
async def test_who_can_message_me(client, people):
    doctor, researcher, policymaker = people["doctor"], people["researcher"], people["policymaker"]
    assert (await names(client, researcher, "/messaging/settings")) == {"message_permission": "same_community"}

    seen = await relationship(client, doctor, researcher)
    assert not seen["can_message"] and "organisations or working groups" in seen["message_refusal"]

    # Same organisation (approved members): allowed under same_community
    await organisation("TB Network", "ngo", admin=doctor, member=researcher)
    assert (await relationship(client, doctor, researcher))["can_message"]
    assert not (await relationship(client, policymaker, researcher))["can_message"]

    await set_permission(client, researcher, "everyone")
    assert (await relationship(client, policymaker, researcher))["can_message"]

    await set_permission(client, researcher, "connections")
    seen = await relationship(client, doctor, researcher)
    assert not seen["can_message"] and seen["message_refusal"] == "This person only takes messages from their connections."
    asked = (await ask(client, doctor, researcher)).json()
    await client.post(f"{BASE}/connections/{asked['id']}/accept", headers=researcher["headers"])
    assert (await relationship(client, doctor, researcher))["can_message"]

    await set_permission(client, researcher, "nobody")
    seen = await relationship(client, doctor, researcher)
    assert not seen["can_message"] and seen["message_refusal"] == "This person doesn't take new messages."

    bad = await client.put(f"{BASE}/messaging/settings", json={"message_permission": "friends"}, headers=researcher["headers"])
    assert bad.status_code == 422


async def test_people_who_answered_my_request_can_always_write_about_it(client, people):
    author, answerer = people["researcher"], people["doctor"]
    await set_permission(client, author, "nobody")
    await set_permission(client, answerer, "nobody")
    request = await open_request(client, people, audience="everyone")
    await answered(client, answerer, request["id"], pitch="I review study protocols for my hospital every month.")

    assert (await relationship(client, answerer, author, request_id=request["id"]))["can_message"]
    assert (await relationship(client, author, answerer, request_id=request["id"]))["can_message"]
    assert not (await relationship(client, answerer, author))["can_message"]  # not about the Request
    seen = await relationship(client, people["policymaker"], author, request_id=request["id"])
    assert not seen["can_message"] and "posted and the other answered" in seen["message_refusal"]


# ----------------------------------------------------------------------
# The firewall between companies and patients or caregivers
# ----------------------------------------------------------------------
async def verified_rep(client, people):
    company = await organisation("Health Pharma", "corporate", admin=people["org_admin"])
    account = (await send_company(client, people["rep"], company)).json()
    await verify(client, people["security"], account["verification_id"], "approved")
    org = (await send_organisation(client, people["org_admin"], company)).json()
    await verify(client, people["security"], org["verification_id"], "approved")
    return people["rep"]


async def test_companies_need_verifying_before_they_contact_anyone(client, people):
    await set_permission(client, people["doctor"], "everyone")
    seen = await relationship(client, people["rep"], people["doctor"])
    assert seen["message_refusal"] == "Your company account needs to be verified first." and not seen["can_connect"]
    await verified_rep(client, people)
    seen = await relationship(client, people["rep"], people["doctor"])
    assert seen["can_message"] and seen["can_connect"]


@pytest.mark.parametrize("patient_side", ["patient", "caregiver"])
async def test_companies_and_patients_never_connect(client, people, patient_side):
    rep = await verified_rep(client, people)
    await set_permission(client, people[patient_side], "everyone")
    for me, other in ((rep, people[patient_side]), (people[patient_side], rep)):
        res = await ask(client, me, other)
        assert res.status_code == 403 and res.json()["detail"] == FIREWALL
        seen = await relationship(client, me, other)
        assert seen["message_refusal"] == FIREWALL and seen["connect_refusal"] == FIREWALL


async def test_companies_and_patients_write_only_inside_an_approved_request(client, people):
    rep = await verified_rep(client, people)
    draft = await create(client, rep, audience="patient", title="Patients to test a medicine reminder app")
    pending = await submit(client, rep, draft["id"])
    assert pending["status"] == "pending_security_check"
    res = await review(client, people["security"], pending["id"], "approve", note="Clear, fair and safe for patients.")
    request = res.json()
    await answered(client, people["patient"], request["id"], pitch="I take three medicines a day and forget some.")

    assert (await relationship(client, rep, people["patient"], request_id=request["id"]))["can_message"]
    assert (await relationship(client, people["patient"], rep, request_id=request["id"]))["can_message"]
    # Outside the Request, the firewall holds both ways
    assert (await relationship(client, rep, people["patient"]))["message_refusal"] == FIREWALL
    # A caregiver who didn't answer it can't be reached through it
    seen = await relationship(client, rep, people["caregiver"], request_id=request["id"])
    assert not seen["can_message"]

    # Once the author cancels it, it no longer opens the way
    await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=rep["headers"])
    assert not (await relationship(client, rep, people["patient"], request_id=request["id"]))["can_message"]


async def test_the_migration_keeps_one_row_per_pair(client, people):
    """Two rows for the same pair, in either direction, are refused by the database itself."""
    await sql("INSERT INTO user_connections (requester_id, addressee_id) VALUES ($1, $2)",
              people["doctor"]["id"], people["researcher"]["id"])
    with pytest.raises(Exception):
        await sql("INSERT INTO user_connections (requester_id, addressee_id) VALUES ($1, $2)",
                  people["researcher"]["id"], people["doctor"]["id"])
