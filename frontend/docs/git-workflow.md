# Git workflow

## Branches and reviews

- Keep work scoped to a feature or maintenance branch; do not develop directly on the protected default branch.
- Open a pull request for review and wait for required CI checks before merge.
- Do not switch branches, rewrite shared history, commit, or push without an explicit task request.

## Before a pull request

Run the frontend checks from the repository root:

```powershell
npm ci
npm run lint
npm run format:check
npm run typecheck
npm run test:unit
npm run build
npm run test:e2e
```

Review `git status` and the diff to ensure only intended frontend files are included. Never commit `.env.local`, credentials, database connection strings, generated build output, or Playwright artifacts.
