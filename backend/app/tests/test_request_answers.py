"""Answers to Requests, matches, the VOCHE Team's suggestions and ratings (step 4b)."""
import pytest

from app.services import storage_service
from app.tests.test_requests import (  # noqa: F401  (people and sent_emails are fixtures)
    demand_log, open_request, people, sent_emails,
)
from app.tests.test_verifications import BASE, PNG, person, sql

PDF = b"%PDF-1.4\n" + b"0" * 64


@pytest.fixture
async def team(client, people):
    """people, plus three students who can answer Requests for researchers."""
    for name in ("student", "student2", "student3"):
        people[name] = await person(client, name, "student")
    return people


@pytest.fixture
async def stored_keys():
    """Removes the files the test stored."""
    yield
    for key in await sql("SELECT file_key FROM request_response_files", fetch="fetch"):
        await storage_service.get_private_storage().delete(key["file_key"])


async def answer(client, user, request_id, pitch="I have reviewed several HIV protocols in Kenya.", files=None, **form):
    return await client.post(f"{BASE}/requests/{request_id}/responses",
                             data={"pitch_text": pitch, **form}, files=files or None, headers=user["headers"])


async def answered(client, user, request_id, **kwargs):
    res = await answer(client, user, request_id, **kwargs)
    assert res.status_code == 201, res.text
    return res.json()


async def decide(client, user, request_id, response_id, decision):
    return await client.post(f"{BASE}/requests/{request_id}/responses/{response_id}/decision",
                             json={"decision": decision}, headers=user["headers"])


async def request_page(client, user, request_id):
    res = await client.get(f"{BASE}/requests/{request_id}", headers=user["headers"])
    assert res.status_code == 200, res.text
    return res.json()


async def answers_seen_by(client, user, request_id):
    return await client.get(f"{BASE}/requests/{request_id}/responses", headers=user["headers"])


async def rate(client, user, request_id, to, rating=5, comment=None):
    return await client.post(f"{BASE}/requests/{request_id}/feedback",
                             json={"to_user_id": to["id"], "rating": rating, "comment": comment}, headers=user["headers"])


def subjects_to(sent_emails, email):
    return [mail["subject"] for mail in sent_emails if mail["to"] == email]


# ----------------------------------------------------------------------
# Answering
# ----------------------------------------------------------------------
async def test_a_member_answers_with_files_and_the_author_sees_them(client, team, sent_emails, stored_keys):
    request = await open_request(client, team)
    response = await answered(client, team["student"], request["id"], availability="Weekday mornings",
                              files=[("files", ("my cv.pdf", PDF, "application/pdf")),
                                     ("files", ("../../photo.png", PNG, "image/png"))])
    assert response["status"] == "submitted" and response["availability"] == "Weekday mornings"
    assert [f["file_name"] for f in response["files"]] == ["my cv.pdf", "photo.png"]

    assert (await request_page(client, team["researcher"], request["id"]))["status"] == "responses_received"
    assert (await demand_log(request["id"]))[-2:] == [("response_submitted", "open", "open"),
                                                      ("first_response", "open", "responses_received")]
    assert "New answer to your Request" in subjects_to(sent_emails, "researcher@example.com")

    # The author sees the answer and opens its file through an expiring link
    res = await answers_seen_by(client, team["researcher"], request["id"])
    assert res.status_code == 200 and [a["id"] for a in res.json()] == [response["id"]]
    file_id = res.json()[0]["files"][0]["id"]
    link = await client.get(f"{BASE}/requests/{request['id']}/responses/{response['id']}/files/{file_id}",
                            headers=team["researcher"]["headers"])
    assert link.status_code == 200 and link.json()["file_name"] == "my cv.pdf"
    opened = await client.get(link.json()["url"])
    assert opened.status_code == 200 and opened.content == PDF

    # Nobody else does
    assert (await answers_seen_by(client, team["student2"], request["id"])).status_code == 404
    assert (await client.get(f"{BASE}/requests/{request['id']}/responses/{response['id']}/files/{file_id}",
                             headers=team["student2"]["headers"])).status_code == 404

    # The responder sees their answer on the Request's page and in their own list
    page = await request_page(client, team["student"], request["id"])
    assert page["my_response_status"] == "submitted" and not page["can_respond"]
    assert page["respond_blocked_reason"] == "You have already answered."
    mine = (await client.get(f"{BASE}/requests/responses/mine", headers=team["student"]["headers"])).json()
    assert [(a["request"]["title"], a["status"]) for a in mine] == [(request["title"], "submitted")]


