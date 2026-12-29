from fastapi import Request
from pymongo.asynchronous.database import AsyncDatabase

from app.db.exceptions import DatabaseUnavailableError
from app.db.mongo import MongoDatabase


def get_database(request: Request) -> AsyncDatabase[dict[str, object]]:
    database: MongoDatabase | None = request.app.state.mongo_database
    if database is None or not database.connected:
        raise DatabaseUnavailableError
    return database.database
