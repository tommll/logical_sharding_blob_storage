# Architecture Documentation

## Overview

This document describes the architecture of the Logical Sharding Layer for Blob Storage, inspired by CloudKitchens' "Cloudless Blob" system.

## Core Concepts

### Problem Statement

Cloud blob storage providers (Azure Blob, AWS S3, GCS) have per-account limits:
- **QPS Limits**: 20k-200k requests/second per account
- **Bandwidth Limits**: 60 Gbps ingress, 200 Gbps egress per account
- **Storage Limits**: 5 PB per account
- **Reliability**: 99.9% SLA = up to 45 min downtime/month

### Solution

Implement a logical sharding layer that:
1. Distributes blobs across multiple storage accounts
2. Maintains metadata in a separate, fast database
3. Provides intelligent retry and failover
4. Enables unlimited scale by adding more shards

## System Components

### 1. Bucket Gateway (FastAPI)

**Responsibilities:**
- HTTP API endpoint for blob operations
- Request routing and orchestration
- Authorization and validation
- Error handling and retries

**Key Features:**
- RESTful API compatible with S3/Azure Blob semantics
- Automatic retry with alternative shard selection
- Structured logging with request tracing

**Endpoints:**
```
PUT    /{bucket}/{key}     - Upload blob
GET    /{bucket}/{key}     - Download blob
HEAD   /{bucket}/{key}     - Get metadata
GET    /{bucket}/          - List blobs
DELETE /{bucket}/{key}     - Delete blob
GET    /health             - Health check
GET    /status             - Storage account status
```

### 2. Metadata Store (PostgreSQL + Redis)

**PostgreSQL Schema:**
```sql
blob_metadata (
    bucket_name, blob_key,      -- Primary key
    version_id,                  -- Unique blob version
    storage_account_id,          -- Which shard?
    physical_blob_name,          -- Versioned name on shard
    size_bytes, etag,            -- Blob properties
    content_type, custom_metadata,
    created_at, updated_at
)

storage_accounts (
    account_id,                  -- Primary key
    endpoint, access_key, secret_key,
    region,
    current_size_bytes, max_size_bytes,
    current_qps, max_qps,
    is_electable
)
```

**Redis Caching:**
- Cache blob metadata for fast lookups
- TTL: 1 hour
- Cache invalidation on PUT/DELETE
- Fallback to PostgreSQL on cache miss

**Benefits:**
- HEAD requests: No storage query needed
- LIST requests: No storage query needed
- Fast metadata lookups (< 10ms vs > 100ms)
- Cost reduction: ~25% on HEAD/LIST operations

### 3. Storage Account Manager

**Responsibilities:**
- Track health and capacity of storage shards
- Integrate with circuit breaker
- Update shard metrics

**Shard Selection Criteria:**
- `is_electable == true`
- `current_size < max_size * 0.9` (not near capacity)
- `current_qps < max_qps * 0.8` (not near QPS limit)
- Circuit breaker is closed (no recent failures)

**Circuit Breaker:**
```python
States:
- CLOSED: Normal operation
- OPEN: Stop routing traffic (after 3 failures)
- HALF_OPEN: Allow test requests after timeout

Parameters:
- Failure threshold: 3 failures within 60 seconds
- Timeout: 5 minutes (300 seconds)
```

### 4. Placement Algorithm

**Selection Logic:**
```
1. Get all electable accounts
   - Filter by capacity/QPS limits
   - Exclude accounts with open circuit breakers

2. If preferred_region specified:
   - Try regional accounts first
   - Fallback to any region if none available

3. If no electable accounts (all degraded):
   - Pick random from all accounts anyway
   - Better to try than to fail

4. Random selection from eligible accounts
   - Ensures fair distribution
   - Avoids hot spots
```

**Retry Logic:**
```python
max_retries = 3
failed_shards = set()

for attempt in range(max_retries):
    shard = select_shard(exclude=failed_shards)
    try:
        upload_blob(shard)
        commit_metadata()
        return success
    except Error:
        failed_shards.add(shard)
        mark_degraded(shard)  # Open circuit breaker
```

### 5. Blob Clients (MinIO/Azurite Adapters)

