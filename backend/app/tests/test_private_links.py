"""
Private files open through links that stop working after a few minutes.
"""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import AsyncClient

from app.api.v1 import files as files_api
from app.core.config import settings
from app.core.security import create_jwt
from app.services import storage_service
from app.services.storage_service import (
    LocalStorage, S3Storage, _signing_key, link_lifetime, private_link, sign_link_token,
)
from app.tests.test_onboarding_verification import PDF_BYTES, create_admin, create_user, upload_licence

BASE = "/api/v1"


async def licence_link(client: AsyncClient) -> tuple[dict, dict, str]:
    """A doctor uploads a licence and asks for a link to it. Returns (link, headers, storage key)."""
    _, headers = await create_user(client)
    verification_id = (await upload_licence(client, headers)).json()["verification_id"]
    res = await client.get(f"{BASE}/doctors/verification/{verification_id}/document", headers=headers)
    assert res.status_code == 200, res.text
    key = storage_service.read_link_token(token_of(res.json()["url"])).key
    return res.json(), headers, key


def token_of(url: str) -> str:
    """Links look like /api/v1/files/<token>/<file name>."""
    return url.split("/")[-2]


# ----------------------------------------------------------------------
# Opening links
# ----------------------------------------------------------------------
async def test_a_link_opens_the_file_without_logging_in(client):
    link, _, _ = await licence_link(client)

    res = await client.get(link["url"])

    assert res.status_code == 200
    assert res.content == PDF_BYTES
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"] == "inline; filename=\"licence.pdf\"; filename*=UTF-8''licence.pdf"
    assert res.headers["cache-control"] == "private, no-store"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "no-referrer"


async def test_a_link_stops_working_when_its_time_is_up(client):
    link, _, key = await licence_link(client)
    expires_at = datetime.fromisoformat(link["expires_at"])
    assert timedelta(minutes=9) < expires_at - datetime.now(timezone.utc) <= timedelta(minutes=10)

    old = sign_link_token(key, "licence.pdf", "application/pdf", False, datetime.now(timezone.utc) - timedelta(seconds=1))
    res = await client.get(f"{BASE}/files/{old}/licence.pdf")

    assert res.status_code == 410
    assert "expired" in res.json()["detail"]


async def test_links_that_we_did_not_make_are_refused(client):
    link, headers, key = await licence_link(client)
    token = token_of(link["url"])
    claims = {"sub": "private-file", "key": key, "name": "x.pdf", "type": "application/pdf",
              "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}

    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    signed_with_login_key = jwt.encode(claims, settings.secret_key, algorithm="HS256")
    login_token = headers["Authorization"].split(" ", 1)[1]
    wrong_subject = jwt.encode({**claims, "sub": "something-else"}, _signing_key(), algorithm="HS256")
    leaves_folder = jwt.encode({**claims, "key": "../../backend/.env"}, _signing_key(), algorithm="HS256")
    no_expiry = jwt.encode({k: v for k, v in claims.items() if k != "exp"}, _signing_key(), algorithm="HS256")

    for bad in (tampered, signed_with_login_key, login_token, wrong_subject, leaves_folder, no_expiry, "nonsense"):
        assert (await client.get(f"{BASE}/files/{bad}/licence.pdf")).status_code == 404
    assert (await client.get(f"{BASE}/files/{token}")).status_code == 404  # the name is part of the link


async def test_changing_the_name_in_a_link_does_not_change_the_file(client):
    link, _, _ = await licence_link(client)
    assert link["url"].endswith("/licence.pdf")

    res = await client.get(link["url"].rsplit("/", 1)[0] + "/other.html")

    assert res.status_code == 200 and res.content == PDF_BYTES
    assert res.headers["content-type"] == "application/pdf"
    assert 'filename="licence.pdf"' in res.headers["content-disposition"]


async def test_a_link_cannot_be_used_to_log_in(client):
    link, _, _ = await licence_link(client)

    res = await client.get(f"{BASE}/users/me", headers={"Authorization": f"Bearer {token_of(link['url'])}"})

    assert res.status_code == 401


async def test_a_link_to_a_deleted_file_does_not_open(client):
    link, _, key = await licence_link(client)
    await storage_service.get_private_storage().delete(key)

    assert (await client.get(link["url"])).status_code == 404


async def test_videos_can_be_watched_from_any_point(client):
    """Browsers ask for part of a video when the viewer skips ahead."""
    link, _, _ = await licence_link(client)

    res = await client.get(link["url"], headers={"Range": "bytes=0-3"})

    assert res.status_code == 206
    assert res.content == PDF_BYTES[:4]


async def test_only_people_allowed_to_see_a_file_get_a_link(client):
    _, owner = await create_user(client)
    _, other = await create_user(client)
    verification_id = (await upload_licence(client, owner)).json()["verification_id"]
    url = f"{BASE}/doctors/verification/{verification_id}/document"

    assert (await client.get(url, headers=other)).status_code == 403
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=await create_admin(client))).status_code == 200


