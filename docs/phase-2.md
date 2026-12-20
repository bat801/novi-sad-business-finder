# Phase 2 — Core Company Management

Status: **implemented and tested** (backend + frontend).
Scope: company CRUD, contact CRUD, source catalog, company directory, company details, search/filter/sort/pagination, CSV and XLSX export, duplicate detection and review (merge/dismiss), data quality scoring, manual-edit protection and verification history.

Not part of Phase 2 (planned for later phases): automated discovery, website crawling, geocoding, map UI, CSV/JSON import, authentication. The next sections describe only behavior that exists in the code today.

---

## 1. User-facing features

Frontend routes (`frontend/src/App.tsx`):

| Route | Page | Purpose |
| --- | --- | --- |
| `/` | Dashboard | Workspace overview |
| `/companies` | Companies | Directory, search/filter, create, select, export |
| `/companies/:companyId` | Company detail | Full profile, contacts, verification, history, duplicates |
| `/duplicates` | Duplicates | Review pending duplicate pairs, merge or dismiss |
| `/sources` | Sources | Catalog of attribution sources and counts |
| `*` | Not found | 404 page with link back |

The sidebar (`Layout.tsx`) contains Dashboard, Companies, Duplicates (with a pending-count badge) and Sources, plus disabled "Planned modules" placeholders: Discovery Center (Phase 3), Map view (Phase 5), Import data (Phase 6). A footer health indicator polls `GET /api/health` and shows "API connected", "API offline", or "Checking API…".

### 1.1 Dashboard (`/`)

The dashboard is composed on the client from several existing API calls (there is no `/api/dashboard` endpoint): counts of companies by category, with email, with phone, with website, quality tiers (75+ and 50–74), needs review, pending duplicates; the five most recently updated companies; the sources catalog summary. It includes a quality-score explainer and, when the database has no companies, an empty state pointing to the directory.

### 1.2 Companies directory (`/companies`)

- **Filters live in the URL** (`?q=...&category=it&page=2...`), so reloading or sharing the link restores the view. Invalid URL values fall back to defaults; inverted quality bounds are swapped; scores are clamped to 0–100.
- **Search box** is debounced (350 ms) before it updates the URL.
- **Top bar controls:** search, category, district, sort, "Filters" toggle with count badge, reset button.
- **Visible filters:** email (any / has / none), phone (any / has / none).
- **Extra filters in the collapsible panel:** website (any / has / none), location (any / has coordinates / none), verification status, source, needs review (yes/no), minimum and maximum quality score.
- **Sort options:** quality score (high to low), name A→Z, name Z→A, recently updated, newest first, recently discovered.
- **Pagination:** page sizes 10, 25 (default), 50, 100, 200.
- **Pending duplicates banner** with a link to `/duplicates` when any pair is pending.
- **Add company** opens a modal with fields for name, category (optional manual override), description, website, city, registration number, tax number, address, latitude/longitude and accuracy, verification status, emails, phones. It validates client-side, shows field/server errors, and on a `409 conflict` duplicate response displays the matching companies with scores/reasons and offers "Create anyway", which resubmits with `allow_duplicate: true`.
- **Row selection and export:** checkboxes select visible rows (select-all for the visible page; selection clears when filters change). "Export CSV" / "Export XLSX" download the current filtered result; when rows are selected the same buttons export only the selected ids (combined with the active filters). Exports are fetched via `fetch` and saved with the filename from `Content-Disposition`.
- Table rows link to company details and show category, contacts/quality/verification indicators and review flags.

### 1.3 Company detail (`/companies/:companyId`)

- Header with name, category, confidence, quality, verification badge, status notes, and actions. For active records: Edit, Change status (opens verification modal), Export CSV (single company via `ids`), Delete (confirmation; server errors such as deleting a canonical company with merged children are shown in an error banner). For merged (archived) records the header shows an "Archived duplicate" badge, Edit/Change status are hidden, and a banner links to the canonical record.
- Review banner when the record is flagged `needs_review`, with a "Resolve / change status" button.
- **Overview:** description, website, registration/tax numbers, address, city, district, coordinates and accuracy, discovery status/timestamps, manual fields, source links.
- **Contacts:** list with type, value, primary badge, verification status, source, collected/verified timestamps; on active companies: Add contact, Make primary, Edit (value, primary, verification status, source URL) and Delete contact actions. Mutations invalidate company-related caches.
- **Verification history:** newest entries first, preview of the latest 12 with "Show all"; each entry shows field, old → new value, verification status, source, note and timestamp.
- **Quality score:** score, tier badge, per-component bars with earned/max points and details, and the disclaimer note.
- **Duplicate matches:** pending duplicate candidates involving this company, with buttons to merge the other record into this one or dismiss the pair.

### 1.4 Duplicates (`/duplicates`)

Tabs: Pending review (default), Merged, Dismissed, All. Each card shows the two records (A and B), match score, pair id, flagged/resolved timestamps and the heuristic reasons. Pending pairs offer:

- **Keep A, merge into "A"** or **Keep B, merge into "B"** — asks for confirmation, then `POST /api/duplicates/{id}/merge` with `primary_company_id`. On success the directory refreshes and a notice explains that the other record was archived.
- **Not a duplicate — dismiss** — `POST /api/duplicates/{id}/dismiss`.

