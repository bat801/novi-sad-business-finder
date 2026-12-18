# Novi Sad Business Finder

A local, self-hosted B2B lead workspace for discovering IT and Transportation & Logistics companies in **Novi Sad, Serbia**, collecting publicly available business contacts, and managing them as a clean, exportable lead list.

The project is built with a free, keyless stack (FastAPI + PostgreSQL/PostGIS + Redis/Celery + React/Vite + MapLibre) and runs entirely in Docker Compose.

> **Project status:** Phase 1 (Foundation) and Phase 2 (Core Company Management) are implemented and tested. Automated discovery (Phase 3), website contact extraction (Phase 4), map UI (Phase 5), import (Phase 6), and analytics/polish (Phase 7) are **planned and not implemented yet**. Nothing in this repository fabricates companies or contacts: the workspace starts empty and only shows records you create (or that future discovery phases actually collect).

---

## Current status

| Phase | Scope | Status |
| --- | --- | --- |
| 1 — Foundation | Docker Compose stack, PostgreSQL + PostGIS, Redis, Celery worker, migrations, models, FastAPI/React skeleton, health checks | Done |
| 2 — Core Company Management | Company CRUD, contact CRUD, source catalog, company directory, company details, search/filtering/sorting/pagination, CSV and XLSX export, dedup/merge workflow | Done |
| 3 — Discovery Engine | OpenStreetMap (Overpass) adapter, source adapter interface, discovery runs, background tasks, normalization, classification, deduplication, attribution | Planned |
| 4 — Website Contact Extraction | Official website identification, robots-aware crawling, email/phone/social extraction, SSRF protection | Planned |
| 5 — Geographic Features | Geocoding (Nominatim), PostGIS queries, district boundaries, interactive MapLibre map with clustering | Planned |
| 6 — Advanced Data Management | Multi-source merging, CSV/JSON import, repeat discovery and record updates | Planned |
| 7 — Polish and Reliability | Dashboard analytics, UI polish, performance, expanded tests and deployment readiness | Planned |

### What works today

- **Company directory** (`/companies`) with URL-persisted filters, search, sorting and pagination: text search, category, district, source, has email/phone/website/location, verification status, needs review, quality score range, discovery date range.
- **Company management:** create (with automatic rule-based IT/logistics classification, contact normalization and duplicate check), edit, delete, manual verification status with audit history.
- **Contacts:** add, edit, set primary, change verification status, delete; automatic normalization (lowercase email, E.164 Serbian phone numbers, normalized website URLs) and one primary contact per type.
- **Duplicate review** (`/duplicates`): likely duplicates are detected on creation; the directory warns when a pair needs review; you can merge either record into the other or dismiss the pair.
- **Sources catalog** (`/sources`): 7 built-in sources with type, reliability level, description and current attribution counts.
- **Export:** filtered or selected companies to CSV (UTF-8 BOM) and XLSX, 35 columns, capped at 50,000 rows.
- **Dashboard** (`/`): counts by category, contact coverage, quality tiers, needs-review and pending duplicates, recently updated companies.
- **Health checks:** every container has a health check; the sidebar shows whether the API is reachable.

### Not implemented yet

- No automated company discovery or background discovery runs (only a Celery `ping` task exists).
- No website crawling or contact extraction.
- No map view in the UI and no geocoding yet (coordinates can be entered manually; `GET /api/companies/map` is available as a data endpoint).
- No CSV/JSON import.
- No authentication: the app is designed for a single local user and treats API requests as a local admin. The data model and API are structured so auth/roles can be added later.
- No district boundaries are seeded by default (the district GeoJSON file is not shipped yet), so district assignment/filtering is inactive until `backend/app/seed_data/novi_sad_districts.geojson` is added.

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | React 18, TypeScript, Vite 6, Tailwind CSS, TanStack Query 5, React Router 6, Lucide icons (MapLibre GL and Recharts are installed for Phase 5/7) |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, pandas + openpyxl for exports, phonenumbers, httpx |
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
                 worker (Celery, concurrency 2)            currently only the `ping` task
