# Phase 5 — Geographic Features

Status: **implemented and tested** (backend + frontend).

Scope: configurable Nominatim geocoding with polite access and caching, conservative location accuracy, manual-correction protection, geocoding provenance, PostGIS district boundaries seeded from OpenStreetMap data, coordinate-based district assignment and filtering, the map points API, the interactive MapLibre map with clustering and URL-synchronised filters, and location details on company profiles.

Not part of Phase 5: CSV/JSON import and advanced merge management (Phase 6), analytics and broader UI polish (Phase 7), authentication, routing/turn-by-turn navigation, address autocomplete, reverse geocoding, batch geocoding, district editing in the UI, automatic geocoding during discovery runs, or JavaScript rendering. The map is an exploration tool and its coordinates are only as accurate as the stored location metadata.

---

## 1. User-facing features

### Map view (`/map`)

`frontend/src/pages/MapPage.tsx` combines a MapLibre map (`frontend/src/components/MapView.tsx`) with a synchronised "Mapped companies" list:

- **Filters synced to the URL:** debounced text search (`q`, committed after 350 ms), category, district, verification status, has email, has website and needs review. Blank values are omitted and unsupported values are dropped on parsing. The URL order is `q`, `category`, `district_id`, `has_email`, `has_website`, `verification_status`, `needs_review`, `company`. An active-filter counter and **Reset filters** action are shown when filters are set.
- **District options:** loaded from `GET /api/districts/geojson` (cached by React Query for 5 minutes) and shown with their active company counts. A district failure shows a warning banner with **Retry**; markers and filters continue to work.
- **Map + list:** every company with coordinates is plotted and listed with name, category, verification badge, approximate marker, needs-review badge, address, district and primary contacts. Selecting a list item or a marker sets `?company=<id>` (replacing history), highlights the marker with a halo, focuses the map on that company and scrolls the list item into view. Closing the popup, clicking the map background, using **Clear selection** or choosing another list item updates the URL and selection.
- **Automatic viewport:** when filters change and results arrive, the viewport fits the returned points (single point focus at zoom 14; multiple points fit with padding and max zoom 14). Selecting a company zooms to at least zoom 15.
- **Selection hygiene:** a `company` URL value is only parsed as a positive safe integer; if the selected company is absent from the current mapped results it is cleared from the URL while the remaining filters are kept.
- **Popup details:** each selected marker shows a dialog with the company name, category, verification status, needs-review badge, address, district, accuracy badge, an "Approximate position — not an exact entrance" note for non-precise accuracy, primary email/phone when present, quality score and links to the company profile. Approximate locations and missing contacts are called out.
- **Clusters:** markers cluster at low zoom (radius 50, max zoom 14); clicking a cluster asks MapLibre for the cluster expansion zoom and eases the map to that zoom and position. Cluster badges show the abbreviated point count; marker fill colours follow category (`it` sky blue, `logistics` amber, `other` slate, `uncertain` violet, fallback slate).
- **Distinct precision styles:** only `exact` and `building` coordinates are solid category-coloured markers. `street`, `approximate` and `unknown` coordinates are rendered as hollow markers with a coloured outline, and are labelled as approximate in the popup and list.
- **District polygons:** all district boundaries are drawn as subtle fills/lines; the selected district filter is highlighted with a stronger fill and outline.
- **States:** loading, request error with retry, empty result (with reset when filters are active or a directory link otherwise), truncation warning when the API caps the result set, and a district-boundary warning with retry.
- **Attribution and navigation:** custom attribution shows OpenFreeMap and © OpenStreetMap contributors links. The page header has **Open directory** carrying the active map filters into `/companies?…`.
- **Data caveat:** the page explains that district boundaries and positions use OpenStreetMap data and that only exact/building-level matches get solid markers.

### Company detail — Location card

`frontend/src/components/CompanyLocationCard.tsx` is rendered on `/companies/:companyId` for active companies and as read-only for merged records:

