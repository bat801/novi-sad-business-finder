# Novi Sad Business Finder

A local, self-hosted B2B lead workspace for discovering IT and Transportation & Logistics companies in **Novi Sad, Serbia**, collecting publicly available business contacts, and managing them as a clean, exportable lead list.

The project is built with a free, keyless stack (FastAPI + PostgreSQL/PostGIS + Redis/Celery + React/Vite + MapLibre) and runs entirely in Docker Compose.

> **Project status:** Phase 1 (Foundation), Phase 2 (Core Company Management), Phase 3 (Discovery Engine), Phase 4 (Website Contact Extraction), Phase 5 (Geographic Features), Phase 6 (Advanced Data Management and Import) and Phase 7 (Polish and Reliability) are implemented and tested. Nothing in this repository fabricates companies or contacts: the workspace starts empty and only shows records you create, records imported from your own files, records collected from real public sources by discovery runs, or clearly synthetic fixture records when the test-only fixture source is explicitly enabled.

---

## Current status

| Phase | Scope | Status |
| --- | --- | --- |
| 1 — Foundation | Docker Compose stack, PostgreSQL + PostGIS, Redis, Celery worker, migrations, models, FastAPI/React skeleton, health checks | Done |
| 2 — Core Company Management | Company CRUD, contact CRUD, source catalog, company directory, company details, search/filtering/sorting/pagination, CSV and XLSX export, dedup/merge workflow | Done |
| 3 — Discovery Engine | Discovery Center UI, source adapter interface, OpenStreetMap (Overpass) adapter, APR open-data adapter, directory placeholder, test fixture source, discovery runs, Celery execution, normalization, classification, deduplication, attribution | Done |
| 4 — Website Contact Extraction | Official website identification, robots-aware crawling, email/phone/social extraction, SSRF protection, enrichment jobs and discovery-run integration | Done |
| 5 — Geographic Features | Geocoding (Nominatim), PostGIS queries, 31 seeded OSM district boundaries, interactive MapLibre map with clustering, location card and export metadata | Done |
| 6 — Advanced Data Management | CSV/JSON/XLSX import with mapping, validation, preview, duplicate handling, history and error reports; safe merge/update rules; repeat discovery record refresh | Done |
| 7 — Polish and Reliability | Dashboard analytics and charts, standardized errors/request IDs/logging, dependency health checks, performance indexes, UI polish, expanded tests and deployment readiness | Done |

### What works today

- **Company directory** (`/companies`) with URL-persisted filters, search, sorting and pagination: text search, category, district, source, has email/phone/website/location, verification status, needs review, quality score range, discovery date range.
- **Map view** (`/map`): interactive keyless MapLibre map (OpenFreeMap Liberty style, OSM/ODbL data) with 31 district boundaries, category/approximate marker styles, clustering, marker popups, list↔map↔URL selection sync and URL-synced filters (search, category, district with counts, verification, has email/website, needs review). Links from the dashboard and directory preserve filters; street/approximate/unknown locations use hollow markers.
- **Company management:** create (with automatic rule-based IT/logistics classification, contact normalization and duplicate check), edit, delete, manual verification status with audit history.
- **Geocoding and districts:** on-demand Nominatim geocoding on the company Location card or via API with conservative accuracy (never `exact`), provider-normalized address/provider/timestamp, shared request throttle and database cache; manual location corrections are protected until explicitly overwritten. PostGIS stores real OSM district polygons and assigns the smallest containing district to companies from their coordinates; changing a stored address clears stale geocoder-derived location/metadata unless manually protected.
- **Contacts:** add, edit, set primary, change verification status, delete; automatic normalization (lowercase email, E.164 Serbian phone numbers, normalized website URLs) and one primary contact per type.
- **Duplicate review** (`/duplicates`): likely duplicates are detected on creation and during discovery; the directory warns when a pair needs review; you can merge either record into the other or dismiss the pair.
- **Discovery Center** (`/discovery`): source catalog with availability, access requirements, limits and terms; start a discovery run for IT and/or logistics companies in Novi Sad from available free public sources (OpenStreetMap/Overpass and the official APR open-data snapshot; a permitted directory placeholder; a disabled-by-default synthetic fixture for tests) with an optional **Scan official company websites for contacts** checkbox; live progress polling including website enrichment progress/counters; per-source steps and warnings/errors; per-company enrichment status/error; retry unfinished sources/enrichment; cancel pending or running runs; links to touched companies.
- **Discovery pipeline:** background Celery execution with per-source failure isolation, normalization, rule/structured classification, duplicate merging or review flags, safe enrichment of existing companies without overwriting manual edits, contact normalization and full source provenance. When `enrich_websites` is enabled, discovery runs also scan each touched company's own official website for contacts after source ingestion. Discovery-created companies start as `discovered` (not verified).
- **Website contact extraction:** each active company detail page has a **Website contact scan** card (optional explicit website URL) that queues a background crawl job; results show identity match evidence, extracted emails/phones/LinkedIn/Facebook/Instagram profiles with exact source pages, added/upgraded/existing outcomes, warnings, page summaries and scan history. Crawling is bounded, same-site, robots.txt-aware, SSRF-protected and never auto-verifies contacts: identity-matched contacts are `source_confirmed`, unmatched or unrelated social profiles are `needs_review`, and human `verified`/`invalid` decisions and `manual_fields` are preserved. Phone values keep the displayed number in `value` and E.164 in `normalized_value`. No SMTP probing or outreach.
- **Import** (`/import`): upload CSV, JSON or XLSX files (legacy CSV header auto-detected, manual mapping for all 20 target fields), choose merge (`create_or_merge`) or create-only mode, review validation errors, duplicate matches, planned changes, contacts to add and missing key fields in a dry-run preview, adjust the mapping without writing data, commit (repeatable and idempotent, per-row failure isolation, manual fields and verified/invalid records protected), browse import history, and download a UTF-8 CSV or JSON error report. Limits: 5 MB, 5,000 rows, 100 columns (configurable). No geocoding or website enrichment during import.
- **Sources catalog** (`/sources`): 7 built-in sources with type, reliability level, description and current attribution counts.
- **Export:** filtered or selected companies to CSV (UTF-8 BOM) and XLSX, 38 columns (including `normalized_address`, `geocoding_provider`, `geocoded_at`), capped at 50,000 rows.
- **Dashboard** (`/`): live analytics from actual database records — 12 KPI cards with drill-down links (total, IT, logistics, email, phone, website, verified, needs review, mapped, quality tiers, pending duplicates), Recharts charts for companies by category and district (including unassigned), contact-information completeness, 30-day discovery history totals/timeline and recent runs, recently updated companies, source catalog summary, quality-score explanation, empty-workspace guidance and refresh. Uses two dedicated analytics endpoints and isolates history errors from the summary.
- **Health checks:** every container has a health check; `GET /api/health` returns `200 ok` only when PostgreSQL and Redis probes succeed and `503 degraded` otherwise, so unhealthy dependencies surface in container status and probes. The sidebar shows whether the API is reachable. Every API response includes `X-Request-ID`, errors use one JSON shape, and request logs are structured JSON.

### Not implemented yet

