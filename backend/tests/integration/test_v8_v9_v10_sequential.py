from __future__ import annotations

from typing import Any

import pytest
from bson import ObjectId

from app.db.migration_v8 import migrate_v8
from app.db.migration_v9 import migrate_v9
from app.db.migration_v10 import migrate_v10
from tests.integration import test_local_replica_set as local

rs_db = local.rs_db
pytestmark = pytest.mark.local_rs


@pytest.mark.asyncio
async def test_sequential_v8_v9_v10_preserves_synthetic_records(rs_db: Any) -> None:
    await migrate_v8(rs_db)
    sentinel = ObjectId()
    await rs_db["users"].insert_one(
        {
            "_id": sentinel,
            "email": "sequential@example.org",
            "normalized_email": "sequential@example.org",
            "full_name": "Sequential Fixture",
            "phone_number": None,
            "avatar_url": None,
            "email_verified_at": None,
            "phone_verified_at": None,
            "status": "active",
            "last_login_at": None,
            "created_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
            "updated_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
            "deleted_at": None,
            "onboarding_status": "completed",
            "marketing_consent": False,
        }
    )
    await migrate_v9(rs_db, confirm_target=rs_db.name)
    await migrate_v10(rs_db, confirm_target=rs_db.name)
    assert await rs_db["users"].find_one({"_id": sentinel}) is not None