@pytest.mark.parametrize("pitch, files, code, message", [
    ("Too short", None, 422, "at least 20 characters"),
    ("I can help with this study protocol.", [("files", ("notes.txt", b"plain text", "text/plain"))], 400, "PDF, JPG, PNG or WEBP"),
    ("I can help with this study protocol.", [("files", (f"f{i}.pdf", PDF, "application/pdf")) for i in range(4)], 400, "at most 3"),
])
async def test_what_an_answer_needs(client, team, pitch, files, code, message):
    request = await open_request(client, team)
    res = await answer(client, team["student"], request["id"], pitch=pitch, files=files)
    assert res.status_code == code and message in res.json()["detail"]
    assert await sql("SELECT COUNT(*) FROM request_responses", fetch="fetchval") == 0


async def test_who_can_answer(client, team):
    request = await open_request(client, team)
    own = await answer(client, team["researcher"], request["id"])
    assert own.status_code == 403 and own.json()["detail"] == "This is your Request."
    # A Request for researchers isn't there for patients at all
    assert (await answer(client, team["patient"], request["id"])).status_code == 404

    await answered(client, team["student"], request["id"])
    again = await answer(client, team["student"], request["id"])
    assert again.status_code == 403 and again.json()["detail"] == "You have already answered."

    # Industry answers only once their company account is verified
    everyone = await open_request(client, team, title="Open to everyone", audience="everyone")
    rep = await answer(client, team["rep"], everyone["id"])
    assert rep.status_code == 403 and "company account" in rep.json()["detail"]


# ----------------------------------------------------------------------
# The author's choices
# ----------------------------------------------------------------------
async def test_matching_fills_the_places_and_then_the_request_closes(client, team, sent_emails):
    request = await open_request(client, team, participants_needed=2)
    first = await answered(client, team["student"], request["id"])
    second = await answered(client, team["student2"], request["id"])
    third = await answered(client, team["student3"], request["id"])
    author = team["researcher"]

    # The shortlist is the author's own
    res = await decide(client, author, request["id"], first["id"], "shortlist")
    assert res.status_code == 200 and res.json()["status"] == "shortlisted"
    assert (await request_page(client, team["student"], request["id"]))["my_response_status"] == "submitted"

    res = await decide(client, author, request["id"], first["id"], "match")
    assert res.json()["status"] == "matched"
    assert (await request_page(client, author, request["id"]))["status"] == "matched"
    assert "You've been matched" in subjects_to(sent_emails, "student@example.com")

    # Undoing a match puts the place back
    assert (await decide(client, author, request["id"], first["id"], "unmatch")).json()["status"] == "shortlisted"
    assert (await request_page(client, author, request["id"]))["status"] == "responses_received"
    assert (await demand_log(request["id"]))[-1] == ("unmatched", "matched", "responses_received")

    await decide(client, author, request["id"], first["id"], "match")
    res = await decide(client, author, request["id"], second["id"], "match")
    assert res.status_code == 200
    closed = await request_page(client, author, request["id"])
    assert closed["status"] == "closed" and closed["matched_count"] == 2
    assert (await demand_log(request["id"]))[-1] == ("all_matched", "matched", "closed")

    # The answer still waiting wasn't chosen, and everyone hears about it
    assert await sql("SELECT status FROM request_responses WHERE id = $1", third["id"], fetch="fetchval") == "declined"
    assert "All places are filled" in subjects_to(sent_emails, "researcher@example.com")
    assert "Time to give feedback" in subjects_to(sent_emails, "student2@example.com")
    assert "A Request you answered has closed" in subjects_to(sent_emails, "student3@example.com")
    assert (await decide(client, author, request["id"], third["id"], "match")).status_code == 409