### 1.5 Sources (`/sources`)

Lists all sources with type, reliability badge, description, public URL/terms link where present, and the number of active companies attributed to each. A banner explains which roles are active in Phase 2 and which source integrations are planned for Phase 3, 4 and 6. Sources cannot be created or edited through the UI or API in Phase 2; the seven built-in sources are seeded.

---

## 2. API conventions

- Base prefix: `/api` (through the frontend proxy: `http://localhost:3000/api`; direct backend: `http://localhost:8000/api`).
- Request/response bodies are JSON (UTF-8), except export downloads.
- Timestamps are ISO 8601 UTC.
- **Error envelope:**

  ```json
  {
    "error": {
      "code": "conflict",
      "message": "A likely duplicate company already exists. ...",
      "details": { "matches": [ ... ] }
    }
  }
  ```

  `details` is omitted when there is none. Codes used in Phase 2:

  | HTTP | `code` | When |
  | --- | --- | --- |
  | 422 | `validation_error` | Pydantic body/query validation failures or service-level validation (unknown filter value, blank name, bad website, half-provided coordinates, invalid contact, etc.). Body validation errors include a list in `details`. |
  | 404 | `not_found` | Unknown company, contact, duplicate candidate, or unknown route. |
  | 409 | `conflict` | Auto-detected duplicate on create, unique contact collision, edits/contact changes on a merged company, deleting a canonical company with merged children, resolving an already-resolved duplicate pair. |
  | 400 | `bad_request` | Reserved general bad request error. |
  | 503 | `source_unavailable` | Reserved for external sources (not raised in Phase 2). |
  | 500 | `internal_error` | Unexpected server error (generic message; details are logged server-side). |

- Every response carries an `X-Request-ID` header (echoed from the request when supplied, generated otherwise).
- CORS allows the configured origins and exposes `Content-Disposition`, `X-Request-ID`, `X-Export-Rows`, `X-Export-Total`, `X-Export-Limited`.
- Pagination envelope (`Page<T>`): `{ "items": [...], "total": int, "page": int, "page_size": int, "pages": int }`.
- No authentication is enforced in Phase 2 (single local admin).

### 2.1 Directory filter and pagination parameters

Used by `GET /api/companies`, `GET /api/companies/map` and both export endpoints (export ignores pagination):

| Parameter | Type | Meaning |
| --- | --- | --- |
| `q` | string, max 200 | Whitespace-separated terms (at most 8); every term must match at least one of: name, normalized name, address, website, description, registration number, tax number, contact value/normalized value, district name. Case-insensitive substring; Serbian diacritics are folded for the normalized-name match. |
| `category` | repeated or comma-separated | One or more of `it`, `logistics`, `other`, `uncertain`. |
| `district_id` | int | Exact district id. |
| `source_id` | int | Company has a provenance link to this source. |
| `has_email` | bool | `true`: at least one active (not `invalid`) email contact; `false`: none. |
| `has_phone` | bool | Same for phone contacts. |
| `has_website` | bool | `true`: company website is set or it has an active `website` contact. |
| `has_location` | bool | Whether latitude and longitude are both present. |
| `verification_status` | repeated or comma-separated | One or more of `discovered`, `source_confirmed`, `partially_verified`, `verified`, `unverified`, `invalid`, `needs_review`. |
| `needs_review` | bool | Matches the company review flag. |
| `min_quality` / `max_quality` | float 0–100 | Inclusive quality score bounds; `min > max` is rejected with 422. |
| `discovered_from` / `discovered_to` | datetime | Inclusive bounds compared against `COALESCE(last_discovered_at, created_at)`; `from > to` rejected with 422. |
| `sort_by` | string | `quality` (default; also accepts `data_quality_score`), `name`, `created_at`, `updated_at`, `last_discovered_at`. Unknown values → 422. |
| `sort_order` | `asc` or `desc` | Default `desc`. Other values fail query validation (422). |
| `page` | int ≥ 1 | Default 1. |
| `page_size` | int ≥ 1 | Default 25; values above `max_page_size` (200) are clamped to 200. |

Unknown filter values for `category` and `verification_status` return 422 `validation_error`. Sorting uses nulls last for descending and nulls first for ascending (quality/name/etc.), with `id` as a deterministic tie-breaker. Merged records (`merged_into_id` not null) are always excluded from listings, map results and source/district counts.

---

## 3. Endpoints

### 3.1 System

| Method & path | Description |
| --- | --- |
| `GET /api/health` | Returns `{status, app, environment, database, redis}`; `status` is `"ok"`, database/redis are `"ok"` or `"error: <ExceptionType>"`. |

### 3.2 Companies