# ----------------------------------------------------------------------
# Settings and storage backends
# ----------------------------------------------------------------------
@pytest.mark.parametrize("minutes, expected", [(10, 10), (1, 5), (0, 5), (60, 15), (15, 15), (5, 5)])
def test_links_last_between_5_and_15_minutes(monkeypatch, minutes, expected):
    monkeypatch.setattr(settings, "private_link_minutes", minutes)
    assert link_lifetime() == timedelta(minutes=expected)


async def test_a_missing_file_gets_no_link(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_service, "get_private_storage", lambda: LocalStorage(str(tmp_path)))
    assert await private_link("licenses/u1/missing.pdf", file_name="x.pdf", content_type="application/pdf") is None


async def test_names_with_accents_and_quotes_are_kept_safely(tmp_path, monkeypatch, client):
    storage = LocalStorage(str(tmp_path))
    await storage.save("resources/a.pdf", PDF_BYTES, "application/pdf")
    monkeypatch.setattr(storage_service, "get_private_storage", lambda: storage)
    monkeypatch.setattr(files_api, "get_private_storage", lambda: storage)

    link = await private_link("resources/a.pdf", file_name='Guide "VIH" é.pdf', content_type="application/pdf",
                              download=True)
    res = await client.get(link.url)

    assert link.url.endswith("/Guide%20%22VIH%22%20%C3%A9.pdf")
    assert res.headers["content-disposition"] == (
        "attachment; filename=\"Guide VIH .pdf\"; filename*=UTF-8''Guide%20%22VIH%22%20%C3%A9.pdf"
    )


class FakeS3Client:
    """Stands in for boto3, so these tests need no network."""
    class exceptions:
        class NoSuchKey(Exception):
            pass

        class ClientError(Exception):
            def __init__(self, code):
                self.response = {"Error": {"Code": code}}

    def __init__(self, existing=()):
        self.existing = set(existing)
        self.presigned = []

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.existing:
            raise self.exceptions.ClientError("404")
        return {}

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presigned.append((operation, Params, ExpiresIn))
        return f"https://bucket.example.com/{Params['Key']}?X-Amz-Signature=abc"


async def test_s3_links_go_straight_to_the_bucket_and_expire(monkeypatch):
    fake = FakeS3Client(existing={("voche-private", "licenses/u1/a.pdf")})
    monkeypatch.setattr(storage_service, "get_private_storage", lambda: S3Storage(fake, "voche-private"))

    link = await private_link("licenses/u1/a.pdf", file_name="licence.pdf", content_type="application/pdf")

    assert link.url == "https://bucket.example.com/licenses/u1/a.pdf?X-Amz-Signature=abc"
    operation, params, seconds = fake.presigned[0]
    assert operation == "get_object"
    assert params == {
        "Bucket": "voche-private",
        "Key": "licenses/u1/a.pdf",
        "ResponseContentType": "application/pdf",
        "ResponseContentDisposition": "inline; filename=\"licence.pdf\"; filename*=UTF-8''licence.pdf",
        "ResponseCacheControl": "private, no-store",
    }
    assert 9 * 60 < seconds <= 10 * 60

    assert await private_link("licenses/u1/gone.pdf", file_name="x.pdf", content_type="application/pdf") is None


async def test_s3_errors_other_than_missing_are_not_hidden(monkeypatch):
    class Broken(FakeS3Client):
        def head_object(self, Bucket, Key):
            raise self.exceptions.ClientError("AccessDenied")

    monkeypatch.setattr(storage_service, "get_private_storage", lambda: S3Storage(Broken(), "voche-private"))
    with pytest.raises(FakeS3Client.exceptions.ClientError):
        await private_link("licenses/u1/a.pdf", file_name="x.pdf", content_type="application/pdf")


async def test_local_links_are_refused_when_files_are_kept_in_s3(client, monkeypatch):
    link, _, _ = await licence_link(client)
    monkeypatch.setattr(files_api, "get_private_storage", lambda: S3Storage(FakeS3Client(), "voche-private"))

    assert (await client.get(link["url"])).status_code == 404


def test_login_tokens_and_links_use_different_keys():
    assert _signing_key() != settings.secret_key.encode()
    login = create_jwt({"sub": "someone"})
    with pytest.raises(jwt.PyJWTError):
        jwt.decode(login, _signing_key(), algorithms=["HS256"])
