"""Unit tests for the rule-based classifier (offline, no database)."""

from app.models.enums import CompanyCategory, ReliabilityLevel  # noqa: F401 - ensures imports resolve
from app.services.classification import TextSignal, classify, confidence_label


def test_osm_office_it_tag_is_strong_signal():
    result = classify(name="Acme", tags={"office": "it"})
    assert result.category == CompanyCategory.IT.value
    assert result.confidence >= 0.8
    assert result.confidence_label == "high"
    assert any(s["kind"] == "tag" and s["value"] == "office=it" for s in result.signals)


def test_osm_logistics_tag_and_transport_description():
    result = classify(
        name="Dunav Kargo",
        description="Transport robe, skladištenje i špedicija.",
        tags={"office": "logistics"},
    )
    assert result.category == CompanyCategory.LOGISTICS.value
    assert result.confidence >= 0.8
    assert any(s["value"] == "office=logistics" for s in result.signals)


def test_name_keywords_classify_without_tags():
    result = classify(name="Novi Sad Transport i Logistika")
    assert result.category == CompanyCategory.LOGISTICS.value
    assert result.confidence >= 0.55
    assert any(s["source"] == "name" for s in result.signals)


def test_description_software_company_is_it():
    result = classify(
        name="Nova Tehnologija",
        description="Razvoj softvera, mobilne aplikacije i IT konsalting.",
    )
    assert result.category == CompanyCategory.IT.value
    assert result.confidence >= 0.7


def test_uncertain_when_no_signals():
    result = classify(name="Marković & Sinovi")
    assert result.category == CompanyCategory.UNCERTAIN.value
    assert result.confidence == 0.2
    assert result.signals == []
    assert confidence_label(result.confidence, result.category) == "low"


def test_ambiguous_text_returns_uncertain_with_low_confidence():
    result = classify(name="Transport Software")
    assert result.category == CompanyCategory.UNCERTAIN.value
    assert result.confidence == 0.35


def test_non_target_office_tag_returns_other():
    result = classify(name="Kancelarija Jovanović", tags={"office": "lawyer"})
    assert result.category == CompanyCategory.OTHER.value
    assert result.confidence == 0.7


def test_anchor_tag_wins_over_weaker_text_but_reduces_confidence():
    it_only = classify(name="Acme", tags={"office": "it"})
    mixed = classify(
        name="Acme",
        description="We provide software development and transport logistics services.",
        tags={"office": "it"},
    )
    assert mixed.category == CompanyCategory.IT.value
    assert mixed.confidence <= it_only.confidence


def test_extra_text_source_contributes_signals():
    result = classify(
        name="Acme",
        extra_texts=[TextSignal(source="website", text="Cloud hosting and DevOps for startups", weight=1.0)],
    )
    assert result.category == CompanyCategory.IT.value
    assert any(signal["source"] == "website" for signal in result.signals)


def test_serbian_diacritics_are_folded_before_matching():
    result = classify(description="Špedicija i međunarodni transport robe")
    assert result.category == CompanyCategory.LOGISTICS.value
