from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]

MCP_REQUIRED_TOOLS = {
    "system_health",
    "queue_stats",
    "approval_list",
    "approval_lookup",
    "cost_summary",
    "audit_tail",
    "runbook_list",
    "concept_list",
    "listing_quality_audit",
    "model_cutover_checklist",
    "security_self_check",
    "self_healing_plan",
}

MCP_FORBIDDEN_TOOLS = {
    "incident_note",
    "queue_pause",
    "queue_purge",
    "pg_query",
    "redis_write",
    "etsy_create_listing",
    "printify_publish",
}

CRITICAL_FILES = [
    "src/pod/hermes/api.py",
    "src/pod/hermes/invoke.py",
    "src/pod/hermes/tools.py",
    "src/pod/hermes/prompts.py",
    "src/pod/sidecar/mcp_server.py",
    "src/pod/sidecar/operator_tools.py",
    "src/pod/observability/logging.py",
    "src/pod/observability/health.py",
    "hermes-agent-config/mcp.yaml",
]


@dataclass(frozen=True)
class Finding:
    check: str
    severity: str
    summary: str
    evidence: dict[str, Any]
    safe_auto_heal: str | None = None
    requires_human_confirmation: bool = False

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "check": self.check,
            "severity": self.severity,
            "summary": self.summary,
            "evidence": self.evidence,
            "requires_human_confirmation": self.requires_human_confirmation,
        }
        if self.safe_auto_heal:
            payload["safe_auto_heal"] = self.safe_auto_heal
        return payload


