"""Chats and messages: direct and group chats, the firewall in chats, deleting, unread counts (step 5b)."""
from app.services import chat_service
from app.tests.test_connections import FIREWALL, set_permission, verified_rep
from app.tests.test_request_answers import answered, team  # noqa: F401  (team is a fixture)
from app.tests.test_requests import (  # noqa: F401  (people and sent_emails are fixtures)
    create, open_request, people, review, sent_emails, submit,
)
from app.tests.test_verifications import BASE, organisation


async def open_direct(client, user, other, **extra):
    return await client.post(f"{BASE}/messaging/chats/direct", json={"user_id": other["id"], **extra}, headers=user["headers"])


async def direct(client, user, other, **extra):
    res = await open_direct(client, user, other, **extra)
    assert res.status_code == 200, res.text
    return res.json()


async def send(client, user, chat_id, body="Hello, do you have a minute to talk about the protocol?"):
    return await client.post(f"{BASE}/messaging/chats/{chat_id}/messages", json={"body": body}, headers=user["headers"])


async def get(client, user, path, **params):
    res = await client.get(f"{BASE}/messaging{path}", params=params, headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def colleagues(people):
    """The doctor and the researcher work in the same organisation, so they can message each other."""
    await organisation("TB Network", "ngo", admin=people["doctor"], member=people["researcher"])
    return people["doctor"], people["researcher"]


# ----------------------------------------------------------------------
# Direct chats
# ----------------------------------------------------------------------
async def test_a_direct_chat_with_messages_unread_counts_and_deleting(client, people):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    assert chat["channel_type"] == "direct" and chat["can_send"] and chat["member_count"] == 2
    assert {m["person"]["id"] for m in chat["members"]} == {doctor["id"], researcher["id"]}
    assert (await direct(client, doctor, researcher))["id"] == chat["id"]       # one chat per pair
    assert (await direct(client, researcher, doctor))["id"] == chat["id"]

    first = (await send(client, doctor, chat["id"], "First message")).json()
    second = await send(client, doctor, chat["id"], "Second message")
    assert second.status_code == 201 and second.json()["is_mine"]
    assert await get(client, researcher, "/unread") == {"unread": 2, "chats": 1}
    listed = await get(client, researcher, "/chats")
    assert [(c["id"], c["unread"], c["last_message"]["body"]) for c in listed] == [(chat["id"], 2, "Second message")]

    page = await get(client, researcher, f"/chats/{chat['id']}/messages")
    assert [(m["body"], m["is_mine"]) for m in page["data"]] == [("First message", False), ("Second message", False)]
    assert not page["has_more"]
    res = await client.post(f"{BASE}/messaging/chats/{chat['id']}/read", headers=researcher["headers"])
    assert res.json() == {"unread": 0, "chats": 0}

    # The sender takes a message back; nobody else can
    url = f"{BASE}/messaging/chats/{chat['id']}/messages/{first['id']}"
    assert (await client.delete(url, headers=researcher["headers"])).status_code == 404
    res = await client.delete(url, headers=doctor["headers"])
    assert res.status_code == 200 and res.json()["is_deleted"] and res.json()["body"] is None
    page = await get(client, researcher, f"/chats/{chat['id']}/messages")
    assert [(m["body"], m["is_deleted"]) for m in page["data"]] == [(None, True), ("Second message", False)]

    # Someone outside the chat sees nothing
    outsider = people["policymaker"]
    assert (await client.get(f"{BASE}/messaging/chats/{chat['id']}", headers=outsider["headers"])).status_code == 404
    assert (await client.get(f"{BASE}/messaging/chats/{chat['id']}/messages", headers=outsider["headers"])).status_code == 404
    assert (await send(client, outsider, chat["id"])).status_code == 404


async def test_older_messages_come_page_by_page(client, people):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    for n in range(5):
        await send(client, doctor, chat["id"], f"Message {n}")
    latest = await get(client, researcher, f"/chats/{chat['id']}/messages", limit=2)
    assert [m["body"] for m in latest["data"]] == ["Message 3", "Message 4"] and latest["has_more"]
    older = await get(client, researcher, f"/chats/{chat['id']}/messages", limit=2, before=latest["data"][0]["id"])
    assert [m["body"] for m in older["data"]] == ["Message 1", "Message 2"] and older["has_more"]


async def test_starting_a_chat_follows_their_settings_but_a_chat_already_open_goes_on(client, people):
    doctor, researcher = await colleagues(people)
    policymaker = people["policymaker"]
    res = await open_direct(client, policymaker, researcher)
    assert res.status_code == 403 and "organisations or working groups" in res.json()["detail"]
    await set_permission(client, researcher, "everyone")
    assert (await open_direct(client, policymaker, researcher)).status_code == 200

    chat = await direct(client, doctor, researcher)
    await set_permission(client, researcher, "nobody")
    assert (await send(client, doctor, chat["id"])).status_code == 201


async def test_blocking_stops_an_open_chat_both_ways(client, people):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    await client.post(f"{BASE}/connections/blocks", json={"user_id": doctor["id"]}, headers=researcher["headers"])
    for user in (doctor, researcher):
        res = await send(client, user, chat["id"])
        assert res.status_code == 403 and res.json()["detail"] == "You can't contact this person."
    seen = await get(client, doctor, f"/chats/{chat['id']}")
    assert seen["can_send"] is False and seen["send_refusal"] == "You can't contact this person."


async def test_what_a_message_needs(client, people, monkeypatch):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    assert (await send(client, doctor, chat["id"], "   ")).status_code == 422
    assert (await send(client, doctor, chat["id"], "x" * 4001)).status_code == 422

    monkeypatch.setattr(chat_service, "RATE_MESSAGES", 3)
    for _ in range(3):
        assert (await send(client, doctor, chat["id"])).status_code == 201
    res = await send(client, doctor, chat["id"])
    assert res.status_code == 429 and "very fast" in res.json()["detail"]


async def test_new_messages_reach_open_tabs(client, people, monkeypatch):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    pushed = []

    async def capture(items):
        pushed.extend(items)

    monkeypatch.setattr(chat_service.live, "publish_many", capture)
    message = (await send(client, doctor, chat["id"], "Are you free on Friday?")).json()
    by_user = {user_id: event for user_id, event in pushed}
    assert set(by_user) == {doctor["id"], researcher["id"]}
    assert by_user[researcher["id"]]["type"] == "chat_message"
    assert by_user[researcher["id"]]["message"]["body"] == "Are you free on Friday?"
    assert by_user[researcher["id"]]["message"]["is_mine"] is False and by_user[doctor["id"]]["message"]["is_mine"] is True

    pushed.clear()
    await client.delete(f"{BASE}/messaging/chats/{chat['id']}/messages/{message['id']}", headers=doctor["headers"])
    assert {event["type"] for _, event in pushed} == {"chat_message_deleted"}


# ----------------------------------------------------------------------
# The firewall in chats
# ----------------------------------------------------------------------
async def approved_patient_request(client, people):
    rep = await verified_rep(client, people)
    draft = await create(client, rep, audience="patient", title="Patients to test a medicine reminder app")
    pending = await submit(client, rep, draft["id"])
    request = (await review(client, people["security"], pending["id"], "approve", note="Clear, fair and safe.")).json()
    return rep, request


async def test_a_company_and_a_patient_only_chat_about_an_approved_request(client, people):
    rep, request = await approved_patient_request(client, people)
    patient = people["patient"]
    await set_permission(client, patient, "everyone")
    await answered(client, patient, request["id"], pitch="I take three medicines a day and forget some.")

    res = await open_direct(client, rep, patient)
    assert res.status_code == 403 and res.json()["detail"] == FIREWALL
    chat = await direct(client, rep, patient, request_id=request["id"])
    assert chat["request"]["id"] == request["id"] and chat["can_send"]
    assert (await direct(client, patient, rep, request_id=request["id"]))["id"] == chat["id"]
    assert (await send(client, rep, chat["id"], "Thank you for answering. Could we call next week?")).status_code == 201
    assert (await send(client, patient, chat["id"], "Yes, Tuesday works for me.")).status_code == 201

    # Once the company cancels the Request, the chat closes for both
    await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=rep["headers"])
    for user in (rep, patient):
        res = await send(client, user, chat["id"])
        assert res.status_code == 403 and res.json()["detail"] == FIREWALL


