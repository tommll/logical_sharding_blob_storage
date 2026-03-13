"""Visualization tools for load test results."""
import json
import argparse
from datetime import datetime
from typing import Dict, List


def print_ascii_chart(data: List[float], title: str, height: int = 10, width: int = 60):
    """Print ASCII chart of data.

    Args:
        data: List of values to chart
        title: Chart title
        height: Chart height in lines
        width: Chart width in characters
    """
    if not data:
        print(f"{title}: No data")
        return

    print(f"\n{title}")
    print("=" * width)

    # Normalize data to chart height
    max_val = max(data)
    min_val = min(data)
    value_range = max_val - min_val if max_val != min_val else 1

    # Create chart
    for row in range(height, 0, -1):
        threshold = min_val + (value_range * row / height)
        line = ""

        for i in range(len(data)):
            # Map data points to chart width
            data_idx = int(i * len(data) / width)
            if data_idx >= len(data):
                data_idx = len(data) - 1

            if data[data_idx] >= threshold:
                line += "█"
            else:
                line += " "

        # Print y-axis label and line
        y_label = f"{threshold:>8.1f}"
        print(f"{y_label} │{line}")

    # Print x-axis
    print(f"{'':>8} └{'─' * width}")
    print(f"{'':>10}0{' ' * (width - 10)}time")
    print()


def print_histogram(data: List[float], title: str, num_buckets: int = 20):
    """Print ASCII histogram of data.

    Args:
        data: List of values
        title: Chart title
        num_buckets: Number of histogram buckets
    """
    if not data:
        print(f"{title}: No data")
        return

    print(f"\n{title}")
    print("=" * 70)

    # Create buckets
    min_val = min(data)
    max_val = max(data)
    bucket_size = (max_val - min_val) / num_buckets if max_val != min_val else 1

    buckets = [0] * num_buckets
    for value in data:
        bucket_idx = min(int((value - min_val) / bucket_size), num_buckets - 1)
        buckets[bucket_idx] += 1

    # Normalize to max width
    max_count = max(buckets) if buckets else 1
    max_bar_width = 50

    # Print buckets
    for i, count in enumerate(buckets):
        bucket_start = min_val + (i * bucket_size)
        bucket_end = bucket_start + bucket_size
        bar_width = int(count / max_count * max_bar_width) if max_count > 0 else 0
        bar = "█" * bar_width

        print(f"{bucket_start:>8.1f}-{bucket_end:<8.1f} │{bar} {count}")

    print()


def visualize_results(filename: str):
    """Visualize load test results from JSON file.

    Args:
        filename: Path to JSON results file
    """
    print(f"\n📊 Loading results from: {filename}\n")

    with open(filename, 'r') as f:
        data = json.load(f)

    summary = data['summary']
    overall = data['overall']
    by_operation = data['by_operation']
    time_series = data['time_series']

    # Print summary
    print("=" * 80)
    print("LOAD TEST RESULTS")
    print("=" * 80)
    print(f"\nTest Duration: {summary['duration_seconds']:.2f} seconds")
    print(f"Total Requests: {summary['total_requests']}")
    print(f"Success Rate: {overall['success_rate']:.2f}%")
    print(f"Average RPS: {summary['total_requests'] / summary['duration_seconds']:.2f}")

    # Latency summary
    print("\n" + "-" * 80)
    print("OVERALL LATENCY (ms)")
    print("-" * 80)
    latency = overall['latency']
    print(f"  Min:    {latency['min_ms']:>8.2f}")
    print(f"  Avg:    {latency['avg_ms']:>8.2f}")
    print(f"  Median: {latency['p50_ms']:>8.2f}")
    print(f"  P95:    {latency['p95_ms']:>8.2f}")
    print(f"  P99:    {latency['p99_ms']:>8.2f}")
    print(f"  Max:    {latency['max_ms']:>8.2f}")

    # Per-operation breakdown
    print("\n" + "-" * 80)
    print("PER-OPERATION BREAKDOWN")
    print("-" * 80)
    print(f"{'Operation':<12} {'Count':<10} {'Success%':<12} {'Avg(ms)':<10} {'P95(ms)':<10} {'P99(ms)':<10}")
    print("-" * 80)

    for op_name, op_data in sorted(by_operation.items()):
        print(
            f"{op_name:<12} "
            f"{op_data['total_requests']:<10} "
            f"{op_data['success_rate']:<12.2f} "
            f"{op_data['latency']['avg_ms']:<10.2f} "
            f"{op_data['latency']['p95_ms']:<10.2f} "
            f"{op_data['latency']['p99_ms']:<10.2f}"
        )

    # Time series charts
    if time_series:
        # RPS over time
        rps_values = [bucket['rps'] for bucket in time_series]
        print_ascii_chart(rps_values, "Requests Per Second Over Time")

        # Latency over time
        latency_values = [bucket['avg_latency_ms'] for bucket in time_series]
        print_ascii_chart(latency_values, "Average Latency (ms) Over Time")

        # Throughput over time
        throughput_values = [bucket['throughput_mbps'] for bucket in time_series]
        print_ascii_chart(throughput_values, "Throughput (MB/s) Over Time")

    # Latency histogram
    all_latencies = [req['latency_ms'] for req in data['requests']]
    print_histogram(all_latencies, "Latency Distribution (ms)", num_buckets=20)

    # Status code distribution
    if overall['status_codes']:
        print("\n" + "-" * 80)
        print("STATUS CODE DISTRIBUTION")
        print("-" * 80)
        for status_code, count in sorted(overall['status_codes'].items()):
            percentage = (count / overall['total_requests']) * 100
            bar_width = int(percentage / 2)  # Scale to 50 chars max
            bar = "█" * bar_width
            print(f"  {status_code}: {bar} {count} ({percentage:.2f}%)")

    # Errors if any
    if overall.get('errors'):
        print("\n" + "-" * 80)
        print("ERRORS")
        print("-" * 80)
        for error, count in sorted(overall['errors'].items(), key=lambda x: -x[1]):
            print(f"  {error}: {count}")

    print("\n" + "=" * 80)


