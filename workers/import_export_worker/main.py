"""SQS long-polling worker for import/export jobs (runs as an ECS task; later on EKS + KEDA).

* Long polling (20 s) keeps idle cost near zero.
* A message is deleted only after successful processing; failures become visible again after
  the visibility timeout and move to the DLQ after maxReceiveCount (configured in Terraform).
* On the final attempt the job is marked failed so users never see a silently stuck job.
* SIGTERM (ECS stop) finishes the in-flight message, then exits.
"""

from __future__ import annotations

import json
import logging
import signal
from types import FrameType
from typing import Any

from app.core.aws import aws_client
from app.core.config import get_settings
from app.core.logging import configure_logging
from workers.import_export_worker.handler import PoisonMessageError, handle_message, mark_failed

logger = logging.getLogger("mercant.worker")
MAX_RECEIVES = 5  # keep in sync with the queue's redrive policy maxReceiveCount


class Worker:
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.sqs_jobs_queue_url:
            raise SystemExit("MERCANT_SQS_JOBS_QUEUE_URL is required")
        self.queue_url = settings.sqs_jobs_queue_url
        self.sqs: Any = aws_client("sqs")
        self.running = True

    def stop(self, signum: int, _frame: FrameType | None) -> None:
        logger.info("shutdown requested", extra={"signal": signum})
        self.running = False

    def run(self) -> None:
        logger.info("worker started")
        while self.running:
            response = self.sqs.receive_message(
                QueueUrl=self.queue_url,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=20,
                MessageSystemAttributeNames=["ApproximateReceiveCount"],
            )
            for msg in response.get("Messages", []):
                self._process(msg)
        logger.info("worker stopped")

    def _process(self, msg: dict[str, Any]) -> None:
        receipt = msg["ReceiptHandle"]
        receives = int(msg.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
        try:
            body = json.loads(msg["Body"])
            handle_message(body)
        except (PoisonMessageError, json.JSONDecodeError):
            logger.exception("dropping malformed message")
        except Exception:
            if receives >= MAX_RECEIVES:
                mark_failed(body, f"Processing failed after {receives} attempts")
                logger.error("job failed permanently; message goes to DLQ")
            return  # leave the message for retry / DLQ
        self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format, "mercant-worker")
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    worker.run()


if __name__ == "__main__":
    main()