- No authentication: the app is designed for a single local user and treats API requests as a local admin. The data model and API are structured so auth/roles can be added later.
- No saved dashboard views, custom dashboard date-range picker, chart image/PDF export, analytics caching, application-level rate limiting, metrics/tracing or optional `/api/data-quality/*` endpoints.
- No scheduled/periodic discovery runs: runs are started manually from the Discovery Center or API.
- The public business directory adapter is an unavailable placeholder; nothing is scraped.
- No JavaScript rendering for websites: Playwright settings exist but are disabled/not wired; only server-rendered HTML is crawled.
- No contact verification emails, SMTP probing or outreach.
- No automatic geocoding during discovery or imports (Phase 5 geocoding is on demand from the company profile or API), and no routing/address autocomplete/reverse geocoding.
- No import rollback/undo, import scheduling, multi-sheet XLSX handling, or automatic website enrichment for imported companies.

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | React 18, TypeScript, Vite 6, Tailwind CSS, TanStack Query 5, React Router 6, MapLibre GL JS 4, Recharts 2, Lucide icons |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, pandas + openpyxl for exports, phonenumbers, httpx, BeautifulSoup4 (Playwright installed but not active) |
| Database | PostgreSQL 16 with PostGIS 3.4 (`postgis/postgis:16-3.4`) |
| Queue | Redis 7, Celery 5 |
| Web server | nginx 1.27 (serves the built frontend and proxies `/api/` to the backend) |
| Tests | pytest + FastAPI TestClient (backend), Vitest + Testing Library + jsdom (frontend) |

---

## Architecture

```
Browser
  │  http://localhost:3000
  ▼
frontend (nginx)
  ├── /*        → built React SPA
  └── /api/*    → proxy to backend:8000
                       │
                       ▼
                 backend (FastAPI, :8000 exposed)
                   ├── PostgreSQL 16 + PostGIS (db:5432)   persistent data in ./.local-data/postgres
                   └── Redis (redis:6379)                  persistent queue data in ./.local-data/redis
                         ▲
                         │ broker
                 worker (Celery, concurrency 2)            runs discovery jobs (`execute_discovery_run`),
                                                           website enrichment (`execute_website_enrichment_job`) and `ping`
```

Repository layout:

```
backend/
  app/
    api/          FastAPI routers (v1: health, dashboard, companies incl. map/geocode, contacts, sources/districts incl. GeoJSON, export, imports, duplicates, discovery, website enrichment)
    core/         settings, error types, logging, SSRF URL guards
    crawler/      SSRF-safe polite fetcher, robots.txt handling, HTML contact extraction, identity/social matching, bounded crawler
    db/           SQLAlchemy session, idempotent seeding (7 sources, 31 OSM districts)
    discovery/    adapter contract/registry, OSM/Overpass, APR, directory placeholder, fixture, engine (with enrichment phase), ingestion (with same-source refresh), polite HTTP client
    models/       SQLAlchemy models and enum-like values (including ImportBatch, WebsiteEnrichmentJob and GeocodingCache)
    schemas/      Pydantic request/response schemas
    seed_data/    31 real Novi Sad district boundaries from OSM (GeoJSON, ODbL 1.0)
    services/     company/contact/duplicate/export/quality/classification/normalization/geo/geocoding/discovery-run/website-enrichment/dashboard analytics logic and import parsing/validation/plans/batches
    workers/      Celery app and tasks (`ping`, `execute_discovery_run`, `execute_website_enrichment_job`)
  alembic/        database migrations
  tests/          pytest suite (uses a separate test database; external network calls are mocked)
  fixtures/       synthetic discovery fixture (`discovery_fixture.json`)
frontend/
  src/
    components/   layout with Suspense/ErrorBoundary, UI primitives, modals, badges, WebsiteEnrichmentCard, MapView, CompanyLocationCard
    hooks/        debounced value
    lib/          API client, React Query keys/invalidation, filter/map URL serialization, map GeoJSON/style helpers, formatting
    pages/        Dashboard, Companies, CompanyDetail, Map, Discovery, Duplicates, Sources, Import, NotFound
docs/
  phase-2.md            Phase 2 feature, API, data-rule and test reference
  phase-3.md            Phase 3 discovery engine, API, pipeline, tests and limitations
  phase-4.md            Phase 4 website crawling, extraction, enrichment jobs/API, discovery integration, tests and limitations
  phase-5.md            Phase 5 geocoding, district/PostGIS rules, map UI/API, migration, configuration, tests and limitations
  phase-6.md            Phase 6 import formats, mapping/validation, duplicate/merge rules, API, migration, config, tests and limitations
  phase-7.md            Phase 7 dashboard analytics/API, reliability/logging/health, performance indexes, UI polish, deployment checklist, tests and limitations
  discovery-adapters.md Source adapter contract and guide for adding adapters
scripts/
  dev.cmd         Windows helper for build/run/test/maintenance
docker-compose.yml
.env.example      documented environment variables
```

---

## Requirements

- **Docker Desktop** (Windows or macOS/Linux) with Docker Compose v2, or Docker Engine + Compose plugin.
- Ports `3000` and `8000` available on the host (configurable via `FRONTEND_PORT` and `BACKEND_PORT`).
- No API keys, accounts or paid services are required.
- Optional for native frontend test runs: Node.js 20+ (tests also run in a container).

---

## Quick start

From the repository root (Windows `cmd.exe` / PowerShell):

```bat
scripts\dev.cmd up
```

This copies `.env.example` to `.env` if it does not exist, builds the images, and starts the stack in the background. On the very first run the backend container waits for PostgreSQL and Redis, applies Alembic migrations, seeds the built-in sources, and starts the API.

Open:

| Service | URL |
| --- | --- |
| Application UI | http://localhost:3000 |
| API health | http://localhost:8000/api/health |
| Swagger UI | http://localhost:8000/docs |

Equivalent raw Docker commands:

```bat
docker compose up -d --build
docker compose ps
```

Check status: `scripts\dev.cmd ps` (all five services should become `healthy`).

Stop the stack without deleting data: `scripts\dev.cmd down`.

---

## Environment configuration

Copy `.env.example` to `.env` and adjust as needed. Every value has a working local default in `docker-compose.yml`, so the stack starts without any edits.