def compare_results(file1: str, file2: str):
    """Compare two load test results.

    Args:
        file1: First results file
        file2: Second results file
    """
    print(f"\n📊 Comparing Results\n")
    print(f"File 1: {file1}")
    print(f"File 2: {file2}\n")

    with open(file1, 'r') as f:
        data1 = json.load(f)

    with open(file2, 'r') as f:
        data2 = json.load(f)

    # Compare overall metrics
    overall1 = data1['overall']
    overall2 = data2['overall']

    print("=" * 80)
    print("COMPARISON")
    print("=" * 80)
    print(f"\n{'Metric':<30} {'File 1':<20} {'File 2':<20} {'Change':<10}")
    print("-" * 80)

    metrics = [
        ('Total Requests', 'total_requests'),
        ('Success Rate (%)', 'success_rate'),
        ('Successful Requests', 'successful_requests'),
        ('Failed Requests', 'failed_requests'),
    ]

    for label, key in metrics:
        val1 = overall1[key]
        val2 = overall2[key]
        diff = val2 - val1
        pct_change = (diff / val1 * 100) if val1 != 0 else 0

        if key == 'success_rate':
            change_str = f"{diff:+.2f}pp"
        else:
            change_str = f"{diff:+.0f} ({pct_change:+.1f}%)"

        print(f"{label:<30} {val1:<20.2f} {val2:<20.2f} {change_str}")

    print("\n" + "-" * 80)
    print("LATENCY COMPARISON")
    print("-" * 80)
    print(f"\n{'Metric':<30} {'File 1 (ms)':<20} {'File 2 (ms)':<20} {'Change':<10}")
    print("-" * 80)

    latency_metrics = [
        ('Average', 'avg_ms'),
        ('Median (P50)', 'p50_ms'),
        ('P95', 'p95_ms'),
        ('P99', 'p99_ms'),
        ('Max', 'max_ms'),
    ]

    for label, key in latency_metrics:
        val1 = overall1['latency'][key]
        val2 = overall2['latency'][key]
        diff = val2 - val1
        pct_change = (diff / val1 * 100) if val1 != 0 else 0

        change_str = f"{diff:+.2f} ({pct_change:+.1f}%)"
        print(f"{label:<30} {val1:<20.2f} {val2:<20.2f} {change_str}")

    print("\n" + "=" * 80)


def main():
    """Main entry point for visualization."""
    parser = argparse.ArgumentParser(description="Visualize load test results")

    parser.add_argument(
        "file",
        help="JSON results file to visualize"
    )

    parser.add_argument(
        "--compare",
        help="Compare with another results file"
    )

    args = parser.parse_args()

    if args.compare:
        compare_results(args.file, args.compare)
    else:
        visualize_results(args.file)


if __name__ == "__main__":
    main()
