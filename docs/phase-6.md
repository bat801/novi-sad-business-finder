# Phase 6 — Advanced Data Management and Import

Status: **implemented and tested** (backend + frontend).

Scope: safe, repeatable CSV/JSON/XLSX imports with automatic or manual column mapping, strict row validation, duplicate detection against the database and within the uploaded file, dry-run preview, missing-field reporting, import history, idempotent commit, merge/update rules that preserve manual edits and protected records, exportable error reports, and same-source repeat discovery that refreshes changed records.

Not part of Phase 6: dashboard analytics and broader UI polish (Phase 7), authentication, file storage/attachments, rollback/undo of a committed batch, scheduled/automatic imports, geocoding or website enrichment of imported rows, automatic background processing of batches (imports run synchronously in the API request), arbitrary Excel sheets/multiple worksheets, or ZIP archives. Imports never fabricate data and never overwrite human-verified or manually edited fields.

---

## 1. User-facing features

### Import page (`/import`)

`frontend/src/pages/ImportPage.tsx` is an active sidebar/mobile navigation item ("Import data"). It combines an upload panel, import history, batch detail, column mapping editor, error report controls and a row preview table:

- **Upload:** choose a `.csv`, `.json` or `.xlsx` file and an import mode (**Merge with existing records** / **Create new records only**), then **Preview import**. Uploading only creates a preview; no companies are written. Preview errors (unsupported format, empty file, malformed JSON/CSV/XLSX, limits exceeded, invalid mode) are shown in a dismissible error banner.
- **Import history:** paginated (`page_size=20`) newest-first list of previewed and committed batches with filename, status badge, format, mode, timestamp and row/action counters. Selecting an item loads its detail; a refresh button reloads the list.
- **Batch header:** filename, status (`Previewed`/`Committed`), format, mode, batch id, row count, upload time, commit time, commit/required-field warnings, committed summary banner with a link to `/companies`, and a **Commit import** button. Commit is disabled while required fields are unmapped and on committed batches; a note explains that committed batches can no longer be changed.
- **Summary counters:** rows, create, update, skip, invalid, failed, duplicates and warnings.
- **Missing-field summary:** counts rows missing each key field (website, email, phone, address, coordinates) plus the number of rows with at least one missing key field.
- **Unmapped columns:** columns present in the file but not mapped to any field are listed so nothing is silently ignored.
- **Column mapping editor:** selects for all 20 target fields (company name required), auto-detected from the uploaded headers. **Apply mapping & re-evaluate** sends `PATCH /api/imports/{id}` with the full mapping and mode, re-evaluating the preview against the current database without writing; **Reset** restores the loaded mapping/mode. The editor is disabled once a batch is committed.
- **Row preview:** filter by all rows, create, update, skip, invalid, failed or "needs attention" (rows with errors, warnings or duplicate matches). Each row shows row number, action badge, company link after commit, category, source record id, reason, matched company link and match type, within-file duplicate row, duplicate match cards (source, match type, score, auto-match), field errors, warnings, planned changes (`old → new`), contacts to add and missing-field badges. Committed batches display the stored commit result (`result.rows` with company ids).
- **Error report:** checkbox **Include warnings in report**; **Download error report (CSV)** downloads `/api/imports/{id}/errors.csv?include_warnings=…` via a Blob download; **View JSON report** lazily loads `/api/imports/{id}/errors?include_warnings=…` and shows the item count and formatted JSON. Report/fetch errors are shown in banners.

### Navigation and cache integration

- `Layout.tsx` removes the "Planned modules" section; "Import data" is a normal nav route (`/import`).
- `lib/api.ts` adds `apiUpload<T>` for multipart `POST` requests with the standard `ApiError` shape.
- `lib/cache.ts` adds `invalidateImportQueries` (invalidates `["imports"]` and `["import-errors"]`; batch details are updated via `setQueryData`). After a commit, company-related caches are invalidated so the directory, dashboard and detail pages reflect imported companies.
- `lib/format.ts` adds labels for import modes, batch statuses, row actions and missing fields.

---

## 2. API reference

Base path: `/api`. Errors use the standard shape `{"error": {"code": "...", "message": "...", "details": ...}}`.

