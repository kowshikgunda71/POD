#!/usr/bin/env bash
set -euo pipefail

if ! command -v hermes >/dev/null 2>&1; then
  echo "hermes CLI not found. Install Hermes Agent before running this script." >&2
  exit 1
fi

skills=(
  official/mcp/native-mcp
  official/note-taking/obsidian
  official/software-development/systematic-debugging
  official/software-development/test-driven-development
  official/software-development/requesting-code-review
  official/research/llm-wiki
  official/github/codebase-inspection
  official/productivity/ocr-and-documents
  official/devops/webhook-subscriptions
  official/mlops/inference/llama-cpp
  official/mlops/inference/vllm
  official/mlops/inference/outlines
  official/creative/architecture-diagram
)

for skill in "${skills[@]}"; do
  hermes skills install "$skill"
done

echo "Recommended POD Hermes skills installed. Start a new Hermes session or run /reset."
