"""Example: Custom load test with programmatic configuration."""
import asyncio
from simulations.config import TrafficConfig
from simulations.metrics import MetricsCollector
from simulations.generator import TrafficGenerator


async def run_custom_loadtest():
    """Run a custom load test with specific configuration."""

    # Create custom configuration
    config = TrafficConfig(
        gateway_url="http://localhost:8000",

        # Traffic volume
        duration_seconds=60,  # 1 minute test
        requests_per_second=50,
        concurrent_workers=20,

        # Request mix
        read_percentage=40,
        write_percentage=40,
        list_percentage=10,
        head_percentage=10,
        delete_percentage=0,

        # Data characteristics
        blob_size_bytes=5120,  # 5KB
        blob_size_variation=0.7,  # 70% variation

        # Traffic pattern
        pattern="wave",  # Sinusoidal wave
        wave_period_seconds=30,
        wave_amplitude=0.5,

        # Key distribution
        key_distribution="zipf",  # Realistic hot keys
        num_unique_keys=500,
        num_buckets=3,

        # Warmup
        warmup_requests=50,

        # Output
        output_file="results/custom-loadtest.json",
    )

    print("🎯 Running Custom Load Test")
    print("=" * 80)
    print(f"Duration: {config.duration_seconds} seconds")
    print(f"Target RPS: {config.requests_per_second}")
    print(f"Pattern: {config.pattern}")
    print(f"Workers: {config.concurrent_workers}")
    print("=" * 80)
    print()

    # Create metrics collector
    metrics = MetricsCollector()

    # Create and run traffic generator
    generator = TrafficGenerator(config, metrics)

    try:
        await generator.run()

        # Print results
        metrics.print_summary()

        # Save to file
        if config.output_file:
            metrics.save_to_file(config.output_file)

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()


async def run_comparative_test():
    """Run two tests and compare results."""

    print("🔬 Running Comparative Load Test")
    print("=" * 80)

    # Test 1: Without warmup
    print("\n📊 Test 1: Cold start (no warmup)")
    config1 = TrafficConfig(
        requests_per_second=100,
        duration_seconds=30,
        concurrent_workers=20,
        warmup_requests=0,
        output_file="results/cold-start.json",
    )

    metrics1 = MetricsCollector()
    generator1 = TrafficGenerator(config1, metrics1)
    await generator1.run()

    # Test 2: With warmup
    print("\n📊 Test 2: Warm start (100 warmup requests)")
    config2 = TrafficConfig(
        requests_per_second=100,
        duration_seconds=30,
        concurrent_workers=20,
        warmup_requests=100,
        output_file="results/warm-start.json",
    )

    metrics2 = MetricsCollector()
    generator2 = TrafficGenerator(config2, metrics2)
    await generator2.run()

    # Compare results
    print("\n" + "=" * 80)
    print("COMPARISON: Cold vs Warm Start")
    print("=" * 80)

    overall1 = metrics1.get_overall_metrics()
    overall2 = metrics2.get_overall_metrics()

    print(f"\n{'Metric':<30} {'Cold Start':<20} {'Warm Start':<20} {'Improvement'}")
    print("-" * 80)

    metrics = [
        ("Average Latency (ms)", overall1.avg_latency_ms, overall2.avg_latency_ms),
        ("P95 Latency (ms)", overall1.p95_latency_ms, overall2.p95_latency_ms),
        ("P99 Latency (ms)", overall1.p99_latency_ms, overall2.p99_latency_ms),
        ("Success Rate (%)", overall1.success_rate, overall2.success_rate),
    ]

    for label, val1, val2 in metrics:
        diff = val2 - val1
        pct = (diff / val1 * 100) if val1 != 0 else 0
        print(f"{label:<30} {val1:<20.2f} {val2:<20.2f} {pct:+.1f}%")

    print()
    print("💾 Results saved to:")
    print("   - results/cold-start.json")
    print("   - results/warm-start.json")
    print()
    print("To visualize comparison:")
    print("   python -m simulations.visualize results/cold-start.json --compare results/warm-start.json")


async def run_capacity_finding_test():
    """Gradually increase load to find capacity limit."""

    print("🔍 Running Capacity Finding Test")
    print("=" * 80)
    print()

    # Ramp from 10 to 1000 RPS over 5 minutes
    config = TrafficConfig(
        duration_seconds=300,  # 5 minutes
        requests_per_second=10,  # Starting point
        concurrent_workers=100,
        pattern="ramp",
        ramp_start_rps=10,
        ramp_end_rps=1000,
        read_percentage=50,
        write_percentage=50,
        output_file="results/capacity-finding.json",
    )

    metrics = MetricsCollector()
    generator = TrafficGenerator(config, metrics)

    await generator.run()

    metrics.print_summary()

    # Analyze time series to find where latency degrades
    time_series = metrics.get_time_series(bucket_seconds=10)

    print("\n" + "=" * 80)
    print("CAPACITY ANALYSIS")
    print("=" * 80)

    print(f"\n{'Time (s)':<10} {'RPS':<10} {'Avg Latency':<15} {'P95 Latency':<15} {'Success %'}")
    print("-" * 80)

    latency_threshold = 100  # ms
    capacity_limit = None

    for bucket in time_series:
        elapsed = bucket['timestamp'] - time_series[0]['timestamp']
        success_pct = (bucket['successful'] / bucket['requests'] * 100) if bucket['requests'] > 0 else 0

        print(
            f"{elapsed:<10.0f} "
            f"{bucket['rps']:<10.1f} "
            f"{bucket['avg_latency_ms']:<15.2f} "
            f"N/A{'':<12} "
            f"{success_pct:.1f}%"
        )

        # Find capacity limit (when latency exceeds threshold or errors occur)
        if capacity_limit is None and (bucket['avg_latency_ms'] > latency_threshold or bucket['failed'] > 0):
            capacity_limit = bucket['rps']

    print()
    if capacity_limit:
        print(f"⚠️  Capacity limit reached at ~{capacity_limit:.0f} RPS")
        print(f"   (Latency exceeded {latency_threshold}ms or errors occurred)")
    else:
        print(f"✅ System handled up to {time_series[-1]['rps']:.0f} RPS successfully!")

    print()
    print("💾 Detailed results saved to: results/capacity-finding.json")
    print()
    print("Visualize time series:")
    print("   python -m simulations.visualize results/capacity-finding.json")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        test_type = sys.argv[1]
    else:
        test_type = "custom"

    if test_type == "custom":
        asyncio.run(run_custom_loadtest())
    elif test_type == "compare":
        asyncio.run(run_comparative_test())
    elif test_type == "capacity":
        asyncio.run(run_capacity_finding_test())
    else:
        print("Usage:")
        print("  python loadtest_example.py [custom|compare|capacity]")
        print()
        print("Examples:")
        print("  python loadtest_example.py custom    # Run custom load test")
        print("  python loadtest_example.py compare   # Compare cold vs warm start")
        print("  python loadtest_example.py capacity  # Find capacity limit")
        sys.exit(1)
