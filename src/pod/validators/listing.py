"""Deterministic pre-approval validators for listing drafts."""

from __future__ import annotations

import re
from typing import Any

from pod.contracts.product import MIN_MARGIN_PCT, ProductProfile, ValidatorResult

_PLACEHOLDER_PATTERNS = [
    re.compile(r"placeholder", re.IGNORECASE),
    re.compile(r"lorem ipsum", re.IGNORECASE),
    re.compile(r"your title here", re.IGNORECASE),
    re.compile(r"concept_\d+", re.IGNORECASE),
    re.compile(r"listing \d+$", re.IGNORECASE),
]

_MIN_TITLE_LEN = 10
_MAX_TITLE_LEN = 140
_MIN_TAGS = 3
_MAX_TAGS = 13
_MIN_TAG_LEN = 2
_MAX_TAG_LEN = 20
_MIN_DESCRIPTION_LEN = 50
_MIN_SEO_KEYWORDS = 3


def _has_placeholder(text: str) -> bool:
    return any(p.search(text) for p in _PLACEHOLDER_PATTERNS)


def validate_seo(
    title: str | None,
    description: str | None,
    tags: list[str],
    seo_keywords: list[str] | None = None,
) -> ValidatorResult:
    issues: list[str] = []
    warnings: list[str] = []

    if not title:
        issues.append("missing_title")
    else:
        if len(title) < _MIN_TITLE_LEN:
            issues.append(f"title_too_short (min {_MIN_TITLE_LEN} chars)")
        if len(title) > _MAX_TITLE_LEN:
            issues.append(f"title_too_long (max {_MAX_TITLE_LEN} chars)")
        if _has_placeholder(title):
            issues.append("title_is_placeholder")

    if not description:
        warnings.append("missing_description")
    elif len(description) < _MIN_DESCRIPTION_LEN:
        warnings.append(f"description_too_short (min {_MIN_DESCRIPTION_LEN} chars)")

    valid_tags = [t for t in tags if _MIN_TAG_LEN <= len(t) <= _MAX_TAG_LEN]
    if len(valid_tags) < _MIN_TAGS:
        issues.append(f"too_few_tags (need {_MIN_TAGS}, have {len(valid_tags)})")
    if len(valid_tags) > _MAX_TAGS:
        warnings.append(f"too_many_tags (max {_MAX_TAGS})")

    if seo_keywords is not None and len(seo_keywords) < _MIN_SEO_KEYWORDS:
        warnings.append(f"few_seo_keywords (have {len(seo_keywords)})")

    passed = len(issues) == 0
    score = max(0.0, 1.0 - len(issues) * 0.25 - len(warnings) * 0.1)
    return ValidatorResult(
        validator="seo",
        passed=passed,
        score=round(score, 2),
        issues=issues,
        warnings=warnings,
    )


def validate_price_margin(profile: ProductProfile | None) -> ValidatorResult:
    issues: list[str] = []
    warnings: list[str] = []

    if profile is None:
        issues.append("missing_product_profile")
        return ValidatorResult(
            validator="price_margin", passed=False, score=0.0, issues=issues
        )

    if profile.price_usd is None:
        issues.append("missing_price")
    elif profile.price_usd <= 0:
        issues.append("price_not_positive")

    if profile.cost_usd is None:
        warnings.append("missing_cost (cannot verify margin)")
    elif profile.min_margin_pass is False:
        issues.append(
            f"below_min_margin (margin {profile.margin_pct:.1%} < {MIN_MARGIN_PCT:.1%})"
        )
    elif profile.margin_pct is not None and profile.margin_pct < MIN_MARGIN_PCT + 0.05:
        warnings.append("margin_near_minimum")

    passed = len(issues) == 0
    score = 1.0 if passed else max(0.0, 0.5 - len(issues) * 0.25)
    return ValidatorResult(
        validator="price_margin",
        passed=passed,
        score=round(score, 2),
        issues=issues,
        warnings=warnings,
    )


def validate_policy(policy_decision: dict[str, Any] | None) -> ValidatorResult:
    issues: list[str] = []
    warnings: list[str] = []

    if not policy_decision:
        warnings.append("no_policy_check_run")
        return ValidatorResult(
            validator="policy",
            passed=True,
            score=0.5,
            warnings=warnings,
        )

    decision = policy_decision.get("decision")
    if decision == "fail":
        issues.append(f"policy_fail: {policy_decision.get('rationale', '')}")
    elif decision == "review":
        warnings.append(f"policy_review: {policy_decision.get('rationale', '')}")

    passed = decision not in ("fail",)
    score = 1.0 if decision == "pass" else 0.5 if decision == "review" else 0.0
    return ValidatorResult(
        validator="policy",
        passed=passed,
        score=score,
        issues=issues,
        warnings=warnings,
    )


def validate_asset(
    asset_url: str | None,
    mockup_urls: list[str] | None = None,
) -> ValidatorResult:
    issues: list[str] = []
    warnings: list[str] = []

    if not asset_url or asset_url in ("pending", ""):
        issues.append("missing_asset_url")
    elif _has_placeholder(asset_url):
        issues.append("asset_url_is_placeholder")
    elif not asset_url.startswith("https://"):
        warnings.append("asset_url_not_https")

    if not mockup_urls:
        warnings.append("no_mockup_urls")

    passed = len(issues) == 0
    score = max(0.0, 1.0 - len(issues) * 0.5 - len(warnings) * 0.1)
    return ValidatorResult(
        validator="asset",
        passed=passed,
        score=round(score, 2),
        issues=issues,
        warnings=warnings,
    )


def validate_product_config(profile: ProductProfile | None) -> ValidatorResult:
    issues: list[str] = []
    warnings: list[str] = []

    if profile is None:
        warnings.append("no_product_profile")
        return ValidatorResult(
            validator="product_config",
            passed=True,
            score=0.5,
            warnings=warnings,
        )

    if not profile.product_type:
        issues.append("missing_product_type")
    if not profile.marketplace:
        issues.append("missing_marketplace")
    if profile.marketplace == "printify":
        if not profile.blueprint_id:
            issues.append("missing_printify_blueprint_id")
        if not profile.print_provider_id:
            issues.append("missing_printify_print_provider_id")
        if not profile.variant_ids:
            issues.append("missing_printify_variant_ids")
    if profile.marketplace == "etsy":
        if not profile.taxonomy_id:
            warnings.append("missing_etsy_taxonomy_id")
        if not profile.shipping_profile_id:
            warnings.append("missing_etsy_shipping_profile_id")

    passed = len(issues) == 0
    score = max(0.0, 1.0 - len(issues) * 0.25 - len(warnings) * 0.1)
    return ValidatorResult(
        validator="product_config",
        passed=passed,
        score=round(score, 2),
        issues=issues,
        warnings=warnings,
    )


def run_all_validators(
    *,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    seo_keywords: list[str] | None = None,
    policy_decision: dict[str, Any] | None = None,
    asset_url: str | None = None,
    mockup_urls: list[str] | None = None,
    product_profile: ProductProfile | None = None,
) -> list[ValidatorResult]:
    return [
        validate_seo(title, description, tags or [], seo_keywords),
        validate_price_margin(product_profile),
        validate_policy(policy_decision),
        validate_asset(asset_url, mockup_urls),
        validate_product_config(product_profile),
    ]