| Method & path | Request | Success | Notes |
| --- | --- | --- | --- |
| `GET /api/companies` | Filter params above | `200 Page<CompanySummary>` | Default sort quality desc. |
| `GET /api/companies/map` | Filter params + optional `min_lat`, `min_lon`, `max_lat`, `max_lon` | `200 {items: CompanyMapPoint[], total, truncated}` | Only companies with both coordinates. All four bbox params must be provided together and satisfy min ≤ max (else 422). Ordered by quality desc, id asc; at most 5000 points; `total` counts all matching; `truncated` is true when more than 5000 match. |
| `POST /api/companies` | `CompanyCreate` (below) | `201 CompanyDetail` | Creates company, contacts, provenance link, history entry, computes quality. |
| `GET /api/companies/{id}` | — | `200 CompanyDetail` | Works for merged records too (they expose `merged_into_id`). |
| `PATCH /api/companies/{id}` | `CompanyUpdate` (partial) | `200 CompanyDetail` | 409 if merged. Only provided fields are processed; unchanged values produce no history entry. |
| `DELETE /api/companies/{id}` | — | `204` | 409 if the company is canonical for merged children. Merged children may be deleted. |
| `POST /api/companies/{id}/verify` | `{verification_status, note?, verification_source?}` | `200 CompanyDetail` | See verification rules. |
| `POST /api/companies/{id}/merge` | `{duplicate_company_id: int}` | `200 CompanyDetail` of the kept company `{id}` | Generic merge; 422 for same company, 409 if either is already merged. |

**`CompanyCreate` fields**

- `name` (required, 1–500, non-blank), `category` (optional enum; manual override), `description` (≤ 10000), `website` (≤ 1000, must normalize to valid http(s) URL), `address` (≤ 1000), `city` (≤ 200; defaults to `TARGET_CITY`, i.e. Novi Sad), `registration_number` (≤ 64, digit-normalized), `tax_number` (≤ 64), `latitude` (-90..90), `longitude` (-180..180) — both or neither, `location_accuracy` (`exact`, `building`, `street`, `approximate`, `unknown`; effective default `exact` when coordinates are given), `verification_status` (default `unverified`), `discovery_status` (optional; default `manual` for manual creation), `emails` (list ≤ 50), `phones` (list ≤ 50), `contacts` (list ≤ 100 of `ContactCreate`), `source_id` (optional existing source; default source is "Manual entry"), `allow_duplicate` (default false).

Creation flow:

1. Clean/normalize name, description, website (records `website` in `manual_fields`), coordinates, registration/tax numbers; build contact specs (emails/phones as `unverified`; duplicates within the payload are collapsed; exactly one primary per contact type: first explicitly primary wins, otherwise the first of that type). Invalid email/phone/contact values → 422.
2. Classify category unless `category` was supplied manually. Manual category sets confidence 1.0, source `manual`, a manual signal and `category` in `manual_fields`.
3. Duplicate check against active companies (see §4.6).
   - If auto-merging matches exist and `allow_duplicate` is false → `409 conflict` with `details.matches` (each match: `company_id`, `name`, `website`, `category`, `score`, `auto_merge`, `match_type`, `reasons`).
   - Otherwise create the company. If any match has score ≥ 0.45 (or is an auto-match when `allow_duplicate=true`), the new company is flagged `needs_review` with a "Possible duplicate of company ..." reason and a pending `DuplicateCandidate` is created for each such pair.
4. Persist contacts (attributed to the resolved source), a `CompanySource` provenance link (with the website as source URL when none is given, plus optional raw data reference for internal callers), assign district by coordinates when a matching boundary exists, refresh quality, record a `created` history entry, commit and return full details.

**`CompanyUpdate` fields** (all optional; only fields present in the request body are applied)

`name`, `category`, `description`, `website`, `address`, `city`, `registration_number`, `tax_number`, `latitude`, `longitude`, `location_accuracy`, `needs_review`, `review_reason`.

- Name change updates `normalized_name`, marks `name` manual, records history.
- Website must be valid http(s) or null/empty (clears website and domain), marks `website` manual, records history.
- Coordinates: supplying both sets location (source `manual`, accuracy from payload or `exact`), marks `latitude`, `longitude`, `location`, `location_accuracy`, `location_source` manual, records `location` history, and reassigns district. Supplying both as null clears the location, sets accuracy `unknown`, records history, clears district. Supplying only one → 422. Supplying only `location_accuracy` requires existing coordinates; marks accuracy/source manual.
- Category change sets confidence 1.0, source `manual`, a manual signal, marks `category` manual, records history "Manual category override".
- `city` changes trigger district reassignment. District changes are recorded in history (`district_id`).
- `needs_review=false` clears `review_reason`; `review_reason` can be set independently. These changes are not added to `manual_fields`.
- Description/address/city/registration_number/tax_number changes mark the corresponding field manual and record history; unchanged values do not.
- Quality is refreshed only when something changed.
- Contacts, existing provenance links, verification status, and last_verified_at are not editable through PATCH.

**`CompanySummary` fields:** `id`, `name`, `normalized_name`, `category`, `category_label`, `classification_confidence`, `confidence_label`, `classification_source`, `description`, `registration_number`, `tax_number`, `website`, `website_domain`, `address`, `city`, `district_id`, `district_name`, `latitude`, `longitude`, `location_accuracy`, `location_source`, `discovery_status`, `data_quality_score`, `verification_status`, `last_verified_at`, `needs_review`, `review_reason`, `manual_fields`, `merged_into_id`, `last_discovered_at`, `primary_email`, `primary_phone`, `email_count`, `phone_count`, `has_email`, `has_phone`, `has_website`, `source_count`, `created_at`, `updated_at`.

`CompanyDetail` adds: `classification_signals`, `data_quality_breakdown`, `contacts` (all contacts, including invalid ones), `sources` (each with `source_id`, `source_name`, `source_type`, `source_reliability`, `source_record_id`, `source_url`, `collected_at`, `last_seen_at`), `verification_history` (`id`, `field_name`, `old_value`, `new_value`, `verification_status`, `verification_source`, `note`, `checked_at`).

