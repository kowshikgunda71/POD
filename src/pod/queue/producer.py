import boto3
import structlog
from pod.contracts.queue import QueueMessage

log = structlog.get_logger()


def enqueue(msg: QueueMessage, queue_url: str) -> str:
    sqs = boto3.client("sqs")
    response = sqs.send_message(
        QueueUrl=queue_url,
        MessageBody=msg.model_dump_json(),
        MessageDeduplicationId=msg.message_id,
        MessageGroupId=msg.queue_name,
    )
    msg_id = response["MessageId"]
    log.info(
        "queue.enqueued",
        message_id=msg.message_id,
        queue=msg.queue_name,
        sqs_message_id=msg_id,
    )
    return msg_id
