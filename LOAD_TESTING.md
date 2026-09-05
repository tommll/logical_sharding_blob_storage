# Load Testing Guide

Comprehensive guide for load testing the Logical Sharding Layer using the built-in traffic simulation tools.

> Looking for the before/after comparison of how many operations reach the
> storage accounts? That is a separate tool — see [BENCHMARK.md](BENCHMARK.md).

## 📦 Installation

The simulation tools are included in the project. Just install dependencies:

```bash
pip install -r requirements.txt
```

## 🚀 Quick Start

### List Available Scenarios

```bash
python -m simulations.cli --list-scenarios
```

### Run a Pre-defined Scenario

```bash
# Quick validation test
python -m simulations.cli --scenario quick-test

# Read-heavy workload
python -m simulations.cli --scenario read-heavy

# Write-heavy workload
python -m simulations.cli --scenario write-heavy

# Metadata-intensive (HEAD/LIST heavy)
python -m simulations.cli --scenario metadata-intensive

# Stress test (5 minutes, high load)
python -m simulations.cli --scenario stress-test

# Spike test (sudden traffic bursts)
python -m simulations.cli --scenario spike-test

# Ramp test (gradually increase load)
python -m simulations.cli --scenario ramp-test

# Realistic mixed workload (10 minutes)
python -m simulations.cli --scenario realistic-mix
```

## 🎯 Custom Tests

### Basic Custom Test

```bash
# 1000 requests at 50 RPS with 10 workers
python -m simulations.cli --requests 1000 --rps 50 --workers 10
```

### Duration-Based Test

```bash
# Run for 5 minutes at 100 RPS
python -m simulations.cli --duration 300 --rps 100 --workers 20
```

### Custom Request Mix

```bash
# 60% reads, 30% writes, 10% lists
python -m simulations.cli \
  --requests 5000 \
  --rps 100 \
  --read-pct 60 \
  --write-pct 30 \
  --list-pct 10 \
  --head-pct 0 \
  --delete-pct 0
```

### Vary Blob Size

```bash
# 10KB blobs with 80% size variation
python -m simulations.cli \
  --requests 1000 \
  --blob-size 10240 \
  --blob-size-variation 0.8
```

### Key Distribution

```bash
# Zipfian distribution (realistic hot keys)
python -m simulations.cli \
  --requests 5000 \
  --key-distribution zipf \
  --keys 1000
```

## 📊 Traffic Patterns

### Constant Load

```bash
python -m simulations.cli \
  --duration 300 \
  --rps 100 \
  --pattern constant
```

### Ramp (Gradually Increase)

```bash
python -m simulations.cli \
  --duration 300 \
  --pattern ramp \
  --ramp-start-rps 10 \
  --ramp-end-rps 500
```

### Spike (Sudden Bursts)

```bash
python -m simulations.cli \
  --duration 120 \
  --rps 50 \
  --pattern spike \
  --spike-duration 20 \
  --spike-multiplier 10
```

### Wave (Sinusoidal)

```bash
python -m simulations.cli \
  --duration 300 \
  --rps 100 \
  --pattern wave
```

## 💾 Saving Results

### Save to JSON

```bash
python -m simulations.cli \
  --scenario stress-test \
  --output results/stress-test-$(date +%Y%m%d-%H%M%S).json
```

### Visualize Results

```bash
# View detailed charts and metrics
python -m simulations.visualize results/stress-test-20260313-143000.json
```

### Compare Results

```bash
# Compare two test runs
python -m simulations.visualize \
  results/before-optimization.json \
  --compare results/after-optimization.json
```

## 📈 Understanding Results

### Summary Output

After each test, you'll see:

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