`CompanyMapPoint` fields: `id`, `name`, `category`, `category_label`, `latitude`, `longitude`, `district_id`, `district_name`, `address`, `website`, `verification_status`, `data_quality_score`, `has_email`, `has_phone`, `primary_email`, `primary_phone`, `needs_review`.

### 3.3 Contacts

| Method & path | Request | Success | Notes |
| --- | --- | --- | --- |
| `GET /api/companies/{id}/contacts` | — | `200 ContactRead[]` | 404 for unknown company. |
| `POST /api/companies/{id}/contacts` | `{contact_type, value, is_primary?, verification_status?, source_id?, source_url?}` | `201 ContactRead` | Defaults: `is_primary=false`, `verification_status=unverified`, source = "Manual entry" when `source_id` is omitted. |
| `PATCH /api/contacts/{id}` | `{value?, is_primary?, verification_status?, source_url?}` | `200 ContactRead` | Contact type cannot be changed. |
| `DELETE /api/contacts/{id}` | — | `204` | History entry and quality refresh. |

Contact rules:

- `contact_type` values: `email`, `phone`, `website`, `linkedin`, `facebook`, `instagram`, `other`.
- Values are normalized on create and on value update: email → lowercased valid address; phone → E.164 (`+381...`); website → normalized http(s) URL; social/other → cleaned text with folded lowercase `normalized_value`. Invalid values → 422 with `details: {field, value}`.
- A contact is unique per `(company_id, contact_type, normalized_value)`; posting/updating to an existing normalized value for the same company returns `409 conflict` with `details.contact_id` pointing at the existing contact.
- Exactly one contact per type is primary: setting `is_primary=true` moves the flag; setting it false picks the lowest-id active contact of that type; adding an explicitly primary contact moves it; adding a non-primary contact makes it primary if no active contact of that type exists. Active means `verification_status != invalid`; if all contacts of a type are invalid, one of them still carries the primary flag.
- `last_verified_at` is set when status becomes `verified` or `invalid`.
- Adding/updating/deleting a contact records history (`contact:<type>`, `contact:<type>:verification_status`) and refreshes company quality.
- Any contact mutation on a company merged into another returns 409.
- `ContactRead` fields: `id`, `company_id`, `contact_type`, `value`, `normalized_value`, `is_primary`, `verification_status`, `source_id`, `source_name`, `source_url`, `collected_at`, `last_verified_at`.

### 3.4 Verification

`POST /api/companies/{id}/verify` with `{verification_status, note? (≤2000), verification_source? (≤100)}`.

- Unknown status is rejected (enum validation).
- Sets `verification_status`, sets `last_verified_at` to now, records a history entry with the given source (default `manual_review`) and note.
- `verified` or `invalid` clears `needs_review` and `review_reason`.
- `needs_review` sets `needs_review=true` and `review_reason = note || "Marked for review"`.
- Other statuses leave the review flag/reason untouched.
- Refreshes quality (email/phone components use the best active contact status; category/subjective flags are not affected by verification status).

### 3.5 Duplicates

| Method & path | Query / body | Success | Notes |
| --- | --- | --- | --- |
| `GET /api/duplicates` | `status=pending` (default) \| `merged` \| `dismissed` \| `all`; optional `company_id` | `200 DuplicateCandidateRead[]` | `company_id` returns pairs where either side is that company. Ordered by score descending, then id ascending. Unknown status → 422. |
| `GET /api/duplicates/{id}` | — | `200 DuplicateCandidateRead` | 404 if missing. |
| `POST /api/duplicates/{id}/merge` | optional `{primary_company_id?, note?}` | `200 CompanyDetail` of the kept company | `primary_company_id` must be one of the two companies (422 otherwise). If omitted, `company_id` (the lower id) is kept. 409 if the pair is not pending or a company is already merged. Optional `note` adds a `duplicate_note` history entry on the kept company. |
| `POST /api/duplicates/{id}/dismiss` | optional `{note?}` | `200 DuplicateCandidateRead` | 409 if not pending. Marks dismissed, records history on both companies, clears `needs_review` where the reason starts with "Possible duplicate", refreshes quality. |

`DuplicateCandidateRead` fields: `id`, `company_id`, `company_name`, `company_category`, `candidate_company_id`, `candidate_company_name`, `candidate_company_category`, `score` (0–1), `reasons` (`[{type, weight, detail}]`), `status`, `created_at`, `resolved_at`.

Resolution semantics are described in §4.6.

### 3.6 Sources and districts

- `GET /api/sources` → `SourceRead[]` ordered by id: `id`, `name`, `source_type`, `source_url`, `terms_url`, `reliability_level`, `description`, `company_count` (active companies linked to the source; merged companies excluded).
- `GET /api/districts` → `DistrictRead[]` ordered by name: `id`, `name`, `city`, `boundary_source`, `has_boundary`, `company_count` (active companies assigned). Empty until district boundaries are seeded.

### 3.7 Export

| Method & path | Query | Response |
| --- | --- | --- |
| `GET /api/export/companies.csv` | All directory filter params (pagination ignored) + `ids` | `200 text/csv; charset=utf-8` |
| `GET /api/export/companies.xlsx` | Same | `200 application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` |

