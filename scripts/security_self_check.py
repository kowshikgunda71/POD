#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

from pod.security.self_check import run_security_self_check


def main() -> None:
    parser = argparse.ArgumentParser(description="Run POD Security Sentinel self-checks.")
    parser.add_argument("--scope", default="standard")
    args = parser.parse_args()

    print(json.dumps(run_security_self_check(scope=args.scope), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
