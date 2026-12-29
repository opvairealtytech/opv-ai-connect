# Architecture

## Runtime boundaries

This repository contains only the Next.js frontend. The separately maintained FastAPI service owns authentication, authorization, tenant isolation, data access, and all MongoDB Atlas communication. Frontend code must never connect to MongoDB or treat client-side tenant selection as authorization.

## Application structure

- `src/app/`: App Router routes, root layout, global styles, loading UI, and error boundary. The root route serves the landing page; `(auth)` contains login and registration; `(dashboard)` contains the protected dashboard.
- `src/components/`: reusable UI primitives, shared components, and layout components. Shared UI should remain server-renderable unless interaction requires a client component.
- `src/features/`: domain-focused modules for the landing page, backend-connected auth, and dashboard previews, with organizations, contacts, communication channels, campaigns, analytics, billing, and settings planned for later integration.
- `src/lib/api/`: centralized typed HTTP client and API errors.
- `src/lib/redux/`: typed Redux Toolkit store, in-memory auth/session state, and the root provider.
- `src/lib/config/`: runtime configuration access.
- `src/lib/utils/`: shared pure utilities.
- `src/hooks/`, `src/providers/`, `src/types/`, `src/constants/`, and `src/styles/`: shared application concerns, including semantic design tokens in `src/styles/tokens.css`.
- `public/`: static images, icons, fonts, videos, and models.
- `tests/unit/` and `tests/e2e/`: Vitest/React Testing Library and Playwright coverage.
- `docs/`: maintained architecture, development, API, and Git guidance.

The root route composes the public landing page from `src/features/landing-page/`. Login and registration use the FastAPI passwordless OTP endpoints through a credentialed Axios client. The access token and CSRF value remain in Redux memory; refresh cookies are browser-managed. Shared session gates restore sessions through CSRF bootstrap, refresh, and `/auth/me`. The dashboard is rendered only when `/auth/me` reports `onboarding_status=completed`; newly verified registrations remain at the pending-onboarding gate because this backend has no onboarding-completion endpoint. The dashboard provides an overview, a five-channel directory and setup guides (SMS, WhatsApp, email, AI agents, and cloud telephone), phone-number and request empty states, compliance preparation cards, broadcast and template previews, analysis placeholders, and simple guide/tools/people/content sections. These features remain previews and do not connect providers, purchase numbers, create broadcasts, or send messages. Google sign-in is visible but not connected.

## Dependency direction

Route modules compose features and shared components. Feature modules may use shared UI and API clients. Auth API contracts and error parsing live in the auth feature; keep browser-only cookie and Redux session behavior out of server components.

## API boundary

`apiRequest<T>` reads `NEXT_PUBLIC_API_BASE_URL`, applies a request timeout, supports caller cancellation, and reports HTTP, network, configuration, invalid-response, timeout, and cancellation errors as `ApiError`. Authentication calls use Axios with browser credentials enabled and runtime-validate token and current-user responses. The backend remains responsible for authorization and tenant isolation on every protected request.