- **Mini map:** when coordinates exist, an embedded `MapView` shows the company point (`h-64` / 16rem tall, navigation and attribution on, popup off) and re-centres when coordinates change. Without coordinates it shows a "No coordinates recorded" placeholder explaining how to add them.
- **Metadata:** coordinates formatted to five decimals, accuracy badge with an "Not an exact entrance" note for approximate/unknown accuracy, district assigned from coordinates, location source label with **Manual protected** badge when applicable, geocoding provider and timestamp, stored address, and provider-normalised address.
- **Geocode address:** queues `POST /api/companies/{id}/geocode` using the stored address. The button is disabled without an address; success updates the cached company, invalidates related queries and shows a dismissible success banner with provider and accuracy. Loading and error states are shown in banners.
- **Manual protection:** a location is protected when `location_source` is `manual` or any of `location`, `latitude`, `longitude`, `location_accuracy`, `location_source` is in `manual_fields`. A protection banner explains this; a `409 location_manual_override` response opens a warning banner offering **Overwrite manual location** (`overwrite_manual: true`) or **Keep manual location**.
- **OpenStreetMap link:** rendered whenever coordinates exist, including on read-only merged records, and opens the point in OpenStreetMap.
- **Read-only merged state:** geocoding controls and protection/error banners are hidden, a note explains the record is read-only, while metadata, mini map and the OSM link remain available.

### Navigation, dashboard and directory integration

- **Sidebar:** "Map view" is an active navigation item (`/map`); only "Import data" remains as a planned Phase 6 item.
- **Dashboard:** a new **With map location** statistic counts companies via `has_location=true`, links to `/map` and sits alongside category, contact, website, quality and review statistics.
- **Directory:** the header has a **View on map** button that maps the current directory filters to `/map?…`; rows with coordinates get a compact **Map** link (`/map?company=<id>` plus the current filters) with an accessible label naming the company.
- **Edit dialog:** coordinate fields explain that manual coordinates mark the location as manual/protected and that clearing both coordinates removes the point and district assignment; geocoding from the address is done from the profile card.
- **Company detail header:** the Location source value uses the shared human-readable location source labels (`Manual entry`, `Geocoder (Nominatim)`, etc.).

---

## 2. API reference

Base path: `/api`. Errors use the standard shape `{"error": {"code": "...", "message": "...", "details": ...}}`.

| Method | Path | Purpose | Success |
| --- | --- | --- | --- |
| `POST` | `/api/companies/{company_id}/geocode` | Geocode the company's stored address (or an address supplied in the body), update location and district, return the refreshed company | `200` `CompanyDetail` |
| `GET` | `/api/companies/map` | List companies with coordinates using directory filters and optional bounding box | `200` `MapResponse` |
| `GET` | `/api/districts` | List districts with boundary flag and active company count | `200` list of `DistrictRead` |
| `GET` | `/api/districts/geojson` | District boundaries as a GeoJSON `FeatureCollection` with active company counts | `200` `DistrictFeatureCollection` |

### Geocode a company

Request body (optional, may be omitted or `{}`):

```json
{
  "address": "Bulevar Oslobođenja 12, Novi Sad",
  "overwrite_manual": false
}
```

- Address resolution: supplied `address` (cleaned, max 1000 chars) takes precedence over the stored company address. If neither exists, return `422 validation_error` with code `address_required`.
- A supplied address that differs from the stored address is saved on the company, marked in `manual_fields` and recorded in verification history as an `address` change.
- A manually protected location returns `409 conflict` with code `location_manual_override` and `details.manual_fields`; the provider is not called. When a stored location has `location_source == "manual"` but the JSON `manual_fields` list does not mention it, `location_source` is still treated as protected. Passing `overwrite_manual: true` allows the overwrite and removes the protected location fields from `manual_fields`.
- A merged company returns `409 conflict`. A missing company returns `404 not_found`.
- On success the company receives:
  - rounded coordinates (7 decimals) and the PostGIS point;
  - `location_accuracy` from the provider classification (never `exact`);
  - `location_source = "geocoder:<provider>"` (currently `geocoder:nominatim`);
  - `normalized_address` from the provider's display name (fallback: the geocoding query);
  - `geocoding_provider` and `geocoded_at` (UTC);
  - district reassignment from the new coordinates;
  - verification-history entries for `location`, and for `location_accuracy`, `normalized_address` and `district_id` when those values changed;
  - refreshed quality score and the full `CompanyDetail` response.
