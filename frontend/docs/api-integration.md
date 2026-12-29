# API integration

The frontend calls the separately maintained FastAPI service. It must not access MongoDB Atlas, contain database credentials, or embed private API keys.

## Configuration

Copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_API_BASE_URL`, for example:

```text
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
```

This variable is public and is compiled into browser code. Changing it for a deployed frontend requires rebuilding the application. Use a server-only environment variable and a backend proxy for any future secret-bearing integration.

## Requests

Use `apiRequest<T>(path, options)` from `src/lib/api/client.ts` for HTTP requests. It joins relative paths to the configured base URL, defaults to a 10-second timeout, passes through caller cancellation, and throws `ApiError` for configuration, HTTP, invalid-response, network, timeout, and cancellation failures. HTTP errors include the status and parsed response body when available.

Treat API response data as untrusted. The generic type parameter describes the expected shape but does not validate it at runtime. Add endpoint functions and runtime validation within the owning feature when integrations are introduced.

Authentication uses the FastAPI passwordless OTP endpoints through Axios, with cookies enabled for session refresh and logout. The access token and CSRF value are held only in Redux memory; refresh cookies are managed by the browser. Registration verifies email and phone in sequence. Both registration and login consult `/auth/me`, and dashboard access is blocked unless `onboarding_status` is `completed`. This backend does not currently expose an onboarding-completion endpoint, so newly registered accounts remain at the pending-onboarding gate. Google sign-in is visible but not connected.

For local development on frontend port 3001, set backend `CORS_ORIGINS=["http://localhost:3001"]` and use `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1`. Keep both URLs on `localhost` so the backend's Secure, SameSite cookies work together in local browser development. Do not copy secrets into frontend environment variables. Channel setup, phone-number management, compliance guidance, broadcasts, templates, analytics, people, and content remain frontend previews; those operations are not backed by APIs yet.

## Development connectivity verification

In development, open `/dev/system-status` (also linked from the homepage) to check frontend runtime, API health, API liveness, and database connectivity. The browser makes each request directly through the shared `apiRequest` client, so network access and CORS are included in the result. Health response bodies are validated at runtime; endpoint failures are reported independently, and error messages shown in the UI are sanitized.

The status route returns 404 outside development. Database credentials, connection strings, and backend error details are never displayed. The page uses the configured `NEXT_PUBLIC_API_BASE_URL`; configure it in the ignored `.env.local` file as described above.
