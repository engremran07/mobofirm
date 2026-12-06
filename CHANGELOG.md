# Changelog

Notable project changes are recorded here. Versions follow Semantic Versioning,
and release notes follow Keep a Changelog.

## [Unreleased]

### Added

- Add an owner-dispatched release pull request workflow that prepares reviewed
  SemVer and changelog changes without publishing or deploying.
- Add account erasure by anonymisation in place (audit F-041;
  `apps/users/services/erasure.py`). `users` owns the orchestration: a staff
  dialog "Erase account" (permission `users.anonymize_account`, reason and typed
  phrase) and a self-service page `/users/account/erasure/` (password, verified
  email, one-time emailed link, 14-day grace period, cancel any time; settings
  `ACCOUNT_ERASURE_GRACE_DAYS`, `ACCOUNT_ERASURE_MAX_ATTEMPTS`,
  `ACCOUNT_ERASURE_BLOCKED_MAX_DAYS`) run the same atomic, idempotent service:
  identity and credentials are scrubbed (`erased-<id>@erased.invalid`, unusable
  password, inactive, `CustomUser.anonymized_at`), profile, follows, activity,
  notifications, push, security question, MFA, email addresses, social accounts,
  API tokens and stored sessions are deleted, admin history text is blanked, and
  every other app is asked through `AppService` exports
  (`erasure_blockers(user)`, `anonymise_user(user)`; wallet already implements
  them, the rest are reported as gaps and end the request as "partial").
  Failures roll everything back and are retried a bounded number of times;
  blockers wait without using attempts and fail terminally after 30 days.
  Tombstone/audit table `AccountErasure` (counts only, no personal data), Celery
  task `users.process_account_erasures` and
  `manage.py process_account_erasures`. Migration `users/0008_account_erasure`.
- Gate every sign-in on the device policy through one seam (audit F-004;
  `apps/users/services/device_gate.py`): web password, MFA completion, every
  allauth login (social callback, email link, email code, sign-up) via
  `CustomAccountAdapter.login`, API password and Google token; the devices
  contract is reached only through `AppService`, an installed-but-broken
  contract fails closed and a missing devices app enforces nothing.
- Users hardening from the app audit: the profile-completion gate can no longer
  be skipped with `HX-Request`/`X-Requested-With`/JSON headers (F-028: HTMX gets
  `HX-Redirect`, AJAX/JSON gets a 403 JSON body); TOTP codes and recovery codes
  are single use under concurrency (F-035: a conditional UPDATE of the last used
  time step, a locked re-read for recovery codes); staff MFA also binds the API
  sign-in and the disable action (F-015); the social provider/posting APIs need
  the per-model permissions and never echo exception text; profile and password
  forms validate input, rate limit the current-password check and revoke API
  tokens on a password change; limiter keys and IPs no longer reach the logs;
  the contribution list queries once per category and the notification list is
  paginated.

- Harden the credits ledger (audit F-020, F-041; `apps/wallet`,
  `wallet-economy.md`). Model guards: ledger rows are insert-only (a save that
  reuses a primary key is refused; queryset `bulk_create`/`bulk_update` raise
  too) and `Wallet.balance`/`held` can only be written inside
  `ledger_posting()`, so `Wallet.objects.update(balance=…)` and a stale full
  `wallet.save()` are refused. Migration `wallet/0003_ledger_integrity` adds
  CHECK constraints (ledger direction and key, non-negative top-up/payout money,
  payout fee 0-100), indexes for the cap/cooldown and reconcile queries, the
  append-only `WalletRepair` audit model and, on PostgreSQL only, a reversible
  `BEFORE UPDATE/DELETE` trigger that refuses any change to a ledger money
  column (`note` changes only in the erasure window, `actor` can only be
  cleared). `reconcile()` (read-only) compares every wallet's balance, held
  credits and last `balance_after` with the ledger and open escrow holds,
  re-checking under the row lock;
  `manage.py reconcile_wallets [--deep] [--fail-on-drift]`, the Celery task
  `apps.wallet.tasks.reconcile_wallets` (time limited, structured
  `alert=wallet_reconcile_drift` ERROR logs) and the explicit audited
  `manage.py repair_wallet` (dry run by default, permission, reason and
  idempotency key). Account erasure contract `apps.wallet.api.erasure_blockers`
  / `anonymise_user` scrubs personal text around the ledger and keeps every
  amount and balance. New `reward_rules()` read-only contract.
- Per-object rewards now lock their rule row so one object pays one recipient
  even under parallel requests; a replayed `spend` key returns the first charge
  after a price, discount or sink change; `format_currency` and `to_credits`
  round half up and keep float input exact; daily/monthly reward windows follow
  the project time zone; staff admin: wallets, top-up and payout records can no
  longer be saved from a form (actions only), `WalletRepair` is listed
  read-only.
- Add a free, local motion video engine for TikTok, YouTube Shorts and Reels
  (`apps/distribution/video/`, `distribution-video.md`): HTML/CSS/SVG templates
  drawn frame by frame in headless Chromium on a deterministic clock and encoded
  with ffmpeg (H.264 yuv420p BT.709 faststart, 1080x1920 at 30 fps, also 1:1 and
  16:9, 15 to 45 s) with a procedurally generated music bed, optional offline
  voice-over (Piper or espeak-ng), word-timed burned captions, loudness
  normalised to -14 LUFS, platform safe zones, a QR call to action and kinetic
  typography, counters, charts and parallax. Five template packs (firmware
  release, flashing guide, blog post, brand/chipset spotlight, weekly roundup)
  with A/B hooks. No paid API, stock service or key is used.
- Enlist a draft video for every published post and verified firmware after
  commit (idempotent, daily cap, never a storm on bulk import) and add
  **Distribution > Videos**: capability report with install guidance, queue with
  poster, inline preview, live progress, approve/reject, render again with
  another template or hook, bulk actions and scheduling to channels. Video
  platforms only ever receive a video staff approved; the old automatic
  slideshow is no longer posted. Renders run in Celery (or a detached local
  process) under a hard timeout that kills Chromium and ffmpeg, retry twice,
  then fail with a reason. Migration `distribution/0006_motion_video_jobs`.

- Add the pricing ladder and ad unlocks, configured in the package builder (tab
  "Ads & unlocks") and shown as rows on `/pricing/` from the same
  `shop.PackageTier` fields: `unlock_by_ads_free` / `unlock_ads_free` (default
  3), `unlock_by_ads_featured` / `unlock_ads_featured`,
  `unlock_cooldown_seconds`, `unlock_daily_cap`. An over-allowance account can
  unlock ONE free or featured file by watching N rewarded ads: new shop
  `AdUnlockTicket` / `AdUnlockProgress` (one ticket per user and file, one step
  per rewarded view, cooldown, daily cap, 60-minute ready window, redeemed once
  by the download, consumes no allowance), new rewarded reward type
  `download_unlock` with a pluggable `RewardHandler` seam
  (`RewardedAdView.reference`, `apps/ads/unlock_bridge.py`), a state-aware panel
  on the file page (`shop:unlock_panel`, `shop:unlock_start`, HTMX, no native
  dialogs), a read-only "Ad unlocks" staff list and the shortener skipping files
  the viewer unlocked. Ad-free packages never see offers; `direct_links` still
  removes the shortener. Migrations `shop/0004`, `shop/0005`, `ads/0011`.
