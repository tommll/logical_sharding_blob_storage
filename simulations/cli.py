"""Command-line interface for traffic simulation."""
import asyncio
import argparse
import sys
from typing import Optional

from simulations.config import TrafficConfig, SCENARIOS
from simulations.metrics import MetricsCollector
from simulations.generator import TrafficGenerator


def create_parser() -> argparse.ArgumentParser:
    """Create argument parser."""
    parser = argparse.ArgumentParser(
        description="Load testing tool for Logical Sharding Layer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run quick test
  python -m simulations.cli --scenario quick-test

  # Run read-heavy workload
  python -m simulations.cli --scenario read-heavy

  # Custom test with 5000 requests at 100 RPS
  python -m simulations.cli --requests 5000 --rps 100 --workers 20

  # Stress test for 5 minutes
  python -m simulations.cli --duration 300 --rps 500 --workers 100

  # Spike test
  python -m simulations.cli --pattern spike --duration 120 --rps 50

  # List available scenarios
  python -m simulations.cli --list-scenarios
        """
    )

    # Scenario selection
    parser.add_argument(
        "--scenario",
        choices=list(SCENARIOS.keys()),
        help="Use a pre-defined scenario"
    )

    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List available scenarios and exit"
    )

    # Gateway
    parser.add_argument(
        "--url",
        default="http://localhost:8000",
        help="Gateway URL (default: http://localhost:8000)"
    )

    # Traffic volume
    parser.add_argument(
        "--requests",
        type=int,
        help="Total number of requests to send"
    )

    parser.add_argument(
        "--duration",
        type=int,
        help="Test duration in seconds (overrides --requests)"
    )

    parser.add_argument(
        "--rps",
        type=int,
        default=10,
        help="Target requests per second (default: 10)"
    )

    # Concurrency
    parser.add_argument(
        "--workers",
        type=int,
        default=10,
        help="Number of concurrent workers (default: 10)"
    )

    # Request mix
    parser.add_argument(
        "--read-pct",
        type=int,
        default=50,
        help="Percentage of GET requests (default: 50)"
    )

    parser.add_argument(
        "--write-pct",
        type=int,
        default=30,
        help="Percentage of PUT requests (default: 30)"
    )

    parser.add_argument(
        "--list-pct",
        type=int,
        default=15,
        help="Percentage of LIST requests (default: 15)"
    )

    parser.add_argument(
        "--head-pct",
        type=int,
        default=5,
        help="Percentage of HEAD requests (default: 5)"
    )

    parser.add_argument(
        "--delete-pct",
        type=int,
        default=0,
        help="Percentage of DELETE requests (default: 0)"
    )

    # Data characteristics
    parser.add_argument(
        "--blob-size",
        type=int,
        default=1024,
        help="Size of blobs in bytes (default: 1024)"
    )

    parser.add_argument(
        "--blob-size-variation",
        type=float,
        default=0.5,
        help="Blob size variation 0-1 (default: 0.5)"
    )

    # Pattern
    parser.add_argument(
        "--pattern",
        choices=["constant", "ramp", "spike", "wave"],
        default="constant",
        help="Traffic pattern (default: constant)"
    )

    # Pattern-specific
    parser.add_argument(
        "--ramp-start-rps",
        type=int,
        default=1,
        help="Starting RPS for ramp pattern (default: 1)"
    )

    parser.add_argument(
        "--ramp-end-rps",
        type=int,
        default=100,
        help="Ending RPS for ramp pattern (default: 100)"
    )

    parser.add_argument(
        "--spike-duration",
        type=int,
        default=10,
        help="Spike duration in seconds (default: 10)"
    )

    parser.add_argument(
        "--spike-multiplier",
        type=float,
        default=5.0,
        help="Spike traffic multiplier (default: 5.0)"
    )

    # Buckets and keys
    parser.add_argument(
        "--buckets",
        type=int,
        default=5,
        help="Number of buckets to use (default: 5)"
    )

    parser.add_argument(
        "--keys",
        type=int,
        default=100,
        help="Number of unique keys (default: 100)"
    )

    parser.add_argument(
        "--key-distribution",
        choices=["uniform", "zipf", "sequential"],
        default="uniform",
        help="Key selection distribution (default: uniform)"
    )

    # Output
    parser.add_argument(
        "--output",
        help="Output file for detailed results (JSON)"
    )

    # Warmup
    parser.add_argument(
        "--warmup",
        type=int,
        default=0,
        help="Number of warmup requests (default: 0)"
    )

    return parser


def list_scenarios():
    """Print available scenarios."""
    print("\n📊 Available Load Test Scenarios")
    print("=" * 80)

    for scenario_name, scenario in SCENARIOS.items():
        print(f"\n{scenario.name} ({scenario_name})")
        print(f"  {scenario.description}")
        print(f"  Requests: {scenario.config.total_requests if scenario.config.total_requests else f'{scenario.config.duration_seconds}s'}")
        print(f"  RPS: {scenario.config.requests_per_second}")
        print(f"  Workers: {scenario.config.concurrent_workers}")
        print(f"  Mix: Read={scenario.config.read_percentage}%, Write={scenario.config.write_percentage}%, "
              f"List={scenario.config.list_percentage}%, Head={scenario.config.head_percentage}%")

    print("\n" + "=" * 80)
    print("\nUsage: python -m simulations.cli --scenario <name>\n")


async def run_test(config: TrafficConfig):
    """Run load test with given configuration."""
    # Validate percentages
    if not config.validate_percentages():
        total = (
            config.read_percentage
            + config.write_percentage
            + config.list_percentage
            + config.head_percentage
            + config.delete_percentage
        )
        print(f"❌ Error: Percentages must sum to 100 (current: {total})")
        sys.exit(1)

    # Create metrics collector
    metrics = MetricsCollector()

    # Create traffic generator
    generator = TrafficGenerator(config, metrics)

    try:
        # Run the test
        await generator.run()

        # Print summary
        metrics.print_summary()

        # Save to file if requested
        if config.output_file:
            metrics.save_to_file(config.output_file)

    except KeyboardInterrupt:
        print("\n\n⚠️  Test interrupted by user")
        metrics.end()
        metrics.print_summary()

    except Exception as e:
        print(f"\n❌ Error during test: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


def main():
    """Main entry point."""
    parser = create_parser()
    args = parser.parse_args()

    # List scenarios
    if args.list_scenarios:
        list_scenarios()
        sys.exit(0)

    # Load config from scenario or args
    if args.scenario:
        config = SCENARIOS[args.scenario].config
        print(f"\n🎯 Running scenario: {SCENARIOS[args.scenario].name}")
        print(f"   {SCENARIOS[args.scenario].description}\n")
    else:
        # Build config from arguments
        config = TrafficConfig(
            gateway_url=args.url,
            total_requests=args.requests or 1000,
            duration_seconds=args.duration,
            requests_per_second=args.rps,
            concurrent_workers=args.workers,
            read_percentage=args.read_pct,
            write_percentage=args.write_pct,
            list_percentage=args.list_pct,
            head_percentage=args.head_pct,
            delete_percentage=args.delete_pct,
            blob_size_bytes=args.blob_size,
            blob_size_variation=args.blob_size_variation,
            pattern=args.pattern,
            ramp_start_rps=args.ramp_start_rps,
            ramp_end_rps=args.ramp_end_rps,
            spike_duration_seconds=args.spike_duration,
            spike_multiplier=args.spike_multiplier,
            num_buckets=args.buckets,
            num_unique_keys=args.keys,
            key_distribution=args.key_distribution,
            output_file=args.output,
            warmup_requests=args.warmup,
        )

    # Run the test
    asyncio.run(run_test(config))


if __name__ == "__main__":
    main()
