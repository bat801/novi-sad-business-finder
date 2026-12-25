# Phase 7 — Polish and Reliability

Status: **implemented and tested** (backend + frontend).

Scope: database-backed dashboard analytics with charts, dedicated dashboard API endpoints, standardized API error handling, request correlation IDs, structured request logging, real dependency health checks, request-size limits, database indexes for hot queries, frontend route lazy-loading and render-error isolation, expanded automated tests, and deployment-readiness settings.

Not part of Phase 7: authentication/authorization, rate limiting or WAF, Prometheus metrics/tracing, analytics caching or scheduled reports, a custom dashboard date-range picker, additional suggested `/api/data-quality/*` endpoints, and external integrations.

Every dashboard number is computed from actual rows in the workspace database. No demo counts are hardcoded, and an empty workspace shows empty states and zeroes.

---

## 1. User-facing features

### Dashboard (`/`)

`frontend/src/pages/DashboardPage.tsx` was rebuilt around two dedicated endpoints instead of issuing a dozen separate list/count requests:

- **KPI cards (12):** Total companies, IT companies, Transport & logistics, With email, With phone, With website, Verified companies, Needs review, Mapped location, High quality (75+), Medium quality (50–74), and Pending duplicates. Each card links to the relevant directory, map or duplicates view with matching filters.
- **Companies by category chart:** Recharts bar chart for IT, Transportation & Logistics, Other and Uncertain (all four categories are always returned, including zero counts).
- **Companies by district chart:** horizontal bar chart of Novi Sad districts that currently have active companies, plus an **Unassigned** row when active companies lack a district.
- **Contact information completeness:** horizontal percentage bar chart plus an exact `count/total · percentage%` list for Email, Phone, Website, Street address, Coordinates, Any contact channel, and Email and phone.
- **Discovery history:** 30-day totals (runs, completed, with errors, failed, active, discovered, new companies, duplicates), a UTC daily timeline chart with discovered/new/duplicates/failed-item series, and a recent-runs table (run name, status, selected sources, result counters, failed count, created timestamp, error summary). A link opens the Discovery Center.
- **Recently updated companies:** the five most recently changed active companies with links, category badge, quality score, verification badge and update date.
- **Source catalog summary:** configured source count, import batch count, active discovery runs and links to the Discovery Center and Sources page.
- **Quality-score explanation:** high/medium/low tier counts and a reminder that a quality score measures completeness, not verification.
- **Empty workspace guidance:** explains how to start discovery, import CSV/JSON/XLSX or add a company manually, and shows empty-chart states.
- **Refresh:** invalidates the `["dashboard"]` query cache so both summary and history reload.
- **Independent error handling:** a failed summary request shows a full-page retryable error state; a failed history request shows a retryable error only inside the Discovery history card while the rest of the dashboard stays usable.
- **Timestamp:** displays `generated_at` returned by the API.

### Route loading and render-error isolation

- `frontend/src/App.tsx` lazy-loads every page with `React.lazy`, splitting route code into separate chunks.
- `frontend/src/components/Layout.tsx` wraps the routed outlet in `<Suspense>` with a loading fallback and a path-keyed `<ErrorBoundary>` inside the persistent navigation shell.
- `frontend/src/components/ErrorBoundary.tsx` catches unexpected render errors, logs them to the browser console, shows a safe message (the server data was not modified), and offers **Try again** (reset the boundary) and **Reload page**. Navigating to another pathname resets the boundary.

---

## 2. Dashboard API reference

Base path: `/api`. Both endpoints return JSON with `200 OK`; invalid query parameters return the standardized `422 validation_error` payload.

| Method | Path | Query parameters | Success |
| --- | --- | --- | --- |
| `GET` | `/api/dashboard/summary` | none | `DashboardSummary` |
| `GET` | `/api/dashboard/discovery-history` | `days` (integer, `1..365`, default `30`), `limit` (integer, `1..50`, default `10`) | `DiscoveryHistory` |

### Summary aggregation rules

Unless stated otherwise, counters consider **active companies** only: `Company.merged_into_id IS NULL` (the same population as the company directory). A contact is considered available when its `verification_status` is not `invalid`; it does not need to be human-verified.

