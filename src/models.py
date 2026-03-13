"""Data models for the logical sharding layer."""
from datetime import datetime
from typing import Dict, Optional
from uuid import UUID
from pydantic import BaseModel, Field


class BlobMetadata(BaseModel):
    """Metadata for a blob stored in the system."""

    bucket_name: str
    blob_key: str
    version_id: UUID
    storage_account_id: str
    physical_blob_name: str
    size_bytes: int
    etag: str
    content_type: Optional[str] = None
    custom_metadata: Dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class StorageAccount(BaseModel):
    """Represents a storage account (shard)."""

    account_id: str
    endpoint: str
    access_key: str
    secret_key: str
    region: Optional[str] = None
    current_size_bytes: int = 0
    max_size_bytes: int
    current_qps: int = 0
    max_qps: int
    max_bandwidth_gbps: int
    is_electable: bool = True
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

    @property
    def is_near_capacity(self) -> bool:
        """Check if storage account is near capacity (>90%)."""
        return self.current_size_bytes >= (self.max_size_bytes * 0.9)

    @property
    def is_near_qps_limit(self) -> bool:
        """Check if storage account is near QPS limit (>80%)."""
        return self.current_qps >= (self.max_qps * 0.8)


class CircuitBreakerEvent(BaseModel):
    """Circuit breaker event log."""

    id: Optional[int] = None
    account_id: str
    event_type: str  # 'failure', 'success', 'open', 'closed'
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        from_attributes = True


class PutObjectRequest(BaseModel):
    """Request to upload a blob."""

    bucket_name: str
    blob_key: str
    content_type: Optional[str] = None
    custom_metadata: Dict[str, str] = Field(default_factory=dict)
    if_none_match: Optional[str] = None  # For conditional writes


class GetObjectRequest(BaseModel):
    """Request to download a blob."""

    bucket_name: str
    blob_key: str
    version_id: Optional[UUID] = None


class ListObjectsRequest(BaseModel):
    """Request to list blobs in a bucket."""

    bucket_name: str
    prefix: str = ""
    max_keys: int = Field(default=1000, le=10000)
    continuation_token: Optional[str] = None


class ListObjectsResponse(BaseModel):
    """Response for list objects request."""

    bucket_name: str
    prefix: str
    blobs: list[BlobMetadata]
    is_truncated: bool
    next_continuation_token: Optional[str] = None


class HeadObjectResponse(BaseModel):
    """Response for head object request."""

    content_length: int
    etag: str
    version_id: UUID
    content_type: Optional[str] = None
    custom_metadata: Dict[str, str] = Field(default_factory=dict)
    last_modified: datetime


class HealthCheckResponse(BaseModel):
    """Health check response."""

    status: str
    database: bool
    cache: bool
    storage_shards: Dict[str, bool]
    timestamp: datetime = Field(default_factory=datetime.utcnow)
