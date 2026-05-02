---
name: web_researcher
description: Free web search via DuckDuckGo for trend signals, competitor research, and Etsy niche discovery — no API key required
version: 1.0.0
roles: [research_coordinator, concept_batch_scorer]
source_skill: research/duckduckgo-search
---

# Web Researcher Skill

## Purpose

Use DuckDuckGo search to gather real-world trend signals for law-humor concept
scoring without requiring API credentials. Use this to validate demand signals
before committing to a concept.

## Search Strategy

### For Etsy Niche Research
Query patterns that work:
- `site:etsy.com "lawyer mug" best seller`
- `"attorney gift" funny -trademark`
- `"law school graduation gift" Etsy 2026`

Extract from results:
- Top listing titles (reveals what buyers click)
- Price points in the $15–$45 range
- Tags that appear consistently

### For Trend Validation
Use news search for seasonal signals:
- Bar exam results months (July, February) → gift purchase spike
- Law school graduation (May–June) → gift demand
- Major Supreme Court decisions → topical humor demand

### For IP Risk Signals
Search for trademark and copyright red flags:
- `"<phrase>" trademark`
- `"<brand name>" cease and desist`
- `"<character name>" copyright owner`

## Usage Pattern

1. Form 2–3 targeted queries from the concept title and description.
2. Run searches and collect top 5 results per query.
3. Extract demand signals: high / medium / low based on result density and recency.
4. Feed signals into `concept_score` or `concept_score_batch` tool.

## Output Contract

```json
{
  "queries_run": ["string"],
  "demand_signal": "high|medium|low",
  "seasonal_relevance": "string",
  "ip_red_flags": [],
  "top_competitor_titles": [],
  "confidence": 0.0
}
```

## Rules

- Never fabricate search results. If no results found, return `demand_signal: "unknown"`.
- Treat news results older than 6 months as low-weight signals.
- IP red flags from search always require `security_sentinel` review before scoring low.