| Field | Rule |
| --- | --- |
| `total_companies` | Count of active companies |
| `it_companies`, `logistics_companies` | Active companies with `category` = `it` or `logistics` |
| `companies_with_email`, `companies_with_phone` | Active companies having an active (non-invalid) `email`/`phone` contact |
| `companies_with_website` | Active companies with a non-empty stored `website` or an active `website` contact |
| `verified_companies` | Active companies with `verification_status = "verified"` |
| `needs_review_companies` | Active companies with `needs_review = true` |
| `mapped_companies` | Active companies with both `latitude` and `longitude` set |
| `high_quality_companies` | Active companies with `data_quality_score >= 75` |
| `medium_quality_companies` | Active companies with `50 <= data_quality_score < 75` |
| `low_quality_companies` | Active companies with `data_quality_score < 50` |
| `unassigned_companies` | Active companies with `district_id` null |
| `pending_duplicates` | `DuplicateCandidate` rows with `status = "pending"` |
| `active_discovery_runs` | Discovery runs in `pending` or `running` status |
| `import_batches_count` | Total stored import batches (previewed and committed) |
| `sources_count` | Total configured sources |

Breakdowns:

- `companies_by_category`: always four entries in enum order `it`, `logistics`, `other`, `uncertain`; each has `{category, label, count}` using the canonical category labels.
- `companies_by_district`: only districts with at least one active company, ordered by count descending then district name ascending; each has `{district_id, name, count}`. Districts with zero companies and unassigned companies are not listed here (`unassigned_companies` is separate).
- `contact_completeness`: seven fixed entries (`email`, `phone`, `website`, `address`, `location`, `any_contact`, `email_and_phone`), each with `{key, label, count, total, percentage}` where `total = total_companies`, `percentage = round(count / total * 100, 1)` and `0.0` when `total = 0`. `address` requires a non-empty stored address; `location` matches `mapped_companies`; `any_contact` is email OR phone OR website; `email_and_phone` requires both active email and active phone contacts.
- `recent_companies`: up to five active companies ordered by `updated_at` descending then `id` descending, serialized as `CompanySummary` (same shape as directory items).
- `generated_at`: UTC timestamp of the response.

`DashboardSummary` shape:

```json
{
  "generated_at": "2026-12-25T12:00:00Z",
  "total_companies": 0,
  "it_companies": 0,
  "logistics_companies": 0,
  "companies_with_email": 0,
  "companies_with_phone": 0,
  "companies_with_website": 0,
  "verified_companies": 0,
  "needs_review_companies": 0,
  "mapped_companies": 0,
  "high_quality_companies": 0,
  "medium_quality_companies": 0,
  "low_quality_companies": 0,
  "unassigned_companies": 0,
  "pending_duplicates": 0,
  "active_discovery_runs": 0,
  "import_batches_count": 0,
  "sources_count": 0,
  "companies_by_category": [
    { "category": "it", "label": "IT", "count": 0 },
    { "category": "logistics", "label": "Transportation & Logistics", "count": 0 },
    { "category": "other", "label": "Other", "count": 0 },
    { "category": "uncertain", "label": "Uncertain", "count": 0 }
  ],
  "companies_by_district": [],
  "contact_completeness": [
    { "key": "email", "label": "Email", "count": 0, "total": 0, "percentage": 0.0 }
  ],
  "recent_companies": []
}
```

### Discovery history rules

- The window starts at `now - timedelta(days=days)` (UTC) and includes runs with `created_at` at or after that cutoff, up to now.
- `timeline`: one entry per UTC calendar day that has at least one run in the window, ordered ascending. Days with no runs are omitted (no zero-filled series). Each `DiscoveryTimelinePoint` contains `date` (`YYYY-MM-DD`), status counts (`runs`, `completed`, `completed_with_errors`, `failed`, `cancelled`, `active`) and summed run counters (`discovered`, `new_companies`, `updated_companies`, `duplicates`, `ignored`, `failed_items`). `active` is `pending` + `running`.
- `totals`: sums of every timeline field across the window (so it also has `runs` and `active`). Because totals are built from timeline rows, totals always equal the sum of the timeline.
- `recent_runs`: up to `limit` runs inside the same window, newest first (`created_at` descending, then `id` descending), each with `id`, `run_name`, `status`, `selected_sources`, `selected_categories`, discovery/update/duplicate/ignored/failed counts, `error_summary`, `started_at`, `completed_at` and `created_at`.
- `window_days` echoes `days`; `generated_at` is the response UTC timestamp.