**Abstract Interface:**
```python
class BlobClient:
    async def upload_blob(name, data) -> UploadResult
    async def download_blob(name) -> bytes
    async def get_blob_info(name) -> BlobInfo
    async def delete_blob(name) -> bool
    async def list_blobs(prefix) -> AsyncIterator[BlobInfo]
```

**MinIO Implementation:**
- Uses official MinIO Python SDK
- S3-compatible API
- Supports versioning

**Extensibility:**
- Easy to add Azure Blob adapter
- Easy to add S3 adapter
- Easy to add GCS adapter

### 6. Cleanup Worker

**Responsibilities:**
- Remove orphaned blobs (uploaded but not in metadata)
- Runs periodically (default: every 24 hours)
- Retention period: 48 hours (configurable)

**Algorithm:**
```python
for each shard:
    for each blob in shard with prefix "blobs/":
        if blob.age > retention_period:
            version_id = extract_version(blob.name)
            if not metadata.version_exists(version_id):
                # Orphaned blob - safe to delete
                delete_blob(blob)
```

**Why Orphans Occur:**
- Upload succeeded but metadata commit failed
- System crash between upload and commit
- Network partition during commit

## Data Flow

### Write Flow (PUT)

```
Client → Gateway
    ↓
[1] Authorize request
    ↓
[2] Validate preconditions (If-None-Match)
    ↓
[3] Select shard (Placement Algorithm)
    ↓
[4] Generate versioned name: blobs/{uuid}
    ↓
[5] Upload to shard
    ↓ (if fails)
[6] Retry with different shard (max 3 attempts)
    ↓ (if succeeds)
[7] Commit metadata to PostgreSQL
    ↓
[8] Update Redis cache
    ↓
[9] Update shard size metrics
    ↓
Return success to client
```

### Read Flow (GET)

```
Client → Gateway
    ↓
[1] Authorize request
    ↓
[2] Lookup metadata in Redis
    ↓ (cache miss)
[3] Lookup metadata in PostgreSQL
    ↓
[4] Cache result in Redis
    ↓
[5] Get blob client for shard
    ↓
[6] Download from shard
    ↓
[7] Record success/failure for circuit breaker
    ↓
Stream data to client
```

### List Flow (GET /{bucket}/)

```
Client → Gateway
    ↓
[1] Authorize request
    ↓
[2] Query PostgreSQL for blobs
    - Filter by bucket and prefix
    - Order by blob_key
    - Limit by max_keys
    ↓
[3] Format results with pagination
    ↓
Return metadata list to client

✨ NO underlying storage query needed!
```

## Scalability Strategy

### Vertical Scaling (Per Shard)

Each storage account has limits:
- QPS: 20k-200k/sec
- Bandwidth: 60 Gbps ingress, 200 Gbps egress
- Storage: 5 PB

### Horizontal Scaling (Add Shards)

Add new shards when:
- Existing shards near capacity (>90%)
- Need more QPS
- Need more bandwidth
- Geo-distribution requirements

**How to Add Shards:**
```bash
# 1. Add to configuration
STORAGE_SHARDS=...;new-shard,endpoint,key,secret,region

# 2. Restart gateway
docker-compose restart gateway

# 3. Verify
curl localhost:8000/status | jq '.storage_accounts["new-shard"]'
```

New blobs automatically distributed to new shards!

### Database Scaling

**PostgreSQL:**
- Connection pooling (20 connections)
- Indexes on all query patterns
- Partitioning by bucket (future)
- Read replicas (future)

**Redis:**
- Single instance sufficient for 100k+ blobs
- Cluster mode for > 1M blobs (future)
- Separate cache per region (future)

## Performance Characteristics

### Operation Latencies (Estimated)

| Operation | Without Metadata Layer | With Metadata Layer |
|-----------|------------------------|---------------------|
| PUT       | 50-200ms               | 50-200ms (same)     |
| GET       | 50-200ms               | 50-200ms (same)     |
| HEAD      | 20-100ms               | 5-15ms ⚡          |
| LIST      | 100-500ms              | 10-50ms ⚡          |

### Cost Savings

