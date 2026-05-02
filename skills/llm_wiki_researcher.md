---
name: llm_wiki_researcher
description: Structured interlinked-KB research for concept and niche discovery — triangulate sources before scoring
version: 1.0.0
roles: [research_coordinator, concept_batch_scorer]
source_skill: research/llm-wiki
---

# LLM Wiki Researcher Skill

## Purpose

Build a small, interlinked knowledge base for each research session rather than
returning a flat list of facts. This prevents hallucinated citations and keeps
concept scoring grounded in verifiable signals.

## Research Protocol

### Step 1 — Define the Niche Node
Create a root node: `{niche}: law-humor POD`.
Fields: `buyer_personas`, `price_range_usd`, `seasonal_signals`, `top_search_intents`.

### Step 2 — Competitive Scan
Link at least 3 competitor concept patterns to the root node.
For each: `title_pattern`, `tag_set`, `estimated_demand` (low/medium/high), `ip_risk`.

### Step 3 — Humor Taxonomy Check
Before finalizing a concept, locate it in the humor taxonomy:
- Wordplay / pun
- Situational irony
- Absurdist
- Self-deprecating (lawyer jokes)
- Pop-culture reference (needs IP check)

### Step 4 — Cross-Reference
Link the concept to at least one confirmed search signal (keyword volume estimate
or trending tag). Mark unverified links as `INFERRED`.

## Output Contract

```json
{
  "niche_node": {...},
  "competitor_patterns": [...],
  "humor_type": "wordplay|situational|absurdist|self_deprecating|pop_culture",
  "cross_references": [...],
  "confidence": 0.0
}
```

## Rules

- Never cite a specific court case, law firm, or real legal personality.
- Never mark a pop-culture reference as low IP risk without explicit rationale.
- If confidence < 0.65, flag for human review.
