"""Metrics collection for traffic simulation."""
import time
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from collections import defaultdict
import statistics
import json


@dataclass
class RequestMetrics:
    """Metrics for a single request."""

    operation: str  # GET, PUT, LIST, HEAD, DELETE
    status_code: int
    latency_ms: float
    size_bytes: int
    timestamp: float
    error: Optional[str] = None
    retry_count: int = 0


@dataclass
class AggregatedMetrics:
    """Aggregated metrics for a set of requests."""

    operation: str
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    total_bytes: int = 0
    latencies_ms: List[float] = field(default_factory=list)
    errors: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    status_codes: Dict[int, int] = field(default_factory=lambda: defaultdict(int))

    @property
    def success_rate(self) -> float:
        """Calculate success rate."""
        if self.total_requests == 0:
            return 0.0
        return (self.successful_requests / self.total_requests) * 100

    @property
    def avg_latency_ms(self) -> float:
        """Calculate average latency."""
        if not self.latencies_ms:
            return 0.0
        return statistics.mean(self.latencies_ms)

    @property
    def p50_latency_ms(self) -> float:
        """Calculate P50 latency."""
        if not self.latencies_ms:
            return 0.0
        return statistics.median(self.latencies_ms)

    @property
    def p95_latency_ms(self) -> float:
        """Calculate P95 latency."""
        if not self.latencies_ms:
            return 0.0
        sorted_latencies = sorted(self.latencies_ms)
        index = int(len(sorted_latencies) * 0.95)
        return sorted_latencies[min(index, len(sorted_latencies) - 1)]

    @property
    def p99_latency_ms(self) -> float:
        """Calculate P99 latency."""
        if not self.latencies_ms:
            return 0.0
        sorted_latencies = sorted(self.latencies_ms)
        index = int(len(sorted_latencies) * 0.99)
        return sorted_latencies[min(index, len(sorted_latencies) - 1)]

    @property
    def max_latency_ms(self) -> float:
        """Get maximum latency."""
        if not self.latencies_ms:
            return 0.0
        return max(self.latencies_ms)

    @property
    def min_latency_ms(self) -> float:
        """Get minimum latency."""
        if not self.latencies_ms:
            return 0.0
        return min(self.latencies_ms)

    @property
    def throughput_mbps(self) -> float:
        """Calculate throughput in MB/s."""
        if not self.latencies_ms:
            return 0.0
        # Total time is from first to last request
        total_time_seconds = (max(self.latencies_ms) - min(self.latencies_ms)) / 1000
        if total_time_seconds == 0:
            return 0.0
        return (self.total_bytes / 1024 / 1024) / total_time_seconds


