#!/bin/bash
set -e

echo "🚀 Logical Sharding Layer - Quick Start"
echo "========================================"
echo ""

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running. Please start Docker and try again."
    exit 1
fi

echo "✅ Docker is running"

# Check if .env exists
if [ ! -f .env ]; then
    echo "📝 Creating .env file from .env.example..."
    cp .env.example .env
fi

# Replace localhost with host.docker.internal for Docker build
export DOCKER_HTTP_PROXY="${HTTP_PROXY//localhost/host.docker.internal}"
export DOCKER_HTTPS_PROXY="${HTTPS_PROXY//localhost/host.docker.internal}"

echo "🏗️  Building Docker images..."
HTTP_PROXY="$DOCKER_HTTP_PROXY" HTTPS_PROXY="$DOCKER_HTTPS_PROXY" docker-compose build

echo "🚀 Starting services..."
docker-compose up -d

echo "⏳ Waiting for services to be ready..."
sleep 15

# Check PostgreSQL
echo "🔍 Checking PostgreSQL..."
if docker-compose exec -T postgres pg_isready -U postgres > /dev/null 2>&1; then
    echo "✅ PostgreSQL is ready"
else
    echo "⚠️  PostgreSQL is not ready yet, waiting..."
    sleep 10
fi

# Check Redis
echo "🔍 Checking Redis..."
if docker-compose exec -T redis redis-cli ping > /dev/null 2>&1; then
    echo "✅ Redis is ready"
else
    echo "⚠️  Redis is not ready yet"
fi

# Check Gateway
echo "🔍 Checking Gateway..."
for i in {1..10}; do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        echo "✅ Gateway is ready"
        break
    else
        echo "⏳ Waiting for gateway... (attempt $i/10)"
        sleep 3
    fi
done

echo ""
echo "=========================================="
echo "✨ All services are up and running!"
echo "=========================================="
echo ""
echo "Web Console: http://localhost:3000"
echo "Gateway API: http://localhost:8000"
echo "Health Check: curl http://localhost:8000/health"
echo "API Docs: http://localhost:8000/docs"
echo ""
echo "MinIO Console:"
echo "  Shard 1: http://localhost:9001 (minioadmin / minioadmin)"
echo "  Shard 2: http://localhost:9003 (minioadmin / minioadmin)"
echo "  Shard 3: http://localhost:9005 (minioadmin / minioadmin)"
echo ""
echo "Quick test:"
echo "  # Upload a file"
echo "  echo 'Hello World' > test.txt"
echo "  curl -X PUT -F 'file=@test.txt' http://localhost:8000/my-bucket/test.txt"
echo ""
echo "  # Download the file"
echo "  curl http://localhost:8000/my-bucket/test.txt"
echo ""
echo "  # List files"
echo "  curl http://localhost:8000/my-bucket/"
echo ""
echo "View logs: docker-compose logs -f"
echo "Stop services: docker-compose down"
echo ""
echo "Happy sharding! 🎉"