Based on CloudKitchens' data:
- HEAD/LIST are ~40% of total requests
- HEAD/LIST now answered from metadata (no storage cost)
- **~25% total cost reduction**

### Reliability Improvement

- Single shard SLA: 99.9% (45 min/month downtime)
- With 3 shards + retry: 99.999% (26 sec/month downtime)
- Circuit breaker prevents cascading failures

## Failure Scenarios

### Scenario 1: Single Shard Degrades

**Detection:**
- Upload failures detected
- Circuit breaker opens after 3 failures

**Response:**
- Gateway stops routing new blobs to degraded shard
- Existing blobs still readable from that shard
- New blobs go to other shards

**Recovery:**
- After 5 minutes, circuit breaker allows test requests
- On success, circuit breaker closes
- Shard back in rotation

### Scenario 2: PostgreSQL Failure

**Impact:**
- Cannot write new blobs (metadata commit fails)
- Can read existing blobs from Redis cache
- LIST operations fail for uncached buckets

**Mitigation:**
- PostgreSQL high availability (future)
- Read replicas for LIST operations (future)

### Scenario 3: Redis Failure

**Impact:**
- HEAD/LIST slower (fallback to PostgreSQL)
- Still functional, just slower

**Mitigation:**
- Redis Sentinel for HA (future)
- Redis Cluster for scale (future)

### Scenario 4: All Shards Degraded

**Response:**
- Gateway picks random shard anyway
- Better to try than to reject request
- Likely some requests will succeed

**Prevention:**
- Monitor shard health proactively
- Add shards before reaching capacity
- Geographic distribution

## Security Considerations

### Current Implementation

- Basic request validation
- No authentication (placeholder)
- Internal network only

### Production Requirements

- Authentication: API keys, OAuth, etc.
- Authorization: Per-bucket permissions
- Encryption: TLS for all connections
- Encryption at rest: Enable on storage shards
- Audit logging: All operations logged
- Rate limiting: Per-user quotas

## Future Enhancements

### Short Term
- [ ] Authentication and authorization
- [ ] Metrics and monitoring (Prometheus)
- [ ] Distributed tracing (OpenTelemetry)
- [ ] S3 compatibility layer
- [ ] Azure Blob compatibility layer

### Medium Term
- [ ] Multi-region replication
- [ ] Erasure coding for cost optimization
- [ ] Compression for cold storage
- [ ] Lifecycle policies (auto-archive)
- [ ] Object versioning (user-visible)

### Long Term
- [ ] Global metadata distribution
- [ ] Edge caching (CDN integration)
- [ ] Smart prefetching
- [ ] ML-based shard selection
- [ ] Tiered storage (hot/warm/cold)

## Comparison with Cloud Providers

| Feature | Azure Blob (Single Account) | This System |
|---------|---------------------------|-------------|
| Max QPS | 20k-200k | Unlimited (add shards) |
| Max Bandwidth | 60 Gbps | Unlimited (add shards) |
| Max Storage | 5 PB | Unlimited (add shards) |
| SLA | 99.9% | 99.999% (with retries) |
| HEAD/LIST Cost | $0.0004/10k | ~75% cheaper ⚡ |
| HEAD/LIST Latency | 20-100ms | 5-15ms ⚡ |

## Lessons from CloudKitchens

1. **Metadata Layer is Key**: Answering HEAD/LIST from metadata is the biggest win
2. **Circuit Breakers Work**: Automatic degradation detection prevents cascading failures
3. **Versioned Names**: Using `blobs/{uuid}` enables atomic writes
4. **Retry Logic**: Intelligent retry with alternative shards improves reliability
5. **Cleanup is Important**: Orphaned blobs accumulate without cleanup

## References

- [CloudKitchens Blog Post](https://techblog.cloudkitchens.com/p/cloudless-blob-scaling-past-cloud)
- [Azure Blob Storage Scalability Targets](https://learn.microsoft.com/en-us/azure/storage/common/scalability-targets-standard-account)
- [Circuit Breaker Pattern](https://martinfowler.com/bliki/CircuitBreaker.html)
- [PostgreSQL Performance Tuning](https://wiki.postgresql.org/wiki/Performance_Optimization)
