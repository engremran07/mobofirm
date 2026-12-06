# Mobofirm Audit 5 + Audit 6 Reconciliation Ledger

## Scope and trust boundary

- Repository: `engremran07/mobofirm`
- `HEAD`: `443a1e2104c46bed15584bf7fb668bb4f6a58ab5`
- The attached reports describe this commit, but the current worktree is
  extensively modified. Their line numbers, counts, and status are historical
  until independently rerun.
- Source of truth: current runtime code/settings/migrations, followed by
  approved product documentation and decisions. Audit recommendations are
  proposals, not automatic authorization to change product behavior, data
  retention, dependencies, or architecture.
- All 10 supplied line-level register files were ingested by their explicit
  finding IDs. The CSV appendix preserves each register row verbatim, source
  file, and source line. This does **not** mean every one of the 10,227 register
  rows has been individually re-tested against the worktree.

## Count reconciliation

| Corpus | Detailed register rows | Reported total | Reconciliation |
| --- | ---: | ---: | --- |
| Audit 5 | 5,113 | 5,127 | The read-me reports 5,067 static + 46 runtime = 5,113 register rows, plus 14 new J-series findings not represented as FE/RT rows. |
| Audit 6 | 5,114 | 5,114 | BK-0001 through BK-5114 are present in the five register files. |
| Combined | 10,227 detailed rows | 10,241 | The reported combined total includes Audit 5's 14 additional J-series items. J/K summaries also roll up register entries and must not be added again. |

Audit 5 detailed rows comprise 24 P2, 2,972 P3, and 2,117 P4 entries. Its
largest classes are 2,867 DEFECT, 1,747 UPGRADE, and 483 RISK. Audit 6 detailed
rows comprise 11 P2, 642 P3, and 4,461 P4 entries; its largest classes are 2,100
RISK, 1,972 DOC, and 943 UPGRADE. These are counts of the supplied historical
registers, not current outstanding defects.

### Register concentration (historical counts)

| Audit | Rule family | Rows | Reconciliation note |
| --- | --- | ---: | --- |
| Audit 5 | `I18N-TEXT-HARDCODED` | 1,773 | Deferred while English-only launch remains the approved scope; audit tooling must be rerun before estimating current work. |
| Audit 5 | `I18N-PY-MODEL-HELP` | 544 | Same language-scope caveat; do not treat each translated string as an independent product defect. |
| Audit 5 | `CSS-TOKEN-SPACING` | 318 | Design-system migration candidate; tokens/styles have since changed. |
| Audit 5 | `I18N-PY-MODEL` | 259 | Requires language decision and current scan. |
| Audit 5 | `I18N-ATTR-HARDCODED` | 237 | Requires language decision and current scan. |
| Audit 6 | `BE-DOC-FUNC-NO-DOCSTRING` | 858 | Documentation quality work; validate rule value and current symbol locations before bulk edits. |
| Audit 6 | `BE-ADMIN-SEARCH-FULLSCAN` | 401 | Heuristic/performance candidates; prefix searches are not universally correct for staff workflows. |
| Audit 6 | `BE-DOC-FIELD-NO-HELP` | 291 | Good console usability candidate; help must be accurate and localized if localization is later adopted. |
| Audit 6 | `BE-CX-COMPLEX` | 249 | Static maintainability signal, not proof of a defect. Recompute complexity and prioritize tested behavior. |
| Audit 6 | `BE-COUPLING-NONCONTRACT` | 239 | Boundary candidates; contracts are an architecture decision, not a bulk import rewrite. |
| Audit 6 | `BE-DB-CROSS-APP-FK` | 186 | Architectural coupling inventory; do not replace relational integrity with IDs without an approved design. |
| Audit 6 | `DOC-BROKEN-PATH` | 146 | Historical path scan; rerun against current docs before fixing references. |

### Current row-level reconciliation progress

After reconciling through BK-5114 (the final Audit 6 register ID), the 10,227
detailed rows are classified as follows. Earlier BK-0001–BK-0550 passes are
included. The separately reported 14 Audit 5 J-series items are not additional
CSV rows.

| Register state | Rows | Meaning |
| --- | ---: | --- |
| Historical/unrevalidated | 5,108 | Still need worktree evidence; not confirmed defects. |
| Explicitly open, decision-blocked, or coverage gap | 94 | Includes API privacy/pagination, migration, workload, and deployment decisions. |
| Deferred/recheck heuristic or proposal | 4,327 | No immediate behavior change justified; includes static complexity/UX, coupling, query-plan-dependent proposals, database-hardening suggestions without observed invalid data, and an unapproved account-data-export proposal. |
| False positive/no defect evidenced | 556 | Current source, docs context, or runtime contracts do not support the finding. |
| Implemented/fixed and evidenced | 142 | Includes earlier code fixes, boundary safeguards, the logo-import preview, approved PWA implementation, and the final two atomicity fixes. |

Thus **5,108 rows remain historical/unrevalidated**, with **94 explicitly open
or blocked**, **4,327 deferred proposals/rechecks**, and **556 false
positives/no defects** tracked separately. Do not equate historical rows with
actual bugs.

## Verified current-worktree ledger

Status definitions: **Implemented** = source evidence shows the change is
present; **Partial** = code has changed but completion or validation is missing;
**Open** = a current source-level issue or required decision remains;
**Recheck** = historical evidence exists but current dynamic/source verification
is incomplete; **Deferred** = not part of the currently approved scope.

