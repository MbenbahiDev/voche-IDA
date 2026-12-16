"""
Private files opened through an expiring link, when they are kept in the local folder.

The endpoints that decide who may see a file hand out these links (see storage_service);
here only the link itself is checked. With S3 storage the links go straight to the bucket.
"""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services.storage_service import (
    LinkExpired, LinkInvalid, LocalStorage, content_disposition, get_private_storage, read_link_token,
)

router = APIRouter(prefix="/files", tags=["Private files"])


@router.get("/{token}/{file_name}")
async def open_private_file(token: str, file_name: str):
    """file_name only gives the browser tab a readable title: the token says which file to send."""
    storage = get_private_storage()
    if not isinstance(storage, LocalStorage):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        linked = read_link_token(token)
    except LinkExpired:
        raise HTTPException(status_code=410, detail="This link has expired. Open the file again from VOCHE.")
    except LinkInvalid:
        raise HTTPException(status_code=404, detail="Not found")

    path = storage.path_for(linked.key)
    if path is None:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type=linked.content_type, headers={
        "Content-Disposition": content_disposition(linked.file_name, linked.download),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    })
