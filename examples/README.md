# Examples

Example scripts demonstrating various use cases.

## Load Testing Examples

### loadtest_example.py

Demonstrates programmatic load testing with custom configurations.

```bash
# Run custom load test
python examples/loadtest_example.py custom

# Compare cold vs warm start
python examples/loadtest_example.py compare

# Find capacity limit
python examples/loadtest_example.py capacity
```

## What's Demonstrated

### Custom Load Test
- Wave pattern traffic (sinusoidal)
- Zipfian key distribution (hot keys)
- Mixed read/write workload
- Programmatic configuration

### Comparative Test
- Testing with and without warmup
- Performance comparison
- Metrics analysis

### Capacity Finding
- Ramp pattern (10 to 1000 RPS)
- Automatic capacity limit detection
- Time-series analysis

## Creating Your Own Tests

```python
from simulations.config import TrafficConfig
from simulations.metrics import MetricsCollector
from simulations.generator import TrafficGenerator

async def my_test():
    config = TrafficConfig(
        gateway_url="http://localhost:8000",
        requests_per_second=100,
        duration_seconds=60,
        read_percentage=50,
        write_percentage=50,
    )

    metrics = MetricsCollector()
    generator = TrafficGenerator(config, metrics)

    await generator.run()
    metrics.print_summary()

# Run it
import asyncio
asyncio.run(my_test())
```

See [../LOAD_TESTING.md](../LOAD_TESTING.md) for complete documentation.
