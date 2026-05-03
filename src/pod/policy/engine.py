import re
from dataclasses import dataclass
from typing import Literal


@dataclass
class PolicyResult:
    decision: Literal["pass", "fail", "review"]
    rationale: str
    checked_rules: list[str]


_HARD_FAIL_PATTERNS = [
    (r"\b(kill|murder|blood|gore|violence)\b", "violence-prohibited"),
    (r"\b(hate|nazi|racist|slur)\b", "hate-speech-prohibited"),
    (r"\b(copyright|©|trademark|™)\b", "ip-claim-present"),
]

_REVIEW_PATTERNS = [
    (r"\b(suits|better call saul|ally mcbeal|boston legal)\b", "potential-trademark"),
    (r"(tv show|movie|film|series)", "media-reference"),
]


def check_policy(content: str, tags: list[str]) -> PolicyResult:
    text = (content + " " + " ".join(tags)).lower()
    checked_rules: list[str] = []

    for pattern, rule in _HARD_FAIL_PATTERNS:
        checked_rules.append(rule)
        if re.search(pattern, text, re.IGNORECASE):
            return PolicyResult(
                decision="fail",
                rationale=f"Hard fail: matched rule '{rule}'",
                checked_rules=checked_rules,
            )

    for pattern, rule in _REVIEW_PATTERNS:
        checked_rules.append(rule)
        if re.search(pattern, text, re.IGNORECASE):
            return PolicyResult(
                decision="review",
                rationale=f"Needs review: matched rule '{rule}'",
                checked_rules=checked_rules,
            )

    return PolicyResult(
        decision="pass",
        rationale="No policy violations detected",
        checked_rules=checked_rules,
    )
