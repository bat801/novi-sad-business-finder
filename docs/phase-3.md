# Phase 3 — Discovery Engine

Status: **implemented and tested** (backend + frontend).

Scope: source adapter interface and registry, OpenStreetMap (Overpass) adapter, APR open-data adapter, transparent directory placeholder, synthetic test fixture source, discovery run management, Celery background execution, normalization, classification, deduplication, source attribution and the Discovery Center UI.

Not part of Phase 3 (implemented in later phases): website crawling and contact extraction (Phase 4, see [phase-4.md](phase-4.md)), geocoding and map UI (Phase 5), CSV/JSON import and multi-source merge tooling (Phase 6), analytics/polish (Phase 7), authentication. The sections below describe the Phase 3 discovery behavior; Phase 4 adds website enrichment on top of it.

---

## 1. User-facing features

Frontend route (`frontend/src/App.tsx`):

| Route | Page | Purpose |
| --- | --- | --- |
| `/discovery` | Discovery Center | Source catalog, start a run, run history, live progress, per-source steps and touched companies |

Navigation changes:

- Sidebar now includes **Discovery center** as a primary item.
- Dashboard links to the Discovery Center ("Start discovery") and explains the Phase 3 sources.
- Sources page describes which sources are active in Phase 3 and links to the Discovery Center.

### Discovery Center (`/discovery`)

- **Source catalog:** cards for every registered adapter with source type, availability badge, description, expandable "What is collected, limits & terms" details (what is collected, origin, access requirements, limitations, rate limits, links to source website and license/terms). Unavailable adapters (currently the directory placeholder, and the fixture source when disabled) are shown with the reason and cannot be selected.
- **Start-run form:**
  - Run name (default `Novi Sad discovery`, required, max 200 characters).
  - Target categories: IT and Transportation & logistics (at least one selected; both selected by default).
  - Sources: available adapters only. By default all available non-fixture adapters are selected; if none are available, all available adapters are selected. Fixture is selectable only when the backend reports it as available.
  - Geographic scope: Novi Sad only (`city`, default) or wider Novi Sad area (`wider`).
  - Optional max records per source (whole number 1–5000).
  - Website enrichment checkbox (`options.enrich_websites`, default checked) added by Phase 4.
  - Target city is shown as read-only `Novi Sad` (single configured city).
  - Client-side validation messages plus server error banner; successful creation selects the new run and shows a notice.
- **Run history:** newest first, status filter (all / queued / running / completed / completed with errors / failed / cancelled), pagination (10 runs per page) and manual refresh. Each row shows status, categories, sources, counters and failure count.
- **Live updates:** the run list polls every 3 seconds while any listed run is `pending` or `running`; the selected run detail polls every 1.5 seconds while it is active.
- **Run detail panel** (full-width below the source/form grid):
  - Status badge, option summary, timestamps, error summary banner, cancellation notice.
  - Progress bar and message (`processed_sources` of `total_sources`), current source, warnings and errors lists.
  - Counter badges: discovered, new, updated, duplicate flags, ignored, failed.
  - **Per-source steps table:** display name, adapter id, status badge, attempts, discovered/new/updated/duplicate/ignored/failed counters and safe error message.
  - **Companies touched table:** link to `/companies/:id`, new/updated badge, needs-review badge, category, city, quality score, verification status, website and (Phase 4) enrichment status/error.
  - Actions: **Retry failed sources** when `can_retry` is true and **Cancel run** when `can_cancel` is true.

---

## 2. API reference

Base path: `/api`. Errors use the standard shape `{"error": {"code": "...", "message": "...", "details": ...}}`.