| Method | Path | Purpose | Success |
| --- | --- | --- | --- |
| `POST` | `/api/imports/preview` | Upload a CSV, JSON or XLSX file (`multipart/form-data`: `file`, optional `mode`, optional `mapping` JSON string) and create a previewed batch without writing companies | `201` `ImportBatchDetail` |
| `GET` | `/api/imports` | List import batches newest-first; optional `status` (`previewed`/`committed`), `page`, `page_size` (1–200, default 20) | `200` `Page[ImportBatchSummary]` |
| `GET` | `/api/imports/{batch_id}` | One batch with columns, mapping, stored preview and commit result | `200` `ImportBatchDetail` |
| `PATCH` | `/api/imports/{batch_id}` | Replace `mapping` and/or `mode` of a previewed batch and re-evaluate against the current database | `200` `ImportBatchDetail` |
| `POST` | `/api/imports/{batch_id}/commit` | Apply a previewed batch; committing an already committed batch is idempotent | `200` `ImportBatchDetail` |
| `GET` | `/api/imports/{batch_id}/errors` | Row-level error/skip/failure/warning report as JSON; `include_warnings` (default `true`) | `200` `ImportErrorsResponse` |
| `GET` | `/api/imports/{batch_id}/errors.csv` | Same report as UTF-8 CSV with BOM, `Content-Disposition: attachment; filename="import-{id}-errors.csv"` and `X-Export-Rows` | `200` `text/csv` |

### Batch shapes

`ImportBatchSummary`:

```json
{
  "id": 7,
  "filename": "companies.csv",
  "format": "csv",
  "file_size": 412,
  "file_sha256": "…",
  "mode": "create_or_merge",
  "status": "previewed",
  "row_count": 2,
  "create_count": 1,
  "update_count": 0,
  "skip_count": 0,
  "invalid_count": 1,
  "failed_count": 0,
  "duplicate_count": 0,
  "warning_count": 0,
  "error_message": null,
  "committed_at": null,
  "created_at": "…",
  "updated_at": "…"
}
```

`ImportBatchDetail` extends the summary with:

- `columns`: the file's header names in file order;
- `mapping`: object of all 20 target fields to a column name or `null`;
- `preview`: `{mode, summary, missing_fields, rows, required_fields_unmapped, unmapped_columns, mapping_warnings}`;
- `result`: `null` while previewed, otherwise `{committed_at, mode, summary, missing_fields, rows, created_company_ids, updated_company_ids}`.

`summary` contains `total_rows`, `create_count`, `update_count`, `skip_count`, `invalid_count`, `failed_count`, `duplicate_count`, `warning_count`, `missing_fields` (per key field counts) and `rows_with_missing_fields`.

Each preview/result row contains `row_number`, `action` (`create`/`update`/`skip`/`invalid`/`failed`), `name`, `reason`, `matched_company_id`, `matched_company_name`, `match_type` (`source_record`/`duplicate`/`within_file_duplicate`), `duplicate_row_number`, `duplicate_matches` (`company_id`/`row_number`, `name`, `score`, `auto_merge`, `match_type`, `reasons`, `source` = `database`/`within_file`), `errors` (`[{field, message}]`), `warnings`, `missing_fields`, `changes` (`[{field, old, new}]`), `contacts_to_add` (`[{contact_type, value, normalized_value}]`), `source_record_id`, `category`, plus `company_id` in commit results.

`PATCH` body: `{"mapping": {"<target field>": "<column>" | null, ...}, "mode": "create_or_merge" | "create_only"}`. Both parts are optional; supplying `mapping` replaces the whole mapping (fields omitted become `null`). Column/field validation applies the same rules as preview.

### Errors

| Status | Code | Cause |
| --- | --- | --- |
| `422` | `validation_error` | Unsupported/malformed file, empty file, missing headers, duplicate/empty headers, too many rows/columns/bytes, invalid mode/status, invalid mapping (unknown field, missing column, column mapped to two fields), invalid `mapping` JSON, commit without the required `name` mapping |
| `404` | `not_found` | Unknown `batch_id` |
| `409` | `conflict` | `PATCH` on an already committed batch |

Commit never raises on individual bad rows: invalid rows stay `invalid`, and an unexpected persistence error while creating/updating one row rolls back just that row, marks it `failed` with a safe `errors` entry, continues with the remaining rows and records a batch `error_message`.

### Error report

