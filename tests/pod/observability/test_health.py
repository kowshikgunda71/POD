from pod.observability.health import readiness, required_check


def test_required_check_reports_missing_values():
    assert required_check("token") == {"status": "ok"}
    assert required_check("") == {"status": "missing"}


def test_readiness_returns_503_when_any_check_fails():
    status_code, payload = readiness(
        {
            "database": {"status": "ok"},
            "telegram": {"status": "missing"},
        }
    )

    assert status_code == 503
    assert payload["status"] == "not_ready"
    assert payload["checks"]["telegram"] == {"status": "missing"}