Key variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ENVIRONMENT`, `LOG_LEVEL` | `development`, `INFO` | Runtime environment name and log verbosity |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `novi_sad`, dev password, `novi_sad_business` | Database credentials |
| `DATABASE_URL` | `postgresql+psycopg://novi_sad:novi_sad_dev_password@db:5432/novi_sad_business` | SQLAlchemy connection string inside Compose |
| `REDIS_URL` | `redis://redis:6379/0` | Celery broker/backend and health check |
| `CELERY_EAGER` | `false` | Run tasks inline (tests only) |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated allowed origins |
| `TARGET_CITY`, `TARGET_COUNTRY_CODE` | `Novi Sad`, `RS` | Geographic scope; also default city and phone region |
| `CITY_CENTER_LAT/LON`, `CITY_BBOX_*` | Novi Sad center and bounding box | Scope for discovery queries (`wider` expands the bbox by 0.15°) |
| `HTTP_USER_AGENT` | `novi-sad-business-finder/0.1 (local B2B research tool)` | Descriptive User-Agent for external requests; replace with a contact for public deployments |
| `OVERPASS_ENDPOINTS`, `OVERPASS_TIMEOUT_SECONDS`, `OVERPASS_MAX_RETRIES`, `OVERPASS_RETRY_BACKOFF_SECONDS`, `OVERPASS_MIN_INTERVAL_SECONDS`, `OVERPASS_MAX_RESPONSE_BYTES` | Public Overpass endpoints and polite limits | Phase 3 OpenStreetMap adapter (endpoint rotation, retries, throttling, size guard) |
| `APR_ENABLED`, `APR_ENDPOINT`, `APR_TIMEOUT_SECONDS`, `APR_MAX_RETRIES`, `APR_RETRY_BACKOFF_SECONDS`, `APR_MIN_INTERVAL_SECONDS`, `APR_MAX_RESPONSE_BYTES` | Official APR open-data endpoint and polite limits | Phase 3 APR monthly JSON snapshot adapter |
| `GEOCODER_PROVIDER`, `NOMINATIM_BASE_URL`, `GEOCODER_RATE_LIMIT_SECONDS`, `GEOCODER_TIMEOUT_SECONDS` | `nominatim`, public Nominatim endpoint, `1.1`, `20` | Phase 5 geocoding: provider (`nominatim` only), public Nominatim base URL, shared request throttle interval and timeout; follows public-instance policy (descriptive UA, ~1 req/s, no bulk geocoding) |
| `CRAWLER_TIMEOUT_SECONDS`, `CRAWLER_MAX_BYTES`, `CRAWLER_MAX_PAGES_PER_DOMAIN`, `CRAWLER_MAX_DEPTH`, `CRAWLER_MAX_REDIRECTS`, `CRAWLER_MAX_RETRIES`, `CRAWLER_RETRY_BACKOFF_SECONDS`, `CRAWLER_MAX_CONCURRENCY_PER_DOMAIN`, `CRAWLER_PER_DOMAIN_DELAY_SECONDS`, `CRAWLER_RESPECT_ROBOTS_TXT` | `12`, `1500000`, `6`, `2`, `4`, `2`, `1.5`, `2`, `1.0`, `true` | Phase 4 website crawler limits (timeout, response size, pages, depth, redirects, retries/backoff, per-domain concurrency/spacing, robots.txt) |
| `CRAWLER_ENABLE_PLAYWRIGHT`, `CRAWLER_PLAYWRIGHT_TIMEOUT_MS` | `false`, `15000` | Reserved Playwright rendering settings; not active |
| `DISCOVERY_DEFAULT_ENRICH_WEBSITES`, `DISCOVERY_ENRICHMENT_LIMIT`, `ENABLE_FIXTURE_SOURCE`, `FIXTURE_SOURCE_FILE` | `true`, `0`, `false`, `/app/fixtures/discovery_fixture.json` | Phase 3/4 settings; `DISCOVERY_DEFAULT_ENRICH_WEBSITES` is the fallback when a run sends no `enrich_websites` option; `DISCOVERY_ENRICHMENT_LIMIT` caps enriched companies per run (`0` = unlimited); `ENABLE_FIXTURE_SOURCE` enables the synthetic test-only fixture adapter (keep `false` in normal use) |
| `IMPORT_MAX_BYTES`, `IMPORT_MAX_ROWS`, `IMPORT_MAX_COLUMNS` | `5000000`, `5000`, `100` | Phase 6 import limits: maximum uploaded file size in bytes, data rows and header columns |
| `MAX_REQUEST_BYTES` | `10000000` | Phase 7 API request body limit (effective limit is `max(MAX_REQUEST_BYTES, IMPORT_MAX_BYTES)` so import uploads are never blocked by a lower global cap); oversized `Content-Length` returns `413 payload_too_large` |
| `BACKEND_PORT`, `FRONTEND_PORT` | `8000`, `3000` | Host port mapping |
| `VITE_API_BASE_URL`, `VITE_MAP_STYLE_URL` | `/api`, `https://tiles.openfreemap.org/styles/liberty` | Frontend build-time variables: API base path and MapLibre style URL (OpenFreeMap Liberty by default; style, sprites, fonts and tiles load in the browser) |

Notes:

- **Never commit real secrets.** `.env` is local-only.
- `MAX_PAGE_SIZE` (default `200`) and `EXPORT_MAX_ROWS` (default `50000`) exist as backend settings in `backend/app/core/config.py` but are not wired through `docker-compose.yml` or `.env.example`; the `IMPORT_MAX_*` and `MAX_REQUEST_BYTES` limits are wired through both.
- The backend and worker environment blocks in `docker-compose.yml` share the discovery/APR/crawler/geocoder/import/request-limit variables; restart both `backend` and `worker` after changing these settings or backend code. `VITE_*` variables are baked into the frontend image at build time, so rebuild the frontend after changing them.

---

## Database setup, migrations and seed data

Data is stored in `.local-data/postgres` and `.local-data/redis` inside the repository, so it survives container restarts and `docker compose down`. The backend container entrypoint (`backend/docker-entrypoint.sh`) automatically runs on start:

1. `alembic upgrade head` — apply database migrations.
2. `python -m app.db.seed` — idempotently seed reference data.

Seeding creates/updates the 7 built-in sources: OpenStreetMap, Official company website, APR - Serbian Business Registers Agency, Public business directory, Manual entry, CSV/JSON import, and Test fixture (tests/E2E only).

District polygons come from the shipped `backend/app/seed_data/novi_sad_districts.geojson`: **31 real Novi Sad district boundaries** from OpenStreetMap via Nominatim (ODbL 1.0). Seeding normalises each geometry in PostGIS to a valid SRID 4326 `MultiPolygon` (`ST_MakeValid`, polygon extraction, `ST_Multi`) and upserts districts by `(name, city)`, refreshing existing boundaries; re-running creates no duplicates. Company coordinates are assigned to the smallest containing district for the company's city.

Migration `5a7d3c9e1b42` adds geocoding metadata to companies (`normalized_address`, `geocoding_provider`, `geocoded_at`); the `geocoding_cache` table is part of the initial schema. Migration `9f3b7d2e6a10` adds the `import_batches` table for import previews, results and history. Migration `7c1e4a9b2d30` (Phase 7) adds performance indexes for company recency/quality/discovery dates, contact presence checks, discovery-run history and import-batch history (upgrade/downgrade round-trip verified). Existing data is preserved when upgrading.

Useful commands:

```bat
scripts\dev.cmd migrate                  Apply migrations manually
scripts\dev.cmd makemigration "message"  Create an autogenerated Alembic revision
scripts\dev.cmd seed                     Re-run reference seeding
scripts\dev.cmd psql                     Open psql in the database container
scripts\dev.cmd reset                    Stop the stack and delete .local-data (asks for confirmation)
```

---

## Running and developing

- **Backend and worker** mount `./backend` into the containers. Python code changes are visible after a restart (`scripts\dev.cmd restart backend worker` or `docker compose restart backend`); uvicorn runs without `--reload`.
- **Frontend** is compiled at image build time and served by nginx. After changing frontend code, rebuild and recreate the frontend container:

  ```bat
  docker compose build frontend
  docker compose up -d --no-deps --force-recreate frontend
  ```

  (`scripts\dev.cmd up` rebuilds all services.)
