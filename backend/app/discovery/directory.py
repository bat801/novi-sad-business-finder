"""Public business directory adapter placeholder.

No verified public business-directory API with clear automated-access terms is
configured in this project. Rather than scrape a website (which may violate
terms), this adapter is registered for transparency, reports itself as
unavailable and documents how a real source-specific adapter would be added.
"""

from __future__ import annotations

from app.core.config import Settings
from app.discovery.base import (
    AdapterMetadata,
    AdapterResult,
    AdapterUnavailableError,
    DiscoveryRequest,
    SourceAdapter,
)
from app.models.enums import SourceType

DIRECTORY_ADAPTER_ID = "public_directory"
DIRECTORY_SOURCE_NAME = "Public business directory"
DIRECTORY_SOURCE_TYPE = SourceType.DIRECTORY.value

UNAVAILABLE_NOTE = (
    "No verified public business-directory API with clear automated-access terms is configured. "
    "The application does not scrape directories. Add a source-specific adapter for any "
    "directory whose terms permit automated access."
)


class BusinessDirectoryAdapter(SourceAdapter):
    """Registered placeholder that explains why directory discovery is unavailable."""

    adapter_id = DIRECTORY_ADAPTER_ID
    source_name = DIRECTORY_SOURCE_NAME
    source_type = DIRECTORY_SOURCE_TYPE

    def is_available(self, settings: Settings) -> bool:
        return False

    def availability_note(self, settings: Settings) -> str | None:
        return UNAVAILABLE_NOTE

    def metadata(self, settings: Settings) -> AdapterMetadata:
        return AdapterMetadata(
            adapter_id=self.adapter_id,
            source_name=self.source_name,
            display_name="Public business directory (not configured)",
            source_type=self.source_type,
            description=(
                "Placeholder for third-party public business directories. No directory with "
                "verified automated-access terms is configured in this installation."
            ),
            what_collected=(
                "Nothing at present. A future directory-specific adapter would return the same "
                "normalized records (name, category hints, address, website and public contacts)."
            ),
            origin="Not configured. The source exists so directory-based discovery can be added cleanly.",
            access_requirements=(
                "A directory whose terms allow automated access and, if needed, an API key or "
                "written permission. No scraping is performed."
            ),
            limitations=(
                "Unavailable in this installation. Third-party directory data is often incomplete, "
                "may be outdated and must be cross-checked before outreach."
            ),
            rate_limits="Not applicable while unavailable.",
            source_url=None,
            terms_url=None,
            is_available=False,
            availability_note=UNAVAILABLE_NOTE,
        )

    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        raise AdapterUnavailableError(UNAVAILABLE_NOTE)
