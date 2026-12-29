"""Persist through real H2 routes, then simulate through the shared H1 engine."""

import asyncio
from typing import Any

import pytest
from bson import ObjectId
from pydantic import SecretStr

from app.db.migration_v9 import SCHEMA_KEY
from app.modules.agents.loader import (
    PublishedAgentLoader,
    PublishedConversation,
    RuntimeUnavailable,
)
from app.modules.agents.simulation import SimulationPolicy
from app.modules.conversations.engine import ConversationEngine
from app.modules.conversations.knowledge import BusinessKnowledge
from app.modules.conversations.models import (
    CancellationError,
    EngineError,
    ModelResponse,
)
from app.modules.conversations.tools import ToolPolicyError
from tests.integration import test_h2_agents_http as h2
from tests.integration import test_local_replica_set as local

pytestmark = h2.pytestmark
require_direct_loopback = h2.require_direct_loopback
rs_db = h2.rs_db
api = h2.api
builder = h2.builder

BODY = {
    **h2.BODY,
    "capabilities": ["text"],
    "knowledge_refs": ["office"],
    "business_hours": {"summary": "Morning only"},
}
TOOLS = frozenset({"appointment_availability", "appointment_book"})


def policy(org: ObjectId, agent: ObjectId, label: str = "Office") -> SimulationPolicy:
    return SimulationPolicy(
        TOOLS,
        {
            "office": BusinessKnowledge(
                str(org),
                str(agent),
                label,
                services=("Advice",),
                location=label + " street",
            )
        },
    )


class Fixture:
    def __init__(self, builder: Any) -> None:
        self.client, self.root, self.db, self.org = builder
        self.policies: dict[tuple[ObjectId, ObjectId], SimulationPolicy] = {}
        self.loader = PublishedAgentLoader(
            self.db, local._local_settings(mongodb_enabled=False), self.policies
        )
        self.token = SecretStr(self.client.headers["authorization"].split()[1])

    async def create(self, body: dict[str, Any], *, publish: bool = True) -> ObjectId:
        result = await self.client.post(self.root, json=body)
        assert result.status_code == 201
        agent = ObjectId(result.json()["id"])
        self.policies[self.org, agent] = policy(self.org, agent)
        if publish:
            result = await self.client.post(f"{self.root}/{agent}/publish?revision=1")
            assert result.status_code == 200
        return agent

    async def open(self, agent: ObjectId) -> PublishedConversation:
        return await self.loader.open(self.token, self.org, agent)


@pytest.mark.parametrize(
    ("template", "purpose", "label"),
    [
        ("receptionist", "inbound_reception", "AI receptionist"),
        ("sales", "outbound_sales", "sales"),
        ("instant_callback", "instant_callback", "instant callback"),
        ("website_chatbot", "website_chat", "website chatbot"),
    ],
)
async def test_persisted_templates(
    builder: Any, template: str, purpose: str, label: str
) -> None:
    f = Fixture(builder)
    agent = await f.create(
        {
            **BODY,
            "template": template,
            "purpose": purpose,
            "model_profile_ref": "mock/" + template,
            "personality": "Brief",
            "behavioral_policies": ["Only approved facts"],
            "language_preferences": ["hi-IN"],
            "execution_limits": {"max_context_messages": 2},
        }
    )
    conversation = await f.open(agent)
    stored = await f.db.agent_versions.find_one({"agent_id": agent})
    assert conversation.pin.version_id == stored["_id"]
    assert conversation.pin.configuration_hash == stored["configuration_hash"]
    assert type(conversation._engine) is ConversationEngine
    assert conversation._engine.config.locale == "hi-IN"
    assert all(
        x in conversation._engine.base_instruction
        for x in ["Brief", "Only approved facts", "Answer approved questions."]
    )
    hello = (await conversation.turn("hello")).text or ""
    assert label in hello and "Office" in hello
    assert "Advice" in ((await conversation.turn("services")).text or "")
    assert "Morning only" in ((await conversation.turn("hours")).text or "")
    assert len(conversation._session.messages) == 2


