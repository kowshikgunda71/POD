# Recommended Hermes Skills for POD

Source check: NousResearch Hermes Agent docs and bundled skills catalog, reviewed 2026-04-30.

## Install First

These skills are directly useful for POD while hardware is pending:

| Priority | Skill | Why POD needs it |
| --- | --- | --- |
| 1 | `mcp/native-mcp` | Connect Hermes Agent to POD's read-only Operator MCP server at `http://localhost:8002/mcp`. |
| 1 | `note-taking/obsidian` | Read and write POD architecture, runbook, incident, and graph notes in the Obsidian vault. |
| 1 | `software-development/systematic-debugging` | Use for queue stalls, Hermes failures, provider errors, and workflow regressions. |
| 1 | `software-development/test-driven-development` | Keep all POD behavior changes test-first. |
| 1 | `software-development/requesting-code-review` | Pre-commit review before shipping changes to the autopilot. |
| 2 | `research/llm-wiki` | Maintain a persistent project knowledge base from graphify, runbooks, and source docs. |
| 2 | `github/codebase-inspection` | Quickly inspect repo size, language mix, and code hotspots before refactors. |
| 2 | `productivity/ocr-and-documents` | Extract requirements from DOCX/PDF handoffs, vendor docs, and marketplace policy documents. |
| 2 | `devops/webhook-subscriptions` | Later: event-driven agent activation from approval, queue, or deployment events. |
| 3 | `mlops/inference/llama-cpp` | Prepare local GGUF inference experiments on Apple Silicon. |
| 3 | `mlops/inference/vllm` | Prepare Linux/GPU serving path if the hardware path shifts to DGX or cloud GPU. |
| 3 | `mlops/inference/outlines` | Force valid JSON outputs for Hermes contracts and adapter payloads. |
| 3 | `creative/architecture-diagram` | Generate operator-facing architecture and incident diagrams. |

## Optional Later

| Skill | When to install |
| --- | --- |
| `research/arxiv` | If we start benchmarking open model, agent, or marketplace-ranking research papers. |
| `media/youtube-content` | If product/business research starts coming from YouTube videos. |
| `github/github-pr-workflow` | Once POD moves from local commits to PR-based workflow. |
| `github/github-issues` | Once backlog tracking moves into GitHub Issues. |
| `creative/popular-web-designs` | If we build a visual operator dashboard. |

## Install Commands

Run these from a shell where the `hermes` CLI is installed:

```bash
hermes skills install official/mcp/native-mcp
hermes skills install official/note-taking/obsidian
hermes skills install official/software-development/systematic-debugging
hermes skills install official/software-development/test-driven-development
hermes skills install official/software-development/requesting-code-review
hermes skills install official/research/llm-wiki
hermes skills install official/github/codebase-inspection
hermes skills install official/productivity/ocr-and-documents
hermes skills install official/devops/webhook-subscriptions
hermes skills install official/mlops/inference/llama-cpp
hermes skills install official/mlops/inference/vllm
hermes skills install official/mlops/inference/outlines
hermes skills install official/creative/architecture-diagram
```

If Hermes reports a path mismatch, search first:

```bash
hermes skills search native-mcp
hermes skills search obsidian
hermes skills search outlines
```

## Usage Pattern for POD

1. Start the POD Hermes API: `uv run uvicorn pod.hermes.api:app --host 0.0.0.0 --port 8002`.
2. Merge `hermes-agent-config/mcp.yaml` into `~/.hermes/config.yaml` and run `/reload-mcp`.
3. Load `ops_copilot` for incidents and `approval_concierge` for approval reviews.
4. Load `obsidian` or `llm-wiki` when the operator asks historical or architecture questions.
5. Load `model_cutover_planner` before changing inference providers or routing.
6. For scheduled checks, use `uv run python -m pod.sidecar.operator_context --snapshot-only` as the Hermes cron script input.
