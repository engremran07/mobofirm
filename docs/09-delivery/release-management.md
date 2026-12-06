# Release Management

## Versioning contract

- `pyproject.toml` `[project].version` is the only application release-version
  source. It follows Semantic Versioning (`MAJOR.MINOR.PATCH`); prerelease/build
  identifiers are valid metadata, but the release-preparation command currently
  creates stable releases only.
- Public and Django admin shells render the version from `app/version.py`
  (pyproject at runtime, installed metadata when there is no checkout), together
  with optional build metadata; see `docs/08-operations/releases.md`. Do not add
  another settings value.
- `CHANGELOG.md` follows Keep a Changelog. Record changes in `Unreleased` using
  `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, or `Security` headings
  and concise bullets.
- Git release tags use `vMAJOR.MINOR.PATCH`, must exactly match
  `pyproject.toml`, and are never moved or force-updated after publication.
- Blog post revision history is separate content versioning owned by the blog
  app. Restoring remains limited to drafts; it does not restore publication
  state.

## Prepare and publish

1. Confirm product approval, scope, acceptance evidence, release owner,
   migration/rollback plan, and a clean worktree. Resolve security and quality
   gates applicable to the change.
2. Update `CHANGELOG.md` while implementing the work. Run
   `.venv\Scripts\python.exe scripts\release.py check` (Windows) or
   `.venv/bin/python scripts/release.py check` (Linux/macOS).
3. Run focused tests and the CI-equivalent suite, Django and migration checks,
   dependency checks, and frontend/browser validation when affected. CI does not
   migrate or access production data.
4. From GitHub Actions, dispatch **Prepare release pull request** on `main` and
   select the reviewed SemVer bump. The workflow validates a clean checkout and
   release metadata, runs the existing release script, and opens a PR containing
   only the canonical version and changelog changes. It never tags, publishes,
   or deploys. Its PR is created with an installed GitHub App token so the
   normal `pull_request` CI runs; do not replace this with `GITHUB_TOKEN`, which
   would suppress the PR-triggered workflow.

   The App requires repository-scoped `Contents: Read and write` and
   `Pull requests: Read and write` permissions, with no ruleset or
   branch-protection bypass. Configure the repository secrets
   `RELEASE_APP_CLIENT_ID` and `RELEASE_APP_PRIVATE_KEY`; the workflow creates a
   short-lived installation token for this repository and revokes it at job end.
   Never store or paste the private key in source or chat.

5. Review the PR's version and archived notes. Require normal human approval and
   the repository's CI checks before merge. Configure `main` branch protection
   to require review and the `test` check; verify those repository settings
   separately because they cannot be asserted by this checked-in workflow.
6. After the PR merges, the release owner reviews the clean `main` release
   commit and creates/pushes the matching annotated tag only after the Problems
   panel and required checks are clear. The existing tag workflow reruns test
   and image jobs before publishing the GitHub release. Protect `v*` tags from
   force updates and restrict release/publish permissions to trusted
   maintainers.

The workflow requires `RELEASE_APP_CLIENT_ID` and `RELEASE_APP_PRIVATE_KEY` to
be configured by a repository owner; without them it cannot create a PR. If the
automation is unavailable, the owner may use the manual `scripts/release.py`
path below, with the same review and publication gates.

Manual preparation/recovery remains available from a clean worktree:

```powershell
.venv\Scripts\python.exe scripts\release.py bump patch --dry-run
```

Use `minor` for backward-compatible functionality and `major` only for an
approved breaking public change. Review the generated version/changelog diff and
run `scripts/release.py check` before committing. The script never pushes.
Tagging remains owner-operated:

```powershell
.venv\Scripts\python.exe scripts\release.py tag --dry-run
.venv\Scripts\python.exe scripts\release.py tag
git push origin vX.Y.Z
```

After publication, verify the GitHub release, then deploy through the approved
deployment path. Confirm liveness/readiness and the affected user journey;
record the release identifier, validation evidence, operator, and
rollback/forward-fix outcome in the approved release system.

The public shell and admin metadata contract is covered by
`tests/backend/core/test_release_metadata.py` and the
cross-surface/pyproject-bump contract by
`tests/backend/core/test_release_version.py`. The release CLI's clean-worktree,
changelog, bump, link, commit, tag, and notes behavior is covered by
`tests/backend/core/test_release_script.py`.

## CI and repository protections

`.github/workflows/ci.yml` validates release metadata on normal builds and gates
tag publication on the complete CI test job. Configure repository settings to
require the CI test check on `main`, disallow force pushes to protected release
tags, and restrict release/publish permissions to trusted maintainers. Those
repository-host settings are external to this checked-in workflow and must be
verified by an owner; this document does not assert they are enabled.

CI checks formatting, the frontend build, Chromium browser tests, the isolated
test suite, Django checks, migration consistency, and Python dependency
consistency. It never migrates or accesses production data.

## Failure, rollback, and publication gates

- Never move or force-update a published tag. Correct a release by preparing a
  new forward version and explaining the correction in its changelog.
- If CI fails, do not publish. Correct the source or release metadata, rerun
  required checks, and create a new tag only for the validated commit.
- Review migration operations and rollback/forward-fix plans before production
  rollout. Apply migrations only through the approved deployment process against
  a verified target.
- Never commit or push while the VS Code Problems panel has unresolved issues.
  Explicit repository-owner authorization and passing required checks are also
  mandatory; a green test suite does not override the diagnostics gate.