```

Repository layout:

```
backend/
  app/
    api/          FastAPI routers (v1: companies, contacts, sources, export, duplicates, health)
    core/         settings, error types, logging, SSRF URL guards (crawler placeholder)
    crawler/      reserved for Phase 4
    db/           SQLAlchemy session, idempotent seeding (7 sources, optional districts)
    discovery/    reserved for Phase 3
    models/       SQLAlchemy models and enum-like values
    schemas/      Pydantic request/response schemas
    seed_data/    optional district GeoJSON (not shipped yet)
    services/     company/contact/duplicate/export/quality/classification/normalization/geo logic
    workers/      Celery app and tasks
  alembic/        database migrations
  tests/          pytest suite (uses a separate test database)
  fixtures/       reserved for fixtures (empty in Phase 2)
frontend/
  src/
    components/   layout, UI primitives, modals, badges
    hooks/        debounced value
    lib/          API client, React Query keys/invalidation, filter URL serialization, formatting
    pages/        Dashboard, Companies, CompanyDetail, Duplicates, Sources, NotFound
docs/
  phase-2.md      Phase 2 feature, API, data-rule and test reference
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
| `CITY_CENTER_LAT/LON`, `CITY_BBOX_*` | Novi Sad center and bounding box | Scope for planned discovery adapters |
| `HTTP_USER_AGENT` | `novi-sad-business-finder/0.1 (local B2B research tool)` | Descriptive User-Agent for external requests; replace with a contact for public deployments |
| `OVERPASS_*`, `NOMINATIM_BASE_URL`, `GEOCODER_*` | Public endpoints, polite limits | Planned Phase 3/5 adapters (defined, not called in Phase 2) |
| `CRAWLER_*`, `DISCOVERY_*`, `ENABLE_FIXTURE_SOURCE`, `FIXTURE_SOURCE_FILE` | Conservative defaults | Planned Phase 3/4 pipeline (defined, not active in Phase 2) |
| `BACKEND_PORT`, `FRONTEND_PORT` | `8000`, `3000` | Host port mapping |
| `VITE_API_BASE_URL`, `VITE_MAP_STYLE_URL` | `/api`, OpenFreeMap Liberty style | Frontend build-time variables; map style is used from Phase 5 |

Notes:

- **Never commit real secrets.** `.env` is local-only.
- `MAX_PAGE_SIZE` (default `200`) and `EXPORT_MAX_ROWS` (default `50000`) exist as backend settings in `backend/app/core/config.py` but are not wired through `docker-compose.yml` or `.env.example`.
- The backend and worker environment blocks in `docker-compose.yml` already pass the Phase 3–5 discovery/crawler variables so adapters can use them without restructuring Compose.

---

## Database setup, migrations and seed data

Data is stored in `.local-data/postgres` and `.local-data/redis` inside the repository, so it survives container restarts and `docker compose down`. The backend container entrypoint (`backend/docker-entrypoint.sh`) automatically runs on start:

1. `alembic upgrade head` — apply database migrations.
2. `python -m app.db.seed` — idempotently seed reference data.

Seeding creates/updates the 7 built-in sources: OpenStreetMap, Official company website, APR - Serbian Business Registers Agency, Public business directory, Manual entry, CSV/JSON import, and Test fixture (tests/E2E only).

District polygons are seeded only if `backend/app/seed_data/novi_sad_districts.geojson` exists. That file is not shipped in Phase 2, so the districts table starts empty; add the GeoJSON and re-run `scripts\dev.cmd seed` to enable district assignment and filtering.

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

Status at the end of Phase 2:

- Backend: **79 tests passed** (the only warning is a third-party Starlette/httpx deprecation notice).
- Frontend: **33 tests in 6 files passed** (filter serialization/export URL, formatting, badges, pagination, create-company modal, companies page).

