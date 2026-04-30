---
name: listing_quality_auditor
description: Audit POD listing readiness before approval or publish; checks Etsy SEO, policy, asset, and evidence quality
version: 1.0.0
roles: [operator_concierge, evidence_bundle, seo_pre_processor]
recommended_hub_skills: [productivity/ocr-and-documents, research/llm-wiki]
---

# Listing Quality Auditor Skill

## Purpose

Use this skill when Daisy asks whether a concept/listing is ready to approve,
regenerate, block, or publish. This skill is stricter than `approval_concierge`:
it audits the listing as a marketplace artifact, not just as an approval item.

## Required Context

Call `approval_lookup` first. If available, also inspect:
- `concept_data`
- `design_spec`
- `seo_data`
- `policy_decision`
- `asset_preview_url`
- `hermes_runs`
- `evidence_bundle`

## Audit Checklist

### 1. Concept and Policy
- Confirm `ip_risk` is `low` or explicitly reviewed by Daisy.
- Confirm no real judge, court, law firm, law school, or legal brand is referenced.
- Confirm policy decision is not `fail`.
- If policy decision is `review`, recommend Daisy review before any publish action.

### 2. SEO Readiness
- Title should be readable, non-spammy, and include a long-tail buyer intent phrase.
- Etsy tags should be 13 or fewer and avoid trademarked terms.
- Tags should mix niche (`lawyer`, `attorney`, `law school`) and product intent (`gift`, `mug`, `shirt`, `poster`).
- Description should explain the joke without legal advice or misleading claims.

### 3. Design and Asset
- Asset preview must exist before recommending approval.
- Design text must be legible on the target product.
- Colors must contrast enough for thumbnail browsing.
- No tiny legal text, fake seals, official-looking marks, or court insignia.

### 4. Evidence and Auditability
- Confirm at least one Hermes audit reference exists for research and SEO.
- Confirm any low-confidence Hermes run is surfaced to Daisy.
- Confirm the evidence bundle can explain why the listing was approved.

## Output Format

Return:
```json
{
  "readiness": "approve_ready | regenerate_recommended | block_recommended | needs_human_review",
  "summary": "one sentence",
  "blocking_issues": [],
  "warnings": [],
  "recommended_edits": [],
  "requires_human_confirmation": true
}
```

## Rules

- Never recommend publish directly; recommend approval readiness only.
- If asset preview is missing, readiness must be `needs_human_review` or `regenerate_recommended`.
- If `ip_risk` is high or policy is fail, readiness must be `block_recommended`.
- Always include `requires_human_confirmation: true`.