| Method | Path | Purpose | Success |
| --- | --- | --- | --- |
| `GET` | `/api/discovery/sources` | Registered adapter catalog with availability and limitations | `200` list of `AdapterMetadataRead` |
| `POST` | `/api/discovery/runs` | Validate, create and queue a discovery run | `201` `DiscoveryRunDetail` |
| `GET` | `/api/discovery/runs` | List runs newest first; optional `status`, `page`, `page_size` | `200` `Page[DiscoveryRunSummary]` |
| `GET` | `/api/discovery/runs/{run_id}` | Run summary, progress, steps and touched companies | `200` `DiscoveryRunDetail` |
| `POST` | `/api/discovery/runs/{run_id}/retry` | Reset failed steps and re-queue the run | `202` `DiscoveryRunDetail` |
| `POST` | `/api/discovery/runs/{run_id}/cancel` | Cancel a pending run or request cooperative cancel of a running run | `200` `DiscoveryRunDetail` |

### Create request

```json
{
  "run_name": "Novi Sad discovery",
  "target_city": "Novi Sad",
  "categories": ["it", "logistics"],
  "selected_sources": ["openstreetmap", "apr"],
  "options": {
    "geographic_scope": "city",
    "max_records_per_source": 500
  }
}
```

Validation rules:

- `run_name`: 1–200 characters after trimming; blank values rejected.
- `categories`: 1–2 items from `it`, `logistics`; duplicates are removed while preserving order.
- `selected_sources`: 1–10 adapter IDs, trimmed, lowercased and deduplicated. Unknown or unavailable adapters are rejected with `422 validation_error` and a message that includes the availability note (supported IDs: `openstreetmap`, `apr`, `public_directory`, `fixture`).
- `target_city`: optional; when provided it must match the configured `TARGET_CITY` (default `Novi Sad`, case-insensitive), otherwise `422 validation_error`.
- `options`: `geographic_scope` is `city` (default) or `wider`; `max_records_per_source` is optional and must be an integer from 1 to 5000. Unknown option keys are rejected (`extra="forbid"`).
- List query: `page >= 1`; `page_size` defaults to 20 and is clamped to `MAX_PAGE_SIZE` (200); `status` must be a known run status, otherwise `422 validation_error`.

### Run lifecycle and statuses

Run statuses: `pending`, `running`, `completed`, `completed_with_errors`, `failed`, `cancelled`.

Step statuses: `pending`, `running`, `completed`, `failed`, `skipped`.

Finalization rules:

- All steps `completed` (and none failed) → `completed`.
- At least one step `completed` and at least one failed → `completed_with_errors`.
- No step completed → `failed`.
- Cancellation requested → `cancelled`; unfinished steps become `skipped`.
- Run totals (`discovered_count`, `new_company_count`, `updated_company_count`, `duplicate_count`, `ignored_count`, `failed_count`) are always recalculated as the sum of their step counters.
- If individual records fail to ingest but every source step completes, the step records the failures in `failed_count`, the run error summary mentions them, and the source itself still counts as completed.

Cancellation:

- A **pending** run is cancelled immediately; pending steps become `skipped`.
- A **running** run receives `cancel_requested=true`; the worker checks the flag before each source and before every ingested record, keeps records already processed, marks the unfinished step `skipped` and finalizes as `cancelled`. Repeated cancel requests are idempotent while active.
- Cancelling a finished run returns `409 conflict`.

Retry:

- Allowed only for finished runs whose status is `failed` or `completed_with_errors` and that have at least one `failed` step; otherwise `409 conflict` (including active runs).
- Only failed steps are reset to `pending` (timestamps, error and counters cleared). Completed steps are preserved and never re-run. Their counters stay included in the run totals; each retried step keeps its previous `attempts` count and increments on the new attempt.
- The run goes back to `pending` with cleared start/completion/error fields and is re-queued.

Queue failures:

- If Celery dispatch fails, the run and its pending steps are finalized as `failed`/`skipped` with an error summary and the endpoint returns `503 queue_unavailable` with `details.run_id`.
- If the task itself crashes, `mark_run_crashed` persists a failure summary (without exposing tracebacks) and skips unfinished steps.

Progress object (`run.progress`):

```json
{
  "stage": "discovering",
  "total_sources": 2,
  "completed_sources": 1,
  "failed_sources": 0,
  "processed_sources": 1,
  "processed_records": 30,
  "current_source": "APR - Serbian Business Registers Agency",
  "warnings": ["..."],
  "errors": [],
  "message": "Processing 30 record(s) from APR ..."
}
```