# ----------------------------------------------------------------------
# Group chats for a Request
# ----------------------------------------------------------------------
async def test_a_group_chat_for_a_request(client, team):
    author = team["researcher"]
    request = await open_request(client, team, participants_needed=3)
    for name in ("student", "student2", "student3"):
        await answered(client, team[name], request["id"])
    url = f"{BASE}/messaging/chats/group"

    body = {"request_id": request["id"], "member_ids": [team["student"]["id"], team["student2"]["id"]]}
    assert (await client.post(url, json=body, headers=team["student"]["headers"])).status_code == 404  # not the author
    res = await client.post(url, json={**body, "member_ids": [team["doctor"]["id"]]}, headers=author["headers"])
    assert res.status_code == 422  # didn't answer it
    res = await client.post(url, json=body, headers=author["headers"])
    assert res.status_code == 201, res.text
    group = res.json()
    assert group["title"] == request["title"] and group["my_role"] == "owner" and group["member_count"] == 3

    members_url = f"{BASE}/messaging/chats/{group['id']}/members"
    res = await client.post(members_url, json={"user_ids": [team["student3"]["id"]]}, headers=team["student"]["headers"])
    assert res.status_code == 404  # only the owner adds people
    res = await client.post(members_url, json={"user_ids": [team["student3"]["id"]]}, headers=author["headers"])
    assert res.status_code == 200 and res.json()["member_count"] == 4

    assert (await send(client, team["student3"], group["id"], "Hello everyone, happy to help.")).status_code == 201
    assert (await get(client, team["student"], "/unread"))["unread"] == 1

    # Leaving, and taking people out
    assert (await client.delete(f"{members_url}/{author['id']}", headers=author["headers"])).status_code == 409
    assert (await client.delete(f"{members_url}/{team['student2']['id']}", headers=team["student"]["headers"])).status_code == 403
    assert (await client.delete(f"{members_url}/{team['student']['id']}", headers=team["student"]["headers"])).status_code == 204
    assert (await client.delete(f"{members_url}/{team['student2']['id']}", headers=author["headers"])).status_code == 204
    assert (await client.get(f"{BASE}/messaging/chats/{group['id']}", headers=team["student"]["headers"])).status_code == 404

    # Cancelling the Request closes its group chat
    await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=author["headers"])
    res = await send(client, team["student3"], group["id"])
    assert res.status_code == 403 and "group chat is closed" in res.json()["detail"]


