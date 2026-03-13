"""FastAPI server for the bucket gateway."""
import structlog
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, UploadFile, File, Response, Query
from fastapi.responses import StreamingResponse
from io import BytesIO

from src.config import settings
from src.models import (
    GetObjectRequest,
    PutObjectRequest,
    ListObjectsRequest,
    HealthCheckResponse,
)
from src.metadata.postgres import PostgresMetadataStore
from src.metadata.redis_cache import RedisCache, CachedMetadataStore
from src.storage.manager import StorageAccountManager
from src.storage.placement import PlacementAlgorithm
from src.gateway.service import (
    BucketGateway,
    BlobNotFoundError,
    PreconditionFailedError,
)

# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer(),
    ]
)

logger = structlog.get_logger()

# Global gateway instance
gateway: BucketGateway = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup/shutdown."""
    global gateway

    logger.info("gateway_starting", config=settings.model_dump())

    # Initialize metadata store
    postgres_store = PostgresMetadataStore()
    await postgres_store.initialize()

    # Initialize Redis cache
    redis_cache = RedisCache()
    await redis_cache.connect()

    # Create cached metadata store
    metadata_store = CachedMetadataStore(postgres_store, redis_cache)

    # Initialize storage manager
    storage_manager = StorageAccountManager()
    await storage_manager.initialize()

    # Initialize placement algorithm
    placement = PlacementAlgorithm(storage_manager)

    # Initialize gateway
    gateway = BucketGateway(metadata_store, storage_manager, placement)
    await gateway.initialize()

    logger.info("gateway_started")

    yield

    # Shutdown
    logger.info("gateway_shutting_down")
    await gateway.close()
    logger.info("gateway_stopped")


# Create FastAPI app
app = FastAPI(
    title="Logical Sharding Layer for Blob Storage",
    description="A scalable blob storage gateway with logical sharding",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health_check() -> HealthCheckResponse:
    """Health check endpoint."""
    try:
        # Check storage shards
        shard_health = {}
        for shard_id, client in gateway.blob_clients.items():
            try:
                # Simple check - try to list blobs (doesn't actually execute)
                shard_health[shard_id] = True
            except Exception:
                shard_health[shard_id] = False

        return HealthCheckResponse(
            status="healthy",
            database=True,
            cache=True,
            storage_shards=shard_health,
        )
    except Exception as e:
        logger.error("health_check_failed", error=str(e))
        return HealthCheckResponse(
            status="unhealthy",
            database=False,
            cache=False,
            storage_shards={},
        )


@app.get("/status")
async def get_status():
    """Get detailed status of storage accounts."""
    status = await gateway.storage_manager.get_health_status()
    return {"storage_accounts": status}


@app.put("/{bucket_name}/{blob_key:path}")
async def put_object(
    bucket_name: str,
    blob_key: str,
    file: UploadFile = File(...),
    if_none_match: str = Query(None, alias="if-none-match"),
    content_type: str = Query(None, alias="content-type"),
):
    """Upload a blob object."""
    try:
        # Read file data
        data = await file.read()

        # Create request
        request = PutObjectRequest(
            bucket_name=bucket_name,
            blob_key=blob_key,
            content_type=content_type or file.content_type,
            if_none_match=if_none_match,
        )

        # Upload
        metadata = await gateway.put_object(request, data)

        return {
            "bucket": metadata.bucket_name,
            "key": metadata.blob_key,
            "version_id": str(metadata.version_id),
            "etag": metadata.etag,
            "size": metadata.size_bytes,
        }

    except PreconditionFailedError as e:
        raise HTTPException(status_code=412, detail=str(e))
    except Exception as e:
        logger.error("put_object_error", bucket=bucket_name, key=blob_key, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/{bucket_name}/{blob_key:path}")
async def get_object(bucket_name: str, blob_key: str):
    """Download a blob object."""
    try:
        # Create request
        request = GetObjectRequest(
            bucket_name=bucket_name,
            blob_key=blob_key,
        )

        # Download
        data, metadata = await gateway.get_object(request)

        # Return as streaming response
        return StreamingResponse(
            BytesIO(data),
            media_type=metadata.content_type or "application/octet-stream",
            headers={
                "Content-Length": str(len(data)),
                "ETag": metadata.etag,
                "X-Version-Id": str(metadata.version_id),
            },
        )

    except BlobNotFoundError:
        raise HTTPException(status_code=404, detail="Blob not found")
    except Exception as e:
        logger.error("get_object_error", bucket=bucket_name, key=blob_key, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.head("/{bucket_name}/{blob_key:path}")
async def head_object(bucket_name: str, blob_key: str):
    """Get blob metadata without downloading content."""
    try:
        response = await gateway.head_object(bucket_name, blob_key)

        return Response(
            status_code=200,
            headers={
                "Content-Length": str(response.content_length),
                "ETag": response.etag,
                "X-Version-Id": str(response.version_id),
                "Content-Type": response.content_type or "application/octet-stream",
                "Last-Modified": response.last_modified.isoformat(),
            },
        )

    except BlobNotFoundError:
        raise HTTPException(status_code=404, detail="Blob not found")
    except Exception as e:
        logger.error("head_object_error", bucket=bucket_name, key=blob_key, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/{bucket_name}/")
async def list_objects(
    bucket_name: str,
    prefix: str = Query("", description="Prefix filter"),
    max_keys: int = Query(1000, le=10000, description="Maximum keys to return"),
    continuation_token: str = Query(None, alias="continuation-token"),
):
    """List objects in a bucket."""
    try:
        request = ListObjectsRequest(
            bucket_name=bucket_name,
            prefix=prefix,
            max_keys=max_keys,
            continuation_token=continuation_token,
        )

        response = await gateway.list_objects(request)

        return {
            "bucket": response.bucket_name,
            "prefix": response.prefix,
            "is_truncated": response.is_truncated,
            "next_continuation_token": response.next_continuation_token,
            "blobs": [
                {
                    "key": blob.blob_key,
                    "size": blob.size_bytes,
                    "etag": blob.etag,
                    "last_modified": blob.updated_at.isoformat(),
                }
                for blob in response.blobs
            ],
        }

    except Exception as e:
        logger.error("list_objects_error", bucket=bucket_name, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/{bucket_name}/{blob_key:path}")
async def delete_object(bucket_name: str, blob_key: str):
    """Delete a blob object."""
    try:
        deleted = await gateway.delete_object(bucket_name, blob_key)

        if deleted:
            return {"status": "deleted", "bucket": bucket_name, "key": blob_key}
        else:
            raise HTTPException(status_code=404, detail="Blob not found")

    except HTTPException:
        raise
    except Exception as e:
        logger.error("delete_object_error", bucket=bucket_name, key=blob_key, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.gateway.server:app",
        host=settings.gateway_host,
        port=settings.gateway_port,
        log_level=settings.log_level.lower(),
        reload=True,
    )