| ID / source | Item | Current state and evidence | Next action |
| --- | --- | --- | --- |
| Audit 5 J-001; FE asset findings | Public assets were unhashed but served immutable | **Implemented in worktree.** Public Vite uses hash filenames; `public_assets.py` resolves the manifest; `base.html` uses the tag; Nginx distinguishes immutable build files from stable paths. | Run build + manifest contract tests before release. |
| Audit 5 J-002; FE-0003..0005 | HTMX 4 `HX-Target` parsing | **Implemented in worktree.** `apps/distribution/staff_views.py` compares the suffix after the final `#` rather than the whole header. | Ensure tests send `div#id` and run the focused distribution browser/request tests. |
| Audit 5 J-003; FE-0006..0016 | Accent contrast | **Recheck.** Palette/token files changed and contrast tests exist, but this reconciliation did not run the full theme contrast suite or inspect every used color pair. | Run `tests/backend/admin/test_admin_theme.py`; verify normal and high-contrast variants. |
| Audit 5 J-004 | Missing CSS classes / CSS coverage gate | **Implemented in worktree.** CI invokes `scripts/css_coverage.py`; the latest known CSS coverage run passed. | Keep the CI gate and rerun after final style edits. |
| Audit 5 J-005/J-006 | Console HTML size and public asset budgets | **Open/recheck.** No current rendered-size or route-bundle budget evidence was produced here. | Measure representative populated console/public routes and add budgets only after establishing a current baseline. |
| Audit 5 J-007 | Urdu/Arabic, RTL, localization | **Deferred.** Prior context records English-only launch; the old scan's untranslated-string count is not current. | Keep out of current implementation; reopen only with an approved language and font plan. |
| Audit 5 J-008/J-027 | Device imagery and self-hosted fonts | **Open decision/scope.** Prior context says staff-managed imagery, but source/licensing/storage/optimization requirements are not settled. No fonts or device-photo pipeline were verified. | Define licensing, ownership, storage, formats, attribution, and performance budgets before implementation. |
| Audit 5 J-009 | Alpine `x-show` policy | **Owner decision open.** Audit argues CSP does not itself prohibit CSSOM style changes; this does not automatically override the repository's policy. | Retain current ban until product/security governance explicitly changes it. |
| Audit 5 J-010/J-025 | Dependency update process | **Recheck.** Audit's npm registry versions are dated 2026-11-28. | Re-scan current lockfile and official registry before proposing upgrades; track htmx 4's release channel deliberately. |
| Audit 5 J-011/J-012 | Official HTMX CSP/Alpine compatibility, Trusted Types, CSP reporting | **Proposal, not approved.** No current deployment or compatibility evaluation was performed here. | Research current official docs and threat model; do not replace the CSP shim or add a reporting endpoint as part of this ledger. |
| Audit 5 J-013 | Rendered HTML/accessibility/lint CI | **Partial.** Stylelint/djLint and browser tests exist; latest known Stylelint result still has 120 findings. | Resolve the remaining lint baseline safely; rerun axe/rendered contracts and report remaining Problems. |
| Audit 5 J-014/J-028 | HTMX `Vary` and authenticated HTML caching | **Implemented in worktree.** `FrontendResponsePolicyMiddleware` adds `Vary: HX-Request, HX-Request-Type` and `private, no-store` for authenticated HTML; it is listed in settings. | Run middleware contract tests and a route-level header crawl. |
| Audit 5 J-015/J-016 | Governance conflicts and stale docs | **Partial.** The health metadata wording is reconciled with `app/health.py`, the release contract, and tests; other registry/README statements were not exhaustively reconciled. | Continue a focused governance/docs pass for the remaining registry and README claims. |
| Audit 5 J-017; FE-0001/0002 | `user-x` in account-erasure templates | **False positive on current source.** `frontend/src/modules/icons.js` imports and registers Lucide `UserX`, which maps to the template's `user-x`; the icon contract test confirms it. | No account-erasure change needed. That contract test exposed a different missing public icon (`file-plus-2`), now registered as `FilePlus2`. |
| Audit 5 J-018/J-019/J-029/J-030 | Dead title blocks, labels, empty-state HTMX IDs, template-loop costs | **Recheck.** Earlier scans are historical and no current full rendered crawl was run. | Re-run the rendered route/console contract scan; fix only confirmed live instances. |
| Audit 5 J-020 | Semantic roles / OKLCH / brand-neutral design | **Partial/implemented.** The current token system contains OKLCH emission and semantic-token tests; homepage Bento and 60 + 12 brand preview are implemented. | Validate contrast, responsive routes, theme parity, and resulting visual behavior; do not recolor by vendor brand. |
| Audit 5 J-021/J-022/J-023 | Public `hx-boost`, morph/SSE, interaction unification | **Optional proposals.** Not required for current correctness and not verified as adopted. | Defer; trial only on a bounded route with performance, focus, history, CSP, and no-JS criteria. |
| Audit 5 J-024/J-026 | Sass imports and focus rings | **Open/recheck.** Legacy AdminLTE/Bootstrap Sass seam remains; latest known Stylelint findings include vendor-import/keyframe and specificity issues. | Do not reorder or rename upstream rules blindly; validate cascade and keyboard focus with browser tests. |
| Audit 6 K-001 / `BE-BOUNDARY-RED` | `users -> referral` dependency | **Open and currently evidenced.** Runtime imports remain in `apps/users/api_auth.py`, `forms.py`, and `views.py`; baseline includes `referral->users`, not `users->referral`. | Choose a contract/event seam with clear owner and transaction semantics; add boundary and flow tests. |
| Audit 6 K-002 | Stale GenericForeignKey in firmware admin | **Implemented and regression-tested.** `FirmwareLinkReportAdmin.firmware_page` and `DownloadTokenAdmin.firmware_target` check whether the target model still exists. DownloadToken prefetch is skipped when a retired target ContentType is present, avoiding a changelist 500 while retaining batched prefetch for valid targets. | Keep the stale-target regression in both admin surfaces. |
| Audit 6 K-003 / `BE-RAW-IP-FIELD` | Raw IP/User-Agent in analytics | **Implemented in worktree and test-verified for firmware analytics.** Daily HMAC identifiers, migration `0020_anonymize_tracking_identifiers.py`, MigrationExecutor coverage, and 90-day cleanup are present and tested. The migration has not been applied to runtime PostgreSQL. `DownloadToken` and `DownloadSession` identifiers plus `PushSubscription.user_agent` remain outside the approved analytics-only scope. | Keep runtime database unchanged; decide separately whether operational identifiers need a retention/minimization policy. |
| Audit 6 K-004 | `/site-map/` query storm | **Implemented and verified.** The request shares SEO settings and batched route metadata; static routes follow canonical/indexation policy. The focused SEO suite passes 73 tests and 710 subtests, including query-budget and noindex coverage. | Preserve the regression budget and re-run it after sitemap changes. |
| Audit 6 K-005 | Anonymous API user identifiers | **Open, impact partly unproven.** `TrustedTesterSerializer` exposes `user`; verification serializers expose `tester`/`device`; the tester viewset is read-only and `IsAuthenticatedOrReadOnly`. Public numeric IDs are visible, but IDOR chaining is not established by this evidence. | Decide which identities should be public; expose a public handle or omit IDs where unnecessary; test anonymous and owner/staff behavior. |
| Audit 6 K-006 | Health endpoint build metadata | **Documented and covered.** `app/health.py`, release documentation, observability documentation, and tests agree: successful readiness returns version/build metadata; failures return only `{"status": "unavailable"}`. | Preserve the route contract and its regression test; no response-shape change is needed. |
| Audit 6 K-007 | App switch route leaks | **Recheck.** Root URLconf includes app URLconfs; `require_app_enabled` exists. The historical per-flag walk has not been rerun on this worktree. | Run route-by-route app-off probe and fix only confirmed leaks; preserve identity/kernel routes by design. |
| Audit 6 K-008 | Runtime-pluggable vs code/schema-pluggable architecture | **Owner decision open.** Audit counts are a static dependency inventory, not proof that all apps must be extracted. | Decide whether removable/extractable apps are a product goal before starting contract/FK refactors. |
| Audit 6 K-009..K-010 | Constraints, indexes, migration safety | **Backlog; do not bulk-apply.** Findings are static schema/migration candidates, many needing PostgreSQL query plans, workload data, and two-stage deployment review. | Recompute against current models; take one app/model at a time; require migration review and lock-risk evidence. |
| Audit 6 K-011..K-012 | Money/admin safeguards and admin scaling | **Admin findings in this batch verified.** Generic bulk deletion is disabled by default; `OrderAdmin` and SEO audit records deny deletion; audit fields are read-only. Editable large user/catalog/firmware relations in the reviewed rows now use autocomplete. Django automatically joins the flagged raw-FK list columns, so no N+1 fix was needed. Offline payment workflows remain unchanged. | Keep bulk-delete opt-in explicit; continue the remaining money/admin audit rows in later bounded passes. |
| Audit 6 K-013..K-014 | Complexity and test posture | **Recheck.** Complexity scores/line positions are stale. Earlier focused console run had 26 passing/4 failing assertions; a broader dashboard-to-post workflow timed out later on a sidebar locator; isolated dashboard tile browser coverage passed. | Re-run focused suites and retrieve full failure evidence before changing tests. |
| Audit 6 K-015..K-017 | Events/retries, HTTP hygiene, config discoverability | **Recheck.** Audit suggestions are candidates; no current full signal, empty-POST, cache, environment-variable, or docs scan was run. | Re-run bounded scanners; add retry/idempotency only where delivery semantics justify it. |

## Audit 6 first verification pass: BK-0001–BK-0050

The CSV appendix has individual evidence and a reconciliation status for each of
these 50 rows. This pass does not imply that later register rows have been
reviewed.

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0001 | **Open** | The `users` → `referral` import edge remains. A contract and transaction-ownership decision is needed before changing it. |
| BK-0002–BK-0003 | **Implemented and verified** | Shared SEO settings and batched route metadata resolve the query storm; sitemap query-budget and route-indexation regressions pass. |
| BK-0004–BK-0006, BK-0010 | **Deferred pending separate privacy decision** | `DownloadToken`/`DownloadSession` identifiers and push-subscription User-Agent are operational data, not part of the approved firmware-analytics change. |
| BK-0007–BK-0009 | **Implemented in worktree; test-verified** | Firmware analytics use daily HMAC identifiers; migration and retention tests pass. No runtime database migration was run. |
| BK-0011 | **Implemented and verified** | Firmware report admin handles stale GenericForeignKey targets; the firmware admin page-render suite passes. |
| BK-0012–BK-0018, BK-0020, BK-0024–BK-0026 | **False positives** | Runtime admin inspection showed change/delete are denied; editable model metadata does not create an admin write path. |
| BK-0019, BK-0021–BK-0023 | **Confirmed and fixed** | Trusted tester approval time and SEO attribution fields are read-only; SEO ChangeLedger deletion is denied. |
| BK-0027 | **Confirmed and fixed** | Order deletion is denied even for a superuser; the row remains after the delete request returns 403. |
| BK-0028–BK-0046 | **Confirmed and fixed at shared boundary** | `delete_selected` is absent by default for all registered admins. Existing workflow actions remain available and separately permission-checked. |
| BK-0047, BK-0049 | **False positives** | The affected grant/log admins deny change/delete, so the reported relation fields are not editable. |
| BK-0048 | **False positive** | `GuideRequestAdmin` displays computed read-only `related_article`; `related_post` is not exposed as an editable field, so autocomplete is not applicable. |
| BK-0050 | **Low-priority UX heuristic** | No correctness or performance defect was established for the standard ContentType selection. Defer autocomplete unless staff usability evidence justifies it. |

## Audit 6 second verification pass: BK-0051–BK-0100

The CSV appendix records current evidence for every row in this pass. The pass
focused on relation autocomplete and suspected admin changelist N+1 queries.

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0051 | **Confirmed and fixed** | `Channel.referral_user` now uses the console autocomplete; the staff autocomplete endpoint test returns the selected user. |
| BK-0052–BK-0058 | **False positives** | `AccessChangeLog` and `CatalogUpdateProposal` relations are not editable through their registered admin permissions/workflows. |
| BK-0059–BK-0062 | **Confirmed and fixed** | Editable `Variant.model`, `VerificationReport.firmware`, `VerificationCredit.firmware`, and `FlashingToolCategory.brand` use console autocomplete; focused tests pass. |
| BK-0063–BK-0072, BK-0079–BK-0086, BK-0089–BK-0093 | **False positives** | These telemetry, workflow, ledger, or audit admins deny changes; the flagged relation fields cannot be edited there. |
| BK-0073–BK-0075 | **Confirmed and fixed** | SEOModel's soft-delete and audit attribution fields (`deleted_by`, `created_by`, `updated_by`) are read-only. |
| BK-0076–BK-0078, BK-0087–BK-0088 | **Low-priority UX heuristics; deferred** | These editable ContentType selectors have bounded model choices; the ContentType model is not registered with a searchable admin, so autocomplete cannot be enabled under the existing contract without a separate admin decision. No measured usability defect was established. |
| BK-0094–BK-0100 | **False positives** | Runtime inspection of Django's changelist confirms it auto-joins all listed raw foreign keys (`excluded_by`, firmware relations, `report`, `token`, and `user`); these reports do not indicate an N+1 query. |

## Audit 6 third verification pass: BK-0101–BK-0150

