# Entitlements and download packages

`apps.shop` owns one concept: the **Download Package** (`shop.PackageTier`,
shown as "Package" everywhere). One package defines price, duration, devices,
bandwidth, item types, extra and fair-usage caps and perks. `UserPackage` is the
only subscription record. A package is bought directly through an `Order`; there
is no separate product catalogue.
`apps/shop/entitlements.py::effective_entitlements(user)` is the only resolver
of what an account may do; everything else reads it.

## The package

| Tab | Fields | Meaning |
| --- | --- | --- |
| Basic | `name`, `slug`, `description`, `price` (USD), `allow_credits`, `credit_price_override`, `duration_days` (0 = lifetime), `limit_devices` + `device_limit`, `slot_reset_credits`, `is_public`, `is_active`, `is_default`, `is_popular`, `sort_order` | One-off price in US dollars for the whole duration. The credits price is **derived** (`PackageTier.credit_price` = `price × WalletSettings.credits_per_currency` through `apps.wallet.api.to_credits`, 0 when credits are not allowed or the package is free); `credit_price_override` is an optional, clearly labelled fixed credits price that ignores the rate. The editor shows a live `$ · credits` readout. `slot_reset_credits` overrides the global device slot-reset price for holders (empty = global price). `is_default` marks the free package every account gets. |
| Bandwidth | `bandwidth_enabled`, `limit_files`, `limit_size` + `size_unit` (MB/GB), `window` (`package` / `month` / `day`) | New files and/or size per window. 0 = no limit on that dimension. `package` = the whole package period (or "in total" for a lifetime package); `month` and `day` are calendar windows in the server time zone. |
| Item types | `applies_to_free`, `applies_to_featured`, `applies_to_paid`, `paid_discount_percent`, `applies_to_featured_blog` + `featured_blog_limit` | The item types the package covers: they are counted in the quota, `featured` also unlocks featured files, `paid` files you buy count (never blocked) and get the discount. At least one file type is required. `applies_to_featured_blog` lets holders read featured blog articles in full; `featured_blog_limit` is the most articles they can unlock per window (0 = unlimited), counted once per article in `FeaturedBlogUnlock`. |
| Extra | `extra_daily_files`, `extra_daily_size` | Added on top of the window allowance every day: when the window is spent, the user still gets this much today. |
| Fair usage | `fair_daily_*`, `fair_monthly_*`, `external_downloads_per_window`, `max_concurrent_downloads`, `cooldown_seconds` | Service-protection caps. The daily/monthly file and size caps count free and featured files only, apply even when bandwidth is off and never block a paid file the user bought. `external_downloads_per_window` separately limits every external link served, including repeat downloads and individually purchased files, over the rolling window configured in Site Settings. `max_concurrent_downloads` limits simultaneous Mobofirm-hosted firmware transfers per account, across access types; external-hosted files do not consume a transfer slot. 0 explicitly means no limit. |
| Perks | `ad_free`, `priority_queue`, `resume_support`, `direct_links`, `early_access` | `ad_free` is enforced by the download token (no ad gate); the others are exposed on `Entitlements.perks`. |

`PackageTier.summary()` is the single human description (admin list, admin
preview tab, pricing page, My package):
`30 files / 20 GB per 30 days · free + featured · 5 devices · $9/mo`. Validation
lives in `PackageTier.clean()` and the model constraints (at least one item
type, price >= 0, positive device cap, one default package, default package
free + lifetime + active + day/month window, bandwidth needs a limit, discount needs
the paid type, monthly fair cap >= daily cap).

Newly seeded package limits are Free 1, Silver 2, Gold 3, Premium 4 and
Platinum 5. Staff can change each per-package value in the Fair usage tab; transfer
leases enforce it until a transfer is reported complete or its bounded lease
expires. The seeder preserves existing package rows, so it does not overwrite
staff-edited values on rerun. The new external-link field is initialized on
existing built-in tiers by its migration because it had no previous saved value.
Its presets are Free 10, Silver 15, Premium 30, Gold 60 and Platinum 120 links
per rolling window; they reuse the current free daily and package fair-usage
ladder as initial values. Staff can change each cap in the same tab. Guests have
separate Site Settings caps of 10 external links and 10 GB of listed file sizes
in the rolling window; both limits apply, and either can be disabled or
adjusted. External hosts do not report actual bytes to Mobofirm, so guest volume
uses the firmware record's required file size.

## Resolution

