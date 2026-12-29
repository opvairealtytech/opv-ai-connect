# API conventions

Keep compatible additions under /api/v1. Introduce a new version for breaking
changes and coordinate migration with the separate frontend repository.

GET /api/v1/health returns {"status":"ok"}.
GET /api/v1/health/live returns {"status":"alive"}.
Both verify HTTP service availability only. Neither checks external dependencies.
GET /api/v1/health/database reports database readiness. It returns
`{"status":"connected"}` with HTTP 200 after a bounded ping, or HTTP 503 with
`{"status":"unavailable"}` when enabled but not reachable and
`{"status":"disabled"}` when MongoDB is disabled. It never returns connection
details. See [MongoDB setup](database.md).

Configure the frontend API base URL separately from its browser origin.
Allow the exact frontend origin in CORS_ORIGINS. Credentialed CORS permits
GET, POST, PATCH, DELETE and OPTIONS for approved origins. The middleware
accepts Authorization, Content-Type, X-CSRF-Token and Idempotency-Key.
Successful preflight does not imply a route exists or authorize an action.
See the [G2 browser contract](g1-frontend-integration.md) and
[OpenAPI export](openapi-g2.json) for implemented methods and cookie requirements.

Read X-Request-ID from application responses for support. The server generates a fresh
ID even when the client sends one. Application errors use this JSON shape.

```json
{"error":{"status":404,"message":"Not Found","request_id":"..."}}
```

Use the HTTP status for control flow. Validation returns 422 and unexpected
failures return 500. Never send secrets in URLs. Development and testing
expose /docs, /redoc and /openapi.json.
