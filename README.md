# Logical Sharding Layer for Blob Storage

A scalable blob storage gateway inspired by CloudKitchens' "Cloudless Blob" architecture. This system implements a logical sharding layer on top of object storage (MinIO/Azure Blob) to overcome cloud provider limits and improve performance.

## 🎯 Features

- **Web Console**: Standalone UI at http://localhost:3000 for browsing buckets, uploading and downloading objects, and watching shard health — see [ui/README.md](ui/README.md)
- **Logical Sharding**: Distribute blobs across multiple storage accounts to bypass individual account limits
- **Circuit Breaker**: Automatic failure detection and recovery for degraded storage accounts
- **Metadata Layer**: Fast HEAD and LIST operations without querying underlying storage
- **Redis Caching**: Improved performance for frequently accessed metadata
- **Automatic Retry**: Intelligent retry logic with alternative shard selection on failures
- **Cleanup Worker**: Background process to remove orphaned blobs
- **Scalability**:
  - No per-account QPS limits
  - No per-account bandwidth limits
  - No per-account storage capacity limits

## 📊 Architecture

```
┌─────────────┐
│   Clients   │
└──────┬──────┘
       │
       v
┌─────────────────────────────────────┐
│     Bucket Gateway (FastAPI)        │
│  ┌──────────────────────────────┐  │
│  │   Authorization & Validation │  │
│  └──────────────────────────────┘  │
│  ┌──────────────────────────────┐  │
│  │   Placement Algorithm        │  │
│  │   (Shard Selection)          │  │
│  └──────────────────────────────┘  │
│  ┌──────────────────────────────┐  │
│  │   Circuit Breaker            │  │
│  └──────────────────────────────┘  │
└─────────────┬───────────────────────┘
              │
    ┌─────────┴──────────┐
    │                    │
    v                    v
┌─────────┐         ┌─────────┐
│ Metadata│         │ Storage │
│  Store  │         │ Shards  │
│         │         │         │
│ Postgres│         │ MinIO   │
│ + Redis │         │ Shard 1 │
└─────────┘         │ Shard 2 │
                    │ Shard 3 │
                    └─────────┘
```

## 🚀 Quick Start

### Prerequisites

- Docker & Docker Compose
- Python 3.11+

### 1. Clone and Setup

```bash
# Clone the repository
cd logical_sharding_layer

# Copy environment file
cp .env.example .env

# (Optional) Modify .env for your needs
```

### 2. Start Infrastructure

```bash
# Start all services (Postgres, Redis, MinIO shards, Gateway, Console, Cleanup worker)
docker-compose up -d

# Check service health
docker-compose ps
```

### 3. Verify Installation

```bash
# Check gateway health
curl http://localhost:8000/health

# Check storage account status
curl http://localhost:8000/status
```

### 4. Open the Console

The quickest way to start using the platform is the web console:

```
http://localhost:3000
```

Type a bucket name, drop in some files, and watch the placement algorithm spread
them across the shards. It is a separate app (see [ui/](ui/)) that speaks only to
the gateway's public API — everything it does, you can also do with `curl` below.

## 📖 API Usage

### Upload a Blob

```bash
curl -X PUT \
  -F "file=@example.txt" \
  http://localhost:8000/my-bucket/path/to/file.txt
```

Response:
```json
{
  "bucket": "my-bucket",
  "key": "path/to/file.txt",
  "version_id": "550e8400-e29b-41d4-a716-446655440000",
  "etag": "5d41402abc4b2a76b9719d911017c592",
  "size": 1234
}
```

### Download a Blob

```bash
curl http://localhost:8000/my-bucket/path/to/file.txt \
  -o downloaded-file.txt
```

### Get Blob Metadata (HEAD)

```bash
curl -I http://localhost:8000/my-bucket/path/to/file.txt
```

Response headers:
```
Content-Length: 1234
ETag: 5d41402abc4b2a76b9719d911017c592
X-Version-Id: 550e8400-e29b-41d4-a716-446655440000
Content-Type: text/plain
```

### List Blobs

```bash
# List all blobs in bucket
curl http://localhost:8000/my-bucket/

# List with prefix filter
curl "http://localhost:8000/my-bucket/?prefix=path/to/"

# List with pagination
curl "http://localhost:8000/my-bucket/?max_keys=100&continuation-token=file-100.txt"
```

Response:
```json
{
  "bucket": "my-bucket",
  "prefix": "path/to/",
  "is_truncated": false,
  "next_continuation_token": null,
  "blobs": [
    {
      "key": "path/to/file.txt",
      "size": 1234,
      "etag": "5d41402abc4b2a76b9719d911017c592",
      "shard": "shard-2",
      "content_type": "text/plain",
      "last_modified": "2026-03-13T10:30:00"
    }
  ]
}
```

### Delete a Blob

```bash
curl -X DELETE http://localhost:8000/my-bucket/path/to/file.txt
```

### List Buckets

```bash
curl http://localhost:8000/api/buckets
```

