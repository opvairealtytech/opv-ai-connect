# Development

## Setup

Use an active Node.js LTS release supported by Next.js (Node 24 or 26) and npm 10+. Install from the committed lockfile and configure the local API URL:

```powershell
npm ci
Copy-Item .env.example .env.local
npm run dev
```

The local API base URL is `http://localhost:8000/api/v1`. Configure backend `CORS_ORIGINS` to include the frontend origin (`http://localhost:3000` or `http://localhost:3001`). `.env.local` is ignored by Git. `NEXT_PUBLIC_*` values are embedded in browser code and must contain no secrets.

## Checks

Run `npm run lint`, `npm run format:check`, `npm run typecheck`, and `npm run test:unit` while developing. `npm run build` validates the production build. `npm run test:e2e` runs Chromium against the production server and therefore requires a successful build first. Playwright browser binaries can be installed with `npx playwright install chromium`.

CI runs the same checks in that order and builds before browser smoke tests.

## Frontend conventions

- Use semantic HTML, visible keyboard focus, descriptive accessible names, and responsive layouts.
- Respect reduced-motion preferences. Use Motion for localized interactions and GSAP/ScrollTrigger for scoped timelines when the interaction warrants it.
- Keep route-specific UI with its route or feature. Share components only when there is an actual reuse need.
- Report API failures with typed errors; do not silently replace failures with success-shaped data.
- Login and registration use backend OTP verification; access tokens remain in memory and browser cookies support session refresh. Dashboard access requires backend onboarding status `completed`. Channel setup and dashboard data remain previews until their backend APIs are implemented.