--------------------------------------------------------------------------------
PER-OPERATION METRICS
--------------------------------------------------------------------------------
Operation    Count    Success%   Avg(ms)    P95(ms)    P99(ms)
--------------------------------------------------------------------------------
GET          2500     99.80      34.56      67.89      123.45
PUT          1500     99.67      58.92      112.34     189.23
LIST         750      100.00     28.45      52.31      78.90
HEAD         250      100.00     15.67      28.91      45.67
```

### Key Metrics

- **Success Rate**: Should be > 99% for healthy system
- **Latency**:
  - P50 (Median): Typical user experience
  - P95: 95% of requests faster than this
  - P99: 99% of requests faster than this
- **Actual RPS**: Should match target RPS (within 5-10%)
- **Per-Operation**: Verify HEAD/LIST are faster than GET/PUT

## 🎭 Pre-defined Scenarios

### quick-test
- **Purpose**: Quick validation
- **Requests**: 100
- **RPS**: 10
- **Mix**: 50% read, 50% write
- **Duration**: ~10 seconds

### read-heavy
- **Purpose**: Read-dominated workload
- **Requests**: 5000
- **RPS**: 100
- **Mix**: 80% read, 10% write, 5% list, 5% head
- **Key Distribution**: Zipfian (hot keys)

### write-heavy
- **Purpose**: Write-dominated workload
- **Requests**: 5000
- **RPS**: 50
- **Mix**: 20% read, 70% write, 5% list, 5% head

### metadata-intensive
- **Purpose**: Test metadata layer (HEAD/LIST)
- **Requests**: 10000
- **RPS**: 200
- **Mix**: 20% read, 20% write, 40% list, 20% head

### stress-test
- **Purpose**: High load for 5 minutes
- **Duration**: 300 seconds
- **RPS**: 500
- **Workers**: 100
- **Mix**: 40% read, 40% write, 10% list, 10% head
- **Blob Size**: 10KB

### spike-test
- **Purpose**: Sudden traffic spikes
- **Duration**: 120 seconds
- **Base RPS**: 50
- **Spike RPS**: 500 (10x multiplier)
- **Spike Duration**: 20 seconds

### ramp-test
- **Purpose**: Find breaking point
- **Duration**: 300 seconds
- **RPS**: 10 → 500 (gradual increase)
- **Mix**: 50% read, 30% write, 10% list, 10% head

### realistic-mix
- **Purpose**: Production-like workload
- **Duration**: 600 seconds (10 minutes)
- **RPS**: 100
- **Mix**: 45% read, 25% write, 15% list, 10% head, 5% delete
- **Key Distribution**: Zipfian
- **Blob Size**: 5KB with 80% variation

## 🔧 Advanced Configuration

### Full Parameter List

```bash
python -m simulations.cli \
  --url http://localhost:8000 \          # Gateway URL
  --requests 10000 \                      # Total requests (or use --duration)
  --duration 300 \                        # Duration in seconds
  --rps 100 \                             # Requests per second
  --workers 20 \                          # Concurrent workers
  --read-pct 50 \                         # % GET requests
  --write-pct 30 \                        # % PUT requests
  --list-pct 15 \                         # % LIST requests
  --head-pct 5 \                          # % HEAD requests
  --delete-pct 0 \                        # % DELETE requests
  --blob-size 1024 \                      # Blob size in bytes
  --blob-size-variation 0.5 \             # Size variation (0-1)
  --pattern constant \                    # Traffic pattern
  --buckets 5 \                           # Number of buckets
  --keys 100 \                            # Number of unique keys
  --key-distribution uniform \            # Key selection
  --warmup 100 \                          # Warmup requests
  --output results.json                   # Output file
```

### Traffic Patterns Explained

**Constant**: Steady RPS throughout test
```
RPS: ████████████████████████████
```

**Ramp**: Gradual increase from start to end RPS
```
RPS: ▁▂▃▄▅▆▇█████████████████████
```

**Spike**: Normal load with periodic bursts
```
RPS: ████████▓▓▓▓▓▓████████▓▓▓▓▓▓
```

**Wave**: Sinusoidal wave pattern
```
RPS: ▁▃▅▇█▇▅▃▁▁▃▅▇█▇▅▃▁▁▃▅▇█▇▅▃▁
```

### Key Distributions

**Uniform**: All keys equally likely
- Use for: Testing even distribution

**Zipfian**: Power-law distribution (realistic)
- Use for: Simulating real-world access patterns
- Hot keys get most traffic

**Sequential**: Keys accessed in order
- Use for: Testing sequential scanning

## 📋 Common Test Scenarios

### 1. Performance Baseline

```bash
# Establish baseline performance
python -m simulations.cli \
  --scenario realistic-mix \
  --output baseline.json
```

### 2. Capacity Planning

```bash
# Find maximum sustainable RPS
python -m simulations.cli \
  --scenario ramp-test \
  --output capacity-test.json

