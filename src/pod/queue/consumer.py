import json
import boto3
import structlog
from pod.contracts.queue import QueueMessage

log = structlog.get_logger()


def poll_once(queue_url: str, handler, max_messages: int = 10) -> int:
    sqs = boto3.client("sqs")
    response = sqs.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=max_messages,
        WaitTimeSeconds=20,
    )
    messages = response.get("Messages", [])
    processed = 0
    for raw in messages:
        try:
            body = json.loads(raw["Body"])
            msg = QueueMessage(**body)  # validates schema — fail loud
            handler(msg)
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=raw["ReceiptHandle"])
            processed += 1
        except Exception as exc:
            log.error("queue.consumer.error", error=str(exc),
                      receipt_handle=raw.get("ReceiptHandle"))
            # Do NOT delete — let it go to DLQ after visibility timeout
    return processed