- Extend `seed_packages` to Free / Silver / Gold / Platinum (Premium and
  existing rows are kept; Free and Gold only receive the new ad fields while
  untouched) and create a disabled "Download unlock" rewarded ad.
- Add first-party import and export for the staff console
  (`apps/core/admin_import_export.py`, `ImportExportMixin` in `admin_base.py`,
  pages in `templates/console/import_export/`) on Brands, Models, Chipsets,
  Firmware (official), Flashing tools, Tool categories and Guide templates:
  streamed CSV/JSON (XLSX only when `openpyxl` is installed), exports of the
  current filter, the selected rows or everything with spreadsheet-formula
  escaping, and imports that go upload → dry-run preview → confirm → one atomic
  apply with an audit entry, idempotent natural keys, 5000-row / 2 MB limits and
  per-model add/change/view permissions. Imported firmware becomes a
  `PendingFirmware` through `submit_external_firmware` and is never verified;
  bulk writes refresh each automated post once after the commit.
- Add generated flashing tool and guide categories (`FlashingToolCategory.kind`,
  `parent`, `vendor`, `family`, `brand`, `os_key`, `is_auto`, `slug_history`;
  migration `firmwares/0009_tool_category_kinds`): one per chipset vendor with
  its families as children, one per brand (rename-safe, deactivated when the
  brand is deleted) and one per supported OS, kept in sync by
  `apps/firmwares/tool_categories.py`, the brand and chipset signals and the new
  `seed_tool_categories` and `seed_flashing_tools` commands. Membership of tools
  and guides is derived from chipsets, brands and OS. Public tools and guides
  pages, the guides filter and the new `tool-categories` sitemap list only
  categories with an active tool or published guide; empty ones return 404 (or
  redirect to their parent) and stay in the console with counts and an empty
  flag.
- Add the official OEM flashing tools Lenovo Rescue and Smart Assistant, Xperia
  Companion and ASUS Flash Tool (no unverified download links) and label the
  console navigation item "Service / Engineering".
- Add **automatic ad slots** on the existing ad zones (`apps/ads`, no competing
  registry): an `in_article` zone that inserts ads between the paragraphs of a
  blog post (first after paragraph K, then every N, at most M, needs a minimum
  of paragraphs; never in the first paragraph, inside
  lists/tables/figures/quotes/code, next to a heading, or in a locked teaser;
  the sanitised article HTML is scanned with `html.parser` and spliced at exact
  offsets, malformed markup gets no ads, the cached render is never modified)
  and sponsored **tiles** in the brand, model, chipset, tag and firmware grids
  that carry their sibling tile's own CSS classes so they have the same size,
  radius and elevation (count-aware, never the last tile, per page, labelled
  "Sponsored", `rel="sponsored noopener nofollow"`, lazy images). Spacing is
  tuned per placement in the placement's *Automatic spacing* tab; the placement
  manager detects the new tags; creatives gain a public `headline`/`tagline`.
  Consent, ad-free/premium users, excluded roles, the checkout/account deny
  list, device targeting, caps, house fallback and the staff test profile apply
  unchanged; one creative is never shown twice on a page and automatic slots
  stop at `max_ads_per_page`. Migration `ads/0010_auto_slots_and_tile_text`. See
  `docs/04-backend/ads-placement.md`.
- Add the SEO **View and fix** screen (`/seo/fix/`, one screen per page or
  object, `docs/04-backend/seo-platform.md`): every open finding of the page
  together, a live search-result preview, heading outline, image alt list and
  the served canonical/robots/Open Graph/Twitter/JSON-LD, with the offending
  fields editable inline (title, description, canonical, robots,
  noindex/nofollow, social fields, slug with the old-URL redirect through the
  existing job outbox, summary, description, image alt text, body `<h1>` to
  `<h2>`). Each save is atomic, validated, written to the `ChangeLedger`
  (roll-back-able), re-audited and republished (job outbox, IndexNow per
  autonomy mode), ends in a redirect (`HX-Redirect` for HTMX) and offers **Save
  and re-audit**, **Save and next issue** and **Re-audit only**. Findings in the
  content itself open the owner's console edit form at the field. Pages without
  a content object (home, listings, hubs, the feeds index) are owned by their
  route (`seo.seosettings` / `route:<path>`, also read by the resolver), so
  every scanned URL is fixable. Moderators and Editors get `seo.view_issue`,
  `change_issue`, `change_metadata` and `view_changeledger` through
  `manage.py bootstrap_site` (re-run it on existing sites); rollback and
  approvals stay administrator-only. No migration.
- Add Google Discover-readiness findings for blog posts (`discover_no_image`,
  `discover_image_small` for site-hosted images under 1200 px,
  `discover_max_image_preview`, `discover_article_schema`, `discover_dates`,
  `discover_author`) and list the feeds index in the static sitemap section.
- Rebuild the SEO sitemaps and robots.txt to current standards: path-based
  numbered sitemap files (`/sitemap-<section>[-<partition>]-<n>.xml`, `.xml.gz`;
  models and firmware per brand, chipsets per vendor; old `?p=` URLs redirect),
  a configurable page size within the 50,000 URL / 50 MB limits, accurate W3C
  `lastmod`, image sitemap entries for verified site images, an opt-in news
  sitemap, ETag/Last-Modified/304/HEAD/`stale-while-revalidate`,
  `X-Robots-Tag: noindex`, and a table-styled same-origin CSS stylesheet; an RFC
  9309 `robots.txt` with explicit Google/Bing groups, AI crawler groups from
  `policy.py`, wildcard parameter traps and bingbot-only `Crawl-delay`;
  `/.well-known/security.txt` (RFC 9116), optional `/humans.txt`, `/ads.txt`
  (AdSense line from the ads app when configured); a staff **Sitemaps & robots**
  page with validation, URL tester, diff and history. Migration
  `seo/0005_sitemap_robots_wellknown`.
