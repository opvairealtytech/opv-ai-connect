# Git workflow

Check git status -sb before editing. Keep one change per feature/<topic> or
fix/<topic> branch. Phase 1 uses feature/backend-foundation. Run the documented
checks and inspect git diff plus untracked files. Include the example configuration
and dependency lock when relevant. Exclude local settings, keys and caches.

Open a pull request against the agreed integration branch. Describe behavior,
verification and limitations. CI runs for pull requests and pushes to main,
develop, feature/** and fix/**. Resolve review findings before merging.