Warnings and errors are appended, deduplicated and capped at 20 and 25 entries respectively.

### DiscoveryRunDetail fields

Summary fields: `id`, `run_name`, `target_city`, `selected_categories`, `selected_sources`, `options`, `status`, `progress`, `started_at`, `completed_at`, `created_at`, `updated_at`, `discovered_count`, `new_company_count`, `updated_company_count`, `duplicate_count`, `failed_count`, `ignored_count`, `error_summary`, `cancel_requested`, `can_retry`, `can_cancel`.

Detail adds:

- `steps`: `id`, `source_name`, `adapter_id`, `display_name`, `status`, `attempts`, `started_at`, `completed_at`, `discovered_count`, `new_count`, `updated_count`, `duplicate_count`, `ignored_count`, `failed_count`, `error_message`.
- `companies`: `company_id`, `name`, `category`, `category_label`, `city`, `website`, `verification_status`, `data_quality_score`, `needs_review`, `is_new`, `enrichment_status`, `enrichment_error`, `enriched_at`, `linked_at`.

In production the worker executes the run asynchronously; with `CELERY_EAGER=true` (tests) the run executes inside `POST /api/discovery/runs` before the response returns.

---

## 3. Sources

| Adapter ID | Seeded source name | Type | Availability | What it returns |
| --- | --- | --- | --- | --- |
| `openstreetmap` | `OpenStreetMap` | `osm` | Available when `OVERPASS_ENDPOINTS` is non-empty | Named mapped businesses matching IT or logistics tags in the target bounding box: name, tags, description, address, website, public email/phone/social contacts, coordinates; optional Serbian registration/tax refs from `ref:rs:maticni_broj` / `ref:rs:pib` |
| `apr` | `APR - Serbian Business Registers Agency` | `apr` | Available when `APR_ENABLED=true` and `APR_ENDPOINT` is set | Active companies in the target municipality from the official monthly open-data JSON snapshot, filtered by KD 2010 activity code; name, 8-digit registration number, legal form, founding date, activity code; no address, contacts, PIB or coordinates |
| `public_directory` | `Public business directory` | `directory` | Always unavailable (placeholder) | Nothing; explains that no permitted directory is configured and no scraping is performed |
| `fixture` | `Test fixture (tests/E2E only)` | `fixture` | Available only when `ENABLE_FIXTURE_SOURCE=true` and the fixture file exists | Clearly synthetic records from `backend/fixtures/discovery_fixture.json` with reserved `.example` domains |

Adapter details and the contract for adding new sources are in [docs/discovery-adapters.md](discovery-adapters.md).

---

## 4. Run execution and ingestion pipeline

Execution engine (`backend/app/discovery/engine.py`):

- Runs in the Celery task `app.workers.tasks.execute_discovery_run(run_id)` (worker concurrency 2).
- Loads the persisted run and its steps, marks the run `running`, builds the discovery request from the run options and configured bounding box, and processes only `pending` steps.
- `geographic_scope="wider"` expands each bounding-box side by 0.15 degrees (clamped to valid latitude/longitude ranges).
- Each source is isolated: adapter errors, unexpected exceptions, missing adapters, unavailable adapters or missing seeded source rows fail only that step; remaining sources still execute.
- Optional `max_records_per_source` truncates the adapter record list and appends a warning.
- Every record is ingested in its own short database transaction; one bad record increments the step `failed_count` and adds a safe error message without stopping the rest of the run. Unexpected exception types are reported by class name only, never as tracebacks.
- Safe source errors are stored on the step (for example `HTTP 502 Bad Gateway` or `unexpected content type 'text/html'`) and never include raw HTML or stack traces.

Ingestion (`backend/app/discovery/ingest.py`):

1. **Normalize** the record: clean name, description, address, city (defaults to configured `TARGET_CITY`), website URL/domain, registration and tax numbers, coordinates and location accuracy. Invalid optional values are skipped with warnings.
2. **Classify:**
   - A structured `category_hint` from an adapter (APR KD 2010 code) takes precedence with confidence `0.85`, source set to the adapter ID, and a `source_classification` signal describing the activity group.
   - Otherwise the existing rule-based classifier runs on name, description, tags and extra texts.
   - Records classified as `uncertain` are flagged `needs_review` with an explicit review reason.