- Add an automatic **link shortener for shared external firmware downloads**
  (owner: `firmwares`, console page *Link shortener settings*, staff permission
  `firmwares.change_shortenersettings`). Modes Off (default) / First-party only
  / Third-party only / Both. First-party links are `/d/<code>/` (8 non-guessable
  characters, collision-safe, one per firmware and external URL); the code
  stores no destination, redirects only to the firmware's own download gate
  (token, countdown, optional ad interstitial) after re-validating that the
  firmware is approved and its URL is still on the external allow-list, so it is
  not an open redirect, and counts clicks per day only (no IP, user agent or
  cookie; bots, previews, prefetches and HEAD are counted apart). Third-party
  adapters (is.gd, TinyURL, monetized `?api=KEY&url=` shorteners such as
  ouo.io/shrinkme, and a generic GET/POST JSON API) run through the SSRF-safe
  `SafeFetcher` with a per-request timeout, cache per
  `sha256(provider, endpoint, epoch, target)`, an API key stored
  Fernet-encrypted and write-only, a circuit breaker (5 failures, 15 minutes)
  with automatic fallback to the first-party or plain link, a "Test provider"
  health check and an audit log without secrets. A per-brand choice
  (`Brand.shortener_mode`) and a per-firmware override model beat the global
  mode. Only viewers whose package lacks the `direct_links` perk (anonymous,
  free tier, non-Silver/Gold/Platinum) are routed through the shortener, decided
  in one hook, `should_shorten(user, firmware)`, through the shop entitlement
  contract. The provider only receives a link on this site, never the file host
  address. Contract `shorten_download_url(firmware)` via
  `AppService.export("firmwares", ...)`. Migration
  `firmwares/0008_download_link_shortener`. See
  `docs/04-backend/download-link-shortener.md`.
- Add feed syndication as first-class distribution output (`/feeds/`): RSS 2.0,
  Atom 1.0 and JSON Feed 1.1 for blog posts and verified firmware (site-wide,
  per section, per brand, per chipset, per tag) with ETag/Last-Modified/304,
  gzip, permalink guids, `content:encoded`, images, `rel=self` and `rel=hub`,
  public-head autodiscovery and a feeds index page; only published and approved
  content is listed and gated items carry a teaser. A **Feeds & Google News**
  staff page shows per-feed switches, copyable URLs, last fetched/built, size,
  item count, validation, an hourly fetch log (counts only) and the delivery
  outbox, refreshed over HTMX.
- Add an opt-in Google-News-style full-text feed that lists exactly the posts of
  the SEO news sitemap, a Google News setup checklist (manual, nothing is
  claimed as accepted by Google) and a Discover-readiness scan; add WebSub pings
  to a configurable hub and IndexNow pings through the existing SEO client,
  through an idempotent outbox with backoff, terminal failure and audit lines
  (default off until a hub is set). Browser Web Push is reported as not enabled.
  Migration `distribution/0005_feeds_syndication`.
- Unify the design system: one token source (`frontend/src/shared/tokens/`:
  `_palette.scss` is the only file that may hold a colour literal, `_emit.scss`
  emits colour, type, space, radius, elevation, motion, z-index and focus
  tokens) consumed by both the public bundle (`styles/tokens.scss`) and the
  console (`admin/styles/_tokens.scss`); shared component mixins in
  `frontend/src/shared/components/_shared.scss` (status tones, focus ring,
  skeleton shimmer) used by `.badge-ui` and `.c-badge`/`.c-alert`/`.c-skeleton`.
  The drift guard (`tests/backend/admin/test_admin_theme.py`) fails on any
  colour literal outside the token files and checks light/dark parity and WCAG
  AA contrast (including high contrast and status tints);
  `tests/frontend/test_design_unity_browser.py` checks computed colours in both
  shells and themes.
- Redesign the staff console content area: custom staff pages now render through
  `c-*` components (`c-page-header`, `c-section`, `c-grid`, `c-stat`, `c-table`,
  `c-list`, `c-kv`, `c-alert`, `c-badge`) instead of unstyled Bootstrap classes,
  so every screen shares one page header → tabs → sections grammar.
- Move changelist filters into a horizontal filter bar above the results on
  every changelist (popover listboxes and form popovers, active-filter chips,
  "Clear all", a `Filters (n)` bottom sheet below 768 px) built on new
  Headless-UI-style primitives (`frontend/src/admin/js/ui/popover.js`:
  data-open/data-active/data-selected/data-disabled attributes, WAI-ARIA
  keyboard patterns, type-ahead, focus restore); the Django filter query-string
  contract is unchanged.
- Add a "Clear selection" action and a readable disabled "Run" state to the
  changelist bulk bar; the bulk-action selector is now a listbox
  (`console/components/listbox.html`) over the native `<select>`, which stays
  the no-JS fallback.
- Complete the Headless-UI-style primitive set for the staff console
  (`frontend/src/admin/js/ui/`): menus (row-action kebabs, account menu, action
  groups) now run on the popover primitive instead of Bootstrap's Dropdown
  (removed from the console bundle), plus switch, radio group, listbox select
  and native-`<dialog>` dialog/offcanvas components
  (`templates/console/components/{switch,radio_group,listbox,dialog_native}.html`)
  and data-attribute state on the existing combobox, all sharing
  `data-open`/`data-active`/`data-selected`/`data-checked`/`data-disabled`/`data-focus`.
- Staff pages with GET filter forms (SEO inventory/issues/ledger/links, ads
  suggestions and placements, firmware storage, distribution platform picker)
  use the same filter-bar chrome (`.c-fbar--form`).
- Replace Bootstrap's Modal with a native `<dialog>` primitive
  (`js/ui/modal.js`) for the dialog host, confirm dialog, command palette and
  shortcuts help (focus trap and restore, Escape, backdrop, htmx-loaded content;
  the `confirm_dialog` contract is unchanged); console JS drops from 89.9 to
  73.2 KB gzip.
- Adopt switches and a segmented radio group on real forms: settings singleton
  booleans, boolean `list_editable` columns and `RadioSelect` widgets render
  over the same native inputs (identical names and values, no backend change).
- Share card-surface and form-control styling between the public and console
  stylesheets through `shared/components/_shared.scss`.

- Restyle the changelist bulk-action bar from an inverted pill to a raised token
  surface (border, radius-md, elevation) with AA contrast in both themes; keep
  the last rows clear of it.
- Unify token values between the surfaces (borders, radii, spacing, motion names
  `--mf-duration-*`/`--mf-ease-out`, elevation `--mf-elev-*`); the sitemap
  stylesheet now uses the shared tokens; remove the unused
  `PRIMARY_COLOR`/`SECONDARY_COLOR` settings.
- Trim the public stylesheet (console-only tokens no longer emitted publicly;
  orphan page-specific rules and unused avatar/rank/glass helpers removed) so
  `tokens.css` + `site.css` stay at 62.4 KB gzip.

- Add "My contributions" (`/contributions/`, owned by `users`) replacing "My
  files": an overview hub with firmware and blog status chips and the credits
  earned from contributions (`wallet.api.rewards_earned`), plus Firmware
  contributions, Blog contributions, Downloads and Quota tabs. The old
  `/files/`, `/files/uploads/` and `/files/quota/` addresses redirect with 301
  (query kept) and the `library:my_files`, `library:my_uploads` and
  `library:my_quota` names still reverse.
- Rename "Upload firmware" to "Contribute firmware": new canonical
  `firmwares:contribute` (`/firmwares/contribute/`); `/firmwares/upload/` and
  `/firmwares/upload/mine/` redirect with 301 (a legacy POST to the old address
  is still handled) and `firmwares:upload` / `firmwares:my_uploads` still
  reverse.