The CSV appendix records current evidence for every row in this pass. The pass
focused on suspected admin changelist N+1s, API identity exposure, monetary
arithmetic heuristics, and reciprocal app-import edges.

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0101–BK-0105, BK-0107–BK-0122 | **False positives** | Django's changelist auto-selects related objects for raw-FK `list_display` fields. The listed admin columns are raw FKs; no N+1 query is established. |
| BK-0106 | **Confirmed and fixed; regression-tested** | `FirmwareLinkReportAdmin.firmware_page` dereferenced a `GenericForeignKey` once per row. Its queryset now prefetches valid firmware targets and retains the stale-ContentType guard. A two-row query-budget regression confirms one firmware-table read; retired target ContentTypes still render safely. |
| BK-0123–BK-0124 | **Decision needed; exposure confirmed, impact/contract unresolved** | `TrustedTesterSerializer` emits `user` on an anonymously readable active-tester endpoint; published `VerificationReport` rows are anonymously readable and serialize `tester`/`device` identifiers. Existing API tests establish public read behavior, but the intended identity contract and compatibility impact are not settled. No API response change made. |
| BK-0125–BK-0128 | **False positives** | These divisions calculate integer progress, quota, and ad-unlock percentages/ratios, not currency amounts. |
| BK-0129 | **False positive** | Wallet `_decimal` converts floats with `Decimal(str(amount))`, explicitly avoiding binary-float expansion; it does not construct `Decimal(0.1)` directly. |
| BK-0130 | **False positive** | `seo.guides.GuideRow.status` is a local status-label key (`ok`, `missing_guide`, `no_tool`, `no_chipset`), not a Django model-choice field. `STATUS_LABELS` and the guide tests cover it. |
| BK-0131–BK-0150 | **Confirmed existing reciprocal imports; architecture decision deferred** | Both directions of all 20 reported pairs remain in the measured app-import graph. Nineteen pairs are covered by the documented baseline; `users->referral` is not and is separately tracked by BK-0001. These are structural coupling risks, not individually evidenced defects. Broad extraction/removal remains blocked on Audit 6 D7 (whether code-level app pluggability is a product goal). |

**Validation:** the focused firmware-link-report regressions passed (2 tests),
including the one-query-per-page GFK prefetch budget and stale-target behavior.
The live import graph contains 95 edges; compared with the equally sized
baseline, `users->referral` is new and `core->devices` is no longer present.
`tests/backend/test_app_boundaries.py` reports 4 passed and 1 failed on the
already tracked BK-0001 edge. No broad boundary rewrite was made.

## Audit 6 fourth verification pass: BK-0151–BK-0200

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0151 | **Revalidated structural risk; deferred** | `users` and `wallet` still import one another. The wallet API is the documented contract for credit/reward operations, while wallet views/admin use `users` authentication helpers. No payment or ledger behavior was changed; any cycle removal needs an explicit ownership and compatibility design. |
| BK-0152–BK-0189 | **Historical complexity candidates; recheck deferred** | The register contains cyclomatic-complexity scores, not behavioral failures. Radon is not installed in the repository environment, so current scores were not reproduced; no bulk refactor was justified without current measurements and behavior-specific tests. |
| BK-0190, BK-0191, BK-0193–BK-0194 | **Confirmed and fixed; regression-tested** | `FlashingTool.hero_image`, `Page.og_image`, `Profile.avatar`, and `Profile.cover` enforce the existing 2 MiB image-upload convention, including authenticated profile API fields. Fresh uploads without a `_committed` attribute are correctly treated as new uploads. Each owning app has an additive `AlterField` migration and an exact-boundary regression; reviewed SQL is a no-op. |
| BK-0192 | **False positive** | `EditorImage.file` is processed through `apps.core.editor.uploads.process_image`, which bounds input bytes and pixels and re-encodes the image; focused image-processing tests cover accepted and rejected files. |
| BK-0195, BK-0199 | **False positives** | Ad and affiliate API keys are encrypted secret text fields accessed through explicit decrypt/set methods, not database lookup fields. Indexing ciphertext would not serve a query path. |
| BK-0196, BK-0200 | **False positives** | `AdUnit.render_code` and `AdCreative.html_code` are rendering/content fields; no lookup by these fields was established. |
| BK-0197 | **False positive** | `RewardedAdView.reference` is passed to the reward-watch handler as business context; no database filter or lookup by this value was found. |
| BK-0198 | **Open query-plan candidate** | The scanner checks duplicate discoveries by `scan_result` plus `placement_code`, but there is no matching composite index. A migration is deferred until PostgreSQL workload/query-plan evidence establishes that it is worthwhile. |

**Validation:** an initial test exposed that a fresh `UploadedFile` lacks
`_committed` and the prior validator default silently treated it as stored. The
guard was corrected in the new validators and the existing
firmware/site-settings image validators. `.venv\Scripts\python.exe -m pytest -q`
with the four targeted validator test nodes passed (**4 passed, 2 subtests
passed**). Ruff format/lint, `makemigrations --check --dry-run`, and
`manage.py check` pass under `app.settings.test`. `sqlmigrate` for firmware
0021, pages 0002, and users 0009 reports no DDL; migrations were not applied.
The changed-file Problems check was clean. Runtime PostgreSQL was not accessed.

## Audit 6 fifth verification pass: BK-0201–BK-0250

The pass traced each field to its model constraints/indexes and current call
sites. It found **47 false positives**, **two index candidates now implemented
in the worktree**, and **one query-plan-dependent case**. The two candidate
migrations are generated but have not been applied to the configured PostgreSQL
database.

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0201–BK-0203 | **False positives** | Ad creative script and Amazon PA-API credentials are content or encrypted singleton configuration, not lookup keys. |
| BK-0204–BK-0207 | **False positives** | Guide-request model/variant codes are stored request context; lookups resolve against catalog models instead. Consent hashes are append-only privacy evidence; reads use subject/time, not either hash. |
| BK-0208–BK-0213 | **False positives** | OS public-key material is loaded after resolving the device by its unique credential-ID hash. Device-event IP hashes are compared only on a user/device/time-selected event. Reset audit values use the unique reset key for replay. Ping entry references and response codes are outbox payload/result data; idempotency uses the unique key. |
| BK-0214 | **Implemented in worktree; migration generated** | Added the composite `ShareJob(channel, content_kind, object_ref)` index in migration `0007_sharejob_sharejob_content_ref_idx.py` to support the observed evergreen-history filter. No production PostgreSQL query plan was captured; the migration remains unapplied. |
| BK-0215–BK-0219 | **False positives** | Share response/external IDs, video checksum/media token, and share-log response code are persisted outcome or rendering data; no database filter by these fields was found. Video jobs already have a content-kind/object-ref index. |
| BK-0220 | **Implemented in worktree; migration generated** | Added an `Upper(model_code)` functional index in migration `0023_downloadtoken_countdown_heartbeat_at_and_more.py` for the confirmed global case-insensitive guide-request lookup. No production PostgreSQL query plan was captured; the migration remains unapplied. |
| BK-0221–BK-0222 | **False positives** | Model request codes are not used in pending-request lookup; variant-request code checks are scoped to model/status and already have model-based indexes/constraints. |
| BK-0223–BK-0236 | **False positives** | Firmware file hashes and variant codes are persisted metadata and synchronized from canonical catalog records; no runtime filter by these fields was found. |
| BK-0237–BK-0243 | **False positives** | Shortener credentials and SEO keys are configuration; outcome code and automated-blog content hash are read after loading their owning records. XP idempotency uses the unique `key`, promotion progress uses `(promotion, user, ref)`, and referral-code lookup uses unique `ReferralCode.code`; the flagged fields are not lookup keys. |
| BK-0244 | **Query-plan dependent; no index justified yet** | Same-network abuse checks filter referrals by referrer, rewarded status, and signup hash. The query already has the referrer FK and status indexes. A composite index may help only if representative plans and row counts show it; no runtime PostgreSQL measurement was made. |
| BK-0245–BK-0250 | **False positives** | IndexNow and reCAPTCHA values are singleton configuration; payment-reference lookup belongs to `Order` (whose credit-payment reference has a partial unique constraint), not `UserPackage.payment_reference`; tag content hash and provider API key are not queried. |

**Validation:** inspected the model definitions, existing constraints/indexes,
and runtime call sites across the listed apps; targeted searches found no
additional field lookups. Focused firmware tests and migration consistency
checks passed. Migrations were generated and reviewed but not applied; runtime
PostgreSQL was not accessed. BK-0244 remains open until representative
query-plan/workload evidence supports an index.

## Audit 6 sixth verification pass: BK-0251–BK-0300

This pass checked each field and deployment/configuration claim against current
models, callers, operational files, and canonical documentation. It found **10
false positives**, **one operating-system environment variable that is not an
application setting**, **one verified erasure defect fixed with an integration
test**, **three application-container hardening controls applied but not
runtime-validated**, **three deployment decisions still open**, and **32
configuration rows documented or identified as inert**.

