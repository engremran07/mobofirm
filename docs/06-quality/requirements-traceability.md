# Requirement-to-Test Traceability

This is a current coverage map, not a claim that every route or feature is
tested. Requirement IDs refer to the code-derived draft catalog in
`../01-product/feature-catalog.md`; product approval is pending.

| Requirement | Existing test evidence | Coverage status and known gaps |
| --- | --- | --- |
| REQ-USR | `tests/backend/users/` (`test_users.py`, `test_authentication.py`, `test_mfa.py`, `test_security_hardening.py`, `test_post_redirects.py`, `test_profile_completion.py`, `test_social_providers.py`, `test_my_files.py`, `test_my_contributions.py`); `tests/frontend/test_auth_forms_browser.py` | Rate limits, profile ownership/creation, following identity, notification contract, authentication lifecycle with verified-email gating, MFA, POST-redirect-GET, profile completion, social providers and the "My contributions" hub (formerly "My files"). Open: every notification route and the social-account APIs. |
| REQ-DEV | `tests/backend/devices/` (`test_devices.py`, `test_device_enforcement.py`, `test_device_login_flow.py`, `test_os_identity.py`, `test_slot_resets.py`, ...); `tests/backend/integrations/test_users_device_login.py`; `tests/frontend/test_device_os_identity_browser.py` | Registration, platform-credential OS identity, policy enforcement, slots and resets, login integration and the browser flow. Open: concurrency and notification failure paths. |
| REQ-ADS | `tests/backend/ads/` (`test_ads.py`, `test_ads_hardening.py`, `test_placement_manager.py`, `test_rewarded_ads.py`, `test_zones.py`) | Consent-aware fill, clicks and rotation, placements, rewarded ads and hardening. Open: affiliate flows and provider failures. |
| REQ-BLOG | `tests/backend/blog/`; `tests/backend/integrations/test_firmware_blog_inventory.py`; `tests/backend/integrations/test_blog_hubs.py`; `tests/frontend/test_blog_browser.py` | Listing/search/filters/paging, article rendering and sanitising, privacy, editorial permissions and workflow, scheduled publishing, JSON APIs, feeds/sitemap, topic generation, hubs and browser behaviour. |
| REQ-COM | `tests/backend/comments/`; `tests/frontend/test_blog_browser.py` | Screening rules, submission, threading, votes, reports, edits, moderation queue, notifications and the accessible form. |
| REQ-FW | `tests/backend/firmwares/` (`test_firmwares.py`, `test_download_flow.py`, `test_access.py`, `test_moderation_services.py`, `test_api_and_uploads.py`, `test_public_catalog.py`); `tests/backend/integrations/test_firmware_blog_inventory.py`; `tests/backend/storage/` | Download tokens, gate, daily limit, hotlink block, authorized routing, upload permissions, staff review and a live listing that excludes unreviewed records, plus storage integrity (SHA-256 verification). Open: malware scanning (not built) and every remaining API path. |
| REQ-TAG | `tests/backend/tags/` | Automation (curated catalog tags, idempotent sync, promotion), views and staff tools (review, confirmed merge, duplicates, keywords), tagging service and regressions. |
| REQ-MOD | `tests/backend/firmwares/test_moderation_services.py`; `tests/backend/blog/test_post_workflow.py`; `tests/backend/comments/test_comment_decisions.py`; `tests/backend/tags/test_tag_admin_actions.py`; `tests/backend/integrations/test_governance_app_removed.py` | Replaces the retired `REQ-GOV`: moderation is app-owned (see `../01-product/feature-catalog.md`). Approve/reject/withdraw, workflow transitions, reviewer/time/reason, idempotency and the guard that the `governance` app stays removed. Open: concurrency and every invalid transition. |
| REQ-CORE | `tests/backend/core/` (`test_core.py`, `test_operations.py`, `test_middleware.py`, `test_production_settings.py`, `test_search_*.py`, `test_event_bus_isolation.py`, `test_event_bus_contract.py`, `test_correlation_logging.py`, `test_app_registry_requests.py`, `test_runtime_config.py`, `test_security_headers.py`, `test_core_models_and_tasks.py`); `tests/backend/integrations/test_app_registry_labels.py`; `tests/backend/test_app_boundaries.py` | Retention scope and dry-run, operations, middleware, production settings, the shared search engine, the event bus delivery contract, correlation ids, the per-request registry memo, runtime-configuration and key validation, security headers and app boundaries. Open: metrics sink / alerting on the bus failure counters and product-approved PWA acceptance coverage. |
| REQ-SEO / REQ-SET / REQ-STO | `tests/backend/seo/` (including `test_wellknown.py`); `tests/backend/site_settings/`; `tests/backend/storage/` | Resolver, sitemaps and robots, SafeFetcher, crawler/scan/issues, site settings, security.txt, storage locations and integrity. PWA coverage is in `tests/backend/core/test_pwa.py` and `tests/frontend/test_pwa_browser.py`. Account data export is not implemented or an approved feature; define and approve its requirements before treating absent tests as a coverage defect. |

## Current suite inventory

The root suite is collected from `tests/backend/<app>/` (grouped by owning app,
with cross-app contracts in `tests/backend/integrations/`, plus the root-level
boundary, template-inventory, frontend-contract and URL-smoke checks) and
`tests/frontend/` (Playwright browser checks). Counts change with every wave;
get them from `pytest --collect-only -q` and `scripts/application_map.py`, not
from this document. Several apps still have partial coverage. Treat the gaps
above as open quality work; do not close them without focused tests and a
product-approved acceptance map.

All automated test discovery is rooted in `tests/backend/` and
`tests/frontend/`. No application-local test directory is authoritative. The
public and admin shells are rendered from the Django templates under
`templates/` and each app's `templates` directory; browser-visible rendering is
covered by the Playwright checks above, and final visual calibration remains a
product/design review item.

## Change rule

For each new requirement, record an ID, owning app, acceptance criterion, and
specific test before implementation. Update this map when tests or scope change.
A whole-suite pass does not replace requirement-level evidence.
