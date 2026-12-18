"""Rule-based company classification into IT, Logistics, Other or Uncertain.

The classifier combines independent signals with different weights: OSM tags
(strong structured hints), business descriptions, website titles/content,
source categories and company names (weaker signal). Results always include
a confidence score and the signals that produced the decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models.enums import CompanyCategory
from app.services.normalization import contains_keyword, fold_text

# (tag_key, tag_value) -> (category, weight)
TAG_RULES: dict[tuple[str, str], tuple[str, float]] = {
    ("office", "it"): (CompanyCategory.IT.value, 3.2),
    ("office", "software"): (CompanyCategory.IT.value, 3.2),
    ("office", "web_design"): (CompanyCategory.IT.value, 2.2),
    ("office", "telecommunication"): (CompanyCategory.IT.value, 2.2),
    ("office", "telecommunications"): (CompanyCategory.IT.value, 2.2),
    ("office", "hosting"): (CompanyCategory.IT.value, 2.2),
    ("office", "data_processing"): (CompanyCategory.IT.value, 2.0),
    ("office", "computer"): (CompanyCategory.IT.value, 2.4),
    ("craft", "software"): (CompanyCategory.IT.value, 3.2),
    ("craft", "it"): (CompanyCategory.IT.value, 3.0),
    ("craft", "electronics"): (CompanyCategory.IT.value, 0.8),
    ("craft", "telecommunication"): (CompanyCategory.IT.value, 1.8),
    ("shop", "computer"): (CompanyCategory.IT.value, 1.2),
    ("shop", "electronics"): (CompanyCategory.IT.value, 0.5),
    ("office", "logistics"): (CompanyCategory.LOGISTICS.value, 3.2),
    ("office", "transport"): (CompanyCategory.LOGISTICS.value, 3.0),
    ("office", "moving_company"): (CompanyCategory.LOGISTICS.value, 2.4),
    ("office", "freight_forwarding"): (CompanyCategory.LOGISTICS.value, 3.2),
    ("office", "shipping"): (CompanyCategory.LOGISTICS.value, 2.8),
    ("office", "courier"): (CompanyCategory.LOGISTICS.value, 2.8),
    ("office", "warehouse"): (CompanyCategory.LOGISTICS.value, 2.8),
    ("industrial", "logistics"): (CompanyCategory.LOGISTICS.value, 2.6),
    ("industrial", "warehouse"): (CompanyCategory.LOGISTICS.value, 2.2),
    ("industrial", "transport"): (CompanyCategory.LOGISTICS.value, 2.4),
    ("building", "warehouse"): (CompanyCategory.LOGISTICS.value, 1.4),
}

# Office tags that clearly describe businesses outside the two target categories.
NON_TARGET_OFFICE_TAGS = {
    "lawyer",
    "accountant",
    "tax_advisor",
    "insurance",
    "financial",
    "bank",
    "real_estate",
    "estate_agent",
    "notary",
    "government",
    "employment_agency",
    "travel_agent",
    "architect",
    "surveyor",
    "charity",
    "foundation",
    "association",
    "political_party",
    "religion",
    "educational_institution",
    "school",
    "university",
    "college",
    "kindergarten",
    "hospital",
    "clinic",
    "doctors",
    "dentist",
    "pharmacy",
    "veterinary",
    "post_office",
    "restaurant",
    "cafe",
    "fast_food",
    "bar",
    "pub",
    "hotel",
    "beauty",
    "hairdresser",
    "estate_agent",
    "community_centre",
    "diplomatic",
    "newspaper",
    "research",
}

# Keyword scores are defined on folded (ASCII, lowercase) text. Multi-word
# phrases are matched as substrings; single words respect word boundaries.
KEYWORDS: dict[str, list[tuple[str, float]]] = {
    CompanyCategory.IT.value: [
        ("software", 1.0),
        ("softver", 1.0),
        ("softversk", 1.0),
        ("programming", 1.0),
        ("programiranje", 1.0),
        ("programer", 0.6),
        ("developer", 0.6),
        ("development", 0.4),
        ("web development", 1.2),
        ("web design", 0.8),
        ("web dizajn", 0.8),
        ("website", 0.4),
        ("mobile app", 1.0),
        ("mobile application", 1.1),
        ("mobilne aplikacije", 1.1),
        ("app development", 1.0),
        ("razvoj aplikacija", 1.0),
        ("it services", 1.2),
        ("it usluge", 1.2),
        ("it solution", 1.0),
        ("it resenja", 1.0),
        ("information technology", 1.1),
        ("informacione tehnologije", 1.2),
        ("informacionih tehnologija", 1.2),
        ("it consulting", 0.9),
        ("it konsalting", 0.9),
        ("cybersecurity", 1.1),
        ("cyber security", 1.1),
        ("sajber", 0.8),
        ("bezbednost informacija", 0.9),
        ("cloud", 0.7),
        ("hosting", 0.8),
        ("data center", 0.9),
        ("data centar", 0.9),
        ("saas", 0.9),
        ("devops", 1.0),
        ("outsourcing", 0.4),
        ("digital agency", 0.9),
        ("digitalna agencija", 0.9),
        ("digitalne usluge", 0.7),
        ("telecommunication", 0.5),
        ("telekomunikacije", 0.5),
        ("racunarske", 0.7),
        ("racunari", 0.4),
        ("softverska resenja", 1.1),
        ("software solutions", 1.1),
        ("machine learning", 0.8),
        ("artificial intelligence", 0.6),
        ("data science", 0.8),
        ("erp", 0.5),
        ("crm", 0.4),
        ("helpdesk", 0.5),
        ("managed it", 1.2),
        ("it support", 1.0),
    ],
    CompanyCategory.LOGISTICS.value: [
        ("logistics", 1.2),
        ("logistika", 1.2),
        ("logistick", 1.1),
        ("transport", 1.0),
        ("transportation", 1.0),
        ("prevoz", 1.0),
        ("prevoznik", 1.0),
        ("prevoznistvo", 1.1),
        ("autoprevoznik", 1.2),
        ("autoprevoz", 1.1),
        ("freight", 1.1),
        ("cargo", 1.0),
        ("kargo", 1.0),
        ("spedicija", 1.2),
        ("spedition", 1.2),
        ("spedicij", 1.1),
        ("forwarding", 1.0),
        ("skladiste", 1.0),
        ("skladisn", 1.0),
        ("warehouse", 1.0),
        ("warehousing", 1.1),
        ("dostava", 0.9),
        ("delivery", 0.8),
        ("kurir", 0.9),
        ("kurirska", 1.0),
        ("courier", 0.9),
        ("distribucija", 0.8),
        ("distribution", 0.7),
        ("kamion", 0.8),
        ("kamionski", 1.0),
        ("truck", 0.8),
        ("trucking", 1.0),
        ("vozni park", 0.9),
        ("fleet", 0.6),
        ("selidbe", 0.8),
        ("moving", 0.5),
        ("relocation", 0.7),
        ("teret", 0.8),
        ("teretni", 1.0),
        ("medjunarodni transport", 1.3),
        ("medunarodni transport", 1.3),
        ("supply chain", 0.9),
        ("lager", 0.6),
        ("carinsko", 0.7),
        ("customs", 0.5),
        ("intermodal", 1.0),
        ("pomorski", 0.5),
        ("reeksport", 0.8),
        ("uvoz", 0.3),
        ("izvoz", 0.3),
        ("dostavna sluzba", 1.0),
    ],
}


@dataclass
class TextSignal:
    source: str
    text: str
    weight: float = 1.0


@dataclass
class ClassificationResult:
    category: str
    confidence: float
    signals: list[dict[str, Any]] = field(default_factory=list)
    source: str = "rules"

    @property
    def confidence_label(self) -> str:
        if self.category in {CompanyCategory.OTHER.value, CompanyCategory.UNCERTAIN.value}:
            return "low"
        if self.confidence >= 0.75:
            return "high"
        if self.confidence >= 0.5:
            return "medium"
        return "low"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def classify(
    *,
    name: str | None = None,
    description: str | None = None,
    tags: dict[str, Any] | None = None,
    extra_texts: list[TextSignal] | None = None,
    source: str = "rules",
) -> ClassificationResult:
    scores: dict[str, float] = {CompanyCategory.IT.value: 0.0, CompanyCategory.LOGISTICS.value: 0.0}
    signals: list[dict[str, Any]] = []
    anchors: list[str] = []
    non_target = False

    for raw_key, raw_value in (tags or {}).items():
        if raw_value is None:
            continue
        key = str(raw_key).strip().lower()
        value = str(raw_value).strip().lower()
        rule = TAG_RULES.get((key, value))
        if rule:
            category, weight = rule
            scores[category] += weight
            signals.append(
                {
                    "kind": "tag",
                    "source": "structured_tags",
                    "category": category,
                    "value": f"{key}={value}",
                    "weight": round(weight, 3),
                }
            )
            if weight >= 2.2 and category not in anchors:
                anchors.append(category)
        elif key == "office" and value in NON_TARGET_OFFICE_TAGS:
            non_target = True

    text_inputs: list[TextSignal] = []
    if name:
        text_inputs.append(TextSignal("name", name, 0.75))
    if description:
        text_inputs.append(TextSignal("description", description, 1.0))
    if extra_texts:
        text_inputs.extend(extra_texts)

    for text_signal in text_inputs:
        folded = fold_text(text_signal.text)
        if not folded:
            continue
        for category, keywords in KEYWORDS.items():
            for keyword, weight in keywords:
                if contains_keyword(folded, keyword):
                    effective = round(weight * max(text_signal.weight, 0.0), 3)
                    if effective <= 0:
                        continue
                    scores[category] += effective
                    signals.append(
                        {
                            "kind": "keyword",
                            "source": text_signal.source,
                            "category": category,
                            "value": keyword,
                            "weight": effective,
                        }
                    )

    it_score = round(scores[CompanyCategory.IT.value], 3)
    log_score = round(scores[CompanyCategory.LOGISTICS.value], 3)
    total_relevant = it_score + log_score

    if len(anchors) == 1:
        category = anchors[0]
        other_score = log_score if category == CompanyCategory.IT.value else it_score
        own_score = it_score if category == CompanyCategory.IT.value else log_score
        confidence = _clamp(0.72 + 0.04 * min(own_score, 5.0) - 0.03 * min(other_score, 4.0), 0.62, 0.95)
    elif len(anchors) > 1:
        category = CompanyCategory.UNCERTAIN.value
        confidence = 0.35
    elif non_target and total_relevant < 1.5:
        category = CompanyCategory.OTHER.value
        confidence = 0.7 if total_relevant == 0 else 0.55
    elif it_score > 0 and log_score > 0:
        diff = abs(it_score - log_score)
        top = max(it_score, log_score)
        if diff >= 1.0 and top >= 1.5:
            category = CompanyCategory.IT.value if it_score > log_score else CompanyCategory.LOGISTICS.value
            confidence = _clamp(0.55 + 0.07 * diff + 0.03 * (top - 1.5), 0.55, 0.9)
        else:
            category = CompanyCategory.UNCERTAIN.value
            confidence = 0.35
    elif total_relevant > 0:
        category = CompanyCategory.IT.value if it_score > log_score else CompanyCategory.LOGISTICS.value
        own_score = max(it_score, log_score)
        if own_score >= 1.0:
            confidence = _clamp(0.55 + 0.1 * own_score, 0.55, 0.93)
        else:
            category = CompanyCategory.UNCERTAIN.value
            confidence = 0.3
    else:
        if tags:
            category = CompanyCategory.OTHER.value
            confidence = 0.55
        else:
            # Text inputs without any matching keyword are not evidence of a
            # non-target business; they simply leave the company uncertain.
            category = CompanyCategory.UNCERTAIN.value
            confidence = 0.2

    signals.sort(key=lambda item: (-item["weight"], item["category"], item["value"]))
    return ClassificationResult(
        category=category,
        confidence=round(float(confidence), 2),
        signals=signals[:30],
        source=source,
    )


def confidence_label(confidence: float | None, category: str | None) -> str:
    if not confidence or category in {CompanyCategory.OTHER.value, CompanyCategory.UNCERTAIN.value}:
        return "low"
    if confidence >= 0.75:
        return "high"
    if confidence >= 0.5:
        return "medium"
    return "low"
