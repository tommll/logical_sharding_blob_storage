"""Traffic generator for load testing."""
import asyncio
import random
import time
import math
from typing import Optional
import httpx
import numpy as np

from simulations.config import TrafficConfig
from simulations.metrics import MetricsCollector, RequestMetrics


class TrafficGenerator:
    """Generates traffic according to configuration."""

    def __init__(self, config: TrafficConfig, metrics: MetricsCollector):
        """Initialize traffic generator.

        Args:
            config: Traffic configuration
            metrics: Metrics collector
        """
        self.config = config
        self.metrics = metrics
        self.client: Optional[httpx.AsyncClient] = None
        self.uploaded_keys = set()  # Track keys that have been uploaded

    async def initialize(self):
        """Initialize HTTP client."""
        self.client = httpx.AsyncClient(
            base_url=self.config.gateway_url,
            timeout=self.config.request_timeout_seconds,
        )

    async def cleanup(self):
        """Cleanup resources."""
        if self.client:
            await self.client.aclose()

    def _select_operation(self) -> str:
        """Select operation type based on configured percentages."""
        operations = []
        weights = []

        if self.config.read_percentage > 0:
            operations.append("GET")
            weights.append(self.config.read_percentage)

        if self.config.write_percentage > 0:
            operations.append("PUT")
            weights.append(self.config.write_percentage)

        if self.config.list_percentage > 0:
            operations.append("LIST")
            weights.append(self.config.list_percentage)

        if self.config.head_percentage > 0:
            operations.append("HEAD")
            weights.append(self.config.head_percentage)

        if self.config.delete_percentage > 0:
            operations.append("DELETE")
            weights.append(self.config.delete_percentage)

        if not operations:
            return "GET"

        # Normalize weights
        total_weight = sum(weights)
        weights = [w / total_weight for w in weights]

        return np.random.choice(operations, p=weights)

    def _select_bucket(self) -> str:
        """Select a bucket name."""
        bucket_idx = random.randint(0, self.config.num_buckets - 1)
        return f"{self.config.bucket_prefix}-{bucket_idx}"

    def _select_key(self) -> str:
        """Select a key based on distribution."""
        if self.config.key_distribution == "sequential":
            # Sequential access
            key_idx = random.randint(0, self.config.num_unique_keys - 1)

        elif self.config.key_distribution == "zipf":
            # Zipfian distribution (hot keys)
            key_idx = int(np.random.zipf(self.config.zipf_alpha)) % self.config.num_unique_keys

        else:  # uniform
            # Uniform random
            key_idx = random.randint(0, self.config.num_unique_keys - 1)

        return f"key-{key_idx:06d}.bin"

    def _generate_blob_data(self) -> bytes:
        """Generate random blob data."""
        # Add variation to blob size
        variation = random.uniform(
            1 - self.config.blob_size_variation,
            1 + self.config.blob_size_variation
        )
        size = int(self.config.blob_size_bytes * variation)
        return random.randbytes(size)

    async def _execute_request(self, operation: str, bucket: str, key: str) -> RequestMetrics:
        """Execute a single request.

        Args:
            operation: Operation type (GET, PUT, LIST, HEAD, DELETE)
            bucket: Bucket name
            key: Key name

        Returns:
            Request metrics
        """
        start_time = time.time()
        retry_count = 0
        last_error = None

        while True:
            try:
                if operation == "PUT":
                    data = self._generate_blob_data()
                    files = {"file": (key, data, "application/octet-stream")}
                    response = await self.client.put(f"/{bucket}/{key}", files=files)
                    size_bytes = len(data)

                    # Track uploaded key
                    self.uploaded_keys.add((bucket, key))

                elif operation == "GET":
                    # Only read keys that might exist
                    if not self.uploaded_keys and random.random() < 0.5:
                        # If no keys uploaded yet, do a PUT instead
                        return await self._execute_request("PUT", bucket, key)

                    response = await self.client.get(f"/{bucket}/{key}")
                    size_bytes = int(response.headers.get("Content-Length", 0))

                elif operation == "HEAD":
                    # Only head keys that might exist
                    if not self.uploaded_keys and random.random() < 0.5:
                        return await self._execute_request("PUT", bucket, key)

                    response = await self.client.head(f"/{bucket}/{key}")
                    size_bytes = int(response.headers.get("Content-Length", 0))

                elif operation == "LIST":
                    response = await self.client.get(f"/{bucket}/")
                    size_bytes = len(response.content)

                elif operation == "DELETE":
                    # Only delete if we have uploaded keys
                    if not self.uploaded_keys:
                        return await self._execute_request("PUT", bucket, key)

                    response = await self.client.delete(f"/{bucket}/{key}")
                    size_bytes = 0

                    # Remove from tracked keys
                    self.uploaded_keys.discard((bucket, key))

                else:
                    raise ValueError(f"Unknown operation: {operation}")

                # Calculate latency
                latency_ms = (time.time() - start_time) * 1000

                return RequestMetrics(
                    operation=operation,
                    status_code=response.status_code,
                    latency_ms=latency_ms,
                    size_bytes=size_bytes,
                    timestamp=time.time(),
                    retry_count=retry_count,
                )

            except Exception as e:
                last_error = str(e)
                retry_count += 1

                if not self.config.retry_on_error or retry_count >= self.config.max_retries:
                    # Max retries reached or retry disabled
                    latency_ms = (time.time() - start_time) * 1000
                    return RequestMetrics(
                        operation=operation,
                        status_code=500,
                        latency_ms=latency_ms,
                        size_bytes=0,
                        timestamp=time.time(),
                        error=last_error,
                        retry_count=retry_count,
                    )

                # Wait before retry
                await asyncio.sleep(0.1 * retry_count)

    async def _worker(self, worker_id: int, request_queue: asyncio.Queue):
        """Worker that processes requests from queue.

        Args:
            worker_id: Worker identifier
            request_queue: Queue of requests to process
        """
        while True:
            try:
                # Get request from queue
                request = await asyncio.wait_for(request_queue.get(), timeout=1.0)

                if request is None:  # Shutdown signal
                    break

                operation, bucket, key = request

                # Execute request
                metrics = await self._execute_request(operation, bucket, key)
                self.metrics.record_request(metrics)

                request_queue.task_done()

            except asyncio.TimeoutError:
                continue
            except Exception as e:
                print(f"Worker {worker_id} error: {e}")

    def _calculate_target_rps(self, elapsed_seconds: float) -> float:
        """Calculate target RPS based on pattern and elapsed time.

        Args:
            elapsed_seconds: Seconds elapsed since test start

        Returns:
            Target requests per second
        """
        if self.config.pattern == "constant":
            return self.config.requests_per_second

        elif self.config.pattern == "ramp":
            # Linear ramp from start to end RPS
            if not self.config.duration_seconds:
                return self.config.requests_per_second

            progress = min(elapsed_seconds / self.config.duration_seconds, 1.0)
            return self.config.ramp_start_rps + (
                (self.config.ramp_end_rps - self.config.ramp_start_rps) * progress
            )

        elif self.config.pattern == "spike":
            # Constant RPS with periodic spikes
            spike_interval = self.config.spike_duration_seconds * 2
            time_in_cycle = elapsed_seconds % spike_interval

            if time_in_cycle < self.config.spike_duration_seconds:
                # In spike
                return self.config.requests_per_second * self.config.spike_multiplier
            else:
                # Normal
                return self.config.requests_per_second

        elif self.config.pattern == "wave":
            # Sinusoidal wave pattern
            amplitude = self.config.requests_per_second * self.config.wave_amplitude
            offset = self.config.requests_per_second

            wave = amplitude * math.sin(
                2 * math.pi * elapsed_seconds / self.config.wave_period_seconds
            )
            return max(1, offset + wave)

        return self.config.requests_per_second

    async def run(self):
        """Run traffic generation."""
        await self.initialize()

        # Warmup phase
        if self.config.warmup_requests > 0:
            print(f"\n🔥 Warming up with {self.config.warmup_requests} requests...")
            for i in range(self.config.warmup_requests):
                bucket = self._select_bucket()
                key = self._select_key()
                await self._execute_request("PUT", bucket, key)
            print("✅ Warmup completed\n")

        # Create request queue
        request_queue = asyncio.Queue()

        # Start workers
        workers = [
            asyncio.create_task(self._worker(i, request_queue))
            for i in range(self.config.concurrent_workers)
        ]

        # Start metrics collection
        self.metrics.start()

        print(f"🚀 Starting load test...")
        print(f"   Pattern: {self.config.pattern}")
        print(f"   Target RPS: {self.config.requests_per_second}")
        print(f"   Concurrent workers: {self.config.concurrent_workers}")
        print(f"   Duration: {self.config.duration_seconds or 'N/A'} seconds")
        print(f"   Total requests: {self.config.total_requests if not self.config.duration_seconds else 'N/A'}")
        print()

        start_time = time.time()
        requests_sent = 0
        last_report_time = start_time

        try:
            # Duration-based or count-based
            if self.config.duration_seconds:
                # Duration-based test
                while True:
                    elapsed = time.time() - start_time
                    if elapsed >= self.config.duration_seconds:
                        break

                    # Calculate target RPS for current time
                    target_rps = self._calculate_target_rps(elapsed)

                    # Generate request
                    operation = self._select_operation()
                    bucket = self._select_bucket()
                    key = self._select_key()
                    await request_queue.put((operation, bucket, key))
                    requests_sent += 1

                    # Sleep to maintain RPS
                    await asyncio.sleep(1.0 / target_rps)

                    # Periodic reporting
                    if time.time() - last_report_time >= self.config.report_interval_seconds:
                        self._print_progress(elapsed, requests_sent, target_rps)
                        last_report_time = time.time()

            else:
                # Count-based test
                for i in range(self.config.total_requests):
                    elapsed = time.time() - start_time
                    target_rps = self._calculate_target_rps(elapsed)

                    operation = self._select_operation()
                    bucket = self._select_bucket()
                    key = self._select_key()
                    await request_queue.put((operation, bucket, key))
                    requests_sent += 1

                    # Sleep to maintain RPS
                    await asyncio.sleep(1.0 / target_rps)

                    # Periodic reporting
                    if time.time() - last_report_time >= self.config.report_interval_seconds:
                        progress = (i + 1) / self.config.total_requests * 100
                        self._print_progress(elapsed, requests_sent, target_rps, progress)
                        last_report_time = time.time()

        finally:
            # Wait for queue to drain
            await request_queue.join()

            # Stop workers
            for _ in workers:
                await request_queue.put(None)
            await asyncio.gather(*workers, return_exceptions=True)

            # End metrics collection
            self.metrics.end()

            # Cleanup
            await self.cleanup()

        print(f"\n✅ Load test completed!")

    def _print_progress(
        self, elapsed: float, requests_sent: int, current_rps: float, progress: Optional[float] = None
    ):
        """Print progress update."""
        actual_rps = requests_sent / elapsed if elapsed > 0 else 0

        if progress is not None:
            print(
                f"⏱️  Progress: {progress:.1f}% | "
                f"Elapsed: {elapsed:.1f}s | "
                f"Sent: {requests_sent} | "
                f"Actual RPS: {actual_rps:.1f} | "
                f"Target RPS: {current_rps:.1f}"
            )
        else:
            print(
                f"⏱️  Elapsed: {elapsed:.1f}s | "
                f"Sent: {requests_sent} | "
                f"Actual RPS: {actual_rps:.1f} | "
                f"Target RPS: {current_rps:.1f}"
            )
