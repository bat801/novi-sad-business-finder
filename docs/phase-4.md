# Phase 4 — Website Contact Extraction

Status: **implemented and tested** (backend + frontend).

Scope: official website identification, SSRF-safe robots-aware crawling of a company's own website, extraction of public business emails, phones and social profiles, normalization, source attribution, website enrichment jobs and integration into discovery runs.

Not part of Phase 4: geocoding/map UI (Phase 5), CSV/JSON import and multi-source merge tooling (Phase 6), analytics/polish (Phase 7), authentication, JavaScript rendering (Playwright is configured but not active), contact verification emails, SMTP probing or any outreach. Extracted contacts are never automatically marked `verified`.

---

## 1. User-facing features

### Company detail page — Website contact scan card

`frontend/src/components/WebsiteEnrichmentCard.tsx`, shown on `/companies/:id` for active (non-merged) companies after the Overview card:

- Optional **Website URL** input; leave blank to scan the stored website (company website field, then primary active website contact). When no website is stored, an explicit URL is required.
- **Scan website** button queues a background job (`202`), disables duplicate submissions while a job is pending/running, and polls the job list every 2 seconds while active.
- When a scan finishes, company queries are invalidated so contacts, verification badges, quality score and history refresh.
- Latest job result shows:
  - status badge, website domain/URL, discovery run badge for discovery-origin jobs, job id and start time;
  - active progress message, safe failure message/error code, cancellation message;
  - **identity result** (`Identity matched` / `Identity not confirmed`, score, `Website source linked`), page count, extracted contact counters (added / upgraded / unchanged), new contacts by type and company fields updated;
  - per-contact list with contact type, displayed value, outcome badge (`Added` / `Upgraded` / `Existing`), verification badge and link to the exact source page;
  - collapsible list of pages scanned (`URL`, `HTTP status`, counts per page) and identity check notes;
  - warnings and errors in clearly marked banners.
- **Scan history** collapsible lists previous jobs (status, website, page count, date, error).
- Validation/API errors (for example `no_website`, `invalid_website_url`, `unsafe_website_url`, `website_not_crawlable`, active-job `conflict`, `queue_unavailable`) are shown in an error banner.

### Discovery Center — website enrichment integration

`frontend/src/pages/DiscoveryPage.tsx`:

- New **Scan official company websites for contacts** checkbox (checked by default) in the run form; it is always sent explicitly as `options.enrich_websites`.
- Run detail shows `website enrichment on/off` and, when enabled, an enrichment panel with processed/total count, percentage, progress bar, counters (enriched, need review, failed, skipped) and the current company website being processed.
- Touched-companies table has an **Enrichment** column showing the per-company discovery enrichment status (`Source ingested`, `Website enriched`, `Needs review`, `Website failed`, `No website`, `Skipped (limit)`, `Cancelled`), an error message when present and the enrichment timestamp.
- Run summary message includes `Website enrichment: X enriched, Y need review, Z failed, W skipped.` when enrichment was enabled and at least one company was considered.

Status badges and labels are in `frontend/src/components/StatusBadges.tsx` and `frontend/src/lib/format.ts`.

---

## 2. API reference

Base path: `/api`. Errors use the standard shape `{"error": {"code": "...", "message": "...", "details": ...}}`.

| Method | Path | Purpose | Success |
| --- | --- | --- | --- |
| `POST` | `/api/companies/{company_id}/website-enrichment` | Validate the website target, persist and queue an enrichment job | `202` `WebsiteEnrichmentJobRead` |
| `GET` | `/api/companies/{company_id}/website-enrichment?limit=20` | List recent jobs for a company, newest first (`limit` 1–100) | `200` list of `WebsiteEnrichmentJobRead` |
| `GET` | `/api/companies/{company_id}/website-enrichment/{job_id}` | Get one job with status, warnings and summary | `200` `WebsiteEnrichmentJobRead` |

### Submit request

```json
{
  "website_url": "https://example.rs"
}
```

The body is optional; send `{}` to use the stored website. An explicit `website_url` must be a valid public HTTP/HTTPS URL, at most 1000 characters, and is validated immediately.

### Website resolution

1. Explicit `website_url`, when supplied.
2. Stored `company.website`.
3. Primary active (non-`invalid`) website contact.

If none exists: `422 validation_error` with code `no_website`.