| Finding IDs | Current reconciliation | Evidence / disposition |
| --- | --- | --- |
| BK-0251–BK-0257 | **False positives for index recommendations** | No database filter uses `phone_country_code`, `answer_hash`, `SocialProviderConfig.key_id`, `SocialPostingAccount.token_scope`, or `AccountErasure.token_hash`. Wallet payment references appear in admin substring (`icontains`) search; a normal B-tree index would not serve that search. |
| BK-0258 | **Confirmed, fixed, and integration-tested** | The referral app now exports `anonymise_user` through `apps.referral.api`. It deletes the erased account's referral code and clears referral code/network-hash/email-verification metadata on linked referrals while preserving reward amounts, status, and qualification history. A contract test exercises the real users erasure orchestrator and idempotent second invocation. |
| BK-0259 | **False positive** | `SEOSettings.allow_ai_user_agents` is a robots.txt crawler policy toggle, not personal data. It remains within the approved SEO crawler policy. |
| BK-0260 | **Confirmed reproducibility gap; decision pending** | Dockerfile `FROM` references are tags, not immutable digests. Pinning needs a reviewed multi-platform digest and an update cadence so reproducibility does not silently freeze security patches; Docker is unavailable here, so no image build was verified. |
| BK-0261–BK-0262 | **False positives** | `proxy_read_timeout 60s` is in the shared Nginx proxy include used for application routes. Production Django settings already emit HSTS for HTTPS responses (`SECURE_HSTS_SECONDS`, include-subdomains and preload); duplicating it at Nginx is unnecessary. |
| BK-0263–BK-0264 | **Confirmed; operational decision pending** | Nginx rate-limits authentication requests but has no general connection limit; Compose has no CPU/memory limits. Avoid arbitrary values that could block users behind NAT, parallel downloads, uploads, or workers; set limits after capacity and traffic requirements are known. |
| BK-0265–BK-0267 | **Partially implemented and statically tested** | The shared application-container configuration now uses a read-only root, writable `/tmp` tmpfs, drops all Linux capabilities, and sets `no-new-privileges`. PostgreSQL, Redis and Nginx retain their existing service-specific settings; Docker Compose validation/runtime startup was unavailable. |
| BK-0268–BK-0273, BK-0277–BK-0283, BK-0284–BK-0290, BK-0292–BK-0294, BK-0296–BK-0299 | **Documented; no runtime defect** | The settings are represented in the existing site-settings, SEO-platform, entitlements and engineering-workflow references. The site-settings reference now also names consent retention, the TOTP issuer and the email-backend override semantics. |
| BK-0274–BK-0276 | **Inert legacy settings; documented as such** | These three values are declared in `app/settings/base.py` but have no in-repository consumers; `core.AppRegistry` is the actual app-switch authority. They are not active feature controls. |
| BK-0291 | **Documented; provider remains intentionally unavailable** | `STORAGE_S3_ENABLED` only affects provider-status reporting. The storage contract has no approved credentials/adapter, so enabling the flag does not enable S3. |
| BK-0295 | **Documented** | `MARKETPLACE_COMMISSION_PERCENT` is used by seller-earnings calculation; the app-boundary reference now records the setting and shop-order event path. |
| BK-0300 | **False positive** | `LOCALAPPDATA` is a standard Windows environment variable optionally used to find a local Winget FFmpeg install; absent values return no Winget candidates. It is not a Mobofirm deployment setting. |

**Validation:** the referral erasure integration regression passed (**1
passed**); container configuration contract tests passed (**7 passed, 22
subtests passed**); Ruff checks and formatting passed; isolated
`manage.py check` and `makemigrations --check --dry-run` passed. No migration
was generated for the referral handler and no migration was applied.
Docker/Compose runtime validation was unavailable. The `.env.example` file was
not changed; optional capacity values and the digest-update policy remain
explicit follow-up decisions.

## Decision / proposal ledger

| Decision or proposal | Current status | Safe handling |
| --- | --- | --- |
| Audit 5 D1: formal design owner/approval record | Conversation authorized frontend modernization; formal governance owner/evidence may still be missing. | Record the existing approval accurately; do not invent a design owner. |
| Audit 5 D2: launch languages and fonts | Prior context records English-only launch. | Defer RTL, translation catalogues, and font assets until scope changes. |
| Audit 5 D3: relax the `x-show` ban | Unresolved. | Keep policy unchanged. |
| Audit 5 D4: axe/Playwright, Stylelint, djLint | Prior context records approval; tooling is present. Stylelint is not clean. | Continue remediation; no suppression/disabled rules to force green. |
| Audit 5 D5: public asset hashing/cache | Implemented in current worktree. | Preserve manifest and stable-vs-hashed cache contract. |
| Audit 5 D6: image pipeline | Staff-managed imagery preference exists; licensing/storage/processing details unresolved. | Do not add a pipeline or third-party assets yet. |
| Audit 6 D7: code-level app pluggability | Unresolved. | Avoid broad contracts/FK migrations until decided. |
| Audit 6 D8: privacy retention | User approved daily HMAC hashes and 90-day retention for firmware analytics in earlier conversation. | Complete only the approved analytics scope; do not silently extend to `DownloadSession`. |
| Audit 6 D9: third-party adoption ledger and seeded evaluation set | Unresolved proposal. | Consider a minimal provenance ledger and small seeded regression corpus; no framework adoption implied. |
| Audit 6 D10: enable additional Ruff rule families | Unresolved proposal. | Review false positives and migration cost before CI policy change. |
| Driver directory and tool compatibility proposal | User clarified both OEM USB-driver sources and drivers supplied by local service tools, with those tool names confined to the driver context. Recommended architecture: a distinct `firmwares`-owned driver package/record linked to chipset; model compatibility is derived from the model/variant chipset, then surfaced on driver, chipset, model, guide, and deterministic model-blog pages. Existing `FlashingTool` remains separate. | Binary uploads/unpacking remain blocked: repository security documentation says driver malware/provenance scanning and legal ownership controls are not built. Implement metadata/source links first only if approved; host packages later only with documented redistribution rights, quarantine/scanning, safe archive limits, and staff review. Preserve no-cracked-tool/no-FRP-or-Activation-Lock-bypass policy and do not list local service-tool names elsewhere on the site. |
| Broad modernization proposals | OKLCH/semantic tokens and homepage Bento direction have been acted on; image pipeline, localization, full admin density redesign, event registry, broad DB changes, CSP reporting, Trusted Types, HTMX extensions, and orchestration frameworks remain proposals. | Sequence by measurable user benefit and decision dependencies; do not interpret a proposal list as acceptance criteria. |

## Audit 6 batch BK-0301–BK-0350

The 50 rows have been checked against the current worktree and their
evidence/status fields updated in the CSV. The batch includes resolved form
bounds, app-switch middleware coverage, explicit ModelForm fields, timezone
handling, production-assert removal, and safe XML parsing; intentional false
positives for OS environment variables, generated XML, and ORM-only query code;
and nullable user fields with retained unset semantics.

BK-0344–BK-0350 remain **deferred for an owner decision**: migrations 0006 and
0008 intentionally retire AdsSettings consent/reward fields in favor of consent
policies and per-reward configuration, but drop the old stored values without a
backfill. The old global rewarded values do not have a safe one-to-one mapping
to multiple RewardedAdConfig records. Do not apply these migrations to a runtime
database until legacy-setting preservation requirements are decided. BK-0351
(the adjacent `rewarded_ads_reward_value` removal) is outside this batch and
remains unverified.

**Validation:** the complete firmware browser suite passed (**4 passed**); the
broad backend selection completed with **1,180 passed, 14 subtests passed, and 6
failures** in blog cache-header, video-render timeout, shop ad-unlock expiry,
shop bulk-delete audit, and pricing markup tests. `manage.py check`,
`makemigrations --check --dry-run`, and Ruff on the changed Python/test files
passed. Migration SQL was generated for review; no migration was applied.
`npm run check` remains blocked at Stylelint with **120 errors**, before Vite
builds or the offline check ran.

## Audit 6 batch BK-0351–BK-0400

The 50 rows were checked against current migrations, models, tests, and
device-slot policy; each CSV entry now has a reconciliation state and evidence.
BK-0351 and BK-0372–BK-0377 remain **deferred for data-preservation decisions**:
the retired global ad reward and legacy device quota models/settings have no
safe, verified mapping into per-config rewards and package entitlements. Runtime
database values were not inspected.

BK-0352–BK-0358 and BK-0445 were rechecked: migration 0013 ends with
`RunPython(RunPython.noop)` and no `reverse_code`, so Django already marks the
erasure irreversible and refuses rollback across it, while later ads migrations
can still roll back to 0013. A MigrationExecutor regression proves both. An
interim `0013_prevent_raw_analytics_restoration` guard that used `run_before` on
the already-applied 0014 was removed because it made existing databases fail
with InconsistentMigrationHistory. The existing migration was not rewritten.
Device migration 0008 already has a reverse refusal and tests historical IP
hashing and metadata redaction. Blog provenance flags are mapped to
`content_source`, and device `AppPolicy` values are moved into
`DeviceConfig.app_policies`, with migration tests covering both conversions.

Legacy AutoTopic/AI-only metadata and fingerprint/behavior telemetry are
intentionally removed with unsupported or retired features. BK-0395–BK-0400
remain **decision-needed**: migration 0010 drops old device identity fields
without converting them to browser-key or WebAuthn credentials. Current
active-device selection requires one of those newer identities, and conversion
cannot be inferred without client proof; decide whether existing users must
re-register and how to handle stale legacy rows before applying migrations to
deployed data.

**Validation:** the analytics-erasure rollback regression passed (**1 passed**);
isolated `manage.py check` and `makemigrations --check --dry-run` passed; Ruff
check and formatting passed on the new migration/test. The CSV still parses as
**10,227 unique rows**, with BK-0351–BK-0400 populated. No migration was applied
to a runtime database. Prior broad-suite failures and the 120 Stylelint findings
remain outstanding.