- Logs: `scripts\dev.cmd logs` (backend, worker, frontend) or `scripts\dev.cmd logs backend`.
- Frontend calls the API through the same origin (`/api`), proxied by `frontend/nginx.conf` to `backend:8000`; the frontend container health check uses `wget` against `127.0.0.1`.

---

## Running tests

Backend tests use a dedicated database `novi_sad_business_test` in the same PostgreSQL container and truncate all tables before each test. They never touch the development database.

```bat
scripts\dev.cmd test            Run backend tests (pytest)
scripts\dev.cmd test-backend    Same as test
scripts\dev.cmd test-frontend   Build the frontend `test` stage and run Vitest in Docker
scripts\dev.cmd test-all        Backend tests, then frontend tests
```

Pass pytest arguments through `dev.cmd`, for example:

```bat
scripts\dev.cmd test tests/test_export_api.py -k csv
```

Frontend unit tests can also run natively if `frontend/node_modules` is installed:

```bat
cd frontend
npx vitest run
```

Status at the end of Phase 7:

- Backend: **229 tests passed, 2 warnings** (third-party Starlette/httpx deprecation notices only).
- Frontend: **84 tests in 14 files passed** (formatting, query including map URL/filter helpers, badges including enrichment/discovery/accuracy, pagination, create-company modal, companies page including map links, Discovery Center with enrichment progress/options, WebsiteEnrichmentCard, MapView, MapPage, CompanyLocationCard, ImportPage, DashboardPage and ErrorBoundary); `npx tsc --noEmit` and `npx vite build` pass. On machines with limited memory, run `npx vitest run --maxWorkers=1`.

Backend coverage spans companies CRUD and validation, filters/search/sort/pagination, contacts, duplicate detection and merge/dismiss, sources/districts, CSV/XLSX export, classification, normalization, quality scoring, geo helpers, security URL guards, health, Phase 3 discovery (Overpass query/parsing, mock-based polite HTTP fetching/retries/content validation, APR filtering, fixture and directory adapters, registry metadata, run lifecycle, failure isolation/retry, cancellation, validation and queue failures, repeat discovery refresh), Phase 4 website extraction (crawler/SSRF/robots/redirect/size/retry/politeness tests, extraction and social parsing, identity matching, enrichment job lifecycle, validation/conflict/queue errors, cancellation, human-decision protection, discovery enrichment/progress/limit/retry integration), Phase 5 geographic features (query building, conservative accuracy classification, throttle, provider configuration/SSRF validation, Nominatim client parsing and strict JSON/content-type/size/redirect errors, database caching, manual location protection/overwrite, address-change invalidation, metadata/district/history/quality updates, 31 real OSM district seeding/GeoJSON/counts/filtering, map point and bounding-box validation, and 38-column export headers), and Phase 6 imports (legacy CSV preview/commit with contacts/quality/history, repeat imports updating existing records while preserving manual fields, protected company skipping, create-only duplicate flagging, JSON wrapper/auto-mapping/mapping patch, XLSX validation and CSV error report, missing-name blocking and within-file duplicates, upload limits/rejections, coordinate/category/contact validation details, import history pagination/errors, idempotent re-commit). Phase 3–6 tests use `respx` mocks, synthetic fixtures and generated files only; no test crawls a real website, contacts live Nominatim/Overpass/APR endpoints, or loads live map tiles. Phase 7 adds dashboard API tests (empty workspace, validation, active/merged/invalid-contact filtering, breakdowns, completeness, discovery timeline/totals/window/recent limits) and reliability tests (standard 405 with `Allow`, request ID generation/echoing, safe 500 with one structured log record, `413 payload_too_large`, degraded health on DB/Redis probe failures, JSON log fields), plus frontend tests for dashboard endpoint usage/filter links/charts/error isolation and the render ErrorBoundary (see [docs/phase-7.md](docs/phase-7.md)). An API-level end-to-end workflow test (`backend/tests/test_e2e_workflow.py`) runs the full main flow using the synthetic fixture discovery source: empty workspace → discovery run → directory → search/filters → company details with contact/source attribution → dashboard summary/history → filtered and selected CSV export.

---

## API overview

- Base URL through the frontend proxy: `http://localhost:3000/api` (direct backend: `http://localhost:8000/api`).
- Interactive docs: http://localhost:8000/docs.
- Errors always use the shape `{"error": {"code": "...", "message": "...", "details": ...}}` for every HTTP error, including router 404/405 (`method_not_allowed` with `Allow`), validation `422 validation_error`, unhandled `500 internal_error` (safe message), and `413 payload_too_large`; domain codes include `address_required`/`geocoding_no_result` (422), `not_found` (404), `conflict` (409, including `location_manual_override`), `bad_request` (400), `geocoder_invalid_response` (502), `geocoder_unavailable`/`source_unavailable`/`queue_unavailable` (503), `configuration_error` (500), `internal_error` (500).
- Every response includes an `X-Request-ID` header (echoed from the request or generated); `GET /api/health` returns `200` only when PostgreSQL and Redis probes succeed and `503` with `status: "degraded"` otherwise.

Main endpoint groups:

| Group | Endpoints |
| --- | --- |
| Health | `GET /api/health` (`200 ok` / `503 degraded`) |
| Dashboard | `GET /api/dashboard/summary`, `GET /api/dashboard/discovery-history` (`days` 1–365, default 30; `limit` 1–50, default 10) |
| Companies | `GET/POST /api/companies`, `GET /api/companies/map`, `GET/PATCH/DELETE /api/companies/{id}`, `POST /api/companies/{id}/verify`, `POST /api/companies/{id}/geocode`, `POST /api/companies/{id}/merge` |
| Contacts | `GET/POST /api/companies/{id}/contacts`, `PATCH/DELETE /api/contacts/{id}` |
| Duplicates | `GET /api/duplicates`, `GET /api/duplicates/{id}`, `POST /api/duplicates/{id}/merge`, `POST /api/duplicates/{id}/dismiss` |
| Sources & districts | `GET /api/sources`, `GET /api/districts`, `GET /api/districts/geojson` |
| Discovery | `GET /api/discovery/sources`, `POST /api/discovery/runs`, `GET /api/discovery/runs`, `GET /api/discovery/runs/{id}`, `POST /api/discovery/runs/{id}/retry`, `POST /api/discovery/runs/{id}/cancel` |
| Website enrichment | `POST /api/companies/{id}/website-enrichment`, `GET /api/companies/{id}/website-enrichment`, `GET /api/companies/{id}/website-enrichment/{job_id}` |
| Import | `POST /api/imports/preview`, `GET /api/imports`, `GET /api/imports/{id}`, `PATCH /api/imports/{id}`, `POST /api/imports/{id}/commit`, `GET /api/imports/{id}/errors`, `GET /api/imports/{id}/errors.csv` |
| Export | `GET /api/export/companies.csv`, `GET /api/export/companies.xlsx` (same filters as the directory, or `ids=...` for a selection) |

