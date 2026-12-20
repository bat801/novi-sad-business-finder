"""Tests for the website crawler: SSRF guards, fetching, extraction and identity.

Every HTTP request is mocked with ``respx`` and DNS resolution is monkeypatched
to a public address; no test contacts a real website.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from app.core.config import Settings
from app.crawler.crawler import CrawlError, CrawlTarget, WebsiteCrawler
from app.crawler.extraction import extract_page
from app.crawler.fetching import (
    DomainThrottle,
    FetchError,
    SafeWebsiteFetcher,
    same_site_host,
)
from app.crawler.identity import (
    IdentityInput,
    SocialLink,
    evaluate_identity,
    is_non_crawlable_host,
    parse_social_url,
    social_matches_company,
)


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    import app.core.security as security

    monkeypatch.setattr(security, "_default_resolver", lambda host, port: ["93.184.216.34"])


def _settings(**overrides) -> Settings:
    values = {
        "crawler_respect_robots_txt": False,
        "crawler_timeout_seconds": 2.0,
        "crawler_max_bytes": 50_000,
        "crawler_max_pages_per_domain": 5,
        "crawler_max_depth": 2,
        "crawler_max_redirects": 3,
        "crawler_max_retries": 1,
        "crawler_retry_backoff_seconds": 0.0,
        "crawler_max_concurrency_per_domain": 2,
        "crawler_per_domain_delay_seconds": 0.0,
        "http_user_agent": "novi-sad-business-finder/test",
    }
    values.update(overrides)
    return Settings(**values)


def _html(title: str, body: str = "", status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        text=f"<html><head><title>{title}</title></head><body>{body}</body></html>",
        headers={"content-type": "text/html; charset=utf-8"},
    )


def _robots_missing(mock, origin: str) -> None:
    mock.get(f"{origin}/robots.txt").mock(
        return_value=httpx.Response(
            404, text="<html>not found</html>", headers={"content-type": "text/html"}
        )
    )


# --- SSRF validation and fetching guards -------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://localhost:80/admin",
        "http://sub.localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://printer.local/",
        "http://intranet/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
        "https://example.com:8443/",
        "https://example.com:22/",
    ],
)
def test_crawler_rejects_unsafe_urls(url):
    fetcher = SafeWebsiteFetcher(_settings())
    with pytest.raises(FetchError) as excinfo:
        fetcher.validate_url(url)
    assert excinfo.value.code == "unsafe_url"


def test_crawler_rejects_empty_and_too_long_urls():
    fetcher = SafeWebsiteFetcher(_settings())
    for url in ("", "   ", "https://example.com/" + "a" * 3000):
        with pytest.raises(FetchError) as excinfo:
            fetcher.validate_url(url)
        assert excinfo.value.code == "invalid_url"


def test_crawler_rejects_hostname_resolving_to_private_ip():
    fetcher = SafeWebsiteFetcher(_settings(), resolver=lambda host, port: ["10.0.0.5"])
    with pytest.raises(FetchError) as excinfo:
        fetcher.validate_url("https://internal.example/")
    assert excinfo.value.code == "unsafe_url"


def test_fetch_rejects_non_html_content_type():
    fetcher = SafeWebsiteFetcher(_settings())
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://firma.example/").mock(
            return_value=httpx.Response(200, json={"contact": "office@firma.example"})
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "unsupported_content_type"
        assert route.call_count == 1


def test_fetch_rejects_oversized_declared_content_length():
    fetcher = SafeWebsiteFetcher(_settings(crawler_max_bytes=100))
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/html", "content-length": "500"},
            )
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "response_too_large"


class _ChunkStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def __iter__(self):
        yield from self._chunks


def test_fetch_rejects_oversized_streamed_body():
    fetcher = SafeWebsiteFetcher(_settings(crawler_max_bytes=100))
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(
                200,
                stream=_ChunkStream([b"<html>" + b"a" * 60, b"b" * 60]),
                headers={"content-type": "text/html"},
            )
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "response_too_large"


def test_fetch_follows_same_site_redirect():
    fetcher = SafeWebsiteFetcher(_settings())
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(301, headers={"location": "/kontakt"})
        )
        mock.get("https://firma.example/kontakt").mock(
            return_value=_html("Kontakt - Firma Softver", "<p>Kontakt</p>")
        )
        page = fetcher.fetch_html("https://firma.example/")
    assert page.url == "https://firma.example/kontakt"
    assert page.requested_url == "https://firma.example/"
    assert page.redirects == 1
    assert page.status_code == 200
    assert "Kontakt" in page.html


@pytest.mark.parametrize(
    ("location", "expected_code"),
    [
        ("http://127.0.0.1/admin", "unsafe_redirect"),
        ("http://169.254.169.254/latest/meta-data/", "unsafe_redirect"),
        ("https://evil.example/landing", "external_redirect"),
    ],
)
def test_fetch_rejects_unsafe_and_external_redirects(location, expected_code):
    fetcher = SafeWebsiteFetcher(_settings())
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(302, headers={"location": location})
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == expected_code


def test_fetch_rejects_too_many_redirects():
    fetcher = SafeWebsiteFetcher(_settings(crawler_max_redirects=1))
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(302, headers={"location": "/a"})
        )
        mock.get("https://firma.example/a").mock(
            return_value=httpx.Response(302, headers={"location": "/b"})
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "too_many_redirects"


def test_fetch_allows_subdomain_redirects_on_same_site():
    assert same_site_host("www.firma.example", "firma.example")
    assert same_site_host("shop.firma.example", "firma.example")
    assert same_site_host("firma.example", "www.firma.example")
    assert not same_site_host("firma.example", "evil-example.com")
    assert not same_site_host("firma.example", "firma.example.evil.com")

    fetcher = SafeWebsiteFetcher(_settings())
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(302, headers={"location": "https://www.firma.example/home"})
        )
        mock.get("https://www.firma.example/home").mock(return_value=_html("Firma", "<p>Home</p>"))
        page = fetcher.fetch_html("https://firma.example/")
    assert page.url == "https://www.firma.example/home"
    assert page.redirects == 1


def test_fetch_respects_robots_disallow():
    fetcher = SafeWebsiteFetcher(_settings(crawler_respect_robots_txt=True))
    with respx.mock(assert_all_called=False) as mock:
        robots = mock.get("https://firma.example/robots.txt").mock(
            return_value=httpx.Response(
                200,
                text="User-agent: *\nDisallow: /private\n",
                headers={"content-type": "text/plain"},
            )
        )
        allowed = mock.get("https://firma.example/").mock(return_value=_html("Firma", "<p>Home</p>"))
        blocked = mock.get("https://firma.example/private").mock(return_value=_html("Private"))

        page = fetcher.fetch_html("https://firma.example/")
        assert page.status_code == 200
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/private")
        assert excinfo.value.code == "robots_disallowed"

        assert robots.call_count == 1  # cached per origin
        assert allowed.call_count == 1
        assert blocked.call_count == 0


def test_fetch_blocks_all_when_robots_forbidden_file_is_forbidden():
    fetcher = SafeWebsiteFetcher(_settings(crawler_respect_robots_txt=True))
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://firma.example/robots.txt").mock(return_value=httpx.Response(403))
        page_route = mock.get("https://firma.example/").mock(return_value=_html("Firma"))
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "robots_disallowed"
        assert page_route.call_count == 0


def test_fetch_allows_crawling_when_robots_is_missing():
    fetcher = SafeWebsiteFetcher(_settings(crawler_respect_robots_txt=True))
    with respx.mock(assert_all_called=True) as mock:
        _robots_missing(mock, "https://firma.example")
        mock.get("https://firma.example/").mock(return_value=_html("Firma", "<p>Home</p>"))
        page = fetcher.fetch_html("https://firma.example/")
    assert page.status_code == 200


def test_fetch_retries_retryable_status_and_transient_transport_error():
    fetcher = SafeWebsiteFetcher(_settings(crawler_max_retries=2))
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://firma.example/").mock(
            side_effect=[
                httpx.Response(503, text="busy", headers={"content-type": "text/html"}),
                httpx.ReadTimeout("slow"),
                _html("Firma", "<p>ok</p>"),
            ]
        )
        page = fetcher.fetch_html("https://firma.example/")
    assert page.status_code == 200
    assert route.call_count == 3


def test_fetch_fails_after_exhausting_retries_on_5xx():
    fetcher = SafeWebsiteFetcher(_settings(crawler_max_retries=2))
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://firma.example/").mock(
            return_value=httpx.Response(
                500, text="<html>server error</html>", headers={"content-type": "text/html"}
            )
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch_html("https://firma.example/")
        assert excinfo.value.code == "http_error"
        assert excinfo.value.status_code == 500
        assert route.call_count == 3


def test_domain_throttle_enforces_minimum_spacing_per_domain():
    now = [0.0]
    sleeps: list[float] = []

    def clock() -> float:
        return now[0]

    def sleep(delay: float) -> None:
        sleeps.append(delay)
        now[0] += delay

    throttle = DomainThrottle(max_concurrency=2, delay_seconds=1.0, clock=clock, sleep=sleep)
    with throttle.slot("firma.example"):
        pass
    now[0] += 0.25
    with throttle.slot("firma.example"):
        pass
    with throttle.slot("other.example"):
        pass
    assert sleeps == [pytest.approx(0.75)]


# --- Extraction ---------------------------------------------------------------


def test_extract_page_preserves_displayed_phones_and_filters_noise():
    html = """<html>
    <head>
      <title>Firma Softver DOO</title>
      <meta name="description" content="Firma Softver builds custom software.">
    </head>
    <body>
      <h1>Firma Softver DOO</h1>
      <p>Firma Softver je softverska kompanija.</p>
      <p>Email: Office@Firma.example</p>
      <a href="mailto:podrska@firma.example?subject=Hi">Podrska</a>
      <a href="mailto:office@firma.example">Office</a>
      <a href="mailto:test@example.com">Noise</a>
      <a href="tel:+381111234567">+381 11 123 4567</a>
      <p>Mobilni: 064 123 4567</p>
      <p>Fax: +381 60 123 4567</p>
      <a href="https://www.linkedin.com/company/firma-softver/">LinkedIn</a>
      <a href="https://www.facebook.com/unrelatedbrand">Facebook</a>
      <a href="https://www.instagram.com/firmasoftver/">Instagram</a>
      <a href="https://twitter.com/firma">Twitter</a>
      <a href="https://www.facebook.com/share.php?u=x">Share</a>
      <a href="/docs/brochure.pdf">Brošura</a>
      <a href="javascript:void(0)">JS</a>
      <address>Bulevar Oslobođenja 10, Novi Sad</address>
      <script>var hidden = "hidden@firma.example";</script>
    </body>
    </html>"""
    page = extract_page(html, page_url="https://firma.example/kontakt")
    assert page.title == "Firma Softver DOO"
    assert page.headings == ["Firma Softver DOO"]
    assert page.description == "Firma Softver builds custom software."
    assert page.address == "Bulevar Oslobođenja 10, Novi Sad"

    emails = {item.normalized_value: item for item in page.emails}
    assert set(emails) == {"office@firma.example", "podrska@firma.example"}
    assert all(item.value == item.normalized_value for item in page.emails)
    assert all(item.source_url == "https://firma.example/kontakt" for item in page.emails)
    assert "hidden@firma.example" not in emails

    phones = {item.normalized_value: item for item in page.phones}
    assert set(phones) == {"+381111234567", "+381641234567"}
    assert phones["+381111234567"].value == "+381 11 123 4567"
    assert phones["+381641234567"].value == "064 123 4567"
    assert "+381601234567" not in phones  # fax number is skipped
    assert all(item.source_url == "https://firma.example/kontakt" for item in page.phones)

    socials = {(item.contact_type, item.slug): item for item in page.socials}
    assert set(socials) == {
        ("linkedin", "firma-softver"),
        ("facebook", "unrelatedbrand"),
        ("instagram", "firmasoftver"),
    }
    assert socials[("linkedin", "firma-softver")].url == (
        "https://www.linkedin.com/company/firma-softver"
    )
    assert all(item.source_url == "https://firma.example/kontakt" for item in page.socials)

    link_urls = {item.url for item in page.links}
    assert "https://firma.example/docs/brochure.pdf" not in link_urls
    assert all(not item.url.startswith("javascript:") for item in page.links)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://www.linkedin.com/company/firma-softver/about/",
            SocialLink(
                contact_type="linkedin",
                url="https://www.linkedin.com/company/firma-softver",
                slug="firma-softver",
            ),
        ),
        (
            "https://www.facebook.com/firmasoftver/",
            SocialLink(
                contact_type="facebook",
                url="https://www.facebook.com/firmasoftver",
                slug="firmasoftver",
            ),
        ),
        (
            "fb.com/firmasoftver",
            SocialLink(
                contact_type="facebook",
                url="https://www.facebook.com/firmasoftver",
                slug="firmasoftver",
            ),
        ),
        (
            "https://www.instagram.com/firmasoftver/?hl=en",
            SocialLink(
                contact_type="instagram",
                url="https://www.instagram.com/firmasoftver",
                slug="firmasoftver",
            ),
        ),
        (
            "//www.instagram.com/firmasoftver/",
            SocialLink(
                contact_type="instagram",
                url="https://www.instagram.com/firmasoftver",
                slug="firmasoftver",
            ),
        ),
    ],
)
def test_parse_social_url_normalizes_company_profiles(raw, expected):
    assert parse_social_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.linkedin.com/in/john-doe/",
        "https://www.linkedin.com/feed/",
        "https://www.facebook.com/share.php?u=x",
        "https://www.facebook.com/sharer/sharer.php?u=x",
        "https://www.facebook.com/profile.php?id=123",
        "https://www.facebook.com/groups/123",
        "https://www.instagram.com/p/abc123/",
        "https://www.instagram.com/reel/abc123/",
        "https://twitter.com/firma",
        "https://www.youtube.com/@firma",
        "mailto:firma@example.com",
        "javascript:void(0)",
        "",
    ],
)
def test_parse_social_url_rejects_non_profile_links(raw):
    assert parse_social_url(raw) is None


def test_non_crawlable_hosts_are_detected():
    assert is_non_crawlable_host("facebook.com")
    assert is_non_crawlable_host("www.facebook.com")
    assert is_non_crawlable_host("business.google.com")
    assert is_non_crawlable_host("linktr.ee")
    assert is_non_crawlable_host("linkedin.com")
    assert not is_non_crawlable_host("firma.example")


def test_identity_matching_requires_name_domain_or_registry_evidence():
    matched = evaluate_identity(
        IdentityInput(
            company_name="Firma Softver DOO",
            company_domain="firma.example",
            titles=["Firma Softver DOO"],
            headings=["O nama"],
            text="Firma Softver razvija poslovni softver.",
        )
    )
    assert matched.matched is True
    assert matched.title_match is True
    assert matched.domain_match is True
    assert matched.score >= 0.65

    mismatch = evaluate_identity(
        IdentityInput(
            company_name="Firma Softver DOO",
            company_domain="firma.example",
            titles=["Unrelated Bakery"],
            headings=["Fresh bread"],
            text="Fresh bread and pastries every morning.",
        )
    )
    assert mismatch.matched is False
    assert mismatch.score < 0.5

    registry = evaluate_identity(
        IdentityInput(
            company_name="Firma Softver DOO",
            company_domain="other.example",
            titles=["Dobrodošli"],
            text="Matični broj privrednog društva je 99000001.",
            registration_numbers=["99000001"],
        )
    )
    assert registry.matched is True
    assert registry.registry_match is True


def test_social_matching_uses_slug_or_anchor_and_rejects_unrelated_profiles():
    assert social_matches_company(
        "linkedin",
        "https://www.linkedin.com/company/firma-softver",
        "LinkedIn",
        "Firma Softver DOO",
        "firma.example",
    )
    assert social_matches_company(
        "instagram",
        "https://www.instagram.com/firmasoftver",
        "",
        "Firma Softver DOO",
        "firma.example",
    )
    assert social_matches_company(
        "facebook",
        "https://www.facebook.com/unrelatedbrand",
        "Firma Softver na Facebook-u",
        "Firma Softver DOO",
        "firma.example",
    )
    assert not social_matches_company(
        "facebook",
        "https://www.facebook.com/unrelatedbrand",
        "Facebook",
        "Firma Softver DOO",
        "firma.example",
    )


# --- Bounded same-site crawler -------------------------------------------------


def _crawl_target() -> CrawlTarget:
    return CrawlTarget(company_name="Firma Softver DOO", company_domain="firma.example")


def test_crawler_fetches_only_relevant_pages_within_depth_and_page_limits():
    settings = _settings(
        crawler_respect_robots_txt=False,
        crawler_max_pages_per_domain=3,
        crawler_max_depth=1,
    )
    crawler = WebsiteCrawler(settings)
    with respx.mock(assert_all_called=False) as mock:
        home = mock.get("https://firma.example/").mock(
            return_value=_html(
                "Firma Softver DOO",
                """<h1>Firma Softver DOO</h1>
                <p>Firma Softver builds software.</p>
                <a href="/kontakt">Kontakt</a>
                <a href="/o-nama">O nama</a>
                <a href="/blog/novosti">Blog</a>
                <a href="https://external.example/kontakt">External</a>
                <a href="mailto:office@firma.example">Email</a>""",
            )
        )
        kontakt = mock.get("https://firma.example/kontakt").mock(
            return_value=_html(
                "Kontakt - Firma Softver DOO",
                """<p>Kontakt: office@firma.example</p>
                <a href="/impressum">Impressum</a>""",
            )
        )
        onama = mock.get("https://firma.example/o-nama").mock(
            return_value=_html(
                "O nama - Firma Softver DOO",
                "<p>Informacije: info@firma.example</p>",
            )
        )
        result = crawler.crawl("https://firma.example/", target=_crawl_target())

    assert home.call_count == 1
    assert kontakt.call_count == 1
    assert onama.call_count == 1
    assert result.pages_fetched == 3
    assert [page.url for page in result.pages] == [
        "https://firma.example/",
        "https://firma.example/kontakt",
        "https://firma.example/o-nama",
    ]
    assert {page.email_count for page in result.pages} == {1}
    assert {item.normalized_value for item in result.emails} == {
        "office@firma.example",
        "info@firma.example",
    }
    assert result.identity is not None and result.identity.matched is True
    assert result.cancelled is False
    assert result.warnings == []


def test_crawler_reports_cancellation_between_pages():
    settings = _settings(crawler_respect_robots_txt=False, crawler_max_pages_per_domain=5)
    crawler = WebsiteCrawler(settings)
    calls = {"count": 0}

    def cancel_check() -> bool:
        calls["count"] += 1
        return calls["count"] >= 2

    with respx.mock(assert_all_called=False) as mock:
        home = mock.get("https://firma.example/").mock(
            return_value=_html(
                "Firma Softver DOO",
                """<p>Firma Softver</p><p>home@firma.example</p>
                <a href="/kontakt">Kontakt</a>""",
            )
        )
        kontakt = mock.get("https://firma.example/kontakt").mock(
            return_value=_html("Kontakt - Firma Softver DOO", "<p>kontakt@firma.example</p>")
        )
        result = crawler.crawl(
            "https://firma.example/",
            target=_crawl_target(),
            cancel_check=cancel_check,
        )

    assert home.call_count == 1
    assert kontakt.call_count == 0
    assert result.cancelled is True
    assert result.pages_fetched == 1
    assert {item.normalized_value for item in result.emails} == {"home@firma.example"}


def test_crawler_start_page_http_error_is_not_parsed_as_json():
    settings = _settings(crawler_respect_robots_txt=False, crawler_max_retries=0)
    crawler = WebsiteCrawler(settings)
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(
                404,
                text='{"detail": "not json api"}',
                headers={"content-type": "text/html"},
            )
        )
        with pytest.raises(CrawlError) as excinfo:
            crawler.crawl("https://firma.example/", target=_crawl_target())
    assert excinfo.value.code == "http_error"
    assert "404" in excinfo.value.message


def test_crawler_start_page_non_html_json_is_rejected():
    settings = _settings(crawler_respect_robots_txt=False, crawler_max_retries=0)
    crawler = WebsiteCrawler(settings)
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://firma.example/").mock(
            return_value=httpx.Response(
                200,
                json={"contact": "office@firma.example"},
            )
        )
        with pytest.raises(CrawlError) as excinfo:
            crawler.crawl("https://firma.example/", target=_crawl_target())
    assert excinfo.value.code == "unsupported_content_type"


def test_crawler_secondary_page_failure_is_isolated():
    settings = _settings(
        crawler_respect_robots_txt=False,
        crawler_max_retries=0,
        crawler_max_pages_per_domain=3,
        crawler_max_depth=1,
    )
    crawler = WebsiteCrawler(settings)
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://firma.example/").mock(
            return_value=_html(
                "Firma Softver DOO",
                "<p>Firma Softver</p><a href='/kontakt'>Kontakt</a>",
            )
        )
        mock.get("https://firma.example/kontakt").mock(
            return_value=httpx.Response(
                500, text="<html>error</html>", headers={"content-type": "text/html"}
            )
        )
        result = crawler.crawl("https://firma.example/", target=_crawl_target())

    assert result.pages_fetched == 1
    assert any("Skipped page /kontakt" in warning for warning in result.warnings)