- Geocoded locations are not added to `manual_fields`; they remain eligible for later automatic updates.

Other errors:

| Status | Code | Cause |
| --- | --- | --- |
| `422` | `validation_error` (`address_required`) | No supplied or stored address |
| `422` | `geocoding_no_result` | Provider returned an empty result list |
| `500` | `configuration_error` | Unsupported `GEOCODER_PROVIDER`, empty `NOMINATIM_BASE_URL`, or an unsafe/non-public geocoder base URL |
| `502` | `geocoder_invalid_response` | Non-JSON content type, invalid/too-large/UTF-8-invalid body, unexpected redirect, non-list JSON, missing/invalid coordinates, or other HTTP error response |
| `503` | `geocoder_unavailable` | Provider timeout, transport error, HTTP 408/425/429/5xx or other retryable/server failure |

HTML/XML error pages are never parsed as JSON even when a provider returns them with HTTP 200; the response is rejected as `geocoder_invalid_response`.

### Map points

`GET /api/companies/map` accepts the same filters as `GET /api/companies`:

`q`, `category` (comma-separated or repeated), `district_id`, `source_id`, `has_email`, `has_phone`, `has_website`, `has_location`, `verification_status` (comma-separated or repeated), `needs_review`, `min_quality`, `max_quality`, `discovered_from`, `discovered_to`.

It also accepts an optional bounding box with all four parameters together: `min_lat` (-90..90), `min_lon` (-180..180), `max_lat` (-90..90), `max_lon` (-180..180). Supplying only some of the four, or values where `min_lat > max_lat` or `min_lon > max_lon`, returns `422 validation_error`. The current Map view UI filters by the active filters rather than by the current viewport.

Response:

```json
{
  "items": [
    {
      "id": 12,
      "name": "Example DOO",
      "category": "it",
      "category_label": "IT",
      "latitude": 45.2551,
      "longitude": 19.8452,
      "location_accuracy": "building",
      "district_id": 27,
      "district_name": "Stari grad",
      "address": "Bulevar Oslobođenja 12, Novi Sad",
      "website": "https://example.rs",
      "verification_status": "unverified",
      "data_quality_score": 58.0,
      "has_email": false,
      "has_phone": false,
      "primary_email": null,
      "primary_phone": null,
      "needs_review": false
    }
  ],
  "total": 1,
  "truncated": false
}
```

- Merged records and records missing either coordinate are excluded.
- Results are ordered by quality score descending and id ascending.
- At most 5,000 points are returned. `total` counts all matching mapped companies, and `truncated` is `true` when more than 5,000 match.
- `location_accuracy` is included so the map can distinguish precise from approximate points.

### District GeoJSON

`GET /api/districts/geojson` returns a GeoJSON `FeatureCollection`. Each feature has:

- `id`: district id (also repeated in `properties.id`);
- `properties`: `id`, `name`, `city`, `boundary_source`, `company_count`;
- `geometry`: a `MultiPolygon` generated with `ST_AsGeoJSON(geographic_boundary, 6)`.

`company_count` counts active companies (`merged_into_id IS NULL`). Districts without a boundary are omitted from the GeoJSON feed but still appear in `GET /api/districts` with `has_boundary: false`.

### Address changes and location invalidation

`PATCH /api/companies/{id}` with a changed `address`:

