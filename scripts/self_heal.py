#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json

from pod.security.self_check import apply_safe_self_healing, self_healing_plan


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Create or apply POD safe self-healing actions.")
    parser.add_argument("--scope", default="standard")
    parser.add_argument("--store-id", default="store-1")
    parser.add_argument(
        "--apply-safe",
        action="store_true",
        help="Apply only local, reversible, non-destructive repairs.",
    )
    args = parser.parse_args()

    plan = await self_healing_plan(scope=args.scope, include_commands=True)
    if args.apply_safe:
        plan["applied"] = await apply_safe_self_healing(store_id=args.store_id)
    print(json.dumps(plan, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(_main())
