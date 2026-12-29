import asyncio

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.core.config import Settings
from app.db.exceptions import DatabaseUnavailableError


class MongoDatabase:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: AsyncMongoClient[dict[str, object]] | None = None
        self._database: AsyncDatabase[dict[str, object]] | None = None
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def database(self) -> AsyncDatabase[dict[str, object]]:
        if self._database is None:
            raise DatabaseUnavailableError
        return self._database

    async def connect(self) -> bool:
        if self._client is not None:
            return await self.ping()
        if self._settings.mongodb_uri is None:
            raise DatabaseUnavailableError
        try:
            client: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
                self._settings.mongodb_uri.get_secret_value(),
                maxPoolSize=self._settings.mongodb_max_pool_size,
                minPoolSize=self._settings.mongodb_min_pool_size,
                waitQueueTimeoutMS=self._settings.mongodb_wait_queue_timeout_ms,
                serverSelectionTimeoutMS=(
                    self._settings.mongodb_server_selection_timeout_ms
                ),
                connectTimeoutMS=self._settings.mongodb_connect_timeout_ms,
                socketTimeoutMS=self._settings.mongodb_socket_timeout_ms,
                tls=True,
                tz_aware=True,
            )
        except PyMongoError:
            self._connected = False
            return False
        self._client = client
        self._database = client.get_database(self._settings.mongodb_database)
        return await self.ping()

    async def ping(self) -> bool:
        if self._client is None:
            self._connected = False
            return False
        try:
            await asyncio.wait_for(
                self._client.admin.command("ping"),
                timeout=self._settings.mongodb_server_selection_timeout_ms / 1000,
            )
        except (PyMongoError, TimeoutError):
            self._connected = False
            return False
        self._connected = True
        return True

    async def close(self) -> None:
        client = self._client
        self._client = None
        self._database = None
        self._connected = False
        if client is not None:
            await client.close()
