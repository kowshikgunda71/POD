---
name: trademark_screener
description: Passive brand safety recon for law-humor concepts — check domain, copyright, and trademark signals without external APIs
version: 1.0.0
roles: [security_sentinel, listing_quality_auditor]
source_skill: security/domain-intel
---

# Trademark Screener Skill

## Purpose

Before any concept is approved or published, run a passive trademark and brand
safety screen. This catches high-risk phrases, character names, and brand marks
that could result in an Etsy IP takedown or legal notice.

## Screening Checklist

### 1. Character and Likeness Check
Flag if the concept title or design text contains:
- Named fictional characters (Harvey Specter, Saul Goodman, Elle Woods, etc.)
- Named real lawyers, judges, or legal personalities
- Names of real law firms, bar associations, or legal publications

Action if flagged: `ip_risk: high`, escalate to human.

### 2. Phrase Trademark Check
Flag phrases that are commonly trademarked in the gift/novelty space:
- "Keep Calm and..." variants
- "Make [X] Great Again"
- TV show catchphrases ("Better Call...", "Suits up", etc.)
- Any phrase with ™ or ® in competitor listings

Action if flagged: `ip_risk: medium`, recommend rephrasing.

### 3. Legal Imagery Check
Flag design specs that include:
- Official court seals or government insignia
- ABA (American Bar Association) logo or wordmark
- Any state bar logo
- Judge's gavel combined with specific court name

Action if flagged: `ip_risk: high`, escalate.

### 4. Domain / Brand Availability Signal
For new brand phrases, check if the exact phrase is:
- A registered domain (signal of commercial claim)
- A LinkedIn company page title
- A Etsy shop name

If found: add to `ip_flags` as advisory, not blocking.

## Output Contract

```json
{
  "concept_id": "string",
  "ip_risk": "low|medium|high",
  "flags": [
    {"type": "character|phrase|imagery|domain", "detail": "string", "severity": "advisory|block"}
  ],
  "rationale": "string",
  "requires_human_confirmation": false,
  "safe_to_proceed": true
}
```

## Rules

- `ip_risk: high` always sets `safe_to_proceed: false`.
- `ip_risk: medium` sets `requires_human_confirmation: true`.
- Never clear a flag automatically — only a human can resolve a `block` severity flag.
- Passive checks only — no live API calls to USPTO or copyright office.
