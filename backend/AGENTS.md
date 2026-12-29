# OPV AI Connect backend contributor instructions

Read README.md and docs before editing. Check the current branch and preserve
unrelated changes. Use Python 3.13 in .venv and the pinned requirements.lock.
Keep configuration in app/core and versioned HTTP contracts in app/api.
Add focused tests and run the checks in docs/development.md.
Keep secrets, identifiers from request inputs and raw payloads out of logs.
Do not introduce tenant data access without the controls in docs/architecture.md.
Keep frontend and provider work separate. Never commit or push without authorization.
