"""MinIO client adapter."""
import hashlib
from typing import Optional, AsyncIterator
from datetime import datetime
from io import BytesIO
import structlog
from minio import Minio
from minio.error import S3Error

from src.clients.blob_client import BlobClient, BlobInfo, UploadResult

logger = structlog.get_logger()


class MinioClient(BlobClient):
    """MinIO implementation of blob client."""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket_name: str = "blobs",
        secure: bool = False,
    ):
        """Initialize MinIO client.

        Args:
            endpoint: MinIO endpoint (e.g., "localhost:9000")
            access_key: Access key
            secret_key: Secret key
            bucket_name: Default bucket name
            secure: Use HTTPS
        """
        self.endpoint = endpoint
        self.bucket_name = bucket_name
        self.client = Minio(
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )

    async def ensure_bucket_exists(self, bucket_name: Optional[str] = None):
        """Ensure bucket exists, create if not."""
        bucket = bucket_name or self.bucket_name
        try:
            if not self.client.bucket_exists(bucket):
                self.client.make_bucket(bucket)
                logger.info("bucket_created", bucket=bucket, endpoint=self.endpoint)
        except S3Error as e:
            logger.error("bucket_creation_failed", bucket=bucket, error=str(e))
            raise

    async def upload_blob(
        self,
        blob_name: str,
        data: bytes,
        content_type: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> UploadResult:
        """Upload a blob to MinIO."""
        await self.ensure_bucket_exists()

        try:
            data_stream = BytesIO(data)
            size = len(data)

            # Calculate MD5 for etag
            etag = hashlib.md5(data).hexdigest()

            result = self.client.put_object(
                bucket_name=self.bucket_name,
                object_name=blob_name,
                data=data_stream,
                length=size,
                content_type=content_type or "application/octet-stream",
                metadata=metadata,
            )

            logger.info(
                "blob_uploaded",
                bucket=self.bucket_name,
                blob=blob_name,
                size=size,
                etag=result.etag,
            )

            return UploadResult(
                etag=result.etag.strip('"'),  # Remove quotes from etag
                size=size,
                version_id=result.version_id,
            )

        except S3Error as e:
            logger.error(
                "blob_upload_failed",
                bucket=self.bucket_name,
                blob=blob_name,
                error=str(e),
            )
            raise

    async def download_blob(self, blob_name: str) -> bytes:
        """Download a blob from MinIO."""
        try:
            response = self.client.get_object(self.bucket_name, blob_name)
            data = response.read()
            response.close()
            response.release_conn()

            logger.info(
                "blob_downloaded",
                bucket=self.bucket_name,
                blob=blob_name,
                size=len(data),
            )

            return data

        except S3Error as e:
            if e.code == "NoSuchKey":
                logger.warning("blob_not_found", bucket=self.bucket_name, blob=blob_name)
                raise FileNotFoundError(f"Blob not found: {blob_name}")
            logger.error(
                "blob_download_failed",
                bucket=self.bucket_name,
                blob=blob_name,
                error=str(e),
            )
            raise

    async def get_blob_info(self, blob_name: str) -> Optional[BlobInfo]:
        """Get information about a blob."""
        try:
            stat = self.client.stat_object(self.bucket_name, blob_name)

            return BlobInfo(
                name=blob_name,
                size=stat.size,
                etag=stat.etag.strip('"'),
                last_modified=stat.last_modified,
                content_type=stat.content_type,
            )

        except S3Error as e:
            if e.code == "NoSuchKey":
                return None
            logger.error(
                "blob_stat_failed",
                bucket=self.bucket_name,
                blob=blob_name,
                error=str(e),
            )
            raise

    async def delete_blob(self, blob_name: str) -> bool:
        """Delete a blob."""
        try:
            self.client.remove_object(self.bucket_name, blob_name)
            logger.info("blob_deleted", bucket=self.bucket_name, blob=blob_name)
            return True

        except S3Error as e:
            if e.code == "NoSuchKey":
                return False
            logger.error(
                "blob_delete_failed",
                bucket=self.bucket_name,
                blob=blob_name,
                error=str(e),
            )
            raise

    async def list_blobs(
        self, prefix: str = "", created_before: Optional[datetime] = None
    ) -> AsyncIterator[BlobInfo]:
        """List blobs with optional prefix filter."""
        try:
            objects = self.client.list_objects(
                self.bucket_name, prefix=prefix, recursive=True
            )

            for obj in objects:
                # Filter by creation time if specified
                if created_before and obj.last_modified >= created_before:
                    continue

                yield BlobInfo(
                    name=obj.object_name,
                    size=obj.size,
                    etag=obj.etag.strip('"') if obj.etag else "",
                    last_modified=obj.last_modified,
                    content_type=None,
                )

        except S3Error as e:
            logger.error(
                "blob_list_failed", bucket=self.bucket_name, prefix=prefix, error=str(e)
            )
            raise

    async def blob_exists(self, blob_name: str) -> bool:
        """Check if a blob exists."""
        info = await self.get_blob_info(blob_name)
        return info is not None

    async def close(self):
        """Close client connections."""
        # MinIO client doesn't require explicit cleanup
        pass