- **Selection:** `ids` is a comma-separated list (or repeated parameter) of positive integers; invalid values → 422. `ids` is applied **together with** the active filter conditions (intersection), not instead of them. With no `ids`, all companies matching the filters are exported.
- **Ordering:** uses `sort_by` / `sort_order` from the filters (default quality desc, id tie-breaker).
- **Row cap:** at most 50,000 rows (`export_max_rows` setting). `limited` is true when the matching total exceeds the exported rows.
- **Headers:** `Content-Disposition: attachment; filename="novi-sad-companies-YYYYMMDD-HHMMSS.csv|xlsx"` (UTC stamp), `X-Export-Rows`, `X-Export-Total`, `X-Export-Limited: true|false`. All are CORS-exposed.
- **File name:** `novi-sad-companies-<UTC timestamp>.csv` or `.xlsx`.
- **Empty result:** header-only file (CSV 459 bytes with BOM and 35 column names; XLSX with header row only).

#### Export columns (35, exact order)

```
company_id, name, category, category_label, classification_confidence,
classification_source, description, website, website_domain,
registration_number, tax_number, address, city, district, latitude, longitude,
location_accuracy, location_source, primary_email, emails, primary_phone, phones,
websites, other_contacts, sources, source_urls, verification_status,
last_verified_at, data_quality_score, needs_review, review_reason,
discovery_status, last_discovered_at, created_at, updated_at
```

Column values:

- `district` is the district name (empty when unassigned); `district_id` is not exported.
- `emails` / `phones` — all active (non-invalid) contact values of that type joined with `"; "` (deduplicated by display value, contact order); `primary_email` / `primary_phone` are the primary contact values (may be null). `websites` lists active `website`-type contacts (separate from the `website` column).
- `other_contacts` — active `linkedin`, `facebook`, `instagram`, `other` contacts formatted as `"<type>: <value>"`, joined with `"; "`.
- `sources` — distinct source names; `source_urls` — distinct non-empty provenance URLs; both joined with `"; "`.
- Nulls become empty strings. Booleans become lowercase `"true"`/`"false"`. Floats are rounded to 4 decimals. Datetimes are UTC ISO 8601 strings. Control characters illegal in XML (`\x00-\x08`, `\x0b`, `\x0c`, `\x0e-\x1f`) are removed from strings.
- CSV: generated with pandas, **UTF-8 BOM** (`EF BB BF`), comma delimiter, LF line endings, minimal quoting.
- XLSX: pandas + openpyxl, single sheet `Companies`, frozen top row (`A2`), column widths computed from header/content (capped 10–60), and cleaned values (so booleans/timestamps appear as text).

---

## 4. Data rules

### 4.1 Text and value normalization (`app/services/normalization.py`)

- **Diacritics folding:** Serbian Cyrillic/Latin diacritics are transliterated/folded to ASCII lowercase for matching and normalized names (e.g. `Novi Sad Tech d.o.o.` → `novi sad tech`); legal forms (`doo`, `ad`, `oad`, etc.) are expanded and trailing legal tokens stripped for company names.
- **Emails:** `mailto:` stripped, URL-decoded, trimmed, validated; stored lowercase.
- **Phones:** `tel:`/labels removed, region defaults to `RS` (`TARGET_COUNTRY_CODE`), numbers normalized via `phonenumbers` to E.164 when valid; otherwise invalid.
- **Websites:** missing scheme gets `https://`, host lowercased, `www.` stripped for the extracted domain; only http/https URLs are accepted. Generic hosts (social networks, site builders such as Facebook, Instagram, LinkedIn, Wix, Blogspot, WordPress, business.site) are excluded from domain-based duplicate matching.
- **Registration/tax numbers:** digits only when at least 5 digits; otherwise invalid (registration) or cleaned text (tax).
- **Addresses:** folded alphanumeric tokens used for similarity checks.
- **Text:** control characters removed, whitespace collapsed (single-line) or limited (multiline), trimmed, and truncated to field limits.

### 4.2 Contacts

Described in §3.3. Contacts belong to a company and optionally to a source; invalid contacts remain stored (and editable) but are ignored by filters (`has_email`, `has_phone`, `has_website`), export aggregation, quality scoring and duplicate contact matching.

### 4.3 Classification (`app/services/classification.py`)

- Rule-based, deterministic scoring into `it`, `logistics`, `other`, `uncertain`.
- Signals:
  - **Structured OSM-style tags** (service-level input, used by future discovery and tests): `(key, value)` rules with high weights (e.g. `office=it`, `office=logistics`, `office=transport`, `office=freight_forwarding`); strong tags (weight ≥ 2.2) act as anchors; non-target office tags mark "other".
  - **Keywords** in company name (weight ×0.75) and description (×1.0), matched on folded text with word boundaries; weighted key phrases for IT (software, IT, programming, digital, web, app development, etc.) and logistics (transport, logistics, freight, trucking, shipping, warehouse, courier, etc.).