3. **Normalize contacts:** supported types are validated and normalized (E.164 phones, lowercase emails, websites); invalid or unsupported values are skipped with warnings; duplicates within the record are removed.
4. **Idempotency / deduplication:**
   - If the same `(source, source_record_id)` is already linked to an active or merged-canonical company, the existing company is enriched and the source link refreshed (no duplicate created).
   - Strong duplicate matches (automatic-merge rules from Phase 2) enrich the existing canonical company and attach the new source link instead of creating a second company.
   - Weaker likely-duplicate matches create a new company flagged `needs_review`, store pending `DuplicateCandidate` pairs for review and increment the step `duplicate_count`.
   - Otherwise a new company is created.
5. **New company defaults:** `verification_status="discovered"`, `discovery_status="discovered"`, source attribution (`CompanySource`) with source name/id, source URL (falls back to the seeded source URL when the record has none), `source_record_id`, raw data reference and `last_seen_at`; initial discovered contacts are linked to the source and normalized; a `DiscoveryRunCompany` row records `is_new=true` and `enrichment_status="source_ingested"`.
6. **Safe enrichment of existing companies:** only missing non-manual fields are filled (description, registration/tax number, address, website), and every change is written to verification history with source `discovery:<adapter_id>`. Fields listed in `manual_fields` are never overwritten. Category is upgraded only from `other`/`uncertain` to `it`/`logistics`. Location is filled or replaced only when incoming accuracy is stronger and location was not set manually. Missing normalized contacts are added as `discovered` with their own source provenance; existing contacts are untouched. Quality score and `last_discovered_at` are refreshed.
7. **Run links:** each touched company is linked to the run in `DiscoveryRunCompany` (one row per run/company; `is_new` stays true if any ingestion in the run created it).

The source fixture uses synthetic data only; no test or code path fabricates real companies or contacts.

Phase 4 adds website enrichment after the source steps (see [phase-4.md](phase-4.md)): when enabled, touched companies with a website are scanned and links receive `website_enriched`, `website_needs_review`, `website_failed`, `website_skipped_no_website`, `website_skipped_limit` or `website_cancelled`; without enrichment they remain `source_ingested`.

---

## 5. Configuration

All discovery settings already exist in `.env.example`, `docker-compose.yml` (passed to both `backend` and `worker`) and `backend/app/core/config.py`:

| Variable | Default | Effect |
| --- | --- | --- |
| `OVERPASS_ENDPOINTS` | Four public Overpass endpoints | Comma-separated endpoints tried in rotation on each retry; empty disables the OSM adapter |
| `OVERPASS_TIMEOUT_SECONDS` | `90` | Request timeout and Overpass query timeout |
| `OVERPASS_MAX_RETRIES` | `2` | Retries after the first attempt (total attempts = retries + 1) |
| `OVERPASS_RETRY_BACKOFF_SECONDS` | `3` | Base for exponential backoff (`base * 2^(attempt-2)`) |
| `OVERPASS_MIN_INTERVAL_SECONDS` | `1.0` | Minimum spacing between consecutive requests by one client |
| `OVERPASS_MAX_RESPONSE_BYTES` | `25000000` | Reject larger responses before JSON parsing |
| `APR_ENABLED` | `true` | Disable the APR adapter when `false` |
| `APR_ENDPOINT` | `https://openapi.apr.gov.rs/api/opendata/companies` | Official monthly JSON snapshot endpoint |
| `APR_TIMEOUT_SECONDS` / `APR_MAX_RETRIES` / `APR_RETRY_BACKOFF_SECONDS` / `APR_MIN_INTERVAL_SECONDS` | `120` / `2` / `3` / `1.0` | APR request limits and retry behavior |
| `APR_MAX_RESPONSE_BYTES` | `100000000` | Snapshot size guard (about 55 MB in practice) |
| `ENABLE_FIXTURE_SOURCE` | `false` | Explicitly enables the synthetic fixture adapter |
| `FIXTURE_SOURCE_FILE` | `/app/fixtures/discovery_fixture.json` | Fixture path; falls back to the bundled fixture when present |
| `HTTP_USER_AGENT` | `novi-sad-business-finder/0.1 (local B2B research tool)` | Sent to Overpass/APR; replace with contact info for public deployments |
| `TARGET_CITY`, `TARGET_COUNTRY_CODE`, `CITY_BBOX_*` | `Novi Sad`, `RS`, city bbox | Validation target, country code and query area |
| `CELERY_EAGER` | `false` | Tests run discovery inline; do not enable in normal use |