Backend coverage spans companies CRUD and validation, filters/search/sort/pagination, contacts, duplicate detection and merge/dismiss, sources/districts, CSV/XLSX export, classification, normalization, quality scoring, geo helpers, security URL guards, and health.

---

## API overview

- Base URL through the frontend proxy: `http://localhost:3000/api` (direct backend: `http://localhost:8000/api`).
- Interactive docs: http://localhost:8000/docs.
- Errors always use the shape `{"error": {"code": "...", "message": "...", "details": ...}}` with codes such as `validation_error` (422), `not_found` (404), `conflict` (409), `bad_request` (400), `source_unavailable` (503), `internal_error` (500).

Main endpoint groups:

| Group | Endpoints |
| --- | --- |
| Health | `GET /api/health` |
| Companies | `GET/POST /api/companies`, `GET /api/companies/map`, `GET/PATCH/DELETE /api/companies/{id}`, `POST /api/companies/{id}/verify`, `POST /api/companies/{id}/merge` |
| Contacts | `GET/POST /api/companies/{id}/contacts`, `PATCH/DELETE /api/contacts/{id}` |
| Duplicates | `GET /api/duplicates`, `GET /api/duplicates/{id}`, `POST /api/duplicates/{id}/merge`, `POST /api/duplicates/{id}/dismiss` |
| Sources & districts | `GET /api/sources`, `GET /api/districts` |
| Export | `GET /api/export/companies.csv`, `GET /api/export/companies.xlsx` (same filters as the directory, or `ids=...` for a selection) |

See [docs/phase-2.md](docs/phase-2.md) for the full Phase 2 API reference, query parameters, business rules and export format.

---

## Available data sources

The Sources page and `GET /api/sources` list the seven built-in sources. Their current role:

| Source | Type | Reliability | Current role (Phase 2) | Planned role |
| --- | --- | --- | --- | --- |
| Manual entry | `manual` | high | Default attribution for companies and contacts created through the UI or API | Same |
| Official company website | `website` | high | Catalog only; counts are 0 | Phase 4 website crawling and contact extraction |
| OpenStreetMap | `osm` | high | Catalog only | Phase 3 Overpass discovery adapter |
| APR - Serbian Business Registers Agency | `apr` | high | Catalog only; no automated access is assumed | Phase 6 import of lawfully obtained public exports |
| Public business directory | `directory` | medium | Catalog only | Only adapters with permitted public access |
| CSV/JSON import | `import` | medium | Catalog only | Phase 6 CSV/JSON import |
| Test fixture (tests/E2E only) | `fixture` | low | Used only by tests; disabled in normal operation | Same |

Only public, permitted sources should be integrated. Every company keeps a provenance link (`CompanySource`) naming the source, optional source URL, record id and raw metadata. The verification badge and history are the indicators of trust, not the source reliability badge alone.

---

## Export and import

**Export (implemented):**

- `GET /api/export/companies.csv` — UTF-8 with BOM (`EF BB BF`), comma-separated, quoted where needed, UTC ISO timestamps.
- `GET /api/export/companies.xlsx` — single `Companies` sheet via openpyxl, frozen header row, adjusted column widths.
- Both accept the directory filters plus optional `ids=1,2,3`. `ids` is combined with the active filters (intersection), so the UI can export either the current filtered result or only the checked rows from it; results keep the chosen sort order. Empty results are still exported as a header-only file.
- 35 columns from `company_id` through `updated_at`, including category/classification details, website, registration/tax numbers, address, district, coordinates, primary and all active contacts, sources, verification status, quality score, review flags and timestamps.
- Max 50,000 rows per export. Response headers: `Content-Disposition`, `X-Export-Rows`, `X-Export-Total`, `X-Export-Limited`.
- In the UI, use **Export CSV / Export XLSX** for the current filtered result, or select rows with the checkboxes to export only the selection.

**Import:** not implemented yet (Phase 6). No import endpoint or UI exists.

