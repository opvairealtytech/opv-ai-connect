"""Agent Builder over ASGI with real sessions, RBAC and disposable MongoDB."""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from bson import ObjectId

from app.core.v8_target import LOCAL_URI
from app.db.base import utc_now
from app.db.dependencies import get_database
from app.db.migration_v9 import SCHEMA_KEY, V9_COLLECTIONS, migrate_v9
from app.main import create_app
from app.modules.auth.service import AuthService
from app.modules.memberships.models import MembershipDocument, MembershipStatus
from app.modules.users.models import OnboardingStatus, UserDocument, UserStatus
from tests.integration import test_local_replica_set as local

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.local_rs,
    pytest.mark.skipif(
        not local.RUN_LOCAL_RS, reason="Requires opt-in disposable local replica set"
    ),
]


@pytest.fixture(scope="module", autouse=True)
def require_direct_loopback() -> None:
    if local.LOCAL_RS_URI != LOCAL_URI:
        pytest.fail("H2 requires the pinned direct loopback rs0 URI.")


rs_db = local.rs_db

BODY = {
    "name": "Desk",
    "template": "receptionist",
    "purpose": "inbound_reception",
    "system_instructions": "Answer approved questions.",
    "model_profile_ref": "mock/desk",
}
KEY = {"Idempotency-Key": "h2-test"}
BASE = "/api/v1/organizations"


@pytest_asyncio.fixture
async def api(rs_db: Any) -> AsyncIterator[Any]:
    assert rs_db.name.startswith("opv_local_rs_test_")
    assert (await rs_db.opv_schema_versions.find_one({"_id": SCHEMA_KEY}))[
        "version"
    ] == 8
    settings = local._local_settings(mongodb_enabled=False)
    app = create_app(settings)
    app.dependency_overrides[get_database] = lambda: rs_db
    service = AuthService(
        rs_db,
        settings,
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.h2"),
    )
    user, _, _ = await local._seed_user_and_session(rs_db, service)
    tokens = await service._create_session(user)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="https://test",
        headers={"Authorization": "Bearer " + tokens.access_token},
    ) as client:
        response = await client.post(
            BASE, json={"name": "Local H2", "slug": "local-h2"}
        )
        assert response.status_code == 201
        org = response.json()["id"]
        yield client, f"{BASE}/{org}/agents", rs_db, ObjectId(org)


@pytest_asyncio.fixture
async def builder(api: Any) -> Any:
    db = api[2]
    await migrate_v9(db, confirm_target=db.name)
    assert (await db.opv_schema_versions.find_one({"_id": SCHEMA_KEY}))["version"] == 9
    return api


async def create(client: Any, root: str) -> str:
    response = await client.post(root, json=BODY, headers=KEY)
    assert response.status_code == 201
    assert response.json()["revision"] == 1
    return root + "/" + str(response.json()["id"])


def operations(
    root: str, path: str, version: str, revision: int = 1
) -> list[tuple[str, str, Any]]:
    return [
        ("POST", root, BODY),
        ("GET", root, None),
        ("GET", path, None),
        ("PUT", path, {"revision": revision, "data": BODY}),
        ("POST", f"{path}/publish?revision={revision}", None),
        ("GET", path + "/versions", None),
        ("GET", path + "/versions/" + version, None),
        ("POST", f"{path}/restore?revision={revision}&version_id={version}", None),
        ("POST", f"{path}/archive?revision={revision}", None),
    ]


async def test_missing_v9(api: Any) -> None:
    client, root, db, _ = api
    before = set(await db.list_collection_names())
    assert not before.intersection(V9_COLLECTIONS)
    for method, url, body in operations(
        root, root + "/" + str(ObjectId()), str(ObjectId())
    ):
        assert (await client.request(method, url, json=body)).status_code == 503
    assert set(await db.list_collection_names()) == before
    assert not await db.audit_logs.find_one({"action": {"$regex": "^agent[.]"}})
    await migrate_v9(db, confirm_target=db.name)
    # Simulate incomplete provisioning on this disposable database only.
    await db.agent_create_requests.rename("incomplete_create_requests")
    assert (await client.post(root, json=BODY, headers=KEY)).status_code == 503
    assert "agent_create_requests" not in await db.list_collection_names()
    assert await db.agent_definitions.count_documents({}) == 0