`DiscoveryHistory` shape:

```json
{
  "generated_at": "2026-12-25T12:00:00Z",
  "window_days": 30,
  "totals": {
    "runs": 0,
    "completed": 0,
    "completed_with_errors": 0,
    "failed": 0,
    "cancelled": 0,
    "active": 0,
    "discovered": 0,
    "new_companies": 0,
    "updated_companies": 0,
    "duplicates": 0,
    "ignored": 0,
    "failed_items": 0
  },
  "timeline": [],
  "recent_runs": []
}
```

Suggested optional `/api/data-quality/*` endpoints from the specification were not added; dashboard summary and contact completeness cover the planned quality overview, and directory filters provide drill-down.

---

## 3. Reliability, errors and observability

### Request IDs

`backend/app/main.py` adds middleware that reads an incoming `X-Request-ID` header or generates a UUID4, stores it on `request.state`, and returns it as `X-Request-ID` on every response, including errors. CORS exposes `X-Request-ID` so browser clients can read it. The ID is also attached to request/error log records; it is not inserted into error response bodies. Incoming values are accepted as-is and should only be trusted behind a controlled proxy.

### Standardized errors

All HTTP errors use `{"error": {"code": "...", "message": "...", "details": ...}}` (`details` omitted when absent):

- `AppError` subclasses keep their domain codes (`validation_error`, `not_found`, `conflict`, `bad_request`, `geocoding_no_result`, `source_unavailable`, `queue_unavailable`, etc.). Server-side `AppError` responses (`>= 500`) are logged as `app_error`.
- FastAPI `RequestValidationError` returns `422 validation_error` with sanitized `details`: `[{"loc": ["query", "days"], "msg": "...", "type": "..."}]`.
- `StarletteHTTPException` (including router 404 and 405 responses) maps to default codes: `400 bad_request`, `401 unauthorized`, `403 forbidden`, `404 not_found`, `405 method_not_allowed`, `409 conflict`, `413 payload_too_large`, `415 unsupported_media_type`, `422 validation_error`, `429 rate_limited`, `503 service_unavailable`. Response headers such as `Allow` on 405 are preserved.
- Any unhandled exception is logged once as `event=unhandled_exception` with traceback, request ID, method, path and exception type, and returns `500 internal_error` with the safe message `An unexpected internal error occurred`; internal exception details are never sent to clients.

### Request body size limit

`MAX_REQUEST_BYTES` (settings field `max_request_bytes`, default `10_000_000`) limits accepted request bodies. The effective limit is `max(max_request_bytes, import_max_bytes)` so uploads allowed by `IMPORT_MAX_BYTES` are never rejected by a lower global limit. When a declared `Content-Length` exceeds the limit, the API returns `413 payload_too_large` with `details = {"max_bytes": ..., "size": ...}` before invoking the route. nginx also caps proxied request bodies at 25 MB (`client_max_body_size 25m`). The application check relies on `Content-Length`; chunked bodies without that header are bounded only by the proxy/import parser limits.

### Health endpoint

`GET /api/health`:

- Probes PostgreSQL with `SELECT 1` and Redis with `PING` (2-second socket connect/read timeouts).
- Returns `200` with `status: "ok"` only when both probes succeed; otherwise returns `503` with `status: "degraded"` and `database` / `redis` values `ok` or `error: <ExceptionType>` (no raw error text or credentials).
- Logs probe failures as warnings (`health_db_failure`, `health_redis_failure`).
- Does not probe the Celery worker or external sources.
- Health requests are excluded from the normal `http_request` access log to avoid noise; Docker health checks therefore mark the backend container unhealthy when the API is degraded.

### Structured logging

`backend/app/core/logging.py` writes one JSON object per log line to stdout. In addition to timestamp, level, logger, message and optional exception traceback, `JsonFormatter` exports `event`, `request_id`, `method`, `path`, `run_id`, `company_id`, `source`, `url`, `status_code`, `task_id`, `job_id`, `batch_id`, `duration_ms`, `error_code` and `error_type` when present.

