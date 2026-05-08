from datetime import datetime, timezone

import pytest

from pod.contracts.queue import QueueMessage
from pod.queue.worker import ConceptIngestWorkflowHandler, run_forever


class FakeResponse:
    def raise_for_status(self) -> None:
        return None


class FakeHttp:
    def __init__(self):
        self.posts: list[dict] = []

    def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
        self.posts.append({"url": url, "headers": headers, "json": json})
        return FakeResponse()


def _message(**overrides) -> QueueMessage:
    return QueueMessage(
        message_id=overrides.get("message_id", "msg-1"),
        queue_name=overrides.get("queue_name", "concept_ingest"),
        store_id=overrides.get("store_id", "store-1"),
        correlation_id=overrides.get("correlation_id", "concept-1"),
        payload=overrides.get(
            "payload",
            {"concept_id": "concept-1", "concept_data": {"title": "Billable"}},
        ),
        enqueued_at=overrides.get("enqueued_at", datetime.now(timezone.utc)),
    )


def test_concept_ingest_handler_starts_listing_workflow():
    http = FakeHttp()
    handler = ConceptIngestWorkflowHandler(
        workflow_runner_api_url="http://workflow.test/",
        internal_api_token="token-1",
        default_store_id="default-store",
        http_client=http,
    )

    handler(_message())

    assert http.posts == [
        {
            "url": "http://workflow.test/workflows/listing/start",
            "headers": {"X-Token": "token-1"},
            "json": {
                "concept_id": "concept-1",
                "store_id": "store-1",
                "correlation_id": "concept-1",
                "idempotency_key": "msg-1",
                "concept_data": {"title": "Billable"},
            },
        }
    ]


def test_concept_ingest_handler_falls_back_to_correlation_and_default_store():
    http = FakeHttp()
    handler = ConceptIngestWorkflowHandler(
        workflow_runner_api_url="http://workflow.test",
        internal_api_token="token-1",
        default_store_id="default-store",
        http_client=http,
    )

    handler(
        _message(
            store_id=None,
            correlation_id="corr-1",
            payload={"title": "Fallback concept"},
        )
    )

    assert http.posts[0]["json"] == {
        "concept_id": "corr-1",
        "store_id": "default-store",
        "correlation_id": "corr-1",
        "idempotency_key": "msg-1",
        "concept_data": {"title": "Fallback concept"},
    }


def test_concept_ingest_handler_rejects_wrong_queue():
    handler = ConceptIngestWorkflowHandler(
        workflow_runner_api_url="http://workflow.test",
        internal_api_token="token-1",
        default_store_id="default-store",
        http_client=FakeHttp(),
    )

    with pytest.raises(RuntimeError, match="unsupported queue message"):
        handler(_message(queue_name="publish"))


def test_run_forever_requires_queue_url():
    with pytest.raises(RuntimeError, match="sqs_queue_url is required"):
        run_forever("", lambda _msg: None)


def test_run_forever_logs_poll_errors_and_continues(mocker):
    poll_once = mocker.patch("pod.queue.worker.poll_once")
    poll_once.side_effect = [RuntimeError("queue not ready"), 0]
    sleep = mocker.patch("pod.queue.worker.time.sleep")

    run_forever(
        "queue-url",
        lambda _msg: None,
        idle_delay_seconds=0.25,
        max_iterations=2,
    )

    assert poll_once.call_count == 2
    assert sleep.call_count == 2