See [docs/phase-2.md](docs/phase-2.md) for the full Phase 2 API reference, query parameters, business rules and export format, [docs/phase-3.md](docs/phase-3.md) for the discovery API, run lifecycle, ingestion rules and tests, [docs/phase-4.md](docs/phase-4.md) for the website enrichment API, crawler security, extraction/identity rules, discovery integration and tests, [docs/phase-5.md](docs/phase-5.md) for geocoding policy/accuracy, district/PostGIS rules, map APIs/UI, migration, configuration and tests, [docs/phase-6.md](docs/phase-6.md) for import formats, mapping/validation rules, duplicate/merge safety, API, migration, configuration and tests, and [docs/phase-7.md](docs/phase-7.md) for dashboard API shapes/aggregation rules, dashboard UI/charts, error/request-ID/logging/health behavior, performance indexes, deployment checklist and tests.

---

## Available data sources

The Sources page and `GET /api/sources` list the seven built-in sources. The Discovery Center and `GET /api/discovery/sources` list the registered adapters with live availability and limitations.

| Source | Type | Reliability | Current role | Next role |
| --- | --- | --- | --- | --- |
| Manual entry | `manual` | high | Default attribution for companies and contacts created through the UI or API | Same |
| Official company website | `website` | high | Phase 4 website crawl/extraction source: new website contacts are attributed to this source with the exact page URL (`source_record_id=domain`); identity-matched companies also get a `CompanySource` link | Same |
| OpenStreetMap | `osm` | high | Phase 5 map and district role: Overpass discovery adapter (keyless public endpoints, polite pacing/retries) plus the shipped source of 31 Novi Sad district boundaries (via Nominatim, ODbL 1.0) | Same |
| APR - Serbian Business Registers Agency | `apr` | high | Phase 3 adapter reads the official keyless monthly open-data JSON snapshot (no scraping) and keeps active target-city companies by KD 2010 activity code | Same; touched companies can be enriched from their official website in Phase 4 |
| Public business directory | `directory` | medium | Placeholder adapter: always unavailable, no scraping | Only adapters with permitted public access |
| CSV/JSON import | `import` | medium | Phase 6 import source: imported companies and contacts are attributed to it with `source_record_id`, optional source URL and batch/filename/row reference | Same; used for repeat-import matching by source record |
| Test fixture (tests/E2E only) | `fixture` | low | Synthetic fixture adapter, disabled by default (`ENABLE_FIXTURE_SOURCE=false`), used only by tests and explicitly enabled demos | Same |

Only public, permitted sources are integrated. Every company keeps a provenance link (`CompanySource`) naming the source, optional source URL, record id and raw metadata. Discovery-created companies start as `discovered` (unverified), and the verification badge and history are the indicators of trust, not the source reliability badge alone.

---

## Export and import

**Export (implemented):**

- `GET /api/export/companies.csv` — UTF-8 with BOM (`EF BB BF`), comma-separated, quoted where needed, UTC ISO timestamps.
- `GET /api/export/companies.xlsx` — single `Companies` sheet via openpyxl, frozen header row, adjusted column widths.
- Both accept the directory filters plus optional `ids=1,2,3`. `ids` is combined with the active filters (intersection), so the UI can export either the current filtered result or only the checked rows from it; results keep the chosen sort order. Empty results are still exported as a header-only file.
- 38 columns from `company_id` through `updated_at`, including category/classification details, website, registration/tax numbers, address, district, coordinates, `location_source`, `normalized_address`, `geocoding_provider`, `geocoded_at`, primary and all active contacts, sources, verification status, quality score, review flags and timestamps.
- Max 50,000 rows per export. Response headers: `Content-Disposition`, `X-Export-Rows`, `X-Export-Total`, `X-Export-Limited`.
- In the UI, use **Export CSV / Export XLSX** for the current filtered result, or select rows with the checkboxes to export only the selection.

**Import (implemented, Phase 6):**

- `POST /api/imports/preview` accepts a `.csv`, `.json` or `.xlsx` file (`multipart/form-data`) and optional `mode` (`create_or_merge` default, or `create_only`) and stores a previewed batch without writing companies.
- **CSV** supports UTF-8/Windows-1250, detects `, ; tab |` delimiters and auto-maps headers including the legacy `name, category, address, lat, lng, website, email, phone, linkedin, facebook, description, sourceUrl`; **JSON** accepts an array, one object or an object wrapping an array under `companies`/`records`/`data`/`items`; **XLSX** reads the active worksheet's first sheet with the first non-empty row as header. Limits: 5 MB, 5,000 data rows, 100 columns (`IMPORT_MAX_*`).
- **Mapping:** 20 target fields (`name` required; category, description, website, address, city, registration/tax numbers, coordinates/accuracy, email/emails, phone/phones, LinkedIn/Facebook/Instagram, source URL/record id). Unmapped columns and missing key fields (website, email, phone, address, coordinates) are reported explicitly; `PATCH /api/imports/{id}` replaces the mapping/mode and re-evaluates the preview.
- **Validation:** strict per-row validation with field errors; missing fields are warnings for review, not errors. Contact values are normalized and imported as `discovered` contacts; categories not supplied are auto-classified (uncertain results flagged for review).
- **Duplicates and safety:** preview reports duplicate matches against the database and earlier rows in the same file. In `create_or_merge`, rows matching the same import source record update that company unless it is `verified`/`invalid` (skipped); strong database duplicates update (or are skipped if protected); within-file auto-duplicates are skipped; weaker matches create a new record flagged for review. `create_only` always creates new records and flags duplicates. Manual fields are preserved with warnings; address changes clear stale geocoder metadata and stale geocoder-derived coordinates; the district and quality score are recomputed. The legacy CSV header is auto-detected; the preview shows exact planned changes before commit.
- **Commit:** `POST /api/imports/{id}/commit` re-evaluates rows against current data, writes per row (unexpected row failures are isolated as `failed`), marks the batch `committed` and is idempotent on re-commit. Committed batches cannot be patched (`409 conflict`).
- **History and error report:** `GET /api/imports` (paginated, optional `status`), `GET /api/imports/{id}`, `GET /api/imports/{id}/errors` (JSON) and `GET /api/imports/{id}/errors.csv` (UTF-8 BOM CSV with fixed report columns plus original file columns; `include_warnings=true|false`).
- **UI:** `/import` provides upload, mode selection, history, mapping editor, summary counters, missing-field and unmapped-column reporting, filterable row preview with changes/contacts/duplicates/errors, commit, JSON report viewer and CSV error report download.
- **Repeat discovery:** re-running discovery for a source record that is already linked to a company now refreshes changed non-manual fields, contacts and coordinates (recording verification history) instead of only filling missing values; manual fields and manually protected locations are still preserved.

See [docs/phase-6.md](docs/phase-6.md) for the complete import API, file-format, mapping/validation, duplicate/merge and migration reference.

---

## Data quality, classification and duplicates