Other validation failures (`422 validation_error`):

- `invalid_website_url` — malformed URL, too long, or no valid domain;
- `website_not_crawlable` — social networks, link hubs, maps/listings and similar hosts cannot be crawled as an official site;
- `unsafe_website_url` — SSRF guard rejects the destination (localhost, private/internal IP ranges, link-local/cloud metadata, credentials in URL, non-standard ports, non-public hostnames).

### Job fields (`WebsiteEnrichmentJobRead`)

`id`, `company_id`, `requested_url`, `website_url`, `website_domain`, `status`, `pages_fetched`, `identity_matched`, `identity_evidence`, `summary`, `warnings`, `error_code`, `error_message`, `origin` (`company_detail` or `discovery`), `discovery_run_id`, `started_at`, `completed_at`, `created_at`, `updated_at`.

Job statuses: `pending`, `running`, `completed`, `failed`, `cancelled`.

Summary shape:

```json
{
  "website_url": "https://example.rs/",
  "website_domain": "example.rs",
  "pages_fetched": 2,
  "pages": [
    {
      "url": "https://example.rs/kontakt",
      "title": "Kontakt",
      "status_code": 200,
      "email_count": 1,
      "phone_count": 1,
      "social_count": 1
    }
  ],
  "identity_matched": true,
  "identity_score": 0.8,
  "source_linked": true,
  "company_fields_updated": ["description", "address", "website", "verification_status", "discovery_status"],
  "contacts_added": 3,
  "contacts_added_by_type": {"email": 1, "phone": 1, "linkedin": 1},
  "contacts_upgraded": 1,
  "contacts_unchanged": 1,
  "contacts_processed": 5,
  "contacts": [
    {
      "contact_type": "email",
      "value": "office@example.rs",
      "normalized_value": "office@example.rs",
      "verification_status": "source_confirmed",
      "source_url": "https://example.rs/kontakt",
      "outcome": "added"
    }
  ]
}
```

`summary.contacts[].outcome` is `added`, `upgraded` or `existing`.

### Errors and lifecycle

- Missing company: `404 not_found`. Merged company: `409 conflict`.
- Another `pending`/`running` job for the company: `409 conflict` with `details.job_id`.
- Celery dispatch failure: the persisted job is marked `failed` (safe message) and the endpoint returns `503 queue_unavailable` with `details.job_id`.
- Job execution validates the start URL again (defense in depth), crawls outside any database transaction, and applies results in a fresh transaction. A crash is recorded as a safe `failed` job without tracebacks.
- Cancellation during a discovery run discards partial crawl results and marks the job `cancelled`.
- `GET` job/list returns `404 not_found` when the company or job does not belong to the company.

Worker task: `app.workers.tasks.execute_website_enrichment_job(job_id)`.

---

## 3. Crawler and security

Code: `backend/app/crawler/` (`fetching.py`, `extraction.py`, `identity.py`, `crawler.py`).

- **SSRF protection:** every URL — starting URL, every redirect hop, robots.txt, and candidate links before queueing — is checked through `app.core.security.validate_public_url`: only HTTP/HTTPS, public IP destinations, standard ports only, no credentials in URL, DNS resolution results validated, hostname length limit.
- **Same-site restriction:** redirects and links must stay on the same site (apex/`www`/subdomain of the start host); external hosts are skipped. Unrelated sites are never crawled.
- **robots.txt:** respected by default (`CRAWLER_RESPECT_ROBOTS_TXT=true`), fetched through the same SSRF-safe fetcher; a disallow-all or forbidden `robots.txt` blocks crawling; missing `robots.txt` allows crawling.
- **Response guards:** strict `text/html` / `application/xhtml+xml` content-type check (HTML error pages and JSON are never parsed as HTML), streamed body with a hard byte cap (`CRAWLER_MAX_BYTES`), declared `Content-Length` checked first, redirect limit (`CRAWLER_MAX_REDIRECTS`), bounded retries with exponential backoff on retryable statuses (408/425/429/5xx) and transient transport errors.
- **Politeness:** per-domain concurrency limit and minimum delay between request starts; configured descriptive `HTTP_USER_AGENT`.
- **Bounded crawl:** breadth-first crawl of at most `CRAWLER_MAX_PAGES_PER_DOMAIN` pages and depth `CRAWLER_MAX_DEPTH`; links are queued only when the path or anchor text relates to contact/about/company/impressum/team/location/privacy/support pages (including Serbian terms such as `kontakt`, `o-nama`, `firma`, `pravn`, `lokacij`, `podrska`). Tracking parameters and fragments are stripped. If the start page fails, the job fails; a failing secondary page is skipped with a warning.
- **Limits:** totals capped per job (emails 50, phones 50, socials 25; per-page caps and 25 warnings) so a single website cannot exhaust memory or storage.
- **No bypassing:** no CAPTCHA, auth, paywall or anti-bot bypass; no JavaScript execution. The optional Playwright settings exist but are not wired.
- **No outreach:** no SMTP probing, no email sending, no contact verification requests.