```json
{
  "buckets": [
    {
      "name": "my-bucket",
      "object_count": 42,
      "total_bytes": 1048576,
      "last_modified": "2026-03-13T10:30:00"
    }
  ]
}
```

### Dashboard Overview

One call with everything the console needs — totals, buckets, and per-shard usage
merged with circuit-breaker state:

```bash
curl http://localhost:8000/api/overview | jq
```

### Conditional Upload (If-None-Match)

```bash
# Only upload if blob doesn't exist
curl -X PUT \
  -F "file=@example.txt" \
  "http://localhost:8000/my-bucket/file.txt?if-none-match=*"
```

## 🏗️ Local Development

### Setup Development Environment

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Start infrastructure (without gateway)
docker-compose up -d postgres redis minio-shard1 minio-shard2 minio-shard3

# Run gateway locally
python -m src.gateway.server

# Run tests
pytest tests/ -v
```

### Run Cleanup Worker Locally

```bash
python -m src.cleanup.worker
```

## 📁 Project Structure

```
logical_sharding_layer/
├── src/
│   ├── clients/              # Blob storage client adapters
│   │   ├── blob_client.py    # Abstract interface
│   │   ├── counting_client.py # Counts requests that reach storage
│   │   └── minio_client.py   # MinIO implementation
│   ├── cleanup/              # Background cleanup worker
│   │   └── worker.py
│   ├── gateway/              # HTTP gateway service
│   │   ├── server.py         # FastAPI server
│   │   └── service.py        # Core business logic
│   ├── metrics/              # Storage operation counters
│   │   └── backend_ops.py
│   ├── metadata/             # Metadata storage layer
│   │   ├── store.py          # Abstract interface
│   │   ├── postgres.py       # PostgreSQL implementation
│   │   └── redis_cache.py    # Redis caching layer
│   ├── storage/              # Storage account management
│   │   ├── circuit_breaker.py # Circuit breaker implementation
│   │   ├── manager.py        # Storage account manager
│   │   └── placement.py      # Shard selection algorithm
│   ├── config.py             # Configuration management
│   └── models.py             # Data models
├── ui/                       # Standalone web console (nginx + static files)
│   ├── public/               # index.html, styles.css, app.js
│   ├── nginx.conf            # serves the app, proxies /gateway/ to the API
│   └── Dockerfile
├── tests/
│   ├── conftest.py           # Pytest fixtures
│   └── test_integration.py   # Integration tests
├── docker-compose.yml        # Docker services definition
├── Dockerfile                # Container image
├── init-db.sql               # Database schema
├── requirements.txt          # Python dependencies
└── README.md                 # This file
```

## 🔥 Load Testing

The project includes comprehensive load testing tools to simulate realistic traffic patterns:

```bash
# Quick test
./run-loadtest.sh quick

# Stress test (5 minutes, high load)
./run-loadtest.sh stress

# Find capacity limit
./run-loadtest.sh ramp

# Production-like workload
./run-loadtest.sh realistic

# Run all scenarios
./run-loadtest.sh all

# Custom test
python -m simulations.cli --requests 5000 --rps 100 --workers 20
```

### Available Test Scenarios

- **quick-test**: 100 requests for quick validation
- **read-heavy**: 80% reads, tests caching effectiveness
- **write-heavy**: 70% writes, tests shard distribution
- **metadata-intensive**: Heavy HEAD/LIST operations
- **stress-test**: 500 RPS for 5 minutes
- **spike-test**: Sudden traffic bursts to test resilience
- **ramp-test**: Gradually increase load to find limits
- **realistic-mix**: Production-like mixed workload

See [LOAD_TESTING.md](LOAD_TESTING.md) for detailed documentation.

## 📉 Storage Operation Benchmark

Measures the point of the metadata layer: how many operations still have to go
through the storage accounts when HEAD and LIST are served by the gateway
instead of going straight to storage.

```bash
make benchmark          # production-like mix
make benchmark-all      # every scenario, writes JSON + Markdown reports
make benchmark-list     # show the available scenarios
```

The same workload runs twice against the same dataset — once with HEAD/LIST
answered by storage (`X-Bench-Mode: direct`), once with them answered from
PostgreSQL/Redis — and the gateway counts every request that reached a shard:

```bash
curl localhost:8000/api/backend-ops     # totals by operation, shard and caller
```

On a production-like mix (40% GET, 20% PUT, 25% LIST, 15% HEAD) the storage
accounts see about **60% fewer requests**, and a HEAD/LIST-dominated workload
sees close to **90% fewer**. See [BENCHMARK.md](BENCHMARK.md) for how the
"before" baseline is built and what the numbers do and do not include.

## 🔧 Configuration

Key environment variables in `.env`:

```bash
# Gateway
GATEWAY_HOST=0.0.0.0
GATEWAY_PORT=8000

# PostgreSQL
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=blob_metadata
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres

# Redis
REDIS_HOST=localhost
REDIS_PORT=6379

# Storage Shards (format: shard_id,endpoint,access_key,secret_key,region)
STORAGE_SHARDS=shard-1,localhost:9000,minioadmin,minioadmin,us-east-1;shard-2,localhost:9002,minioadmin,minioadmin,us-west-1