async def test_a_company_is_with_patients_only_in_its_own_approved_request(client, people):
    rep, request = await approved_patient_request(client, people)
    for name in ("patient", "caregiver"):
        await answered(client, people[name], request["id"], pitch="I care for my mother and manage her medicines.")
    res = await client.post(f"{BASE}/messaging/chats/group", headers=rep["headers"], json={
        "request_id": request["id"], "member_ids": [people["patient"]["id"], people["caregiver"]["id"]]})
    assert res.status_code == 201, res.text

    # A researcher's Request answered by both a company and a patient: they can't share its group chat
    other = await open_request(client, people, title="Views on TB treatment support", audience="everyone")
    await answered(client, rep, other["id"], pitch="Our team runs a TB adherence programme in Kenya.")
    await answered(client, people["patient"], other["id"], pitch="I finished TB treatment last year.")
    res = await client.post(f"{BASE}/messaging/chats/group", headers=people["researcher"]["headers"], json={
        "request_id": other["id"], "member_ids": [rep["id"], people["patient"]["id"]]})
    assert res.status_code == 422 and "companies can only be with patients" in res.json()["detail"]


# ----------------------------------------------------------------------
# Reports and digest emails (step 5d)
# ----------------------------------------------------------------------
async def test_people_in_a_chat_can_report_a_message_and_security_keeps_it(client, people):
    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    message = (await send(client, doctor, chat["id"], "Stop your TB pills and buy my miracle cure instead.")).json()
    url = f"{BASE}/moderation/reports"
    body = {"target_type": "message", "target_id": message["id"], "reason": "medical_advice"}

    res = await client.post(url, json=body, headers=doctor["headers"])
    assert res.status_code == 400 and res.json()["detail"]["error"]["code"] == "OWN_MESSAGE"
    assert (await client.post(url, json=body, headers=people["policymaker"]["headers"])).status_code == 404
    assert (await client.post(url, json=body, headers=researcher["headers"])).status_code == 201

    # The sender deletes it afterwards: Security still has the text
    await client.delete(f"{BASE}/messaging/chats/{chat['id']}/messages/{message['id']}", headers=doctor["headers"])
    res = await client.get(f"{BASE}/moderation/queue", headers=people["admin"]["headers"])
    reported = [item for item in res.json()["data"] if item["target_type"] == "message"]
    assert len(reported) == 1 and "miracle cure" in reported[0]["reported_content"]
    # Nobody can report a deleted message
    assert (await client.post(url, json={**body, "reason": "spam"}, headers=researcher["headers"])).status_code == 404


