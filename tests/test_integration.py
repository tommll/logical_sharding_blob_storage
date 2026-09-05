"""Integration tests for the logical sharding layer."""
import pytest
from io import BytesIO


@pytest.mark.asyncio
async def test_health_check(client):
    """Test health check endpoint."""
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["healthy", "unhealthy"]


@pytest.mark.asyncio
async def test_put_get_object(client):
    """Test uploading and downloading a blob."""
    bucket = "test-bucket"
    key = "test-file.txt"
    content = b"Hello, World!"

    # Upload blob
    files = {"file": ("test-file.txt", BytesIO(content), "text/plain")}
    response = await client.put(f"/{bucket}/{key}", files=files)
    assert response.status_code == 200
    upload_data = response.json()
    assert upload_data["bucket"] == bucket
    assert upload_data["key"] == key
    assert "version_id" in upload_data
    assert "etag" in upload_data

    # Download blob
    response = await client.get(f"/{bucket}/{key}")
    assert response.status_code == 200
    assert response.content == content
    assert "ETag" in response.headers


@pytest.mark.asyncio
async def test_head_object(client):
    """Test head object request."""
    bucket = "test-bucket"
    key = "test-head.txt"
    content = b"Test HEAD request"

    # Upload blob first
    files = {"file": ("test-head.txt", BytesIO(content), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    # Head request
    response = await client.head(f"/{bucket}/{key}")
    assert response.status_code == 200
    assert "Content-Length" in response.headers
    assert int(response.headers["Content-Length"]) == len(content)
    assert "ETag" in response.headers


@pytest.mark.asyncio
async def test_list_objects(client):
    """Test listing objects in a bucket."""
    bucket = "test-list-bucket"

    # Upload several blobs
    for i in range(5):
        key = f"file-{i}.txt"
        content = f"Content {i}".encode()
        files = {"file": (key, BytesIO(content), "text/plain")}
        await client.put(f"/{bucket}/{key}", files=files)

    # List objects
    response = await client.get(f"/{bucket}/")
    assert response.status_code == 200
    data = response.json()
    assert data["bucket"] == bucket
    assert len(data["blobs"]) >= 5


@pytest.mark.asyncio
async def test_list_objects_with_prefix(client):
    """Test listing objects with prefix filter."""
    bucket = "test-prefix-bucket"

    # Upload blobs with different prefixes
    for prefix in ["images", "docs"]:
        for i in range(3):
            key = f"{prefix}/file-{i}.txt"
            content = f"Content {i}".encode()
            files = {"file": (key, BytesIO(content), "text/plain")}
            await client.put(f"/{bucket}/{key}", files=files)

    # List with prefix
    response = await client.get(f"/{bucket}/", params={"prefix": "images/"})
    assert response.status_code == 200
    data = response.json()
    assert all(blob["key"].startswith("images/") for blob in data["blobs"])


@pytest.mark.asyncio
async def test_delete_object(client):
    """Test deleting a blob."""
    bucket = "test-delete-bucket"
    key = "delete-me.txt"
    content = b"This will be deleted"

    # Upload blob
    files = {"file": (key, BytesIO(content), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    # Delete blob
    response = await client.delete(f"/{bucket}/{key}")
    assert response.status_code == 200

    # Verify deleted
    response = await client.get(f"/{bucket}/{key}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_if_none_match(client):
    """Test conditional upload with If-None-Match."""
    bucket = "test-conditional"
    key = "conditional.txt"
    content = b"First version"

    # Upload blob
    files = {"file": (key, BytesIO(content), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    # Try to upload again with If-None-Match=*
    files = {"file": (key, BytesIO(b"Second version"), "text/plain")}
    response = await client.put(
        f"/{bucket}/{key}",
        files=files,
        params={"if-none-match": "*"},
    )
    assert response.status_code == 412  # Precondition Failed


@pytest.mark.asyncio
async def test_large_blob(client):
    """Test uploading and downloading a large blob."""
    bucket = "test-large"
    key = "large-file.bin"
    # 10MB blob
    content = b"x" * (10 * 1024 * 1024)

    # Upload
    files = {"file": (key, BytesIO(content), "application/octet-stream")}
    response = await client.put(f"/{bucket}/{key}", files=files)
    assert response.status_code == 200

    # Download
    response = await client.get(f"/{bucket}/{key}")
    assert response.status_code == 200
    assert len(response.content) == len(content)


@pytest.mark.asyncio
async def test_status_endpoint(client):
    """Test status endpoint."""
    response = await client.get("/status")
    assert response.status_code == 200
    data = response.json()
    assert "storage_accounts" in data


@pytest.mark.asyncio
async def test_backend_ops_counter_tracks_uploads(client):
    """Test that uploads are counted as requests reaching storage."""
    bucket = "test-counters"
    key = "counted.txt"

    await client.post("/api/backend-ops/reset")

    files = {"file": (key, BytesIO(b"counted"), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    counters = (await client.get("/api/backend-ops")).json()
    assert counters["storage_ops_by_type"].get("PUT") == 1
    assert counters["client_requests"].get("PUT") == 1


@pytest.mark.asyncio
async def test_head_and_list_do_not_reach_storage(client):
    """Test that HEAD and LIST are served without touching the shards."""
    bucket = "test-counters"
    key = "metadata-only.txt"

    files = {"file": (key, BytesIO(b"metadata only"), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    await client.post("/api/backend-ops/reset")

    await client.head(f"/{bucket}/{key}")
    await client.get(f"/{bucket}/")

    counters = (await client.get("/api/backend-ops")).json()
    assert counters["total_storage_ops"] == 0
    assert counters["client_requests"] == {"HEAD": 1, "LIST": 1}


@pytest.mark.asyncio
async def test_direct_mode_head_reaches_storage(client):
    """Test that the "before" baseline probes the shards on HEAD."""
    bucket = "test-counters"
    key = "direct-head.txt"

    files = {"file": (key, BytesIO(b"direct head"), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    await client.post("/api/backend-ops/reset")

    response = await client.head(
        f"/{bucket}/{key}", headers={"X-Bench-Mode": "direct"}
    )
    assert response.status_code == 200

    counters = (await client.get("/api/backend-ops")).json()
    # At least one stat, and never more than one per shard.
    shard_count = len((await client.get("/health")).json()["storage_shards"])
    assert 1 <= counters["storage_ops_by_type"]["HEAD"] <= shard_count


@pytest.mark.asyncio
async def test_direct_mode_list_reaches_storage(client):
    """Test that the "before" baseline enumerates every shard on LIST."""
    bucket = "test-counters"
    key = "direct-list.txt"

    files = {"file": (key, BytesIO(b"direct list"), "text/plain")}
    await client.put(f"/{bucket}/{key}", files=files)

    await client.post("/api/backend-ops/reset")

    response = await client.get(f"/{bucket}/", headers={"X-Bench-Mode": "direct"})
    assert response.status_code == 200
    assert any(blob["key"] == key for blob in response.json()["blobs"])

    counters = (await client.get("/api/backend-ops")).json()
    shard_count = len((await client.get("/health")).json()["storage_shards"])
    # One request per shard, plus one more for every extra page of results.
    assert counters["storage_ops_by_type"]["LIST"] >= shard_count