`GET /api/imports/{id}/errors` returns `{batch_id, filename, status, include_warnings, total_rows, item_count, items}` where each item is `{row_number, action, name, reason, matched_company_id, errors, warnings, missing_fields, raw}` and `raw` is the original row keyed by file columns. A row is included when it has errors, its action is `skip`/`invalid`/`failed`, or (with `include_warnings=true`) it has warnings. For committed batches the stored commit result is used; otherwise the stored preview is used.

The CSV report has fixed leading columns followed by the original file columns in original order:

`row_number, action, name, reason, matched_company_id, errors, warnings, missing_fields, <original columns…>`

`errors` joins `"field: message"` with `"; "`, `warnings` joins with `" | "`, and `missing_fields` joins with `", "`. The file is UTF-8 with BOM (`EF BB BF`) so Excel opens it correctly.

---

## 3. File formats, parsing and limits

Code: `backend/app/services/import_parsing.py`. Format is chosen by the lowercase filename extension (`.csv`, `.json`, `.xlsx`); any other extension is rejected.

- **Size and counts:** files are read up to `IMPORT_MAX_BYTES` (default 5,000,000) and rejected if larger; headers are limited to `IMPORT_MAX_COLUMNS` (default 100) and data rows to `IMPORT_MAX_ROWS` (default 5,000). Empty files and files with no data rows are rejected.
- **Text handling:** CSV/JSON are decoded as UTF-8 (with BOM tolerated) or Windows-1250; cells are converted to text, control characters are stripped, numbers/booleans/dates are stringified, list cells join with `"; "` and object cells become JSON strings.
- **Headers:** trimmed; must be non-empty and unique within the file; empty or duplicate headers are rejected with details.
- **CSV:** delimiter auto-detected among `,`, `;`, tab and `|` using the first 30 lines with a fallback to the most frequent delimiter. The first non-blank row is the header; entirely blank rows are skipped; rows wider than the header are rejected (reporting the line number); short rows are padded with empty cells.
- **JSON:** content starting with `<` is rejected as HTML/XML rather than parsed. Accepts a top-level array of objects, a single object, or an object containing an array under `companies`, `records`, `data` or `items`. Every record must be an object; the union of keys in first-seen order becomes the columns.
- **XLSX:** loads the active worksheet read-only with cached values (`data_only=True`). The first non-empty row is the header; trailing empty cells are trimmed; blank rows are skipped; rows wider than the header are rejected. Invalid workbooks are rejected with a safe message.

---

## 4. Column mapping and row validation

Code: `backend/app/services/import_validation.py`.

### Target fields

The 20 target fields are: `name` (required), `category`, `description`, `website`, `address`, `city`, `registration_number`, `tax_number`, `latitude`, `longitude`, `location_accuracy`, `email`, `emails`, `phone`, `phones`, `linkedin`, `facebook`, `instagram`, `source_url`, `source_record_id`.

### Automatic mapping

`auto_detect_mapping` normalizes each header with diacritic folding, lowercasing and non-alphanumeric stripping and matches it against an alias list. Aliases include the legacy CSV header `name, category, address, lat, lng, website, email, phone, linkedin, facebook, description, sourceUrl` as well as common English/Serbian variants (`company`, `naziv`, `kategorija`, `delatnost`, `adresa`, `grad`, `maticni broj`, `pib`, `latitude`, `longitude`, `lon`, `tel`, `mobilni`, `e-posta`, `source_url`, `record_id`, `id`, etc.). One column is auto-mapped to at most one field; the first matching column wins.

### Manual mapping

`validate_mapping` requires an object mapping target fields to existing columns or `null`; unknown target fields, columns absent from the file, non-string values and the same column mapped to two fields are rejected with `422 validation_error`. A mapping that leaves `name` unmapped is allowed for preview: the preview reports `required_fields_unmapped: ["name"]`, `mapping_warnings` and marks rows invalid, and commit is rejected until a column is mapped to `name`. `unmapped_columns` lists file columns not used by any field.

### Row validation rules

