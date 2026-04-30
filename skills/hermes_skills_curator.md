---
name: hermes_skills_curator
description: Choose, install, prune, and maintain Hermes Skills Hub skills for POD without bloating context or adding unsafe workflows
version: 1.0.0
roles: [operator_concierge]
recommended_hub_skills: [mcp/native-mcp, note-taking/obsidian, research/llm-wiki]
---

# Hermes Skills Curator Skill

## Purpose

Use this when Daisy asks what Hermes Agent skills to install, remove, or create
for POD. The goal is a small useful skill set, not a giant skill hoard.

## Selection Criteria

Install a hub skill only if it satisfies at least one condition:
- It connects Hermes to POD infrastructure (`mcp/native-mcp`, `obsidian`).
- It improves safety or verification (`systematic-debugging`, `requesting-code-review`).
- It supports model cutover (`llama-cpp`, `vllm`, `outlines`).
- It reduces manual operator work (`webhook-subscriptions`, `ocr-and-documents`).

Avoid skills that:
- Add social posting or marketplace mutations before approval gates exist.
- Require API keys we have not configured.
- Are creative but unrelated to POD product generation or operator visibility.
- Duplicate a POD-specific skill already maintained in this repo.

## Review Cadence

Every seven days or after a major feature:
1. List installed Hermes skills.
2. Identify unused or overlapping skills.
3. Check whether any POD-specific skill should be updated from a lesson learned.
4. Keep a short note in Obsidian describing adds/removals and why.

## Recommended POD Bundle

Core:
- `mcp/native-mcp`
- `note-taking/obsidian`
- `software-development/systematic-debugging`
- `software-development/test-driven-development`
- `software-development/requesting-code-review`

Knowledge:
- `research/llm-wiki`
- `productivity/ocr-and-documents`

Hardware cutover:
- `mlops/inference/llama-cpp`
- `mlops/inference/vllm`
- `mlops/inference/outlines`

## Output Format

Return:
```json
{
  "install_now": [],
  "install_later": [],
  "do_not_install": [],
  "custom_pod_skills_to_update": [],
  "reasoning": "short summary"
}
```