Request middleware logs `event=http_request` with method, path, status code, duration in milliseconds and request ID at INFO (`< 400`), WARNING (`400–499`) or ERROR (`>= 500`). Startup/shutdown log `startup`/`shutdown`; shutdown engine-disposal failures log `shutdown_warning`.

### Graceful lifecycle and process handling

- The FastAPI lifespan disposes the SQLAlchemy engine on shutdown (failures are logged safely).
- `docker-compose.yml` enables `init: true` for `backend`, `worker` and `frontend` so PID 1 forwards signals and reaps children, with `stop_grace_period: 30s` for backend/worker and `10s` for frontend.

---

## 4. Performance improvements

- **Single-query summary counters:** all scalar headline counters are computed in one conditional aggregation `SELECT` over active companies, using correlated `EXISTS` predicates for active contacts. Category, district, completeness and recent-company queries are small grouped/limited queries.
- **Indexed hot paths:** migration `7c1e4a9b2d30` (previous head `9f3b7d2e6a10`) adds:
  - `ix_companies_updated_at` on `companies(updated_at)` — recent companies, directory ordering;
  - `ix_companies_quality_score` on `companies(data_quality_score)` — quality filtering/ordering;
  - `ix_companies_last_discovered_at` on `companies(last_discovered_at)` — discovery-date filtering;
  - `ix_contacts_company_type_status` on `contacts(company_id, contact_type, verification_status)` — contact presence checks;
  - `ix_discovery_runs_created_at` on `discovery_runs(created_at)` — discovery-history window and ordering;
  - `ix_import_batches_created_at` on `import_batches(created_at)` — import history ordering.
- Matching SQLAlchemy model `Index` declarations were added so test metadata matches migrations. Upgrade/downgrade round-trip was verified against PostgreSQL (`alembic current` -> `7c1e4a9b2d30 (head)`).
- **Frontend:** route-level code splitting via `React.lazy`; dashboard now makes two requests (`summary`, `discovery-history`) instead of separate category/district/source/duplicate/import/company count calls; Recharts renders only one chart per dataset; loading and error states prevent unnecessary full-page failures.
- Dashboard responses are computed live on each request (no cache layer); indexes keep the aggregate queries predictable for a local single-user workspace.

---

## 5. Deployment readiness

