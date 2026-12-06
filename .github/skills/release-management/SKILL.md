---
name: release-management
description: "Use when preparing a Mobofirm release, choosing a SemVer bump, updating CHANGELOG.md, validating version metadata, creating a release tag, or operating the GitHub release workflow."
---
# Mobofirm Release Management

Use the canonical version in `pyproject.toml`; public and admin shells read it
through `app/version.py` (see
[releases.md](../../../docs/08-operations/releases.md) for the commands,
surfaces and build metadata). Follow
[release-management.md](../../../docs/09-delivery/release-management.md) for
policy and repository settings.

## Prepare a release

1. Confirm product scope, acceptance evidence, release owner approval, and the
   required quality/diagnostic gates.
2. Add concise, factual entries to `CHANGELOG.md` under `## [Unreleased]` and
   the appropriate Keep a Changelog category.
3. Run focused tests, applicable CI-equivalent checks, and
   `.venv\Scripts\python.exe scripts\release.py check`.
4. Use GitHub Actions → **Prepare release pull request** from `main`, selecting
   `patch`, `minor`, or `major`. The workflow requires the repository secrets
   `RELEASE_APP_CLIENT_ID` and `RELEASE_APP_PRIVATE_KEY` for a narrowly scoped
   GitHub App. It validates a clean checkout, archives the notes, updates the
   canonical version, and opens a PR; it does not tag, publish, or deploy.
5. Review the generated `pyproject.toml` and `CHANGELOG.md` diff. Require normal
   human approval and the CI checks before merging. The App must not bypass
   branch protection.
6. After merge, the release owner creates and pushes an annotated
   `vMAJOR.MINOR.PATCH` tag for the merged release commit only after required
   checks and Problems are clear. Tag CI reruns the full test and image jobs;
   only their success publishes the matching GitHub release.
7. Verify the release page and deployed health/readiness and record rollout or
   rollback evidence in the approved release system.

For manual preparation or recovery, use
`.venv\Scripts\python.exe scripts\release.py bump patch` (or `minor`/`major`)
with `--dry-run` first. The default writes files only. `--commit`/`--tag` are
explicit opt-ins; the script never pushes.

## Bump selection

- `patch`: backward-compatible fixes and maintenance.
- `minor`: backward-compatible features.
- `major`: approved incompatible public behavior or API changes.

Do not treat database migrations by themselves as a major-version signal. Follow
the compatibility and migration plan.

## Recovery

Never rewrite a published tag to repair a release. If validation or deployment
fails, keep the release trace intact, document the failure, and issue a forward
fix with a new version. Schema recovery must follow the reviewed migration
rollback or forward-fix plan; do not run ad hoc production migrations.
