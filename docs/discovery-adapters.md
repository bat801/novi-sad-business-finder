# Discovery Source Adapters

This document describes the Phase 3 discovery source contract and how to add a new adapter safely. It reflects the code in `backend/app/discovery/`.

---

## 1. Overview

Every external discovery source is wrapped in a `SourceAdapter` subclass (`backend/app/discovery/base.py`). Adapters only **fetch and structurally normalize** source data into `DiscoveredRecord` objects. Classification, deduplication, enrichment, persistence, source attribution and run counter bookkeeping are handled centrally by the engine (`engine.py`) and ingestion pipeline (`ingest.py`), so adding a source does not duplicate that logic.

Adapters are registered in `AdapterRegistry` (`registry.py`). The default registry (`build_default_registry`) registers:

| `adapter_id` | `source_name` (seeded `sources.name`) | `source_type` | Availability |
| --- | --- | --- | --- |
| `openstreetmap` | `OpenStreetMap` | `osm` | `OVERPASS_ENDPOINTS` non-empty |
| `apr` | `APR - Serbian Business Registers Agency` | `apr` | `APR_ENABLED=true` and `APR_ENDPOINT` set |
| `public_directory` | `Public business directory` | `directory` | Always unavailable (placeholder, no scraping) |
| `fixture` | `Test fixture (tests/E2E only)` | `fixture` | `ENABLE_FIXTURE_SOURCE=true` and fixture file exists |

Registry rules:

- `adapter_id` must be unique.
- `source_name` must be unique and match a seeded source row in the `sources` table; the engine resolves steps by `source_name` and links provenance to that `Source`.
- A source must be one of the built-in seeded sources (or add a migration/seed entry for a new source before registering an adapter that uses it).

The API catalog `GET /api/discovery/sources` returns each adapter's `metadata()` enriched with live availability (`is_available`, `availability_note`). The Discovery Center renders this catalog and prevents selecting unavailable adapters.

---

## 2. Adapter contract

```python
class SourceAdapter(ABC):
    adapter_id: ClassVar[str]
    source_name: ClassVar[str]
    source_type: ClassVar[str]

    def is_available(self, settings: Settings) -> bool:
        return True

    def availability_note(self, settings: Settings) -> str | None:
        return None

    @abstractmethod
    def metadata(self, settings: Settings) -> AdapterMetadata: ...

    @abstractmethod
    def discover(self, request: DiscoveryRequest) -> AdapterResult: ...
```

### `metadata(settings) -> AdapterMetadata`

Return transparent documentation shown in the UI and API:

- `adapter_id`, `source_name`, `display_name`, `source_type`
- `description` — what the source is and how it is used
- `what_collected` — concrete fields collected
- `origin` — where data comes from (endpoint, snapshot, file)
- `access_requirements` — keys, permissions, none
- `limitations` — honest coverage/freshness/verification limits
- `rate_limits` — pacing, timeouts, retry/attempt and size limits
- `source_url`, `terms_url` — public links when available
- `is_available`, `availability_note` — initial values; the registry overlays live availability from `is_available(settings)` / `availability_note(settings)`

Metadata values should reflect configured settings (for example endpoint count or effective timeouts) rather than hard-coded claims.

### `discover(request) -> AdapterResult`

- `request` is a `DiscoveryRequest`: `target_city`, `categories` (`it` and/or `logistics`), `bbox` as `(south, west, north, east)` or `None`, `options` (run options), `target_country_code`.
- Must not persist anything and must not raise raw HTTP/HTML/parse errors. Raise `AdapterError` or a subclass with a safe, user-facing `message`:
  - `AdapterUnavailableError` (`source_unavailable`) — registered but not runnable in this configuration.
  - `AdapterFetchError` (`source_fetch_failed` or a more specific code such as `source_http_error`, `source_request_failed`, `source_invalid_payload`, `source_query_failed`, `source_not_configured`, `source_read_failed`) — fetch/format failures; may carry `attempts` and an internal `errors` list.
  - `AdapterError` (`adapter_error`) — other adapter-level problems (for example unsupported categories).
- Return `AdapterResult`:
  - `records: list[DiscoveredRecord]`
  - `ignored_count: int` — source rows intentionally skipped (not an error)
  - `warnings: list[str]` — user-visible caveats such as truncated/partial results or skipped rows

Errors and warnings must never include stack traces or raw response bodies/HTML.

### `DiscoveredRecord`

Fields an adapter can supply (all optional except `name`; the ingestion pipeline validates and normalizes them):