- records the address edit as manual (history + `manual_fields`);
- clears `normalized_address`, `geocoding_provider` and `geocoded_at`;
- if the existing coordinates came from a geocoder (`location_source` starts with `geocoder:`) and the location is not manually protected, clears the coordinates, accuracy (back to `unknown`), source and district, recording a `location` history entry;
- if the location is manually protected (or manual), preserves the existing coordinates while still clearing the address-derived geocoding metadata.

### Export columns

Company CSV/XLSX exports now have **38 columns**. Three geocoding metadata columns were inserted immediately after `location_source`:

`normalized_address`, `geocoding_provider`, `geocoded_at`.

The CSV keeps its UTF-8 BOM (`EF BB BF`), UTC ISO timestamps and existing filter/selection behaviour.

---

## 3. Geocoding provider, policy and accuracy

Code: `backend/app/services/geocoding.py`.

### Provider and request policy

- The only supported `GEOCODER_PROVIDER` is `nominatim` (case-insensitive); anything else is a `500 configuration_error` before any provider call.
- `NOMINATIM_BASE_URL` is validated through the same SSRF-safe public URL guard used elsewhere: it must be a public HTTP(S) URL on a standard port with no credentials or private/localhost destinations. Invalid or empty values return `500 configuration_error`.
- Requests go to `<base_url_without_trailing_slash>/search` with `q`, `format=jsonv2`, `addressdetails=1`, `limit=1`, `accept-language=sr-Latn,en;q=0.8`, and `countrycodes=<target country code lowercased>` when configured.
- Every request sends `Accept: application/json` and the configured descriptive `User-Agent`. The default local UA identifies the app; set a contact-bearing UA for any shared deployment, as required by Nominatim's usage policy.
- A shared, process-wide `RequestThrottle` serialises outbound requests and enforces at least `GEOCODER_RATE_LIMIT_SECONDS` between request starts (default 1.1 s). Keep geocoding single-process or add an external throttle if you deploy multiple API workers, and do not bulk-geocode through the public instance.
- HTTP redirects are not followed (`follow_redirects=False`); a 3xx response is rejected rather than parsed. The default timeout is `GEOCODER_TIMEOUT_SECONDS` (20 s).
- Responses must have a JSON content type (`application/json` or `*+json`), be at most 1,000,000 bytes (declared or actual), decode as UTF-8, parse as a JSON list, and provide numeric `lat`/`lon` within valid ranges for the first entry. Empty lists mean "no result".

### Query building and caching

`build_geocoding_query(address, city, country_code)` cleans the address, appends the company city when it is not already present (case/diacritic-insensitive) and appends `Serbia` for the `RS` country code when no country name is present, capped at 500 characters. `TARGET_COUNTRY_CODE` controls both the country suffix and Nominatim's `countrycodes` parameter.

Lookups are cached in the `geocoding_cache` table (`provider`, SHA-256 `query_hash` of `provider|COUNTRY|query_text`, `query_text`, `latitude`, `longitude`, `accuracy`, `raw_response` JSONB, `created_at`) with a unique `(provider, query_hash)` constraint. A second lookup of the same normalised query/provider/country returns the cached point and metadata without an HTTP call. Cache entries do not expire automatically; delete a row manually if you need to force a fresh lookup.

### Accuracy classification

`classify_nominatim_accuracy` maps the provider's category/type/addresstype to the existing `LocationAccuracy` values and **never returns `exact`**:

- `building` — building/POI categories (`building`, `amenity`, `shop`, `office`, `tourism`, `leisure`, `craft`, `healthcare`, etc.), building-like types (house, commercial, retail, industrial, office, hotel, etc.) or `addresstype=house`;
- `street` — `highway` category or street/road types;
- `approximate` — place, boundary, landuse, natural, waterway, railway, aeroway, postcode and similar broad categories/types (city, town, suburb, quarter, neighbourhood, administrative, park, etc.);
- `unknown` — anything not recognised.

City-, district- or street-level matches are never promoted to exact coordinates. The map renders only `exact`/`building` as solid markers.

### Manual protection and address changes

