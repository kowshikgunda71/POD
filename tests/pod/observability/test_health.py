from pod.observability.health import internal_token_check, readiness, required_check


def test_required_check_reports_missing_values():
    assert required_check("token") == {"status": "ok"}
    assert required_check("") == {"status": "missing"}


def test_internal_token_check_rejects_missing_and_default_values():
    assert internal_token_check("") == {"status": "missing"}
    assert internal_token_check("changeme") == {
        "status": "error",
        "message": "internal API token uses a default placeholder",
    }
    assert internal_token_check("docker-local-token") == {
        "status": "error",
        "message": "internal API token uses a default placeholder",
    }
    assert internal_token_check("generated-test-token") == {"status": "ok"}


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
