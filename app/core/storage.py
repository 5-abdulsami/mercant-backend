"""Object storage adapter (S3 in AWS / Moto emulator locally / in-memory in tests).

Every business object key starts with ``tenants/{tenant_id}/`` (steering/security.md). Use
:func:`tenant_key` to build keys and :func:`assert_tenant_key` before trusting a client-sent key.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.core.errors import ValidationFailedError


@dataclass(frozen=True, slots=True)
class PresignedPost:
    url: str
    fields: dict[str, str]
    object_key: str


class ObjectStorage(Protocol):
    def presigned_post(
        self, key: str, content_type: str, max_bytes: int, expires_seconds: int
    ) -> PresignedPost: ...

    def presigned_get(
        self, key: str, expires_seconds: int, download_name: str | None = None
    ) -> str: ...

    def size_of(self, key: str) -> int | None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...

    def delete(self, key: str) -> None: ...


def tenant_key(tenant_id: uuid.UUID, *parts: str) -> str:
    return "/".join(("tenants", str(tenant_id), *parts))


def assert_tenant_key(tenant_id: uuid.UUID, key: str, *prefix_parts: str) -> None:
    expected = tenant_key(tenant_id, *prefix_parts) + "/"
    if not key.startswith(expected) or ".." in key:
        raise ValidationFailedError("Object key does not belong to this resource")


class S3Storage:
    def __init__(self, settings: Settings) -> None:
        from botocore.config import Config

        from app.core.aws import aws_client

        cfg = Config(signature_version="s3v4", s3={"addressing_style": "path"})
        self._bucket = settings.s3_uploads_bucket
        self._client: Any = aws_client("s3", config=cfg)
        # Presigned URLs must use a host the *browser* can reach (emulator: localhost:5000).
        self._presigner: Any = aws_client(
            "s3", endpoint_url=settings.s3_public_endpoint_url, config=cfg
        )

    def presigned_post(
        self, key: str, content_type: str, max_bytes: int, expires_seconds: int
    ) -> PresignedPost:
        result = self._presigner.generate_presigned_post(
            Bucket=self._bucket,
            Key=key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, max_bytes],
            ],
            ExpiresIn=expires_seconds,
        )
        return PresignedPost(url=result["url"], fields=result["fields"], object_key=key)

    def presigned_get(
        self, key: str, expires_seconds: int, download_name: str | None = None
    ) -> str:
        params: dict[str, str] = {"Bucket": self._bucket, "Key": key}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        url: str = self._presigner.generate_presigned_url(
            "get_object", Params=params, ExpiresIn=expires_seconds
        )
        return url

    def size_of(self, key: str) -> int | None:
        try:
            head = self._client.head_object(Bucket=self._bucket, Key=key)
        except self._client.exceptions.ClientError:
            return None
        return int(head["ContentLength"])

    def get_bytes(self, key: str) -> bytes:
        body: bytes = self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()
        return body

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)


@dataclass
class InMemoryStorage:
    objects: dict[str, bytes] = field(default_factory=dict)

    def presigned_post(
        self, key: str, content_type: str, max_bytes: int, expires_seconds: int
    ) -> PresignedPost:
        return PresignedPost("memory://upload", {"key": key, "Content-Type": content_type}, key)

    def presigned_get(
        self, key: str, expires_seconds: int, download_name: str | None = None
    ) -> str:
        return f"memory://{key}"

    def size_of(self, key: str) -> int | None:
        data = self.objects.get(key)
        return None if data is None else len(data)

    def get_bytes(self, key: str) -> bytes:
        return self.objects[key]

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


@lru_cache
def get_storage() -> ObjectStorage:
    settings = get_settings()
    if settings.storage_backend == "memory":
        return InMemoryStorage()
    return S3Storage(settings)
