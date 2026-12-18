"""Profile pictures: kept in the file storage (so they survive a redeploy), public at /static/avatars/<name>."""
import logging
import os

import pytest

from app.core.config import settings
from app.services import avatar_service, storage_service
from app.services.storage_service import S3Storage, check_storage, get_private_storage
from app.tests.test_verifications import BASE, PNG, person, sql

URL = f"{BASE}/users/me/avatar"


async def upload(client, user, data=PNG, name="me.png", content_type="image/png"):
    return await client.post(URL, files={"file": (name, data, content_type)}, headers=user["headers"])


async def test_a_picture_is_stored_shown_and_replaced(client, setup_test_db):
    user = await person(client, "patient")
    res = await upload(client, user)
    assert res.status_code == 200, res.text
    first = res.json()["avatar"]
    assert first.startswith("/static/avatars/") and first.endswith(".png")
    key = first.replace("/static/", "", 1)
    assert await get_private_storage().read(key) == PNG  # in the storage, not in the uploads folder
    assert not os.path.exists(os.path.join("uploads", key))

    shown = await client.get(first)  # public: no sign-in
    assert shown.status_code == 200 and shown.content == PNG
    assert shown.headers["content-type"] == "image/png"
    assert "max-age" in shown.headers["cache-control"] and shown.headers["x-content-type-options"] == "nosniff"

    second = (await upload(client, user)).json()["avatar"]
    assert second != first
    assert (await client.get(first)).status_code == 404  # the old one is gone
    assert await sql("SELECT avatar FROM users WHERE id = $1", user["id"], fetch="fetchval") == second

    assert (await client.delete(URL, headers=user["headers"])).status_code == 200
    assert (await client.get(second)).status_code == 404
    assert await sql("SELECT avatar FROM users WHERE id = $1", user["id"], fetch="fetchval") is None


@pytest.mark.parametrize("data, name, content_type", [
    (b"<script>alert(1)</script>", "me.png", "image/png"),        # not an image, whatever it says it is
    (b"%PDF-1.4\n" + b"0" * 64, "me.png", "image/png"),           # a PDF is fine for a licence, not here
    (PNG + b"0" * (2 * 1024 * 1024), "big.png", "image/png"),      # over 2 MB
])
async def test_only_small_images_are_accepted(client, setup_test_db, data, name, content_type):
    user = await person(client, "patient")
    assert (await upload(client, user, data, name, content_type)).status_code == 400
    assert await sql("SELECT avatar FROM users WHERE id = $1", user["id"], fetch="fetchval") is None


async def test_a_failed_upload_keeps_the_old_picture(client, setup_test_db, monkeypatch):
    user = await person(client, "patient")
    first = (await upload(client, user)).json()["avatar"]

    async def broken(*args, **kwargs):
        raise RuntimeError("bucket unreachable")
    monkeypatch.setattr(type(get_private_storage()), "save", broken)
    assert (await upload(client, user)).status_code == 500
    assert (await client.get(first)).status_code == 200


async def test_an_address_cant_reach_other_files(client, setup_test_db):
    await get_private_storage().save("licenses/u1/secret.png", PNG, "image/png")
    for name in ("..%2Flicenses%2Fu1%2Fsecret.png", "..%5Clicenses%5Cu1%5Csecret.png", "nothing.png", ".."):
        assert (await client.get(f"/static/avatars/{name}")).status_code == 404
    await avatar_service.delete_avatar("/static/avatars/../licenses/u1/secret.png")
    await avatar_service.delete_avatar("https://lh3.googleusercontent.com/a/photo")  # not ours: left alone
    assert await get_private_storage().read("licenses/u1/secret.png") == PNG


# ----------------------------------------------------------------------
# The storage check when the backend starts
# ----------------------------------------------------------------------
class Bucket:
    def __init__(self, error=None):
        self.error = error

    def head_bucket(self, Bucket):
        if self.error:
            raise self.error


async def test_the_log_says_whether_the_storage_works(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=storage_service.__name__)
    assert await check_storage()
    assert "local folder" in caplog.text

    monkeypatch.setattr(storage_service, "get_private_storage", lambda: S3Storage(Bucket(), "voche-files"))
    assert await check_storage()
    assert "File storage ready: S3 bucket 'voche-files'" in caplog.text

    broken = S3Storage(Bucket(RuntimeError("403 Forbidden")), "voche-files")
    monkeypatch.setattr(storage_service, "get_private_storage", lambda: broken)
    assert not await check_storage()  # said in the log, and the backend still starts
    assert "uploads will fail: RuntimeError: 403 Forbidden" in caplog.text


def test_neon_gets_path_style_addresses(monkeypatch):
    for name, value in {"storage_backend": "s3", "s3_bucket": "voche-files", "s3_region": "eu-central-1",
                        "s3_endpoint_url": "https://br-x.storage.c-2.eu-central-1.aws.neon.tech",
                        "s3_access_key_id": "test", "s3_secret_access_key": "test"}.items():
        monkeypatch.setattr(settings, name, value)
    get_private_storage.cache_clear()
    try:
        link = get_private_storage().client.generate_presigned_url(
            "get_object", Params={"Bucket": "voche-files", "Key": "avatars/a.png"}, ExpiresIn=60)
    finally:
        get_private_storage.cache_clear()
    assert link.startswith("https://br-x.storage.c-2.eu-central-1.aws.neon.tech/voche-files/avatars/a.png?")
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in link
