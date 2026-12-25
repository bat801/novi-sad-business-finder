"""Column mapping and strict row validation for imports."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.models.enums import CATEGORY_LABELS, CompanyCategory, LocationAccuracy
from app.services.classification import classify
from app.services.normalization import (
    clean_text,
    extract_domain,
    fold_text,
    normalize_company_name,
    normalize_contact,
    normalize_email,
    normalize_phone,
    normalize_registration_number,
    normalize_tax_number,
    normalize_website,
)
from app.services.import_parsing import cell_to_text

TARGET_FIELDS = [
    "name",
    "category",
    "description",
    "website",
    "address",
    "city",
    "registration_number",
    "tax_number",
    "latitude",
    "longitude",
    "location_accuracy",
    "email",
    "emails",
    "phone",
    "phones",
    "linkedin",
    "facebook",
    "instagram",
    "source_url",
    "source_record_id",
]

KEY_MISSING_FIELDS = ["website", "email", "phone", "address", "coordinates"]
LOCATION_ACCURACY_VALUES = [item.value for item in LocationAccuracy]

# Normalized header aliases for automatic mapping. Header and alias are both
# reduced with ``fold_text`` + non-alphanumeric stripping before comparison.
AUTO_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("name", "company", "companyname", "businessname", "firm", "naziv", "ime", "poslovnoime"),
    "category": ("category", "kategorija", "industry", "sector", "delatnost", "branch", "type"),
    "description": ("description", "opis", "about", "notes", "note", "details"),
    "website": ("website", "web", "url", "site", "homepage", "webpage", "weburl", "www", "companywebsite"),
    "address": ("address", "adresa", "street", "ulica", "location", "fulladdress"),
    "city": ("city", "grad", "town", "mesto"),
    "registration_number": (
        "registrationnumber",
        "registrationno",
        "regno",
        "regnumber",
        "maticnibroj",
        "registration",
        "companynumber",
        "businessnumber",
    ),
    "tax_number": (
        "taxnumber",
        "taxno",
        "taxid",
        "pib",
        "tin",
        "vat",
        "vatnumber",
        "pdv",
        "poreskibroj",
    ),
    "latitude": ("latitude", "lat", "latdeg", "gpslat", "sirina", "y"),
    "longitude": ("longitude", "lng", "lon", "long", "lngdeg", "gpslon", "duzina", "x"),
    "location_accuracy": ("locationaccuracy", "accuracy", "geolocationaccuracy", "precision"),
    "email": ("email", "emailaddress", "mail", "contactemail", "primaryemail", "eposta"),
    "emails": ("emails", "emailaddresses", "additionalemails", "allemails", "otheremails"),
    "phone": ("phone", "tel", "telephone", "phonenumber", "mobile", "contactphone", "primaryphone", "telefon", "mob"),
    "phones": ("phones", "phonenumbers", "additionalphones", "allphones", "otherphones"),
    "linkedin": ("linkedin", "linkedinurl", "linkedinprofile", "linkedinurlprofile"),
    "facebook": ("facebook", "facebookurl", "facebookprofile", "fb", "fburl"),
    "instagram": ("instagram", "instagramurl", "instagramprofile", "ig"),
    "source_url": ("sourceurl", "source", "sourcelink", "listingurl", "recordurl", "referenceurl", "profileurl"),
    "source_record_id": ("sourcerecordid", "sourcerecord", "recordid", "externalid", "sourceid", "id"),
}

_CATEGORY_ALIASES: dict[str, set[str]] = {
    CompanyCategory.IT.value: {
        "it",
        "it services",
        "it service",
        "it company",
        "it companies",
        "information technology",
        "information technologies",
        "software",
        "software development",
        "tech",
        "technology",
        "technologies",
        "informacione tehnologije",
        "it usluge",
        "it industrija",
        "racunarstvo",
    },
    CompanyCategory.LOGISTICS.value: {
        "logistics",
        "logistic",
        "transport",
        "transportation",
        "transportation logistics",
        "transportation and logistics",
        "transport and logistics",
        "transport logistics",
        "logistics and transport",
        "logistika",
        "transport i logistika",
        "logistika i transport",
        "prevoz",
        "prevoz robe",
        "freight",
        "cargo",
        "spedicija",
        "skladiste",
    },
    CompanyCategory.OTHER.value: {
        "other",
        "ostalo",
        "non target",
        "non target business",
        "outside target",
        "other category",
        "other business",
    },
    CompanyCategory.UNCERTAIN.value: {
        "uncertain",
        "unknown",
        "n a",
        "na",
        "not applicable",
        "neznano",
        "nije odredjeno",
        "neodredjeno",
        "nepoznato",
        "neodredeno",
        "unclassified",
    },
}


def normalize_header(value: str) -> str:
    folded = fold_text(value or "")
    return re.sub(r"[^a-z0-9]+", "", folded)


def _build_alias_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for field_name, aliases in AUTO_ALIASES.items():
        for alias in aliases:
            lookup.setdefault(normalize_header(alias), field_name)
    return lookup


def auto_detect_mapping(columns: list[str]) -> dict[str, str | None]:
    lookup = _build_alias_lookup()
    normalized_to_column: dict[str, str] = {}
    for column in columns:
        key = normalize_header(column)
        if key and key not in normalized_to_column:
            normalized_to_column[key] = column
    mapping: dict[str, str | None] = {field_name: None for field_name in TARGET_FIELDS}
    used_columns: set[str] = set()
    for column in columns:
        field_name = lookup.get(normalize_header(column))
        if field_name and mapping[field_name] is None and column not in used_columns:
            mapping[field_name] = column
            used_columns.add(column)
    return mapping


def validate_mapping(
    mapping: Any, columns: list[str]
) -> dict[str, str | None]:
    if not isinstance(mapping, dict):
        raise ValidationError("Mapping must be an object of target field -> source column")
    column_set = set(columns)
    normalized: dict[str, str | None] = {field_name: None for field_name in TARGET_FIELDS}
    used_by: dict[str, str] = {}
    for raw_field, raw_column in mapping.items():
        if not isinstance(raw_field, str) or raw_field not in normalized:
            raise ValidationError(
                f"Unknown mapping field: {raw_field}",
                details={"field": str(raw_field), "allowed": TARGET_FIELDS},
            )
        if raw_column is None or (isinstance(raw_column, str) and not raw_column.strip()):
            normalized[raw_field] = None
            continue
        if not isinstance(raw_column, str):
            raise ValidationError(
                f"Mapping for field '{raw_field}' must be a column name or null",
                details={"field": raw_field},
            )
        column = raw_column.strip()
        if column not in column_set:
            raise ValidationError(
                f"Mapped column '{column}' for field '{raw_field}' does not exist in the file",
                details={"field": raw_field, "column": column, "columns": columns},
            )
        if column in used_by and used_by[column] != raw_field:
            raise ValidationError(
                f"Column '{column}' is mapped to more than one field: "
                f"{used_by[column]}, {raw_field}",
                details={"column": column, "fields": [used_by[column], raw_field]},
            )
        used_by[column] = raw_field
        normalized[raw_field] = column
    return normalized


def _category_key(raw: str) -> str:
    folded = fold_text(raw).replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def normalize_category(raw: str) -> str | None:
    key = _category_key(raw)
    if not key:
        return None
    if key in _CATEGORY_ALIASES[CompanyCategory.IT.value]:
        return CompanyCategory.IT.value
    if key in _CATEGORY_ALIASES[CompanyCategory.LOGISTICS.value]:
        return CompanyCategory.LOGISTICS.value
    if key in _CATEGORY_ALIASES[CompanyCategory.OTHER.value]:
        return CompanyCategory.OTHER.value
    if key in _CATEGORY_ALIASES[CompanyCategory.UNCERTAIN.value]:
        return CompanyCategory.UNCERTAIN.value
    for value, label in CATEGORY_LABELS.items():
        if key == _category_key(label):
            return value
    return None


@dataclass
class ImportContact:
    contact_type: str
    value: str
    normalized_value: str

    def as_dict(self) -> dict[str, str]:
        return {
            "contact_type": self.contact_type,
            "value": self.value,
            "normalized_value": self.normalized_value,
        }


@dataclass
class ValidatedRow:
    row_number: int
    source_record_id: str
    display_name: str | None = None
    name: str | None = None
    normalized_name: str | None = None
    category: str | None = None
    description: str | None = None
    website: str | None = None
    website_domain: str | None = None
    address: str | None = None
    city: str | None = None
    registration_number: str | None = None
    tax_number: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_accuracy: str = LocationAccuracy.UNKNOWN.value
    source_url: str | None = None
    contacts: list[ImportContact] = field(default_factory=list)
    provided: set[str] = field(default_factory=set)
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    effective_category: str | None = None
    classification_confidence: float | None = None
    classification_source: str | None = None
    auto_classified: bool = False

    @property
    def emails(self) -> list[str]:
        return [item.normalized_value for item in self.contacts if item.contact_type == "email"]

    @property
    def phones(self) -> list[str]:
        return [item.normalized_value for item in self.contacts if item.contact_type == "phone"]

    def missing_fields(self) -> list[str]:
        missing: list[str] = []
        if not self.website:
            missing.append("website")
        if not self.emails:
            missing.append("email")
        if not self.phones:
            missing.append("phone")
        if not self.address:
            missing.append("address")
        if self.latitude is None or self.longitude is None:
            missing.append("coordinates")
        return missing


def _parse_float(raw: str) -> float | None:
    value = raw.strip()
    if not value:
        return None
    if "," in value and "." not in value:
        value = value.replace(",", ".")
    try:
        number = float(value)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return number


def _split_values(raw: str, pattern: str) -> list[str]:
    return [part.strip() for part in re.split(pattern, raw) if part.strip()]


def validate_import_row(
    raw_row: dict[str, Any],
    mapping: dict[str, str | None],
    row_number: int,
    *,
    file_sha256: str,
) -> ValidatedRow:
    settings = get_settings()
    validated = ValidatedRow(row_number=row_number, source_record_id="")

    def get(field_name: str) -> str | None:
        column = mapping.get(field_name)
        if not column:
            return None
        value = raw_row.get(column)
        if value is None:
            return None
        text = cell_to_text(value).strip()
        return text or None

    def add_error(field_name: str, message: str) -> None:
        validated.errors.append({"field": field_name, "message": message})

    # Name -----------------------------------------------------------------
    if not mapping.get("name"):
        add_error("name", "Required field 'name' is not mapped to a column")
    else:
        raw_name = get("name")
        if raw_name is not None:
            validated.provided.add("name")
            cleaned = clean_text(raw_name, multiline=False)
            validated.display_name = cleaned or raw_name[:500]
            if not cleaned:
                add_error("name", "Company name is required")
            elif len(cleaned) > 500:
                add_error("name", "Company name must be at most 500 characters")
            else:
                validated.name = cleaned
                validated.normalized_name = normalize_company_name(cleaned) or fold_text(cleaned)
        if validated.name is None and not any(e["field"] == "name" for e in validated.errors):
            add_error("name", "Company name is required")

    # Category -------------------------------------------------------------
    raw_category = get("category")
    if raw_category is not None:
        validated.provided.add("category")
        category = normalize_category(raw_category)
        if category is None:
            add_error(
                "category",
                f"Unknown category '{raw_category}'. Allowed: it, logistics, other, uncertain",
            )
        else:
            validated.category = category

    # Description ----------------------------------------------------------
    raw_description = get("description")
    if raw_description is not None:
        validated.provided.add("description")
        description = clean_text(raw_description, multiline=True)
        if description and len(description) > 10000:
            add_error("description", "Description must be at most 10000 characters")
        else:
            validated.description = description

    # Website --------------------------------------------------------------
    raw_website = get("website")
    if raw_website is not None:
        validated.provided.add("website")
        website = normalize_website(raw_website)
        if website is None:
            add_error("website", "Website must be a valid http(s) URL")
        elif len(website) > 1000:
            add_error("website", "Website URL must be at most 1000 characters")
        else:
            validated.website = website
            validated.website_domain = extract_domain(website)

    # Address / city -------------------------------------------------------
    raw_address = get("address")
    if raw_address is not None:
        validated.provided.add("address")
        address = clean_text(raw_address, multiline=False)
        if address and len(address) > 1000:
            add_error("address", "Address must be at most 1000 characters")
        else:
            validated.address = address

    raw_city = get("city")
    if raw_city is not None:
        validated.provided.add("city")
        city = clean_text(raw_city, multiline=False)
        if city and len(city) > 200:
            add_error("city", "City must be at most 200 characters")
        else:
            validated.city = city

    # Registry numbers -----------------------------------------------------
    raw_registration = get("registration_number")
    if raw_registration is not None:
        validated.provided.add("registration_number")
        registration = normalize_registration_number(raw_registration)
        if registration is None:
            add_error(
                "registration_number",
                "Registration number must contain at least 5 digits",
            )
        elif len(registration) > 64:
            add_error("registration_number", "Registration number must be at most 64 characters")
        else:
            validated.registration_number = registration

    raw_tax = get("tax_number")
    if raw_tax is not None:
        validated.provided.add("tax_number")
        cleaned_tax = clean_text(raw_tax, multiline=False) or raw_tax
        if len(cleaned_tax) > 64:
            add_error("tax_number", "Tax number must be at most 64 characters")
        else:
            validated.tax_number = normalize_tax_number(cleaned_tax)

    # Coordinates ----------------------------------------------------------
    raw_lat = get("latitude")
    raw_lon = get("longitude")
    lat = lon = None
    coord_errors = False
    if raw_lat is not None:
        validated.provided.add("latitude")
        lat = _parse_float(raw_lat)
        if lat is None:
            add_error("latitude", "Latitude must be a valid number")
            coord_errors = True
        elif not (-90 <= lat <= 90):
            add_error("latitude", "Latitude must be between -90 and 90")
            coord_errors = True
            lat = None
    if raw_lon is not None:
        validated.provided.add("longitude")
        lon = _parse_float(raw_lon)
        if lon is None:
            add_error("longitude", "Longitude must be a valid number")
            coord_errors = True
        elif not (-180 <= lon <= 180):
            add_error("longitude", "Longitude must be between -180 and 180")
            coord_errors = True
            lon = None
    if not coord_errors:
        if lat is not None and lon is None:
            add_error("latitude", "Both latitude and longitude must be provided together")
            coord_errors = True
            lat = None
        elif lon is not None and lat is None:
            add_error("longitude", "Both latitude and longitude must be provided together")
            coord_errors = True
            lon = None
    if not coord_errors and lat is not None and lon is not None:
        validated.latitude = lat
        validated.longitude = lon

    raw_accuracy = get("location_accuracy")
    accuracy_value: str | None = None
    accuracy_error = False
    if raw_accuracy is not None:
        validated.provided.add("location_accuracy")
        accuracy_value = raw_accuracy.strip().lower()
        if accuracy_value not in LOCATION_ACCURACY_VALUES:
            add_error(
                "location_accuracy",
                f"Unknown location accuracy '{raw_accuracy}'. Allowed: "
                f"{', '.join(LOCATION_ACCURACY_VALUES)}",
            )
            accuracy_error = True
    if not accuracy_error:
        if validated.latitude is not None and validated.longitude is not None:
            validated.location_accuracy = (
                accuracy_value or LocationAccuracy.APPROXIMATE.value
            )
        else:
            validated.location_accuracy = LocationAccuracy.UNKNOWN.value
            if accuracy_value:
                validated.warnings.append(
                    "location_accuracy ignored because coordinates are missing"
                )

    # Emails ---------------------------------------------------------------
    emails: list[str] = []
    for field_name in ("email", "emails"):
        raw_value = get(field_name)
        if raw_value is None:
            continue
        validated.provided.add(field_name)
        for token in _split_values(raw_value, r"[;,\n\r]+"):
            normalized = normalize_email(token)
            if normalized is None:
                add_error(field_name, f"Invalid email address: {token}")
                continue
            if len(emails) >= 50:
                add_error(field_name, "Too many email addresses (maximum 50)")
                break
            if normalized not in emails:
                emails.append(normalized)

    # Phones ---------------------------------------------------------------
    phones: list[str] = []
    for field_name in ("phone", "phones"):
        raw_value = get(field_name)
        if raw_value is None:
            continue
        validated.provided.add(field_name)
        for token in _split_values(raw_value, r"[;\n\r]+"):
            normalized = normalize_phone(token)
            if normalized is None:
                add_error(field_name, f"Invalid phone number: {token}")
                continue
            if len(phones) >= 50:
                add_error(field_name, "Too many phone numbers (maximum 50)")
                break
            if normalized not in phones:
                phones.append(normalized)

    for email in emails:
        validated.contacts.append(ImportContact("email", email, email))
    for phone in phones:
        validated.contacts.append(ImportContact("phone", phone, phone))

    # Social profiles ------------------------------------------------------
    for field_name, label in (
        ("linkedin", "LinkedIn"),
        ("facebook", "Facebook"),
        ("instagram", "Instagram"),
    ):
        raw_value = get(field_name)
        if raw_value is None:
            continue
        validated.provided.add(field_name)
        display = clean_text(raw_value, multiline=False)
        if display and len(display) > 1000:
            add_error(field_name, f"{label} profile must be at most 1000 characters")
            continue
        normalized = normalize_contact(field_name, display)
        if normalized is None:
            add_error(field_name, f"Invalid {label} profile value")
            continue
        contact_value, contact_normalized = normalized
        validated.contacts.append(
            ImportContact(field_name, contact_value, contact_normalized)
        )

    # Provenance fields ----------------------------------------------------
    raw_source_url = get("source_url")
    if raw_source_url is not None:
        validated.provided.add("source_url")
        source_url = normalize_website(raw_source_url)
        if source_url is None:
            add_error("source_url", "source_url must be a valid http(s) URL")
        elif len(source_url) > 1000:
            add_error("source_url", "source_url must be at most 1000 characters")
        else:
            validated.source_url = source_url

    raw_record_id = get("source_record_id")
    explicit_record_id: str | None = None
    if raw_record_id is not None:
        validated.provided.add("source_record_id")
        cleaned_id = clean_text(raw_record_id, multiline=False)
        if cleaned_id and len(cleaned_id) > 255:
            add_error("source_record_id", "source_record_id must be at most 255 characters")
        else:
            explicit_record_id = cleaned_id
    validated.source_record_id = explicit_record_id or (
        f"import:{file_sha256[:16]}:row:{row_number}"
    )

    # Classification prediction / source label -----------------------------
    if validated.category is not None:
        validated.effective_category = validated.category
        validated.classification_confidence = 1.0
        validated.classification_source = "provided"
    elif validated.name:
        result = classify(name=validated.name, description=validated.description)
        validated.effective_category = result.category
        validated.classification_confidence = result.confidence
        validated.classification_source = result.source
        validated.auto_classified = True

    if validated.city is None:
        validated.city = settings.target_city
    return validated