# Circuit Breaker
CIRCUIT_BREAKER_TIMEOUT=300          # 5 minutes
CIRCUIT_BREAKER_FAILURE_THRESHOLD=3  # Open after 3 failures

# Storage Limits
MAX_STORAGE_SIZE_GB=5000
MAX_QPS=20000
MAX_BANDWIDTH_GBPS=60

# Cleanup
CLEANUP_INTERVAL_HOURS=24
CLEANUP_RETENTION_HOURS=48
```

## 🎯 How It Works

### Write Flow

1. **Authorization**: Validate user permissions for the bucket
2. **Precondition Check**: Verify conditions like `If-None-Match`
3. **Shard Selection**: Placement algorithm selects optimal storage account:
   - Filters out accounts near capacity (>90% size, >80% QPS)
   - Excludes accounts with open circuit breakers
   - Prefers regional accounts if specified
   - Randomly selects from eligible accounts
4. **Upload**: Upload blob with versioned name (`blobs/{uuid}`)
5. **Retry on Failure**: If upload fails, retry with different shard
6. **Metadata Commit**: Atomically commit metadata to PostgreSQL
7. **Cache Update**: Update Redis cache

### Read Flow

1. **Authorization**: Validate user permissions
2. **Metadata Lookup**: Check Redis cache first, fallback to PostgreSQL
3. **Blob Download**: Fetch from identified storage account
4. **Return Data**: Stream data to client

### List Flow

1. **Metadata Query**: Query PostgreSQL directly (no underlying storage query!)
2. **Return Results**: Return paginated results with continuation token

### Cleanup Flow

1. **Periodic Scan**: Every N hours, scan all shards
2. **Identify Orphans**: Find blobs older than retention period not in metadata
3. **Delete**: Remove orphaned blobs to reclaim space

## 🧪 Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src --cov-report=html

# Run specific test
pytest tests/test_integration.py::test_put_get_object -v
```

## 📊 Monitoring

### Health Check

```bash
curl http://localhost:8000/health
```

### Storage Account Status

```bash
curl http://localhost:8000/status | jq
```

Example output:
```json
{
  "storage_accounts": {
    "shard-1": {
      "region": "us-east-1",
      "is_electable": true,
      "size_used_pct": 45.2,
      "qps_used_pct": 23.5,
      "circuit_breaker": {
        "account_id": "shard-1",
        "is_open": false,
        "failure_count": 0,
        "seconds_until_close": 0
      }
    }
  }
}
```

## 🔥 Performance Benefits

Based on CloudKitchens' architecture:

- **HEAD/LIST Operations**: Answered from metadata store - no underlying storage query
- **Cost Reduction**: ~25% savings on HEAD/LIST operations
- **Latency**: P99 latency improved for LIST operations
- **Reliability**: Automatic retry on degraded shards improves overall SLA
- **Scalability**: No single-account bottlenecks

## 🛡️ Circuit Breaker

The circuit breaker protects against cascading failures:

- **Closed**: Normal operation
- **Open**: After 3 failures within 60 seconds, stop routing traffic for 5 minutes
- **Half-Open**: After timeout, allow test requests
- **Auto-Recovery**: Automatically closes on successful operations

## 🔄 Adding New Storage Shards

1. Add new shard to `STORAGE_SHARDS` in `.env`:
```bash
STORAGE_SHARDS=...;shard-4,newhost:9000,access,secret,eu-central-1
```

2. Restart gateway:
```bash
docker-compose restart gateway
```

3. Verify shard is recognized:
```bash
curl http://localhost:8000/status | jq '.storage_accounts["shard-4"]'
```

## 🐛 Troubleshooting

### Gateway won't start

```bash
# Check logs
docker-compose logs gateway

# Verify database is ready
docker-compose logs postgres

# Check environment variables
docker-compose config
```

### Circuit breaker keeps opening

```bash
# Check shard health
curl http://localhost:8000/status

# Check MinIO logs
docker-compose logs minio-shard1

# Manually reset circuit breaker (requires code change or restart)
docker-compose restart gateway
```

### Orphaned blobs accumulating

```bash
# Check cleanup worker logs
docker-compose logs cleanup-worker

# Manually trigger cleanup (run in container)
docker-compose exec cleanup-worker python -m src.cleanup.worker
```

## 📚 Further Reading

- [CloudKitchens Blog Post](https://techblog.cloudkitchens.com/p/cloudless-blob-scaling-past-cloud) - Original inspiration
- [Azure Blob Storage Limits](https://learn.microsoft.com/en-us/azure/storage/common/scalability-targets-standard-account)
- [Circuit Breaker Pattern](https://martinfowler.com/bliki/CircuitBreaker.html)

## 📝 License

MIT License - feel free to use for learning and production!

## 🙏 Acknowledgments

Inspired by CloudKitchens' "Cloudless Blob" architecture described in their excellent technical blog post about scaling past cloud provider limits.
