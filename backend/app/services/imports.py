"""Import batch service: preview evaluation, commit and error reports."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models import Company, CompanySource, ImportBatch, Source
from app.models.enums import (
    HUMAN_VERIFICATION_STATUSES,
    CompanyCategory,
    ImportBatchStatus,
    ImportMode,
    ImportRowAction,
    ReliabilityLevel,
    SourceType,
)
from app.schemas.common import Page
from app.schemas.imports import (
    ImportBatchDetail,
    ImportBatchSummary,
    ImportBatchUpdate,
    ImportErrorsResponse,
    ImportRowIssue,
)
from app.services.audit import utcnow
from app.services.dedup import (
    POSSIBLE_REVIEW_THRESHOLD,
    DuplicateMatch,
    DuplicateProbe,
    find_duplicate_matches,
    find_duplicate_matches_against_probes,
    flag_duplicate_candidate,
)
from app.services.import_parsing import parse_import_file
from app.services.import_plans import (
    UpdatePlan,
    apply_create_row,
    apply_update_plan,
    build_update_plan,
    missing_fields_for_company,
)
from app.services.import_validation import (
    KEY_MISSING_FIELDS,
    TARGET_FIELDS,
    ValidatedRow,
    auto_detect_mapping,
    validate_import_row,
    validate_mapping,
)

logger = logging.getLogger(__name__)

IMPORT_SOURCE_NAME = "CSV/JSON import"
IMPORT_PAGE_SIZE = 20
CSV_FIXED_COLUMNS = [
    "row_number",
    "action",
    "name",
    "reason",
    "matched_company_id",
    "errors",
    "warnings",
    "missing_fields",
]
MODE_VALUES = {item.value for item in ImportMode}


@dataclass
class EvalContext:
    session: Session
    source: Source
    mode: str
    probes: list[DuplicateProbe] = field(default_factory=list)
    created_company_ids: set[int] = field(default_factory=set)


@dataclass
class RowEvaluation:
    row_number: int
    action: str
    validated: ValidatedRow
    name: str | None = None
    reason: str | None = None
    matched_company_id: int | None = None
    matched_company_name: str | None = None
    match_type: str | None = None
    duplicate_matches: list[dict[str, Any]] = field(default_factory=list)
    duplicate_row_number: int | None = None
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    contacts_to_add: list[dict[str, str]] = field(default_factory=list)
    linked_company_id: int | None = None
    company: Company | None = None
    plan: UpdatePlan | None = None


def _get_import_source(session: Session) -> Source:
    source = session.scalar(select(Source).where(Source.name == IMPORT_SOURCE_NAME))
    if source is None:
        source = Source(
            name=IMPORT_SOURCE_NAME,
            source_type=SourceType.IMPORT.value,
            reliability_level=ReliabilityLevel.MEDIUM.value,
            description="Records imported from user-provided CSV or JSON files.",
        )
        session.add(source)
        session.flush()
    return source


def _validate_mode(mode: str | None, *, default: str | None = None) -> str:
    value = (mode if mode is not None else default) or ImportMode.CREATE_OR_MERGE.value
    value = value.strip().lower()
    if value not in MODE_VALUES:
        raise ValidationError(
            f"Unknown import mode '{mode}'. Allowed: {', '.join(sorted(MODE_VALUES))}",
            details={"mode": mode, "allowed": sorted(MODE_VALUES)},
        )
    return value


def parse_mapping_text(text: str | None, columns: list[str]) -> dict[str, str | None]:
    """Parse a mapping form field (JSON) or auto-detect from the columns."""
    if text is None or not text.strip():
        return auto_detect_mapping(columns)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"Invalid mapping JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc
    return validate_mapping(payload, columns)


def parse_mapping_payload(
    payload: dict[str, str | None] | None, columns: list[str]
) -> dict[str, str | None]:
    if payload is None:
        return auto_detect_mapping(columns)
    return validate_mapping(payload, columns)


def _mapping_warnings(mapping: dict[str, str | None], columns: list[str]) -> dict[str, Any]:
    required_unmapped = [name for name in ("name",) if not mapping.get(name)]
    used = {column for column in mapping.values() if column}
    unmapped_columns = [column for column in columns if column not in used]
    warnings: list[str] = []
    if "name" in required_unmapped:
        warnings.append(
            "Required field 'name' is not mapped to any column. "
            "Map a column to 'name' before committing."
        )
    if columns and not any(mapping.values()):
        warnings.append("No columns are mapped. Map at least the 'name' column before committing.")
    return {
        "required_fields_unmapped": required_unmapped,
        "unmapped_columns": unmapped_columns,
        "mapping_warnings": warnings,
    }


def _load_company(session: Session, company_id: int) -> Company | None:
    return session.get(
        Company,
        company_id,
        options=(selectinload(Company.contacts),),
    )


def _find_linked_company(
    session: Session, source_id: int, source_record_id: str
) -> Company | None:
    links = session.scalars(
        select(CompanySource)
        .where(
            CompanySource.source_id == source_id,
            CompanySource.source_record_id == source_record_id,
        )
        .order_by(CompanySource.id.desc())
        .limit(10)
    ).all()
    for link in links:
        company = session.get(Company, link.company_id)
        if company is None:
            continue
        visited: set[int] = set()
        while company.merged_into_id and company.id not in visited:
            visited.add(company.id)
            parent = session.get(Company, company.merged_into_id)
            if parent is None:
                break
            company = parent
        return _load_company(session, company.id)
    return None


def _is_protected(company: Company) -> bool:
    return company.verification_status in HUMAN_VERIFICATION_STATUSES


def _extend_unique(target: list[str], values: list[str]) -> None:
    for value in values:
        if value and value not in target:
            target.append(value)


def _serialize_duplicate(match: DuplicateMatch) -> dict[str, Any]:
    candidate = match.company
    is_probe = isinstance(candidate, DuplicateProbe)
    candidate_id = candidate.id
    return {
        "company_id": None if candidate_id is None or candidate_id <= 0 else candidate_id,
        "row_number": candidate.row_number if is_probe else None,
        "name": candidate.name,
        "score": round(float(match.score), 3),
        "auto_merge": bool(match.auto_merge),
        "match_type": match.match_type,
        "reasons": list(match.reasons or []),
        "source": "within_file" if is_probe else "database",
    }


def _serialize_duplicates(matches: list[DuplicateMatch]) -> list[dict[str, Any]]:
    return [_serialize_duplicate(match) for match in matches]


def _relevant_matches(matches: list[DuplicateMatch]) -> list[DuplicateMatch]:
    return [
        match
        for match in matches
        if match.auto_merge or match.score >= POSSIBLE_REVIEW_THRESHOLD
    ]


def _probe_from_validated(
    validated: ValidatedRow, row_number: int, probe_id: int
) -> DuplicateProbe:
    return DuplicateProbe(
        id=probe_id,
        name=validated.name or "",
        normalized_name=validated.normalized_name or "",
        website=validated.website,
        website_domain=validated.website_domain,
        category=validated.effective_category,
        registration_number=validated.registration_number,
        address=validated.address,
        latitude=validated.latitude,
        longitude=validated.longitude,
        phones=tuple(validated.phones),
        emails=tuple(validated.emails),
        row_number=row_number,
    )


def _plan_to_changes(plan: UpdatePlan) -> list[dict[str, Any]]:
    return [dict(change) for change in plan.changes]


def _plan_to_contacts(plan: UpdatePlan) -> list[dict[str, str]]:
    return [contact.as_dict() for contact in plan.contacts_to_add]


def _duplicate_warning(match: DuplicateMatch, *, create_only: bool = False) -> str:
    if isinstance(match.company, DuplicateProbe):
        reference = f"row {match.company.row_number}"
    else:
        reference = f"company #{match.company.id} '{match.company.name}'"
    score = f"{match.score:.2f}"
    if create_only and match.auto_merge:
        return (
            f"Likely duplicate of {reference} ({match.match_type}, score {score}); "
            "created as a separate record because create_only mode is active and flagged for review"
        )
    if create_only:
        return (
            f"Possible duplicate of {reference} ({match.match_type}, score {score}); "
            "created as a separate record because create_only mode is active and flagged for review"
        )
    if match.auto_merge:
        return (
            f"Duplicate detected against {reference} ({match.match_type}, score {score})"
        )
    return (
        f"Possible duplicate of {reference} ({match.match_type}, score {score}); "
        "new record will be flagged for review"
    )


def _update_evaluation(
    ctx: EvalContext,
    validated: ValidatedRow,
    company: Company,
    *,
    row_number: int,
    reason: str,
    match_type: str,
    duplicate_matches: list[dict[str, Any]],
    duplicate_row_number: int | None = None,
) -> RowEvaluation:
    plan = build_update_plan(company, validated)
    warnings: list[str] = []
    _extend_unique(warnings, list(validated.warnings))
    _extend_unique(warnings, list(plan.warnings))
    return RowEvaluation(
        row_number=row_number,
        action=ImportRowAction.UPDATE.value,
        validated=validated,
        name=validated.name,
        reason=reason,
        matched_company_id=company.id,
        matched_company_name=company.name,
        match_type=match_type,
        duplicate_matches=duplicate_matches,
        duplicate_row_number=duplicate_row_number,
        errors=[],
        warnings=warnings,
        missing_fields=missing_fields_for_company(company, plan),
        changes=_plan_to_changes(plan),
        contacts_to_add=_plan_to_contacts(plan),
        company=company,
        plan=plan,
    )


def _skip_evaluation(
    ctx: EvalContext,
    validated: ValidatedRow,
    *,
    row_number: int,
    reason: str,
    matched_company: Company | None = None,
    match_type: str | None = None,
    duplicate_matches: list[dict[str, Any]] | None = None,
    duplicate_row_number: int | None = None,
    warnings: list[str] | None = None,
) -> RowEvaluation:
    combined_warnings: list[str] = []
    _extend_unique(combined_warnings, list(validated.warnings))
    if warnings:
        _extend_unique(combined_warnings, warnings)
    return RowEvaluation(
        row_number=row_number,
        action=ImportRowAction.SKIP.value,
        validated=validated,
        name=validated.name,
        reason=reason,
        matched_company_id=matched_company.id if matched_company is not None else None,
        matched_company_name=matched_company.name if matched_company is not None else None,
        match_type=match_type,
        duplicate_matches=duplicate_matches or [],
        duplicate_row_number=duplicate_row_number,
        warnings=combined_warnings,
        missing_fields=validated.missing_fields(),
    )


def _evaluate_row(
    ctx: EvalContext,
    raw_row: dict[str, Any],
    row_number: int,
    mapping: dict[str, str | None],
    *,
    file_sha256: str,
) -> RowEvaluation:
    session = ctx.session
    validated = validate_import_row(
        raw_row, mapping, row_number, file_sha256=file_sha256
    )
    display_name = validated.name or validated.display_name

    if validated.errors:
        return RowEvaluation(
            row_number=row_number,
            action=ImportRowAction.INVALID.value,
            validated=validated,
            name=display_name,
            reason=validated.errors[0].get("message") or "Validation failed",
            errors=list(validated.errors),
            warnings=list(validated.warnings),
            missing_fields=validated.missing_fields(),
        )

    linked = _find_linked_company(session, ctx.source.id, validated.source_record_id)

    if linked is not None and ctx.mode == ImportMode.CREATE_OR_MERGE.value:
        if _is_protected(linked):
            return _skip_evaluation(
                ctx,
                validated,
                row_number=row_number,
                reason=(
                    f"Matched company #{linked.id} is marked '{linked.verification_status}' "
                    "and is protected from automatic updates"
                ),
                matched_company=linked,
                match_type="source_record",
            )
        return _update_evaluation(
            ctx,
            validated,
            linked,
            row_number=row_number,
            reason=(
                f"Matches existing source record and updates company #{linked.id}"
            ),
            match_type="source_record",
            duplicate_matches=[],
        )

    raw_db_matches = find_duplicate_matches(
        session,
        name=validated.name or "",
        website=validated.website,
        registration_number=validated.registration_number,
        address=validated.address,
        city=validated.city,
        latitude=validated.latitude,
        longitude=validated.longitude,
        phones=validated.phones,
        emails=validated.emails,
        limit=5,
    )
    db_matches = _relevant_matches(
        [
            match
            for match in raw_db_matches
            if match.company.id not in ctx.created_company_ids
        ]
    )
    probe_matches = _relevant_matches(
        find_duplicate_matches_against_probes(
            ctx.probes,
            name=validated.name or "",
            website=validated.website,
            registration_number=validated.registration_number,
            address=validated.address,
            latitude=validated.latitude,
            longitude=validated.longitude,
            phones=validated.phones,
            emails=validated.emails,
            limit=5,
        )
    )

    if ctx.mode == ImportMode.CREATE_OR_MERGE.value:
        probe_auto = [match for match in probe_matches if match.auto_merge]
        if probe_auto:
            best = probe_auto[0]
            probe = best.company
            assert isinstance(probe, DuplicateProbe)
            return _skip_evaluation(
                ctx,
                validated,
                row_number=row_number,
                reason=f"Duplicate of row {probe.row_number} in the same file",
                match_type="within_file_duplicate",
                duplicate_matches=_serialize_duplicates(probe_matches),
                duplicate_row_number=probe.row_number,
            )

        db_auto = [match for match in db_matches if match.auto_merge]
        if db_auto:
            best = db_auto[0]
            target = _load_company(session, best.company.id)
            if target is None:
                db_auto = []
            elif _is_protected(target):
                return _skip_evaluation(
                    ctx,
                    validated,
                    row_number=row_number,
                    reason=(
                        f"Matched company #{target.id} is marked '{target.verification_status}' "
                        "and is protected from automatic updates"
                    ),
                    matched_company=target,
                    match_type="duplicate",
                    duplicate_matches=_serialize_duplicates(db_matches),
                )
            else:
                return _update_evaluation(
                    ctx,
                    validated,
                    target,
                    row_number=row_number,
                    reason=(
                        f"Matches existing company #{target.id} by duplicate detection "
                        f"({best.match_type}, score {best.score:.2f})"
                    ),
                    match_type="duplicate",
                    duplicate_matches=_serialize_duplicates(db_matches),
                )

    # ------------------------------------------------------------------
    # Create path (mode create_only always lands here).
    # ------------------------------------------------------------------
    duplicates: list[dict[str, Any]] = _serialize_duplicates(db_matches)
    duplicates.extend(_serialize_duplicates(probe_matches))
    all_matches = list(db_matches) + list(probe_matches)
    warnings: list[str] = []
    _extend_unique(warnings, list(validated.warnings))

    if (
        validated.category is None
        and validated.effective_category == CompanyCategory.UNCERTAIN.value
    ):
        _extend_unique(
            warnings,
            [
                "Category classification is uncertain; record will be flagged for manual review"
            ],
        )

    create_only = ctx.mode == ImportMode.CREATE_ONLY.value
    if linked is not None and create_only:
        linked_entry = {
            "company_id": linked.id,
            "row_number": None,
            "name": linked.name,
            "score": 1.0,
            "auto_merge": True,
            "match_type": "source_record",
            "reasons": [
                {
                    "type": "source_record_id",
                    "weight": 1.0,
                    "detail": f"Same import source record {validated.source_record_id}",
                }
            ],
            "source": "database",
        }
        duplicates = [
            item for item in duplicates if item.get("company_id") != linked.id
        ]
        duplicates.insert(0, linked_entry)
        all_matches = [
            match
            for match in all_matches
            if isinstance(match.company, DuplicateProbe)
            or match.company.id != linked.id
        ]
        linked_reasons = list(linked_entry["reasons"])
        all_matches.insert(
            0,
            DuplicateMatch(
                company=linked,
                score=1.0,
                auto_merge=True,
                match_type="source_record",
                reasons=linked_reasons,
            ),
        )

    for match in all_matches:
        _extend_unique(warnings, [_duplicate_warning(match, create_only=create_only)])

    has_auto = any(match.auto_merge for match in all_matches)
    if duplicates:
        if create_only:
            reason = (
                "Duplicate detected; created as a new record because create_only mode is active"
            )
        elif has_auto:
            reason = "Duplicate detected; row will be created and flagged for review"
        else:
            reason = "Possible duplicate detected; row will be created and flagged for review"
    else:
        reason = None

    return RowEvaluation(
        row_number=row_number,
        action=ImportRowAction.CREATE.value,
        validated=validated,
        name=validated.name,
        reason=reason,
        duplicate_matches=duplicates,
        errors=[],
        warnings=warnings,
        missing_fields=validated.missing_fields(),
        linked_company_id=linked.id if linked is not None else None,
    )


def _row_to_dict(ev: RowEvaluation) -> dict[str, Any]:
    return {
        "row_number": ev.row_number,
        "action": ev.action,
        "name": ev.name,
        "reason": ev.reason,
        "matched_company_id": ev.matched_company_id,
        "matched_company_name": ev.matched_company_name,
        "match_type": ev.match_type,
        "duplicate_row_number": ev.duplicate_row_number,
        "duplicate_matches": ev.duplicate_matches,
        "errors": ev.errors,
        "warnings": ev.warnings,
        "missing_fields": ev.missing_fields,
        "changes": ev.changes,
        "contacts_to_add": ev.contacts_to_add,
        "source_record_id": ev.validated.source_record_id,
        "category": ev.validated.effective_category,
    }


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {
        "total_rows": len(rows),
        "create_count": 0,
        "update_count": 0,
        "skip_count": 0,
        "invalid_count": 0,
        "failed_count": 0,
        "duplicate_count": 0,
        "warning_count": 0,
    }
    missing_totals = {field_name: 0 for field_name in KEY_MISSING_FIELDS}
    rows_with_missing = 0
    duplicate_rows = 0
    warning_rows = 0
    for row in rows:
        action = row.get("action")
        if action == ImportRowAction.CREATE.value:
            counts["create_count"] += 1
        elif action == ImportRowAction.UPDATE.value:
            counts["update_count"] += 1
        elif action == ImportRowAction.SKIP.value:
            counts["skip_count"] += 1
        elif action == ImportRowAction.INVALID.value:
            counts["invalid_count"] += 1
        elif action == ImportRowAction.FAILED.value:
            counts["failed_count"] += 1
        missing_fields = row.get("missing_fields") or []
        if missing_fields:
            rows_with_missing += 1
        for field_name in missing_fields:
            if field_name in missing_totals:
                missing_totals[field_name] += 1
        if row.get("duplicate_matches"):
            duplicate_rows += 1
        if row.get("warnings"):
            warning_rows += 1
    counts["duplicate_count"] = duplicate_rows
    counts["warning_count"] = warning_rows
    counts["missing_fields"] = missing_totals
    counts["rows_with_missing_fields"] = rows_with_missing
    return counts


def _apply_summary(batch: ImportBatch, summary: dict[str, Any]) -> None:
    batch.row_count = int(summary.get("total_rows") or 0)
    batch.create_count = int(summary.get("create_count") or 0)
    batch.update_count = int(summary.get("update_count") or 0)
    batch.skip_count = int(summary.get("skip_count") or 0)
    batch.invalid_count = int(summary.get("invalid_count") or 0)
    batch.failed_count = int(summary.get("failed_count") or 0)
    batch.duplicate_count = int(summary.get("duplicate_count") or 0)
    batch.warning_count = int(summary.get("warning_count") or 0)


def _evaluate_preview(
    session: Session, batch: ImportBatch
) -> dict[str, Any]:
    source = _get_import_source(session)
    mode = _validate_mode(batch.mode)
    mapping = validate_mapping(batch.mapping or {}, list(batch.columns or []))
    columns = list(batch.columns or [])
    meta = _mapping_warnings(mapping, columns)
    ctx = EvalContext(session=session, source=source, mode=mode)
    rows_out: list[dict[str, Any]] = []
    raw_rows = list(batch.raw_rows or [])
    for row_number, raw_row in enumerate(raw_rows, start=1):
        ev = _evaluate_row(
            ctx,
            raw_row if isinstance(raw_row, dict) else {},
            row_number,
            mapping,
            file_sha256=batch.file_sha256,
        )
        rows_out.append(_row_to_dict(ev))
        if ev.action == ImportRowAction.CREATE.value:
            ctx.probes.append(
                _probe_from_validated(ev.validated, row_number, -row_number)
            )
    summary = _summarize_rows(rows_out)
    preview = {
        "mode": mode,
        "summary": summary,
        "missing_fields": summary["missing_fields"],
        "rows": rows_out,
        **meta,
    }
    _apply_summary(batch, summary)
    return preview


def _get_batch(session: Session, batch_id: int) -> ImportBatch:
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise NotFoundError(f"Import batch {batch_id} not found")
    return batch


def _batch_detail(batch: ImportBatch) -> ImportBatchDetail:
    return ImportBatchDetail.model_validate(batch)


def create_preview(
    session: Session,
    *,
    filename: str | None,
    data: bytes,
    mapping_text: str | None = None,
    mode: str | None = None,
) -> ImportBatchDetail:
    parsed = parse_import_file(filename, data)
    selected_mode = _validate_mode(mode)
    mapping = parse_mapping_text(mapping_text, parsed.columns)
    safe_name = (Path(filename or "upload").name or "upload")[:255]
    sha256 = hashlib.sha256(data).hexdigest()
    batch = ImportBatch(
        filename=safe_name,
        format=parsed.format,
        file_size=len(data),
        file_sha256=sha256,
        mode=selected_mode,
        status=ImportBatchStatus.PREVIEWED.value,
        columns=parsed.columns,
        mapping=mapping,
        raw_rows=parsed.rows,
    )
    session.add(batch)
    session.flush()
    preview = _evaluate_preview(session, batch)
    batch.preview = preview
    session.commit()
    session.refresh(batch)
    return _batch_detail(batch)


def update_import_preview(
    session: Session, batch_id: int, payload: ImportBatchUpdate
) -> ImportBatchDetail:
    batch = _get_batch(session, batch_id)
    if batch.status == ImportBatchStatus.COMMITTED.value:
        raise ConflictError(
            "This import batch has already been committed and can no longer be changed",
            details={"batch_id": batch.id, "status": batch.status},
        )
    columns = list(batch.columns or [])
    if payload.mode is not None:
        batch.mode = _validate_mode(payload.mode)
    if payload.mapping is not None:
        batch.mapping = parse_mapping_payload(payload.mapping, columns)
    preview = _evaluate_preview(session, batch)
    batch.preview = preview
    session.commit()
    session.refresh(batch)
    return _batch_detail(batch)


def list_imports(
    session: Session,
    *,
    page: int = 1,
    page_size: int = IMPORT_PAGE_SIZE,
    status: str | None = None,
) -> Page[ImportBatchSummary]:
    statuses = {item.value for item in ImportBatchStatus}
    conditions = []
    if status is not None:
        value = status.strip().lower()
        if value not in statuses:
            raise ValidationError(
                f"Unknown import status '{status}'. Allowed: {', '.join(sorted(statuses))}",
                details={"status": status, "allowed": sorted(statuses)},
            )
        conditions.append(ImportBatch.status == value)
    page = max(1, int(page or 1))
    size = max(1, min(int(page_size or IMPORT_PAGE_SIZE), 200))
    total = int(
        session.scalar(
            select(func.count()).select_from(ImportBatch).where(*conditions)
        )
        or 0
    )
    batches = list(
        session.scalars(
            select(ImportBatch)
            .where(*conditions)
            .order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        ).all()
    )
    pages = max(1, (total + size - 1) // size) if total else 1
    return Page[ImportBatchSummary](
        items=[ImportBatchSummary.model_validate(batch) for batch in batches],
        total=total,
        page=page,
        page_size=size,
        pages=pages,
    )


def get_import_detail(session: Session, batch_id: int) -> ImportBatchDetail:
    return _batch_detail(_get_batch(session, batch_id))


def _safe_error(exc: Exception) -> str:
    message = str(exc).strip()
    if not message:
        message = exc.__class__.__name__
    return f"Unexpected error: {message}"[:500]


def _flag_source_duplicate(
    session: Session, new_company_id: int, linked_company_id: int, source_record_id: str
) -> None:
    new_company = session.get(Company, new_company_id)
    if new_company is None:
        return
    flag_duplicate_candidate(
        session,
        new_company_id,
        linked_company_id,
        1.0,
        [
            {
                "type": "source_record_id",
                "weight": 1.0,
                "detail": f"Same import source record {source_record_id}",
            }
        ],
    )
    if not new_company.needs_review:
        new_company.needs_review = True
        new_company.review_reason = (
            f"Possible duplicate of company #{linked_company_id}: "
            "same import source record was already imported"
        )
    elif (
        new_company.review_reason
        and f"#{linked_company_id}" not in new_company.review_reason
        and "same import source record" not in new_company.review_reason
    ):
        new_company.review_reason = (
            f"{new_company.review_reason}; "
            f"duplicate source record of company #{linked_company_id}"
        )
    session.commit()


def commit_import(session: Session, batch_id: int) -> ImportBatchDetail:
    batch = _get_batch(session, batch_id)
    if batch.status == ImportBatchStatus.COMMITTED.value:
        return _batch_detail(batch)

    batch_pk = batch.id
    filename = batch.filename
    file_sha256 = batch.file_sha256
    columns = list(batch.columns or [])
    mapping = validate_mapping(batch.mapping or {}, columns)
    mode = _validate_mode(batch.mode)
    raw_rows = list(batch.raw_rows or [])
    source = _get_import_source(session)
    meta = _mapping_warnings(mapping, columns)
    if meta["required_fields_unmapped"]:
        raise ValidationError(
            "Required fields are not mapped: "
            + ", ".join(meta["required_fields_unmapped"]),
            details={"required_fields_unmapped": meta["required_fields_unmapped"]},
        )
    session.commit()

    ctx = EvalContext(session=session, source=source, mode=mode)
    rows_out: list[dict[str, Any]] = []
    created_ids: list[int] = []
    updated_ids: list[int] = []

    for row_number, raw_row in enumerate(raw_rows, start=1):
        raw_dict = raw_row if isinstance(raw_row, dict) else {}
        try:
            ev = _evaluate_row(
                ctx,
                raw_dict,
                row_number,
                mapping,
                file_sha256=file_sha256,
            )
        except Exception as exc:  # noqa: BLE001 - isolate per-row failures
            logger.exception("Import row %s evaluation failed", row_number)
            session.rollback()
            ctx.source = _get_import_source(session)
            rows_out.append(
                {
                    "row_number": row_number,
                    "action": ImportRowAction.FAILED.value,
                    "name": None,
                    "reason": "Row evaluation failed",
                    "matched_company_id": None,
                    "matched_company_name": None,
                    "match_type": None,
                    "duplicate_row_number": None,
                    "duplicate_matches": [],
                    "errors": [{"field": "row", "message": _safe_error(exc)}],
                    "warnings": [],
                    "missing_fields": [],
                    "changes": [],
                    "contacts_to_add": [],
                    "source_record_id": None,
                    "category": None,
                    "company_id": None,
                }
            )
            continue

        row_dict = _row_to_dict(ev)
        row_dict["company_id"] = None

        if ev.action == ImportRowAction.INVALID.value:
            rows_out.append(row_dict)
            continue

        if ev.action == ImportRowAction.SKIP.value:
            rows_out.append(row_dict)
            continue

        if ev.action == ImportRowAction.UPDATE.value:
            assert ev.company is not None and ev.plan is not None
            try:
                company_id = apply_update_plan(
                    session,
                    ctx.source,
                    ev.company,
                    ev.plan,
                    ev.validated,
                    batch_id=batch_pk,
                    filename=filename,
                    row_number=row_number,
                )
                updated_ids.append(company_id)
                row_dict["company_id"] = company_id
            except Exception as exc:  # noqa: BLE001 - isolate per-row failures
                logger.exception("Import row %s update failed", row_number)
                session.rollback()
                ctx.source = _get_import_source(session)
                row_dict["action"] = ImportRowAction.FAILED.value
                row_dict["reason"] = "Row update failed"
                row_dict["errors"] = list(ev.errors) + [
                    {"field": "row", "message": _safe_error(exc)}
                ]
                row_dict["company_id"] = None
            rows_out.append(row_dict)
            continue

        if ev.action == ImportRowAction.CREATE.value:
            try:
                company_id = apply_create_row(
                    session,
                    ctx.source,
                    ev.validated,
                    batch_id=batch_pk,
                    filename=filename,
                    row_number=row_number,
                )
                if ev.linked_company_id is not None:
                    _flag_source_duplicate(
                        session,
                        company_id,
                        ev.linked_company_id,
                        ev.validated.source_record_id,
                    )
                ctx.created_company_ids.add(company_id)
                ctx.probes.append(
                    _probe_from_validated(ev.validated, row_number, company_id)
                )
                created_ids.append(company_id)
                row_dict["company_id"] = company_id
            except Exception as exc:  # noqa: BLE001 - isolate per-row failures
                logger.exception("Import row %s create failed", row_number)
                session.rollback()
                ctx.source = _get_import_source(session)
                row_dict["action"] = ImportRowAction.FAILED.value
                row_dict["reason"] = "Row create failed"
                row_dict["errors"] = list(ev.errors) + [
                    {"field": "row", "message": _safe_error(exc)}
                ]
                row_dict["company_id"] = None
            rows_out.append(row_dict)
            continue

    summary = _summarize_rows(rows_out)
    committed_at = utcnow()
    result = {
        "committed_at": committed_at.isoformat(),
        "mode": mode,
        "summary": summary,
        "missing_fields": summary["missing_fields"],
        "rows": rows_out,
        "created_company_ids": created_ids,
        "updated_company_ids": updated_ids,
    }

    batch = session.get(ImportBatch, batch_pk)
    assert batch is not None
    batch.status = ImportBatchStatus.COMMITTED.value
    batch.committed_at = committed_at
    batch.result = result
    batch.error_message = (
        f"{summary['failed_count']} row(s) failed during commit; download the error report"
        if summary["failed_count"]
        else None
    )
    _apply_summary(batch, summary)
    session.commit()
    session.refresh(batch)
    return _batch_detail(batch)


def _report_rows(batch: ImportBatch) -> list[dict[str, Any]]:
    if batch.status == ImportBatchStatus.COMMITTED.value and isinstance(batch.result, dict):
        rows = batch.result.get("rows")
        if isinstance(rows, list):
            return rows
    if isinstance(batch.preview, dict):
        rows = batch.preview.get("rows")
        if isinstance(rows, list):
            return rows
    return []


def _row_included(row: dict[str, Any], include_warnings: bool) -> bool:
    if row.get("errors"):
        return True
    if row.get("action") in {
        ImportRowAction.SKIP.value,
        ImportRowAction.INVALID.value,
        ImportRowAction.FAILED.value,
    }:
        return True
    if include_warnings and row.get("warnings"):
        return True
    return False


def get_import_errors(
    session: Session, batch_id: int, *, include_warnings: bool = True
) -> ImportErrorsResponse:
    batch = _get_batch(session, batch_id)
    raw_rows = list(batch.raw_rows or [])
    rows_source = _report_rows(batch)
    items: list[ImportRowIssue] = []
    for row in rows_source:
        if not _row_included(row, include_warnings):
            continue
        row_number = int(row.get("row_number") or 0)
        raw = (
            raw_rows[row_number - 1]
            if 0 < row_number <= len(raw_rows) and isinstance(raw_rows[row_number - 1], dict)
            else {}
        )
        items.append(
            ImportRowIssue(
                row_number=row_number,
                action=str(row.get("action") or ""),
                name=row.get("name"),
                reason=row.get("reason"),
                matched_company_id=row.get("matched_company_id"),
                errors=list(row.get("errors") or []),
                warnings=list(row.get("warnings") or []),
                missing_fields=list(row.get("missing_fields") or []),
                raw=dict(raw),
            )
        )
    return ImportErrorsResponse(
        batch_id=batch.id,
        filename=batch.filename,
        status=batch.status,
        include_warnings=include_warnings,
        total_rows=int(batch.row_count or len(raw_rows)),
        item_count=len(items),
        items=items,
    )


def build_errors_csv(
    session: Session, batch_id: int, *, include_warnings: bool = True
) -> tuple[bytes, str, int]:
    batch = _get_batch(session, batch_id)
    columns = list(batch.columns or [])
    payload = get_import_errors(session, batch_id, include_warnings=include_warnings)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(CSV_FIXED_COLUMNS + columns)
    for item in payload.items:
        raw = item.raw or {}
        writer.writerow(
            [
                item.row_number,
                item.action,
                item.name or "",
                item.reason or "",
                item.matched_company_id if item.matched_company_id is not None else "",
                "; ".join(
                    f"{error.get('field', 'row')}: {error.get('message', '')}"
                    for error in item.errors
                ),
                " | ".join(item.warnings),
                ", ".join(item.missing_fields),
                *[raw.get(column, "") for column in columns],
            ]
        )
    content = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return content, f"import-{batch.id}-errors.csv", payload.item_count


def import_target_fields() -> list[str]:
    return list(TARGET_FIELDS)
