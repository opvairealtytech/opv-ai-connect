# Architecture

OPV AI Connect runs as a single FastAPI process with separate domain packages.
app/main.py assembles the application. FastAPI lifespan owns a single optional
PyMongo AsyncMongoClient and its connection pool for the application process.
The client is created and pinged at startup when MongoDB is enabled, then
closed at shutdown. It is not created at import time or per request.

- app/core owns configuration, request logging and error responses.
- app/api mounts the current version. app/api/v1 contains HTTP contracts.
- app/modules owns domain models, schemas and asynchronous repositories.
- app/db owns MongoDB client lifecycle, shared BSON types, tenant context and
  explicit schema/index initialization.
- app/integrations will isolate external provider clients.
- app/workers reserves background execution. app/shared is for reusable primitives.
- tests/unit checks configuration. tests/integration exercises the ASGI app.
- scripts contains local operational checks. .github/workflows runs CI.

The development database is `opv_ai_connect_dev`. MongoDB is disabled by
default. If enabled but unreachable, application startup continues in a
degraded state: application health and liveness remain available, while the
database readiness endpoint reports HTTP 503. Each readiness check performs
a real ping bounded by the configured server-selection timeout.

The foundational users, organizations, memberships, roles and audit log
collections are defined by typed models and repositories. Startup does not
create or modify collections or indexes. Schema initialization is versioned,
idempotent and explicitly operator-invoked; it never drops collections or
indexes. See [database models](database-models.md),
[indexes and initialization](database-indexes.md), and
[multi-tenant isolation](multi-tenancy.md).

## Before storing tenant data

Authenticate the caller, verify organization membership and authorize each
action before exposing repository operations through HTTP. Derive
`OrganizationContext` only from verified identity; never from request-supplied
organization fields. Repository queries and writes scope tenant data by
organization, and role references are checked against the same organization.
Authentication, authorization, and cross-tenant endpoint testing remain future
work.