- Add "Contribute a blog post" (`/blog/contribute/`): verified members submit a
  post (title, sanitised body from the new `blog_contribution` editor profile,
  category, tags, summary, access type) that enters the existing review workflow
  and can never be published by its author; per-day limit
  (`BlogSettings.contributions_per_day`), duplicate-submit idempotency,
  edit/withdraw while pending, staff notification, reviewer **Reject** (reason)
  and **Lower access type** (reason) console actions, a "community contribution"
  filter and an author notification on every decision. Migrations `blog/0011`
  and `site_settings/0003`.
- Let contributors choose the access type: Free or Featured for everyone, Paid
  only for approved marketplace sellers (price required), enforced in the forms
  and in the services for both firmware and blog posts; reviewers must give a
  reason to lower a requested access type and the contributor is notified.
- Present the shop as "Pricing": `/pricing/` is the canonical plans page and
  every `/shop/...` address redirects (301, 308 for non-GET) to the same path
  under `/pricing/`; `shop:*` names reverse to the new paths, the console group
  is "Pricing" with "Pricing settings" (migration `shop/0004`, options only).

- Add chipset-driven firmware package formats
  (`apps/firmwares/package_formats.py`, the single source of truth; table in
  `docs/04-backend/firmware-catalog.md`): MediaTek scatter and download-agent
  packages, Qualcomm QFIL packages, Samsung Odin packages, Unisoc / Spreadtrum /
  RDA PAC packages, Rockchip `update.img`, Allwinner PhoenixSuit `.img`,
  HiSilicon `UPDATE.APP`, Google Tensor factory images and Apple IPSW / OTA,
  plus the generic formats for every chipset. `PendingFirmware`, `BaseFirmware`,
  the upload form, the upload services and approval reject a format of another
  vendor; the upload page narrows the format select to the chosen model through
  the HTMX variant field; firmware pages show the format with its flashing tool;
  automated posts and guides name the vendor's package. Migration
  `firmwares/0007` only changes choices and labels.
- Restrict chipsets to smartphone and tablet SoCs (Google Tensor, MediaTek,
  Qualcomm, Samsung Exynos, Unisoc / Spreadtrum / RDA, Rockchip, Allwinner,
  HiSilicon Kirin and Apple A/M-series); other vendors such as Intel no longer
  resolve to a chipset row. Add the `prune_unsupported_chipsets` command (dry
  run by default, `--apply` deletes only unreferenced rows).
- Add Apple support: A12 to A19 and M1 to M5 chipset rows, the Apple brand with
  iPhone and iPad models (no seeded firmware), Finder / Apple Devices app,
  iTunes, Apple Configurator 2, idevicerestore and futurerestore with the
  Apple-signed-IPSW limit stated, and Apple restore, recovery, DFU, Configurator
  revive, OTA-versus-IPSW and signed-downgrade guides. Activation Lock and
  iCloud bypass are out of scope.
- Rename "Engineering" firmware to "Service / Engineering" in every label users
  and staff see; tables, `type=engineering` and URLs are unchanged.
- Add the hand-built staff console presentation layer
  (`docs/05-frontend/admin-console.md`): an AdminLTE 4.10.2 shell on Bootstrap
  5.3.8 with htmx 4.0.2, `@alpinejs/csp` 3.17.5 and Lucide, vendored offline
  through `npm run build:admin` with content-hashed files and
  `static/build/admin/.vite/manifest.json`, resolved by `{% console_assets %}`
  (`apps/core/templatetags/console.py`) and verified by `npm run check:offline`.
  Reusable components live in `templates/console/components/` (`{% ui %}` /
  `{% component %}`), Django admin overrides in `templates/admin/`, filters in
  `apps/core/admin_filters.py`, forms and widgets in `apps/core/admin_forms.py`;
  `apps/core/admin_base.py` stays the only seam the apps import. Bootstrap
  enters only through `frontend/src/admin/styles/_bootstrap.scss` and
  `frontend/src/admin/js/vendor-bootstrap.js`, so a Bootstrap 6 upgrade touches
  one file plus the shared components.
- Add typo-tolerant, synonym-aware search to the unified engine
  (`apps/core/search`): accent-folded tokens, vendor/chipset code-name synonyms
  (`mtk`, `MT6985`, `SM8550`), a pure-Python fallback that also works on SQLite
  and an optional `pg_trgm` shortlist on PostgreSQL; numbers are never treated
  as typos. Every list (chipsets, firmware browse, device search, brands,
  brand/chipset device lists, tools, guides, topics, journal, marketplace,
  credit history, My files) now shares it through
  `search_queryset`/`search_querysets`/`search_items`, replacing the ad-hoc
  `icontains` filters and the legacy JSON autocomplete queries.
- Add live HTMX filtering on every list (per keystroke, 250 ms debounce, pushed
  URL, `aria-live` result count, other filters kept, plain GET fallback) and fix
  `/firmwares/chipsets/?q=9200`, which had no server-side code-name matching and
  the firmware browser, which only searched on blur.
- Add "Did you mean ...?" suggestions labelled by entity type (brand, model,
  variant, chipset, tool, firmware type) in the header combobox, `/search/` and
  list empty states, keeping the request-a-brand/model/variant/chipset/firmware
  buttons.
- Add header combobox groups with icons, browser-only recent searches
  (clearable, opt-out), the `/` and Ctrl/Cmd+K search shortcut, a marketplace
  listing search provider and the staff-editable "Search and popularity"
  settings.
- Add "Popular models", "Popular firmware" and "Popular articles" blocks from
  real download and view analytics (configurable window, cached, invalidated on
  changes, public files only) on the library hub, firmware browse, brand and
  chipset pages, the journal sidebar and the empty search state.
- Add data-driven ad placement: a fixed zone vocabulary rendered by one
  `{% ad_zone %}` tag in the shared public layouts, the staff placement manager
  and scan-suggestion queue in the admin shell, a staff-only test profile
  (signed short-lived preview links, no counting), the `seed_ad_test_profile`
  command, a consent-gated `/ads/go/` click redirect and
  `docs/04-backend/ads-placement.md`.
- Add the idempotent `seed_packages` command (Free, Premium and Gold packages)
  and call it, together with two draft launch promotions, from `seed_platform`.
- Add a cross-app import ratchet (`scripts/app_imports.py`,
  `tests/backend/test_app_boundaries.py`) and
  `docs/04-backend/app-dependencies.md`, `device-slots.md` and
  `rewarded-ads.md`.
- Add featured and paid blog posts (`Post.access`, staff-approved USD `price`):
  readers without access get a teaser with `isAccessibleForFree` paywall markup,
  a Buy-with-credits dialog and no leakage in feeds, search or the sitemap; the
  shop is reached only through a lazy gateway. Documented in
  `docs/04-backend/blog-featured-and-guides.md`.
- Add staff-gated guide requests (`blog.GuideRequest`): members request a
  flashing method, pattern, trick or guide; staff approve in a review queue
  before it is public; approved requests accept credit bounties (new bounty kind
  `guide`) and hunter solutions that state free, featured or paid access, and
  publishing a solution pays the escrow and the blog reward events.
