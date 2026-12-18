"""Unit tests for normalization helpers (offline, no database)."""

from app.services.normalization import (
    addresses_similar,
    clean_text,
    contains_keyword,
    extract_domain,
    fold_text,
    is_generic_host,
    normalize_address,
    normalize_company_name,
    normalize_contact,
    normalize_email,
    normalize_phone,
    normalize_registration_number,
    normalize_tax_number,
    normalize_website,
)


def test_fold_text_handles_serbian_diacritics():
    assert fold_text("Šećer Čačak Žablja") == "secer cacak zablja"
    assert fold_text("Đorđe") == "djordje"
    assert fold_text("NOVI SAD") == "novi sad"
    assert fold_text(None) == ""


def test_clean_text_collapses_whitespace_and_limits_length():
    assert clean_text("  a \n\n b\t c  ") == "a b c"
    assert clean_text("line1\r\n\r\n\r\n\r\nline2", multiline=True) == "line1\n\nline2"
    assert clean_text("   ") is None
    assert clean_text("abcdef", max_length=4) == "abcd"
    assert clean_text(None) is None


def test_normalize_company_name_strips_legal_forms_and_diacritics():
    assert normalize_company_name("Nova Soft d.o.o.") == "nova soft"
    assert normalize_company_name("Nova Soft DOO") == "nova soft"
    assert normalize_company_name("Transport & Logistics DOO Novi Sad") == "transport and logistics doo novi sad"
    assert normalize_company_name("Čačak IT d.o.o.") == "cacak it"
    assert normalize_company_name("Alfa A.D.") == "alfa"
    assert normalize_company_name("Beta O.A.D.") == "beta"
    assert normalize_company_name("Gamma LLC") == "gamma"
    assert normalize_company_name("") == ""


def test_normalize_website_and_extract_domain():
    assert normalize_website("WWW.Example.com/contact/?utm_source=x&a=1#frag") == (
        "https://example.com/contact?a=1"
    )
    assert normalize_website("http://example.com:80/") == "http://example.com"
    assert normalize_website("http://example.com:8080/path/") == "http://example.com:8080/path"
    assert normalize_website("example.rs") == "https://example.rs"
    assert normalize_website("//cdn.example.rs/x") == "https://cdn.example.rs/x"
    assert extract_domain("https://www.Example.rs/about") == "example.rs"
    assert extract_domain("not a website") is None
    assert normalize_website("ftp://example.com") is None
    assert normalize_website("not a website") is None


def test_generic_hosts_detection():
    assert is_generic_host("facebook.com")
    assert is_generic_host("m.facebook.com")
    assert is_generic_host("www.instagram.com")
    assert not is_generic_host("example.rs")
    assert is_generic_host(None)


def test_normalize_email():
    assert normalize_email("  John.Doe@Example.COM ") == "john.doe@example.com"
    assert normalize_email("mailto:sales@example.rs?subject=hi") == "sales@example.rs"
    assert normalize_email("not-an-email") is None
    assert normalize_email("a@b") is None
    assert normalize_email("@example.com") is None
    assert normalize_email("") is None


def test_normalize_phone_serbian_numbers():
    assert normalize_phone("+381 64 123 4567") == "+381641234567"
    assert normalize_phone("064 123 4567") == "+381641234567"
    assert normalize_phone("tel:+381641234567") == "+381641234567"
    assert normalize_phone("021/123-4567") == "+381211234567"
    assert normalize_phone("021 (0)21 123 456") is not None
    assert normalize_phone("zzz") is None
    assert normalize_phone("123") is None
    assert normalize_phone(None) is None


def test_registration_and_tax_number_normalization():
    assert normalize_registration_number("123-45678/9") == "123456789"
    assert normalize_registration_number("MB 12345678") == "12345678"
    assert normalize_registration_number("12") is None
    assert normalize_tax_number("PIB 101-234-567") == "101234567"


def test_address_normalization_and_similarity():
    assert normalize_address("Bulevar Oslobođenja 12, Novi Sad") == "bulevar oslobodjenja 12 novi sad"
    assert addresses_similar("Bulevar Oslobođenja 12, Novi Sad", "Bulevar Oslobodjenja 12 Novi Sad")
    assert addresses_similar("Bulevar Oslobođenja 12, Novi Sad", "Bulevar Oslobođenja 12")
    assert not addresses_similar("Bulevar Oslobođenja 12", "Futoška 5")
    assert not addresses_similar(None, "Bulevar Oslobođenja 12")


def test_normalize_contact_returns_display_and_normalized_values():
    assert normalize_contact("email", "Office@Example.rs") == (
        "office@example.rs",
        "office@example.rs",
    )
    assert normalize_contact("phone", "064 123 4567") == ("+381641234567", "+381641234567")
    assert normalize_contact("website", "www.Example.rs/") == (
        "https://example.rs",
        "https://example.rs",
    )
    assert normalize_contact("linkedin", " linkedin.com/company/Aca   ") == (
        "linkedin.com/company/Aca",
        "linkedin.com/company/aca",
    )
    assert normalize_contact("email", "broken") is None
    assert normalize_contact("other", "   ") is None
    assert normalize_contact("unknown-type", "x") is None


def test_contains_keyword_respects_word_boundaries():
    assert contains_keyword("we do software development", "software")
    assert not contains_keyword("softwaretesting", "software")
    assert contains_keyword("prevoz robe i logistika", "prevoz")
    assert contains_keyword("prevoz robe i medjunarodni transport", "medjunarodni transport")
