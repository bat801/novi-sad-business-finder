"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings. Every field can be overridden through an env variable."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # General
    app_name: str = "Novi Sad Business Finder"
    environment: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api"

    # Database / queue
    database_url: str = (
        "postgresql+psycopg://novi_sad:novi_sad_dev_password@localhost:5432/novi_sad_business"
    )
    db_echo: bool = False
    redis_url: str = "redis://localhost:6379/0"
    celery_eager: bool = False

    # CORS (comma-separated list)
    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    # Target city / geographic scope
    target_city: str = "Novi Sad"
    target_country_code: str = "RS"
    city_center_lat: float = 45.2671
    city_center_lon: float = 19.8335
    city_bbox_lat_min: float = 45.195
    city_bbox_lon_min: float = 19.70
    city_bbox_lat_max: float = 45.335
    city_bbox_lon_max: float = 19.97

    # HTTP identity for external requests
    http_user_agent: str = "novi-sad-business-finder/0.1 (local B2B research tool)"

    # OpenStreetMap / Overpass
    overpass_endpoints: str = (
        "https://overpass-api.de/api/interpreter,"
        "https://overpass.kumi.systems/api/interpreter,"
        "https://overpass.private.coffee/api/interpreter,"
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
    )
    overpass_timeout_seconds: float = 90.0
    overpass_max_retries: int = 2
    overpass_retry_backoff_seconds: float = 3.0
    overpass_min_interval_seconds: float = 1.0
    overpass_max_response_bytes: int = 25_000_000

    # APR open data (official monthly snapshot of the companies register)
    apr_enabled: bool = True
    apr_endpoint: str = "https://openapi.apr.gov.rs/api/opendata/companies"
    apr_timeout_seconds: float = 120.0
    apr_max_retries: int = 2
    apr_retry_backoff_seconds: float = 3.0
    apr_min_interval_seconds: float = 1.0
    apr_max_response_bytes: int = 100_000_000

    # Geocoder
    geocoder_provider: str = "nominatim"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    geocoder_rate_limit_seconds: float = 1.1
    geocoder_timeout_seconds: float = 20.0

    # Website crawler
    crawler_timeout_seconds: float = 12.0
    crawler_max_bytes: int = 1_500_000
    crawler_max_pages_per_domain: int = 6
    crawler_max_depth: int = 2
    crawler_max_redirects: int = 4
    crawler_max_retries: int = 2
    crawler_retry_backoff_seconds: float = 1.5
    crawler_max_concurrency_per_domain: int = 2
    crawler_per_domain_delay_seconds: float = 1.0
    crawler_respect_robots_txt: bool = True
    crawler_enable_playwright: bool = False
    crawler_playwright_timeout_ms: int = 15000

    # Discovery pipeline
    discovery_default_enrich_websites: bool = True
    discovery_enrichment_limit: int = 0  # 0 = unlimited
    enable_fixture_source: bool = False
    fixture_source_file: str = "/app/fixtures/discovery_fixture.json"

    # Limits
    max_page_size: int = 200
    export_max_rows: int = 50000
    import_max_bytes: int = 5_000_000
    import_max_rows: int = 5000
    import_max_columns: int = 100
    max_request_bytes: int = 10_000_000

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def overpass_endpoint_list(self) -> list[str]:
        return [endpoint.strip() for endpoint in self.overpass_endpoints.split(",") if endpoint.strip()]

    @property
    def city_bbox(self) -> tuple[float, float, float, float]:
        """Bounding box as (south, west, north, east)."""
        return (
            self.city_bbox_lat_min,
            self.city_bbox_lon_min,
            self.city_bbox_lat_max,
            self.city_bbox_lon_max,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
