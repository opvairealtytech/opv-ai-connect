from collections.abc import Mapping

from pymongo import ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.db.base import MongoDocument, MongoObjectId, to_bson_value
from app.db.exceptions import DuplicateRecordError, InvalidReferenceError

Collection = AsyncCollection[dict[str, object]]
Database = AsyncDatabase[dict[str, object]]


async def insert_document[DocumentT: MongoDocument](
    collection: Collection,
    document: DocumentT,
    entity: str,
    *,
    session: AsyncClientSession | None = None,
) -> DocumentT:
    try:
        if session is None:
            await collection.insert_one(document.to_bson())
        else:
            await collection.insert_one(document.to_bson(), session=session)
    except DuplicateKeyError:
        raise DuplicateRecordError(entity) from None
    return document


async def find_document[DocumentT: MongoDocument](
    collection: Collection,
    query: Mapping[str, object],
    document_type: type[DocumentT],
    *,
    session: AsyncClientSession | None = None,
) -> DocumentT | None:
    if session is None:
        raw = await collection.find_one(query)
    else:
        raw = await collection.find_one(query, session=session)
    return document_type.model_validate(raw) if raw is not None else None


async def update_document[DocumentT: MongoDocument](
    collection: Collection,
    query: Mapping[str, object],
    changes: Mapping[str, object],
    document_type: type[DocumentT],
    entity: str,
    *,
    session: AsyncClientSession | None = None,
) -> DocumentT | None:
    converted = to_bson_value(changes)
    assert isinstance(converted, dict)
    try:
        if session is None:
            raw = await collection.find_one_and_update(
                query,
                {"$set": converted},
                return_document=ReturnDocument.AFTER,
            )
        else:
            raw = await collection.find_one_and_update(
                query,
                {"$set": converted},
                return_document=ReturnDocument.AFTER,
                session=session,
            )
    except DuplicateKeyError:
        raise DuplicateRecordError(entity) from None
    return document_type.model_validate(raw) if raw is not None else None


async def list_documents[DocumentT: MongoDocument](
    collection: Collection,
    query: Mapping[str, object],
    document_type: type[DocumentT],
    sort: list[tuple[str, int]],
    limit: int,
) -> list[DocumentT]:
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    cursor = collection.find(query).sort(sort).limit(limit)
    documents = await cursor.to_list(length=limit)
    return [document_type.model_validate(document) for document in documents]


async def require_active_user(database: Database, user_id: MongoObjectId) -> None:
    user = await database["users"].find_one(
        {"_id": user_id, "status": "active", "deleted_at": None},
        {"_id": 1},
    )
    if user is None:
        raise InvalidReferenceError


async def require_active_organization(
    database: Database, organization_id: MongoObjectId
) -> None:
    organization = await database["organizations"].find_one(
        {"_id": organization_id, "status": "active", "deleted_at": None},
        {"_id": 1},
    )
    if organization is None:
        raise InvalidReferenceError