async def test_only_the_author_decides(client, team):
    request = await open_request(client, team)
    response = await answered(client, team["student"], request["id"])
    for user in ("student", "student2", "security"):
        assert (await decide(client, team[user], request["id"], response["id"], "match")).status_code == 404
    # Declined answers can't be matched any more
    assert (await decide(client, team["researcher"], request["id"], response["id"], "decline")).json()["status"] == "declined"
    assert (await decide(client, team["researcher"], request["id"], response["id"], "match")).status_code == 409


async def test_a_responder_can_withdraw_and_the_place_opens_again(client, team, sent_emails):
    request = await open_request(client, team, participants_needed=2)
    response = await answered(client, team["student"], request["id"])
    await decide(client, team["researcher"], request["id"], response["id"], "match")

    url = f"{BASE}/requests/{request['id']}/responses/{response['id']}/withdraw"
    assert (await client.post(url, headers=team["student2"]["headers"])).status_code == 404
    res = await client.post(url, headers=team["student"]["headers"])
    assert res.status_code == 200 and res.json()["status"] == "withdrawn"
    assert (await client.post(url, headers=team["student"]["headers"])).status_code == 409

    assert (await request_page(client, team["researcher"], request["id"]))["status"] == "open"
    assert (await demand_log(request["id"]))[-1] == ("reopened", "matched", "open")
    assert "An answer was withdrawn" in subjects_to(sent_emails, "researcher@example.com")

    # The author no longer sees it; the VOCHE Team still does
    assert (await answers_seen_by(client, team["researcher"], request["id"])).json() == []
    staff = (await answers_seen_by(client, team["security"], request["id"])).json()
    assert [a["status"] for a in staff] == ["withdrawn"]


async def test_the_voche_team_suggests_answers(client, team, sent_emails):
    request = await open_request(client, team)
    response = await answered(client, team["student"], request["id"])
    url = f"{BASE}/requests/{request['id']}/responses/{response['id']}/suggest"

    assert (await client.post(url, headers=team["researcher"]["headers"])).status_code == 403
    res = await client.post(url, headers=team["security"]["headers"])
    assert res.status_code == 200 and res.json()["suggested_by_voche_team"]

    seen = (await answers_seen_by(client, team["researcher"], request["id"])).json()
    assert seen[0]["suggested_by_voche_team"]
    assert "The VOCHE Team suggests an answer" in subjects_to(sent_emails, "researcher@example.com")
    assert await sql("SELECT COUNT(*) FROM audit_logs WHERE action = 'request.answer_suggested'", fetch="fetchval") == 1
    # The responder isn't told they were picked out
    mine = (await client.get(f"{BASE}/requests/responses/mine", headers=team["student"]["headers"])).json()
    assert not mine[0]["suggested_by_voche_team"]


async def test_cancelling_tells_everyone_who_answered(client, team, sent_emails):
    request = await open_request(client, team)
    response = await answered(client, team["student"], request["id"])
    res = await client.post(f"{BASE}/requests/{request['id']}/cancel", headers=team["researcher"]["headers"])
    assert res.status_code == 200
    assert await sql("SELECT status FROM request_responses WHERE id = $1", response["id"], fetch="fetchval") == "declined"
    assert "A Request you answered was cancelled" in subjects_to(sent_emails, "student@example.com")
    # The responder can still see what they answered
    assert (await request_page(client, team["student"], request["id"]))["my_response_status"] == "declined"