async def test_concurrent_publish_restore_and_archive(
    builder: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(builder)
    agent = await f.create(BODY)
    path = f"{f.root}/{agent}"
    old = await f.open(agent)
    edited = {**BODY, "business_hours": {"summary": "Evening only"}}
    assert (
        await f.client.put(path, json={"revision": 2, "data": edited})
    ).status_code == 200
    assert (await f.open(agent)).pin == old.pin
    entered = asyncio.Event()
    release = asyncio.Event()
    original = old._engine.provider.generate

    async def pause(**kwargs: Any) -> ModelResponse:
        entered.set()
        await release.wait()
        return await original(**kwargs)

    monkeypatch.setattr(old._engine.provider, "generate", pause)
    task = asyncio.create_task(old.turn("hours"))
    await asyncio.wait_for(entered.wait(), 4)
    try:
        with pytest.raises(RuntimeUnavailable):
            await old.turn("overlap")
        publish = await f.client.post(path + "/publish?revision=3")
        assert publish.status_code == 200
    finally:
        release.set()
    assert "Morning" in ((await task).text or "")
    current = await f.open(agent)
    assert current.pin.ordinal == 2
    assert "Evening" in ((await current.turn("hours")).text or "")
    assert "Morning" in ((await old.turn("hours")).text or "")
    restore = await f.client.post(
        f"{path}/restore?revision=4&version_id={old.pin.version_id}"
    )
    assert restore.status_code == 200 and (await f.open(agent)).pin == current.pin
    assert (await f.client.post(path + "/publish?revision=5")).status_code == 200
    assert (await f.open(agent)).pin == old.pin
    assert await f.db.agent_versions.count_documents({}) == 2
    assert "Evening" in ((await current.turn("hours")).text or "")
    assert (await f.client.post(path + "/archive?revision=6")).status_code == 200
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    for live in (old, current):
        with pytest.raises(RuntimeUnavailable):
            await live.turn("hours")


async def test_tenant_boundaries(builder: Any) -> None:
    f = Fixture(builder)
    a = await f.create(BODY)
    first = await f.open(a)
    other = await f.client.post(h2.BASE, json={"name": "Other", "slug": "other"})
    assert other.status_code == 201
    f.org = ObjectId(other.json()["id"])
    f.root = f"{h2.BASE}/{f.org}/agents"
    f.policies[f.org, a] = policy(f.org, a)
    with pytest.raises(RuntimeUnavailable):
        await f.open(a)
    b = await f.create(BODY)
    f.policies[f.org, b] = policy(first.pin.organization_id, a)
    with pytest.raises(RuntimeUnavailable):
        await f.open(b)
    f.policies[f.org, b] = policy(f.org, b, "Branch")
    second = await f.open(b)
    assert "Branch" in ((await second.turn("location")).text or "")
    assert "Office" in ((await first.turn("location")).text or "")
    await f.db.agent_definitions.update_one(
        {"_id": b}, {"$set": {"current_version_id": first.pin.version_id}}
    )
    with pytest.raises(RuntimeUnavailable):
        await f.open(b)


async def test_invalid_releases(builder: Any) -> None:
    f = Fixture(builder)
    agent = await f.create(BODY, publish=False)
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    assert (
        await f.client.post(f"{f.root}/{agent}/publish?revision=1")
    ).status_code == 200
    live = await f.open(agent)
    with pytest.raises(RuntimeUnavailable):
        await f.loader.open(f.token, f.org, agent, channel="voice")
    with pytest.raises(RuntimeUnavailable):
        await f.loader.open(SecretStr("invalid"), f.org, agent)
    versions = f.db.agent_versions
    selector = {"_id": live.pin.version_id}
    await versions.update_one(
        selector, {"$set": {"configuration.personality": "corrupted"}}
    )
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    with pytest.raises(RuntimeUnavailable):
        await live.turn("hello")
    await versions.update_one(
        selector, {"$unset": {"configuration.system_instructions": 1}}
    )
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    await versions.delete_one(selector)
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    cases: list[dict[str, object]] = [
        {"model_profile_ref": "unregistered"},
        {"capabilities": ["voice"]},
        {"voice_profile_ref": "external"},
        {"tool_refs": ["unknown"]},
        {"tool_refs": ["appointment_cancel"]},
        {"knowledge_refs": ["foreign"]},
        {"execution_limits": {"max_tool_iterations": 99}},
        {"usage_limits": {"unknown": 1}},
        {"purpose": "website_chat"},
        {"business_hours": {"url": "invalid"}},
        {"timezone": "Not/AZone"},
    ]
    for i, change in enumerate(cases):
        bad = await f.create({**BODY, "name": f"Case {i}", **change})
        with pytest.raises(RuntimeUnavailable):
            await f.open(bad)


@pytest.mark.parametrize(
    "revoke", ["membership", "role", "organization", "session", "policy", "schema"]
)
async def test_live_revocation(builder: Any, revoke: str) -> None:
    f = Fixture(builder)
    agent = await f.create(BODY)
    live = await f.open(agent)
    assert (await live.turn("hello")).text
    db = f.db
    if revoke == "membership":
        await db.memberships.update_one(
            {"organization_id": f.org}, {"$set": {"status": "removed"}}
        )
    elif revoke == "role":
        role = await db.roles.find_one({"organization_id": f.org, "name": "Viewer"})
        await db.memberships.update_one(
            {"organization_id": f.org}, {"$set": {"role_id": role["_id"]}}
        )
    elif revoke == "organization":
        await db.organizations.update_one(
            {"_id": f.org}, {"$set": {"status": "suspended"}}
        )
    elif revoke == "session":
        assert (await f.client.post("/api/v1/auth/logout-all")).status_code == 204
    elif revoke == "policy":
        del f.policies[f.org, agent]
    else:
        await db.opv_schema_versions.delete_one({"_id": SCHEMA_KEY})
    with pytest.raises(RuntimeUnavailable):
        await live.turn("hello")
    with pytest.raises(RuntimeUnavailable):
        await f.open(agent)
    assert not live._session.messages


BOOK = "confirm book 2027-02-10 10:30 name Alex"
CHECK = "check availability for appointment 2027-02-10 10:30"
OPERATION = "book-2027-02-10-10:30-Alex"
ARGS = {
    "date": "2027-02-10",
    "time": "10:30",
    "customer_name": "Alex",
    "operation_key": OPERATION,
}


async def test_tool_policy_and_confirmation(builder: Any) -> None:
    f = Fixture(builder)
    agent = await f.create({**BODY, "tool_refs": sorted(TOOLS)})
    a, b = await f.open(agent), await f.open(agent)
    assert a.session_id != b.session_id and a.pin == b.pin
    assert "slot is available" in ((await a.turn(CHECK)).text or "")
    assert not b._session.messages
    with pytest.raises(ToolPolicyError):
        await a.turn(BOOK)
    confirmed = await a.confirm_tool("appointment_book", ARGS, OPERATION)
    with pytest.raises(ToolPolicyError):
        await b.turn(BOOK, confirmed_tool_calls=[confirmed])
    with pytest.raises(ToolPolicyError):
        await a.turn(BOOK.replace("10:30", "11:30"), confirmed_tool_calls=[confirmed])
    assert "completed" in (
        (await a.turn(BOOK, confirmed_tool_calls=[confirmed])).text or ""
    )
    with pytest.raises(ToolPolicyError):
        await a.turn(BOOK, confirmed_tool_calls=[confirmed])
    assert "unavailable" in ((await a.turn(CHECK)).text or "")
    assert "slot is available" in ((await b.turn(CHECK)).text or "")
    assert "Morning" in ((await a.turn("hours")).text or "")
    with pytest.raises(ToolPolicyError):
        await a.confirm_tool(
            "appointment_book", {**ARGS, "tenant_id": "override"}, OPERATION
        )
    no_tools = await f.create({**BODY, "name": "No tools"})
    denied = await f.open(no_tools)
    assert denied._engine.tools.allowed_names() == ()
    with pytest.raises(ToolPolicyError):
        await denied.turn(CHECK)


async def test_revocation_during_generation_prevents_dispatch(
    builder: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(builder)
    agent = await f.create({**BODY, "tool_refs": sorted(TOOLS)})
    live = await f.open(agent)
    approval = await live.confirm_tool("appointment_book", ARGS, OPERATION)
    original = live._engine.provider.generate

    async def revoke(**kwargs: Any) -> ModelResponse:
        result = await original(**kwargs)
        assert result.tool_requests
        f.policies[f.org, agent] = SimulationPolicy()
        return result

    monkeypatch.setattr(live._engine.provider, "generate", revoke)

    async def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Revoked simulation executed a tool")

    monkeypatch.setattr(live._engine.tools, "execute", forbidden)
    with pytest.raises(RuntimeUnavailable):
        await live.turn(BOOK, confirmed_tool_calls=[approval])


async def test_model_timeout_and_cancellation(
    builder: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = Fixture(builder)
    agent = await f.create({**BODY, "execution_limits": {"turn_timeout_seconds": 1}})
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def block(**kwargs: Any) -> ModelResponse:
        started.set()
        try:
            await asyncio.sleep(30)
        finally:
            stopped.set()
        return ModelResponse(text="late")

    live = await f.open(agent)
    monkeypatch.setattr(live._engine.provider, "generate", block)
    with pytest.raises(EngineError, match="timed out"):
        await live.turn("hello")
    assert stopped.is_set()
    started.clear()
    stopped.clear()
    event = asyncio.Event()
    fresh = await f.open(agent)
    monkeypatch.setattr(fresh._engine.provider, "generate", block)
    task = asyncio.create_task(fresh.turn("hello", cancel_event=event))
    await asyncio.wait_for(started.wait(), 2)
    event.set()
    with pytest.raises(CancellationError):
        await task
    assert stopped.is_set() and not fresh._session.messages
    with pytest.raises(RuntimeUnavailable):
        await fresh.turn("hello")


async def test_failures_and_limits(
    builder: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pymongo import AsyncMongoClient

    from app.core.v8_target import LOCAL_URI

    f = Fixture(builder)
    agent = await f.create(
        {
            **BODY,
            "usage_limits": {"max_turns": 1},
            "execution_limits": {"max_context_chars": 50},
        }
    )
    live = await f.open(agent)
    with pytest.raises(EngineError, match="Invalid turn input"):
        await live.turn("x" * 51)
    assert (await live.turn("hello")).text
    with pytest.raises(RuntimeUnavailable):
        await live.turn("hello")

    async def fail(**kwargs: Any) -> ModelResponse:
        raise RuntimeError("private provider detail")

    fresh = await f.open(agent)
    monkeypatch.setattr(fresh._engine.provider, "generate", fail)
    with pytest.raises(RuntimeUnavailable) as caught:
        await fresh.turn("hello")
    assert "private" not in str(caught.value)
    connection: AsyncMongoClient[dict[str, object]] = AsyncMongoClient(
        LOCAL_URI, tz_aware=True
    )
    loader = PublishedAgentLoader(
        connection[f.db.name],
        local._local_settings(mongodb_enabled=False),
        f.policies,
    )
    try:
        session = await loader.open(f.token, f.org, agent)
    finally:
        await connection.close()
    with pytest.raises(RuntimeUnavailable):
        await session.turn("hello")
    with pytest.raises(RuntimeUnavailable):
        await loader.open(f.token, f.org, agent)
