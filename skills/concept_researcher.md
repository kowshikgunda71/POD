---
name: concept_researcher
description: Guide the research_coordinator agent in scoring law-humor concepts for quality, IP safety, and market fit
version: 1.0.0
roles: [research_coordinator]
---

# Concept Researcher Skill

## Purpose

Inject domain expertise into the research_coordinator Hermes agent for law-humor
niche concept evaluation. Use this skill when scoring concepts or deciding which
need paid escalation vs. local processing.

## Law-Humor Niche Knowledge

### High-Performing Themes (market_fit > 0.75)
- Bar exam survival humor (universal lawyer experience)
- Billable hours jokes (relatable to all attorneys)
- Lawyer gifts for specific practice areas (tax law, IP law, family law)
- Law school graduation/survival humor
- Legal Latin phrases with modern twist (habeas corpus, res ipsa loquitur)
- Judge/courtroom situational humor

### Risky IP Zones (always flag, IP risk = high)
- Specific case citations or rulings (could misrepresent law)
- Trademarked legal brand names (LexisNexis, Westlaw, etc.)
- Specific court or bar association references
- Parody of real named judges or attorneys

### Medium Risk (IP risk = medium — flag for review)
- Generic "Supreme Court" references (no specific justices)
- Law school names as humor backdrop (check trademark status)
- "I object!" and other TV legal phrases (may have trademark issues)

## Scoring Rubric

```
concept_score output:
  score: 0.0-1.0 (weighted average below)
  ip_risk: low | medium | high
  humor_strength: low | medium | high
  market_fit: 0.0-1.0
  originality: 0.0-1.0

Weights:
  humor_strength: 0.30
  market_fit: 0.30
  originality: 0.25
  ip_safety (1 - ip_risk_penalty): 0.15

ip_risk_penalty: low=0.0, medium=0.2, high=0.5
```

## Escalation Decision Tree

```
score >= 0.75 AND ip_risk = low → local processing (hermes-primary)
score 0.65-0.75 OR ip_risk = medium → judge tier (Claude Sonnet 4.6)
score < 0.65 OR ip_risk = high → escalate to judge-escalation (Claude Opus 4.7)
```

## Tag Enrichment Rules

- Always include niche qualifier: "lawyer", "attorney", "law school", "legal"
- Mix intent signals: "gift", "funny", "humor", "mug", "tshirt", "poster"
- Include occasion tags when applicable: "graduation", "bar exam", "promotion"
- Max 13 tags for Etsy — prioritize long-tail over generic
- Avoid trademarked terms in tags

## Output Quality Checklist

Before returning from research_coordinator, verify:
- [ ] All concept_ids are valid format (not empty strings)
- [ ] ip_risk explicitly stated for every concept
- [ ] escalation_needed matches lowest-scoring concept's threshold
- [ ] rationale explains the IP risk assessment, not just the score
- [ ] Never cite specific real court cases or judicial opinions