# Analyze results
python -m simulations.visualize capacity-test.json
```

### 3. Circuit Breaker Testing

```bash
# Simulate shard failures with high load
python -m simulations.cli \
  --duration 300 \
  --rps 300 \
  --workers 50 \
  --output circuit-breaker-test.json

# While running, kill a MinIO shard:
# docker-compose stop minio-shard1

# Watch for circuit breaker activation and recovery
```

### 4. Metadata Layer Performance

```bash
# Test HEAD/LIST performance
python -m simulations.cli \
  --scenario metadata-intensive \
  --output metadata-test.json

# Verify HEAD/LIST are < 50ms P99
python -m simulations.visualize metadata-test.json
```

### 5. Sharding Effectiveness

```bash
# Check even distribution across shards
python -m simulations.cli \
  --duration 300 \
  --rps 100 \
  --write-pct 100 \
  --output sharding-test.json

# Check shard distribution via API:
curl http://localhost:8000/status | jq
```

### 6. Large File Performance

```bash
# Test with 10MB files
python -m simulations.cli \
  --requests 100 \
  --rps 10 \
  --blob-size 10485760 \
  --write-pct 50 \
  --read-pct 50 \
  --output large-files.json
```

## 🐛 Troubleshooting

### Connection Refused

```bash
# Ensure gateway is running
curl http://localhost:8000/health

# If not, start services
docker-compose up -d
```

### Low Actual RPS

If actual RPS is much lower than target:
- Increase `--workers`
- Check system resources
- Verify gateway isn't overloaded

### High Error Rate

If errors > 1%:
- Check gateway logs: `docker-compose logs gateway`
- Check shard health: `curl localhost:8000/status`
- Reduce RPS or increase capacity

### Timeout Errors

If seeing timeouts:
- Increase request timeout (default: 30s)
- Reduce blob size
- Check network connectivity

## 📊 Interpreting Visualization

### ASCII Charts

The visualization shows:

1. **RPS Over Time**: Traffic pattern throughout test
2. **Latency Over Time**: Performance stability
3. **Throughput Over Time**: Data transfer rate
4. **Latency Histogram**: Distribution of response times

### What to Look For

**Good**:
- Steady RPS matching target
- Flat latency (no degradation)
- Success rate > 99.9%
- P99 latency < 2x P50 latency

**Bad**:
- RPS dropping over time
- Latency increasing over time
- Success rate < 99%
- P99 latency > 10x P50 latency

## 🎯 Performance Targets

Based on the CloudKitchens architecture:

| Metric | Target | Notes |
|--------|--------|-------|
| GET P99 Latency | < 100ms | Blob download |
| PUT P99 Latency | < 200ms | Blob upload |
| HEAD P99 Latency | < 20ms | Metadata only |
| LIST P99 Latency | < 50ms | Metadata only |
| Success Rate | > 99.9% | With retries |
| Max Sustained RPS | 500+ | With 3 shards |

## 💡 Tips

1. **Start Small**: Begin with quick-test before running large tests
2. **Save Results**: Always use `--output` to save results
3. **Compare**: Use visualization to compare before/after changes
4. **Warmup**: Use `--warmup 100` for more stable results
5. **Monitor**: Watch system resources during tests
6. **Realistic Mix**: Use zipfian distribution and varied blob sizes

## 🔬 Example Testing Session

```bash
# 1. Quick validation
python -m simulations.cli --scenario quick-test

# 2. Establish baseline
python -m simulations.cli --scenario realistic-mix --output baseline.json

# 3. Test metadata layer
python -m simulations.cli --scenario metadata-intensive --output metadata.json

# 4. Find capacity limit
python -m simulations.cli --scenario ramp-test --output capacity.json

# 5. Test resilience
python -m simulations.cli --scenario spike-test --output resilience.json

# 6. Visualize all results
python -m simulations.visualize baseline.json
python -m simulations.visualize metadata.json
python -m simulations.visualize capacity.json
python -m simulations.visualize resilience.json

# 7. Compare before/after optimization
python -m simulations.visualize baseline.json --compare after-tuning.json
```

## 📚 Additional Resources

- See `simulations/config.py` for all configuration options
- See `simulations/metrics.py` for metrics definitions
- See `ARCHITECTURE.md` for system architecture details
