"""
A link to a private file (licence, verification document, uploaded resource).

Endpoints return this instead of the file itself. The link stops working at expires_at
(5 to 15 minutes): open it straight away, and ask for a new one to open the file again.
"""
from datetime import datetime

from pydantic import BaseModel


class PrivateFileLink(BaseModel):
    url: str  # a full address (S3 storage) or a path on the backend such as /api/v1/files/... (local storage)
    expires_at: datetime
    file_name: str
    content_type: str