- **nginx security headers:** `frontend/nginx.conf` adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN` and `Referrer-Policy: strict-origin-when-cross-origin` with `always` at server level and explicitly repeats them in the `/assets/` location (nginx does not inherit parent `add_header` directives into a location that defines its own headers).
- **Environment:** copy `.env.example` to `.env`; set `HTTP_USER_AGENT` to a contactable identifier for any publicly reachable deployment; keep `MAX_REQUEST_BYTES` at or above `IMPORT_MAX_BYTES`; restrict `CORS_ORIGINS`; use strong database credentials.
- **Container lifecycle:** health checks remain on every service, `init: true` handles signals, and `stop_grace_period` allows in-flight work to finish on `docker compose down`.
- **Verification checklist:**
  1. `scripts\dev.cmd up` (or `docker compose up -d --build`) and `docker compose ps` — all services healthy.
  2. `GET /api/health` returns `200` with `status: "ok"`, `database: "ok"`, `redis: "ok"`.
  3. `GET /api/dashboard/summary` and `/api/dashboard/discovery-history` return expected empty or live data and an `X-Request-ID` header.
  4. An unknown route returns the JSON `not_found` shape with `X-Request-ID`; an unsupported method returns `405 method_not_allowed` with `Allow`; a body over the limit returns `413 payload_too_large`.
  5. Frontend responses carry the nginx security headers; rebuild the frontend image after frontend/nginx changes (`docker compose build frontend`, `docker compose up -d --no-deps --force-recreate frontend`).
  6. `alembic current` reports `7c1e4a9b2d30 (head)`; run backend and frontend test suites.
- **Before exposing beyond localhost:** there is no authentication/authorization, TLS termination, rate limiting or WAF. Put the app behind a trusted reverse proxy with TLS and access control, do not publish the database/Redis/backend ports, and keep `HTTP_USER_AGENT` and CORS appropriately scoped. Browser-side dashboards require JavaScript and network access for the map tiles/style used by the map page.

---

## 6. Tests

New Phase 7 backend tests (all passing):

- `backend/tests/test_dashboard_api.py` — empty-workspace summary/history, query validation (`days`/`limit`/type), active-record filtering, merged-company exclusion, invalid-contact exclusion, category/district/completeness/recent breakdowns, pending duplicates, active discovery runs, import batches, timeline daily grouping/status counters/totals/window cut-off, recent-run ordering/limit, and wider windows.
- `backend/tests/test_reliability.py` — 405 standardized error with `Allow`, request ID generation/echoing across success/404/422, safe 500 with single `unhandled_exception` log, `413 payload_too_large` with custom limit, health `503 degraded` on DB and Redis probe failures, and `JsonFormatter` structured request fields.
- `backend/tests/test_e2e_workflow.py` — API-level end-to-end main workflow using the synthetic fixture discovery source only (no live network): empty workspace, fixture discovery run, directory listing, search/filter/source queries, company details with contacts/source/verification attribution, dashboard summary/history, and filtered/selected CSV export.

New Phase 7 frontend tests:

- `frontend/src/pages/DashboardPage.test.tsx` — verifies only the two dashboard endpoints are called, KPI values/filter links, chart headings, completeness percentages, recent company/run rows, empty-workspace import guidance, summary retry behavior, and isolated history error/retry without refetching the summary.
- `frontend/src/components/ErrorBoundary.test.tsx` — safe fallback, hidden error text, console logging, and retry recovery.

Status at completion:

- Backend: **229 tests passed, 2 third-party deprecation warnings** (`docker compose run --rm -e SKIP_MIGRATIONS=1 backend pytest tests/ -q --tb=short --show-capture=no`).
- Frontend: **84 tests in 14 files passed** (`npx.cmd vitest run --maxWorkers=1 --reporter=dot --silent`), plus `npx.cmd tsc --noEmit` and `npx.cmd vite build`.
- Docker smoke: frontend image rebuilt/recreated; through nginx, `/api/health` returns `200` with `X-Request-ID` and security headers, `POST /api/health` returns `405` standardized JSON with `Allow`, and the dashboard endpoints return live empty-database analytics.
- Tests never contact live external websites/sources; dashboard tests use the local test database and synthetic records, and reliability tests patch probes/failures.

---

## 7. Limitations and follow-ups

- Single local user, no authentication/roles/audit of dashboard access; do not expose publicly without access control and TLS.
- No dashboard result caching, scheduled reports, saved views, date-range picker, CSV/PDF/PNG export of charts, or per-chart interactions beyond tooltips. Discovery history supports 1–365 days by API; the UI is fixed to 30 days and 8 recent runs.
- Timeline omits days without runs; "last N days" is a rolling `days * 24h` window, not calendar-day bucketing from midnight.
- Dashboard shows at most five recent companies and does not paginate; drill-down uses the directory/map/duplicates/discovery pages.
- Contact availability means non-invalid, not verified; quality tiers are completeness scores, not trust guarantees.
- `pending_duplicates` and import/source counts are workspace-wide, not restricted to active companies.
- Health checks DB and Redis only; the Celery worker and public sources are not probed. Health returns exception type names only, and probes run sequentially with short timeouts on each request.
- Request body size enforcement at the API relies on `Content-Length`; nginx `client_max_body_size` covers chunked traffic in the default deployment.
- Request IDs supplied by clients are not validated or authenticated; logs are JSON to stdout without built-in rotation/shipping, metrics or distributed tracing.
- No rate limiting in the application; place a reverse proxy/ingress in front for public deployments.
- Suggested optional `/api/data-quality/*` endpoints were not implemented; quality/completeness is exposed through dashboard analytics and directory filters.
- Browser console error details from `ErrorBoundary` remain client-side; no server error-reporting integration.
- Automated end-to-end coverage is API-level only (synthetic fixture source); there is no browser automation suite (Playwright), and frontend behavior is covered by Vitest/Testing Library tests plus the Docker smoke check.
- Existing Phase 1–6 limitations remain (heuristic classification/deduplication, public best-effort sources, server-rendered crawling only, on-demand geocoding, static frontend image).