- **Normalization:** names are diacritic-folded and stripped of common Serbian legal forms for comparison; emails are lowercased and validated; Serbian phone numbers are normalized to E.164 (e.g. `+381211234567`); websites require http(s) and are reduced to a domain; registration/tax numbers are cleaned.
- **Contacts:** unique per `(company, type, normalized value)`; exactly one primary contact per type among active (non-invalid) contacts; contacts added manually default to `unverified`.
- **Classification:** rule-based keyword/tag scoring into `it`, `logistics`, `other` or `uncertain`, with a confidence score and recorded signals. Setting a category manually pins it via `manual_fields`.
- **Quality score (0–100):** transparent weighted breakdown stored on each company — name (10), category (15), website (10), email status (15), phone status (10), address (10), location accuracy (15), source coverage (10), recency (5). It measures completeness and signal quality; **it is not proof that a company or its contacts were verified.**
- **Manual edits:** fields edited manually are recorded in `manual_fields` so future automated enrichment and imports will not overwrite them; every change is written to the verification history.
- **Imports and repeat discovery:** imported rows never overwrite `manual_fields` or update `verified`/`invalid` records in merge mode; changed address/location updates clear stale geocoder provenance; every applied import or same-source discovery refresh writes verification-history entries and recalculates the quality score. Duplicate detection is applied during preview (against the database and within the file) and repeat discovery refreshes changed non-manual fields of the same source record.
- **Geocoding and location:** addresses are geocoded on demand through the public Nominatim instance with a descriptive User-Agent, in-process throttling, strict JSON response validation and a database cache. Results are never classified `exact`: building/POI matches are `building`, road matches `street`, broad places `approximate`, unrecognised types `unknown`. The provider's display name, provider name and UTC timestamp are stored on the company. Manually corrected locations (`location_source=manual` or location keys in `manual_fields`) are protected: geocoding returns `409 location_manual_override` until the caller explicitly sends `overwrite_manual=true`. Changing a stored address clears `normalized_address`, `geocoding_provider`, `geocoded_at` and stale geocoder-derived coordinates unless the location is manually protected. Districts are assigned from coordinates through PostGIS containment against the seeded OSM polygons (smallest containing district for the company's city).
- **Verification:** setting `verified` or `invalid` clears `needs_review`; setting `needs_review` flags the record with a reason. Every verification action is timestamped and stored in history.
- **Duplicate detection:** registration numbers and non-generic website domains trigger an automatic match on create (HTTP 409 unless `allow_duplicate=true` is sent). Exact/very similar names or shared contacts/locations require supporting signals for an automatic match; otherwise a pending `DuplicateCandidate` is created and the company is flagged `needs_review`. Merging consolidates contacts, sources, and missing non-manual fields into the kept company and archives the other (hidden from the directory, read-only, still readable by id). Dismissing keeps both active. The match score is a heuristic, not proof.

Detailed rules are in [docs/phase-2.md](docs/phase-2.md).

---

## Discovery engine (implemented)

The Discovery Center (`/discovery`) and the `/api/discovery/*` endpoints drive the Phase 3 engine:

- **Source adapters:** `openstreetmap` (public Overpass API with endpoint rotation, retries, backoff, throttling and strict JSON validation), `apr` (official keyless monthly open-data JSON snapshot filtered to active target-city companies by KD 2010 activity code), `public_directory` (transparent unavailable placeholder, no scraping) and `fixture` (synthetic test-only records, disabled unless `ENABLE_FIXTURE_SOURCE=true`).
- **Runs:** persisted `DiscoveryRun`, `DiscoveryRunStep` and `DiscoveryRunCompany` records; a Celery task `app.workers.tasks.execute_discovery_run(run_id)` executes the run per source and per record, isolating failures and persisting progress. The worker registers both `execute_discovery_run` and `ping`.
- **Ingestion:** normalization, rule/structured classification, duplicate auto-merge or review flags, safe non-manual enrichment, contact normalization, provenance links and run history; repeated runs update instead of duplicating. When an incoming record matches an existing same-source link, changed non-manual scalar fields, contacts and coordinates are refreshed with verification-history entries (manual fields and manual locations stay protected).
- **Controls:** retry only failed sources; cancel pending runs immediately or running runs cooperatively; run totals always equal the sum of step counters.
- **Configuration:** `OVERPASS_*`, `APR_*`, `CRAWLER_*`, `DISCOVERY_DEFAULT_ENRICH_WEBSITES`, `DISCOVERY_ENRICHMENT_LIMIT`, `ENABLE_FIXTURE_SOURCE`, `FIXTURE_SOURCE_FILE`, `HTTP_USER_AGENT`, `TARGET_CITY`, `CELERY_EAGER` (see `.env.example`). Discovery and website enrichment need the `worker` and `redis` services running; if queue dispatch fails the API marks the run/job failed and returns `503 queue_unavailable`.

See [docs/phase-3.md](docs/phase-3.md) for the discovery API, pipeline and tests, and [docs/discovery-adapters.md](docs/discovery-adapters.md) for the adapter contract and how to add a new source.

---

## Website contact extraction (implemented)

Phase 4 adds official website crawling and public contact extraction:

- **Company detail card:** `Website contact scan` on `/companies/:id` scans the stored website (or an explicitly entered URL) via `POST /api/companies/{id}/website-enrichment`, polls the job while pending/running, and displays identity evidence, extracted contacts with exact source page, added/upgraded/existing outcomes, warnings, scanned pages and scan history.
- **Discovery integration:** runs expose an `enrich_websites` option (Discovery Center checkbox, default checked, controlled by `DISCOVERY_DEFAULT_ENRICH_WEBSITES`); after source ingestion each touched company with a website is enriched inline. Runs show enrichment progress/counters and per-company outcomes (`website_enriched`, `website_needs_review`, `website_failed`, `website_skipped_no_website`, `website_skipped_limit`, `website_cancelled`); disabling enrichment leaves links `source_ingested`.
- **Crawler:** same-site, breadth-first, bounded pages/depth, robots.txt-aware, strict HTML content-type and response-size checks, redirect limit, bounded retries with backoff, per-domain politeness and SSRF validation on every URL (start, redirects, robots.txt, queued links). Only public HTTP/HTTPS destinations on standard ports; no CAPTCHA/auth/paywall bypass, no unrelated sites, no JavaScript rendering.
- **Extraction and trust:** emails from visible text/`mailto:`, phones from visible text/`tel:` preserving the displayed value with E.164 normalization, LinkedIn/Facebook/Instagram profile links; source URL tracked per contact. Identity-matched contacts become `source_confirmed`, unmatched websites or unrelated social profiles become `needs_review`; automated crawls never overwrite human `verified`/`invalid` decisions or `manual_fields`, and no contact is auto-verified from a website alone. No SMTP probing or outreach.

See [docs/phase-4.md](docs/phase-4.md) for the full API, crawler security rules, extraction/identity logic, discovery integration, configuration and tests.

---

## Dashboard analytics and reliability (implemented)

Phase 7 adds live workspace analytics and production-readiness polish:

- **Dashboard UI (`/`):** 12 KPI cards with directory/map/duplicates filter links, Recharts charts for active companies by category (all four categories in stable order incl. zeroes) and by district (districts with companies plus unassigned), contact-information completeness chart and exact counts (email, phone, website, address, coordinates, any contact, email+phone), 30-day discovery history totals/timeline/recent runs, five recently updated companies, source catalog summary and quality-tier explanation. Empty workspaces show onboarding actions for discovery, CSV/JSON/XLSX import and manual entry.
- **Dashboard API:** `GET /api/dashboard/summary` and `GET /api/dashboard/discovery-history` compute all analytics from actual database rows (no hardcoded/demo numbers). Summary counters cover active (non-merged) companies and treat contacts as available when not `invalid`; discovery history supports `days=1..365` (default 30) and `limit=1..50` (default 10), returns a UTC daily timeline, window totals and newest runs. Exact shapes and aggregation rules are in [docs/phase-7.md](docs/phase-7.md).
- **Frontend resilience/performance:** every route is lazy-loaded via `React.lazy` inside `<Suspense>`; a path-keyed `ErrorBoundary` around the routed page shows a safe retry/reload fallback while keeping navigation usable. Dashboard summary and history errors are isolated and independently retryable; Refresh invalidates dashboard queries.
- **Reliability:** all API errors use the standard JSON error shape (including 404, 405 with `Allow`, 422 details and safe 500), every response carries `X-Request-ID`, request/error logs are structured JSON with request IDs and durations, the configurable `MAX_REQUEST_BYTES` limit returns `413 payload_too_large` for oversized declared bodies, and unexpected exceptions are logged once without leaking details. `GET /api/health` returns `200 ok` only when DB and Redis probes pass and `503 degraded` otherwise; the app disposes its DB engine on shutdown.
- **Performance:** migration `7c1e4a9b2d30` adds indexes for company recency/quality/discovery dates, contact presence checks and discovery/import history ordering; dashboard headline counters use one conditional aggregate query; the dashboard makes two API requests instead of many count/list calls.
- **Deployment readiness:** nginx adds `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` headers; Compose enables `init: true` and explicit `stop_grace_period` for backend, worker and frontend; container health checks and JSON logs work with orchestrators. The app still has no authentication, so place it behind TLS and access control before exposing it beyond localhost.

See [docs/phase-7.md](docs/phase-7.md) for endpoint shapes, aggregation rules, reliability details, migration, configuration, deployment checklist, tests and limitations.

---

## Known limitations

- CSV/JSON/XLSX import is synchronous and bounded by 5 MB / 5,000 rows / 100 columns by default; there is no import rollback/undo, batch delete, scheduled import, saved mapping template, multi-column concatenation, or multi-sheet XLSX support, and only the first worksheet is read. Rows with any validation field error are rejected as a whole; imports do not geocode addresses or auto-trigger website enrichment, and the error CSV lists only rows with errors, skips, failures or (when enabled) warnings.
- Dashboard analytics are live per request with no caching; there is no custom date-range picker or saved views (the discovery-history UI is fixed to 30 days / 8 recent runs, API supports 1–365 days / 1–50 runs), recent companies are fixed to five, timeline days without runs are omitted, and the optional suggested `/api/data-quality/*` endpoints were not added. Contact/quality counts indicate availability/completeness, not verification. Charts require JavaScript and Recharts.
- API request-size enforcement relies on `Content-Length` (nginx caps proxied bodies at 25 MB); there is no application-level rate limiting, metrics/tracing, log rotation/shipping, or authentication. `X-Request-ID` from callers is accepted unvalidated. Health checks probe DB and Redis only (not the Celery worker or external sources) and return exception type names only.
- Single local user, no authentication or authorization; do not expose the stack to untrusted networks as-is.
- Discovery uses public best-effort sources: Overpass coverage/tags and APR monthly data can be incomplete or temporarily unavailable (for example HTTP 502), and APR has no street address, contacts or coordinates. Discovery-created companies start as `discovered` and need review or website enrichment.
- Website crawling reads server-rendered HTML only (Playwright is not active), is limited to each company's own site and bounded page/depth limits, and respects robots.txt; sites that block crawlers, time out or return non-HTML simply fail or skip pages with safe warnings.
- Identity matching and social-profile association are heuristic; review evidence/warnings and anything marked `needs_review`. Website extraction never marks contacts `verified`.
- Discovery enrichment runs inline in the worker and does not automatically retry failed enrichment jobs; rescan manually from the company page.
- The public business directory adapter is only a placeholder; the fixture adapter is synthetic and disabled by default.
- Discovery runs are manual (no scheduler); retry only re-queues failed source steps and unfinished enrichment links of one run.
- Geocoding is on-demand only (company profile or API), uses the public Nominatim instance under its usage policy (descriptive User-Agent, ~1 request/second, no bulk geocoding) and is throttled in-process only; discovery and imports do not geocode automatically and failed geocoding requests are not retried in a queue.
- Geocoded coordinates are conservative (`building`, `street`, `approximate` or `unknown`, never `exact`); street/approximate/unknown markers are hollow and should not be treated as door locations. The provider-normalized address and cache entries do not expire automatically; clear cache rows manually for a fresh lookup.
- The map needs browser network access to OpenFreeMap/OpenStreetMap style, tiles, sprites and fonts and WebGL support. The map UI caps results at 5,000 points (with a truncation notice), filters by form filters rather than viewport bbox, and has no district drawing/editing, click-to-set-location, routing, autocomplete, reverse geocoding or batch geocoding.
- District boundaries are static seeded OSM data (31 Novi Sad districts); assignment uses the smallest containing polygon for the company's city and is re-evaluated on location changes only.
- Search is a case-insensitive substring match across several fields, not full-text ranking.
- Deduplication is heuristic and bounded candidate matching; review merge results for important records.
- The frontend is a static build inside its image; frontend code changes require an image rebuild.
- Page size is capped at 200 in code; exports are capped at 50,000 rows.
- Automated end-to-end coverage is API-level (`backend/tests/test_e2e_workflow.py`, synthetic fixture source); there is no browser automation suite (Playwright), and frontend interactions are covered by Vitest/Testing Library tests and the Docker smoke check.