async def test_lifecycle(builder: Any) -> None:
    client, root, db, org = builder
    path = await create(client, root)
    agent_id = ObjectId(path.split("/")[-1])
    initial = (await client.get(path)).json()
    assert initial["organization_id"] == str(org)
    assert (await client.get(root)).json() == [initial]
    assert (await client.get(root + "?offset=1")).json() == []
    assert (await client.get(root + "?limit=101")).status_code == 422
    assert (
        await client.put(
            path, json={"revision": 1, "data": {**BODY, "personality": "Brief"}}
        )
    ).status_code == 200
    first = await client.post(path + "/publish?revision=2", headers=KEY)
    assert first.status_code == 200
    v1 = first.json()
    assert v1["ordinal"] == 1 and v1["configuration"]["personality"] == "Brief"
    snap = await db.agent_versions.find_one({"_id": ObjectId(v1["id"])})
    assert snap["agent_id"] == agent_id and snap["organization_id"] == org
    updated = await client.put(
        path, json={"revision": 3, "data": {**BODY, "personality": "Warm"}}
    )
    assert updated.status_code == 200 and updated.json()["revision"] == 4
    assert await db.agent_versions.find_one({"_id": snap["_id"]}) == snap
    second = await client.post(path + "/publish?revision=4")
    assert second.status_code == 200
    v2 = second.json()
    assert v2["ordinal"] == 2 and v2["configuration"]["personality"] == "Warm"
    assert (await client.get(path + "/versions")).json() == [v2, v1]
    assert (await client.get(path + "/versions?limit=1&offset=1")).json() == [v1]
    for version in [v1, v2]:
        assert (await client.get(path + "/versions/" + version["id"])).json() == version
    assert (await client.post(path + "/publish?revision=2", headers=KEY)).json() == v1
    assert (await client.post(path + "/publish?revision=5")).status_code == 409
    restore = await client.post(path + "/restore?revision=5&version_id=" + v1["id"])
    assert restore.status_code == 200
    assert restore.json()["draft"] == v1["configuration"]
    assert restore.json()["current_version_id"] == v2["id"]
    assert (await client.post(path + "/publish?revision=6")).json() == v1
    assert await db.agent_versions.count_documents({}) == 2
    assert await db.agent_versions.find_one({"_id": snap["_id"]}) == snap
    archived = await client.post(path + "/archive?revision=7")
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    saved = await db.agent_definitions.find_one({"_id": agent_id})
    assert saved["status"] == "archived" and saved["revision"] == 8
    assert (
        saved["current_version_id"] == snap["_id"]
        and saved["draft"] == snap["configuration"]
    )
    for method, url, body in operations(root, path, v1["id"], 8)[2:]:
        assert (await client.request(method, url, json=body)).status_code == (
            200 if method == "GET" else 409
        )
    assert await db.agent_definitions.find_one({"_id": agent_id}) == saved
    assert await db.agent_versions.count_documents({}) == 2


@pytest.mark.parametrize("publish", [False, True])
async def test_required_audit_rollback(builder: Any, publish: bool) -> None:
    client, root, db, org = builder
    path = await create(client, root) if publish else root
    before = await db.agent_definitions.find_one({"organization_id": org})
    # A real server-side write rejection, preserving the existing validator.
    metadata = [
        row async for row in await db.list_collections() if row["name"] == "audit_logs"
    ][0]
    action = "agent.published" if publish else "agent.created"
    await db.command(
        "collMod",
        "audit_logs",
        validator={
            "$and": [metadata["options"]["validator"], {"action": {"$ne": action}}]
        },
    )
    result = (
        await client.post(path + "/publish?revision=1", headers=KEY)
        if publish
        else await client.post(root, json=BODY, headers=KEY)
    )
    assert result.status_code == 503
    assert await db.agent_definitions.find_one({"organization_id": org}) == before
    assert await db.agent_create_requests.count_documents({}) == int(publish)
    assert not await db.agent_publish_requests.find_one({})
    assert not await db.agent_versions.find_one({})
    assert not await db.audit_logs.find_one({"action": action})