- Decision:
  - One strong anchor tag decides that category (confidence 0.62–0.95 depending on supporting/opposing score); two or more conflicting anchors → `uncertain` (0.35).
  - No anchors: a clear lead of one target category (`diff ≥ 1.0` and top ≥ 1.5, or any positive score ≥ 1.0) selects it; close IT/logistics scores → `uncertain` (0.35); non-target office tag with weak target evidence → `other`; no signals at all → `uncertain` (0.2); structured tags with no relevant keywords → `other` (0.55).
- Confidence label: `high` for `it`/`logistics` at ≥ 0.75, `medium` at ≥ 0.5, otherwise `low`; `other` and `uncertain` are always labelled `low`.
- `classification_signals` stores up to 30 sorted signals (`kind`, `source`, `category`, `value`, `weight`); `classification_source` is `rules` or `manual`.

### 4.4 Manual fields and verification history

- `manual_fields` (JSON list on the company) records fields set or changed by a person: on create — `category` (when supplied), `website` (when supplied), and location keys (`location`, `location_accuracy`, `location_source`) when coordinates are supplied; on PATCH — whichever editable fields actually changed (category, website, name, description, address, city, registration_number, tax_number, location keys). Contacts are not listed in `manual_fields`; they carry their own source.
- Purpose: future automated enrichment must not overwrite fields listed in `manual_fields`. Merge already respects it (never overwrites a manual scalar field).
- Every meaningful mutation writes a `VerificationHistory` row: manual edits (`source="manual"`), contact add/change/delete (field `contact:<type>` or `contact:<type>:verification_status`), company creation (`created`), verification (`verification_status`, source `manual_review` by default), merge/dismiss (`manual:duplicate_review`), merge side-effects (`manual_merge`).
- Repeated PATCH requests with unchanged values do not create history entries.
- `record_history` stores stringified old/new values plus company status at the time, note and timestamp.

### 4.5 Quality score (`app/services/quality.py`)

0–100 score recomputed on every create/update/merge/contact/verification/dismiss action and stored together with its breakdown in `data_quality_breakdown = {total, components: [{key, label, earned, max, detail}], note}`.

| Component | Max | Earning rule |
| --- | --- | --- |
| `name` — Valid company name | 10 | 10 if name has at least 2 non-space characters |
| `category` — Target category | 15 | 15 for `it`/`logistics`, 5 for `uncertain`, 0 for `other` |
| `website` — Official website | 10 | 10 if `website` and `website_domain` are present |
| `email` — Business email | 15 | Best status among active email contacts: verified 15, partially_verified 14, source_confirmed 12, discovered 9, unverified 5, needs_review 3; none 0 |
| `phone` — Business phone | 10 | Best status among active phone contacts: verified 10, partially_verified 9, source_confirmed 8, discovered 6, unverified 3, needs_review 2; none 0 |
| `address` — Address | 10 | 10 if address ≥ 8 chars and contains a digit; 5 if any address present; else 0 |
| `location` — Location accuracy | 15 | exact or building 15, street 8, approximate 3, unknown 3 if coordinates exist else 0 |
| `sources` — Source coverage | 10 | `min(distinct_sources, 3) × 10/3` |
| `recency` — Data recency | 5 | Reference is `last_discovered_at or updated_at or created_at`: ≤ 180 days 5, ≤ 365 days 2, older 0 |

The note stored with every breakdown reads: "The quality score reflects completeness, accuracy signals and source coverage. It is not proof that a company or its contacts have been independently verified." UI copy repeats that the score is a heuristic, not proof of verification.

### 4.6 Duplicate detection and merge (`app/services/dedup.py`)

**Candidate search on create.** The new company is compared against active companies found by: same normalized registration number, same non-generic website domain, any active contact with the same normalized phone/email, exact or prefix/longest-token match on normalized name. At most 5 matches are returned, sorted auto-matches first, then by score desc.

**Scoring.**

- Same `registration_number` → score 1.0, match type `registration_number`, auto-match.
- Same non-generic website domain → score ≥ 0.98, type `website_domain`, auto-match (generic social/site-builder hosts are ignored).
- Otherwise name similarity (`SequenceMatcher` on normalized names; token-subset counts as 0.94 non-exact) plus supporting signals: shared active phone +0.35, shared active email +0.35, similar address +0.25, geo proximity +0.35 (≤ 60 m), +0.25 (≤ 150 m), +0.12 (≤ 300 m).
  - Exact normalized name: alone 0.55 (review only, not auto); with support ≥ 0.2 → auto-match, score `min(0.97, 0.85 + 0.1 × support)`.
  - Name ratio ≥ 0.92: with support ≥ 0.45 → auto-match, score `min(0.93, 0.82 + 0.1 × support)`; with support 0.2–0.45 → score `0.68 + 0.1 × support` (review only); alone 0.5 (review only).
  - Name ratio 0.82–0.92: with support ≥ 0.2 → score `0.45 + 0.3 × support` (review); otherwise no match.
  - No name similarity: if support-only weight ≥ 0.35 → score `min(0.8, 0.3 + 0.4 × support)` (review only).

The score is a heuristic signal, not proof of a duplicate.

**On create:** auto-matches cause `409 conflict` unless `allow_duplicate=true`. Matches with score ≥ `POSSIBLE_REVIEW_THRESHOLD = 0.45` (or auto-matches when `allow_duplicate=true`) are stored as pending `DuplicateCandidate` pairs (pair stored with lower id first; an existing pending pair keeps its row and takes the higher score) and flag the new company `needs_review` with a "Possible duplicate of company #id name (score)..." reason. The new company itself is still created in that case.