| Field | Rules |
| --- | --- |
| `name` | Required; whitespace normalized; max 500 characters; normalized for duplicate matching |
| `category` | `it`, `logistics`, `other` or `uncertain`, also accepting category labels and English/Serbian aliases (e.g. `IT services`, `transport`, `logistika`, `nepoznato`). Unknown values are row errors. When absent, the existing rule-based classifier assigns a category; an `uncertain` result is flagged `needs_review` |
| `description` | Optional; multiline cleaned; max 10,000 characters |
| `website` | Must be a valid `http(s)` URL after normalization; max 1,000 characters; domain extracted |
| `address` | Optional text; max 1,000 characters |
| `city` | Optional; max 200 characters; defaults to `TARGET_CITY` (`Novi Sad`) when blank |
| `registration_number` | Normalized; must contain at least 5 digits; max 64 characters |
| `tax_number` | Cleaned/normalized; max 64 characters |
| `latitude`, `longitude` | Both must be present together and be finite numbers (comma decimal accepted); lat `-90..90`, lon `-180..180` |
| `location_accuracy` | `exact`, `building`, `street`, `approximate` or `unknown`. Defaults to `approximate` when coordinates are provided and to `unknown` otherwise; a supplied accuracy without coordinates is ignored with a warning |
| `email`, `emails` | Split on `;`, `,` or newlines; each must be a valid email; normalized lowercase; max 50 unique emails per row |
| `phone`, `phones` | Split on `;` or newlines; each must be a valid phone number (Serbian numbers normalized to E.164); max 50 unique phones per row |
| `linkedin`, `facebook`, `instagram` | Validated/normalized social profile links (one per field) |
| `source_url` | Must be a valid `http(s)` URL; max 1,000 characters |
| `source_record_id` | Optional; max 255 characters. When blank it is generated as `import:<file_sha256 first 16 chars>:row:<row_number>` |

The legacy header maps `lat`/`lng` to `latitude`/`longitude`, `email`/`phone` to the primary fields and `linkedin`/`facebook` to the social contact fields.

### Missing fields

Every row reports which key fields are absent: `website`, `email`, `phone`, `address`, `coordinates`. For update rows the evaluation reflects the company state after the planned changes (existing active contacts count, preserved location counts). Counts are aggregated in `summary.missing_fields` and `rows_with_missing_fields`. Missing fields do not make a row invalid; they make the data gap explicit. For a create row, if the category is auto-classified as `uncertain`, the row carries a warning and the created company is flagged for review.

### Contacts and provenance

Imported emails, phones and social profiles become contacts of types `email`, `phone`, `linkedin`, `facebook` and `instagram` with `verification_status = discovered`; the first of each type becomes primary. Each imported company is attributed to the seeded `CSV/JSON import` source (type `import`, reliability `medium`) with `source_record_id`, `source_url` when provided and raw reference `{import_batch_id, filename, row_number}`. Imports never set `verified` and never overwrite manual fields.

---

## 5. Duplicate handling, modes and commit safety

Code: `backend/app/services/imports.py`, `backend/app/services/import_plans.py`, `backend/app/services/dedup.py`.

### Modes

- **`create_or_merge`** (default): matches existing records and updates/merges where safe, skips protected records and within-file duplicates.
- **`create_only`**: every valid row is created as a new company; duplicates and existing source records are reported as matches/warnings and the new record is flagged for review rather than merged.

### Matching order (per row, during preview and commit)

1. **Validation errors** → row is `invalid`; no database lookup beyond reporting.
2. **Same source record:** look up `CompanySource` with the import source and the row's `source_record_id`, following merged company chains. In `create_or_merge`:
   - if the company is `verified` or `invalid` → row is `skip` ("protected from automatic updates");
   - otherwise → row is `update` with `match_type = source_record`.
   In `create_only` this match is reported as a duplicate of type `source_record` and the new company is created and flagged.
3. **Duplicate detection:** existing duplicate scoring (`find_duplicate_matches`, plus in-memory `DuplicateProbe` matching for rows earlier in the same file; probe matches at or above `POSSIBLE_REVIEW_THRESHOLD = 0.45` are reported).
   - In `create_or_merge`, an auto-match against an earlier row in the same file → row is `skip` ("Duplicate of row N in the same file").
   - In `create_or_merge`, an auto-match against a database company → `update` against that company (`match_type = duplicate`), unless the company is `verified`/`invalid`, in which case the row is `skip`.
   - Otherwise the row is `create`; any database or within-file duplicate matches (auto or possible) are listed in `duplicate_matches`, produce warnings and commit flags the new company for review (duplicate candidates are recorded). Rows already created earlier in the same import are not treated as external database matches.
4. **Preview probes:** earlier rows evaluated as `create` are added as probes so later rows in the same file can be detected as duplicates during preview.

### Creates

