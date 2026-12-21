"""boto3 client factory. In AWS, credentials come from the ECS task / Lambda execution role.

Against a local emulator (``MERCANT_AWS_ENDPOINT_URL`` set, local env only) dummy credentials
are used so developers never need real AWS keys on their machine.
"""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config

from app.core.config import get_settings


def aws_client(
    service: str, *, endpoint_url: str | None = None, config: Config | None = None
) -> Any:
    settings = get_settings()
    endpoint = endpoint_url or settings.aws_endpoint_url
    kwargs: dict[str, Any] = {"region_name": settings.aws_region, "config": config}
    if endpoint:
        kwargs["endpoint_url"] = endpoint
        if settings.is_local:
            kwargs["aws_access_key_id"] = "test"
            kwargs["aws_secret_access_key"] = "test"  # noqa: S105 - emulator only
    return boto3.client(service, **kwargs)  # type: ignore[call-overload]