class MetricsCollector:
    """Collects and aggregates metrics from traffic simulation."""

    def __init__(self):
        """Initialize metrics collector."""
        self.requests: List[RequestMetrics] = []
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None

    def start(self):
        """Mark start of test."""
        self.start_time = time.time()

    def end(self):
        """Mark end of test."""
        self.end_time = time.time()

    def record_request(self, metrics: RequestMetrics):
        """Record a request's metrics."""
        self.requests.append(metrics)

    def get_aggregated_metrics(self) -> Dict[str, AggregatedMetrics]:
        """Get aggregated metrics by operation type."""
        aggregated = defaultdict(
            lambda: AggregatedMetrics(operation="")
        )

        for req in self.requests:
            agg = aggregated[req.operation]
            agg.operation = req.operation
            agg.total_requests += 1
            agg.total_bytes += req.size_bytes
            agg.latencies_ms.append(req.latency_ms)
            agg.status_codes[req.status_code] += 1

            if 200 <= req.status_code < 300:
                agg.successful_requests += 1
            else:
                agg.failed_requests += 1

            if req.error:
                agg.errors[req.error] += 1

        return dict(aggregated)

    def get_overall_metrics(self) -> AggregatedMetrics:
        """Get overall metrics across all operations."""
        overall = AggregatedMetrics(operation="ALL")

        for req in self.requests:
            overall.total_requests += 1
            overall.total_bytes += req.size_bytes
            overall.latencies_ms.append(req.latency_ms)
            overall.status_codes[req.status_code] += 1

            if 200 <= req.status_code < 300:
                overall.successful_requests += 1
            else:
                overall.failed_requests += 1

            if req.error:
                overall.errors[req.error] += 1

        return overall

    def get_time_series(self, bucket_seconds: int = 1) -> List[Dict]:
        """Get time-series metrics bucketed by time.

        Args:
            bucket_seconds: Time bucket size in seconds

        Returns:
            List of time buckets with metrics
        """
        if not self.requests or not self.start_time:
            return []

        # Create buckets
        buckets = defaultdict(lambda: {
            'timestamp': 0,
            'requests': 0,
            'successful': 0,
            'failed': 0,
            'total_latency': 0,
            'bytes': 0,
        })

        for req in self.requests:
            # Calculate bucket
            elapsed = req.timestamp - self.start_time
            bucket_idx = int(elapsed / bucket_seconds)

            bucket = buckets[bucket_idx]
            bucket['timestamp'] = self.start_time + (bucket_idx * bucket_seconds)
            bucket['requests'] += 1
            bucket['total_latency'] += req.latency_ms
            bucket['bytes'] += req.size_bytes

            if 200 <= req.status_code < 300:
                bucket['successful'] += 1
            else:
                bucket['failed'] += 1

        # Convert to list and calculate averages
        result = []
        for bucket_data in sorted(buckets.values(), key=lambda x: x['timestamp']):
            result.append({
                'timestamp': bucket_data['timestamp'],
                'requests': bucket_data['requests'],
                'rps': bucket_data['requests'] / bucket_seconds,
                'successful': bucket_data['successful'],
                'failed': bucket_data['failed'],
                'avg_latency_ms': bucket_data['total_latency'] / bucket_data['requests']
                if bucket_data['requests'] > 0 else 0,
                'throughput_mbps': (bucket_data['bytes'] / 1024 / 1024) / bucket_seconds,
            })

        return result

    def print_summary(self):
        """Print summary of metrics."""
        if not self.requests:
            print("No requests recorded")
            return

        # Overall metrics
        overall = self.get_overall_metrics()
        duration = (self.end_time - self.start_time) if self.end_time and self.start_time else 0

        print("\n" + "=" * 80)
        print("LOAD TEST SUMMARY")
        print("=" * 80)
        print(f"\nDuration: {duration:.2f} seconds")
        print(f"Total Requests: {overall.total_requests}")
        print(f"Successful: {overall.successful_requests} ({overall.success_rate:.2f}%)")
        print(f"Failed: {overall.failed_requests}")
        print(f"Actual RPS: {overall.total_requests / duration:.2f}" if duration > 0 else "N/A")
        print(f"Total Data: {overall.total_bytes / 1024 / 1024:.2f} MB")

        print("\n" + "-" * 80)
        print("LATENCY STATISTICS (ms)")
        print("-" * 80)
        print(f"  Min:     {overall.min_latency_ms:.2f}")
        print(f"  Avg:     {overall.avg_latency_ms:.2f}")
        print(f"  Median:  {overall.p50_latency_ms:.2f}")
        print(f"  P95:     {overall.p95_latency_ms:.2f}")
        print(f"  P99:     {overall.p99_latency_ms:.2f}")
        print(f"  Max:     {overall.max_latency_ms:.2f}")

        # Per-operation metrics
        aggregated = self.get_aggregated_metrics()
        if len(aggregated) > 1:
            print("\n" + "-" * 80)
            print("PER-OPERATION METRICS")
            print("-" * 80)
            print(f"{'Operation':<12} {'Count':<8} {'Success%':<10} {'Avg(ms)':<10} {'P95(ms)':<10} {'P99(ms)':<10}")
            print("-" * 80)

            for op_name in sorted(aggregated.keys()):
                metrics = aggregated[op_name]
                print(
                    f"{op_name:<12} "
                    f"{metrics.total_requests:<8} "
                    f"{metrics.success_rate:<10.2f} "
                    f"{metrics.avg_latency_ms:<10.2f} "
                    f"{metrics.p95_latency_ms:<10.2f} "
                    f"{metrics.p99_latency_ms:<10.2f}"
                )

        # Error summary
        if overall.errors:
            print("\n" + "-" * 80)
            print("ERROR SUMMARY")
            print("-" * 80)
            for error, count in sorted(overall.errors.items(), key=lambda x: -x[1]):
                print(f"  {error}: {count}")

        # Status code distribution
        print("\n" + "-" * 80)
        print("STATUS CODE DISTRIBUTION")
        print("-" * 80)
        for status_code, count in sorted(overall.status_codes.items()):
            percentage = (count / overall.total_requests) * 100
            print(f"  {status_code}: {count} ({percentage:.2f}%)")

        print("\n" + "=" * 80)

    def save_to_file(self, filename: str):
        """Save detailed metrics to JSON file."""
        data = {
            'summary': {
                'start_time': self.start_time,
                'end_time': self.end_time,
                'duration_seconds': (self.end_time - self.start_time)
                if self.end_time and self.start_time else 0,
                'total_requests': len(self.requests),
            },
            'overall': self._metrics_to_dict(self.get_overall_metrics()),
            'by_operation': {
                op: self._metrics_to_dict(metrics)
                for op, metrics in self.get_aggregated_metrics().items()
            },
            'time_series': self.get_time_series(bucket_seconds=1),
            'requests': [
                {
                    'operation': req.operation,
                    'status_code': req.status_code,
                    'latency_ms': req.latency_ms,
                    'size_bytes': req.size_bytes,
                    'timestamp': req.timestamp,
                    'error': req.error,
                    'retry_count': req.retry_count,
                }
                for req in self.requests
            ]
        }

        with open(filename, 'w') as f:
            json.dump(data, f, indent=2)

        print(f"\n✅ Detailed metrics saved to: {filename}")

    def _metrics_to_dict(self, metrics: AggregatedMetrics) -> dict:
        """Convert AggregatedMetrics to dict."""
        return {
            'operation': metrics.operation,
            'total_requests': metrics.total_requests,
            'successful_requests': metrics.successful_requests,
            'failed_requests': metrics.failed_requests,
            'success_rate': metrics.success_rate,
            'total_bytes': metrics.total_bytes,
            'latency': {
                'min_ms': metrics.min_latency_ms,
                'avg_ms': metrics.avg_latency_ms,
                'p50_ms': metrics.p50_latency_ms,
                'p95_ms': metrics.p95_latency_ms,
                'p99_ms': metrics.p99_latency_ms,
                'max_ms': metrics.max_latency_ms,
            },
            'status_codes': dict(metrics.status_codes),
            'errors': dict(metrics.errors),
        }
