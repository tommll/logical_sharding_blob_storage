# Traffic Simulation Guide

Quick reference for running load tests and simulations against the Logical Sharding Layer.

## 🚀 Quick Start

```bash
# Make sure gateway is running
docker-compose up -d

# Run a quick test
make loadtest

# Or use the script directly
./run-loadtest.sh quick
```

## 📊 Available Commands

### Using Make

```bash
make loadtest              # Quick validation (100 requests)
make loadtest-read         # Read-heavy workload
make loadtest-write        # Write-heavy workload
make loadtest-metadata     # HEAD/LIST intensive
make stress-test           # High load (500 RPS, 5 min)
make loadtest-spike        # Spike test
make loadtest-ramp         # Capacity finding
make loadtest-realistic    # Production-like (10 min)
make loadtest-all          # Run all scenarios
make loadtest-list         # List all available scenarios
```

### Using Shell Script

```bash
./run-loadtest.sh quick       # Quick test
./run-loadtest.sh stress      # Stress test
./run-loadtest.sh ramp        # Ramp test
./run-loadtest.sh realistic   # Realistic mix
./run-loadtest.sh all         # All scenarios
./run-loadtest.sh list        # List scenarios

# Custom test
./run-loadtest.sh custom --requests 1000 --rps 100
```

### Using Python Module

```bash
# List scenarios
python -m simulations.cli --list-scenarios

# Run scenario
python -m simulations.cli --scenario quick-test

# Custom test
python -m simulations.cli \
  --requests 5000 \
  --rps 100 \
  --workers 20 \
  --read-pct 60 \
  --write-pct 30 \
  --list-pct 10 \
  --output results/custom.json
```

## 🎯 Common Use Cases

### 1. Validate Setup

```bash
# Run quick test to ensure everything works
make loadtest
```

### 2. Benchmark Performance

```bash
# Run realistic workload and save results
python -m simulations.cli \
  --scenario realistic-mix \
  --output baseline.json

# View results
python -m simulations.visualize baseline.json
```

### 3. Find Capacity Limit

```bash
# Gradually increase load to find breaking point
make loadtest-ramp

# Check where latency degrades
python -m simulations.visualize results/ramp-*.json
```

### 4. Test Resilience

```bash
# Start spike test
make loadtest-spike

# While running, kill a shard:
docker-compose stop minio-shard1

# Observe circuit breaker activation
curl http://localhost:8000/status | jq
```

### 5. Compare Performance

```bash
# Before optimization
python -m simulations.cli --scenario stress-test --output before.json

# Make changes...

# After optimization
python -m simulations.cli --scenario stress-test --output after.json

# Compare
python -m simulations.visualize before.json --compare after.json
```

### 6. Test Metadata Layer

```bash
# Verify HEAD/LIST are fast
make loadtest-metadata

# Should see HEAD < 20ms, LIST < 50ms P99
```

## 📈 Understanding Output

### Live Progress

```
⏱️  Progress: 45.2% | Elapsed: 22.6s | Sent: 2260 | Actual RPS: 100.0 | Target RPS: 100.0
```

- **Progress**: Percentage complete
- **Elapsed**: Time since start
- **Sent**: Total requests sent
- **Actual RPS**: Current requests per second
- **Target RPS**: Desired RPS

### Summary Report

```
================================================================================
LOAD TEST SUMMARY
================================================================================

Duration: 60.23 seconds
Total Requests: 5000
Successful: 4987 (99.74%)
Failed: 13
Actual RPS: 83.02
Total Data: 24.53 MB

--------------------------------------------------------------------------------
LATENCY STATISTICS (ms)
--------------------------------------------------------------------------------
  Min:     12.34
  Avg:     45.67
  Median:  42.10
  P95:     89.23
  P99:     156.78
  Max:     234.56
```

### What to Look For

✅ **Good Performance**:
- Success rate > 99.9%
- Actual RPS close to target RPS
- P99 latency < 200ms
- HEAD/LIST latency < 50ms

⚠️ **Performance Issues**:
- Success rate < 99%
- Actual RPS << target RPS
- P99 latency > 500ms
- Increasing latency over time

## 🎨 Traffic Patterns

### Constant (Default)
Steady load throughout test
```bash
python -m simulations.cli --pattern constant --rps 100
```

### Ramp
Gradual increase from low to high
```bash
python -m simulations.cli \
  --pattern ramp \
  --ramp-start-rps 10 \
  --ramp-end-rps 500 \
  --duration 300
```

### Spike
Normal load with sudden bursts
```bash
python -m simulations.cli \
  --pattern spike \
  --rps 50 \
  --spike-multiplier 10 \
  --spike-duration 20
```

