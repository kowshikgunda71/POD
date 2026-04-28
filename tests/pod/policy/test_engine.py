from pod.policy.engine import check_policy


def test_clean_concept_passes():
    result = check_policy("A funny lawyer joke about billable hours", [])
    assert result.decision == "pass"


def test_trademark_triggers_review():
    result = check_policy("Suits - The TV Show lawyer mug", [])
    assert result.decision in ("review", "fail")


def test_explicit_violence_fails():
    result = check_policy("kill all lawyers blood shirt", [])
    assert result.decision == "fail"


def test_policy_result_has_checked_rules():
    result = check_policy("Attorney jokes tee", [])
    assert len(result.checked_rules) > 0


def test_hate_speech_fails():
    result = check_policy("nazi lawyer parody", [])
    assert result.decision == "fail"