`effective_entitlements(user) -> Entitlements` (frozen dataclass) resolves, in
order:

1. The default package (or, when none is active, a transient free package built
   from `SHOP_FREE_DAILY_DOWNLOADS`, `SHOP_FREE_MONTHLY_DOWNLOADS`,
   `SHOP_FREE_DEVICE_LIMIT`). Every account also holds a **baseline**
   `UserPackage` (`is_baseline`, source `default`) pointing at it: created by
   the `post_save` receiver of `apps/shop/receivers.py` for every new account
   (allauth e-mail and social sign-up, admin, commands), backfilled for existing
   accounts by `manage.py backfill_free_package` (`seed_packages` runs it too)
   and idempotent (one active baseline per user). It is a record: it never
   expires, cannot be cancelled and is ignored when resolving a
   purchased/granted package, which replaces the default for its duration.
2. The user's live `UserPackage` (active, not expired, not the baseline): it
   replaces the default.
3. The newest unexpired `PackageQuotaOverride` of that user package (staff
   exception; empty fields inherit, 0 = unlimited).
4. The account's `UserQuotaOverride` (**Pricing → Account overrides**): per
   account, whatever package it holds. Files and data volume (`limit_files`,
   `limit_size` + unit) per window (optionally a different `window`), item-type
   switches (`covers_free`, `covers_featured`, `covers_paid`), `device_limit`,
   `expires_at`, a required `reason` and `granted_by`. Empty fields inherit, 0 =
   unlimited, one active override per account. **Precedence: account override >
   package override > package > free default.** Grant, change, revoke and delete
   are written to the append-only `QuotaOverrideAudit` by
   `apps/shop/overrides.py`.
5. Modifiers registered with `register_entitlement_modifier(fn)` (campaigns, see
   `docs/04-backend/promotions.md`); use `entitlements.grant(...)` so bonuses
   are consistent and explained in `sources`.

Fields: `download_quota` (files per `window`, `None` = unlimited), `window`,
`unlimited`, `device_limit` (`None` = unlimited), `can_access_featured`,
`can_upload_paid` (approved sellers), `item_types`, `paid_discount_percent`,
`perks`, `limits` (resolved caps and the metered item types),
`window_start`/`resets_at`, `package_name`, `plan_summary`, `sources`,
`package`, `tier`, `slot_reset_credits`, `featured_blog`, `featured_blog_limit`.
Results are memoised per request by `EntitlementCacheMiddleware`.

Everything goes through it: `active_package`, `quota_snapshot`, `quota_windows`,
`check_quota`, `consume_quota`, `price_for`, `request_purchase`,
`entitlement_summary`.

## Contract used by other apps

