"""Abstract metadata store interface."""
from abc import ABC, abstractmethod
from typing import List, Optional
from uuid import UUID
from src.models import BlobMetadata


class MetadataStore(ABC):
    """Abstract interface for metadata storage."""

    @abstractmethod
    async def get(self, bucket_name: str, blob_key: str) -> Optional[BlobMetadata]:
        """Get metadata for a specific blob."""
        pass

    @abstractmethod
    async def put(
        self,
        bucket_name: str,
        blob_key: str,
        storage_account_id: str,
        physical_blob_name: str,
        size_bytes: int,
        etag: str,
        content_type: Optional[str] = None,
        custom_metadata: Optional[dict] = None,
    ) -> BlobMetadata:
        """Store or update metadata for a blob."""
        pass

    @abstractmethod
    async def delete(self, bucket_name: str, blob_key: str) -> bool:
        """Delete metadata for a blob."""
        pass

    @abstractmethod
    async def list(
        self,
        bucket_name: str,
        prefix: str = "",
        max_keys: int = 1000,
        continuation_token: Optional[str] = None,
    ) -> tuple[List[BlobMetadata], Optional[str]]:
        """List blobs in a bucket with optional prefix.

        Returns:
            Tuple of (list of metadata, next continuation token)
        """
        pass

    @abstractmethod
    async def list_buckets(self) -> List[dict]:
        """List all buckets that currently hold at least one blob.

        Returns:
            List of dicts with keys: bucket_name, object_count, total_bytes,
            last_modified
        """
        pass

    @abstractmethod
    async def get_shard_distribution(self) -> List[dict]:
        """Get blob counts and sizes grouped by storage account.

        Returns:
            List of dicts with keys: storage_account_id, object_count, total_bytes
        """
        pass

    @abstractmethod
    async def version_exists(self, version_id: UUID) -> bool:
        """Check if a version exists in metadata."""
        pass

    @abstractmethod
    async def get_blobs_by_storage_account(
        self, storage_account_id: str, limit: int = 1000
    ) -> List[BlobMetadata]:
        """Get all blobs stored on a specific storage account."""
        pass

    @abstractmethod
    async def close(self):
        """Close connections and cleanup resources."""
        pass
