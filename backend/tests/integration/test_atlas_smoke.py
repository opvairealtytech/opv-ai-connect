import os

import pytest

from app.core.config import Settings
from app.db.mongo import MongoDatabase


@pytest.mark.atlas_smoke
@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("OPV_RUN_ATLAS_SMOKE_TEST") != "true",
    reason="Set OPV_RUN_ATLAS_SMOKE_TEST=true to opt in to live Atlas access.",
)
async def test_atlas_connection_smoke() -> None:
    settings = Settings()
    if not settings.mongodb_enabled or settings.mongodb_uri is None:
        pytest.fail("Configure MONGODB_ENABLED=true and MONGODB_URI before opting in.")
    database = MongoDatabase(settings)
    try:
        assert await database.connect(), "The configured Atlas ping failed."
    finally:
        await database.close()
