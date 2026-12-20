"""Phase 4 website crawling and contact extraction package."""

from app.crawler.crawler import CrawlError, CrawlResult, CrawlTarget, WebsiteCrawler
from app.crawler.extraction import ExtractedContact, ExtractedPage, ExtractedSocial, extract_page
from app.crawler.fetching import FetchError, FetchedPage, SafeWebsiteFetcher
from app.crawler.identity import (
    IdentityEvidence,
    IdentityInput,
    evaluate_identity,
    is_non_crawlable_host,
    is_social_platform_host,
    parse_social_url,
    social_matches_company,
)

__all__ = [
    "CrawlError",
    "CrawlResult",
    "CrawlTarget",
    "ExtractedContact",
    "ExtractedPage",
    "ExtractedSocial",
    "FetchError",
    "FetchedPage",
    "IdentityEvidence",
    "IdentityInput",
    "SafeWebsiteFetcher",
    "WebsiteCrawler",
    "evaluate_identity",
    "extract_page",
    "is_non_crawlable_host",
    "is_social_platform_host",
    "parse_social_url",
    "social_matches_company",
]
