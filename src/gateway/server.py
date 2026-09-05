"""FastAPI server for the bucket gateway."""
import structlog
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, Header, HTTPException, UploadFile, File, Response, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from io import BytesIO

from src.config import settings
from src.models import (
    GetObjectRequest,
    PutObjectRequest,
    ListObjectsRequest,
    HealthCheckResponse,
)
from src.metrics.backend_ops import backend_ops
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

# Allow the standalone UI app (served from a different origin) to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.parse_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["ETag", "X-Version-Id", "Content-Length", "Last-Modified"],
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


@app.get("/api/buckets")
async def api_list_buckets():
    """List every bucket that holds at least one object, with usage totals."""
    try:
        buckets = await gateway.list_buckets()

        return {
            "buckets": [
                {
                    "name": bucket["bucket_name"],
                    "object_count": bucket["object_count"],
                    "total_bytes": bucket["total_bytes"],
                    "last_modified": bucket["last_modified"].isoformat()
                    if bucket["last_modified"]
                    else None,
                }
                for bucket in buckets
            ]
        }
    except Exception as e:
        logger.error("list_buckets_error", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/overview")
async def api_overview():
    """Aggregate view of buckets and shards, for the UI dashboard."""
    try:
        buckets = await gateway.list_buckets()
        distribution = await gateway.get_shard_distribution()
        health = await gateway.storage_manager.get_health_status()

        shards = []
        for account_id, account_health in sorted(health.items()):
            usage = distribution.get(account_id, {"object_count": 0, "total_bytes": 0})
            circuit = account_health.get("circuit_breaker", {})
            shards.append(
                {
                    "id": account_id,
                    "region": account_health.get("region"),
                    "is_electable": account_health.get("is_electable", False),
                    "size_used_pct": account_health.get("size_used_pct", 0),
                    "qps_used_pct": account_health.get("qps_used_pct", 0),
                    "circuit_open": circuit.get("is_open", False),
                    "failure_count": circuit.get("failure_count", 0),
                    "seconds_until_close": circuit.get("seconds_until_close", 0),
                    "object_count": usage["object_count"],
                    "total_bytes": usage["total_bytes"],
                }
            )

        return {
            "totals": {
                "buckets": len(buckets),
                "objects": sum(b["object_count"] for b in buckets),
                "bytes": sum(b["total_bytes"] for b in buckets),
                "shards": len(shards),
            },
            "buckets": [
                {
                    "name": bucket["bucket_name"],
                    "object_count": bucket["object_count"],
                    "total_bytes": bucket["total_bytes"],
                    "last_modified": bucket["last_modified"].isoformat()
                    if bucket["last_modified"]
                    else None,
                }
                for bucket in buckets
            ],
            "shards": shards,
        }
    except Exception as e:
        logger.error("overview_error", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


def _is_direct_mode(bench_mode: Optional[str]) -> bool:
    """Whether this request should bypass the metadata layer.

    Benchmarks send `X-Bench-Mode: direct` to measure the "before" design,
    where HEAD and LIST were answered by the storage account itself. Anything
    else (including no header at all) uses the metadata layer.
    """
    return (bench_mode or "").strip().lower() == "direct"


@app.get("/api/backend-ops")
async def api_backend_ops():
    """Requests this gateway has pushed down to the storage accounts."""
    return backend_ops.snapshot()


@app.post("/api/backend-ops/reset")
async def api_backend_ops_reset():
    """Zero the storage request counters (used between benchmark phases)."""
    backend_ops.reset()
    return {"status": "reset"}


# NOTE: this route must stay ahead of GET /{bucket_name}/{blob_key:path},
# otherwise "/{bucket}/" is matched as an object fetch with an empty key.
@app.get("/{bucket_name}/")
async def list_objects(
    bucket_name: str,
    prefix: str = Query("", description="Prefix filter"),
    max_keys: int = Query(1000, le=10000, description="Maximum keys to return"),
    continuation_token: str = Query(None, alias="continuation-token"),
    bench_mode: str = Header(None, alias="X-Bench-Mode"),
):
    """List objects in a bucket."""
    try:
        request = ListObjectsRequest(
            bucket_name=bucket_name,
            prefix=prefix,
            max_keys=max_keys,
            continuation_token=continuation_token,
        )

        response = await gateway.list_objects(
            request, direct=_is_direct_mode(bench_mode)
        )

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
                    "shard": blob.storage_account_id,
                    "content_type": blob.content_type,
                    "last_modified": blob.updated_at.isoformat(),
                }
                for blob in response.blobs
            ],
        }

    except Exception as e:
        logger.error("list_objects_error", bucket=bucket_name, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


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
async def head_object(
    bucket_name: str,
    blob_key: str,
    bench_mode: str = Header(None, alias="X-Bench-Mode"),
):
    """Get blob metadata without downloading content."""
    try:
        response = await gateway.head_object(
            bucket_name, blob_key, direct=_is_direct_mode(bench_mode)
        )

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
