# OPV AI Connect Frontend

Landing page and dashboard frontend for OPV AI Connect, a multi-tenant communications SaaS platform by OPV AI REALTY TECH PVT LTD. The backend is maintained separately with FastAPI; frontend code never connects directly to MongoDB.

## Requirements

- Node.js 24 or 26 LTS (Next.js requires Node.js 20.9 or newer)
- npm 10 or newer

The repository was initialized and checked with Node.js 26.15.0 and npm 11.21.3.

## Local development

```powershell
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) to view the OPV AI Connect experience. Login and registration use backend passwordless OTP authentication over email or phone. Registration verifies both channels; dashboard access remains blocked until the backend reports `onboarding_status=completed`. Google sign-in is shown as a disabled coming-soon option. Dashboard channel, analytics, broadcast, and contact data remain frontend previews until corresponding backend APIs are available.

Set `NEXT_PUBLIC_API_BASE_URL` in `.env.local` to the FastAPI base URL. The example points to `http://localhost:8000/api/v1`; configure backend `CORS_ORIGINS` for the frontend origin. Keep the frontend and API on `localhost` so secure same-site session cookies work in local development. Do not put credentials, private API keys, or database connection strings in `NEXT_PUBLIC_*` variables. Backend auth must be enabled and configured with its database and OTP delivery providers before sign-in can be used.

## Quality checks

```powershell
npm run lint
npm run format:check
npm run typecheck
npm run test:unit
npm run build
npm run test:e2e
```

The Playwright smoke test uses the production server, so run the build before `test:e2e`.

## Project guidance

- [Architecture](./docs/architecture.md)
- [Development](./docs/development.md)
- [API integration](./docs/api-integration.md)
- [Git workflow](./docs/git-workflow.md)
- [Agent instructions](./AGENTS.md)
