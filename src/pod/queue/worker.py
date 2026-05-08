import argparse
import time

import httpx
import structlog

from pod.config import Settings
from pod.contracts.queue import QueueMessage
from pod.queue.consumer import poll_once

log = structlog.get_logger()


class ConceptIngestWorkflowHandler:
    def __init__(
        self,
        workflow_runner_api_url: str,
        internal_api_token: str,
        default_store_id: str,
        http_client: httpx.Client | None = None,
    ):
        self._workflow_runner_api_url = workflow_runner_api_url.rstrip("/")
        self._internal_api_token = internal_api_token
        self._default_store_id = default_store_id
        self._http = http_client or httpx.Client(timeout=30.0)

    def __call__(self, msg: QueueMessage) -> None:
        if msg.queue_name != "concept_ingest":
            raise RuntimeError(f"unsupported queue message: {msg.queue_name}")

        concept_id = str(msg.payload.get("concept_id") or msg.correlation_id)
        concept_data = msg.payload.get("concept_data")
        if not isinstance(concept_data, dict):
            concept_data = msg.payload

        response = self._http.post(
            f"{self._workflow_runner_api_url}/workflows/listing/start",
            headers={"X-Token": self._internal_api_token},
            json={
                "concept_id": concept_id,
                "store_id": msg.store_id or self._default_store_id,
                "correlation_id": msg.correlation_id,
                "idempotency_key": msg.message_id,
                "concept_data": concept_data,
            },
        )
        response.raise_for_status()
        log.info(
            "queue.worker.workflow_started",
            concept_id=concept_id,
            correlation_id=msg.correlation_id,
            message_id=msg.message_id,
        )


def build_handler_from_settings() -> ConceptIngestWorkflowHandler:
    settings = Settings()  # pyright: ignore[reportCallIssue]
    return ConceptIngestWorkflowHandler(
        workflow_runner_api_url=settings.workflow_runner_api_url,
        internal_api_token=settings.internal_api_token,
        default_store_id=settings.store_id,
    )


def run_forever(
    queue_url: str,
    handler,
    *,
    max_messages: int = 10,
    idle_delay_seconds: float = 1.0,
    max_iterations: int | None = None,
) -> None:
    if not queue_url:
        raise RuntimeError("sqs_queue_url is required for queue worker")

    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        iterations += 1
        try:
            processed = poll_once(queue_url, handler, max_messages=max_messages)
        except Exception as exc:
            log.error("queue.worker.poll_failed", error=str(exc))
            time.sleep(idle_delay_seconds)
            continue
        if processed == 0:
            time.sleep(idle_delay_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the POD concept-ingest worker")
    parser.add_argument("--max-messages", type=int, default=10)
    parser.add_argument("--idle-delay-seconds", type=float, default=1.0)
    args = parser.parse_args()

    settings = Settings()  # pyright: ignore[reportCallIssue]
    run_forever(
        settings.sqs_queue_url,
        build_handler_from_settings(),
        max_messages=args.max_messages,
        idle_delay_seconds=args.idle_delay_seconds,
    )


if __name__ == "__main__":
    main()
