import json
from collections.abc import Iterator
from unittest.mock import Mock
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.dependencies import get_database
from app.main import create_app
from app.modules.auth.dependencies import get_auth_service
from tests.unit.test_auth_runtime import FakeDatabase

ORIGIN = "http://localhost:5173"


@pytest.fixture
def client() -> Iterator[TestClient]:
    api = create_app(
        Settings(
            _env_file=None,
            environment="testing",
            cors_origins=(ORIGIN,),
            mongodb_enabled=False,
        )
    )
    with TestClient(api) as client:
        yield client


@pytest.mark.parametrize(("suffix", "status"), [("", "ok"), ("/live", "alive")])
def test_health(client: TestClient, suffix: str, status: str) -> None:
    response = client.get("/api/v1/health" + suffix)
    assert response.status_code == 200
    assert response.json() == {"status": status}


def test_malformed_registration_email_is_rejected_before_storage() -> None:
    api = create_app(
        Settings(
            _env_file=None,
            environment="testing",
            auth_enabled=True,
            cors_origins=(ORIGIN,),
            mongodb_enabled=False,
            auth_jwt_secret="j" * 32,
            auth_otp_secret="o" * 32,
            auth_delivery_encryption_key=Fernet.generate_key().decode("ascii"),
            auth_email_provider="mock",
            auth_sms_provider="mock",
        )
    )
    api.dependency_overrides[get_database] = lambda: FakeDatabase()
    with TestClient(api) as test_client:
        response = test_client.post(
            "/api/v1/auth/register/request-otp",
            json={
                "email": "customer@@example.org",
                "first_name": "Casey",
                "last_name": "Customer",
                "country_code": "GB",
                "company_website": "https://example.org",
                "phone_number": "+447911123456",
                "marketing_consent": False,
                "terms_accepted": True,
            },
        )
    assert response.status_code == 422


def test_startup_and_schema(client: TestClient) -> None:
    assert client.get("/docs").status_code == client.get("/redoc").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/api/v1/health",
        "/api/v1/health/live",
        "/api/v1/health/database",
        "/api/v1/auth/register/request-otp",
        "/api/v1/auth/register/verify-otp",
        "/api/v1/auth/login/request-otp",
        "/api/v1/auth/login/verify-otp",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
    }.issubset(paths)


def test_default_branding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_NAME", raising=False)
    settings = Settings(_env_file=None, environment="testing", mongodb_enabled=False)
    api = create_app(settings)
    assert api.state.logger.name == "opv_ai_connect.requests"
    with TestClient(api) as client:
        info = client.get("/openapi.json").json()["info"]
        assert info["title"] == "OPV AI Connect"
        assert info["description"] == (
            "Health checks and opt-in passwordless authentication for the "
            "OPV AI Connect API."
        )
        assert "OPV AI Connect - Swagger UI" in client.get("/docs").text
        assert "OPV AI Connect - ReDoc" in client.get("/redoc").text


def test_production() -> None:
    with TestClient(
        create_app(
            Settings(
                _env_file=None,
                environment="production",
                debug=False,
                mongodb_enabled=False,
            )
        )
    ) as c:
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404


@pytest.mark.parametrize("origin", [ORIGIN, "https://unknown.test"])
def test_cors(client: TestClient, origin: str) -> None:
    headers = {"Origin": origin}
    response = client.get("/api/v1/health", headers=headers)
    assert response.headers.get("access-control-allow-origin") == (
        ORIGIN if origin == ORIGIN else None
    )
    headers["Access-Control-Request-Method"] = "GET"
    preflight = client.options("/api/v1/health", headers=headers)
    assert preflight.status_code == (200 if origin == ORIGIN else 400)
    if origin == ORIGIN:
        assert preflight.headers["access-control-allow-methods"]