---

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `scripts\dev.cmd up` fails or a container is unhealthy | Run `docker compose ps` and `docker compose logs backend db frontend`. The first build downloads PostGIS and Python/Node images and can take a few minutes. |
| Frontend loads but shows API errors | Open http://localhost:8000/api/health through the backend and http://localhost:3000/api/health through the proxy. Ensure backend and database show `healthy`. |
| Port 3000 or 8000 already in use | Set `FRONTEND_PORT` / `BACKEND_PORT` in `.env` and restart with `scripts\dev.cmd up`. |
| Backend container restarts after a code edit | Check `docker compose logs backend` for import or syntax errors; migrations run automatically on start unless `SKIP_MIGRATIONS=1`. |
| Frontend changes do not appear | The frontend is compiled into the image: run `docker compose build frontend` and `docker compose up -d --no-deps --force-recreate frontend`. |
| Tests fail to connect to the database | Backend tests need the `db` service running (`scripts\dev.cmd up` or at least `docker compose up -d db`); they create/use `novi_sad_business_test` automatically. |
| Discovery run returns `503 queue_unavailable` or stays queued | Check that `redis` and `worker` are healthy (`scripts\dev.cmd ps`, `scripts\dev.cmd logs worker`); the worker must be running the current code after a restart. |
| A discovery source fails (e.g. `HTTP 502`) | Public Overpass/APR endpoints can be temporarily unavailable; the run keeps other sources, shows a safe error on the step, and you can **Retry failed sources** from the Discovery Center after the source recovers. |
| Discovery run has no contacts or address (APR) | The APR snapshot contains no address/website/contacts/coordinates; use OpenStreetMap, manual review, or edit the company to add its website and run **Scan website** on the company page. |
| Website scan returns `422 no_website` | Add a website URL to the company (or enter an explicit URL in the scan card). `422 unsafe_website_url` / `website_not_crawlable` mean the URL is not a public crawlable company website. |
| Website scan returns `409 conflict` | Another scan for the company is still queued/running; wait for it to finish (the card polls automatically). |
| Website scan shows `503 queue_unavailable` or stays queued | Make sure `redis` and `worker` are healthy and restarted with the current code (`scripts\dev.cmd ps`, `scripts\dev.cmd logs worker`); the job is marked failed when dispatch fails. |
| Website scan fails with HTTP/content-type/robots/timeout errors | The site may block crawlers, be temporarily down, return non-HTML or exceed size/redirect limits. Check the job warnings/error and retry later; the crawler does not bypass robots.txt or protections. |
| Map is blank, tiles do not load or shows "Interactive map unavailable" | The browser needs access to `https://tiles.openfreemap.org` (style, tiles, sprites, fonts) and WebGL. Check the browser network/console, `VITE_MAP_STYLE_URL` in `.env`, and rebuild/recreate the frontend (`docker compose build frontend`, `docker compose up -d --no-deps frontend`) after changing it. |
| Geocode returns `422 validation_error` with `address_required` or `geocoding_no_result` | Add a stored address or enter one in the request; if Nominatim returns no match, check spelling/city (results are limited to the configured country) and try a more complete address. |
| Geocode returns `409 conflict` with `location_manual_override` | The location is manually protected (`location_source=manual` or location keys in `manual_fields`). Use **Overwrite manual location** in the profile card or send `overwrite_manual: true` if overwriting is intended. |
| Geocode returns `502 geocoder_invalid_response` or `503 geocoder_unavailable` | The provider returned non-JSON/invalid/redirected data (502) or timed out / HTTP 429 / 5xx (503). Check backend logs and Nominatim availability and retry later; HTML error pages are never parsed as JSON. |
| Geocode returns `500 configuration_error` | Check `GEOCODER_PROVIDER=nominatim` and that `NOMINATIM_BASE_URL` is a public HTTPS base URL on a standard port (no credentials, localhost or private addresses), then restart `backend` and `worker`. |
| Districts are missing or a company has no district | Run `scripts\dev.cmd seed` (or restart the backend) to upsert the 31 shipped OSM districts; district assignment requires the company city to match a seeded district city (`Novi Sad`) and coordinates inside a polygon. Re-seeding is idempotent. |
| Import returns `422 validation_error` for a file or mapping | Check the file extension (`.csv`, `.json`, `.xlsx`), encoding (UTF-8 or Windows-1250), header uniqueness and non-empty headers, row width (no row may have more values than the header), JSON shape, and the configured `IMPORT_MAX_*` limits. For mapping errors, map one existing column per field and make sure a column is not mapped twice. |
| Import preview reports `Required fields are not mapped` and commit is disabled | Map a file column to the required `name` field in the mapping editor (or send `mapping` with `POST /api/imports/preview` / `PATCH /api/imports/{id}` with the `name` column mapped) and apply the mapping. |
| Import commit marks rows as `skip` or `failed` | `skip` means the row matched a `verified`/`invalid` company (protected from automatic updates) or a duplicate earlier row in the same file; `failed` means an unexpected persistence error occurred for that row (the other rows still commit). Download the CSV or open the JSON error report for per-row reasons and original values. |
| `PATCH` on an import returns `409 conflict` | The batch is already committed; upload the file again to create a new preview. |
| Import committed but no company fields changed | Check the row warnings: fields in the company's `manual_fields` are preserved, existing stronger locations are kept, and unchanged or empty imported values do not overwrite stored data. |
| `GET /api/health` returns `503` with `status: "degraded"` | Inspect `database`/`redis` values for `error: <ExceptionType>`: restart unhealthy `db`/`redis` containers (`docker compose ps`, `docker compose logs db redis`) and check `DATABASE_URL`/`REDIS_URL`. The backend container also becomes unhealthy while degraded, even if the API process itself is still responding. |
| API returns `413 payload_too_large` | The request's declared `Content-Length` exceeds `max(MAX_REQUEST_BYTES, IMPORT_MAX_BYTES)` (default 10 MB, nginx proxy cap 25 MB). Reduce the upload/body or raise both `IMPORT_MAX_BYTES` and `MAX_REQUEST_BYTES` in `.env` and restart `backend`/`worker`. |
| API returns `405 method_not_allowed` or an unexpected JSON error shape | Check the HTTP method and `Allow` header. All HTTP errors, including router 404/405 and unhandled 500s, now use `{"error": {"code", "message", "details"?}}`; use the response `X-Request-ID` to find the matching JSON log line (unhandled failures log `event=unhandled_exception`; stack traces stay server-side). |
| Dashboard shows an error while the rest of the app works | Summary failure replaces the dashboard with a retryable error; history failure affects only the Discovery history card. Check `GET /api/dashboard/summary` and `GET /api/dashboard/discovery-history` directly, inspect backend logs by request ID, then click **Try again** or **Refresh**. |
| A page shows "Something went wrong while rendering this page" | A render error was caught by the route ErrorBoundary; your data on the server was not modified. Check the browser console for the component stack, click **Try again**, reload, and report the path/error if it repeats. |
| Want a clean database | Run `scripts\dev.cmd reset` (asks for confirmation; deletes `.local-data\postgres` and `.local-data\redis`), then `scripts\dev.cmd up`. |
| Windows shell quirks | Use `cmd.exe` for `scripts\dev.cmd`; in PowerShell 5.1, native tools writing to stderr can surface as red `NativeCommandError` text even when the exit code is 0. |

---

## Documentation and roadmap

- [docs/phase-2.md](docs/phase-2.md) — Phase 2 UI, API, data rules, export format, tests and limitations.
- [docs/phase-3.md](docs/phase-3.md) — Phase 3 Discovery Center, discovery API, run lifecycle, adapters, ingestion pipeline, tests and limitations.
- [docs/phase-4.md](docs/phase-4.md) — Phase 4 website crawler security, extraction/identity rules, enrichment job API, discovery integration, configuration, tests and limitations.
- [docs/phase-5.md](docs/phase-5.md) — Phase 5 geocoding policy/accuracy, district/PostGIS rules, map API/UI, migration, configuration, tests and limitations.
- [docs/phase-6.md](docs/phase-6.md) — Phase 6 import formats, mapping/validation, duplicate/merge safety, repeat discovery refresh, API, migration, configuration, tests and limitations.
- [docs/phase-7.md](docs/phase-7.md) — Phase 7 dashboard analytics/API, aggregation rules, error/request-ID/logging/health behavior, performance indexes, UI resilience, deployment checklist, tests and limitations.
- [docs/discovery-adapters.md](docs/discovery-adapters.md) — discovery source adapter contract, polite HTTP client behavior and guide for adding a new adapter.
- All phases (1–7) are implemented. See `project-specification.txt` for the full history and requirements; possible future work includes authentication/roles, scheduler, caching/report exports, and additional permitted data sources.

## License

MIT — see [LICENSE](LICENSE).