---

## 4. Extraction and normalization

- **Emails:** from visible page text and `mailto:` links; normalized/lowercased, deduplicated, obvious noise filtered (placeholder domains such as `example.com`, analytics/asset domains, file-like suffixes, `u003...` artifacts). Each contact stores the exact page URL where it was found.
- **Phones:** from visible text and `tel:` links; the originally displayed number is preserved in `Contact.value` (for example `+381 11 123 4567` or local formatting) and the E.164 international value in `Contact.normalized_value`. Serbian numbers are normalized with the configured `TARGET_COUNTRY_CODE`. Fax lines are ignored. Per-page and per-site duplicates are keyed by normalized value.
- **Social profiles:** only LinkedIn, Facebook and Instagram profile/company URLs; share links, posts, reserved paths, tracking parameters and query strings are rejected/normalized by `parse_social_url`. Normalization strips `www.` and `share.php` is reserved. A profile is only treated as clearly belonging to the company when its slug or link anchor matches company/domain tokens; otherwise it is added as `needs_review` with a warning.
- **Site metadata (identity-matched only):** meta description, `<address>`/`itemprop=address` lines and site name/headings are used for identity evidence and safe missing-field fills.
- **No automatic verification:** extracted contacts are `source_confirmed` only when the website clearly matches the company and (for socials) the profile matches company tokens; otherwise `needs_review`. A website itself never proves that a contact was validated.

---

## 5. Identity matching and application rules

`backend/app/crawler/identity.py` evaluates whether the crawled website belongs to the company using folded company-name and domain tokens against page titles, meta/site names, headings, body text and hostname, plus registration/tax number (`registration_number`, `tax_number`) evidence found in page text. Evidence notes are stored on the job.

Extraction code: `backend/app/services/website_enrichment.py` (`_apply_crawl_result`).

When identity **matches**:

- Missing `description`, `address`, `website` (and `website_domain` derived from the stored website if missing) are filled only when empty and not in `manual_fields`; each change is written to verification history with source `website:<domain>` (truncated to 100 chars).
- A `CompanySource` link for `Official company website` with `source_record_id=domain` and source URL is added/refreshed (`source_linked=true`).
- Company `verification_status` is upgraded to `source_confirmed` only when `verification_upgrade_allowed` permits it (never downgrades or overrides human `verified`/`invalid`, never touches `manual_fields`).
- `discovery_status` moves from `discovered`/`needs_enrichment` to `enriched` when not manual.
- New contacts use source `Official company website` and the exact page URL; emails/phones get `source_confirmed`; socials get `source_confirmed` only when slug/anchor matches company tokens, otherwise `needs_review` with a warning.
- Existing contacts (matched by type + normalized value, or social slug) keep their value and source attribution; their verification status is upgraded only if `verification_upgrade_allowed` allows it (e.g. `discovered`/`needs_review`/`unverified` → `source_confirmed`), preserving human `verified`/`invalid` decisions. Existing `manual_fields` and human decisions are never overwritten.

When identity **does not match**:

- Company fields, source links and verification/discovery statuses are not changed.
- New contacts are still stored, but always as `needs_review`; a warning explains that the website does not clearly match the company.

Quality score and history entries are refreshed after applying results.

---

## 6. Discovery integration

Discovery run option `options.enrich_websites` (boolean):

- Always sent by the Discovery Center checkbox (default checked).
- When absent in stored options, defaults to `DISCOVERY_DEFAULT_ENRICH_WEBSITES` (default `true`).
- `DISCOVERY_ENRICHMENT_LIMIT` (default `0` = unlimited) caps how many companies are enriched per run; remaining companies get `website_skipped_limit`.