async def test_create_replay_and_conflicts(builder: Any) -> None:
    client, root, db, org = builder
    responses = await asyncio.gather(
        *(client.post(root, json=BODY, headers=KEY) for _ in range(4))
    )
    assert [r.status_code for r in responses] == [201] * 4
    assert all(r.json() == responses[0].json() for r in responses)
    assert (
        await client.post(root, json={**BODY, "name": "Other"}, headers=KEY)
    ).status_code == 409
    assert (await client.post(root, json=BODY)).status_code == 409
    assert await db.agent_definitions.count_documents({}) == 1
    assert await db.agent_create_requests.count_documents({}) == 1
    replay = await db.agent_create_requests.find_one({"organization_id": org})
    assert str(replay["agent_id"]) == responses[0].json()["id"]
    audit = await db.audit_logs.find({"action": "agent.created"}).to_list()
    assert len(audit) == 1 and audit[0]["actor_user_id"] == replay["actor_user_id"]
    assert audit[0]["request_id"] in {r.headers["x-request-id"] for r in responses}
    other = await client.post(root, json={**BODY, "name": "Other"})
    assert other.status_code == 201
    assert (
        await client.put(
            root + "/" + other.json()["id"], json={"revision": 1, "data": BODY}
        )
    ).status_code == 409
    assert await db.agent_definitions.count_documents({}) == 2
    assert await db.agent_create_requests.count_documents({}) == 1
    assert await db.audit_logs.count_documents({"action": "agent.created"}) == 2


@pytest.mark.parametrize(
    "race", ["identical", "different", "archive", "unkeyed", "conflicting"]
)
async def test_publish_race(builder: Any, race: str) -> None:
    client, root, db, _ = builder
    path = await create(client, root)
    url = path + "/publish?revision=1"
    headers = {} if race == "unkeyed" else KEY
    other = path + "/archive?revision=1" if race == "archive" else url
    if race == "conflicting":
        other = path + "/publish?revision=2"
    second = {"Idempotency-Key": "other"} if race == "different" else headers
    left, right = await asyncio.gather(
        client.post(url, headers=headers), client.post(other, headers=second)
    )
    if race == "identical":
        assert left.status_code == right.status_code == 200
        assert left.json() == right.json()
    else:
        assert sorted([left.status_code, right.status_code]) == [200, 409]
    document = await db.agent_definitions.find_one({})
    assert document["revision"] == 2
    archived = race == "archive" and right.status_code == 200
    assert document["status"] == ("archived" if archived else "active")
    assert await db.agent_versions.count_documents({}) == int(not archived)
    assert await db.agent_publish_requests.count_documents({}) == int(
        not archived and race != "unkeyed"
    )
    assert await db.audit_logs.count_documents({"action": "agent.published"}) == int(
        not archived
    )
    if archived:
        assert document["current_version_id"] is None
    else:
        version = await db.agent_versions.find_one(
            {"_id": document["current_version_id"]}
        )
        assert version["ordinal"] == 1
        assert version["agent_id"] == document["_id"]
        assert (
            str(version["_id"])
            == (left if left.status_code == 200 else right).json()["id"]
        )
    assert (await client.post(url)).status_code == 409
    assert (
        await client.put(path, json={"revision": 1, "data": BODY})
    ).status_code == 409
    assert (await client.post(path + "/archive?revision=1")).status_code == 409


async def test_publication_retry_and_ordinals(builder: Any) -> None:
    client, root, db, _ = builder
    path = await create(client, root)
    first = await client.post(path + "/publish?revision=1", headers=KEY)
    assert first.status_code == 200
    assert (
        await client.put(
            path, json={"revision": 2, "data": {**BODY, "purpose": "custom"}}
        )
    ).status_code == 200
    assert (
        await client.post(path + "/publish?revision=3", headers=KEY)
    ).status_code == 409
    assert (
        await client.post(path + "/publish?revision=1", headers=KEY)
    ).json() == first.json()
    assert await db.agent_versions.count_documents({}) == 1
    assert (await client.post(path + "/publish?revision=3")).status_code == 200
    assert (
        await client.post(path + "/restore?revision=4&version_id=" + first.json()["id"])
    ).status_code == 200
    assert (await client.post(path + "/publish?revision=5")).json() == first.json()
    assert (
        await client.put(path, json={"revision": 6, "data": {**BODY, "name": "New"}})
    ).status_code == 200
    assert (await client.post(path + "/publish?revision=7")).json()["ordinal"] == 3
    index = (await db.agent_versions.index_information())[
        "agent_versions_org_agent_ordinal_uq"
    ]
    assert index["unique"] and index["key"] == [
        ("organization_id", 1),
        ("agent_id", 1),
        ("ordinal", 1),
    ]
    assert sorted(await db.agent_versions.distinct("ordinal")) == [1, 2, 3]
    assert await db.audit_logs.count_documents({"action": "agent.published"}) == 4