- `MANUAL_LOCATION_FIELDS = ("location", "latitude", "longitude", "location_accuracy", "location_source")`.
- A location is treated as manually protected when `location_source == "manual"` or any of those fields appears in `manual_fields`. Manual coordinates entered on create or edit set these fields, and editing accuracy marks `location_accuracy` and `location_source` manual.
- Geocoding a protected location without `overwrite_manual=true` returns `409 location_manual_override` and does not call the provider. Explicit overwrite removes those protected fields from `manual_fields`, applies the geocoded result and records the change in history.
- A stored address change invalidates stale geocoder provenance (`normalized_address`, `provider`, `geocoded_at` always; geocoder-derived coordinates/source/district unless manually protected), as described in section 2.

---

## 4. Districts and PostGIS

- **Seed file:** `backend/app/seed_data/novi_sad_districts.geojson` contains **31 real Novi Sad district polygons** sourced from OpenStreetMap via Nominatim (ODbL 1.0), with Latin and Cyrillic names and `city: Novi Sad`.
- **Storage:** `districts.geographic_boundary` is a `MULTIPOLYGON` in SRID 4326 with a GiST index; `boundary_source` is set from the feature source (default `OpenStreetMap via Nominatim (ODbL 1.0)`).
- **Seeding:** `seed_districts` normalises every feature in PostGIS with `ST_MakeValid`, `ST_CollectionExtract(..., 3)` (polygons only) and `ST_Multi` so repaired self-touching rings always match the column type. Districts are upserted by `(name, city)`: existing rows get their boundary and source refreshed, and repeated runs create zero rows. The backend entrypoint runs seeding automatically after migrations; `scripts\dev.cmd seed` re-runs it.
- **Assignment:** `assign_district_by_coordinates` finds the smallest-area district whose boundary contains the company point, restricted to the company's `city` (default `Novi Sad`). It runs after company creation, after manual location/city edits and after geocoding, and clears `district_id` when no polygon contains the point or coordinates are removed.
- **Filtering:** the directory and map support `district_id`, which filters on the stored assigned district. District endpoints and GeoJSON expose counts of active (non-merged) companies.

---

## 5. Map frontend details

Code: `frontend/src/components/MapView.tsx`, `frontend/src/pages/MapPage.tsx`, `frontend/src/components/CompanyLocationCard.tsx`, `frontend/src/lib/map.ts` and `frontend/src/lib/query.ts`.

- **MapLibre configuration:** style URL from build-time `VITE_MAP_STYLE_URL`, falling back to `https://tiles.openfreemap.org/styles/liberty`. Default centre is Novi Sad `[19.8335, 45.2671]` with zoom 12. No API key is used. The map needs network access to the OpenFreeMap style/tiles/fonts in the browser.
- **Sources and layers:** `districts` (GeoJSON) and `companies` (GeoJSON, clustered). Layers are `districts-fill`, `districts-line`, `districts-selected-fill`, `districts-selected-line`, `companies-selected-halo`, `companies-clusters`, `companies-cluster-count`, `companies-precise` and `companies-approximate`.
- **Events:** marker/cluster clicks are resolved with `queryRenderedFeatures` on the clickable layers; cluster clicks call `getClusterExpansionZoom` and ease the camera; background clicks clear selection. Hover changes the cursor for clickable layers. Map moves/zoom/resize reproject the custom popup position.
- **Imperative handle:** `MapView` exposes `fitToPoints()` and `focusCompany(companyId, { zoom? })`. Calls made before the style loads are queued and applied on the `load` event; later prop changes update source data, selection filters and popup position.
- **URL helpers:** `DEFAULT_MAP_FILTERS`, `mapFiltersFromSearchParams`, `mapFiltersToSearchParams`, `mapQueryString`, `companyIdFromSearchParams`, `countActiveMapFilters`, `mapFiltersFromCompanyFilters` and `mapUrlFromFilters` keep the map URL, list selection, directory links and dashboard deep links consistent.
- **Data fetching:** React Query keys `["map", queryString]` (with `keepPreviousData` while filters change) and `["districts", "geojson"]` (5-minute stale time). Mutations on the profile card update `["company", id]`, invalidate company queries and refresh map/district data.
- **External markers:** precise points use category-coloured filled circles with white strokes; approximate points use white-filled circles with category-coloured strokes. District highlight follows the selected `district_id` filter rather than a separate click handler.

