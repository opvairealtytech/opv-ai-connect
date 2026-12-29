"""V10 publication through authenticated ASGI and fresh interpreter reload."""

import asyncio
import json
import sys
from typing import Any

import pytest
from bson import ObjectId
from pydantic import SecretStr
from pymongo import AsyncMongoClient

from app.core.v8_target import LOCAL_URI
from app.db.base import utc_now
from app.db.migration_v10 import migrate_v10
from app.modules.agents.loader import PublishedAgentLoader, RuntimeUnavailable
from app.modules.agents.simulation import SimulationPolicy
from app.modules.knowledge.chunking import chunk_document
from app.modules.knowledge.models import DocumentRevision
from app.modules.knowledge.mongo_repository import MongoKnowledgeRepository
from tests.integration import test_h2_agents_http as http
from tests.integration import test_h2_published_runtime as h2
from tests.integration import test_local_replica_set as local

pytestmark = h2.pytestmark
require_direct_loopback = h2.require_direct_loopback
rs_db = h2.rs_db
api = h2.api
builder = h2.builder
BODY = {**http.BODY, "capabilities": ["text"]}


async def ingest(db: Any, org: str, n: int) -> dict[str, Any]:
    revision = DocumentRevision(
        id=str(ObjectId()),
        organization_id=org,
        source_id="faq",
        revision=n,
        content_hash=str(n) * 64,
        status="ingested",
        text=f"Parking level {n}",
        origin="fixture://parking",
        extracted_at=utc_now(),
    )
    chunks = chunk_document(
        organization_id=org,
        source_id="faq",
        revision_id=revision.id,
        text=revision.text,
        origin=revision.origin,
        title=None,
    )
    await MongoKnowledgeRepository(db).ingest(revision, chunks)
    return {**BODY, "knowledge_revisions": {"faq": revision.id}}


async def check_context(live: Any, n: int) -> None:
    seen = []
    original = live._engine.provider.generate

    async def capture(**kwargs: Any) -> Any:
        seen.append(kwargs["system_instruction"])
        return await original(**kwargs)

    live._engine.provider.generate = capture
    await live.turn("Parking")
    assert f"Parking level {n}" in seen[0]
    assert f"Parking level {3 - n}" not in seen[0]


async def restart() -> None:
    name, org, agent, token = json.load(sys.stdin)
    key = (ObjectId(org), ObjectId(agent))
    async with AsyncMongoClient[dict[str, object]](LOCAL_URI, tz_aware=True) as client:
        loader = PublishedAgentLoader(
            client[name],
            local._local_settings(mongodb_enabled=False),
            {key: SimulationPolicy()},
        )
        await check_context(await loader.open(SecretStr(token), *key), 1)


if __name__ == "__main__":
    asyncio.run(restart())


async def test_binding(builder: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    f = h2.Fixture(builder)
    await migrate_v10(f.db, confirm_target=f.db.name)
    other = await ingest(f.db, str(ObjectId()), 1)
    first = await ingest(f.db, str(f.org), 1)
    assert (await f.client.post(f.root, json=other)).status_code == 409
    agent = await f.create(first)
    path = f"{f.root}/{agent}"
    old = await f.open(agent)
    second = await ingest(f.db, str(f.org), 2)
    assert (
        await f.client.put(path, json={"revision": 2, "data": second})
    ).status_code == 200
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", __name__, stdin=asyncio.subprocess.PIPE
    )
    await asyncio.wait_for(
        proc.communicate(
            json.dumps(
                [f.db.name, str(f.org), str(agent), f.token.get_secret_value()]
            ).encode()
        ),
        45,
    )
    assert proc.returncode == 0
    assert (await f.client.post(path + "/publish?revision=3")).status_code == 200
    new = await f.open(agent)
    assert old.pin.configuration_hash != new.pin.configuration_hash
    await check_context(old, 1)
    await check_context(new, 2)
    repo = MongoKnowledgeRepository(f.db)
    await repo.set_approval(
        str(f.org), "faq", False, revision_id=first["knowledge_revisions"]["faq"]
    )
    with pytest.raises(RuntimeUnavailable):
        await old.turn("Parking")
    assert not old._session.messages
    restore = f"{path}/restore?revision=4&version_id={old.pin.version_id}"
    assert (await f.client.post(restore)).status_code == 409
    await new.turn("Parking")
    original = new._engine.provider.generate

    async def withdraw(**kwargs: Any) -> Any:
        response = await original(**kwargs)
        await repo.set_approval(str(f.org), "faq", False)
        return response

    monkeypatch.setattr(new._engine.provider, "generate", withdraw)
    with pytest.raises(RuntimeUnavailable):
        await new.turn("Parking")
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    assert await f.db.agent_versions.count_documents({"agent_id": agent}) == 2
    assert (
        await f.db.knowledge_chunks.count_documents({"organization_id": str(f.org)})
        == 2
    )


async def test_rollback_and_race(builder: Any) -> None:
    f = h2.Fixture(builder)
    await migrate_v10(f.db, confirm_target=f.db.name)
    legacy = await f.create({**BODY, "name": "Legacy"})
    await (await f.open(legacy)).turn("Hello")
    first = await ingest(f.db, str(f.org), 1)
    second = await ingest(f.db, str(f.org), 2)
    agent = await f.create(first, publish=False)
    path = f"{f.root}/{agent}"
    results = await asyncio.gather(
        *(
            f.client.put(path, json={"revision": 1, "data": body})
            for body in (first, second)
        )
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    before = await f.db.knowledge_sources.find_one({})
    metadata = [
        row
        async for row in await f.db.list_collections()
        if row["name"] == "audit_logs"
    ][0]
    await f.db.command(
        "collMod",
        "audit_logs",
        validator={
            "$and": [
                metadata["options"]["validator"],
                {"action": {"$ne": "agent.published"}},
            ]
        },
    )
    assert (
        await f.client.post(path + "/publish?revision=2", headers=http.KEY)
    ).status_code == 503
    assert await f.db.knowledge_sources.find_one({}) == before
    assert not await f.db.agent_versions.find_one({"agent_id": agent})
    assert not await f.db.agent_publish_requests.find_one({"agent_id": agent})
    assert (await f.db.agent_definitions.find_one({"_id": agent}))["revision"] == 2


@pytest.mark.parametrize("reason", ["archive", "membership"])
async def test_denied_before_chunk_read(
    builder: Any, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = h2.Fixture(builder)
    await migrate_v10(f.db, confirm_target=f.db.name)
    body = await ingest(f.db, str(f.org), 1)
    agent = await f.create(body, publish=False)
    path = f"{f.root}/{agent}"
    repo = MongoKnowledgeRepository(f.db)
    await repo.set_approval(str(f.org), "faq", False)
    publish = path + "/publish?revision=1"
    assert (await f.client.post(publish, headers=http.KEY)).status_code == 409
    await repo.set_approval(str(f.org), "faq", True)
    results = await asyncio.gather(
        *(f.client.post(publish, headers=http.KEY) for _ in range(2))
    )
    assert all(r.status_code == 200 for r in results)
    assert results[0].json() == results[1].json()
    live = await f.open(agent)
    if reason == "archive":
        assert (await f.client.post(path + "/archive?revision=2")).status_code == 200
    else:
        await f.db.memberships.update_one(
            {"organization_id": f.org}, {"$set": {"status": "removed"}}
        )

    async def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Unauthorized retrieval")

    monkeypatch.setattr(MongoKnowledgeRepository, "pinned_chunks", forbidden)
    with pytest.raises(RuntimeUnavailable):
        await live.turn("Parking")
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
