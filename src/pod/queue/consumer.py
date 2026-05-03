import json
import boto3
import structlog
from pod.contracts.queue import QueueMessage

log = structlog.get_logger()

# Threshold at which we treat a message as approaching its DLQ move
_DLQ_WARN_THRESHOLD = 3


def poll_once(queue_url: str, handler, max_messages: int = 10) -> int:
    sqs = boto3.client("sqs")
    response = sqs.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=max_messages,
        WaitTimeSeconds=20,
        AttributeNames=["ApproximateReceiveCount"],
    )
    messages = response.get("Messages", [])
    processed = 0
    for raw in messages:
        receive_count = int(
            raw.get("Attributes", {}).get("ApproximateReceiveCount", "1")
        )
        receipt = raw.get("ReceiptHandle")

        if receive_count >= _DLQ_WARN_THRESHOLD:
            log.warning(
                "queue.consumer.near_dlq",
                receive_count=receive_count,
                threshold=_DLQ_WARN_THRESHOLD,
                receipt_handle=receipt,
            )

        try:
            body = json.loads(raw["Body"])
            msg = QueueMessage(**body)  # validates schema — fail loud
            handler(msg)
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
            processed += 1
        except Exception as exc:
            log.error(
                "queue.consumer.error",
                error=str(exc),
                receive_count=receive_count,
                receipt_handle=receipt,
            )
            # Do NOT delete — let it go to DLQ after visibility timeout
    return processed
