import os
from typing import Literal
from uuid import uuid4

import pytest
from pymongo.errors import PyMongoError

from app.core.config import Settings
from app.db.mongo import MongoDatabase

DEVELOPMENT_DATABASE = "opv_ai_connect_dev"


def _target_configuration_error(settings: Settings) -> str | None:
    if settings.environment != "development":
        return "The live CRUD test only permits ENVIRONMENT=development."
    if settings.mongodb_database != DEVELOPMENT_DATABASE:
        return "The live CRUD test only permits opv_ai_connect_dev."
    if not settings.mongodb_enabled or settings.mongodb_uri is None:
        return "Configure MONGODB_ENABLED=true and MONGODB_URI before opting in."
    return None


@pytest.mark.parametrize(
    ("environment", "database", "expected_error"),
    [
        ("production", DEVELOPMENT_DATABASE, "ENVIRONMENT=development"),
        ("staging", DEVELOPMENT_DATABASE, "ENVIRONMENT=development"),
        ("development", "other_database", "only permits opv_ai_connect_dev"),
        ("development", DEVELOPMENT_DATABASE, "MONGODB_ENABLED=true"),
    ],
)
def test_crud_target_requires_development_configuration(
    environment: Literal["development", "production", "staging"],
    database: str,
    expected_error: str,
) -> None:
    settings = Settings(
        _env_file=None,
        environment=environment,
        mongodb_database=database,
        mongodb_enabled=False,
    )
    assert expected_error in (_target_configuration_error(settings) or "")


@pytest.mark.atlas_crud
@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("OPV_RUN_ATLAS_CRUD_TEST") != "true",
    reason="Set OPV_RUN_ATLAS_CRUD_TEST=true to opt in to live Atlas CRUD.",
)
async def test_atlas_development_database_crud() -> None:
    settings = Settings()
    configuration_error = _target_configuration_error(settings)
    if configuration_error is not None:
        pytest.fail(configuration_error)

    mongo = MongoDatabase(settings)
    collection_name = f"opv_phase2_crud_test_{uuid4().hex}"
    collection_created = False
    try:
        if not await mongo.connect():
            pytest.fail("The configured development database ping failed.")
        database = mongo.database
        try:
            await database.create_collection(collection_name)
        except PyMongoError:
            pytest.fail(
                "Could not create the temporary CRUD test collection.",
                pytrace=False,
            )
        collection_created = True

        collection = database[collection_name]
        document_id = uuid4().hex
        try:
            inserted = await collection.insert_one(
                {
                    "_id": document_id,
                    "kind": "synthetic_phase2_crud_test",
                    "value": "before",
                }
            )
            assert inserted.inserted_id == document_id

            retrieved = await collection.find_one({"_id": document_id})
            assert retrieved is not None
            assert retrieved["value"] == "before"

            updated = await collection.update_one(
                {"_id": document_id}, {"$set": {"value": "after"}}
            )
            assert updated.matched_count == 1
            assert updated.modified_count == 1

            retrieved = await collection.find_one({"_id": document_id})
            assert retrieved is not None
            assert retrieved["value"] == "after"

            deleted = await collection.delete_one({"_id": document_id})
            assert deleted.deleted_count == 1
            assert await collection.find_one({"_id": document_id}) is None
        except PyMongoError:
            pytest.fail(
                "A MongoDB CRUD operation failed; driver details are withheld.",
                pytrace=False,
            )
    finally:
        try:
            if collection_created:
                try:
                    await mongo.database.drop_collection(collection_name)
                except PyMongoError:
                    pytest.fail(
                        "Could not drop the temporary CRUD test collection.",
                        pytrace=False,
                    )
        finally:
            try:
                await mongo.close()
            except PyMongoError:
                pytest.fail(
                    "Could not close the MongoDB client; driver details are withheld.",
                    pytrace=False,
                )