**Merge (`POST /api/duplicates/{id}/merge` or `POST /api/companies/{id}/merge`):**

1. A company cannot be merged into itself (422); either side already merged → 409.
2. **Contacts:** for each contact of the merged-away company: if the kept company already has the same `(type, normalized_value)`, the status may be upgraded only upward (human statuses `verified`/`invalid` are never overwritten), a primary flag is copied when the kept company has no primary of that type, the latest `last_verified_at`, missing `source_url` are preserved, and the extra contact is removed; otherwise the contact is moved to the kept company. Primary flags are re-normalized.
3. **Sources:** provenance links are merged by identity key (source + record id, else source + URL, else source only); duplicates keep the latest `last_seen_at`, fill missing URL/raw data; otherwise moved.
4. **Scalar fields:** `description`, `registration_number`, `tax_number`, `website` (+ domain), `address`, `district_id` are copied only when missing on the kept company and not marked manual. Location is copied when the kept company has no coordinates. Category switches from `uncertain`/`other` to a target category only when the duplicate has one and the kept category is not manual. Verification status may upgrade when the duplicate's rank is higher and the kept status is not a human status. `last_discovered_at` keeps the later timestamp. Each copied/changed field is recorded in history.
5. **Discovery run links:** moved to the kept company or deduplicated.
6. **Duplicate candidates:** the resolved pair becomes `merged`; other pending pairs involving the merged-away company become `dismissed`; all get `resolved_at`.
7. **Archive:** the merged-away company gets `merged_into_id = kept.id`, `discovery_status = archived`, `needs_review = false`, `review_reason = null`, a `merged_into_id` history entry. It stays in the database and readable via `GET /api/companies/{id}`, but is hidden from lists/map/counts and cannot be edited, receive contact changes or be merged again (409). It can still be deleted; the canonical company can be deleted only after all merged children are deleted.
8. The kept company's duplicate-related review flag is cleared when its reason mentions "duplicate"; quality is refreshed.

**Dismiss:** the pair becomes `dismissed` with `resolved_at`; both companies get a `duplicate_candidate` history entry; pending duplicate review flags (`Possible duplicate...`) are cleared; quality is refreshed; both records stay active.

### 4.7 Locations and districts (`app/services/geo.py`)

- Coordinates are stored as numeric latitude/longitude plus a PostGIS geography point (SRID 4326); both must be supplied together and within valid ranges.
- `set_company_location` sets accuracy (defaulting to `approximate` if previously `unknown`), `location_source`, and rounds coordinates to 7 decimals; clearing sets accuracy `unknown` and removes the point.
- District assignment picks the smallest-area district polygon (`ST_Contains`) for the company's city (`Novi Sad` by default) and clears `district_id` when none contains the point.
- No geocoding provider is called in Phase 2. District filtering and assignment only function once district boundaries exist in the database (seed GeoJSON not shipped yet).

---

## 5. Built-in sources

Seeding (`app/db/seed.py`, idempotent, runs on backend container start and via `scripts\dev.cmd seed`) creates or updates seven sources:

| Name | `source_type` | Reliability | Notes |
| --- | --- | --- | --- |
| OpenStreetMap | `osm` | high | Overpass API planned Phase 3 |
| Official company website | `website` | high | Crawled by Phase 4 ([phase-4.md](phase-4.md)); source-confirmed, not verified |
| APR - Serbian Business Registers Agency | `apr` | high | No assumed automated access; intended for imported public exports (Phase 6) |
| Public business directory | `directory` | medium | Only permitted public sources |
| Manual entry | `manual` | high | Default attribution for UI/API-created companies and contacts |
| CSV/JSON import | `import` | medium | Phase 6 |
| Test fixture (tests/E2E only) | `fixture` | low | Used only by tests; `ENABLE_FIXTURE_SOURCE=false` by default |

Sources and districts are reference data; there are no create/update/delete endpoints for them in Phase 2.

---

## 6. Frontend implementation notes

- **Stack:** React 18 + TypeScript + Vite, Tailwind CSS with custom UI primitives (`Button`, `Badge`, `Card`, `Modal`, form controls, `Banner`, `ErrorBanner`, `EmptyState`, `LoadingState`, `ErrorState`), Lucide icons, TanStack Query, React Router.
- **API client** (`lib/api.ts`): `apiFetch` adds `Accept: application/json`, serializes bodies, throws `ApiError(status, code, message, details)` using the error envelope, maps network failures to `network_error`. `downloadFile` fetches blob URLs and extracts the filename from `Content-Disposition`.
- **Query keys:** `["companies", queryString]`, `["company", id]`, `["duplicates", status]`, `["duplicates", "pending", "count"]`, `["duplicates", "pending", companyId]`, `["sources"]`, `["districts"]`, `["health"]`, `["dashboard"]` (composed query). `invalidateCompanyQueries` invalidates companies, dashboard, duplicates, sources, districts and company detail caches after mutations.
- **URL filter state** (`lib/query.ts`): `filtersFromSearchParams` sanitizes values (allowed categories/verification/sort, numeric ids, tri-state booleans, clamped quality bounds, swapped inverted ranges, allowed page sizes), `filtersToSearchParams` omits defaults/blank filters, `buildExportUrl` builds export URLs without paging and optional ids. Default page size is 25; default sort `quality:desc`.
- **Validation:** forms use `noValidate` with custom JS validation (e.g. required name, both-or-neither coordinates, score clamping) rather than native browser bubbles; server validation errors are shown through `ErrorBanner`.
- **Health indicator** calls `/health` with retries disabled and 60 s stale time.