def test_auth_cors_allows_credentialed_post_and_csrf_header(
    client: TestClient,
) -> None:
    response = client.options(
        "/api/v1/auth/refresh",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "x-csrf-token" in response.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize("origin", [ORIGIN, "https://untrusted.invalid"])
def test_agent_put_cors_preflight(client: TestClient, origin: str) -> None:
    response = client.options(
        "/api/v1/organizations/507f1f77bcf86cd799439011/agents/507f1f77bcf86cd799439012",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    if origin == ORIGIN:
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert response.headers["access-control-allow-credentials"] == "true"
        assert "PUT" in response.headers["access-control-allow-methods"]
        assert "authorization" in (
            response.headers["access-control-allow-headers"].lower()
        )
    else:
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_login_request_has_uniform_public_response_contract() -> None:
    api = create_app(
        Settings(
            _env_file=None,
            environment="testing",
            mongodb_enabled=False,
        )
    )
    challenge_ids = iter(("a" * 32, "b" * 32, "c" * 32, "d" * 32))

    class StubAuthService:
        async def request_login(self, *_args: object, **_kwargs: object) -> str:
            return next(challenge_ids)

    api.dependency_overrides[get_auth_service] = lambda: StubAuthService()
    payloads = (
        {"channel": "email", "email": "registered@example.org"},
        {"channel": "email", "email": "unknown@example.org"},
        {"channel": "email", "email": "disabled@example.org"},
        {"channel": "email", "email": "unverified@example.org"},
    )
    with TestClient(api) as client:
        responses = [
            client.post("/api/v1/auth/login/request-otp", json=payload)
            for payload in payloads
        ]

    assert {response.status_code for response in responses} == {202}
    assert {len(response.content) for response in responses} == {
        len(responses[0].content)
    }
    assert {response.headers["content-length"] for response in responses} == {
        responses[0].headers["content-length"]
    }
    assert all(
        set(response.json()) == {"status", "challenge_id"}
        and response.json()["status"] == "accepted"
        and len(response.json()["challenge_id"]) == 32
        and "set-cookie" not in response.headers
        for response in responses
    )


@pytest.mark.parametrize("origin", [ORIGIN, "https://untrusted.invalid"])
def test_create_preflight(client: TestClient, origin: str) -> None:
    response = client.options(
        "/api/v1/organizations",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": (
                "authorization,content-type,idempotency-key"
            ),
        },
    )
    if origin == ORIGIN:
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        assert (
            "idempotency-key"
            in response.headers["access-control-allow-headers"].lower()
        )
    else:
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_unknown_route(client: TestClient) -> None:
    response = client.get("/missing", headers={"X-Request-ID": "untrusted"})
    rid = response.headers["x-request-id"]
    assert UUID(rid).version == 4
    assert client.get("/missing").headers["x-request-id"] != rid
    assert response.status_code == 404
    assert response.json() == {
        "error": {"status": 404, "message": "Not Found", "request_id": rid}
    }


def test_errors_and_logs() -> None:
    api = create_app(
        Settings(
            _env_file=None,
            environment="testing",
            mongodb_enabled=False,
        )
    )
    logger = Mock()
    api.state.logger = logger

    @api.post("/probe")
    async def probe(payload: dict[str, int]) -> None:
        raise RuntimeError("sensitive")

    with TestClient(api) as client:
        for value, status in [("sensitive", 422), (1, 500)]:
            response = client.post(
                "/probe?token=sensitive",
                json={"otp": value},
                headers={"Authorization": "sensitive"},
            )
            assert response.status_code == status
            error = response.json()["error"]
            assert error["status"] == status
            assert "sensitive" not in response.text
            record = json.loads(logger.log.call_args.args[1])
            assert record["duration_ms"] >= 0
            assert (
                record["request_id"]
                == error["request_id"]
                == response.headers["x-request-id"]
            )
    assert "sensitive" not in str(logger.mock_calls)


def test_g2_browser_contract(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for name in ("csrf", "refresh", "logout"):
        operation = paths[f"/api/v1/auth/{name}"]["post"]
        required = {p["name"] for p in operation["parameters"] if p["required"]}
        assert {"opv_refresh", "opv_csrf", "Origin"} <= required
        assert ("X-CSRF-Token" in required) == (name != "csrf")
        errors = operation["responses"]["422"]["content"]["application/json"]
        assert errors["schema"]["$ref"] == "#/components/schemas/ErrorResponse"
    assert (
        "409" in paths["/api/v1/organizations/{organization_id}"]["patch"]["responses"]
    )