Execution (`backend/app/discovery/engine.py`):

- After source steps finish, the engine processes the run's `DiscoveryRunCompany` links in order. Links with `enrichment_status` `null` or `source_ingested` are eligible; already completed links are preserved.
- Each eligible company is inspected with an isolated database session:
  - no website → `website_skipped_no_website` (counts as skipped);
  - unsafe/non-crawlable/invalid stored website or merged/deleted company → `website_failed` with safe error;
  - limit reached → `website_skipped_limit`;
  - otherwise a `WebsiteEnrichmentJob` (`origin=discovery`, linked to the run) is created and executed inline through `execute_enrichment_job`.
- Job outcomes: `completed` with identity matched → `website_enriched`; `completed` without identity match → `website_needs_review`; `failed` → `website_failed`; `cancelled` → `website_cancelled`.
- Per-company failures are isolated and never fail the source steps or the run; they are added to run warnings/errors and progress counters.
- Enrichment runs even when all source steps fail (companies created by successful ingestion can still be enriched); errors are recorded.
- When enrichment is disabled, discovery links end with `source_ingested` and the enrichment phase does not run.
- **Cancellation:** a cancel request during enrichment marks the current job `cancelled` (partial crawl results discarded) and all remaining links `website_cancelled`; the run finalizes as `cancelled`.
- **Retry:** retrying a finished run resets non-complete enrichment links back to `source_ingested` (clearing error/enriched_at), while preserving links whose status is already final (`website_enriched`, `website_needs_review`, `website_skipped_no_website`, and cancelled links are re-eligible). Completed enrichment links are not re-run.
- **Progress:** `run.progress` includes `enrichment_enabled`, `enrichment_total`, `enrichment_processed`, `enrichment_completed`, `enrichment_needs_review`, `enrichment_failed`, `enrichment_skipped`, `current_enrichment`, plus the existing source-step keys. The final run message appends `Website enrichment: X enriched, Y need review, Z failed, W skipped.` when enabled and `enrichment_total > 0`.
- `DiscoveryRunCompany` exposes `enrichment_status`, `enrichment_error`, `enriched_at`.

Discovery enrichment statuses: `source_ingested`, `website_enriched`, `website_needs_review`, `website_failed`, `website_skipped_no_website`, `website_skipped_limit`, `website_cancelled`.

---

## 7. Persistence and migration

- **Model:** `WebsiteEnrichmentJob` (`backend/app/models/enrichment.py`) with table `website_enrichment_jobs`, `Company.enrichment_jobs` relationship, `CompanySource`/`Contact` attribution unchanged.
- **Migration:** `backend/alembic/versions/4b8f0c2d9a71_website_enrichment_jobs.py` (revises `80a48b427919`), creating the table, indexes and constraints; applied automatically by the backend entrypoint (`alembic upgrade head`).
- **Celery task:** `execute_website_enrichment_job` registered in `backend/app/workers/tasks.py`.

---

## 8. Configuration

All variables are defined in `backend/app/core/config.py`, `docker-compose.yml` and `.env.example`; restart `backend` and `worker` after changing them.

| Variable | Default | Effect |
| --- | --- | --- |
| `CRAWLER_TIMEOUT_SECONDS` | `12` | Per-request timeout |
| `CRAWLER_MAX_BYTES` | `1500000` | Maximum HTML response body size |
| `CRAWLER_MAX_PAGES_PER_DOMAIN` | `6` | Maximum pages fetched per company website |
| `CRAWLER_MAX_DEPTH` | `2` | Maximum link depth from the start page |
| `CRAWLER_MAX_REDIRECTS` | `4` | Maximum same-site redirect hops |
| `CRAWLER_MAX_RETRIES` | `2` | Retries for retryable failures (total attempts = retries + 1) |
| `CRAWLER_RETRY_BACKOFF_SECONDS` | `1.5` | Exponential backoff base |
| `CRAWLER_MAX_CONCURRENCY_PER_DOMAIN` | `2` | Per-domain concurrent request limit |
| `CRAWLER_PER_DOMAIN_DELAY_SECONDS` | `1.0` | Minimum spacing between request starts to one domain |
| `CRAWLER_RESPECT_ROBOTS_TXT` | `true` | Respect robots.txt rules |
| `CRAWLER_ENABLE_PLAYWRIGHT`, `CRAWLER_PLAYWRIGHT_TIMEOUT_MS` | `false`, `15000` | Reserved; Playwright rendering is not active |
| `DISCOVERY_DEFAULT_ENRICH_WEBSITES` | `true` | Default when a run does not send `options.enrich_websites` |
| `DISCOVERY_ENRICHMENT_LIMIT` | `0` | Per-run cap on enriched companies (`0` = unlimited) |
| `TARGET_COUNTRY_CODE` | `RS` | Default region for phone normalization |
| `HTTP_USER_AGENT` | descriptive local UA | Sent to websites; set a contact for public deployments |

