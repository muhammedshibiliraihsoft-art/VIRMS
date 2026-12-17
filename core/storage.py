"""Private S3-compatible storage boundary; endpoint configuration selects R2."""

import logging
import mimetypes
import os

import boto3
from botocore.config import Config

from django.core.cache import cache
from django.core.files.base import File
from django.core.files.storage import Storage

logger = logging.getLogger(__name__)
DEFAULT_PRESIGNED_EXPIRY_SECONDS = 3600


class PrivateObjectStorage(Storage):
    def __init__(self):
        self.bucket = os.environ["OBJECT_STORAGE_BUCKET"].strip()
        self.endpoint_url = os.environ["OBJECT_STORAGE_ENDPOINT"].strip().rstrip("/")
        self.region_name = (os.getenv("OBJECT_STORAGE_REGION") or "auto").strip() or "auto"
        self.presigned_expiry_seconds = max(
            60,
            int(os.getenv("OBJECT_STORAGE_PRESIGNED_EXPIRY_SECONDS", str(DEFAULT_PRESIGNED_EXPIRY_SECONDS))),
        )
        self.client = boto3.client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=os.environ["OBJECT_STORAGE_ACCESS_KEY"].strip(),
            aws_secret_access_key=os.environ["OBJECT_STORAGE_SECRET_KEY"].strip(),
            region_name=self.region_name,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                connect_timeout=5,
                read_timeout=15,
            ),
        )

    def _open(self, name, mode="rb"):
        if mode != "rb":
            raise ValueError("Object storage supports binary reads only")
        response = self.client.get_object(Bucket=self.bucket, Key=name)
        return File(response["Body"], name=name)

    def _save(self, name, content):
        if hasattr(content, "seek"):
            content.seek(0)
        content_type = getattr(content, "content_type", None) or mimetypes.guess_type(name)[0]
        if not content_type and name.lower().endswith(".webp"):
            content_type = "image/webp"
        try:
            data = content.read()
            put_kwargs = {
                "Bucket": self.bucket,
                "Key": name,
                "Body": data,
                "CacheControl": "private, max-age=3600",
            }
            if content_type:
                put_kwargs["ContentType"] = content_type
            self.client.put_object(**put_kwargs)
        except Exception:
            logger.exception("PrivateObjectStorage._save failed for bucket=%s key=%s endpoint=%s", self.bucket, name, self.endpoint_url)
            raise
        cache.delete(self._presigned_cache_key(name))
        return name

    def delete(self, name):
        try:
            self.client.delete_object(Bucket=self.bucket, Key=name)
        except Exception:
            logger.exception("PrivateObjectStorage.delete failed for bucket=%s key=%s", self.bucket, name)
            raise
        cache.delete(self._presigned_cache_key(name))

    def exists(self, name):
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=name)
            return True
        except ClientError as error:
            if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return False
            logger.exception("PrivateObjectStorage.exists failed for bucket=%s key=%s endpoint=%s", self.bucket, name, self.endpoint_url)
            raise

    def size(self, name):
        response = self.client.head_object(Bucket=self.bucket, Key=name)
        return response["ContentLength"]

    def _presigned_cache_key(self, name):
        return f"r2:presigned:{self.bucket}:{name}"

    def url(self, name):
        if not name:
            return ""
        cache_key = self._presigned_cache_key(name)
        cached_url = cache.get(cache_key)
        if cached_url:
            return cached_url
        presigned_url = self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": name},
            ExpiresIn=self.presigned_expiry_seconds,
        )
        # Keep cached presigned URL slightly shorter than expiry so browser HTTP cache
        # and TanStack Query reuse identical URLs without constant re-signing.
        cache_ttl = max(60, self.presigned_expiry_seconds - 300)
        cache.set(cache_key, presigned_url, timeout=cache_ttl)
        return presigned_url