`DISCOVERY_DEFAULT_ENRICH_WEBSITES` (default `true`) and `DISCOVERY_ENRICHMENT_LIMIT` (default `0` = unlimited) control the Phase 4 website enrichment phase after discovery ingestion; `CRAWLER_*` settings control the website crawler. See [phase-4.md](phase-4.md).

---

## 6. Tests

Backend (`pytest`, dedicated test database `novi_sad_business_test`, `CELERY_EAGER=true`, `ENABLE_FIXTURE_SOURCE=true`, mocked endpoints `overpass-a.test`, `overpass-b.test`, `apr.test`):

- `backend/tests/test_discovery_adapters.py` — 17 tests: Overpass query building and payload parsing, mocked Overpass POST, polite JSON client retries/rotation/throttling/content-type rejection (HTML and invalid JSON are never parsed), fatal 4xx handling, size limits, timeouts, APR activity classification and filtering, fixture validation and category filtering, directory placeholder, registry metadata/availability and duplicate registration checks.
- `backend/tests/test_discovery_api.py` — 16 tests: source catalog metadata, fixture run lifecycle and idempotency, OSM/APR runs, automatic merge with existing companies, weak duplicate review flags, per-source failure isolation and retry of only failed sources, all-sources-failed and retry recovery, pending/running/mid-run cooperative cancellation, validation errors, list filtering/pagination/not-found, retry/cancel conflicts, record-cap truncation, and queue-dispatch failure handling.

Full backend suite at the end of Phase 3: **112 passed** (the only warning is the third-party Starlette/httpx deprecation notice).

Frontend (`Vitest` + Testing Library):

- `frontend/src/pages/DiscoveryPage.test.tsx` — 7 tests: catalog details and run detail with linked companies, form defaults and payload submission, validation and server errors, retry action, cancel action, run-list error recovery, status-filter API query.
- `frontend/src/components/StatusBadges.test.tsx` extended for run/step status badges.

Full frontend suite at the end of Phase 3: **41 passed in 7 files**. `tsc --noEmit` and `vite build` pass.

No automated test contacts a live public endpoint; live Overpass/APR behavior is subject to endpoint availability and is not asserted in tests.

---

## 7. Limitations and notes

- APR snapshot has no street address, website, email, phone or coordinates; such companies can be enriched from their official website when a website becomes available (Phase 4, [phase-4.md](phase-4.md)) or need manual review.
- OpenStreetMap coverage, tags and contact values depend on volunteer mapping and are not independently verified; coordinates reflect the mapped feature.
- Discovery-created companies start as `discovered` / unverified. Duplicate detection remains heuristic; review flagged candidates before trusting merged data.
- Public Overpass mirrors and the APR endpoint can be slow or return errors (e.g. HTTP 502). Failures are isolated per source, retried with backoff, and exposed with safe messages.
- The directory adapter is a deliberate unavailable placeholder; nothing is scraped.
- The fixture adapter is disabled by default and contains only synthetic `.example` data.
- No scheduling, no geocoding/district polygon lookup beyond existing coordinate helpers, and no automatic background retry loop exist in Phase 3. Website crawling/contact extraction is a separate Phase 4 phase after ingestion (see [phase-4.md](phase-4.md)).
- Single local user, no auth; keep the stack local.
- Frontend changes require rebuilding the frontend image; backend/worker code changes require restarting those containers.