---

## 9. Tests

All Phase 4 tests use mocks/fixtures only and never touch real websites; DNS is monkeypatched to a public test IP and HTTP is mocked with `respx`.

Backend:

- `backend/tests/test_crawler.py` — **61 tests**: URL safety/SSRF rejection (private IP, localhost, metadata, credentials, ports), empty/too-long URLs, DNS resolution to private IPs, non-HTML content-type rejection, declared and streamed size limits, same-site/external/unsafe redirects, redirect limit, subdomain redirects, robots.txt allow/disallow/forbidden/missing, retries on transient errors and 5xx exhaustion, per-domain throttle, extraction keeping displayed phones and filtering noise/fax, social URL parsing/normalization/rejection, non-crawlable host detection, identity matching evidence rules, social slug/anchor matching, relevant-page/depth/page-limit crawl, cancellation between pages, start-page HTTP/non-HTML errors, secondary-page failure isolation.
- `backend/tests/test_website_enrichment.py` — **20 tests**: happy-path extraction with provenance and source links, explicit website URL filling, manual-field protection, existing-contact upgrade vs human-protected decisions, identity mismatch review-only behavior, validation errors (`no_website`, invalid, unsafe, non-crawlable), 404s, active-job conflict, queue failure (`503`), crashed task bookkeeping, crawl failures not parsing error pages as JSON, cancellation discarding partial results, discovery without enrichment (`source_ingested`), fixture discovery enrichment inline with progress, mixed-source isolation of no-website/non-crawlable failures, enrichment limit skipping, cancellation during crawl, retry resetting unfinished links while preserving completed ones.

Full backend suite after Phase 4: **193 passed** (the only warning is the third-party Starlette/httpx deprecation notice).

Frontend (`Vitest` + Testing Library):

- `frontend/src/components/WebsiteEnrichmentCard.test.tsx` — 4 tests: scan submission and result summary/provenance/warnings, explicit URL + failed job, active job polling state/disabling, API validation error banner.
- `frontend/src/pages/DiscoveryPage.test.tsx` extended: default/disabled `enrich_websites` option payload, enrichment progress counters and per-company outcome/error rendering.
- `frontend/src/components/StatusBadges.test.tsx`, `frontend/src/lib/format.test.ts` extended for enrichment job/discovery status labels and badges.

Full frontend suite after Phase 4: **48 passed in 8 files**; `npx tsc --noEmit` and `npx vite build` pass. (In low-memory environments run `npx vitest run --maxWorkers=1`.)

---

## 10. Limitations and notes

- Only the company's own public website is crawled; directory listings and social networks cannot be targeted as official websites. External links from a company site are never followed.
- JavaScript-rendered/SPA contact data is not extracted (Playwright settings exist but are disabled and not wired); only server-rendered HTML is parsed.
- Crawling respects robots.txt and safe public-URL rules; blocked, unavailable, timed-out or oversized pages fail the job or are skipped with warnings rather than bypassed.
- Extracted contacts are never automatically `verified`; identity-matched contacts are `source_confirmed` and all others stay `needs_review` until a human decides. Automated runs never overwrite human `verified`/`invalid` decisions or `manual_fields`.
- Discovery runs execute enrichment inline in the worker after source ingestion (one company after another) and do not retry failed enrichment jobs automatically; use the company detail card to scan again.
- A website may belong to a parent group/related company; identity matching is heuristic (name/domain tokens, registry evidence) and stores its evidence notes for review.
- No email sending, SMTP probing, CAPTCHA/auth/paywall bypass, or scraping of unrelated sites is implemented.