## Audit 6 batch BK-0401–BK-0450

The 50 rows were checked against migration code, current models/services, and
focused migration tests. Chipset-vendor normalization has alias handling and a
pre-write duplicate-collision guard. Ads, device, SEO, tag, and firmware field
renames use `RenameField` and focused tests preserve values. The retired stored
internal-link vectors are recomputed by the deterministic SEO linker. Legacy
one-time email codes are intentionally invalidated; existing ads credentials are
encrypted by an intentionally irreversible migration.

The following legacy data decisions remain **open before any runtime
migration**: BK-0402 and BK-0409–BK-0410 (custom SEO schema and batch history),
BK-0413 (nonzero package `credit_price` values were not copied to the new
override), and BK-0414/BK-0417–BK-0425 (legacy consent categories, policies, and
audit history have no transfer into `apps.consent`). Current built-in consent
categories are seeded, but no runtime database was inspected to establish
whether custom categories or old decisions exist. SEO/AI-only metadata is
retired; preserve an archive only if the owner requires the historical values.

The cascade findings BK-0446–BK-0450 were traced to the supported
account-erasure contract: it anonymizes the user row in place, so those user-FK
cascades do not run. The console nevertheless allowed a separate hard-delete
route. `CustomUserAdmin` now denies hard deletion even to a user with
`delete_customuser`; the audited erasure action remains available. A regression
verifies the delete request is denied and the account row remains intact.
Out-of-band ORM deletion remains outside this console guard.

**Validation:** the hard-delete regression passed (**1 passed, 40 deselected**);
isolated Django checks, migration consistency, Ruff, and the changed-file
Problems checks passed. The initial focused migration run exposed three
historical firmware fixture failures because those tests attempted to reverse
the intentionally irreversible tracking-identifier erasure migration. A shared
test-only helper now bypasses only that erasure operation while preparing
disposable historical migration state. The four affected firmware migration
files then passed (**5 passed**); the other six selected migration tests passed
in the initial run. No application migration was altered or applied to a runtime
database.

## Audit 6 batch BK-0451–BK-0500

The cascade findings BK-0451–BK-0460 are residual risks for direct ORM
hard-deletion, not a defect in the supported account-erasure flow: that flow
anonymizes the user in place, and the staff console denies hard deletion. The
finding does not justify replacing the app's documented retention/anonymization
contract with broad `PROTECT` constraints. Out-of-band ORM deletion remains a
separate operational risk.

The slug/UTM findings BK-0461–BK-0464 do not establish a uniqueness defect: the
cited values are not demonstrated to be global canonical route identifiers, and
no conflicting lookup contract was found. Do not add uniqueness constraints
without an explicit business identity rule and collision audit.

The test-assertion heuristic BK-0465–BK-0490 is a false positive: the cited test
bodies use shared response assertions, explicit assertions, expected exceptions,
or Django validation. The 25 selected cases BK-0466–BK-0490 passed (**27 passed;
329 deselected**). Running BK-0465 exposed two distinct test defects that were
fixed: the generic `DeviceDriver` fixture now creates its required brand scope,
and tabular inline widgets no longer point `aria-labelledby` at a legend that
the tabular renderer does not emit. The exhaustive BK-0465 candidate then passed
with **183 passed**.

The documentation-path heuristic BK-0491–BK-0500 mostly treats generated
artifacts and context-relative names as broken paths. `apps.wallet.api` is a
dotted app boundary rather than a filesystem path; the distribution and core
catalog modules exist; the admin-console crawl and ads test modules are under
the root `tests/frontend/` and `tests/backend/ads/` trees; and the stale
feature-catalog test reference BK-0497 was corrected to
`tests/backend/tags/test_auto_tag_approval.py`. The `application_map.json` cited
in BK-0491 is an output generated by the audit workflow, not a checked-in source
file.

**Validation:** `.venv\Scripts\python.exe -m pytest -q
tests\backend\firmwares\test_frontend.py::FirmwareFrontendTests::test_homepage_renders_live_catalog_data
tests\backend\firmwares\test_catalog_requests.py` passed (**39 passed**);
selected BK-0466–BK-0490 candidates passed (**27 passed, 329 deselected**);
BK-0465 passed after the fixture/accessibility fixes (**183 passed**); the
homepage request Playwright test passed (**1 passed**, including viewport
checks). `manage.py check` and migration consistency passed, both Vite bundles
built, and the offline asset check passed. `npm run check` remains blocked at
the existing Stylelint findings before the build step. No runtime database or
migration was touched.

## Audit 6 batch BK-0501–BK-0550

This batch contains documentation path heuristics. The cited application
modules, test modules, and frontend assets resolve from their owning app or the
root `tests/` / `frontend/` trees; the documentation context explicitly names
these as app-contributed modules or feature tests. BK-0510's `LICENSE.md` refers
to the upstream Remotion package licence in a discussion of licensing, not a
missing local project file. BK-0548–BK-0549 refer to the former django-unfold
settings and template paths, and the same documentation explicitly says
django-unfold was removed; these are intentional removal references. No new
broken repository path was established.

**Validation:** all 50 cited names were checked against current repository paths
and their surrounding documentation sections. The register records path-context
evidence per row. No code change or runtime database operation was needed for
this batch.

## Audit 6 batch BK-0551–BK-0750

This 200-row pass contained 86 documentation-path heuristics, 11 setting-name
heuristics, 6 instruction-glob findings, and 97 admin sort/filter/search
suggestions.

- **BK-0551–BK-0636, documentation paths:** most references resolve under their
  owning app or test tree, are dotted helper symbols, generated crawl reports,
  local deployment TLS files, or explicitly historical paths that the docs say
  were removed. Corrected the live token reference in
  `docs/05-frontend/components.md` to the Sass entry point. The coverage map had
  three nonexistent test paths: security.txt coverage is actually in
  `tests/backend/seo/test_wellknown.py`; data-export test evidence was not
  found. BK-0629 was later rechecked against current source and confirmed as a
  disconnected PWA, not merely a test gap. It remained open pending product
  approval at that point; the approved implementation follow-up is recorded
  below.
- **BK-0637–BK-0647, setting names:** corrected
  `docs/04-backend/device-slots.md`; `DeviceConfig` no longer owns the package
  device limit, and `DEVICE_MAX_DEVICES_PER_USER` is not a current setting. The
  other names are test-local constants/paths or environment variables
  implemented by the backup/reset scripts.
- **BK-0648–BK-0653, instruction globs:** false positives from YAML frontmatter
  `applyTo` patterns and list syntax, not missing application routes or assets.
- **BK-0654–BK-0746, admin columns, filters, and search:** retained as deferred
  UX heuristics. Computed display columns are not inherently sortable, and the
  broad suggestions do not establish which filters/search terms staff need or
  whether exposing them is appropriate for read-only telemetry. No behavior
  change was justified without a measured staff workflow.
- **BK-0747–BK-0750, `AdPlacement` search:** query-plan-dependent. The admin
  currently searches four text fields; the audit supplied no production row
  counts or query plan. Switching substring search to prefix-only or adding
  indexes would change behavior or schema without evidence, so this remains
  deferred.

**Changes and validation:** corrected three documentation references and
recorded row-level evidence for all 200 IDs in the CSV: 99 false positives/no
defects, 2 documentation defects corrected, 2 open gaps, and 97 deferred admin
UX/performance proposals. CSV validation also repaired unquoted commas in
BK-0344–BK-0347 while preserving all source rows and original register text.
This batch made no application-code or schema changes; BK-0629 was accurately
identified as an unimplemented/disconnected PWA capability at the time, while
data export remains an open test-evidence gap.

**BK-0629 follow-up — approved PWA implementation:** after explicit
product-owner approval, added the site manifest, offline fallback, root-scoped
service worker, public-shell registration, generated PWA icons, and the
`PWA_ENABLED` kill switch. The worker precaches only Vite-manifest-resolved
same-origin build files, PWA icons, and the public offline page; it never stores
navigations or private/API/download responses. Private sections, firmware
downloads, `/d/` short links, APIs, static navigations, and media navigations
bypass offline handling. The disabled shell still registers the kill-switch
worker so it can unregister and remove only `mobofirm-static-*` caches. The
public feature catalog now records the approved scope.

**Validation:** `.venv\Scripts\python.exe -m pytest -q
tests\backend\core\test_pwa.py tests\frontend\test_pwa_browser.py` passed (**6
passed**), including enabled offline behavior, responsive fallback layout,
cache-boundary checks, and kill-switch cleanup. `npm run build:public`,
`npm run check:offline`, isolated `manage.py check` and migration consistency
checks, targeted Ruff checks, and JavaScript syntax checks passed. The VS Code
Problems panel reported no errors in changed source/test files. The full test
suite and full `npm run check` were not run.

## Audit 6 batch BK-0751–BK-0950

All 200 rows are `BE-ADMIN-SEARCH-FULLSCAN` candidates. They were checked
against the current admin search declarations and retained as
query-plan-dependent rather than treated as confirmed performance defects. No
production table sizes, representative PostgreSQL `EXPLAIN` plans, or
staff-search requirements accompany these findings. Django's default substring
search may not benefit from a B-tree index; changing it to prefix-only search
could also change existing staff behavior. Do not add indexes or rewrite search
until workload evidence identifies a useful, behavior-preserving remedy.

**Disposition:** 200 deferred; no code or schema changes. The CSV now records
per-row evidence for BK-0751–BK-0950.