---

## 6. Persistence and migration

- **Migration:** `backend/alembic/versions/5a7d3c9e1b42_company_geocoding_metadata.py` (revises `4b8f0c2d9a71`) adds nullable columns to `companies`: `normalized_address` (`String(1000)`), `geocoding_provider` (`String(64)`) and `geocoded_at` (`DateTime(timezone=True)`). Its downgrade drops the three columns.
- **Models:** `Company` exposes those columns; `CompanySummary`/`CompanyDetail` include them immediately after `location_source` in API/export output. `GeocodingCache` is defined in `backend/app/models/quality.py` and its table (`geocoding_cache`) is part of the initial schema; the Phase 5 migration does not recreate it.
- **Migration roundtrip checked locally:** upgrading a scratch database to `5a7d3c9e1b42`, seeding (7 sources + 31 districts, re-seed creates 0), downgrading to `4b8f0c2d9a71` and upgrading again works and leaves the expected schema and seed data. The development database was migrated automatically by the backend entrypoint.
- **Existing companies:** prior records keep their coordinates and manual data; new geocoding metadata columns start `NULL`.

---

## 7. Configuration

All values have working local defaults in `docker-compose.yml` / `.env.example`; restart `backend` and `worker` after changing backend settings.

| Variable | Default | Effect |
| --- | --- | --- |
| `GEOCODER_PROVIDER` | `nominatim` | Geocoding provider; only `nominatim` is supported (others → `500 configuration_error`) |
| `NOMINATIM_BASE_URL` | `https://nominatim.openstreetmap.org` | Public Nominatim base URL; must pass the SSRF-safe public URL check |
| `GEOCODER_RATE_LIMIT_SECONDS` | `1.1` | Minimum interval between outbound geocoder request starts (shared throttle) |
| `GEOCODER_TIMEOUT_SECONDS` | `20` | Per-request timeout |
| `HTTP_USER_AGENT` | descriptive local UA | Sent to Nominatim and other external sources; set a contact-bearing UA for public deployment |
| `TARGET_CITY`, `TARGET_COUNTRY_CODE` | `Novi Sad`, `RS` | Default company city and geocoding query country/countrycodes |
| `VITE_MAP_STYLE_URL` | `https://tiles.openfreemap.org/styles/liberty` | Build-time frontend map style URL (rebuild frontend after changing) |

Map defaults such as centre, zoom levels, cluster radius, layer ids and category colours are constants in `frontend/src/lib/map.ts`.

---

## 8. Tests

All Phase 5 backend tests mock DNS/HTTP with `respx` and synthetic payloads; no test calls Nominatim, OpenFreeMap or any real external service. Frontend tests mock MapLibre and fetch/React Query like the rest of the suite.

### Backend

Phase 5 additions:

- `backend/tests/test_geocoding.py` — **13 tests**: query building with city/country deduplication (including blank input), conservative accuracy classification, throttle interval enforcement, provider rejection for unsupported names and unsafe URLs, Nominatim request policy/headers/params and result parsing, rejection of HTML/error pages/redirects/non-JSON, unavailable/no-result handling, geocode endpoint metadata/district/history/quality updates, cache reuse and error codes (`geocoding_no_result`, `geocoder_invalid_response`, `geocoder_unavailable`, `address_required`, `configuration_error`), manual protection and explicit overwrite, supplying/replacing the address, address-change clearing metadata and geocoder-derived location while preserving manual location, and service-level cache/rounding.
- `backend/tests/test_reference_api.py` — **3 tests** (extended): source counts, district listing/assignment/GeoJSON with a fixture polygon, and seeding the 31 real OSM boundaries idempotently with valid SRID 4326 MultiPolygons, GeoJSON output and district filtering/counts.
- `backend/tests/test_export_api.py` — **2 tests** (extended): CSV/XLSX exports assert the 38-column header/order including the new geocoding metadata columns.

