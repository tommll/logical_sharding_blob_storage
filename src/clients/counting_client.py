"""Blob client decorator that tallies every request reaching storage."""
from typing import Optional, AsyncIterator
from datetime import datetime

from src.clients.blob_client import BlobClient, BlobInfo, UploadResult
from src.metrics.backend_ops import backend_ops, current_client_op

# S3/Azure return list results in pages; each page is one billable request.
# S3 and MinIO cap a page at 1000 keys, Azure at 5000.
LIST_PAGE_SIZE = 1000


class CountingBlobClient(BlobClient):
    """Wraps a blob client and records each storage request it issues.

    The wrapper is transparent: it forwards every call to the wrapped client
    and only adds a counter increment, so the gateway behaves identically
    whether or not counting is enabled.
    """

    def __init__(self, inner: BlobClient, shard_id: str):
        """Initialize the counting wrapper.

        Args:
            inner: The real blob client for the shard
            shard_id: Storage account id, used to attribute the requests
        """
        self.inner = inner
        self.shard_id = shard_id

    def _record(self, op: str, count: int = 1):
        # Requests are attributed to the client operation being served, which
        # the gateway marks with `client_op()`.
        backend_ops.record(
            op, self.shard_id, count=count, source=current_client_op.get() or op
        )

    async def upload_blob(
        self,
        blob_name: str,
        data: bytes,
        content_type: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> UploadResult:
        """Upload a blob and count one storage PUT."""
        self._record("PUT")
        return await self.inner.upload_blob(blob_name, data, content_type, metadata)

    async def download_blob(self, blob_name: str) -> bytes:
        """Download a blob and count one storage GET."""
        self._record("GET")
        return await self.inner.download_blob(blob_name)

    async def get_blob_info(self, blob_name: str) -> Optional[BlobInfo]:
        """Stat a blob and count one storage HEAD."""
        self._record("HEAD")
        return await self.inner.get_blob_info(blob_name)

    async def delete_blob(self, blob_name: str) -> bool:
        """Delete a blob and count one storage DELETE."""
        self._record("DELETE")
        return await self.inner.delete_blob(blob_name)

    async def list_blobs(
        self, prefix: str = "", created_before: Optional[datetime] = None
    ) -> AsyncIterator[BlobInfo]:
        """List blobs, counting one storage LIST per page of results."""
        # The first page is fetched as soon as the iterator is consumed.
        self._record("LIST")
        yielded = 0

        async for info in self.inner.list_blobs(prefix, created_before):
            yielded += 1
            # Crossing a page boundary means the SDK fetched another page.
            if yielded % LIST_PAGE_SIZE == 0:
                self._record("LIST")
            yield info

    async def blob_exists(self, blob_name: str) -> bool:
        """Check existence (counted as the underlying HEAD)."""
        return await self.get_blob_info(blob_name) is not None

    async def ensure_bucket_exists(self, bucket_name: Optional[str] = None):
        """Ensure the container exists (setup, not part of the workload)."""
        return await self.inner.ensure_bucket_exists(bucket_name)

    async def close(self):
        """Close the wrapped client."""
        await self.inner.close()