Valid create rows call the same company creation path used elsewhere with `discovery_status = discovered`, `verification_status = discovered`, `location_source = import` (when coordinates are supplied), no manual-field protection, source attribution and contacts. Provided categories are recorded as `classification_source = provided` (not manual), so future automation may still refine them. Invalid categories stay row errors. When the category is auto-classified as uncertain the record is flagged `needs_review` with a review reason and history entry. Source coordinates assign a district through PostGIS.

### Updates

`build_update_plan` computes a dry-run plan shown in the preview (`changes`, `contacts_to_add`, `warnings`) and reused at commit:

- **Manual fields:** any field in `manual_fields` is preserved with a warning; the imported value is not applied.
- **Scalar fields:** only fields explicitly provided by the row and different from the stored value are updated (`name` also updates `normalized_name`; `website` updates `website_domain`; `category` updates classification metadata as `provided`). Empty cells never clear stored values. Every applied change writes a verification-history entry with source `CSV/JSON import` and a note naming the filename and row.
- **Location:** manually protected locations (`location_source = manual` or location fields in `manual_fields`) are preserved with a warning. Otherwise incoming coordinates replace existing ones when there are no coordinates, when the incoming accuracy rank is at least the existing rank (`unknown` 0, `approximate` 1, `street` 2, `building`/`exact` 3), or when a changed address makes geocoder-derived coordinates stale. Incoming coordinates set `location_source = import` and clear stale geocoding metadata. If an address changed and the existing location is geocoder-derived and not manually protected, the location is cleared with a warning and history entry until geocoded again. The district is reassigned when location or city changes.
- **Contacts:** incoming contacts whose `(contact_type, normalized_value)` is not already on the company and not duplicated within the row are added as `discovered`; existing contacts are untouched. The first active contact of a type is primary.
- **Provenance and score:** the source link (`source_id`, `source_record_id`, `source_url`, raw reference, `last_seen_at`) is created or refreshed, `last_discovered_at` is updated and the quality score is recalculated after each row.

### Commit

- Preview and `PATCH` never write companies; only the `import_batches` row is stored (including raw rows so the preview can be recalculated with a different mapping and committed later against current data).
- Commit re-evaluates every row against the current database, so data changed after preview is respected. Rows are committed one at a time; an unexpected error rolls back only that row (`failed`) and the rest continue. `result` stores the final rows, created and updated company ids, summary and commit timestamp; `status` becomes `committed`.
- Committing an already committed batch returns the stored result unchanged (no second write, no duplicate companies). `PATCH` on a committed batch returns `409 conflict`.
- Repeated imports of the same file in `create_or_merge` match by `source_record_id` and update existing companies instead of creating duplicates; repeated imports in `create_only` create separate records flagged as duplicates.

### Repeat discovery refreshes

Discovery ingestion (`backend/app/discovery/ingest.py`) now distinguishes cross-source merges from same-source re-discovery:

- Cross-source links still only fill missing non-manual fields and upgrade to stronger locations.
- When a discovery row matches an existing `CompanySource` link for the same adapter/source record, it runs as a refresh: changed non-manual scalar fields (`description`, `registration_number`, `tax_number`, `address`, `city`, `website`, `category`), contacts and coordinates are updated, with verification-history entries (`description`, `address`, `website`, `location`, etc.). Manual fields and manually protected locations are still preserved; an address change clears stale geocoder-derived location unless the location is manual.
- Repeat discovery therefore records updates instead of only creating new companies; unaffected fields and human decisions remain untouched.

---

## 6. Persistence and migration

- **Migration:** `backend/alembic/versions/9f3b7d2e6a10_import_batches.py` (revises `5a7d3c9e1b42`) creates the `import_batches` table: `id`, `filename`, `format`, `file_size`, `file_sha256` (indexed), `mode`, `status` (indexed), JSONB `columns`, `mapping`, `raw_rows`, `preview`, `result`, counters (`row_count`, `create_count`, `update_count`, `skip_count`, `invalid_count`, `failed_count`, `duplicate_count`, `warning_count`), `error_message`, `committed_at` and `created_at`/`updated_at` timestamps. Downgrade drops the table and its indexes.
- **Model:** `ImportBatch` in `backend/app/models/importing.py`; enums `ImportBatchStatus` (`previewed`/`committed`) and `ImportRowAction` (`create`/`update`/`skip`/`invalid`/`failed`) were added to `backend/app/models/enums.py` alongside the existing `ImportMode`.
- **Migration roundtrip checked locally:** upgrade to `9f3b7d2e6a10`, downgrade to `5a7d3c9e1b42` and upgrade again works; the development database is at `9f3b7d2e6a10 (head)`.
- No existing tables or seeded data are altered by the migration.