- Add the distribution growth engine (`docs/04-backend/distribution.md`): a
  top-level Distribution admin group (dashboard with channel health, circuit
  breaker, queue depth, clicks and Run queue now / Test connection / Send test
  post / Preview; content calendar; approval queue with edit-before-send; link
  analytics with CSV export and best-hour heatmap); sixteen platform adapters
  behind one registry (webhook, Telegram, Discord, Slack, X, Mastodon, Bluesky,
  Facebook, Instagram, Threads, LinkedIn, Reddit, Pinterest, TikTok, YouTube
  Shorts, WhatsApp Cloud API) with per-platform credential forms; a hook-first
  post composer with smart hashtags, UTM and first-party `/go/<code>/` click
  counting (bots filtered, no personal data), optional referral links, A/B
  opening-style winners, best-time windows, quiet hours, per-day caps, evergreen
  re-shares and launch boosts; Pillow share cards and ffmpeg vertical videos
  (reported as "needs media" when the tools are missing); campaign presets and
  retention settings.
- Add `apps/referral/api.py` (`referral_code_for`) so other apps can attach a
  referral code through `AppService`.
- Add the SEO content scan, review and fix workflow: `seo_scan` and **Run scan
  now** audit every public page, post, firmware file, model, brand, chipset,
  tool and tag in-process (no HTTP, no Celery; time-bounded, resumable,
  idempotent, auto-resolving) against explicit title, description, canonical,
  structured-data, URL and content standards; the issues board groups findings
  by object type, proposes standards-based fixes from each object's own data,
  applies them through the SEO override layer with a ledgered before/after and
  rollback (single, bulk "safe suggestions", ignore with reason, re-audit),
  respects the SEO autonomy mode, and **Process queue now** drains the SEO job
  queue without Celery. Documented in `docs/04-backend/seo-platform.md`.
- Add SEO interlinking review (relation-backed brand, model, chipset, tool,
  guide and post link proposals with budgets, anchor rotation and accept, reject
  and bulk decisions), flash-guide coverage per model and chipset with
  synchronous refresh through the firmware automation, an in-process render
  crawl with measured link counts, and `{% related_links %}` /
  `apps.seo.api.link_body_html` (external links get `nofollow`) for templates.
  All SEO staff screens now render in the admin shell.

- Add the economy pricing rules: every price is US dollars and credits are
  always `price × WalletSettings.credits_per_currency` through the one
  `apps.wallet.api.to_credits` (packages, paid files, featured files, featured
  blogs, promotions); `PackageTier.credit_price` is derived with an optional
  labelled override, the wallet settings page is now **Credits & pricing** (rate
  warning, ledger never rewritten) and the package editor shows a live
  `$ · credits` readout.
- Add the device slot-reset price tier: `device.slot_reset` defaults to 10
  credits, staff edits apply immediately everywhere,
  `PackageTier.slot_reset_credits` overrides it per package (Free seed 20) and
  `apps.devices.credits.price(user)` resolves user → effective entitlements →
  package override → global price (modifiers still apply), shown to each account
  on the device dialog and **Ways to spend**.
- Add the shop side of featured blogs (`apps/shop/api.py`:
  `featured_blog_access`, `purchase_featured_blog`, `featured_blog_buyers`,
  `purchased_featured_blog_ids`): `FeaturedBlogPurchase`, the package
  `featured_blog` item type with a per-window article quota
  (`FeaturedBlogUnlock`), idempotent atomic purchases through the
  `blog.featured_purchase` sink and no double charge for package holders.
- Add the free package for every account: a `UserPackage` baseline row is
  created at sign-up (allauth e-mail and social, admin, commands),
  `backfill_free_package` (also run by `seed_packages`) assigns it to existing
  accounts, and the baseline never expires, cancels or replaces a purchased
  package.
- Add account-level quota overrides (`UserQuotaOverride`, **Shop → Account
  overrides**): files and data volume per window, item types, device limit,
  expiry and reason, one active per account, precedence account override >
  package > free default, with an append-only `QuotaOverrideAudit`.
- Add buying a single featured or paid file with credits for accounts without a
  qualifying package (`shop.ShopSettings.featured_file_price`, USD × rate):
  atomic, rolled back on failure, lifetime per file, never counted in the free
  allowance and shown in **My files**; package holders use their package
  instead.
- Render the staff device-events page in the admin shell.

- Add working Approve and Reject to every catalogue request review queue (brand,
  model, variant, chipset and firmware requests): app-owned dialogs on rows and
  detail pages (approve pre-filled so the reviewer can correct name, slug, code
  or vendor; reject requires a reason) and bulk actions with a confirm page, all
  through `apps.firmwares.catalog_review` with a row lock, idempotency, reviewer
  and timestamp, admin history entries, the normal save hooks and a requester
  notification after commit. Pending requests are editable again and listed
  first (`docs/04-backend/firmware-catalog.md`).
- Add variant identity rules (`docs/04-backend/catalog-variants.md`): the
  variant is required on the upload page only when the chosen model has active
  variants and otherwise shows "No specific variant", the field adapts live over
  HTMX when the brand or model changes, variant requests need brand, model and
  one identifying field (code, region/market, RAM / storage or carrier), codes
  are normalised (`AI2401_A`) and unique per model ignoring case, and
  `Variant.carrier` is new (migration `firmwares/0005_variant_identity`).
- Add an example placeholder and help text to every field of the brand, model,
  variant, chipset and firmware request forms.
- Add access type changes after approval (`docs/04-backend/entitlements.md`):
  staff move an approved file between free, featured and paid (a paid file needs
  an approved USD price; credits stay `to_credits`) from the firmware admin
  (**Change access type** row, detail and bulk actions, access and price now
  read-only on the form) and from an app-owned dialog on the firmware page;
  uploaders who are approved sellers request a change with a reason and price
  proposal and staff approve or reject it in **Access change requests**; every
  change, request and revert is written to the append-only **Access change
  history** and the uploader is notified (migration
  `firmwares/0004_access_changes_and_download_rules`).
- Add automatic promotion of very popular free files to featured (**Auto-feature
  settings**: on/off, dry-run, window, minimum downloads, unique downloaders and
  velocity, cooldown, cap per run): real download analytics, recorded as
  `system` changes that staff can revert, never touches paid files, never
  re-promotes a file staff took out of featured, notifies the uploader, runs
  from the `firmwares-auto-feature-popular` beat task and
  `manage.py auto_feature_popular_firmware --dry-run`.
