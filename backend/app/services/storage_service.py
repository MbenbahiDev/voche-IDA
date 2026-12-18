"""
Storage for private files: licences, verification documents, uploaded resources and files attached
to answers. Profile pictures are kept here too, but are public (avatar_service).

Development uses a local folder. Production uses any S3-compatible service
(Neon Object Storage, Amazon S3, Cloudflare R2, Supabase Storage), chosen with STORAGE_BACKEND=s3.
The local folder is lost whenever a hosted backend is rebuilt.

Private files are never served by /static, and no endpoint sends them directly.
An endpoint first checks who is asking, then hands out a link that stops working
after PRIVATE_LINK_MINUTES (kept between 5 and 15 minutes):
- S3: a presigned link straight to the bucket.
- Local folder: /api/v1/files/<token>/<file name>, with a token signed by the backend (api/v1/files.py).
"""
import asyncio
import hashlib
import hmac
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Optional
from urllib.parse import quote

import jwt

from app.core.config import settings

logger = logging.getLogger(__name__)

LINK_PATH = "/api/v1/files/"
MIN_LINK_MINUTES = 5
MAX_LINK_MINUTES = 15
_LINK_SUBJECT = "private-file"


def _check_key(key: str) -> str:
    """Keys are built by our own code, but must never be able to leave the storage folder."""
    path = PurePosixPath(key)
    if not key or path.is_absolute() or ".." in path.parts or "\\" in key:
        raise ValueError(f"Invalid storage key: {key}")
    return key


# ----------------------------------------------------------------------
# Expiring links
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class PrivateLink:
    """A link to one private file. url is a full address (S3) or a path on this backend (local)."""
    url: str
    expires_at: datetime
    file_name: str
    content_type: str


@dataclass(frozen=True)
class LinkedFile:
    """What a local link token says: which file, and how to send it."""
    key: str
    file_name: str
    content_type: str
    download: bool


class LinkExpired(Exception):
    pass


class LinkInvalid(Exception):
    pass


def link_lifetime() -> timedelta:
    """How long a link works: PRIVATE_LINK_MINUTES, kept between 5 and 15 minutes."""
    minutes = min(max(settings.private_link_minutes, MIN_LINK_MINUTES), MAX_LINK_MINUTES)
    return timedelta(minutes=minutes)


def content_disposition(file_name: str, download: bool) -> str:
    """Opens the file in the browser, or downloads it, under its name (with a plain fallback for old browsers)."""
    kind = "attachment" if download else "inline"
    fallback = file_name.encode("ascii", "ignore").decode().replace('"', "").replace("\\", "") or "file"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(file_name)}"


def _signing_key() -> bytes:
    """A key of its own, derived from SECRET_KEY: a link can't be used to log in, nor a login token as a link."""
    return hmac.new(settings.secret_key.encode(), b"voche private file links", hashlib.sha256).digest()


def sign_link_token(key: str, file_name: str, content_type: str, download: bool, expires_at: datetime) -> str:
    claims = {
        "sub": _LINK_SUBJECT,
        "key": _check_key(key),
        "name": file_name,
        "type": content_type,
        "download": download,
        "exp": expires_at,
    }
    return jwt.encode(claims, _signing_key(), algorithm="HS256")


def read_link_token(token: str) -> LinkedFile:
    """Check a local link. Raises LinkExpired after its time is up, LinkInvalid if it was not made by us."""
    try:
        claims = jwt.decode(token, _signing_key(), algorithms=["HS256"], options={"require": ["exp", "sub", "key"]})
    except jwt.ExpiredSignatureError as e:
        raise LinkExpired() from e
    except jwt.PyJWTError as e:
        raise LinkInvalid() from e
    if claims["sub"] != _LINK_SUBJECT:
        raise LinkInvalid()
    try:
        key = _check_key(str(claims["key"]))
    except ValueError as e:
        raise LinkInvalid() from e
    return LinkedFile(
        key=key,
        file_name=str(claims.get("name") or "file"),
        content_type=str(claims.get("type") or "application/octet-stream"),
        download=bool(claims.get("download")),
    )


