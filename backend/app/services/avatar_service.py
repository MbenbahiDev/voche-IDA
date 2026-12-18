"""
Profile pictures. They are public, so they keep one lasting address, /static/avatars/<name>,
but the files live in the same storage as private ones (storage_service): with S3 storage they
survive a redeploy, and this backend reads them from the bucket.
"""
import logging
import os
import uuid
from typing import Optional, Tuple

from fastapi import HTTPException, UploadFile

from app.services.storage_service import get_private_storage
from app.services.verification_service import content_type_for, detect_licence_type

logger = logging.getLogger(__name__)

URL_PREFIX = "/static/avatars/"
KEY_PREFIX = "avatars/"
MAX_AVATAR_BYTES = 2 * 1024 * 1024
IMAGE_TYPES = {"png", "jpg", "webp"}
# Pictures uploaded before they moved to the storage (development machines only)
OLD_FOLDER = os.path.join("uploads", "avatars")


def _name(url: Optional[str]) -> Optional[str]:
    """The file name in one of our own addresses. None for pictures kept elsewhere (Google, for example)."""
    if not url or not url.startswith(URL_PREFIX):
        return None
    name = url[len(URL_PREFIX):]
    return name if name and not any(c in name for c in "/\\") and name not in (".", "..") else None


async def save_avatar(user_id: str, file: UploadFile) -> str:
    """Check an uploaded picture and store it. Returns its address."""
    data = await file.read(MAX_AVATAR_BYTES + 1)
    if len(data) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="File size exceeds the maximum limit of 2MB.")
    kind = detect_licence_type(data)  # from the first bytes: the name and type can be faked
    if kind not in IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Invalid file type. Allowed formats: PNG, JPEG, WEBP.")
    name = f"{user_id}_{uuid.uuid4().hex[:12]}.{kind}"
    await get_private_storage().save(KEY_PREFIX + name, data, content_type_for(name))
    return URL_PREFIX + name


async def read_avatar(name: str) -> Optional[Tuple[bytes, str]]:
    """The picture and its type, or None if there is no such picture."""
    if _name(URL_PREFIX + name) is None:
        return None
    data = await get_private_storage().read(KEY_PREFIX + name)
    if data is None:
        old = os.path.join(OLD_FOLDER, name)
        if not os.path.isfile(old):
            return None
        with open(old, "rb") as f:
            data = f.read()
    return data, content_type_for(name.lower().replace(".jpeg", ".jpg"))


async def delete_avatar(url: Optional[str]) -> None:
    """Delete one of our own pictures. A failure is logged and never stops what the caller is doing."""
    name = _name(url)
    if name is None:
        return
    try:
        await get_private_storage().delete(KEY_PREFIX + name)
        old = os.path.join(OLD_FOLDER, name)
        if os.path.isfile(old):
            os.remove(old)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not delete avatar {name}: {e}")
