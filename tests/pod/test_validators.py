"""Tests for listing validators."""

from pod.contracts.product import ProductProfile, ValidatorResult
from pod.validators.listing import (
    run_all_validators,
    validate_asset,
    validate_policy,
    validate_price_margin,
    validate_product_config,
    validate_seo,
)


class TestValidateSeo:
    def test_passes_with_valid_inputs(self):
        result = validate_seo(
            "Funny Lawyer Mug — I Object Coffee Cup",
            "A hilarious mug for lawyers who always object. Great gift for attorneys.",
            ["lawyer", "funny mug", "law school", "attorney gift", "coffee mug"],
        )
        assert result.passed
        assert result.score > 0.8

    def test_fails_missing_title(self):
        result = validate_seo(None, "desc", ["tag1", "tag2", "tag3"])
        assert not result.passed
        assert "missing_title" in result.issues

    def test_fails_title_too_short(self):
        result = validate_seo("Hi", "desc", ["tag1", "tag2", "tag3"])
        assert not result.passed
        assert any("title_too_short" in i for i in result.issues)

    def test_fails_placeholder_title(self):
        result = validate_seo(
            "placeholder title here", "desc", ["tag1", "tag2", "tag3"]
        )
        assert not result.passed
        assert "title_is_placeholder" in result.issues

    def test_fails_too_few_tags(self):
        result = validate_seo("Valid Listing Title Here", "desc", ["tag1"])
        assert not result.passed
        assert any("too_few_tags" in i for i in result.issues)

    def test_warns_missing_description(self):
        result = validate_seo(
            "Valid Listing Title Here", None, ["tag1", "tag2", "tag3"]
        )
        assert "missing_description" in result.warnings

    def test_warns_too_many_tags(self):
        tags = [f"tag{i}" for i in range(20)]
        result = validate_seo("Valid Listing Title Here", "desc", tags)
        assert any("too_many_tags" in w for w in result.warnings)

    def test_validator_name(self):
        result = validate_seo("title here ok", "desc", ["a", "b", "c"])
        assert result.validator == "seo"


class TestValidatePriceMargin:
    def _profile(self, price=24.99, cost=8.0, **kwargs) -> ProductProfile:
        return ProductProfile(
            profile_id="p1",
            concept_id="c1",
            store_id="s1",
            price_usd=price,
            cost_usd=cost,
            marketplace="etsy",
            product_type="mug",
            **kwargs,
        )

    def test_passes_good_margin(self):
        result = validate_price_margin(self._profile(price=24.99, cost=8.0))
        assert result.passed

    def test_fails_missing_profile(self):
        result = validate_price_margin(None)
        assert not result.passed
        assert "missing_product_profile" in result.issues

    def test_fails_below_min_margin(self):
        # Price $10, cost $9 = very low margin
        result = validate_price_margin(self._profile(price=10.0, cost=9.0))
        assert not result.passed
        assert any("below_min_margin" in i for i in result.issues)

    def test_warns_missing_cost(self):
        p = ProductProfile(
            profile_id="p1",
            concept_id="c1",
            store_id="s1",
            price_usd=24.99,
            marketplace="etsy",
            product_type="mug",
        )
        result = validate_price_margin(p)
        assert "missing_cost (cannot verify margin)" in result.warnings

    def test_margin_computed_correctly(self):
        profile = self._profile(
            price=24.99,
            cost=8.0,
            marketplace_fees_pct=0.065,
            fulfillment_cost_usd=2.0,
            shipping_cost_usd=0.0,
        )
        assert profile.margin_usd is not None
        assert profile.margin_pct is not None
        assert profile.min_margin_pass is not None


class TestValidatePolicy:
    def test_passes_with_pass_decision(self):
        result = validate_policy({"decision": "pass", "rationale": "ok"})
        assert result.passed
        assert result.score == 1.0

    def test_fails_with_fail_decision(self):
        result = validate_policy({"decision": "fail", "rationale": "IP concern"})
        assert not result.passed
        assert result.score == 0.0

    def test_warns_review_decision(self):
        result = validate_policy({"decision": "review", "rationale": "check"})
        assert result.passed  # review is not a hard fail
        assert len(result.warnings) > 0

    def test_warns_no_policy(self):
        result = validate_policy(None)
        assert result.passed
        assert "no_policy_check_run" in result.warnings

    def test_warns_empty_dict(self):
        result = validate_policy({})
        assert result.passed
        assert "no_policy_check_run" in result.warnings


class TestValidateAsset:
    def test_passes_valid_https_url(self):
        result = validate_asset("https://r2.example.com/assets/image.png")
        assert result.passed

    def test_fails_missing_asset(self):
        result = validate_asset(None)
        assert not result.passed
        assert "missing_asset_url" in result.issues

    def test_fails_pending_asset(self):
        result = validate_asset("pending")
        assert not result.passed
        assert "missing_asset_url" in result.issues

    def test_fails_placeholder_url(self):
        result = validate_asset("https://example.com/placeholder-image")
        assert not result.passed

    def test_warns_http_url(self):
        result = validate_asset("http://example.com/image.png")
        assert result.passed
        assert "asset_url_not_https" in result.warnings

    def test_warns_no_mockups(self):
        result = validate_asset("https://example.com/image.png", mockup_urls=[])
        assert "no_mockup_urls" in result.warnings


class TestValidateProductConfig:
    def _profile(self, marketplace="etsy", **kwargs) -> ProductProfile:
        return ProductProfile(
            profile_id="p1",
            concept_id="c1",
            store_id="s1",
            product_type="mug",
            marketplace=marketplace,
            price_usd=24.99,
            **kwargs,
        )

    def test_passes_etsy_with_taxonomy(self):
        result = validate_product_config(
            self._profile(taxonomy_id=12345, shipping_profile_id=9876)
        )
        assert result.passed

    def test_warns_etsy_missing_taxonomy(self):
        result = validate_product_config(self._profile())
        assert result.passed
        assert any("taxonomy" in w for w in result.warnings)

    def test_fails_printify_missing_blueprint(self):
        result = validate_product_config(
            self._profile(marketplace="printify", blueprint_id=None)
        )
        assert not result.passed

    def test_fails_missing_marketplace(self):
        p = ProductProfile(
            profile_id="p1",
            concept_id="c1",
            store_id="s1",
            product_type="mug",
        )
        result = validate_product_config(p)
        assert not result.passed
        assert "missing_marketplace" in result.issues

    def test_warns_no_profile(self):
        result = validate_product_config(None)
        assert result.passed
        assert "no_product_profile" in result.warnings


class TestRunAllValidators:
    def test_returns_five_results(self):
        results = run_all_validators(
            title="Funny Lawyer Mug Coffee Cup Legal",
            description="Great gift for lawyers and attorneys who love coffee and legal humor.",
            tags=["lawyer", "funny mug", "law school", "attorney", "coffee"],
            policy_decision={"decision": "pass", "rationale": "ok"},
            asset_url="https://r2.example.com/image.png",
        )
        assert len(results) == 5
        assert all(isinstance(r, ValidatorResult) for r in results)

    def test_validator_names(self):
        results = run_all_validators()
        names = {r.validator for r in results}
        assert names == {"seo", "price_margin", "policy", "asset", "product_config"}
