"""Redis caching layer for metadata."""
import json
from typing import Optional
from uuid import UUID
import redis.asyncio as aioredis

from src.config import settings
from src.models import BlobMetadata


class RedisCache:
    """Redis-backed cache for blob metadata."""

    def __init__(self, redis_url: Optional[str] = None):
        """Initialize Redis cache.

        Args:
            redis_url: Redis connection URL. Uses settings if not provided.
        """
        self.redis_url = redis_url or settings.redis_url
        self.client: Optional[aioredis.Redis] = None
        self.default_ttl = 3600  # 1 hour

    async def connect(self):
        """Connect to Redis."""
        self.client = await aioredis.from_url(
            self.redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=50,
        )

    def _make_key(self, bucket_name: str, blob_key: str) -> str:
        """Create cache key for a blob."""
        return f"blob:{bucket_name}:{blob_key}"

    def _make_list_key(self, bucket_name: str, prefix: str) -> str:
        """Create cache key for a list operation."""
        return f"list:{bucket_name}:{prefix}"

    async def get(self, bucket_name: str, blob_key: str) -> Optional[BlobMetadata]:
        """Get cached metadata for a blob."""
        if not self.client:
            return None

        try:
            key = self._make_key(bucket_name, blob_key)
            data = await self.client.get(key)

            if data is None:
                return None

            metadata_dict = json.loads(data)
            # Convert UUID string back to UUID
            metadata_dict["version_id"] = UUID(metadata_dict["version_id"])
            return BlobMetadata(**metadata_dict)
        except Exception:
            # On any error, return None to fallback to database
            return None

    async def set(
        self, bucket_name: str, blob_key: str, metadata: BlobMetadata, ttl: Optional[int] = None
    ):
        """Cache metadata for a blob."""
        if not self.client:
            return

        try:
            key = self._make_key(bucket_name, blob_key)
            # Convert to dict and UUID to string for JSON serialization
            metadata_dict = metadata.model_dump(mode="json")
            data = json.dumps(metadata_dict)
            await self.client.setex(key, ttl or self.default_ttl, data)
        except Exception:
            # Silently fail cache writes
            pass

    async def delete(self, bucket_name: str, blob_key: str):
        """Delete cached metadata for a blob."""
        if not self.client:
            return

        try:
            key = self._make_key(bucket_name, blob_key)
            await self.client.delete(key)
        except Exception:
            pass

    async def invalidate_list_cache(self, bucket_name: str, prefix: str = ""):
        """Invalidate list cache for a bucket/prefix."""
        if not self.client:
            return

        try:
            # Delete all list cache keys matching the pattern
            pattern = f"list:{bucket_name}:{prefix}*"
            cursor = 0
            while True:
                cursor, keys = await self.client.scan(
                    cursor, match=pattern, count=100
                )
                if keys:
                    await self.client.delete(*keys)
                if cursor == 0:
                    break
        except Exception:
            pass

    async def close(self):
        """Close Redis connection."""
        if self.client:
            await self.client.close()


class CachedMetadataStore:
    """Metadata store with Redis caching layer."""

    def __init__(self, base_store, cache: RedisCache):
        """Initialize cached metadata store.

        Args:
            base_store: Underlying metadata store (e.g., PostgresMetadataStore)
            cache: Redis cache instance
        """
        self.base_store = base_store
        self.cache = cache

    async def get(self, bucket_name: str, blob_key: str) -> Optional[BlobMetadata]:
        """Get metadata with caching."""
        # Try cache first
        cached = await self.cache.get(bucket_name, blob_key)
        if cached:
            return cached

        # Fallback to database
        metadata = await self.base_store.get(bucket_name, blob_key)

        # Cache the result (even if None, to avoid repeated lookups)
        if metadata:
            await self.cache.set(bucket_name, blob_key, metadata)

        return metadata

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
        """Store metadata and update cache."""
        metadata = await self.base_store.put(
            bucket_name=bucket_name,
            blob_key=blob_key,
            storage_account_id=storage_account_id,
            physical_blob_name=physical_blob_name,
            size_bytes=size_bytes,
            etag=etag,
            content_type=content_type,
            custom_metadata=custom_metadata,
        )

        # Update cache
        await self.cache.set(bucket_name, blob_key, metadata)

        # Invalidate list cache for this bucket
        await self.cache.invalidate_list_cache(bucket_name)

        return metadata

    async def delete(self, bucket_name: str, blob_key: str) -> bool:
        """Delete metadata and invalidate cache."""
        result = await self.base_store.delete(bucket_name, blob_key)

        # Invalidate cache
        await self.cache.delete(bucket_name, blob_key)
        await self.cache.invalidate_list_cache(bucket_name)

        return result

    async def list(self, bucket_name: str, prefix: str = "", max_keys: int = 1000, continuation_token: Optional[str] = None):
        """List blobs (not cached due to pagination complexity)."""
        return await self.base_store.list(bucket_name, prefix, max_keys, continuation_token)

    async def list_buckets(self):
        """List buckets (always served from the base store)."""
        return await self.base_store.list_buckets()

    async def get_shard_distribution(self):
        """Get blob distribution across shards (always from the base store)."""
        return await self.base_store.get_shard_distribution()

    async def version_exists(self, version_id: UUID) -> bool:
        """Check if version exists."""
        return await self.base_store.version_exists(version_id)

    async def get_blobs_by_storage_account(self, storage_account_id: str, limit: int = 1000):
        """Get blobs by storage account."""
        return await self.base_store.get_blobs_by_storage_account(storage_account_id, limit)

    async def close(self):
        """Close both cache and base store."""
        await self.cache.close()
        await self.base_store.close()