---

## 7. Tests and verification

### Automated tests

- Backend (`backend/tests/`): **79 passed** at the end of Phase 2; command: `scripts\dev.cmd test` (uses `docker compose run --rm -e SKIP_MIGRATIONS=1 backend pytest`). The only warning is an upstream `StarletteDeprecationWarning` about httpx/TestClient. Suite files:
  - `test_companies_api.py` — create/get, validation and error shapes, manual category/location/history, verify and contact management, duplicate review/merge/dismiss, filters/sort/pagination/map, delete.
  - `test_export_api.py` — CSV full/filtered/selected exports (BOM, columns, headers), XLSX exports.
  - `test_dedup_service.py` — registration/domain auto-matches, generic hosts, exact name review, exact name + phone auto-match, shared phone below threshold, allow_duplicate behavior, merge moves contacts/sources/fields and archives duplicate.
  - `test_classification.py` — tag/keyword classification, uncertain/other outcomes, anchors, diacritics folding.
  - `test_normalization.py`, `test_quality.py`, `test_geo.py`, `test_security.py`, `test_reference_api.py`, `test_health.py`.
- Frontend (`frontend/src/**/*.test.ts(x)`): **33 tests in 6 files passed**; command: `scripts\dev.cmd test-frontend` (Docker `test` stage) or `cd frontend && npx vitest run`:
  - `lib/query.test.ts` (URL filter round-trips, defaults, score clamping/swap, export URLs, duplicate match extraction),
  - `lib/format.test.ts` (labels, scores, tiers, coordinates, dates, history values),
  - `components/Pagination.test.tsx`, `components/StatusBadges.test.tsx`,
  - `components/modals/CreateCompanyModal.test.tsx` (name validation, 409 duplicate handling with `allow_duplicate`, half coordinates rejection),
  - `pages/CompaniesPage.test.tsx` (URL filter restore/reset, selection export, debounced search, empty state).
- Frontend production build (`tsc --noEmit && vite build`) passed in the frontend image build.

### Manual/live verification performed

- Stack healthy via `docker compose ps` (db, redis, backend, worker, frontend all healthy).
- Through the frontend proxy (`http://localhost:3000/api`): health reports database and Redis ok; sources returns the 7 seeded sources with zero companies; companies total 0.
- End-to-end smoke through the production frontend proxy with clearly marked temporary records (deleted afterwards): create company → auto-classified logistics with confidence 0.93 → contacts normalized (email lowercase, phone `+381211234567`), 2 contacts, Manual entry attribution, quality 76.3 with breakdown, no review flag; duplicate create returned 409 with match; retry with `allow_duplicate=true` created flagged company; pending duplicate pair appeared; merge kept chosen company with both emails/phones and exactly one primary email; merged child read-only (PATCH 409) and hidden from directory; delete canonical with child rejected 409; deleting child then canonical succeeded (204); final state total companies 0, pending duplicates 0.
- Export through the frontend proxy with an empty workspace: CSV 200 `text/csv; charset=utf-8`, 459 bytes, starts with UTF-8 BOM `EF BB BF`, header has 35 columns, `X-Export-Rows: 0`, `X-Export-Total: 0`, `X-Export-Limited: false`; XLSX 200 with spreadsheet content type, PK ZIP magic, same export headers, 5518 bytes.
- The development database was left with **no companies, no duplicates, no districts**; temporary smoke records were removed. Test fixtures live only in the automated test database.

---

## 8. Known limitations and planned work

- **Not implemented yet:** geocoding, interactive map UI, CSV/JSON import, authentication/roles, dashboard analytics beyond the current counts (automated discovery and website crawling/contact extraction were added later in Phase 3/4; see [phase-3.md](phase-3.md) and [phase-4.md](phase-4.md)).
- **District seed missing:** `backend/app/seed_data/novi_sad_districts.geojson` is not shipped, so `GET /api/districts` returns `[]` and district assignment/filtering is inactive until boundaries are added.
- **Map endpoint only:** `GET /api/companies/map` exists and is tested, but no frontend map is built yet.
- **Search** is substring-based (ILIKE) across a fixed set of fields, not ranked full-text search.
- **Dedup heuristic:** candidate retrieval is bounded and rule-based; ambiguous or sparse records may not be matched, and scores are not proof. Manual review decides merges.
- **Verification statuses** are recorded manually; no external verification provider is integrated.
- **Single-user local model:** no authentication or per-user authorization. Do not expose the stack publicly without adding access control.
- **Static frontend image:** frontend changes require rebuilding the frontend image and recreating the container.
- **Settings not wired:** `MAX_PAGE_SIZE` and `EXPORT_MAX_ROWS` are backend settings with defaults 200 and 50,000; they are not passed through `docker-compose.yml`/`.env.example`.
- **Celery worker** is running and healthy but only registers the placeholder `ping` task; Redis queues are not used by Phase 2 features.