async def test_tenant_and_input_boundaries(builder: Any) -> None:
    client, root, db, _ = builder
    path = await create(client, root)
    version = (await client.post(path + "/publish?revision=1", headers=KEY)).json()[
        "id"
    ]
    second = await client.post(
        BASE, json={"name": "Other tenant", "slug": "other-tenant"}
    )
    assert second.status_code == 201
    other = BASE + "/" + second.json()["id"] + "/agents"
    foreign = other + "/" + path.split("/")[-1]
    assert (await client.get(other)).json() == []
    for method, url, body in operations(other, foreign, version, 2)[2:]:
        assert (await client.request(method, url, json=body)).status_code == 404
    sibling = await create(client, other)
    assert (await client.get(sibling + "/versions/" + version)).status_code == 404
    assert (
        await client.post(sibling + "/restore?revision=1&version_id=" + version)
    ).status_code == 404
    tenant = {"organization_id": second.json()["id"]}
    for field in (tenant, {"purpose": "unsupported"}, {"status": "active"}):
        assert (await client.post(root, json={**BODY, **field})).status_code == 422
    for data in (
        {"revision": 2, "data": BODY, **tenant},
        {"revision": 2, "data": {**BODY, **tenant}},
    ):
        assert (await client.put(path, json=data)).status_code == 422
    assert await db.agent_versions.count_documents({}) == 1
    assert await db.agent_definitions.count_documents({}) == 2
    assert (await client.get(sibling)).json()["revision"] == 1
    client.headers.pop("Authorization")
    for method, url, body in operations(root, path, version, 2):
        assert (await client.request(method, url, json=body)).status_code == 401


async def test_role_and_membership_changes(builder: Any) -> None:
    client, root, db, org = builder
    path = await create(client, root)
    version = (await client.post(path + "/publish?revision=1", headers=KEY)).json()[
        "id"
    ]
    calls = operations(root, path, version, 2)
    owner = {"Authorization": client.headers["Authorization"]}
    user = UserDocument(
        email="member@example.org",
        normalized_email="member@example.org",
        full_name="Test Member",
        email_verified_at=utc_now(),
        status=UserStatus.ACTIVE,
        onboarding_status=OnboardingStatus.COMPLETED,
    )
    await db.users.insert_one(user.to_bson())
    service = AuthService(
        db,
        local._local_settings(mongodb_enabled=False),
        email_provider=None,
        sms_provider=None,
        logger=logging.getLogger("test.member"),
    )
    tokens = await service._create_session(user)
    client.headers["Authorization"] = "Bearer " + tokens.access_token
    assert (await client.get(root)).status_code == 403
    roles = {r["name"]: r["_id"] async for r in db.roles.find({"organization_id": org})}
    member = MembershipDocument(
        organization_id=org,
        user_id=user.id,
        role_id=roles["Viewer"],
        status=MembershipStatus.ACTIVE,
        joined_at=utc_now(),
    )
    await db.memberships.insert_one(member.to_bson())
    member_url = f"{BASE}/{org}/members/{member.id}"

    async def set_role(role: str) -> None:
        response = await client.patch(
            member_url, json={"role_id": str(roles[role])}, headers=owner
        )
        assert response.status_code == 200

    for role in ("Viewer", "Agent", "Manager"):
        if role != "Viewer":
            await set_role(role)
        for method, url, body in calls:
            result = await client.request(method, url, json=body, headers=KEY)
            assert result.status_code == (200 if method == "GET" else 403)
    # Even a Manager with organization.update cannot restore, publish or archive.
    await db.roles.update_one(
        {"_id": roles["Manager"]}, {"$addToSet": {"permissions": "organization.update"}}
    )
    for i in (4, 7, 8):
        assert (await client.post(calls[i][1])).status_code == 403
    assert (
        await client.put(path, json={"revision": 2, "data": {**BODY, "name": "Edited"}})
    ).status_code == 200
    await set_role("Administrator")
    assert (await client.post(path + "/publish?revision=3")).status_code == 200
    assert (
        await client.post(path + "/restore?revision=4&version_id=" + version)
    ).status_code == 200
    assert (await client.post(path + "/archive?revision=5")).status_code == 200
    unchanged = await db.agent_definitions.find_one({})
    for operation in ("suspend", "remove"):
        assert (
            await client.post(member_url + "/" + operation, headers=owner)
        ).status_code == 200
        for method, url, body in calls:
            assert (
                await client.request(method, url, json=body, headers=KEY)
            ).status_code == 403
    assert await db.agent_definitions.find_one({}) == unchanged
    assert await db.agent_versions.count_documents({}) == 2