| Field | Notes |
| --- | --- |
| `name` | Required business name |
| `description` | Free text used by classification and company profile |
| `website` | URL; normalized to scheme + domain |
| `address`, `city` | City defaults to configured `TARGET_CITY` |
| `registration_number`, `tax_number` | Cleaned by Phase 2 normalization helpers |
| `latitude`, `longitude`, `location_accuracy` | Validated coordinates; accuracy one of `exact`, `building`, `street`, `approximate`, `unknown` |
| `source_record_id` | Stable per-source record key (e.g. `node/123`, registration number) used for idempotency and source links |
| `source_url` | Public URL of the source record when available |
| `tags` | String map used by the rule-based classifier |
| `extra_texts` | List of `TextSignal` extras for the classifier |
| `contacts` | List of `DiscoveredContact(contact_type, value, source_url, is_primary)`; supported types: `email`, `phone`, `website`, `linkedin`, `facebook`, `instagram`, `other` |
| `raw_data` | JSON-serializable metadata stored on the company source link |
| `category_hint`, `category_hint_reason` | Structured classification (`it`/`logistics`) that overrides keyword rules with confidence `0.85`; used by APR KD 2010 codes |

### HTTP fetching: `PoliteJsonClient`

Network-backed adapters should use `PoliteJsonClient` (`fetching.py`) instead of calling `httpx` directly. It provides:

- sequential requests with a descriptive `User-Agent`;
- endpoint rotation across retries (`attempt n` uses endpoint `(n-1) % len(endpoints)`);
- bounded retries (`max_retries + 1` total attempts) with exponential backoff `backoff_seconds * 2^(attempt-2)`;
- minimum interval throttling between requests of the same client;
- timeouts and `follow_redirects=False`;
- response size limits checked from `Content-Length` and actual bytes;
- strict content-type validation: only JSON media types (`application/json`, `application/osm3s+json`, or any `+json`) are parsed; HTML/XML error pages are rejected and **never** parsed as JSON;
- retries on network errors, timeouts, HTTP 408/425/429/500/502/503/504 and other 5xx, invalid JSON and unexpected content types; fatal failures for other 4xx and oversized responses;
- safe summary messages (for example `Source request failed after 3 attempt(s): attempt 1: HTTP 502 Bad Gateway; ...`).

Fixture/test data does not use the network client; it is read from a local JSON file with size/UTF-8/JSON validation.

---

## 3. Adding a new adapter

1. **Choose or add a seeded source.** Reuse one of the seven built-in sources if appropriate (for example a source-specific implementation replacing the `public_directory` placeholder). Otherwise add a source row in `backend/app/db/seed.py` and a matching migration/update before registering an adapter.
2. **Create a module** under `backend/app/discovery/` (e.g. `example_directory.py`) with:
   - `ADAPTER_ID`, `SOURCE_NAME`, `SOURCE_TYPE`;
   - a metadata builder describing collection, origin, access, limitations, rate limits and terms;
   - payload parsing helpers that are independently testable;
   - a `SourceAdapter` subclass implementing `is_available`, `availability_note`, `metadata` and `discover`.
3. **Respect access terms and keyless defaults.** Only integrate public, permitted sources. Never scrape a site that forbids automated access; do not add paid/keyed services.
4. **Gate availability.** If the source needs configuration or explicit opt-in (like the fixture), make `is_available` false by default and return an explanatory `availability_note`.
5. **Register it** in `build_default_registry()` (`registry.py`) in the desired catalog order.
6. **Use normalized records.** Let the engine handle classification, dedup, enrichment, contacts, provenance and counters. Provide a stable `source_record_id` so repeats update instead of duplicating. Use `source_url` pointing at the public record when one exists.
7. **Keep errors isolated and safe.** Catch parsing issues per record, count them in `ignored_count` and add a warning; raise `AdapterFetchError`/`AdapterError` with a short safe message for source-level failures. Never return HTML or tracebacks.
8. **Write tests** in `backend/tests/`:
   - Unit-test payload parsing with synthetic fixture dictionaries.
   - Test network behavior with `respx` mocks only (no real public endpoints). Assert that HTML/XML error responses and invalid JSON are rejected, retries/rotation work, size/timeouts are enforced, and safe messages are returned.
   - Test availability and metadata, registry metadata consistency with `BUILTIN_SOURCES`, and end-to-end ingestion via the discovery API using tests/e2e-only fixture data or mocked responses.
   - If the adapter returns fixture-like data, mark it clearly synthetic and use `.example` domains.