# ----------------------------------------------------------------------
# Ratings
# ----------------------------------------------------------------------
async def test_both_sides_rate_each_other_once_the_request_closes(client, team, sent_emails):
    request = await open_request(client, team, participants_needed=2)
    author, first, second = team["researcher"], team["student"], team["student2"]
    one = await answered(client, first, request["id"])
    two = await answered(client, second, request["id"])
    await decide(client, author, request["id"], one["id"], "match")

    early = await rate(client, author, request["id"], first)
    assert early.status_code == 409 and "once the Request has closed" in early.json()["detail"]
    await decide(client, author, request["id"], two["id"], "match")  # the last place: it closes

    summary = (await client.get(f"{BASE}/requests/{request['id']}/feedback", headers=author["headers"])).json()
    assert {p["id"] for p in summary["to_rate"]} == {first["id"], second["id"]}

    # Only the two sides of a match rate, and only each other
    assert (await rate(client, team["doctor"], request["id"], author)).status_code == 404
    assert (await rate(client, author, request["id"], team["doctor"])).status_code == 422
    assert (await rate(client, first, request["id"], second)).status_code == 422

    res = await rate(client, author, request["id"], first, 5, "Thorough and on time.")
    assert res.status_code == 201
    assert (await rate(client, author, request["id"], first, 4)).status_code == 409
    assert "You have new feedback" in subjects_to(sent_emails, "student@example.com")

    await rate(client, first, request["id"], author, 4)
    mine = (await client.get(f"{BASE}/requests/{request['id']}/feedback", headers=first["headers"])).json()
    assert mine["to_rate"] == [] and len(mine["items"]) == 2
    # The other person matched sees only their own side
    theirs = (await client.get(f"{BASE}/requests/{request['id']}/feedback", headers=second["headers"])).json()
    assert theirs["items"] == [] and [p["id"] for p in theirs["to_rate"]] == [author["id"]]

    await rate(client, author, request["id"], second, 3)
    await rate(client, second, request["id"], author, 5)
    assert (await request_page(client, author, request["id"]))["status"] == "feedback_completed"
    assert (await demand_log(request["id"]))[-1] == ("feedback_completed", "closed", "feedback_completed")
    assert (await rate(client, second, request["id"], author, 1)).status_code == 409

    # The VOCHE Team sees every rating
    staff = (await client.get(f"{BASE}/requests/{request['id']}/feedback", headers=team["security"]["headers"])).json()
    assert len(staff["items"]) == 4


# ----------------------------------------------------------------------
# Demand numbers (step 4d)
# ----------------------------------------------------------------------
async def test_the_voche_team_sees_demand_numbers_without_names(client, team):
    leaflet = await open_request(client, team, participants_needed=1)  # for researchers in KE: opens straight away
    await open_request(client, team, title="Paid input from patients", request_type="patient_input", audience="patient",
                       place_codes=[], compensation_amount="20", compensation_currency="USD")  # through Security
    await client.post(f"{BASE}/requests", json={  # a draft that was never sent doesn't count
        "request_type": "funding", "title": "A draft about funding", "audience": "researcher", "language": "en",
        "description": "Not sent yet, so it is not part of the demand.", "place_codes": [], "topic_ids": []},
        headers=team["researcher"]["headers"])
    answer = await answered(client, team["student"], leaflet["id"])
    await decide(client, team["researcher"], leaflet["id"], answer["id"], "match")  # the only place: it closes

    assert (await client.get(f"{BASE}/requests/demand", headers=team["student"]["headers"])).status_code == 403
    res = await client.get(f"{BASE}/requests/demand", params={"days": 30}, headers=team["security"]["headers"])
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["totals"]["posted"] == 2 and data["totals"]["opened"] == 2
    assert data["totals"]["answers"] == 1 and data["totals"]["with_a_match"] == 1 and data["totals"]["closed"] == 1
    assert data["open_now"] == 1 and data["waiting_for_review"] == 0
    assert data["paid_share"] == 0.5 and data["sponsored_share"] == 0.0
    assert data["median_hours_to_first_answer"] is not None and data["median_hours_to_first_answer"] >= 0

    per_type = {row["request_type"]: row for row in data["by_type"]}
    assert len(per_type) == 8 and per_type["funding"]["posted"] == 0
    assert (per_type["participants"]["posted"], per_type["participants"]["with_a_match"]) == (1, 1)
    assert {row["key"]: row["posted"] for row in data["by_audience"]} == {"researcher": 1, "patient": 1}
    assert {row["key"]: row["posted"] for row in data["top_places"]} == {"KE": 1, "ANYWHERE": 1}
    # Counts only: no names, emails or ids of people
    assert "@example.com" not in res.text and "Test" not in res.text
    assert team["student"]["id"] not in res.text and team["researcher"]["id"] not in res.text
