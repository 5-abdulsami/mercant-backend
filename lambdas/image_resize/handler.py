"""S3 ObjectCreated -> thumbnail (tenants/{t}/products/{p}/thumb/{name}.webp). No DB access."""

from __future__ import annotations

import io
from typing import Any
from urllib.parse import unquote_plus

import boto3
from aws_lambda_powertools import Logger, Metrics, Tracer
from aws_lambda_powertools.metrics import MetricUnit
from PIL import Image

from app.domains.catalog.services import thumbnail_key_for

logger = Logger(service="mercant-image-resize")
tracer = Tracer(service="mercant-image-resize")
metrics = Metrics(namespace="Mercant", service="image-resize")

THUMB_SIZE = (320, 320)
Image.MAX_IMAGE_PIXELS = 40_000_000  # decompression-bomb guard
_s3: Any = None


def _client() -> Any:
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def make_thumbnail(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as img:
        img.thumbnail(THUMB_SIZE)
        out = io.BytesIO()
        img.convert("RGB").save(out, format="WEBP", quality=80)
        return out.getvalue()


@logger.inject_lambda_context
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    done = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        if not key.startswith("tenants/") or "/original/" not in key:
            continue
        try:
            body = _client().get_object(Bucket=bucket, Key=key)["Body"].read()
            thumb = make_thumbnail(body)
        except (OSError, Image.DecompressionBombError):
            logger.warning("not a valid image; skipped", extra={"key": key})
            metrics.add_metric("InvalidImages", MetricUnit.Count, 1)
            continue
        _client().put_object(
            Bucket=bucket, Key=thumbnail_key_for(key), Body=thumb, ContentType="image/webp"
        )
        done += 1
    metrics.add_metric("ThumbnailsCreated", MetricUnit.Count, done)
    return {"thumbnails": done}