9. **Document** the source in `docs/phase-3.md` (source table, env vars) and update `.env.example`, `docker-compose.yml` and `backend/app/core/config.py` together if new settings are needed (both `backend` and `worker` services share the `x-backend-env` anchor).
10. **Rebuild/restart** the dev stack: backend and worker mount `./backend` so restart loads new code (`scripts\dev.cmd restart backend worker`); the frontend catalog updates automatically from the API, but frontend code changes require rebuilding the frontend image.

### Minimal skeleton

```python
from app.core.config import Settings, get_settings
from app.discovery.base import (
    AdapterMetadata,
    AdapterResult,
    AdapterUnavailableError,
    DiscoveredRecord,
    DiscoveryRequest,
    SourceAdapter,
)
from app.discovery.fetching import PoliteJsonClient

ADAPTER_ID = "example_source"
SOURCE_NAME = "Public business directory"  # must match a seeded source
SOURCE_TYPE = "directory"


class ExampleAdapter(SourceAdapter):
    adapter_id = ADAPTER_ID
    source_name = SOURCE_NAME
    source_type = SOURCE_TYPE

    def is_available(self, settings: Settings) -> bool:
        return bool(settings.example_endpoint)

    def availability_note(self, settings: Settings) -> str | None:
        if not settings.example_endpoint:
            return "Example endpoint is not configured."
        return None

    def metadata(self, settings: Settings) -> AdapterMetadata:
        return AdapterMetadata(
            adapter_id=self.adapter_id,
            source_name=self.source_name,
            display_name="Example permitted directory",
            source_type=self.source_type,
            description="...",
            what_collected="...",
            origin="...",
            access_requirements="...",
            limitations="...",
            rate_limits="...",
            source_url=settings.example_endpoint or None,
            terms_url="...",
            is_available=self.is_available(settings),
            availability_note=self.availability_note(settings),
        )

    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        settings = get_settings()
        if not self.is_available(settings):
            raise AdapterUnavailableError(self.availability_note(settings) or "Unavailable")
        client = PoliteJsonClient(
            endpoints=[settings.example_endpoint],
            timeout_seconds=settings.example_timeout_seconds,
            max_retries=settings.example_max_retries,
            backoff_seconds=settings.example_retry_backoff_seconds,
            min_interval_seconds=settings.example_min_interval_seconds,
            max_response_bytes=settings.example_max_response_bytes,
            user_agent=settings.http_user_agent,
        )
        result = client.get_json(params={"city": request.target_city})
        # parse result.data into DiscoveredRecord objects; skip bad rows into ignored_count
        return AdapterResult(records=[], ignored_count=0, warnings=list(result.warnings))
```

(The `example_*` settings in this skeleton are illustrative; add matching fields to `backend/app/core/config.py`, `.env.example` and `docker-compose.yml` when implementing a new adapter.)

---

## 4. Testing expectations

- Network adapters are tested through `respx` mocks; tests never call real Overpass/APR endpoints.
- Test environment (`backend/tests/conftest.py`) forces:
  - `CELERY_EAGER=true`, `ENABLE_FIXTURE_SOURCE=true`, fixture file pointing at `backend/fixtures/discovery_fixture.json`;
  - `OVERPASS_ENDPOINTS=https://overpass-a.test/api/interpreter,https://overpass-b.test/api/interpreter`
  - `APR_ENDPOINT=https://apr.test/api/opendata/companies`
  - zero retry backoff/min interval and short timeouts for fast tests.
- The test database is `novi_sad_business_test`; tests truncate tables before each test and must never touch the development database.
- Error messages asserted in tests must stay user-safe (for example `HTTP 502`, `unexpected content type`, `not valid JSON`) and must not contain raw HTML, XML error pages or Python tracebacks.
- Fixture data must stay synthetic (`"fixture": true`, reserved `.example` domains, invented contacts) and clearly marked as test-only.

---

## 5. Current limitations

- No new adapters beyond the four registered ones are included; `public_directory` remains unavailable until a permitted directory source is implemented.
- No adapter performs website crawling or contact extraction itself; discovery only collects data already present in the source. Official-website crawling/extraction is a separate Phase 4 crawler/enrichment step that runs after ingestion (see [phase-4.md](phase-4.md)).
- Overpass and APR snapshots are public best-effort endpoints; the application handles failures and retries but cannot guarantee availability or completeness.
- A new source that uses a brand-new seeded source name requires a database seed/migration change plus registry and UI metadata; existing seeded sources need only an adapter module and registry entry.
