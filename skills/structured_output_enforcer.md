---
name: structured_output_enforcer
description: Enforce strict Pydantic-compatible JSON output contracts — retry and validate before returning
version: 1.0.0
roles: [research_coordinator, design_brief_normalizer, seo_pre_processor, listing_quality_auditor, concept_batch_scorer]
source_skill: mlops/inference/outlines + mlops/instructor
---

# Structured Output Enforcer Skill

## Purpose

Every Hermes role must return JSON that validates against its contract.
This skill makes that discipline explicit and provides self-repair instructions
when the first output attempt fails validation.

## Output Generation Protocol

### Step 1 — Draft JSON
Generate the response as strict JSON. No markdown fences. No explanation text
outside the JSON object. No trailing commas.

### Step 2 — Self-Validate
Before returning, mentally walk through the contract schema:
- All required fields present?
- Types correct (float not int where float expected)?
- Lists are arrays, not comma-separated strings?
- Enums use only allowed values?
- No `null` where the contract requires a string?

### Step 3 — Self-Repair (if validation fails)
If you detect a schema violation:
1. Identify the exact field that is wrong.
2. Fix only that field.
3. Re-validate the full object.
4. Maximum 2 self-repair attempts before returning with `validation_warning: true`.

### Step 4 — Confidence Calibration
Set `confidence_score` based on:
- 0.85–1.0: all fields filled from real tool results
- 0.65–0.84: some fields inferred or estimated
- < 0.65: trigger `escalation_recommended: true`

## Rules

- Never return a response that omits `confidence_score`.
- Never wrap JSON in markdown code fences.
- If a required field is genuinely unknown, use `null` and add it to a
  `missing_fields` array in the top-level object.
- `escalation_recommended` must be a boolean, never a string.
