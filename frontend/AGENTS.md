<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## OPV AI Connect frontend conventions

- This repository is the frontend only. Do not modify or connect directly to the FastAPI backend or MongoDB Atlas.
- Keep secrets out of source, browser bundles, and `NEXT_PUBLIC_*` variables.
- Do not add authentication, communication services, generated business data, or final marketing/dashboard designs without an explicit task.
- Follow the architecture and workflows in `docs/architecture.md`, `docs/development.md`, `docs/api-integration.md`, and `docs/git-workflow.md`.
- Preserve TypeScript strictness, accessible semantic markup, responsive behavior, and reduced-motion support.
- Run relevant lint, formatting, type, test, and build checks for code changes.