---

## Data quality, classification and duplicates

- **Normalization:** names are diacritic-folded and stripped of common Serbian legal forms for comparison; emails are lowercased and validated; Serbian phone numbers are normalized to E.164 (e.g. `+381211234567`); websites require http(s) and are reduced to a domain; registration/tax numbers are cleaned.
- **Contacts:** unique per `(company, type, normalized value)`; exactly one primary contact per type among active (non-invalid) contacts; contacts added manually default to `unverified`.
- **Classification:** rule-based keyword/tag scoring into `it`, `logistics`, `other` or `uncertain`, with a confidence score and recorded signals. Setting a category manually pins it via `manual_fields`.
- **Quality score (0–100):** transparent weighted breakdown stored on each company — name (10), category (15), website (10), email status (15), phone status (10), address (10), location accuracy (15), source coverage (10), recency (5). It measures completeness and signal quality; **it is not proof that a company or its contacts were verified.**
- **Manual edits:** fields edited manually are recorded in `manual_fields` so future automated enrichment will not overwrite them; every change is written to the verification history.
- **Verification:** setting `verified` or `invalid` clears `needs_review`; setting `needs_review` flags the record with a reason. Every verification action is timestamped and stored in history.
- **Duplicate detection:** registration numbers and non-generic website domains trigger an automatic match on create (HTTP 409 unless `allow_duplicate=true` is sent). Exact/very similar names or shared contacts/locations require supporting signals for an automatic match; otherwise a pending `DuplicateCandidate` is created and the company is flagged `needs_review`. Merging consolidates contacts, sources, and missing non-manual fields into the kept company and archives the other (hidden from the directory, read-only, still readable by id). Dismissing keeps both active. The match score is a heuristic, not proof.

Detailed rules are in [docs/phase-2.md](docs/phase-2.md).

---

## Discovery engine configuration (planned)

Phase 3 will add the OpenStreetMap/Overpass adapter, the source adapter interface, discovery run management and Celery background execution. The relevant environment variables and settings (`OVERPASS_*`, `NOMINATIM_*`, `GEOCODER_*`, `CRAWLER_*`, `DISCOVERY_*`, `ENABLE_FIXTURE_SOURCE`) are already defined in `.env.example`, `docker-compose.yml` and `backend/app/core/config.py`, but **no discovery code calls them yet**. The Celery worker currently registers only `app.workers.tasks.ping`.

---

## Known limitations

- Single local user, no authentication or authorization; do not expose the stack to untrusted networks as-is.
- Discovery, enrichment, geocoding, map UI, import and analytics are not implemented yet (see roadmap).
- No district GeoJSON is shipped, so district seeding/assignment/filtering stays empty until the file is added.
- Search is a case-insensitive substring match across several fields, not full-text ranking.
- Deduplication is heuristic and bounded candidate matching; review merge results for important records.
- The frontend is a static build inside its image; frontend code changes require an image rebuild.
- Page size is capped at 200 in code; exports are capped at 50,000 rows.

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
| Want a clean database | Run `scripts\dev.cmd reset` (asks for confirmation; deletes `.local-data\postgres` and `.local-data\redis`), then `scripts\dev.cmd up`. |
| Windows shell quirks | Use `cmd.exe` for `scripts\dev.cmd`; in PowerShell 5.1, native tools writing to stderr can surface as red `NativeCommandError` text even when the exit code is 0. |

---

## Documentation and roadmap

- [docs/phase-2.md](docs/phase-2.md) — Phase 2 UI, API, data rules, export format, tests and limitations.
- Phase 3 will add documentation on writing a new discovery source adapter when the adapter interface exists.
- Roadmap: Phase 3 discovery engine → Phase 4 website contact extraction → Phase 5 geographic features and map → Phase 6 advanced data management and import → Phase 7 polish and reliability. See `project-specification.txt` for the full requirements.

## License

MIT — see [LICENSE](LICENSE).