## Audit 6 batch BK-0951–BK-1150

This batch contains 197 more admin search full-scan candidates, plus three
findings about `DownloadTokenViewSet`, `DownloadSessionViewSet`, and
`HotlinkBlockViewSet`.

- **BK-0951–BK-1147, admin search:** all 197 remain query-plan-dependent for the
  same reasons recorded in BK-0751–BK-0950. Across BK-0747–BK-1147, all 401
  search candidates have now been reviewed and deferred; none has been confirmed
  as a performance defect without workload evidence.
- **BK-1148, download-token list:** the view is authenticated and scopes
  ordinary users to their own tokens; staff can see all rows. It inherits the
  global `AnonRateThrottle` and `UserRateThrottle`, so the no-throttle claim is
  false. Pagination is absent, and the existing API test expects a raw JSON
  list. Keep open pending a response-compatibility decision before adding
  pagination.
- **BK-1149, download-session list:** this is read-only and admin-only, and also
  inherits global throttles. It has no paginator and could return an unbounded
  result. No in-repository client was found; check row volume and define the
  staff API contract before changing its response. Keep open.
- **BK-1150, hotlink-block list:** this is admin-only and inherits the same
  global throttles. The no-throttle claim is false; the register provides no
  volume or consumer evidence that pagination is needed, so no change is
  justified.

**Disposition and validation:** 197 query-plan candidates deferred, two API
pagination decisions open, and BK-1150's missing-throttle claim is a false
positive. The focused existing token API tests passed (**2 passed, 35
deselected**) and confirm the current owner-scoped, secret-redacted raw-list
behavior. No application-code or schema changes were made. The CSV retains all
10,227 rows and records evidence for BK-0751–BK-1150.

## Audit 6 batch BK-1151–BK-1350

- **BK-1151–BK-1166, API rate/pagination candidates:** all inherit the global
  DRF anonymous/user throttles, so the no-throttle premise is false. Ten
  collection endpoints have no paginator and remain open pending
  response-contract/page-size decisions: published verification reports,
  firmware diffs, creation requests, staff profile lists, following, and
  activity feeds. The active-tester and published-changelog lists are deferred
  because no scale evidence supports changing their response shape. The
  moderation action and three auth endpoints are not collection lists, so
  pagination is inapplicable.
- **BK-1167–BK-1170, stale boundary entries:** removed four unused allowances
  from the measured import baseline and removed `devices` from the documented
  `core` cleanup/dashboard imports. The current import graph now has 94 edges,
  all within the 94-edge baseline.
- **BK-1171–BK-1178, dry-run suggestions:** added `--dry-run` to the WordPress
  importer and automation-user command. The latter now also refuses to rewrite
  an existing account unless it has the reserved automation email and no usable
  password or staff/superuser privileges. `audit_static` is read-only,
  `import_devices_csv` already previews by default and requires `--confirm`, and
  the other seed/rebuild commands are idempotent or recompute derived values.
  The logo importer still writes database/files and performs remote requests
  without a no-write preview; that remains open.
- **BK-1179–BK-1197, command tests:** the WordPress importer already had an XML
  rejection test and now has dry-run/no-write coverage. Eighteen other commands
  remain coverage candidates; no direct test invocation was found in the
  repository search. Service-level tests may exist, so add CLI tests only where
  command behavior needs its own guarantee.
- **BK-1198–BK-1350, cross-app coupling:** all 153 listed edges are live and
  already present in the measured baseline. They are existing architecture
  dependencies, not new uncontracted imports introduced by these findings;
  retain them for owner-led contract extraction rather than treating every
  current edge as a newly confirmed defect.

**Related boundary repair:** resolved BK-0001 by moving user signup referral
validation/capture behind the `referral.api` contract and a `users` gateway.
Blog firmware summaries now use the public firmware API for related
driver/tool/guide data instead of importing `firmwares.driver_catalog` directly.
The four stale allowlist entries were removed. The boundary contract and
integration tests passed.

**Validation:** focused backend tests passed (**38 passed**), targeted Ruff
check and formatting passed, and `manage.py check --settings=app.settings.test`
passed. No migration or runtime-database operation was performed. The CSV
preserves **10,227 unique rows and 13 columns**, with per-row evidence recorded
through BK-1350.

## Audit 6 batch BK-1351–BK-1550

- **BK-1351–BK-1436, cross-app coupling:** all 86 reported import layers are
  live in the current import graph and already present in
  `tests/backend/app_boundaries_baseline.py`; none is an unbaselined edge. They
  remain architecture-debt candidates for owner-led contract extraction, not
  newly confirmed defects.
- **BK-1437–BK-1550, complexity heuristics:** all 114 named functions/classes
  still exist in the cited current source files. The reported CC/rank values are
  structural maintainability signals, not demonstrated behavior defects. Radon
  is unavailable in the repository environment for independent metric
  reproduction; avoid broad refactoring until a concrete failure or bounded
  maintainability need is established.

**Validation:** `tests/backend/test_app_boundaries.py` passed (**5 passed**);
the current graph matched all 86 listed dependency layers, and AST checks found
all 114 complexity targets. No source or schema changes were made. The CSV
retains **10,227 unique rows and 13 columns**, with evidence recorded through
BK-1550.

## Audit 6 batch BK-1551–BK-1750

- **BK-1551–BK-1685, complexity heuristics (135 rows):** AST checks found every
  named function/class in the current cited source. Radon is unavailable, so the
  historical CC/rank values were not independently reproduced. Complexity scores
  are maintainability signals, not demonstrated behavior defects; defer broad
  refactoring until a concrete failure or bounded need is established.
- **BK-1686–BK-1702, long-file candidates (17 rows):** current source lengths
  were measured. Sixteen remain above 1,000 lines; BK-1694 is now 982 lines
  versus the historical 1,025, so its reported size is stale. The register does
  not specify a threshold or bounded refactor for these rows; retain them as
  deferred structural candidates.
- **BK-1703–BK-1735, long-function candidates (33 rows):** every named function
  exists in the current AST; current function spans were recorded in the CSV and
  remain over 100 lines. These are maintainability candidates, not proof of
  incorrect behavior.
- **BK-1736–BK-1750, many-parameter candidates (15 rows):** every named function
  exists; current AST counts range from 9 to 17 parameters. BK-1747 and BK-1748
  now have 10 and 12 parameters respectively, one more than their historical
  counts. Defer signature refactors until a bounded behavior-preserving design
  is justified.

**Validation:** AST verification covered **200/200 rows across 110 source
files** with no missing files or symbols. Current file lengths, function spans,
and parameter counts were recorded per row. Radon was unavailable, so CC/rank
was not recalculated. All 200 rows are explicitly deferred/recheck
maintainability candidates; no behavior defect was established and no
source/schema change was made for this batch. The CSV retains **10,227 unique
rows and 13 columns**, with current evidence through BK-1750.

## Audit 6 batch BK-1751–BK-1950

- **BK-1751–BK-1752, parameter-count heuristics:** AST confirms both targets and
  the reported current counts (9 and 12). These are maintainability signals, not
  demonstrated behavior defects.
- **BK-1753–BK-1901, choice fields without database checks (149 rows):** all
  named model fields still declare Django `choices`, and none has a
  corresponding model `CheckConstraint`. A read-only scan of the confirmed local
  database found **zero stored values outside those choice sets**. Database
  checks may harden future direct writes, but adding 149 constraints requires an
  approved migration and rollout/data plan; no current invalid data justifies
  that broad schema change.
- **BK-1902–BK-1950, cross-app foreign keys (49 rows):** every reported
  source/target and `on_delete` behavior matches current model metadata, and all
  49 fields retain database referential constraints. These are live
  ownership-boundary relationships, not broken references. Replacing them with
  unverified ID-only links would weaken integrity and needs a separately
  approved architecture plan.

**Validation:** checked **200/200 rows**: two AST parameter counts, 149 choice
fields/model constraints plus a read-only local-data value scan, and 49
cross-app FK targets/delete policies/database constraints. No mismatches or
invalid stored choice values were found. All 200 rows are deferred
proposals/architecture candidates; no source or schema change was made for this
batch. The CSV retains **10,227 unique rows and 13 columns**, with current
evidence through BK-1950.

## Audit 6 batch BK-1951–BK-2450

All **500 findings** now have row-level current evidence and a disposition in
the CSV.

- **BK-1951–BK-2087, cross-app foreign keys (137):** current Django metadata
  matches every reported target, `on_delete` policy, and enabled database
  constraint. These are existing architecture-boundary candidates; replacing
  them with ID-only links would weaken referential integrity and needs an
  approved design. Defer.
- **BK-2088–BK-2090, generic-relation indexes (3):** BK-2088 is covered by
  `SEOModel`'s unique `(content_type, object_id)` constraint (false positive).
  `SeoEntity` and `ActivityFeed` have no equivalent pair index, but no measured
  query-plan or workload evidence justifies adding one; defer.
- **BK-2091–BK-2198, JSON validators (108):** all 108 findings still identify
  JSONFields without field-level validators. The register gives no expected
  schema or invalid-value case, and the fields hold varied payloads. A missing
  validator alone is not a behavior defect; define and validate each field at
  its owning write boundary rather than adding blanket validators. Defer.
- **BK-2199–BK-2209, nullable booleans (11):** null is intentionally used for
  unknown status, inherited quota entitlements, or environment-backed settings;
  current services/admin code distinguishes those states. False positives; do
  not make these fields non-null.
