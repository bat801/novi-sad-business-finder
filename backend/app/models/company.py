"""Core company, contact, source and district persistence models."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography, Geometry
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.discovery import DiscoveryRunCompany
    from app.models.enrichment import WebsiteEnrichmentJob
    from app.models.quality import DuplicateCandidate, VerificationHistory


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    terms_url: Mapped[str | None] = mapped_column(String(1000))
    reliability_level: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    company_links: Mapped[list["CompanySource"]] = relationship(back_populates="source")


class District(Base):
    __tablename__ = "districts"
    __table_args__ = (
        UniqueConstraint("name", "city", name="uq_districts_name_city"),
        Index("ix_districts_boundary_gist", "geographic_boundary", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(200), nullable=False, default="Novi Sad", index=True)
    geographic_boundary: Mapped[Any | None] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False), nullable=True
    )
    boundary_source: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    companies: Mapped[list["Company"]] = relationship(back_populates="district")

    @property
    def has_boundary(self) -> bool:
        return self.geographic_boundary is not None


class Company(Base, TimestampMixin):
    __tablename__ = "companies"
    __table_args__ = (
        Index("ix_companies_location_gist", "location", postgresql_using="gist"),
        Index("ix_companies_updated_at", "updated_at"),
        Index("ix_companies_quality_score", "data_quality_score"),
        Index("ix_companies_last_discovered_at", "last_discovered_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="uncertain", index=True)
    classification_confidence: Mapped[float | None] = mapped_column(Float)
    classification_source: Mapped[str | None] = mapped_column(String(64))
    classification_signals: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    description: Mapped[str | None] = mapped_column(Text)
    registration_number: Mapped[str | None] = mapped_column(String(64), index=True)
    tax_number: Mapped[str | None] = mapped_column(String(64))

    website: Mapped[str | None] = mapped_column(String(1000))
    website_domain: Mapped[str | None] = mapped_column(String(255), index=True)
    address: Mapped[str | None] = mapped_column(String(1000))
    city: Mapped[str] = mapped_column(String(200), nullable=False, default="Novi Sad")
    district_id: Mapped[int | None] = mapped_column(
        ForeignKey("districts.id", ondelete="SET NULL"), nullable=True, index=True
    )

    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True
    )
    location_accuracy: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    location_source: Mapped[str | None] = mapped_column(String(64))
    # Geocoding provenance: the provider-normalized form of ``address`` and the
    # provider/timestamp of the last successful geocoding request.
    normalized_address: Mapped[str | None] = mapped_column(String(1000))
    geocoding_provider: Mapped[str | None] = mapped_column(String(64))
    geocoded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    discovery_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="discovered", index=True
    )
    data_quality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    data_quality_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unverified", index=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"), index=True
    )
    review_reason: Mapped[str | None] = mapped_column(Text)
    manual_fields: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    last_discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    district: Mapped[District | None] = relationship(back_populates="companies")
    contacts: Mapped[list["Contact"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", order_by="Contact.id"
    )
    sources: Mapped[list["CompanySource"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    verification_history: Mapped[list["VerificationHistory"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", order_by="VerificationHistory.checked_at.desc()"
    )
    run_links: Mapped[list["DiscoveryRunCompany"]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    enrichment_jobs: Mapped[list["WebsiteEnrichmentJob"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        order_by="WebsiteEnrichmentJob.id",
    )
    duplicate_candidates_as_company: Mapped[list["DuplicateCandidate"]] = relationship(
        foreign_keys="DuplicateCandidate.company_id", back_populates="company", cascade="all, delete-orphan"
    )
    duplicate_candidates_as_candidate: Mapped[list["DuplicateCandidate"]] = relationship(
        foreign_keys="DuplicateCandidate.candidate_company_id",
        back_populates="candidate_company",
        cascade="all, delete-orphan",
    )

    # --- Convenience read-only properties used by API schemas -----------------
    def _contacts_of_type(self, contact_type: str) -> list["Contact"]:
        return [contact for contact in self.contacts if contact.contact_type == contact_type]

    @property
    def active_contacts(self) -> list["Contact"]:
        return [c for c in self.contacts if c.verification_status != "invalid"]

    @property
    def has_email(self) -> bool:
        return any(c.contact_type == "email" for c in self.active_contacts)

    @property
    def has_phone(self) -> bool:
        return any(c.contact_type == "phone" for c in self.active_contacts)

    @property
    def has_website(self) -> bool:
        return bool(self.website) or any(c.contact_type == "website" for c in self.active_contacts)

    @property
    def email_count(self) -> int:
        return sum(1 for c in self.active_contacts if c.contact_type == "email")

    @property
    def phone_count(self) -> int:
        return sum(1 for c in self.active_contacts if c.contact_type == "phone")

    @property
    def district_name(self) -> str | None:
        return self.district.name if self.district is not None else None

    @property
    def source_count(self) -> int:
        return len({link.source_id for link in self.sources})

    def _primary_value(self, contact_type: str) -> str | None:
        contacts = [c for c in self._contacts_of_type(contact_type) if c.verification_status != "invalid"]
        if not contacts:
            return None
        primary = next((c for c in contacts if c.is_primary), contacts[0])
        return primary.value

    @property
    def primary_email(self) -> str | None:
        return self._primary_value("email")

    @property
    def primary_phone(self) -> str | None:
        return self._primary_value("phone")

    @property
    def category_label(self) -> str:
        from app.models.enums import CATEGORY_LABELS

        return CATEGORY_LABELS.get(self.category, self.category)

    @property
    def confidence_label(self) -> str:
        if self.category in {"other", "uncertain"} or not self.classification_confidence:
            return "low"
        if self.classification_confidence >= 0.75:
            return "high"
        if self.classification_confidence >= 0.5:
            return "medium"
        return "low"


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "contact_type", "normalized_value", name="uq_contacts_company_type_value"
        ),
        Index(
            "ix_contacts_company_type_status",
            "company_id",
            "contact_type",
            "verification_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contact_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    value: Mapped[str] = mapped_column(String(1000), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="discovered", index=True
    )
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_url: Mapped[str | None] = mapped_column(String(1000))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    company: Mapped[Company] = relationship(back_populates="contacts")
    source: Mapped[Source | None] = relationship()

    @property
    def source_name(self) -> str | None:
        return self.source.name if self.source is not None else None


class CompanySource(Base):
    __tablename__ = "company_sources"
    __table_args__ = (
        Index("ix_company_sources_company_source", "company_id", "source_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_record_id: Mapped[str | None] = mapped_column(String(255), index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    raw_data_reference: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    company: Mapped[Company] = relationship(back_populates="sources")
    source: Mapped[Source] = relationship(back_populates="company_links")

    @property
    def source_name(self) -> str | None:
        return self.source.name if self.source is not None else None

    @property
    def source_type(self) -> str | None:
        return self.source.source_type if self.source is not None else None

    @property
    def source_reliability(self) -> str | None:
        return self.source.reliability_level if self.source is not None else None
