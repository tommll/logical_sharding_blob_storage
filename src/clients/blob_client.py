"""Abstract blob client interface."""
from abc import ABC, abstractmethod
from typing import Optional, AsyncIterator
from dataclasses import dataclass
from datetime import datetime


@dataclass
class BlobInfo:
    """Information about a blob."""

    name: str
    size: int
    etag: str
    last_modified: datetime
    content_type: Optional[str] = None


@dataclass
class UploadResult:
    """Result of blob upload operation."""

    etag: str
    size: int
    version_id: Optional[str] = None


class BlobClient(ABC):
    """Abstract interface for blob storage clients."""

    @abstractmethod
    async def upload_blob(
        self,
        blob_name: str,
        data: bytes,
        content_type: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> UploadResult:
        """Upload a blob.

        Args:
            blob_name: Name/path of the blob
            data: Blob data
            content_type: Content type
            metadata: Custom metadata

        Returns:
            Upload result with etag and size
        """
        pass

    @abstractmethod
    async def download_blob(self, blob_name: str) -> bytes:
        """Download a blob.

        Args:
            blob_name: Name/path of the blob

        Returns:
            Blob data
        """
        pass

    @abstractmethod
    async def get_blob_info(self, blob_name: str) -> Optional[BlobInfo]:
        """Get information about a blob.

        Args:
            blob_name: Name/path of the blob

        Returns:
            Blob information or None if not found
        """
        pass

    @abstractmethod
    async def delete_blob(self, blob_name: str) -> bool:
        """Delete a blob.

        Args:
            blob_name: Name/path of the blob

        Returns:
            True if deleted, False if not found
        """
        pass

    @abstractmethod
    async def list_blobs(
        self, prefix: str = "", created_before: Optional[datetime] = None
    ) -> AsyncIterator[BlobInfo]:
        """List blobs with optional prefix filter.

        Args:
            prefix: Prefix to filter blobs
            created_before: Only return blobs created before this time

        Yields:
            Blob information
        """
        pass

    @abstractmethod
    async def blob_exists(self, blob_name: str) -> bool:
        """Check if a blob exists.

        Args:
            blob_name: Name/path of the blob

        Returns:
            True if exists, False otherwise
        """
        pass

    @abstractmethod
    async def ensure_bucket_exists(self, bucket_name: str):
        """Ensure bucket/container exists, create if not.

        Args:
            bucket_name: Name of the bucket/container
        """
        pass

    @abstractmethod
    async def close(self):
        """Close client and cleanup resources."""
        pass
