from datetime import datetime, timezone

from pod.contracts.queue import QueueMessage
from pod.queue.consumer import poll_once
from pod.queue.producer import enqueue


class FakeSQS:
    def __init__(self, messages=None):
        self.messages = messages or []
        self.sent = []
        self.deleted = []

    def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"MessageId": "sqs-message-1"}

    def receive_message(self, **kwargs):
        self.received = kwargs
        return {"Messages": self.messages}

    def delete_message(self, **kwargs):
        self.deleted.append(kwargs)


def _message(**overrides) -> QueueMessage:
    return QueueMessage(
        message_id=overrides.get("message_id", "msg-1"),
        queue_name=overrides.get("queue_name", "concept_ingest"),
        store_id=overrides.get("store_id", "store-1"),
        correlation_id=overrides.get("correlation_id", "corr-1"),
        payload=overrides.get("payload", {"concept": "billable hours"}),
        enqueued_at=overrides.get("enqueued_at", datetime.now(timezone.utc)),
    )


def test_enqueue_sets_fifo_deduplication_and_group_fields(mocker):
    sqs = FakeSQS()
    mocker.patch("pod.queue.producer.boto3.client", return_value=sqs)
    msg = _message()

    msg_id = enqueue(msg, "https://sqs.example/queue.fifo")

    assert msg_id == "sqs-message-1"
    assert sqs.sent == [
        {
            "QueueUrl": "https://sqs.example/queue.fifo",
            "MessageBody": msg.model_dump_json(),
            "MessageDeduplicationId": "msg-1",
            "MessageGroupId": "concept_ingest",
        }
    ]


def test_poll_once_deletes_message_after_successful_handler(mocker):
    msg = _message()
    sqs = FakeSQS(
        [
            {
                "Body": msg.model_dump_json(),
                "ReceiptHandle": "receipt-1",
                "Attributes": {"ApproximateReceiveCount": "1"},
            }
        ]
    )
    mocker.patch("pod.queue.consumer.boto3.client", return_value=sqs)
    handled = []

    processed = poll_once("queue-url", handled.append, max_messages=1)

    assert processed == 1
    assert handled == [msg]
    assert sqs.received["AttributeNames"] == ["ApproximateReceiveCount"]
    assert sqs.deleted == [{"QueueUrl": "queue-url", "ReceiptHandle": "receipt-1"}]


def test_poll_once_keeps_message_when_handler_fails(mocker):
    msg = _message()
    sqs = FakeSQS(
        [
            {
                "Body": msg.model_dump_json(),
                "ReceiptHandle": "receipt-1",
                "Attributes": {"ApproximateReceiveCount": "3"},
            }
        ]
    )
    mocker.patch("pod.queue.consumer.boto3.client", return_value=sqs)

    def fail(_msg):
        raise RuntimeError("nope")

    processed = poll_once("queue-url", fail, max_messages=1)

    assert processed == 0
    assert sqs.deleted == []


def test_poll_once_keeps_message_when_schema_is_invalid(mocker):
    sqs = FakeSQS(
        [
            {
                "Body": '{"message_id": "msg-1", "queue_name": "not-real"}',
                "ReceiptHandle": "receipt-1",
                "Attributes": {"ApproximateReceiveCount": "1"},
            }
        ]
    )
    mocker.patch("pod.queue.consumer.boto3.client", return_value=sqs)

    processed = poll_once("queue-url", lambda _msg: None, max_messages=1)

    assert processed == 0
    assert sqs.deleted == []
