from pydantic import Field

from app.db.base import MongoDocument, UTCDateTime


class AuthRateLimitDocument(MongoDocument):
    scope: str = Field(min_length=1, max_length=64)
    identifier_hash: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$",
    )
    window_started_at: UTCDateTime
    expires_at: UTCDateTime
    count: int = Field(default=0, ge=0)
    created_at: UTCDateTime
    updated_at: UTCDateTime