def _read_text(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text()


def _status(findings: list[Finding]) -> str:
    severities = {finding.severity for finding in findings}
    if "critical" in severities:
        return "critical"
    if "warning" in severities:
        return "warning"
    return "healthy"


def _check_critical_files() -> list[Finding]:
    findings: list[Finding] = []
    for relative_path in CRITICAL_FILES:
        if not (REPO_ROOT / relative_path).exists():
            findings.append(
                Finding(
                    check="critical_file_exists",
                    severity="critical",
                    summary=f"Security-critical file is missing: {relative_path}",
                    evidence={"path": relative_path},
                    requires_human_confirmation=True,
                )
            )
    return findings


def _check_mcp_config() -> list[Finding]:
    findings: list[Finding] = []
    config_path = "hermes-agent-config/mcp.yaml"
    try:
        config = _read_text(config_path)
    except FileNotFoundError:
        return [
            Finding(
                check="mcp_config_present",
                severity="critical",
                summary="Hermes MCP config is missing.",
                evidence={"path": config_path},
                requires_human_confirmation=True,
            )
        ]

    if "mcp_servers:" not in config or "mcpServers:" in config:
        findings.append(
            Finding(
                check="mcp_config_shape",
                severity="critical",
                summary="Hermes MCP config must use documented mcp_servers shape only.",
                evidence={"path": config_path},
                requires_human_confirmation=True,
            )
        )

    if "resources: false" not in config or "prompts: false" not in config:
        findings.append(
            Finding(
                check="mcp_wrappers_disabled",
                severity="warning",
                summary="MCP resource/prompt wrapper tools should stay disabled for POD sidecar.",
                evidence={
                    "resources_false": "resources: false" in config,
                    "prompts_false": "prompts: false" in config,
                },
                requires_human_confirmation=True,
            )
        )

    missing_tools = sorted(
        tool for tool in MCP_REQUIRED_TOOLS if f"- {tool}" not in config
    )
    if missing_tools:
        findings.append(
            Finding(
                check="mcp_required_tool_allowlist",
                severity="warning",
                summary="MCP allowlist is missing expected read-only/security tools.",
                evidence={"missing_tools": missing_tools},
                requires_human_confirmation=True,
            )
        )

    exposed_forbidden = sorted(
        tool for tool in MCP_FORBIDDEN_TOOLS if f"- {tool}" in config
    )
    if exposed_forbidden:
        findings.append(
            Finding(
                check="mcp_forbidden_tool_absent",
                severity="critical",
                summary="MCP allowlist exposes forbidden mutation-capable tools.",
                evidence={"forbidden_tools": exposed_forbidden},
                requires_human_confirmation=True,
            )
        )

    return findings


def _check_readiness_and_logging_contracts() -> list[Finding]:
    findings: list[Finding] = []
    service_files = [
        "src/pod/approval/api.py",
        "src/pod/hermes/api.py",
        "src/pod/workflows/runner.py",
        "src/pod/sidecar/mcp_server.py",
    ]
    for relative_path in service_files:
        text = _read_text(relative_path)
        if '@app.get("/ready")' not in text:
            findings.append(
                Finding(
                    check="ready_endpoint_present",
                    severity="warning",
                    summary=f"Service file lacks /ready endpoint: {relative_path}",
                    evidence={"path": relative_path},
                    requires_human_confirmation=True,
                )
            )
        if "install_request_logging" not in text:
            findings.append(
                Finding(
                    check="request_logging_installed",
                    severity="warning",
                    summary=f"Service file lacks request logging middleware: {relative_path}",
                    evidence={"path": relative_path},
                    requires_human_confirmation=True,
                )
            )
    return findings


def _check_gitignore_secret_hygiene() -> list[Finding]:
    gitignore = _read_text(".gitignore") if (REPO_ROOT / ".gitignore").exists() else ""
    required_ignored = [".env", "hermes-agent-config/context.md", "AGENTS.md"]
    missing = [entry for entry in required_ignored if entry not in gitignore]
    if not missing:
        return []
    return [
        Finding(
            check="secret_and_memory_files_ignored",
            severity="critical",
            summary="Secret or generated memory files are not ignored by git.",
            evidence={"missing_gitignore_entries": missing},
            requires_human_confirmation=True,
        )
    ]


async def security_self_check(scope: str = "standard") -> dict[str, Any]:
    findings = [
        *_check_critical_files(),
        *_check_mcp_config(),
        *_check_readiness_and_logging_contracts(),
        *_check_gitignore_secret_hygiene(),
    ]
    return {
        "status": _status(findings),
        "scope": scope,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "findings": [finding.as_dict() for finding in findings],
        "summary": "No security sentinel findings."
        if not findings
        else f"{len(findings)} finding(s) need attention.",
    }


def _base_healing_actions(include_commands: bool) -> list[dict[str, Any]]:
    actions = [
        {
            "id": "regenerate_operator_context",
            "title": "Regenerate ignored Hermes operator context",
            "safe_auto_apply": True,
            "reason": "Context is generated local state and can be recreated without mutating production systems.",
        },
        {
            "id": "run_full_tests",
            "title": "Run the full pytest suite",
            "safe_auto_apply": False,
            "requires_human_confirmation": False,
            "reason": "Verifies repair behavior before deployment.",
        },
        {
            "id": "reload_hermes_mcp",
            "title": "Reload Hermes Agent MCP config",
            "safe_auto_apply": False,
            "requires_human_confirmation": True,
            "reason": "Touches the operator session, so Daisy should know it is happening.",
        },
        {
            "id": "rotate_tokens",
            "title": "Rotate internal and provider tokens if exposure is suspected",
            "safe_auto_apply": False,
            "requires_human_confirmation": True,
            "reason": "Credential rotation is safe but operationally stateful.",
        },
    ]
    if include_commands:
        actions[0]["command"] = (
            "uv run python -m pod.sidecar.operator_context --store-id store-1"
        )
        actions[1]["command"] = "uv run pytest -q"
        actions[2]["command"] = "Run /reload-mcp inside Hermes Agent"
        actions[3]["command"] = (
            "Rotate credentials in the secret store, then restart affected services"
        )
    return actions


async def self_healing_plan(
    scope: str = "standard", include_commands: bool = True
) -> dict[str, Any]:
    check = await security_self_check(scope=scope)
    actions = _base_healing_actions(include_commands=include_commands)
    return {
        "status": check["status"],
        "scope": scope,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "findings": check["findings"],
        "safe_auto_actions": [
            action for action in actions if action.get("safe_auto_apply")
        ],
        "manual_confirmation_required": [
            action for action in actions if action.get("requires_human_confirmation")
        ],
        "verification_actions": [
            action
            for action in actions
            if not action.get("safe_auto_apply")
            and not action.get("requires_human_confirmation")
        ],
        "requires_human_confirmation": any(
            finding.get("requires_human_confirmation") for finding in check["findings"]
        ),
    }


async def apply_safe_self_healing(store_id: str = "store-1") -> dict[str, Any]:
    from pod.sidecar.operator_context import write_context_file

    path = await write_context_file(store_id=store_id)
    return {
        "applied": [
            {
                "id": "regenerate_operator_context",
                "path": str(path),
            }
        ]
    }


def run_security_self_check(scope: str = "standard") -> dict[str, Any]:
    return asyncio.run(security_self_check(scope=scope))


def run_self_healing_plan(
    scope: str = "standard", include_commands: bool = True
) -> dict[str, Any]:
    return asyncio.run(
        self_healing_plan(scope=scope, include_commands=include_commands)
    )
