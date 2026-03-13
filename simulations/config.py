"""Configuration for traffic simulations."""
from typing import Optional, Literal
from pydantic import BaseModel, Field


class TrafficConfig(BaseModel):
    """Configuration for traffic generation."""

    # Gateway endpoint
    gateway_url: str = Field(default="http://localhost:8000", description="Gateway URL")

    # Traffic volume
    total_requests: int = Field(default=1000, ge=1, description="Total number of requests to send")
    duration_seconds: Optional[int] = Field(
        default=None, ge=1, description="Duration in seconds (overrides total_requests if set)"
    )
    requests_per_second: int = Field(default=10, ge=1, description="Target requests per second")

    # Concurrency
    concurrent_workers: int = Field(default=10, ge=1, le=1000, description="Number of concurrent workers")

    # Request mix (percentages, should sum to 100)
    read_percentage: int = Field(default=50, ge=0, le=100, description="Percentage of GET requests")
    write_percentage: int = Field(default=30, ge=0, le=100, description="Percentage of PUT requests")
    list_percentage: int = Field(default=15, ge=0, le=100, description="Percentage of LIST requests")
    head_percentage: int = Field(default=5, ge=0, le=100, description="Percentage of HEAD requests")
    delete_percentage: int = Field(default=0, ge=0, le=100, description="Percentage of DELETE requests")

    # Data characteristics
    blob_size_bytes: int = Field(default=1024, ge=1, description="Size of blobs to upload (bytes)")
    blob_size_variation: float = Field(
        default=0.5, ge=0, le=1, description="Variation in blob size (0-1)"
    )

    # Workload pattern
    pattern: Literal["constant", "ramp", "spike", "wave"] = Field(
        default="constant", description="Traffic pattern"
    )

    # Pattern-specific settings
    ramp_start_rps: int = Field(default=1, ge=1, description="Starting RPS for ramp pattern")
    ramp_end_rps: int = Field(default=100, ge=1, description="Ending RPS for ramp pattern")
    spike_duration_seconds: int = Field(default=10, ge=1, description="Duration of spike")
    spike_multiplier: float = Field(default=5.0, ge=1, description="Spike traffic multiplier")
    wave_period_seconds: int = Field(default=60, ge=1, description="Wave period in seconds")
    wave_amplitude: float = Field(default=0.5, ge=0, le=1, description="Wave amplitude (0-1)")

    # Bucket configuration
    num_buckets: int = Field(default=5, ge=1, description="Number of buckets to use")
    bucket_prefix: str = Field(default="loadtest", description="Prefix for bucket names")

    # Key distribution
    num_unique_keys: int = Field(default=100, ge=1, description="Number of unique keys")
    key_distribution: Literal["uniform", "zipf", "sequential"] = Field(
        default="uniform", description="Key selection distribution"
    )
    zipf_alpha: float = Field(default=1.5, ge=0.1, le=5, description="Zipf distribution parameter")

    # Reporting
    report_interval_seconds: int = Field(default=5, ge=1, description="Metrics reporting interval")
    output_file: Optional[str] = Field(default=None, description="Output file for results (JSON)")

    # Warmup
    warmup_requests: int = Field(default=0, ge=0, description="Number of warmup requests before test")

    # Error handling
    retry_on_error: bool = Field(default=False, description="Retry failed requests")
    max_retries: int = Field(default=3, ge=0, description="Maximum number of retries")

    # Timeout
    request_timeout_seconds: int = Field(default=30, ge=1, description="Request timeout in seconds")

    def validate_percentages(self) -> bool:
        """Validate that percentages sum to 100."""
        total = (
            self.read_percentage
            + self.write_percentage
            + self.list_percentage
            + self.head_percentage
            + self.delete_percentage
        )
        return total == 100


class SimulationScenario(BaseModel):
    """Pre-defined simulation scenario."""

    name: str
    description: str
    config: TrafficConfig


# Pre-defined scenarios
SCENARIOS = {
    "quick-test": SimulationScenario(
        name="Quick Test",
        description="Quick validation test with 100 requests",
        config=TrafficConfig(
            total_requests=100,
            requests_per_second=10,
            concurrent_workers=5,
            read_percentage=50,
            write_percentage=50,
            list_percentage=0,
            head_percentage=0,
            delete_percentage=0,
        ),
    ),
    "read-heavy": SimulationScenario(
        name="Read-Heavy Workload",
        description="Simulates read-heavy workload (80% reads)",
        config=TrafficConfig(
            total_requests=5000,
            requests_per_second=100,
            concurrent_workers=20,
            read_percentage=80,
            write_percentage=10,
            list_percentage=5,
            head_percentage=5,
            delete_percentage=0,
            key_distribution="zipf",  # Hot keys
        ),
    ),
    "write-heavy": SimulationScenario(
        name="Write-Heavy Workload",
        description="Simulates write-heavy workload (70% writes)",
        config=TrafficConfig(
            total_requests=5000,
            requests_per_second=50,
            concurrent_workers=30,
            read_percentage=20,
            write_percentage=70,
            list_percentage=5,
            head_percentage=5,
            delete_percentage=0,
        ),
    ),
    "metadata-intensive": SimulationScenario(
        name="Metadata-Intensive",
        description="Heavy on HEAD/LIST operations to test metadata layer",
        config=TrafficConfig(
            total_requests=10000,
            requests_per_second=200,
            concurrent_workers=50,
            read_percentage=20,
            write_percentage=20,
            list_percentage=40,
            head_percentage=20,
            delete_percentage=0,
        ),
    ),
    "stress-test": SimulationScenario(
        name="Stress Test",
        description="High load stress test",
        config=TrafficConfig(
            duration_seconds=300,  # 5 minutes
            requests_per_second=500,
            concurrent_workers=100,
            read_percentage=40,
            write_percentage=40,
            list_percentage=10,
            head_percentage=10,
            delete_percentage=0,
            blob_size_bytes=10240,  # 10KB
        ),
    ),
    "spike-test": SimulationScenario(
        name="Spike Test",
        description="Tests handling of sudden traffic spikes",
        config=TrafficConfig(
            duration_seconds=120,
            requests_per_second=50,
            concurrent_workers=50,
            pattern="spike",
            spike_duration_seconds=20,
            spike_multiplier=10.0,
            read_percentage=50,
            write_percentage=30,
            list_percentage=10,
            head_percentage=10,
            delete_percentage=0,
        ),
    ),
    "ramp-test": SimulationScenario(
        name="Ramp Test",
        description="Gradually increase load to find breaking point",
        config=TrafficConfig(
            duration_seconds=300,
            requests_per_second=10,
            concurrent_workers=50,
            pattern="ramp",
            ramp_start_rps=10,
            ramp_end_rps=500,
            read_percentage=50,
            write_percentage=30,
            list_percentage=10,
            head_percentage=10,
            delete_percentage=0,
        ),
    ),
    "realistic-mix": SimulationScenario(
        name="Realistic Mixed Workload",
        description="Realistic production-like workload",
        config=TrafficConfig(
            duration_seconds=600,  # 10 minutes
            requests_per_second=100,
            concurrent_workers=30,
            read_percentage=45,
            write_percentage=25,
            list_percentage=15,
            head_percentage=10,
            delete_percentage=5,
            blob_size_bytes=5120,  # 5KB
            blob_size_variation=0.8,  # High variation
            key_distribution="zipf",  # Realistic hot keys
            num_unique_keys=1000,
        ),
    ),
}