# ----------------------------------------------------------------------
# Storage backends
# ----------------------------------------------------------------------
class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / _check_key(key)

    def path_for(self, key: str) -> Optional[Path]:
        path = self._path(key)
        return path if path.is_file() else None

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return key

    async def read(self, key: str) -> bytes | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return await asyncio.to_thread(path.read_bytes)

    async def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    async def link(self, key: str, file_name: str, content_type: str, download: bool,
                   expires_at: datetime) -> Optional[str]:
        if self.path_for(key) is None:
            return None
        token = sign_link_token(key, file_name, content_type, download, expires_at)
        # The name at the end is only for the browser tab and saved file; the token decides everything
        return f"{LINK_PATH}{token}/{quote(file_name, safe='')}"


class S3Storage:
    def __init__(self, client, bucket: str):
        self.client = client
        self.bucket = bucket

    async def save(self, key: str, data: bytes, content_type: str) -> str:
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket, Key=_check_key(key), Body=data, ContentType=content_type,
        )
        return key

    async def read(self, key: str) -> bytes | None:
        def _read():
            try:
                return self.client.get_object(Bucket=self.bucket, Key=_check_key(key))["Body"].read()
            except self.client.exceptions.NoSuchKey:
                return None
        return await asyncio.to_thread(_read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=_check_key(key))

    async def link(self, key: str, file_name: str, content_type: str, download: bool,
                   expires_at: datetime) -> Optional[str]:
        def _link():
            try:
                self.client.head_object(Bucket=self.bucket, Key=_check_key(key))
            except self.client.exceptions.ClientError as e:
                if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                    return None
                raise
            seconds = max(1, int((expires_at - datetime.now(timezone.utc)).total_seconds()))
            return self.client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": key,
                    "ResponseContentType": content_type,
                    "ResponseContentDisposition": content_disposition(file_name, download),
                    "ResponseCacheControl": "private, no-store",
                },
                ExpiresIn=seconds,
            )
        return await asyncio.to_thread(_link)


@lru_cache
def get_private_storage() -> LocalStorage | S3Storage:
    if settings.storage_backend == "s3":
        import boto3  # Only needed when S3 storage is switched on
        from botocore.config import Config

        if not settings.s3_bucket:
            raise RuntimeError("STORAGE_BACKEND=s3 requires S3_BUCKET")
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region or None,
            aws_access_key_id=settings.s3_access_key_id or None,
            aws_secret_access_key=settings.s3_secret_access_key or None,
            # Signature version 4: the one Neon, Cloudflare R2 and Supabase Storage accept for links.
            # Path style (https://host/bucket/key): the only one Neon accepts, and all of them do.
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        return S3Storage(client, settings.s3_bucket)
    os.makedirs(settings.private_uploads_dir, exist_ok=True)
    return LocalStorage(settings.private_uploads_dir)


async def check_storage() -> bool:
    """Say in the log, when the backend starts, where files go and whether the bucket answers.
    Without this a wrong setting only shows when a member's upload fails. Never stops the start."""
    try:
        storage = get_private_storage()
        if isinstance(storage, S3Storage):
            await asyncio.to_thread(storage.client.head_bucket, Bucket=storage.bucket)
            logger.info(f"File storage ready: S3 bucket '{storage.bucket}'")
        else:
            logger.info(f"File storage: local folder '{storage.root}' (lost when a hosted backend is rebuilt)")
        return True
    except Exception as e:  # noqa: BLE001
        logger.error(f"File storage is not working, uploads will fail: {type(e).__name__}: {e}")
        return False


async def private_link(key: str, *, file_name: str, content_type: str,
                       download: bool = False) -> Optional[PrivateLink]:
    """
    A link to a private file that stops working after link_lifetime(), or None if the file is missing.
    Check that the person may see the file before calling this: anyone holding the link can open it.
    """
    expires_at = datetime.now(timezone.utc).replace(microsecond=0) + link_lifetime()
    url = await get_private_storage().link(key, file_name, content_type, download, expires_at)
    if url is None:
        return None
    return PrivateLink(url=url, expires_at=expires_at, file_name=file_name, content_type=content_type)
