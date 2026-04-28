# RB-03: Canva Timeout Cascade

**Trigger:** design_render failures >3 within 10min (Alert A2)
**Owner:** Design Renderer

## Auto-executable steps
1. Switch to Pillow renderer for current queue: set `RENDERER=pillow` env flag, restart renderer workers
2. Re-test Canva health at T+30min: `GET /adapters/canva/health`

## Human-required steps
- Decide whether to mark Canva unhealthy for full hour (vs just current batch)
