.PHONY: help build up down logs test clean loadtest benchmark

help:
	@echo "Logical Sharding Layer - Makefile Commands"
	@echo ""
	@echo "Service Management:"
	@echo "  make build       - Build Docker images"
	@echo "  make up          - Start all services"
	@echo "  make down        - Stop all services"
	@echo "  make logs        - View logs from all services"
	@echo "  make status      - Check service health"
	@echo ""
	@echo "Testing:"
	@echo "  make test        - Run integration tests"
	@echo "  make loadtest    - Run quick load test"
	@echo "  make stress-test - Run stress test (5 min)"
	@echo "  make loadtest-all - Run all load test scenarios"
	@echo ""
	@echo "Benchmarks:"
	@echo "  make benchmark     - Storage ops before/after the metadata layer"
	@echo "  make benchmark-all - Run every benchmark scenario, write reports"
	@echo ""
	@echo "Utilities:"
	@echo "  make shell       - Open shell in gateway container"
	@echo "  make db-shell    - Open PostgreSQL shell"
	@echo "  make clean       - Clean up Docker volumes and images"

build:
	docker-compose build

up:
	docker-compose up -d
	@echo "Waiting for services to be ready..."
	@sleep 10
	@echo "Services started."
	@echo "  Web console: http://localhost:3000"
	@echo "  Gateway API: http://localhost:8000"

down:
	docker-compose down

logs:
	docker-compose logs -f

test:
	docker-compose exec gateway pytest tests/ -v

clean:
	docker-compose down -v
	docker system prune -f

shell:
	docker-compose exec gateway /bin/bash

db-shell:
	docker-compose exec postgres psql -U postgres -d blob_metadata

status:
	@echo "Checking service health..."
	@curl -s http://localhost:8000/health | jq
	@echo ""
	@echo "Storage account status:"
	@curl -s http://localhost:8000/status | jq

# Load testing targets
loadtest:
	@echo "Running quick load test..."
	./run-loadtest.sh quick

loadtest-read:
	@echo "Running read-heavy load test..."
	./run-loadtest.sh read-heavy

loadtest-write:
	@echo "Running write-heavy load test..."
	./run-loadtest.sh write-heavy

loadtest-metadata:
	@echo "Running metadata-intensive test..."
	./run-loadtest.sh metadata

stress-test:
	@echo "Running stress test (5 minutes)..."
	./run-loadtest.sh stress

loadtest-spike:
	@echo "Running spike test..."
	./run-loadtest.sh spike

loadtest-ramp:
	@echo "Running ramp test (capacity finding)..."
	./run-loadtest.sh ramp

loadtest-realistic:
	@echo "Running realistic mixed workload (10 minutes)..."
	./run-loadtest.sh realistic

loadtest-all:
	@echo "Running all load test scenarios..."
	./run-loadtest.sh all

# Before/after benchmark: how many operations reach the storage accounts
benchmark:
	@echo "Benchmarking storage operations (realistic mix)..."
	python -m simulations.benchmark --scenario realistic-mix --purge

benchmark-all:
	@echo "Benchmarking storage operations (all scenarios)..."
	python -m simulations.benchmark --all --purge \
		--output benchmark-results.json \
		--markdown BENCHMARK_RESULTS.md

benchmark-list:
	@echo "Available benchmark scenarios:"
	@python -m simulations.benchmark --list-scenarios

loadtest-list:
	@echo "Available load test scenarios:"
	@python -m simulations.cli --list-scenarios