- Add download expiry and history (`ShopSettings`: free re-download window and
  count, default 30 days / 5, 0 = unlimited; old package history retention,
  default purge on activation): free files keep a bounded re-download allowance;
  featured files served under a package are tied to that package period and stop
  being downloadable when it expires, is cancelled or is replaced; a new
  activation starts a new period, charges the new window again and purges the
  old period's history (`shop.package_activated`,
  `firmwares-purge-package-history`); files bought one by one stay lifetime. My
  files has **Active** and **History** tabs (read-only history with "Package
  expired — renew to download again"); `manage.py backfill_download_rules`
  classifies existing grants (migration `shop/0003_download_lifetime_rules`).
- Add the search-first guide-request flow
  (`docs/04-backend/blog-featured-and-guides.md`): step 1 asks for the model
  and/or variant code and lists every related published article live over HTMX
  (same variant, model, chipset, brand, tag or typo-tolerant text through the
  shared search engine, with title, device, Free/Featured/Paid badge and **This
  solved it**, never a body or snippet); only after that does **None of these
  solve it — request a new method** open the request form (signed token). Every
  article page shows **Didn't resolve your issue? Request a new method**, which
  opens the form pre-filled with the article, its model/chipset and a focused,
  required **What have you tried?**. The form has example placeholders and help
  text, brand/model/variant code, kind, expected outcome and an optional bounty
  offer; open requests for the same device and topic can be followed instead
  ("me too"), and the tried text, codes and related article are shown to staff
  reviewers and, once approved, to bounty hunters (migration
  `blog/0008_guide_request_search_context`).
- Add the ecosystem-wide Summernote rich-text editor
  (`docs/05-frontend/editor.md`): official Summernote lite (MIT) self-hosted
  through Vite with jQuery bundled in the editor chunk only, loaded lazily by a
  2 KB loader only when an editor field becomes visible, under the strict public
  and admin CSP (no CDN, inline script or style; unused modules skipped, own
  colour/font/alignment/emoji/help tools write curated `mf-*` classes), with
  light/dark/mobile/RTL-safe styling. Server-side `nh3` stays authoritative: the
  allow-list is derived from the enabled features of a per-context editor
  profile (new `apps.core.editor`), links get `rel="nofollow noopener"`, images
  must be same-origin, iframes only for audited YouTube/Vimeo providers
  rewritten to the no-cookie/DNT players (`video_embed_csp_middleware` adds the
  player hosts to `frame-src` only on pages that need them), and stored content
  is re-sanitised on save and render with the widest policy so content stays
  valid when an administrator later turns a feature off.
- Add **System → Editor profiles** and **Editor images**
  (`site_settings.EditorProfile`, `EditorImage`; migration
  `site_settings/0002_editor_profiles`, idempotent
  `seed_editor_profiles [--reset]`): per-context profiles (blog posts, guide
  requests, comments, CMS pages, marketplace listings, firmware notes,
  announcements, requests, other admin fields) with feature toggles, video
  providers, image upload on/off with size and daily limits, maximum length,
  spellcheck, placeholder, height, a master switch with a plain-textarea
  fallback and reset-to-defaults. Editor images (Pillow-validated
  JPEG/PNG/WebP/GIF, EXIF stripped, random `editor/` names, ownership, per-user
  quota) are removed by the daily `cleanup_editor_images` task when no
  registered rich-text field references them.
- Redesign the distribution platform picker as a real menu: categories (Social
  networks, Video, Messaging & communities, Fediverse & open, Developer &
  automation) with counts, search that filters over HTMX, "Connected" and
  per-category sections, cards showing content, sign-in method, setup
  difficulty, required credentials and existing channels, and a **Setup guide**
  dialog with step-by-step credential instructions and official documentation
  links (`apps/distribution/catalog.py`). The channel form is a five-step flow
  (Platform, Credentials, Content rules, Schedule & approval, Test & status) and
  saving a new channel opens its test step.
- Add WhatsApp Channel (assisted) (`whatsapp_channel`): WhatsApp Channels have
  no posting API, so posts are prepared as copy-ready text on a new **Hand-off**
  page and are counted as sent only after staff press **Mark as posted**
  (`ShareJob.Status.HANDOFF`). The WhatsApp Cloud API platform gained an
  explicit opt-in list (`WhatsAppRecipient`), opt-out that always wins, free
  text inside the 24 hour window and templates outside it, per-recipient refusal
  handling (131050 opts the person out) and a signed webhook
  (`/go/whatsapp/<channel id>/webhook/`, closed until an app secret is stored)
  for delivery status and STOP/START replies. Migration
  `distribution/0004_whatsapp_assisted_optin`.
- Add `Permissions-Policy` (camera, microphone, geolocation, payment, USB and
  motion sensors off) and `Cross-Origin-Resource-Policy: same-site` to every
  response through the installed `AdminContentSecurityPolicyMiddleware`
  (`apps/core/middleware/security_headers.py`; overridable with
  `PERMISSIONS_POLICY` / `CROSS_ORIGIN_RESOURCE_POLICY`); the strict CSPs are
  untouched.
- Add the correlation id to every log record and Celery task (F-009):
  `CorrelationIdMiddleware` binds the validated `X-Request-ID` in a context
  variable, a log record factory stamps `record.correlation_id`
  (`%(correlation_id)s`, `JsonFormatter`, `CorrelationIdFilter` in
  `apps/core/utils/logging.py`), and `apps/core/celery_context.py` copies it
  into the task headers (`x_request_id`) and binds it in the worker. Only the
  opaque id is logged.
- Add core runtime-configuration validation (F-013, F-014): typed `env_bool` /
  `env_int` / `env_csv` and a `runtime_config()` snapshot
  (`apps/core/runtime_config.py`), Django system checks `core.E002`-`core.E006`
  / `core.W001` for Celery limits and encryption keys (`manage.py check`,
  stricter under `--deploy`), and `apps/core/utils/crypto_keys.py` (comma
  separated `MultiFernet` key lists, `rotate_token`, passphrase strength rules)
  for key rotation without downtime.
- Add a global Celery backstop (F-011): `CELERY_TASK_SOFT_TIME_LIMIT` (default
  1500 s) and `CELERY_TASK_TIME_LIMIT` (default 1800 s) in
  `app/settings/base.py`, parsed with the typed `env_int`; per-task limits still
  win.
- Add a request-scoped memo (`apps/core/utils/request_cache.py`, opened by
  `CorrelationIdMiddleware`): `AppRegistry.get_solo()` and the popular-search
  settings are read once per request instead of up to seven times (F-012).

### Changed

- Define the event bus delivery contract (F-005, `apps/core/events/bus.py`):
  synchronous, in-process, at-most-once; per-handler savepoints so a failing
  handler cannot abort the publisher's transaction; opt-in bounded retry for
  transient database errors (`subscribe(..., retries=n)`); idempotent
  subscription; terminal failures are logged with the event, handler and
  correlation id, counted (`stats()`) and kept in a bounded ring
  (`recent_failures()`, no payloads); `publish_on_commit` for after-commit
  dispatch.
- Make an unknown `AppRegistry` label an error: `app_enabled` / `AppService` log
  it at error level and treat it as off instead of silently on (F-013);
  `tests/backend/integrations/test_app_registry_labels.py` asserts every label
  used in the apps has a flag. `app_enabled("devices")` now agrees with
  `AppService.get("devices")` (never switched off).
- Give `cleanup_old_data` Celery time limits and `acks_late`, make it delete
  metric samples past the retention window, and drop the redundant
  `core_metric.name` index (migration
  `core/0009_registry_help_texts_metric_index`, additive).
- Remove unreferenced core modules (F-026): `exceptions`, `ai_job` (an
  unregistered model), `api`, `sanitizers`, `webhooks`, `infrastructure`,
  `services/settings`, `utils/security`, `utils/text`, `utils/date`,
  `context_processors` and the unused parts of `cache` and `interfaces`.
- Remove the "fixable / non-fixable" split from the SEO issues board: no filter
  or badge, every issue opens **View and fix** (the former "Review and fix"
  panel); `Issue.fixable` stays a stored internal hint and autopilot still
  applies only title, description and noindex proposals.
- Serve the sitemap and robots.txt with a charset, conditional GET and caching
  headers; `/sitemap-<section>.xml` now redirects permanently to
  `/sitemap-<section>-1.xml`.
- Make MFA mandatory for staff and superuser accounts
  (`apps/users/services/mfa.py::is_privileged`, enforced by
  `EnforceMfaMiddleware`; `STAFF_MFA_REQUIRED` defaults to on and is switched
  off only in `app/settings/test.py`).
- Replace the django-unfold admin skin with the project's own console
  (`django.contrib.admin` stays the data, permission and URL engine through
  `apps.core.admin_site.MobofirmAdminSite`): `app/settings/unfold.py`,
  `templates/unfold` and every `unfold` import and dependency are removed, and
  the console is served under a stricter `ADMIN_CSP` (same-origin scripts only,
  no `'unsafe-eval'`, no inline scripts or handlers, nonce-only `<style>`
  elements, no style attributes). The public site keeps htmx 2.0.11 (`htmx2`
  alias) while the console uses htmx 4.0.2.
- Rebuild the public frontend as a layered SCSS design system compiled by Vite
  (`sass` dev dependency; `frontend/src/styles/main.scss`: tokens, base, legacy,
  layout, components, utilities, themes; `static/build` output names unchanged,
  `tokens.css` stays the plain-CSS colour source): fluid type, spacing, radius,
  elevation, glass, gradient and motion tokens; auto/light/dark plus
  high-contrast themes with cross-tab sync; a premium glass header with mega
  menu, a Ctrl/Cmd+K command palette that reuses the shared search combobox, a
  redesigned footer with appearance controls; a component library (cards,
  badges, tabs, accordion, tooltip/popover, toasts, skeletons, sticky tables and
  filter bars, chips, stepper, pagination/load-more, hero, bottom sheet, form
  layout) with scroll reveal, copy-to-clipboard, optimistic UI and opt-in view
  transitions (`docs/05-frontend/design-system.md`, `design-audit.md`). Existing
  class names keep working; page templates migrate in a later wave.
- Replace the single HTMX failure alert with a toast system: Django messages,
  HTMX errors and server `HX-Trigger` `toast` events share one live region;
  `DialogView` successes that stay on the page now confirm with an immediate
  toast.
- Complete the shared dialog shell (`docs/05-frontend/dialogs.md`,
  `dialog-audit.md`): scrollable body with edge shadows and sticky footer, `xl`
  size, loading state with a double-submit guard, first-invalid-field focus,
  scroll lock with a reserved scrollbar gutter, and the same
  close/trap/focus-restore behaviour for hand-written `data-app-dialog` dialogs.
- Load the MFA, profile-locale and upload-form Alpine components as separate
  chunks only on the pages that render them.
- Change the journal search to the unified engine (title, summary, category,
  brand/model and public body, typo tolerant, ranked by title then summary)
  instead of PostgreSQL full-text search; a gated post's body is still never
  matched.
- Change the download gate (`check_download_access`): a served file is no longer
  free forever; it follows its lifetime rule (`ServedDownload.access_rule`:
  free, package or lifetime).
- Change the guide-request form: `GuideRequestForm` moved to
  `apps/blog/guide_requests_forms.py`, `create_request` takes `RequestText` and
  `RequestContext`, a model or variant code and **What have you tried?** are
  required, and the request list uses the shared typo-tolerant search.
- Split the catalogue request services into `catalog_lookup` (shared rules),
  `catalog_review` (decisions) and `catalog_requests` (submissions and the
  public facade), and move the five request admins into
  `apps/firmwares/admin_requests.py`.
- Change the download gate integrity (`apps/firmwares`, migration
  `0010_download_gate_integrity`): the concurrent-download cap counts transfer
  leases (admission under a user-row lock, size-aware expiry, `report_transfer`)
  instead of statuses, signed serve links are bound to the token's user or
  signed cookie, expire within 5 minutes and open at most five times (only the
  first charges the file), anonymous tokens belong to a signed `mf_dl` cookie
  instead of the IP, and the ad gate takes nothing from the client
  (`AdGateLog.proof`).
- Change firmware deletion to purge every row that referenced the file through
  `apps/firmwares/references.py` (tokens, views, attempts, stats, library and
  short-link rows; pending access requests are withdrawn, history is kept);
  access history protects its content type and deleting a tool category no
  longer deletes its tools.
- Declare and test the internal module ownership of `apps/firmwares`
  (`tests/backend/firmwares/test_module_ownership.py`).

### Fixed

- Stop a resumed or ranged download from burning the user's free re-download
  allowance: only the first opening of a signed link counts as served.
- Stop an external download from holding a concurrent-download slot for 30
  minutes, and stop recording delivered bytes before any are sent.
- Add time limits to the `purge_package_history` task and purge settled
  `failed`, `initiated` and `preparing` download attempts with the rest.
- Stop the SEO self-crawl from moving view counters, ad impressions, referral
  clicks, marketplace views and short-link clicks: in-process requests carry a
  per-process environ identity (`apps/core/internal_request.py`) that a network
  request cannot forge, and never request private, download or token URLs.
- Show a blog sitemap `lastmod` only from a real timestamp (it fell back to the
  current time).
- Fix link buttons (`<a class="btn ...">`) in the staff console showing
  unreadable text: the base link colour beat the vendor `.btn` colour, so `.btn`
  now sets its own colour from `--bs-btn-color`/`--bs-btn-hover-color`.
- Fix the distribution platform picker burying WhatsApp as one of sixteen
  identical cards in a flat alphabetical wall.
- Fix `[data-dialog-close]` buttons (for example **Cancel** in the marketplace
  payout dialog), which had no handler and did nothing; hand-written dialogs now
  close, trap focus and restore it.
- Fix the admin **Catalog requests** KPI: it summed five queues but opened only
  the model queue (and vanished for staff without that permission); it now
  counts the queues the user may view, opens one that has pending requests, and
  the dashboard numbers and sidebar badges refresh as soon as a request is filed
  or decided.
- Fix the shop tests, seed and promotions after `credit_price` became derived,
  and derive promotional credit prices from the discounted dollar price.
- Store ad-scan template paths with forward slashes (backslash paths on Windows
  never matched template names), make approving two scan suggestions of one
  template zone link one placement instead of failing, and list only non-removed
  placements on the ads dashboard.
- Split a multi-file order's credit reward proportionally across its lines
  instead of crediting it once per file.
- Gate analytics on consent in the site-settings tests, list rewarded-ad grants
  in the admin sidebar, and keep device-slot configuration superuser-only.

## [0.2.0] - 2026-11-07

### Added

- Establish a changelog-driven Semantic Versioning and tested GitHub release
  workflow.
- Add one runtime version source (`app/version.py`: `pyproject.toml` version
  plus git SHA/build date from `APP_GIT_SHA`/`APP_BUILD_DATE`), shown in the
  public footer, `<meta name="application-version">`, the admin header, sidebar
  and dashboard, `/health/` and the `X-App-Version` header, with
  `scripts/release.py` bump/tag/changelog flow documented in
  `docs/08-operations/releases.md` and tests that fail when surfaces disagree.
- Add an always-visible light/dark/system theme switcher to the admin header
  (persisted, follows the OS live, adopts the public `mobofirm-theme` choice, no
  inline scripts).
- Add a "Related" tab on the model admin page (firmware by category, pending
  uploads, automated blog post), an "Activity" tab on the user admin page
  (devices, packages, orders, wallet, seller profile, uploads, comments,
  notifications) and a "Catalog requests" dashboard KPI.
- Add production deployment assets: multi-stage `Dockerfile`,
  `docker-compose.yml` (web, worker, beat, PostgreSQL, Redis, nginx), nginx and
  gunicorn configuration, `.dockerignore`, database backup/restore scripts,
  `scripts/dev_up.ps1`, and `docs/08-operations/deployment.md`.
- Add `ensure_system_user` and `bootstrap_site` management commands, a Celery
  beat retention schedule, API token expiry/rotation, and a
  `public_display_name` user property that never exposes an email address.
- Install the correlation-ID, maintenance-mode, password-reset-throttle and
  profile-completion middleware, and enforce device registration quotas, expiry
  and strict/MFA locking modes.
- Install and integrate `storage`, `seo`, `pages`, `shop`, `marketplace` and the
  central `site_settings` app (runtime branding, contact, email, reCAPTCHA,
  download gate, analytics and verification files in one cached accessor).
- Add the Autonomous SEO Control Center in `apps.seo` (one metadata resolver,
  SafeFetcher, crawler and audit, sitemap/robots/IndexNow, change ledger with
  rollback), the `Chipset` model with chipset and brand pages, external-download
  firmware, and automatic per-model, brand and chipset blog posts.
- Replace the Django admin skin with `django-unfold`: grouped sidebar, KPI
  dashboard, filters, actions and a test that loads every registered model.
- Add the `seed_platform` command (22 brands, 131 models, 262 firmware listings,
  tools, guides, articles, comments) and `scripts/reset_dev_db.ps1`.
- Poll the email-verification pages every five seconds so they continue on their
  own once the address is verified.
- Add strict mypy (django-stubs) alongside Ruff.
- Install `wallet`, the central credits economy: append-only ledger with running
  balances, admin-editable reward rules (caps, cooldowns, anti-abuse, campaign
  modifiers) and spend prices, escrow holds, offline staff-confirmed top-ups,
  staff-reviewed payouts, a wallet dashboard (`/wallet/`) and the
  `apps.wallet.api` contract other apps use to earn and spend credits. No
  payment gateway is involved.
- Install `referral`: personal link/code, invited-user dashboard (`/referral/`),
  and a reward paid through the wallet only after the invitee verified their
  email and had a first contribution approved, with self-referral, same-network,
  same-device and cap checks; sign-up requests without a session are tolerated.
- Install `consent` as the single consent source: versioned policy, anonymised
  audit records, a CSP-safe server-rendered banner and the privacy centre
  (`/consent/`), `has_consent(request, category)`, footer "Cookie settings", and
  a retention purge. Google Analytics/Tag Manager (loader and CSP hosts) and ad
  measurement now load only after the matching category is allowed. The old
  `CONSENT_BANNER_ENABLED` setting, the `users` consent models and the unused
  `AdsSettings` consent fields are removed.
- Install `gamification` (XP rules, levels, badges, streaks, live leaderboard)
  driven by approved firmware, fulfilled requests, approved comments, verified
  referrals and fulfilled bounties, with `/community/badges/`, `/leaderboard/`,
  `/community/progress/` and a `user_badges` template tag.
- Install `bounty`: credit bounties on firmware requests, models and variants,
  escrowed in the wallet and paid to the uploader when staff approve a matching
  upload; refunds on cancel/expiry, claims, staff dispute queue and audit log;
  pages under `/bounty/`.
- Install `distribution`: opt-in sharing of newly approved firmware and new blog
  posts to webhook, Telegram, Discord and X channels through the SEO
  SafeFetcher, with per-channel templates, idempotent jobs, retries, terminal
  failures, a dashboard and an audit log. Video generation and paid SDKs were
  dropped.

### Removed

- Remove the personal file-storage app (`filemanager`: folders, user uploads,
  share links, trash and versions) in code, templates, scripts, settings, admin
  and tests. "My files" (`/files/`) now lives in `users` and shows only files
  served to the account, its uploads and its quota.
- Make `/firmwares/api/upload/` JSON-only; browsers that open it are sent to the
  upload page.
- Remove the `apps.governance` Django app; moderation is now app-owned
  (firmware, blog, comments and tags).

### Changed

- Production settings now validate secure cookies, HTTPS origins, shared Redis
  cache, mail backend, encryption keys and proxy topology at startup;
  `/health/ready/` also checks the cache and returns only `ok`/`unavailable`.
- Country detection uses a trusted edge header instead of sending visitor IPs to
  a third-party service.

### Fixed

- Fix `MAILERS` options so production email sending works on Django 6.1, and
  give CI a test-only secret key.
- Fix device behavior insights (they were never recorded) and cumulative device
  risk scores.
- Fix stacked cards overlapping the footer (the firmware detail page) and the
  interests checkbox group overflowing on the profile page.
- Fix `select_for_update` on a nullable join that crashed comment notifications
  on PostgreSQL.
- Fix the consent banner linking to a privacy-policy page that is not published,
  and the admin theme choice (stored under `adminTheme`) not persisting or
  following the OS.

### Security

- Resolve client IPs without trusting `X-Real-IP` or client-supplied
  `X-Forwarded-For`; make rate limits atomic and per client address.
- Restrict DRF default authentication to sessions, remove Basic authentication,
  and require explicit expiring token authentication; apply MFA attempt limits
  and device policy to the API and Google sign-in paths.
- Close or redirect the stock allauth login, signup and Google token routes,
  require reCAPTCHA tokens when enabled, and fix open redirects, MFA disable and
  inactive-user checks.
- Harden ad creative validation, ad event trust, and the ads settings toggle.

[Unreleased]: https://github.com/engremran07/mobofirm/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/engremran07/mobofirm/releases/tag/v0.2.0
