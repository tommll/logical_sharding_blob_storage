"""Background cleanup worker for orphaned blobs."""
import asyncio
from datetime import datetime, timedelta
import structlog

from src.config import settings
from src.metadata.postgres import PostgresMetadataStore
from src.metadata.redis_cache import RedisCache
from src.storage.manager import StorageAccountManager
from src.clients.minio_client import MinioClient

# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(),
    ]
)

logger = structlog.get_logger()


class CleanupWorker:
    """Worker that cleans up orphaned blobs not in metadata."""

    def __init__(
        self,
        metadata_store: PostgresMetadataStore,
        storage_manager: StorageAccountManager,
        retention_hours: int = 48,
    ):
        """Initialize cleanup worker.

        Args:
            metadata_store: Metadata store instance
            storage_manager: Storage account manager
            retention_hours: How long to keep orphaned blobs before cleanup
        """
        self.metadata = metadata_store
        self.storage_manager = storage_manager
        self.retention_hours = retention_hours
        self.blob_clients = {}

    async def initialize(self):
        """Initialize blob clients for all storage accounts."""
        accounts = await self.storage_manager.get_all_accounts()

        for account in accounts:
            secure = account.endpoint.startswith("https://")
            endpoint = account.endpoint.replace("https://", "").replace("http://", "")

            client = MinioClient(
                endpoint=endpoint,
                access_key=account.access_key,
                secret_key=account.secret_key,
                bucket_name="blobs",
                secure=secure,
            )

            self.blob_clients[account.account_id] = client

        logger.info("cleanup_worker_initialized", shard_count=len(self.blob_clients))

    async def cleanup_orphaned_blobs(self):
        """Find and cleanup orphaned blobs across all shards."""
        logger.info("cleanup_started", retention_hours=self.retention_hours)

        cutoff_time = datetime.utcnow() - timedelta(hours=self.retention_hours)
        total_cleaned = 0

        for shard_id, client in self.blob_clients.items():
            try:
                cleaned_count = await self._cleanup_shard(shard_id, client, cutoff_time)
                total_cleaned += cleaned_count

                logger.info(
                    "shard_cleanup_completed",
                    shard=shard_id,
                    cleaned=cleaned_count,
                )

            except Exception as e:
                logger.error(
                    "shard_cleanup_failed",
                    shard=shard_id,
                    error=str(e),
                )

        logger.info("cleanup_completed", total_cleaned=total_cleaned)
        return total_cleaned

    async def _cleanup_shard(
        self, shard_id: str, client: MinioClient, cutoff_time: datetime
    ) -> int:
        """Cleanup orphaned blobs on a specific shard.

        Args:
            shard_id: Storage account ID
            client: Blob client for the shard
            cutoff_time: Only clean blobs created before this time

        Returns:
            Number of blobs cleaned
        """
        cleaned_count = 0

        # List all versioned blobs
        async for blob_info in client.list_blobs(prefix="blobs/"):
            # Skip if blob is too recent (might still be uploading)
            if blob_info.last_modified >= cutoff_time:
                continue

            # Extract version ID from blob name
            # Format: blobs/{uuid}
            parts = blob_info.name.split("/")
            if len(parts) != 2:
                continue

            version_str = parts[1]

            try:
                # Check if this version exists in metadata
                from uuid import UUID
                version_id = UUID(version_str)
                exists = await self.metadata.version_exists(version_id)

                if not exists:
                    # This is an orphaned blob - delete it
                    await client.delete_blob(blob_info.name)
                    cleaned_count += 1

                    logger.info(
                        "orphaned_blob_deleted",
                        shard=shard_id,
                        blob=blob_info.name,
                        size=blob_info.size,
                        age_hours=(datetime.utcnow() - blob_info.last_modified).total_seconds() / 3600,
                    )

            except ValueError:
                # Invalid UUID format - skip
                logger.warning(
                    "invalid_blob_name_format",
                    shard=shard_id,
                    blob=blob_info.name,
                )
                continue
            except Exception as e:
                logger.error(
                    "blob_cleanup_failed",
                    shard=shard_id,
                    blob=blob_info.name,
                    error=str(e),
                )
                continue

        return cleaned_count

    async def run_periodic(self, interval_hours: int = 24):
        """Run cleanup periodically.

        Args:
            interval_hours: How often to run cleanup (hours)
        """
        logger.info("periodic_cleanup_started", interval_hours=interval_hours)

        while True:
            try:
                await self.cleanup_orphaned_blobs()
            except Exception as e:
                logger.error("periodic_cleanup_error", error=str(e))

            # Sleep until next run
            await asyncio.sleep(interval_hours * 3600)

    async def close(self):
        """Close all blob clients."""
        for client in self.blob_clients.values():
            await client.close()


async def main():
    """Main entry point for cleanup worker."""
    logger.info("cleanup_worker_starting")

    # Initialize metadata store
    metadata_store = PostgresMetadataStore()
    await metadata_store.initialize()

    # Initialize storage manager
    storage_manager = StorageAccountManager()
    await storage_manager.initialize()

    # Initialize cleanup worker
    worker = CleanupWorker(
        metadata_store=metadata_store,
        storage_manager=storage_manager,
        retention_hours=settings.cleanup_retention_hours,
    )
    await worker.initialize()

    # Run periodic cleanup
    try:
        await worker.run_periodic(interval_hours=settings.cleanup_interval_hours)
    except KeyboardInterrupt:
        logger.info("cleanup_worker_interrupted")
    finally:
        await worker.close()
        await storage_manager.close()
        await metadata_store.close()
        logger.info("cleanup_worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