async def test_unread_messages_are_emailed_as_a_digest(client, people, sent_emails):
    from app.db.postgres import PostgresDB
    from app.services.message_digest import send_message_digests
    from app.tests.test_verifications import sql

    doctor, researcher = await colleagues(people)
    chat = await direct(client, doctor, researcher)
    # Messages are moved back in time below; the chat must be older than them
    await sql("UPDATE chat_members SET joined_at = NOW() - INTERVAL '1 day' WHERE channel_id = $1", chat["id"])
    await send(client, doctor, chat["id"], "First message about the protocol")
    await send(client, doctor, chat["id"], "Second message about the protocol")

    def digests():
        return [m for m in sent_emails if m["to"] == "researcher@example.com" and "unread" in m["subject"]]

    async with PostgresDB.get_pool().acquire() as conn:
        assert await send_message_digests(conn) == 0  # just sent: they may still read it on VOCHE
        await sql("UPDATE direct_messages SET created_at = created_at - INTERVAL '20 minutes'")
        assert await send_message_digests(conn) == 1
        mail = digests()[-1]
        assert mail["subject"] == "You have 2 unread messages on VOCHE"
        assert "protocol" not in mail["text"] and mail["link"].endswith("/messages")  # never what they say
        assert await send_message_digests(conn) == 0  # nothing new since

        # Something new within the hour waits for the next one ("instant" means at most hourly)
        await send(client, doctor, chat["id"], "Third message")
        await sql("UPDATE direct_messages SET created_at = created_at - INTERVAL '20 minutes' WHERE body = 'Third message'")
        assert await send_message_digests(conn) == 0
        await sql("UPDATE users SET message_digest_sent_at = NOW() - INTERVAL '2 hours' WHERE email = 'researcher@example.com'")
        assert await send_message_digests(conn) == 1 and digests()[-1]["subject"] == "You have 3 unread messages on VOCHE"

        # Read messages, and people who turned email alerts off, get nothing
        await client.post(f"{BASE}/messaging/chats/{chat['id']}/read", headers=researcher["headers"])
        await sql("UPDATE users SET message_digest_sent_at = NULL WHERE email = 'researcher@example.com'")
        assert await send_message_digests(conn) == 0
        await sql("""UPDATE users SET notification_preferences = jsonb_set(COALESCE(notification_preferences, '{}'::jsonb),
                     '{emailAlerts}', 'false') WHERE email = 'doctor@example.com'""")
        await send(client, researcher, chat["id"], "A reply the doctor won't be emailed about")
        await sql("UPDATE direct_messages SET created_at = created_at - INTERVAL '20 minutes' WHERE sender_id = $1", researcher["id"])
        await sql("UPDATE chat_members SET last_read_at = NOW() - INTERVAL '1 hour' WHERE user_id = $1", doctor["id"])
        assert await send_message_digests(conn) == 0
        await sql("UPDATE users SET notification_preferences = jsonb_set(notification_preferences, '{emailAlerts}', 'true') "
                  "WHERE email = 'doctor@example.com'")
        assert await send_message_digests(conn) == 1  # the same reply, once alerts are back on
