"""Common source-adapter interface and normalized discovery records.

Every external data source is wrapped in a :class:`SourceAdapter` subclass.
Adapters are responsible only for fetching and structurally normalizing their
source data into :class:`DiscoveredRecord` objects. Classification,
deduplication, enrichment, persistence and source attribution are handled by
the discovery engine, so adding a new source does not duplicate that logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from app.services.classification import TextSignal

if TYPE_CHECKING:
    from app.core.config import Settings


class AdapterError(Exception):
    """Base error raised by a source adapter with a safe, user-facing message."""

    code = "adapter_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class AdapterUnavailableError(AdapterError):
    """The adapter is registered but cannot run in the current configuration."""

    code = "source_unavailable"


class AdapterFetchError(AdapterError):
    """The external source could not be fetched or returned an invalid payload."""

    code = "source_fetch_failed"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        attempts: int = 1,
        errors: list[str] | None = None,
    ) -> None:
        super().__init__(message, code=code)
        self.attempts = attempts
        self.errors = errors or []


@dataclass(frozen=True)
class DiscoveryRequest:
    """User-selected scope passed from a discovery run to every adapter."""

    target_city: str
    categories: tuple[str, ...]
    bbox: tuple[float, float, float, float] | None = None
    options: dict[str, Any] = field(default_factory=dict)
    target_country_code: str = "RS"


@dataclass
class DiscoveredContact:
    """A public contact value extracted from a source record."""

    contact_type: str
    value: str
    source_url: str | None = None
    is_primary: bool = False


@dataclass
class DiscoveredRecord:
    """Normalized candidate business returned by an adapter before persistence."""

    name: str
    description: str | None = None
    website: str | None = None
    address: str | None = None
    city: str | None = None
    registration_number: str | None = None
    tax_number: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_accuracy: str = "unknown"
    source_record_id: str | None = None
    source_url: str | None = None
    tags: dict[str, Any] = field(default_factory=dict)
    extra_texts: list[TextSignal] = field(default_factory=list)
    contacts: list[DiscoveredContact] = field(default_factory=list)
    raw_data: dict[str, Any] = field(default_factory=dict)
    # Structured source classification (for example an official activity code).
    # When set to a target category ("it" or "logistics") the engine uses it
    # instead of keyword/tag rules and records ``category_hint_reason`` as the
    # explaining signal.
    category_hint: str | None = None
    category_hint_reason: str | None = None


@dataclass
class AdapterResult:
    """Records plus transparent counters/warnings from one adapter execution."""

    records: list[DiscoveredRecord] = field(default_factory=list)
    ignored_count: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AdapterMetadata:
    """Public documentation shown in the Discovery Center and API catalog."""

    adapter_id: str
    source_name: str
    display_name: str
    source_type: str
    description: str
    what_collected: str
    origin: str
    access_requirements: str
    limitations: str
    rate_limits: str
    source_url: str | None = None
    terms_url: str | None = None
    is_available: bool = True
    availability_note: str | None = None


class SourceAdapter(ABC):
    """Interface implemented by every discovery source."""

    adapter_id: ClassVar[str]
    source_name: ClassVar[str]
    source_type: ClassVar[str]

    def is_available(self, settings: Settings) -> bool:
        """Whether this adapter can be selected for a new run right now."""
        return True

    def availability_note(self, settings: Settings) -> str | None:
        """Optional explanation shown when the adapter is unavailable."""
        return None

    @abstractmethod
    def metadata(self, settings: Settings) -> AdapterMetadata:
        """Describe what the adapter collects, where from, and its limitations."""

    @abstractmethod
    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        """Fetch and parse records for the given request.

        Implementations must raise :class:`AdapterError` (or a subclass) for
        fetch/format failures with a safe message, and must not persist data.
        """
