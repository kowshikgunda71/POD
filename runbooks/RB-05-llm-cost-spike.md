# RB-05: LLM Cost Spike

**Trigger:** llm_cost_usd_daily >$15 (2× expected $7-8/week MVP budget) (Alert A5)
**Owner:** Cost reporter

## Auto-executable steps
1. Identify top-cost agent role: `GET /costs/daily` — sort by role descending
2. Surface in dashboard: render cost_by_tier chart for Daisy review

## Human-required steps
- Decide: throttle agent calls | downsize model (Phi-4-mini per §11.6.5) | accept cost spike