---

## 7. Configuration

All values have working local defaults in `docker-compose.yml` / `.env.example`; restart `backend` (and `worker` for consistency) after changing them.

| Variable | Default | Effect |
| --- | --- | --- |
| `IMPORT_MAX_BYTES` | `5000000` | Maximum uploaded file size in bytes |
| `IMPORT_MAX_ROWS` | `5000` | Maximum data rows per import file |
| `IMPORT_MAX_COLUMNS` | `100` | Maximum header columns per import file |

Existing settings used by imports: `TARGET_CITY` (default city for rows without a city), `MAX_PAGE_SIZE` (page size cap) and the seeded `CSV/JSON import` source. Imports do not call any external service.

---

## 8. Tests

All import tests use synthetic payloads and temporary files; no test calls a real source or stores data outside the test database.

### Backend

- `backend/tests/test_import_api.py` — **10 tests**:
  1. legacy CSV preview → commit creates a company with contacts (email/phone/LinkedIn/Facebook), quality score, district/source link and verification history;
  2. repeat import updates the existing company by source record while preserving manual fields;
  3. `verified`/protected company is skipped and left untouched;
  4. `create_only` creates a separate record and flags the source-record duplicate for review;
  5. JSON wrapper (`companies`) auto-mapping, missing-name preview warning, mapping patch and commit;
  6. XLSX import with validation errors and CSV error report (headers, BOM, original columns, warning toggle);
  7. missing `name` mapping blocked at commit and within-file duplicate detection;
  8. upload validation and limits (unsupported format, empty/oversized files, too many rows/columns, invalid mode);
  9. validation details for coordinates, category and contacts;
  10. import history pagination/status filter and `404`/`409`/`422` behavior.
- `backend/tests/test_discovery_api.py` — **extended** with repeat discovery refreshing changed source record fields, contacts, coordinates and history without creating duplicates.

Full backend suite after Phase 6: **218 passed, 2 warnings** (only third-party Starlette/httpx deprecation notices).

### Frontend

- `frontend/src/pages/ImportPage.test.tsx` — **2 tests**: upload CSV with `create_only`, preview with unmapped required `name` (commit disabled), map `name`, apply mapping via `PATCH`, see row details/duplicates/contacts, commit and see company link, download CSV error report with/without warnings; open a committed batch from history, verify read-only state and view the JSON report.

Full frontend suite after Phase 6: **79 tests in 12 files passed**; `npx tsc --noEmit` and `npx vite build` pass. On low-memory machines run `npx vitest run --maxWorkers=1`.

Manual smoke checks during implementation: migration roundtrip on a scratch database; live API preview/commit/error report/repeat-import/idempotent re-commit against the Compose stack using a synthetic `.example` company; browser check of `/import` (navigation, upload form, history, committed batch detail, disabled mapping/mode, summary, missing fields, error report controls, row table) with no console errors; temporary data cleaned from the development database afterwards.

---

## 9. Limitations and notes

- Imports run synchronously inside the API request; very large files (up to the configured limits) can keep the request open until preview/commit finishes. Raise the limits deliberately with the request timeout in mind.
- Column mapping is one source column per target field; there is no multi-column concatenation, expression mapping, custom default values or saved mapping templates. Only the first worksheet of an XLSX file is read.
- Validation is strict for malformed emails, phones, URLs, categories, coordinates and social links: a row with any field error is reported `invalid` and nothing from it is written; there is no partial-row import or automatic field dropping.
- Addresses are not geocoded during import; rows without coordinates are reported under missing `coordinates` and can be geocoded later from the company profile.
- There is no undo/rollback for a committed batch, no batch delete endpoint or UI, and no scheduled or background import jobs. Committing is idempotent for the same batch, but editing a previously committed file requires uploading a new file (and updating manual fields is still protected).
- Duplicate scoring is heuristic; preview match lists, warnings and `needs_review` flags should be reviewed for important data.
- Imported contacts start as `discovered` and are not automatically verified; website extraction is not triggered automatically for imported websites.
- `PATCH` replaces the entire mapping; callers must send all fields they want mapped.
- The error CSV includes only rows with errors, skips, failures or (when enabled) warnings; fully successful rows without warnings are not listed.