### Wave
Sinusoidal wave pattern
```bash
python -m simulations.cli \
  --pattern wave \
  --rps 100 \
  --duration 300
```

## 🔧 Configuration Options

### Traffic Volume

```bash
--requests 5000              # Total requests (count-based)
--duration 300               # Duration in seconds (time-based)
--rps 100                    # Requests per second
--workers 20                 # Concurrent workers
```

### Request Mix (must sum to 100)

```bash
--read-pct 50                # % GET requests
--write-pct 30               # % PUT requests
--list-pct 15                # % LIST requests
--head-pct 5                 # % HEAD requests
--delete-pct 0               # % DELETE requests
```

### Data Characteristics

```bash
--blob-size 1024             # Blob size in bytes
--blob-size-variation 0.5    # Variation (0-1)
--buckets 5                  # Number of buckets
--keys 100                   # Number of unique keys
```

### Key Distribution

```bash
--key-distribution uniform   # All keys equally likely
--key-distribution zipf      # Hot keys (realistic)
--key-distribution sequential # Sequential access
```

### Output

```bash
--output results.json        # Save detailed results
--warmup 100                 # Warmup requests
```

## 📁 Results

Results are saved to the `results/` directory:

```bash
results/
├── quick-test-20260313-143000.json
├── stress-test-20260313-150000.json
└── custom-test-20260313-153000.json
```

### Visualize Results

```bash
# View charts and metrics
python -m simulations.visualize results/stress-test-*.json

# Compare two runs
python -m simulations.visualize \
  results/before.json \
  --compare results/after.json
```

## 🔬 Advanced Examples

### Custom Programmatic Test

```python
from simulations.config import TrafficConfig
from simulations.metrics import MetricsCollector
from simulations.generator import TrafficGenerator
import asyncio

async def my_test():
    config = TrafficConfig(
        gateway_url="http://localhost:8000",
        duration_seconds=60,
        requests_per_second=100,
        concurrent_workers=20,
        read_percentage=50,
        write_percentage=50,
        pattern="wave",
        output_file="results/my-test.json"
    )

    metrics = MetricsCollector()
    generator = TrafficGenerator(config, metrics)
    await generator.run()
    metrics.print_summary()

asyncio.run(my_test())
```

See `examples/loadtest_example.py` for more examples.

## 🎯 Performance Targets

| Operation | Target P99 | Target Success Rate |
|-----------|------------|---------------------|
| GET       | < 100ms    | > 99.9%            |
| PUT       | < 200ms    | > 99.9%            |
| HEAD      | < 20ms     | > 99.99%           |
| LIST      | < 50ms     | > 99.99%           |
| Overall   | < 150ms    | > 99.9%            |

## 🐛 Troubleshooting

### Gateway Not Responding

```bash
# Check if gateway is running
curl http://localhost:8000/health

# If not, start services
docker-compose up -d
```

### Low Actual RPS

```bash
# Increase workers
--workers 50

# Check system resources
docker stats

# Check gateway logs
docker-compose logs gateway
```

### High Error Rate

```bash
# Check shard health
curl http://localhost:8000/status | jq

# Check logs
docker-compose logs gateway
docker-compose logs minio-shard1

# Reduce load
--rps 50 --workers 10
```

### Connection Timeouts

```bash
# Increase timeout
--request-timeout-seconds 60

# Check network
ping localhost
```

## 📚 Documentation

- [LOAD_TESTING.md](LOAD_TESTING.md) - Comprehensive load testing guide
- [ARCHITECTURE.md](ARCHITECTURE.md) - System architecture details
- [examples/](examples/) - Example scripts

## 💡 Tips

1. **Start small**: Begin with `make loadtest` before running large tests
2. **Save results**: Always use `--output` to preserve results
3. **Compare**: Use visualization to track improvements
4. **Monitor**: Watch `docker stats` and gateway logs during tests
5. **Warmup**: Use `--warmup 100` for stable baseline
6. **Realistic**: Use zipfian distribution and varied blob sizes

## 🎬 Example Session

```bash
# 1. Start services
docker-compose up -d

# 2. Quick validation
make loadtest

# 3. Run comprehensive test suite
make loadtest-all

# 4. View specific results
python -m simulations.visualize results/stress-test-*.json

# 5. Custom capacity test
python -m simulations.cli \
  --pattern ramp \
  --ramp-start-rps 10 \
  --ramp-end-rps 1000 \
  --duration 300 \
  --output results/capacity.json

# 6. Analyze results
python -m simulations.visualize results/capacity.json
```