- **BK-2210–BK-2314, ordering indexes (105):** current `Meta.ordering` matches
  all reported fields, and none has a leading/field index. These remain
  query-plan-dependent performance candidates; there is no latency or workload
  evidence to support bulk index creation. Defer.
- **BK-2315–BK-2414, overlapping indexes (100):** current model metadata
  confirms every reported shorter index and prefix-compatible composite
  index/constraint. Prefix overlap alone does not prove the shorter index is
  unused; dropping indexes requires representative PostgreSQL plans and workload
  evidence. Defer.
- **BK-2415–BK-2433, `unique_together` (19):** each current model still declares
  the reported uniqueness contract. `unique_together` remains supported;
  replacing it with `UniqueConstraint` is optional schema modernization, not a
  demonstrated correctness fix. Defer.
- **BK-2434–BK-2440, type-ignore findings (7):** five cover an optional Amazon
  PA-API SDK import and two document dynamic `HttpRequest.device` attributes.
  These are typing-boundary candidates, not demonstrated runtime failures; defer
  until a supported type contract exists.
- **BK-2441–BK-2443, dependency versions (3):** these are not direct manifest
  pins or selections in a Python lockfile; evaluate upgrades through the owning
  parent dependency and compatibility tests. Defer. BK-2444's Redis 8.2
  suggestion conflicts with the declared `redis>=5,<7` support range (false
  positive).
- **BK-2445–BK-2464, command documentation (20):** all 20 current command
  classes already define `BaseCommand.help` or a class docstring; false
  positives.
- **BK-2465–BK-2755, model-field help text (291):** four candidates already
  declare `help_text` and are false positives. The other 287 are real
  missing-help-text declarations, but adding descriptions requires
  field-by-field staff-UX review and changes migration state; defer this broad
  P4 proposal.
- **BK-2756–BK-2950, function/class docstrings (195):** current source contains
  the referenced symbols without docstrings. This is a real
  documentation-quality gap, but no blanket requirement or concrete
  behavioral/API documentation need was established; defer rather than adding
  generic docstrings across unrelated modules.

**Disposition and validation:** **482 deferred**, **18 false positives/no
defects**, **zero confirmed behavior defects or code fixes** in BK-2451–BK-2950.
The current AST confirms all 14 command candidates expose CLI help or a class
docstring; all 291 field candidates resolve across the split model modules, with
four already having `help_text`; all 195 referenced functions/classes remain
undocumented. The audit rule's source locations are not always current, so
symbol names were checked when line numbers had shifted. No source/schema
change, migration, or database operation was made. The CSV retains **10,227 rows
and 13 columns**, with per-row evidence recorded through BK-2950.

## Audit 6 fifth verification pass: BK-2951–BK-3450

This 500-row batch contains only `BE-DOC-FUNC-NO-DOCSTRING` P4 findings. Current
AST checks confirmed 498 referenced functions/classes exist without docstrings.
BK-3163 and BK-3164 point to imported `ToolCategorySeed` and `ToolSeed` types
whose defining classes already have docstrings in
`apps/firmwares/seed_data/types.py`; those two are false positives.

**Disposition and validation:** **498 deferred**, **2 false positives/no
defects**, **zero confirmed behavior defects or code fixes**. Broadly adding
docstrings across hundreds of unrelated functions is not justified without
concrete documentation requirements. No source/schema change, migration, or
database operation was made. The CSV retains **10,227 rows and 13 columns**,
with per-row evidence recorded through BK-3450.

## Audit 6 sixth verification pass: BK-3451–BK-3950

This 500-row batch contains 469 function/helper/method docstring heuristics and
31 model-field unit-label heuristics. Current AST checks confirmed all 469
symbols exist without docstrings; these remain broad P4 documentation proposals.
Of the numeric fields, 29 already encode their unit or counted quantity in the
field name. BK-3808 (`FeedConfig.last_size`) and BK-3811
(`PendingFirmware.file_size`) are byte counts in current callers, but their
field names do not say so; defer these two low-priority staff-label proposals
for field-specific UX review.

**Disposition and validation:** **471 deferred**, **29 false positives/no
defects**, **zero confirmed behavior defects or code fixes**. AST inspection
resolved all model fields; focused caller inspection confirmed the two ambiguous
sizes are measured in bytes. No source/schema change, migration, or database
operation was made. The CSV retains **10,227 rows and 13 columns**, with per-row
evidence recorded through BK-3950.

**Disposition and validation:** **481 deferred**, **19 false positives/no
defects**, **zero confirmed behavior defects or code fixes** in this batch.
Django model-registry checks verified all 137 FK contracts, 108 JSONField
declarations, 105 ordering declarations/index states, 100 index-prefix
candidates, and 19 uniqueness declarations. The six command help strings and
nullable-boolean consumers were inspected in source. No source/schema change,
migration, or database operation was made; this batch did not justify a safe
behavioral fix. The CSV retains **10,227 rows and 13 columns**, with per-row
evidence recorded through BK-2450.

## Audit 6 seventh verification pass: BK-3951–BK-4450

All 500 findings are P4. Current AST/source checks confirmed the missing
docstrings, 47 undocumented settings, and 49 toggle fields without `help_text`;
these remain scoped documentation/UX proposals. The ten app-documentation
findings are false positives because ownership and integration seams are
documented centrally in `docs/04-backend/django-app-boundaries.md`. Standalone
installation remains a separate, unverified architecture goal.

The 106 duplicate-code/literal/window candidates and 58 cache-header candidates
remain deferred: static similarity does not establish semantic equivalence, and
there is no universal cache-header defect across the public routes. Ten direct
environment reads are intentional bootstrap, build-metadata, or configuration
parser boundaries. Eight distribution-video executable/worker overrides need a
focused configuration-ownership decision. All six flagged `.env.example` values
have current consumers. The two published events have no in-repository
subscriber; consumer ownership remains unresolved.

Of the seven HTTP-method findings, six read-only routes now use `require_safe`
and accept GET/HEAD while rejecting POST. The password-rules endpoint is a false
positive: it intentionally requires a CSRF-protected POST.

**Disposition and validation:** **467 deferred**, **27 false positives**, and
**6 implemented**. Focused endpoint tests passed (**71 passed, 17 subtests**);
password-rules tests passed (**23 passed**); Ruff passed for the changed Python
files. No migration or database operation was performed. The CSV retains
**10,227 rows and 13 columns**, with per-row evidence through BK-4450.

## Audit 6 eighth verification pass: BK-4451–BK-4950

All 500 findings are P4: 3 DEFECT, 370 RISK, and 127 UPGRADE. Two route/privacy
defects were fixed. BK-4451 marks the session-backed email-verification page
`never_cache`, preventing anonymous pending-email state from being cached.
BK-4790 replaces the raw client IP in promotion-view cache keys with a
project-keyed HMAC and keeps the existing 30-minute deduplication behavior.

Twenty-five ORM findings are false positives: the current expressions already
use `QuerySet.exists()`. BK-4789 is also a false positive because firmware
analytics persist a day-scoped HMAC, not the raw client IP. Sixteen security
lint candidates are false positives: randomness is non-cryptographic, digests
are used for presentation, and subprocess calls use argv lists without a shell.

The remaining 456 findings are deferred proposals/rechecks. This includes 159
migration lock heuristics that need PostgreSQL table-size/deployment evidence,
35 historical performance/cache candidates needing a current workload baseline,
70 non-security lint suggestions, 32 model-structure signals, 39 signal
registration suggestions, 32 task retry suggestions, and 89 static
module-reachability candidates. None establishes a current behavior failure.

**Disposition and validation:** **456 deferred**, **42 false positives**, and
**2 implemented**. Promotion page tests passed (**35 passed**); email
verification/authentication tests passed (**36 passed**). Changed-file Ruff,
Django system checks, and migration consistency checks passed. Repo-wide Ruff
still reports 13 findings (one SIM114 and 12 migration-class RUF012 reports). No
runtime migration or database operation was performed. At the end of that pass,
the CSV retained **10,227 rows and 13 columns**, with evidence through BK-4950.

## Audit 6 final verification pass: BK-4951–BK-5114

The final **164** rows are all P4. Their rule groups are 68 static
module-reachability signals, 9 test-only sleeps, 36 cross-app template
references, 5 template-loop query heuristics, 2 multi-write transaction
findings, 17 missing return annotations, 7 URL-resolution/name heuristics, 11
governance enforcement proposals, and 9 type-checker configuration findings.

BK-5069 and BK-5070 are implemented: `purge_file_references` and `sync_registry`
now wrap related writes in `transaction.atomic`. Focused injected-failure
regressions verify rollback when a later write fails. The five template-loop
findings are false positives: seller profile relations and order items are
prefetched, while Django changelist filter specs are an in-memory list. The
seven URL findings are false positives: login/signup routes intentionally
redirect to app-owned flows, password reset is intentionally gated, the Google
token endpoint is intentionally closed, the pricing alias is preserved for
compatibility, one match is a filename-validation regex rather than a URL, and
the reset-path string is not an unnamed route defect.

The remaining **150** findings are deferred rather than blindly changed. Static
import reachability does not establish dead modules; test sleeps belong to
browser-lock polling or controlled slow stubs; cross-app template references are
UI integration rather than Python imports; return annotations are typing work;
and governance/type-checker findings need an approved enforcement/configuration
decision.