Full backend suite after Phase 5: **207 passed, 2 warnings** (only third-party Starlette/httpx deprecation notices).

### Frontend

- `frontend/src/components/MapView.test.tsx` — **7 tests**: district/company sources, layers and attribution; marker selection + popup + background clear; approximate/missing-contact flags; cluster expansion zoom; `fitToPoints`/`focusCompany`; queued imperative calls until load; source/selection/popup updates.
- `frontend/src/components/CompanyLocationCard.test.tsx` — **7 tests**: metadata, mini map and live geocode query update; manual-protection conflict, keep and overwrite actions; error banner dismiss; no-coordinate placeholder and disabled geocode without address; merged read-only with OSM link; manual-protection detection; approximate/unassigned notes.
- `frontend/src/pages/MapPage.test.tsx` — **9 tests**: URL restore with districts and selection; filter updates/reset; list/marker/popup/URL sync; invalid selection clearing; selection cleared when filters remove it; totals and truncation notice; empty states; load error with retry; district failure warning with working markers and retry.
- `frontend/src/lib/query.test.ts` — extended with 5 map-filter/URL helper tests.
- `frontend/src/pages/CompaniesPage.test.tsx` — extended with map link preserving filters and selected-row map link.

Full frontend suite after Phase 5: **77 tests in 11 files passed**; `npx tsc --noEmit` and `npx vite build` pass, and the frontend Docker image rebuilt/serves the updated UI. On low-memory machines run `npx vitest run --maxWorkers=1`.

Manual smoke checks during implementation: migration/seed roundtrip on a scratch database, live CSV/XLSX export headers (38 columns + BOM), and a temporary manually placed company in the map UI (district assignment, popup, URL selection, filters, directory/dashboard links), then deleted from the development database.

---

## 9. Limitations and notes

- The public Nominatim instance is best-effort and subject to its usage policy (identifying User-Agent, ~1 request/second, no bulk geocoding). Requests are throttled in-process only; avoid bulk use and consider a self-hosted/geospatial provider adapter for higher volume.
- Geocoding is on demand only (profile **Geocode address** button or API); discovery runs and imports do not geocode automatically. There is no retry queue for failed geocoding requests.
- Accuracy from Nominatim is conservative and heuristic; geocoded points are never marked `exact`. `street`, `approximate` and `unknown` markers are intentionally hollow and should not be treated as door locations.
- `normalized_address` reflects the provider's display name at geocoding time; changing the stored address clears geocoder-derived provenance and (unless manually protected) the geocoded coordinates, so re-geocode after editing an address.
- The `geocoding_cache` has no automatic expiry; clear rows manually if provider data changes or if you need a fresh lookup.
- The MapLibre style, sprites, fonts and tiles load from OpenFreeMap/OpenStreetMap over the internet; the map canvas cannot render without browser network access to those tile hosts. Set `VITE_MAP_STYLE_URL` to another compatible style URL and rebuild the frontend if needed.
- The Map UI shows at most 5,000 mapped companies (`truncated` warning beyond that) and filters by form filters, not viewport bounding boxes; bbox query parameters exist on `GET /api/companies/map` for API callers only.
- District assignment uses one smallest-area polygon per company based on `city` and the seeded static OSM boundaries; overlapping/adjacent boundary edge cases follow PostGIS `ST_Contains`. The UI has no district drawing/upload/editing or map click-to-set-location tool; coordinates come from manual entry, APIs or geocoding.
- Merged records are excluded from the map endpoint, map list, district/source counts and GeoJSON `company_count`; their location remains readable on the merged company profile.
- No routing, distance calculation, address autocomplete, reverse geocoding or batch geocoding is implemented. No analytics/polish (Phase 7) or import (Phase 6) features are included.
