"""Create local AWS resources in the emulator (bucket, queue + DLQ, event bus).

Local development only. In AWS these resources are created by mercant-infra (Terraform);
application repos never create infrastructure.
"""

from __future__ import annotations

import json

from app.core.aws import aws_client
from app.core.config import get_settings


def main() -> None:
    s = get_settings()
    if not s.aws_endpoint_url:
        raise SystemExit("Refusing to run without MERCANT_AWS_ENDPOINT_URL (local emulator only)")
    s3 = aws_client("s3")
    existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    if s.s3_uploads_bucket not in existing:
        s3.create_bucket(
            Bucket=s.s3_uploads_bucket,
            CreateBucketConfiguration={"LocationConstraint": s.aws_region},
        )
    s3.put_bucket_cors(
        Bucket=s.s3_uploads_bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": s.cors_origins,
                    "AllowedMethods": ["GET", "POST", "PUT"],
                    "AllowedHeaders": ["*"],
                    "MaxAgeSeconds": 3000,
                }
            ]
        },
    )

    sqs = aws_client("sqs")
    dlq_url = sqs.create_queue(QueueName="mercant-local-jobs-dlq")["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"][
        "QueueArn"
    ]
    sqs.create_queue(
        QueueName="mercant-local-jobs",
        Attributes={
            "VisibilityTimeout": "120",
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "5"}),
        },
    )

    events = aws_client("events")
    names = {b["Name"] for b in events.list_event_buses().get("EventBuses", [])}
    if s.eventbridge_bus_name not in names:
        events.create_event_bus(Name=s.eventbridge_bus_name)
    print("local AWS resources ready")


if __name__ == "__main__":
    main()
