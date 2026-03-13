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
