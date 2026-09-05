"""Core gateway service implementation."""
import asyncio
import random
from typing import Dict, List, Optional
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL
import structlog

from src.models import (
    BlobMetadata,
    GetObjectRequest,
    PutObjectRequest,
    ListObjectsRequest,
    ListObjectsResponse,
    HeadObjectResponse,
)
from src.metadata.store import MetadataStore
from src.storage.manager import StorageAccountManager
from src.storage.placement import PlacementAlgorithm
from src.clients.blob_client import BlobClient
from src.clients.counting_client import CountingBlobClient
from src.clients.minio_client import MinioClient
from src.metrics.backend_ops import backend_ops, client_op

logger = structlog.get_logger()


class BlobNotFoundError(Exception):
    """Blob not found exception."""

    pass


class PreconditionFailedError(Exception):
    """Precondition failed exception."""

    pass


class BucketGateway:
    """Main gateway service for handling blob operations."""

    def __init__(
        self,
        metadata_store: MetadataStore,
        storage_manager: StorageAccountManager,
        placement_algorithm: PlacementAlgorithm,
    ):
        """Initialize bucket gateway.

        Args:
            metadata_store: Metadata store instance
            storage_manager: Storage account manager
            placement_algorithm: Placement algorithm for shard selection
        """
        self.metadata = metadata_store
        self.storage_manager = storage_manager
        self.placement = placement_algorithm
        self.blob_clients: Dict[str, BlobClient] = {}

    async def initialize(self):
        """Initialize gateway and create blob clients for all shards."""
        # Get all storage accounts
        accounts = await self.storage_manager.get_all_accounts()

        # Create blob client for each account
        for account in accounts:
            # Parse endpoint to check if secure
            secure = account.endpoint.startswith("https://")
            endpoint = account.endpoint.replace("https://", "").replace("http://", "")

            client = MinioClient(
                endpoint=endpoint,
                access_key=account.access_key,
                secret_key=account.secret_key,
                bucket_name="blobs",
                secure=secure,
            )

            # Ensure bucket exists
            await client.ensure_bucket_exists()

            # Wrap so every request that reaches the shard is counted
            self.blob_clients[account.account_id] = CountingBlobClient(
                client, account.account_id
            )

        logger.info("gateway_initialized", shard_count=len(self.blob_clients))

    async def get_object(self, request: GetObjectRequest) -> tuple[bytes, BlobMetadata]:
        """Get a blob object.

        Args:
            request: Get object request

        Returns:
            Tuple of (blob data, metadata)

        Raises:
            BlobNotFoundError: If blob doesn't exist
        """
        backend_ops.record_client_request("GET")

        # 1. Lookup metadata
        metadata = await self.metadata.get(request.bucket_name, request.blob_key)

        if metadata is None:
            raise BlobNotFoundError(
                f"Blob not found: {request.bucket_name}/{request.blob_key}"
            )

        # 2. Get blob client for the shard
        client = self.blob_clients.get(metadata.storage_account_id)
        if client is None:
            raise RuntimeError(
                f"No client configured for shard: {metadata.storage_account_id}"
            )

        # 3. Download blob
        try:
            data = await client.download_blob(metadata.physical_blob_name)
            self.storage_manager.record_success(metadata.storage_account_id)

            logger.info(
                "get_object_success",
                bucket=request.bucket_name,
                key=request.blob_key,
                shard=metadata.storage_account_id,
                size=len(data),
            )

            return data, metadata

        except Exception as e:
            self.storage_manager.record_failure(metadata.storage_account_id, e)
            logger.error(
                "get_object_failed",
                bucket=request.bucket_name,
                key=request.blob_key,
                shard=metadata.storage_account_id,
                error=str(e),
            )
            raise

    async def put_object(
        self, request: PutObjectRequest, data: bytes, preferred_region: Optional[str] = None
    ) -> BlobMetadata:
        """Put a blob object with automatic retry on shard failure.

        Args:
            request: Put object request
            data: Blob data
            preferred_region: Preferred region for placement

        Returns:
            Blob metadata

        Raises:
            PreconditionFailedError: If precondition fails (e.g., If-None-Match)
        """
        backend_ops.record_client_request("PUT")

        # 1. Validate preconditions
        if request.if_none_match:
            existing = await self.metadata.get(request.bucket_name, request.blob_key)
            if existing:
                raise PreconditionFailedError(
                    f"Blob already exists: {request.bucket_name}/{request.blob_key}"
                )

        # 2. Upload with retry logic
        max_retries = 3
        failed_shards = set()

        for attempt in range(max_retries):
            try:
                # Select shard (excluding failed ones)
                shard = await self.placement.select_shard_with_retry(
                    bucket_name=request.bucket_name,
                    blob_key=request.blob_key,
                    preferred_region=preferred_region,
                    exclude_shards=failed_shards,
                )

                # Get blob client
                client = self.blob_clients.get(shard.account_id)
                if client is None:
                    raise RuntimeError(f"No client configured for shard: {shard.account_id}")

                # Generate versioned blob name
                version_id = uuid4()
                physical_blob_name = f"blobs/{version_id}"

                # Upload to shard
                upload_result = await client.upload_blob(
                    blob_name=physical_blob_name,
                    data=data,
                    content_type=request.content_type,
                    metadata=request.custom_metadata,
                )

                # Commit to metadata store
                metadata = await self.metadata.put(
                    bucket_name=request.bucket_name,
                    blob_key=request.blob_key,
                    storage_account_id=shard.account_id,
                    physical_blob_name=physical_blob_name,
                    size_bytes=upload_result.size,
                    etag=upload_result.etag,
                    content_type=request.content_type,
                    custom_metadata=request.custom_metadata,
                )

                # Update storage account size
                await self.storage_manager.update_size(shard.account_id, upload_result.size)

                # Record success
                self.storage_manager.record_success(shard.account_id)

                logger.info(
                    "put_object_success",
                    bucket=request.bucket_name,
                    key=request.blob_key,
                    shard=shard.account_id,
                    size=upload_result.size,
                    attempt=attempt + 1,
                )

                return metadata

            except Exception as e:
                logger.warning(
                    "put_object_attempt_failed",
                    bucket=request.bucket_name,
                    key=request.blob_key,
                    shard=shard.account_id if 'shard' in locals() else None,
                    attempt=attempt + 1,
                    error=str(e),
                )

                if 'shard' in locals():
                    self.storage_manager.record_failure(shard.account_id, e)
                    failed_shards.add(shard.account_id)

                if attempt == max_retries - 1:
                    logger.error(
                        "put_object_failed",
                        bucket=request.bucket_name,
                        key=request.blob_key,
                        failed_shards=list(failed_shards),
                        error=str(e),
                    )
                    raise

        raise RuntimeError("Unreachable code")

    async def head_object(
        self, bucket_name: str, blob_key: str, direct: bool = False
    ) -> HeadObjectResponse:
        """Get object metadata without downloading content.

        Args:
            bucket_name: Bucket name
            blob_key: Blob key
            direct: Bypass the metadata layer and stat the shards instead
                (the "before" baseline used by the benchmark)

        Returns:
            Head object response

        Raises:
            BlobNotFoundError: If blob doesn't exist
        """
        backend_ops.record_client_request("HEAD")

        if direct:
            with client_op("HEAD"):
                return await self._head_object_direct(bucket_name, blob_key)

        # Lookup in metadata store (no need to query Azure!)
        metadata = await self.metadata.get(bucket_name, blob_key)

        if metadata is None:
            raise BlobNotFoundError(f"Blob not found: {bucket_name}/{blob_key}")

        logger.info(
            "head_object_success",
            bucket=bucket_name,
            key=blob_key,
            source="metadata_only",
        )

        return HeadObjectResponse(
            content_length=metadata.size_bytes,
            etag=metadata.etag,
            version_id=metadata.version_id,
            content_type=metadata.content_type,
            custom_metadata=metadata.custom_metadata,
            last_modified=metadata.updated_at,
        )

    async def _head_object_direct(
        self, bucket_name: str, blob_key: str
    ) -> HeadObjectResponse:
        """Answer HEAD the way a client would without a metadata layer.

        With no metadata store there is nothing that says which shard holds a
        key, so the only option is to stat the shards until one answers. Every
        stat is a real request against a storage account: a hit costs on
        average half the shards, a miss costs all of them.
        """
        # The physical name is the one thing the pre-metadata design got for
        # free (the object was stored under its logical key), so resolve it
        # without counting it, then issue the stats that design would issue.
        metadata = await self.metadata.get(bucket_name, blob_key)
        physical_blob_name = (
            metadata.physical_blob_name
            if metadata
            else f"blobs/{uuid5(NAMESPACE_URL, f'{bucket_name}/{blob_key}')}"
        )

        # Shard order is unknown to the client, so probe in random order.
        shard_ids = list(self.blob_clients)
        random.shuffle(shard_ids)

        for shard_id in shard_ids:
            info = await self.blob_clients[shard_id].get_blob_info(physical_blob_name)
            if info is None:
                continue

            self.storage_manager.record_success(shard_id)

            logger.info(
                "head_object_success",
                bucket=bucket_name,
                key=blob_key,
                shard=shard_id,
                source="storage_direct",
            )

            return HeadObjectResponse(
                content_length=info.size,
                etag=info.etag,
                version_id=UUID(info.name.rsplit("/", 1)[-1]),
                content_type=info.content_type,
                custom_metadata={},
                last_modified=info.last_modified,
            )

        raise BlobNotFoundError(f"Blob not found: {bucket_name}/{blob_key}")

    async def list_objects(
        self, request: ListObjectsRequest, direct: bool = False
    ) -> ListObjectsResponse:
        """List objects in a bucket.

        Args:
            request: List objects request
            direct: Bypass the metadata layer and enumerate the shards instead
                (the "before" baseline used by the benchmark)

        Returns:
            List objects response
        """
        backend_ops.record_client_request("LIST")

        if direct:
            with client_op("LIST"):
                return await self._list_objects_direct(request)

        # List from metadata store (no need to query Azure!)
        blobs, next_token = await self.metadata.list(
            bucket_name=request.bucket_name,
            prefix=request.prefix,
            max_keys=request.max_keys,
            continuation_token=request.continuation_token,
        )

        logger.info(
            "list_objects_success",
            bucket=request.bucket_name,
            prefix=request.prefix,
            count=len(blobs),
            source="metadata_only",
        )

        return ListObjectsResponse(
            bucket_name=request.bucket_name,
            prefix=request.prefix,
            blobs=blobs,
            is_truncated=next_token is not None,
            next_continuation_token=next_token,
        )

    async def _list_objects_direct(
        self, request: ListObjectsRequest
    ) -> ListObjectsResponse:
        """Answer LIST the way a client would without a metadata layer.

        Objects for one logical bucket are spread over every shard, so the
        listing has to enumerate all of them and merge the results. Storage
        returns keys one page at a time, and each page is its own request.
        """
        # Physical names carry no logical key, so translate them back through
        # the metadata rows. That lookup is the part a pre-sharding layout got
        # for free from the object name itself; it costs no storage request.
        owned, _ = await self.metadata.list(
            bucket_name=request.bucket_name,
            prefix=request.prefix,
            max_keys=request.max_keys,
        )
        by_physical_name = {blob.physical_blob_name: blob for blob in owned}

        blobs: List[BlobMetadata] = []
        for client in self.blob_clients.values():
            async for info in client.list_blobs(prefix="blobs/"):
                blob = by_physical_name.get(info.name)
                if blob is not None:
                    blobs.append(blob)

        blobs.sort(key=lambda blob: blob.blob_key)
        blobs = blobs[: request.max_keys]

        logger.info(
            "list_objects_success",
            bucket=request.bucket_name,
            prefix=request.prefix,
            count=len(blobs),
            shards_scanned=len(self.blob_clients),
            source="storage_direct",
        )

        return ListObjectsResponse(
            bucket_name=request.bucket_name,
            prefix=request.prefix,
            blobs=blobs,
            is_truncated=False,
            next_continuation_token=None,
        )

    async def list_buckets(self) -> list[dict]:
        """List all buckets holding at least one blob, with usage totals.

        Returns:
            List of dicts with bucket_name, object_count, total_bytes, last_modified
        """
        buckets = await self.metadata.list_buckets()

        logger.info("list_buckets_success", count=len(buckets), source="metadata_only")

        return buckets

    async def get_shard_distribution(self) -> Dict[str, dict]:
        """Get how many blobs / bytes live on each storage account.

        Returns:
            Mapping of storage account id to {object_count, total_bytes}
        """
        rows = await self.metadata.get_shard_distribution()

        # Include shards that are configured but hold nothing yet
        distribution = {
            account_id: {"object_count": 0, "total_bytes": 0}
            for account_id in self.blob_clients
        }

        for row in rows:
            distribution[row["storage_account_id"]] = {
                "object_count": row["object_count"],
                "total_bytes": row["total_bytes"],
            }

        return distribution

    async def delete_object(self, bucket_name: str, blob_key: str) -> bool:
        """Delete a blob object.

        Args:
            bucket_name: Bucket name
            blob_key: Blob key

        Returns:
            True if deleted, False if not found
        """
        backend_ops.record_client_request("DELETE")

        # Get metadata first
        metadata = await self.metadata.get(bucket_name, blob_key)

        if metadata is None:
            return False

        # Delete from storage account
        client = self.blob_clients.get(metadata.storage_account_id)
        if client:
            try:
                await client.delete_blob(metadata.physical_blob_name)
                # Update storage account size
                await self.storage_manager.update_size(
                    metadata.storage_account_id, -metadata.size_bytes
                )
            except Exception as e:
                logger.warning(
                    "physical_blob_delete_failed",
                    bucket=bucket_name,
                    key=blob_key,
                    shard=metadata.storage_account_id,
                    error=str(e),
                )

        # Delete from metadata
        deleted = await self.metadata.delete(bucket_name, blob_key)

        logger.info(
            "delete_object_success",
            bucket=bucket_name,
            key=blob_key,
            shard=metadata.storage_account_id,
        )

        return deleted

    async def close(self):
        """Close all clients and cleanup resources."""
        # Close all blob clients
        await asyncio.gather(
            *[client.close() for client in self.blob_clients.values()],
            return_exceptions=True,
        )

        # Close metadata store
        await self.metadata.close()

        # Close storage manager
        await self.storage_manager.close()

        logger.info("gateway_closed")
