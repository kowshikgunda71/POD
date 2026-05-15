from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

MIN_MARGIN_PCT = 0.20  # 20% minimum margin target


class ValidatorResult(BaseModel):
    validator: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ProductProfile(BaseModel):
    profile_id: str
    concept_id: str
    store_id: str
    title: str | None = None
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    product_type: str | None = None

    price_usd: float | None = None
    cost_usd: float | None = None
    marketplace_fees_pct: float = 0.065  # Etsy default 6.5%
    fulfillment_cost_usd: float = 0.0
    shipping_cost_usd: float = 0.0

    margin_usd: float | None = None
    margin_pct: float | None = None
    min_margin_pass: bool | None = None

    sku: str | None = None
    marketplace: str | None = None
    taxonomy_id: int | None = None
    shipping_profile_id: int | None = None
    blueprint_id: int | None = None
    print_provider_id: int | None = None
    variant_ids: list[int] = Field(default_factory=list)
    print_area_placeholder: str | None = None

    asset_url: str | None = None
    mockup_urls: list[str] = Field(default_factory=list)

    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _compute_margin(self) -> ProductProfile:
        if self.price_usd is not None and self.cost_usd is not None:
            fees = self.price_usd * self.marketplace_fees_pct
            self.margin_usd = round(
                self.price_usd
                - self.cost_usd
                - fees
                - self.fulfillment_cost_usd
                - self.shipping_cost_usd,
                2,
            )
            self.margin_pct = round(self.margin_usd / self.price_usd, 4)
            self.min_margin_pass = self.margin_pct >= MIN_MARGIN_PCT
        return self


class ListingDraft(BaseModel):
    """Canonical listing draft combining workflow output + product profile."""

    concept_id: str
    store_id: str
    title: str | None = None
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    product_type: str | None = None
    marketplace: str | None = None
    asset_url: str | None = None
    mockup_urls: list[str] = Field(default_factory=list)
    seo_keywords: list[str] = Field(default_factory=list)
    product_profile: ProductProfile | None = None
    validator_results: list[ValidatorResult] = Field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(r.passed for r in self.validator_results)

    @property
    def blocking_issues(self) -> list[str]:
        return [
            issue for r in self.validator_results for issue in r.issues if not r.passed
        ]

    @property
    def warnings(self) -> list[str]:
        return [w for r in self.validator_results for w in r.warnings]
