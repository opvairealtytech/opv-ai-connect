# OPV AI Connect Backend

OPV AI Connect is a multi-tenant communication platform under development at
OPV AI REALTY TECH PVT LTD. The FastAPI backend provides application health
checks, optional MongoDB Atlas connectivity, and an opt-in passwordless
authentication API. Authentication requires schema version 6, a configured
delivery-encryption key, a running delivery worker and configured email and SMS
providers before it can be enabled.

The GitHub repository is `opv-ai-connect/opv-ai-connect-backend`. The Windows
workspace layout is `OPV-AI-Connect-Platform\opv-ai-connect-backend`.

Follow [Windows setup and checks](docs/development.md), then start the API
from the repository root in a safe, health-only mode with:

```powershell
$env:MONGODB_ENABLED = "false"
$env:AUTH_ENABLED = "false"
.\.venv\Scripts\python.exe -m app.main
```

This keeps local startup from connecting to configured databases or enabling
OTP authentication. See the development guide before enabling either feature.
Open [Swagger](http://127.0.0.1:8000/docs) or [ReDoc](http://127.0.0.1:8000/redoc).

- [Architecture and tenant isolation](docs/architecture.md)
- [MongoDB configuration and lifecycle](docs/database.md)
- [Database models](docs/database-models.md)
- [Database indexes and initialization](docs/database-indexes.md)
- [Multi-tenancy controls](docs/multi-tenancy.md)
- [API and frontend conventions](docs/api-conventions.md)
- [Passwordless authentication architecture and API contract](docs/authentication.md)
- [Resend transactional email](docs/transactional-email.md)
- [Isolated secure communication pilot](docs/communication-pilot.md)
- [Git workflow](docs/git-workflow.md)