**Disposition and validation:** **150 deferred**, **12 false positives**, and
**2 implemented**. The initial focused run found that two audited quota-override
bulk-delete tests conflicted with the shared admin default-deny rule. The two
override admins now explicitly opt into `delete_selected`, and the default
contract test checks that opt-in is required. Targeted regression verification
is in progress. Changed-file Ruff, Django checks, and migration consistency
checks passed; no migration or database operation was performed. The Problems
panel currently reports **1,776 diagnostics**, so workspace diagnostics are not
clean. The CSV retains **10,227 rows and 13 columns**, with per-row evidence
through BK-5114.

## Consolidated remaining work after BK-5114

The CSV is the exhaustive row-level source; the groups below summarize its
current dispositions, not a claim that every historical scan candidate is a live
defect.

| State | Rows | How to treat the remainder |
| --- | ---: | --- |
| Historical/unrevalidated | 5,108 | No current-worktree verdict. Prioritize P2/P3 and rerun each rule against current code before editing. |
| Open, blocked, or explicit decision/coverage gap | 94 | Preserve as active until a listed owner, compatibility, workload, or deployment decision/evidence closes it. |
| Deferred/recheck proposal | 4,327 | No observed defect or approval for a bulk change; revisit only with the evidence/decision stated in each row. |
| False positive/no defect | 556 | Keep the evidence; do not implement the historical heuristic. |
| Implemented/fixed | 142 | Source/test evidence is recorded per row; migrations marked unapplied remain unapplied. |

Largest **historical/unrevalidated** clusters include hard-coded public text
(1,761), model help text (544), CSS spacing tokens (286), model text (259),
attribute text (236), template dead-block candidates (112), validation text
(109), message text (106), and template includes in loops (102). Reasons vary:
English-only scope, changed tokens/templates, or static heuristics; these must
be rechecked before bulk work.

Largest **deferred** rule families include missing docstrings (856),
query-plan-dependent admin search (397), field-help UX (287), measured cross-app
import edges (239), cross-app foreign keys (186), maintainability signals (183),
migration-lock risk (159), database choice constraints (149), complexity signals
(114), JSON validation candidates (108), static duplication (106), and missing
ordering-index candidates (105). These are suggestions, not independent defects:
docs and help need accurate requirements; search, indexes, and migration locks
need PostgreSQL workload/plan evidence; app/FK decoupling needs an approved
ownership design; complexity and duplication need a behavior-preserving refactor
case.

The remaining **decision/evidence** items are not safe to guess:

- **API response compatibility:** BK-1148–BK-1149 and BK-1151, BK-1154,
  BK-1156–BK-1163 need an owner-approved pagination/page-size contract; the
  admin-only session endpoint also needs a retention contract. The DRF defaults
  currently provide throttling but no global pagination.
- **Public identity:** BK-0123–BK-0124 expose identifiers; decide whether that
  is an intentional public contract before changing serializers/consumers.
- **Historical data preservation:** BK-0402, BK-0409–BK-0410, BK-0413–BK-0414,
  BK-0417–BK-0425 need an explicit preserve/archive/delete decision. Also see
  the blocked `audit-migration-preservation` todo for BK-0351, BK-0368,
  BK-0372–BK-0377, BK-0395–BK-0400, and BK-0413–BK-0425. No runtime database was
  inspected or migrated.
- **Deployment controls:** BK-0260 needs a reviewed multi-platform base-image
  digest and update policy; BK-0263 needs a connection/fairness policy; BK-0264
  needs host/service capacity targets. BK-0265–BK-0267 currently harden the
  app-container anchor only; Docker is unavailable for Compose/runtime
  validation, and other services need service-specific writable paths before
  being switched to read-only roots.
- **Database performance:** BK-0198 and BK-0244 need representative PostgreSQL
  query plans and workload evidence before adding indexes.
- **Scope/coverage:** BK-0631 was reclassified as deferred: account data export
  is neither implemented nor an approved feature, so a missing test for it is
  not a current coverage defect. The traceability map now states this boundary.

The supplied **button taxonomy** is a separate user-provided design
recommendation, not an Audit 5/6 finding. It is now implemented in the shared
public/console button styles and console button components: action intent
(`primary`, `positive`, `caution`, `destructive`, `informational`, `neutral`,
`minimal`) is independent of hierarchy (`solid`, `soft`, `outline`, `ghost`,
`link`). Existing Bootstrap variants remain supported; icon-only remains a
compactness option with an accessible name rather than a visual hierarchy.
Browser checks cover all 35 intent/hierarchy combinations in both themes on both
shells, including text contrast. Existing buttons were not recolored
heuristically.

## Confirmed remediation follow-up

- **BK-1175 — brand-logo command preview:** added
  `download_brand_logos --dry-run`. It reports planned brand creates/updates,
  logo writes, CDN calls, placeholders, and skips without making network
  requests or database/filesystem writes. The regression test verifies unchanged
  existing records, no new record/output directory, and no CDN access.
- **Download-timer 410 — session todo:** an expired token now produces a
  terminal, actionable message (“This download session expired. Reload this page
  to start a new session.”), disables both gated actions, and stops heartbeat
  retries. Backend expiry/browser-binding tests and a Chromium
  route-interception regression verify the behavior; the todo is marked done.
- **Icon registry:** FE-0001/FE-0002 are false positives because `user-x` maps
  to the already registered `UserX`. The icon-contract test found a separate
  missing `file-plus-2`; registered Lucide `FilePlus2` and verified the template
  icon contract.

**Validation:** `.venv\Scripts\python.exe -m pytest -q
tests\backend\firmwares\test_download_brand_logos.py` passed (**1 passed**);
targeted download-flow tests for expired and foreign-browser tokens passed (**2
passed, 36 deselected**); `tests\frontend\test_download_timer_browser.py` passed
(**2 passed**); the template-icon contract and logo preview tests passed (**2
passed**). Targeted Ruff check/format passed; `npm run build:public`,
`manage.py check --settings=app.settings.test`, and
`manage.py makemigrations --check --dry-run --settings=app.settings.test`
passed. No migration or database operation was performed.

## Recommended implementation queue

1. **Keep privacy scope bounded**: firmware analytics anonymization, migration
   tests, and 90-day cleanup are verified in the worktree. Do not migrate
   runtime PostgreSQL. Decide separately whether operational
   `DownloadToken`/`DownloadSession` identifiers and push-subscription
   User-Agent need a policy.
2. **Close current correctness gaps**: constrain public API identity exposure
   and resolve the health metadata docs/test disagreement. The icon registry
   findings are resolved and remain covered by contract tests.
3. **Re-measure historical runtime claims**: sitemap query count, app-off route
   matrix, response cache/Vary headers, stale-GFK CRUD rendering, and full
   frontend HTML/console size. Update statuses based on actual test output.
4. **Finish quality gates**: rerun CI-relevant tests, Stylelint (120 known
   findings remain), djLint, CSS coverage, Django checks, migration consistency,
   and Problems. Do not state zero diagnostics unless the Problems panel and
   configured checks confirm it.
5. **Triage register at rule-family scale**: prioritize verified P2/P3 behavior,
   then inspect each grouped heuristic before edits. Translation work remains
   deferred under English-only launch; static complexity/docstring/index counts
   are not all defects.
6. **Only then consider optional modernization**: image pipeline,
   RTL/localization, admin density/saved views, HTMX boosting/SSE/morphing,
   security reporting, schema constraints, app extraction, and third-party
   frameworks require explicit scope and acceptance criteria.
7. **Resolve API pagination decisions BK-1148–BK-1149 and BK-1151, BK-1154,
   BK-1156–BK-1163.** Confirm backward compatibility and a page-size/deprecation
   contract before changing raw-list responses.
8. **Continue bounded reconciliation from the remaining historical/unrevalidated
   rows.** The Audit 6 register ends at BK-5114; do not queue BK-5115 or invent
   a BK-5450 range. BK-0214 and BK-0220 have generated migrations that remain
   unapplied; BK-0244 still needs workload evidence. Digest pinning and
   Nginx/Compose capacity limits need operational decisions.

### Browser-validation note

The full `tests/frontend/test_admin_console_crawl.py` attempt exposed existing
crawl-harness/preflight failures before the browser group crawl could finish:
route sampling cannot construct arguments for several distribution/import
routes, and preflight reports 33 status mismatches, including MFA/login
redirects, GETs to POST-only routes, and the DownloadToken stale-ContentType
error now covered by a backend regression. A focused distribution-group crawl
was subsequently attempted but remained silent for five minutes and was stopped.
This pass therefore has focused backend regression coverage, but **not** a
completed console browser crawl. The repository-wide `npm run check` is also
currently blocked by 120 existing Stylelint findings; both Vite bundles build
and `npm run check:offline` passes.

## Repository-shape constraints

Current workspace inventory says Django and Python/frontend manifests are
present; Flutter manifest and Android project are absent. Do not create
mobile/Android work based on these reports. Preserve the 21 installed app
ownership boundaries and the approved public/staff frontend shells.

## Appendices

- [Full row-preserving Audit 5 + Audit 6 register
  CSV](./audit5-audit6-findings-register.csv): 10,227 detailed rows with source
  ID, file, line, original row, and reconciliation state. Rows not specifically
  evidenced above remain historical/unverified, not asserted defects.
- Narrative source documents: Audit 5 PART00–PART04 and Audit 6 PART00–PART04,
  listed in the user-provided attachment set. The CSV preserves the line-level
  registers PART05–PART08 (Audit 5) and PART05–PART09 (Audit 6).