* `apps.firmwares.access.check_download_access(user, firmware)` asks
  `has_purchased`, `effective_entitlements(...).can_access_featured`,
  `check_quota` and the package's `max_concurrent`. A file already served to the
  user stays fetchable only while its lifetime rule holds (see "Download expiry
  and history" below) and is never charged twice in the same record period.
  `finalize_served_download` calls
  `consume_quota(user, firmware, reason=<tier>)`.
* Per item type: **free** files are counted in the bucket only when the package
  covers free files; **featured** files need a package that covers them and
  share its quota; **paid** files need a purchase for that exact file (a file
  bought individually is always allowed), are counted when the package covers
  paid files, and are never blocked by a quota.
* `has_purchased`, `active_package`, `quota_snapshot`, `consume_quota`
  (idempotent per user + file), `request_purchase`, `purchase_url`,
  `credits_url`, `file_links`, `EntitlementError` (`QuotaExceeded`,
  `NotEntitled`, `PurchaseError`).
* `services.activate_package(user, package, *, reference, order, source,
  duration_days)` ends the previous live package (renewing the same package
  stacks the period) and
  `services.mark_order_paid(order_id, staff_user=..., reference=...)` provisions
  an order exactly once. `apps.devices` reads
  `effective_entitlements(user).device_limit`.
* `apps.shop.api.create_credit_topup_order(user, *, credits, price, reference)`
  opens an offline order for a wallet top-up.

## Orders, credits and events

Cash orders are offline: users request a package or a paid file, staff confirm
payment in the staff console (mark paid / cancel / refund dialogs from
`apps/shop/dialogs.py`). Online payments are disabled
(`services.ONLINE_PAYMENTS_ENABLED = False`).

**Pay with credits** (needs `apps.wallet`; otherwise credits are shown as
unavailable and every cash flow keeps working): `apps/shop/credits.py` spends
through `apps.wallet.api.spend` with the sinks declared in
`apps/shop/spend_sinks.py` (`package.purchase`, `file.purchase`) and idempotency
key `shop:<kind>:<user>:<object>:<n>`, then records an order paid by credits and
fulfils it instantly. A package costs its derived `credit_price` (or its
promotional credit price); a paid or featured file costs the credits of its USD
price (`to_credits(price_for(...))`). The package's paid-file discount applies
to paid files only. A staff refund of such an order calls `wallet.refund`. The
confirm dialog is `templates/shop/dialogs/pay_with_credits.html` (a partial for
HTMX, a full page without JavaScript); not enough credits links to the wallet
"Ways to earn" page. The wallet seam is `apps/shop/wallet_gateway.py`.

### One featured or paid file with credits

An account **without** a package that covers featured files can unlock a single
file with credits (`credits.pay_file_with_credits`, dialog `shop:file_credits`):

* paid file: its staff-approved USD price less the package's paid-file discount;
* featured file: `ShopSettings.featured_file_price` (USD, **Pricing → Pricing
  settings**, 0 = not sold one by one; firmware rows may only carry
  `approved_price` when they are paid).
* credits = `to_credits(price)`; the spend, the order and the per-file
  entitlement commit in one transaction, so a failure after the charge rolls the
  charge back. Buying again is refused ("already own"), a package holder with
  featured access is refused too (`credits.purchase_block_reason`): the package
  quota is used and nobody pays twice.
* the entitlement is per file and lifetime: `has_purchased` lets `check_quota`
  allow it even when the free allowance is exhausted, and `consume_quota`
  records it as `QuotaConsumption.Reason.PURCHASED` (served, listed in **My
  contributions › Downloads**, never counted in the free or fair-usage quota).
  `apps/firmwares/access.py::_featured_decision` accepts it.

### Featured blog articles (contract for `apps.blog`)

`apps/shop/api.py`: `featured_blog_access(user, post_id, price_usd) ->
BlogAccess(allowed, via, credit_price, reason)`,
`purchase_featured_blog(user, post_id, price_usd, key)`,
`featured_blog_buyers(post_id)`, `purchased_featured_blog_ids(user)`. Access
comes from an earlier purchase (`FeaturedBlogPurchase`, lifetime), an earlier
package unlock (`FeaturedBlogUnlock`, counted once per article) or a package
with `applies_to_featured_blog` and room in its `featured_blog_limit` per window
(the first read unlocks and counts it). Purchases spend `to_credits(price_usd)`
on the wallet sink `blog.featured_purchase`, are atomic and idempotent on `key`,
and never charge a package holder whose package covers the article.

After commit, `mark_order_paid` / `refund_order` publish `shop.order_paid` /
`shop.order_refunded` on the event bus: `{"order_id", "user_id",
"topup_credits", "files": [{"content_type": "app_label.model", "object_id",
"amount", "credits"}]}` (paid-file lines only; `credits` is 0 for cash orders).

## Admin

`PackageTier` has ONE console form with tabs (Basic, Bandwidth, Item types,
Extra, Fair usage, Perks, Ads & unlocks, Preview), the summary in the list and
the preview tab, filters (active / public / default), activate/deactivate
actions, row and detail dialogs to duplicate (inactive, hidden draft) and
archive (hides the package, cancels its pending orders, holders keep it) and a
Holders inline. `UserPackage` carries the quota-override inline; `Order` shows
its items inline with mark-paid, cancel and refund dialogs. **Ad unlocks**
(Pricing → Ad unlocks) lists every ticket read-only with status, kind, package
and date filters.

## The pricing ladder and ads

The pricing page and the package builder are ONE source (`shop.PackageTier`):
the cards and comparison rows (`ads_text`, `unlock_text`, "Over your limit",
"Featured files by ads") are computed from the same fields staff edit.
`manage.py seed_packages` creates the ladder (Free → Silver → Gold → Platinum;
Premium stays as it is):

| Package | Ads | Shortener | Unlock by ads |
| --------- | ----- | ----------- | --------------- |
| Free (default) | download-gate ads | yes | 3 ads per free file, 5 per featured file |
| Silver | download-gate ads | no (`direct_links`) | 2 ads free, 3 ads featured |
| Gold | none (`ad_free`) | no | n/a |
| Platinum | none | no | n/a |

`ad_free` removes the download-gate ads and every rewarded offer; `direct_links`
removes the URL shortener (`firmwares.shortener.should_shorten`, the one gate
hook). Online payment stays off: packages are bought with earned credits
(`credit_purchase`) or by staff-confirmed offline orders.

## Unlock by watching ads

Package builder tab **Ads & unlocks**: `unlock_by_ads_free` + `unlock_ads_free`
(ads per free file, 1–20, default 3), `unlock_by_ads_featured` +
`unlock_ads_featured` (ads per featured file; only for packages without featured
access), `unlock_cooldown_seconds` (pause between the ads of one unlock) and
`unlock_daily_cap` (files unlockable per 24 h, 0 = no cap). The default package
has the free unlock on (migration `shop/0005`).

`apps/shop/ad_unlock.py` owns the rules; `apps/shop/unlock_models.py` the
records:

* `AdUnlockTicket` — one row per user and file (unique); `status` `open`
  (counting ads) → `ready` (all ads watched; one download may use it for
  `READY_TTL` = 60 min) → `redeemed`; `expired` / `cancelled` end an unused
  unlock and a later unlock of the same file starts a new `cycle`. An unfinished
  ticket expires after `OPEN_TTL` = 24 h (`cancel_stale()` is the housekeeping
  call). `AdUnlockProgress.view_id` is unique: exactly one step per rewarded
  view.
* `offer(user, firmware)` → `UnlockOffer.state`: `none` (not offered, ad-free,
  paid file), `quota_ok`, `verify`, `unavailable` (no enabled unlock ad),
  `available`, `in_progress`, `cooldown`, `daily_cap`, `ready`. `start_ticket`
  creates or resumes the ticket (`shop:unlock_start`, POST + CSRF, HTMX partial
  or PRG redirect; `shop:unlock_panel` refreshes the panel and re-fetches itself
  when a cooldown ends).
* `check_watch` runs before a watch starts (closed or foreign ticket, package no
  longer offering it, cooldown, the daily cap on the last ad) and `record_watch`
  runs in the ads completion transaction. The package rule is re-read every
  time, so an upgrade to an ad-free package cancels the ticket, a lower or
  higher ad count applies at once and a package without unlocks refuses the
  watch.
* The gate: `entitlements.has_ad_unlock` makes `check_quota` and the featured
  decision allow that one file (it consumes **no** allowance and writes no
  `QuotaConsumption`); `consume_quota` redeems the ticket when the download is
  charged, so a second use is refused; the shortener serves the file with a
  plain link while the unlock is live. Nothing outside the shop imports ad
  tickets: `firmwares.access.has_ad_unlock` reads the optional entitlement
  module and `apps/ads/unlock_bridge.py` is the only place that knows both apps.

Abuse guards: ticket bound to the user, per-view idempotency, `READY_TTL`, daily
cap, cooldown, and every rewarded-ad guard of `docs/04-backend/rewarded-ads.md`
(verified email, advertising consent, start rate limit, one active view, abuse
flags). Audit trail: `RewardedAdView` rows (`reference` = ticket) plus
`AdUnlockProgress`.

## Download expiry and history

**Audit (before wave 10).** `check_download_access` treated any `ServedDownload`
row as a permanent entitlement and `QuotaConsumption` was "already consumed"
forever, so a file served once, free or under a package, stayed downloadable for
good even after the package expired. Every serve is now recorded under one of
three rules (`ServedDownload.access_rule`, `user_package_id`), decided by
`access.serve_rule` and read through `access.served_status` / `served_statuses`
(contract `apps/shop/download_rules.py`):

| Rule | Files | Stays fetchable |
| --- | --- | --- |
| `free` | free files | within the **re-download allowance** after the first serve: `ShopSettings.free_redownload_window_days` (default 30) and `free_redownload_max` (default 5 re-downloads); 0 = unlimited for that dimension. When spent the gate refuses with "Your free re-download allowance for this file has ended (30 days / 5 re-downloads after the first download)." and the file lives in the History tab; staff can reset it (**Served downloads → Reset re-download allowance**). |
| `package` | featured files served under a package | while the package **period** it was served under is the user's live one (`period_is_live`). Expiry, cancellation or a new activation end it; the gate then says "Package expired — renew to download again." (`requires = package`). |
| `lifetime` | paid files, and featured files bought one by one with credits or an order | always (the earlier lifetime rule); never expired, never purged, never counted in the package quota. |

A **package period** is one `UserPackage` row. Activating or renewing a package
(`services.activate_package`) creates a new one, ends the previous and publishes
`shop.package_activated` after commit. `apps/firmwares/package_history.py`
subscribes and purges the history of the replaced period once
`ShopSettings.package_history_retention_days` (default 0 = on activation, per
the owner) has passed since the new period began; the daily beat task
`firmwares-purge-package-history` is the safety net (it also covers periods
created without an event). History of free files and lifetime files is never
purged, and the history of a package that merely expired stays until a new
package is activated.

**Quota consistency.** `QuotaConsumption.user_package` tags the period a
featured file was counted in. A featured file counted in an earlier period is
*not* "already consumed" in the new one: serving it again re-counts it in the
new window (it consumes the new period's allowance exactly once and passes the
same fair-usage checks). Re-serving a lapsed record restarts it (new first-serve
date, counter, rule and period). Free-file consumption keeps its one-per-file
rule.

**My contributions › Downloads.** `/contributions/downloads/` (formerly
`/files/`, now a 301) has **Active** (downloadable now) and **History** tabs.
History is read-only: no download button, the reason ("Package expired — renew
to download again" with a **Renew your package** action, or the spent allowance)
and a details link.

**Existing grants.** `manage.py backfill_download_rules [--dry-run]`
(idempotent) marks paid and bought files lifetime and tags the other featured
files with the package period that covered their serve date, and tags the
matching quota rows. Run it once after migrating (`shop/0003`,
`firmwares/0004`); until then every old row counts as a free file.

## Access type changes after approval

`apps/firmwares/access_changes.py::apply_access_change(firmware,
AccessChange(...))` is the only writer of `access_tier` / `approved_price` after
approval. Rules: only approved files; a paid file needs a USD price greater than
zero and an uploader who is an approved seller, a staff member or nobody
(platform file) because paid files pay their seller; only paid files carry a
price (credits are always `apps.wallet.api.to_credits(price)`); staff cannot
make their own file paid or featured; the system only moves free → featured; a
no-op is refused. It runs on the locked row in one transaction, closes other
open requests for the file, writes one append-only `AccessChangeLog` row (who /
when / from / to / price / reason / source / request / reverted change) and,
after commit, publishes `firmware.access_changed` and notifies the uploader.

* **Staff:** the **Change access type** dialog on the typed firmware admin (row,
  detail page and bulk action) and on the firmware page (app-owned dialog,
  `firmwares:firmware_access_change`). The access and price fields are read-only
  on the admin form; the tab shows the history.
* **Uploaders:** only the uploader of an approved file, and only an approved
  seller for paid and featured, may **request** a change (reason of at least ten
  characters, price proposal for paid) from the firmware page
  (`firmwares:firmware_access_request`). One open request per file. Reviewers
  (superusers and holders of `firmwares.change_accesschangerequest`) are
  notified; staff approve (optionally with another price) or reject (reason
  required) in **Access change requests**, nobody decides their own request, and
  the requester is notified.
* **History and revert:** **Access change history** is read-only; the latest
  change of a file can be reverted (a staff change, so reverting an automatic
  promotion also stops auto-promotion).

**People who already received the file.** Nothing is taken away and nobody is
charged retroactively. Served records keep the rule they were created under: a
free file keeps the free re-download allowance of those who have it (then the
new access type applies), package files stay until their period ends, files
bought one by one stay with their buyers and a demotion from paid never refunds
or revokes a purchase. New downloads follow the new type at once.

## Automatic promotion of popular files

`apps/firmwares/auto_feature.py` (settings: **Firmwares → Auto-feature
settings**, singleton `AutoFeatureSettings`): `enabled` (default off), `dry_run`
(default on), `window_days`, `min_downloads`, `min_unique_downloaders` (accounts
plus distinct anonymous IPs), `velocity_days` + `min_velocity` (downloads per
day recently), `cooldown_days`, `max_promotions_per_run`, `notify_uploader`. It
counts completed `DownloadToken` rows in the window, considers only free,
active, approved files, and promotes the most downloaded first. It skips a file
that people took out of featured before (`demoted_by_staff`), whose access
changed within the cooldown, or that has an open request; paid and featured
files are never touched. Each promotion is an access change by `system`
(`source = auto`, reason holds the figures) that staff can revert, and the
uploader is notified. The settings page previews what would be promoted right
now and shows the last run. Run it with the daily beat task
`firmwares-auto-feature-popular` or
`manage.py auto_feature_popular_firmware [--dry-run]` (`--dry-run` works even
while the rule is off and changes nothing).
