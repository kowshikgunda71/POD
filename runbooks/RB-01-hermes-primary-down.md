# RB-01: Hermes Primary Down

**Trigger:** DeepInfra health-probe red >5min OR fallback rate >25%/h (Alert A4)
**Owner:** Hermes proxy

## Auto-executable steps
1. Re-run health probe: `curl -X POST http://localhost:8001/hermes/health`
2. Pause Hermes-bound queues: set `pod:queue:qa_policy:paused 1` in Redis
3. Switch primary to fallback: edit `config/litellm.yaml` → set `model: anthropic/claude-haiku-4-5-20251001` as primary, rolling restart LangGraph workers

## Human-required steps
- Decide whether to extend bridge usage (DeepInfra) or wait for Ollama local recovery
- If bridge is persistently down: evaluate DGX Spark or wait for M5 Ultra local mode
