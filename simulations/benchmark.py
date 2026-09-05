"""Before/after benchmark for the metadata layer.

Two scenarios are run against the same gateway, with the same dataset and the
same request plan:

  before  HEAD and LIST are answered by the storage accounts themselves, the
          way a client talked to Azure before this layer existed. Requests
          carry `X-Bench-Mode: direct`, which makes the gateway skip the
          metadata store and issue the storage requests that design needed.

  after   HEAD and LIST are answered from PostgreSQL/Redis. Nothing reaches
          the storage accounts.

The gateway counts every request it pushes down to a shard, so the comparison
is measured rather than modelled: the number of operations that had to go
through Azure, per phase, per operation type and per shard.
"""
import argparse
import asyncio
import json
import random
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import httpx

# Azure Blob Storage (hot tier, LRS, East US) list prices per 10,000 requests.
# LIST is billed in the expensive write-class tier, which is why an unnecessary
# LIST costs more than twelve unnecessary reads.
AZURE_PRICE_PER_10K = {
    "PUT": 0.0585,
    "LIST": 0.0585,
    "GET": 0.0047,
    "HEAD": 0.0047,
    "DELETE": 0.0,  # Azure does not bill delete operations
}

OPERATIONS = ("PUT", "GET", "HEAD", "LIST", "DELETE")


@dataclass
class BenchmarkScenario:
    """A workload shape to compare the two designs under."""

    name: str
    description: str
    total_requests: int
    mix: Dict[str, int]
    seed_objects: int = 500
    num_buckets: int = 5
    num_keys: int = 500
    concurrent_workers: int = 10
    blob_size_bytes: int = 1024
    key_distribution: str = "uniform"

    def validate(self):
        """Check the request mix adds up."""
        total = sum(self.mix.values())
        if total != 100:
            raise ValueError(f"Request mix must sum to 100 (got {total})")
        unknown = set(self.mix) - set(OPERATIONS)
        if unknown:
            raise ValueError(f"Unknown operations in mix: {sorted(unknown)}")


# Pre-defined scenarios. The mixes span the range that matters: a workload
# where HEAD/LIST dominate shows the ceiling, a production-like mix shows what
# to actually expect.
BENCHMARK_SCENARIOS: Dict[str, BenchmarkScenario] = {
    "quick": BenchmarkScenario(
        name="Quick Check",
        description="Small run to validate the harness end to end",
        total_requests=200,
        mix={"GET": 30, "PUT": 20, "LIST": 30, "HEAD": 20},
        seed_objects=100,
        num_buckets=3,
        num_keys=100,
        concurrent_workers=5,
    ),
    "realistic-mix": BenchmarkScenario(
        name="Realistic Mixed Workload",
        description="Production-like mix: 40% of traffic is HEAD or LIST",
        total_requests=2000,
        mix={"GET": 40, "PUT": 20, "LIST": 25, "HEAD": 15},
        seed_objects=1000,
        num_buckets=5,
        # More keys than seeded objects, so a share of the HEADs miss. A miss
        # is the worst case for the old design: every shard is probed and none
        # of them answers.
        num_keys=1200,
        concurrent_workers=10,
        key_distribution="zipf",
    ),
    "metadata-heavy": BenchmarkScenario(
        name="Metadata-Intensive",
        description="HEAD/LIST dominated workload — the best case for the layer",
        total_requests=2000,
        mix={"GET": 20, "PUT": 10, "LIST": 40, "HEAD": 30},
        seed_objects=1000,
        num_buckets=5,
        num_keys=1200,
        concurrent_workers=10,
    ),
    "read-heavy": BenchmarkScenario(
        name="Read-Heavy Workload",
        description="Mostly object reads, which both designs must send to storage",
        total_requests=2000,
        mix={"GET": 70, "PUT": 10, "LIST": 10, "HEAD": 10},
        seed_objects=1000,
        num_buckets=5,
        num_keys=1000,
        concurrent_workers=10,
        key_distribution="zipf",
    ),
    "head-only": BenchmarkScenario(
        name="HEAD Only",
        description="Isolates the per-HEAD shard fan-out cost",
        total_requests=1000,
        mix={"HEAD": 100},
        seed_objects=500,
        num_buckets=3,
        num_keys=600,
        concurrent_workers=10,
    ),
    "list-only": BenchmarkScenario(
        name="LIST Only",
        description="Isolates the per-LIST cost, with enough objects to paginate",
        total_requests=150,
        mix={"LIST": 100},
        # Past ~1000 objects per shard a listing needs more than one page, and
        # each extra page is another billable request.
        seed_objects=3500,
        num_buckets=3,
        num_keys=3500,
        concurrent_workers=10,
    ),
}


@dataclass
class PhaseResult:
    """Everything measured for one phase of the benchmark."""

    phase: str
    label: str
    duration_seconds: float
    counters: dict
    objects_in_system: int = 0
    latencies_ms: Dict[str, List[float]] = field(default_factory=dict)
    status_codes: Dict[str, Dict[int, int]] = field(default_factory=dict)
    errors: int = 0

    @property
    def total_storage_ops(self) -> int:
        """Total requests this phase pushed down to storage."""
        return self.counters["total_storage_ops"]

    def storage_ops(self, operation: str) -> int:
        """Storage requests of one type issued during this phase."""
        return self.counters["storage_ops_by_type"].get(operation, 0)

    def client_requests(self, operation: Optional[str] = None) -> int:
        """Client requests the gateway served during this phase."""
        if operation is None:
            return self.counters["total_client_requests"]
        return self.counters["client_requests"].get(operation, 0)

    def percentile(self, operation: str, pct: float) -> float:
        """Latency percentile for one operation, in milliseconds."""
        samples = sorted(self.latencies_ms.get(operation, []))
        if not samples:
            return 0.0
        index = min(int(len(samples) * pct), len(samples) - 1)
        return samples[index]


class BenchmarkRunner:
    """Drives both phases of the benchmark against a running gateway."""

    def __init__(
        self,
        scenario: BenchmarkScenario,
        gateway_url: str,
        bucket_prefix: str,
        seed: int,
        timeout: int = 120,
    ):
        """Initialize the runner.

        Args:
            scenario: Workload to run
            gateway_url: Base URL of the gateway
            bucket_prefix: Prefix for the buckets this run uses
            seed: RNG seed, so both phases replay the identical request plan
            timeout: Per-request timeout in seconds
        """
        self.scenario = scenario
        self.gateway_url = gateway_url.rstrip("/")
        self.bucket_prefix = bucket_prefix
        self.seed = seed
        self.timeout = timeout
        self.client: Optional[httpx.AsyncClient] = None
        self.keys: List[Tuple[str, str]] = []

    async def __aenter__(self):
        self.client = httpx.AsyncClient(
            base_url=self.gateway_url,
            timeout=self.timeout,
        )
        return self

    async def __aexit__(self, *exc_info):
        await self.client.aclose()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    async def check_gateway(self):
        """Fail fast with a clear message if the gateway is not reachable."""
        try:
            response = await self.client.get("/health", timeout=10)
        except Exception as e:
            raise SystemExit(
                f"Cannot reach the gateway at {self.gateway_url}: {e}\n"
                f"Start the stack first: make up"
            )

        if response.status_code != 200:
            raise SystemExit(f"Gateway is unhealthy: HTTP {response.status_code}")

        shards = response.json().get("storage_shards", {})
        print(f"Gateway is up at {self.gateway_url} with {len(shards)} shard(s): "
              f"{', '.join(sorted(shards))}")

    async def count_objects(self) -> int:
        """How many objects the system holds, across every bucket.

        A shard-wide listing costs one request per page of objects it holds,
        so this number is what makes the "before" LIST figure interpretable.
        """
        response = await self.client.get("/api/overview")
        return response.json()["totals"]["objects"]

    async def purge_buckets(self, prefix: str):
        """Delete every benchmark bucket, for a repeatable dataset.

        A shard-wide listing pages through whatever the shards hold, so data
        left behind by an earlier run would inflate the "before" LIST count.
        """
        print(f"\nPurging buckets matching {prefix}*...")

        buckets = (await self.client.get("/api/buckets")).json()["buckets"]
        deleted = 0

        for bucket in buckets:
            if not bucket["name"].startswith(prefix):
                continue

            response = await self.client.get(
                f"/{bucket['name']}/", params={"max-keys": 10000}
            )
            keys = [blob["key"] for blob in response.json().get("blobs", [])]
            await asyncio.gather(
                *(self.client.delete(f"/{bucket['name']}/{key}") for key in keys)
            )
            deleted += len(keys)

        print(f"Deleted {deleted} objects")

    async def seed_dataset(self):
        """Upload the objects both phases read, and remember their keys."""
        scenario = self.scenario
        rng = random.Random(self.seed)

        self.keys = [
            (
                f"{self.bucket_prefix}-{i % scenario.num_buckets}",
                f"key-{i:06d}.bin",
            )
            for i in range(scenario.num_keys)
        ]

        print(f"\nSeeding {scenario.seed_objects} objects "
              f"across {scenario.num_buckets} buckets...")

        semaphore = asyncio.Semaphore(scenario.concurrent_workers)

        async def upload(bucket: str, key: str):
            async with semaphore:
                data = rng.randbytes(scenario.blob_size_bytes)
                await self.client.put(
                    f"/{bucket}/{key}",
                    files={"file": (key, data, "application/octet-stream")},
                )

        started = time.time()
        await asyncio.gather(
            *(upload(bucket, key) for bucket, key in self.keys[: scenario.seed_objects])
        )
        print(f"Seeded in {time.time() - started:.1f}s")

    # ------------------------------------------------------------------
    # Workload
    # ------------------------------------------------------------------

    def build_request_plan(self) -> List[Tuple[str, str, str]]:
        """Build the request sequence, identical for both phases.

        Returns:
            List of (operation, bucket, key) tuples
        """
        scenario = self.scenario
        rng = random.Random(self.seed + 1)

        operations = list(scenario.mix)
        weights = [scenario.mix[op] for op in operations]

        if scenario.key_distribution == "zipf":
            # Hot keys: request rate falls off as 1/rank, so a small part of
            # the keyspace takes most of the traffic.
            key_weights = [1 / (rank + 1) for rank in range(len(self.keys))]
        else:
            key_weights = [1.0] * len(self.keys)

        plan = []
        for _ in range(scenario.total_requests):
            operation = rng.choices(operations, weights=weights, k=1)[0]
            index = rng.choices(range(len(self.keys)), weights=key_weights, k=1)[0]
            bucket, key = self.keys[index]
            plan.append((operation, bucket, key))

        return plan

    async def _send(
        self, operation: str, bucket: str, key: str, headers: Dict[str, str]
    ) -> Tuple[float, int, bool]:
        """Issue one client request and time it.

        Returns:
            Tuple of (latency_ms, status_code, errored)
        """
        started = time.time()
        try:
            if operation == "PUT":
                data = random.randbytes(self.scenario.blob_size_bytes)
                response = await self.client.put(
                    f"/{bucket}/{key}",
                    files={"file": (key, data, "application/octet-stream")},
                    headers=headers,
                )
            elif operation == "GET":
                response = await self.client.get(f"/{bucket}/{key}", headers=headers)
            elif operation == "HEAD":
                response = await self.client.head(f"/{bucket}/{key}", headers=headers)
            elif operation == "LIST":
                response = await self.client.get(f"/{bucket}/", headers=headers)
            elif operation == "DELETE":
                response = await self.client.delete(f"/{bucket}/{key}", headers=headers)
            else:
                raise ValueError(f"Unknown operation: {operation}")

            latency_ms = (time.time() - started) * 1000
            # A 404 is a legitimate outcome for a key that was never written;
            # it still costs storage requests in the "before" design.
            return latency_ms, response.status_code, response.status_code >= 500

        except Exception as e:
            latency_ms = (time.time() - started) * 1000
            print(f"  request failed: {operation} /{bucket}/{key}: {e}")
            return latency_ms, 0, True

    async def run_phase(
        self, phase: str, label: str, plan: List[Tuple[str, str, str]]
    ) -> PhaseResult:
        """Run the whole request plan in one mode and collect the counters.

        Args:
            phase: "before" or "after"
            label: Human-readable name for the phase
            plan: Request plan to replay

        Returns:
            Result for this phase
        """
        headers = {"X-Bench-Mode": "direct"} if phase == "before" else {}

        await self.client.post("/api/backend-ops/reset")

        print(f"\n▶ {label}: replaying {len(plan)} requests "
              f"({self.scenario.concurrent_workers} workers)...")

        latencies: Dict[str, List[float]] = {op: [] for op in OPERATIONS}
        status_codes: Dict[str, Dict[int, int]] = {op: {} for op in OPERATIONS}
        errors = 0
        completed = 0

        queue: asyncio.Queue = asyncio.Queue()
        for request in plan:
            queue.put_nowait(request)

        async def worker():
            nonlocal errors, completed
            while True:
                try:
                    operation, bucket, key = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return

                latency_ms, status, errored = await self._send(
                    operation, bucket, key, headers
                )

                latencies[operation].append(latency_ms)
                status_codes[operation][status] = (
                    status_codes[operation].get(status, 0) + 1
                )
                if errored:
                    errors += 1

                completed += 1
                if completed % max(1, len(plan) // 10) == 0:
                    print(f"    {completed}/{len(plan)} requests")

        started = time.time()
        await asyncio.gather(
            *(worker() for _ in range(self.scenario.concurrent_workers))
        )
        duration = time.time() - started

        counters = (await self.client.get("/api/backend-ops")).json()
        objects_in_system = await self.count_objects()

        print(f"  done in {duration:.1f}s — "
              f"{counters['total_storage_ops']} requests reached storage")

        return PhaseResult(
            phase=phase,
            label=label,
            duration_seconds=duration,
            counters=counters,
            objects_in_system=objects_in_system,
            latencies_ms={op: values for op, values in latencies.items() if values},
            status_codes={op: codes for op, codes in status_codes.items() if codes},
            errors=errors,
        )

    async def run(self, purge_prefix: Optional[str] = None) -> Dict[str, PhaseResult]:
        """Seed, then run the before phase followed by the after phase.

        Args:
            purge_prefix: When set, delete every bucket with this prefix first
        """
        await self.check_gateway()

        if purge_prefix:
            await self.purge_buckets(purge_prefix)

        await self.seed_dataset()

        plan = self.build_request_plan()

        # "before" runs first so its LIST fan-out is not inflated by objects
        # the "after" phase would have written.
        before = await self.run_phase(
            "before", "BEFORE — HEAD/LIST go straight to storage", plan
        )
        after = await self.run_phase(
            "after", "AFTER — HEAD/LIST go through the gateway", plan
        )

        return {"before": before, "after": after}


# ----------------------------------------------------------------------
# Reporting
# ----------------------------------------------------------------------


def _pct_change(before: int, after: int) -> float:
    """Percentage change from before to after (negative means fewer ops)."""
    if before == 0:
        return 0.0
    return (after - before) / before * 100


def _monthly_cost(ops_by_type: Dict[str, int]) -> float:
    """Azure list-price cost of a set of storage requests."""
    return sum(
        count / 10_000 * AZURE_PRICE_PER_10K.get(op, 0.0)
        for op, count in ops_by_type.items()
    )


def build_report(
    key: str,
    scenario: BenchmarkScenario,
    results: Dict[str, PhaseResult],
    projected_rps: int,
) -> dict:
    """Assemble the comparison numbers for printing and for the JSON output."""
    before, after = results["before"], results["after"]

    per_op = {}
    for operation in OPERATIONS:
        before_ops = before.storage_ops(operation)
        after_ops = after.storage_ops(operation)
        requests = before.client_requests(operation)
        per_op[operation] = {
            "client_requests": requests,
            "before_storage_ops": before_ops,
            "after_storage_ops": after_ops,
            "delta": after_ops - before_ops,
            "pct_change": _pct_change(before_ops, after_ops),
            # Storage requests each client request costs. A HEAD that has to
            # probe the shards costs more than one; a HEAD served from
            # metadata costs zero.
            "before_amplification": before_ops / requests if requests else 0,
            "after_amplification": after_ops / requests if requests else 0,
        }

    client_requests = before.client_requests()
    before_total = before.total_storage_ops
    after_total = after.total_storage_ops

    # Same workload, so the cost difference scales linearly with traffic.
    seconds_per_month = 30 * 24 * 3600
    scale = (projected_rps * seconds_per_month) / client_requests if client_requests else 0

    before_cost = _monthly_cost(before.counters["storage_ops_by_type"]) * scale
    after_cost = _monthly_cost(after.counters["storage_ops_by_type"]) * scale

    return {
        "scenario": {
            "key": key,
            "name": scenario.name,
            "description": scenario.description,
            "total_requests": scenario.total_requests,
            "mix": scenario.mix,
            "seed_objects": scenario.seed_objects,
            "num_buckets": scenario.num_buckets,
            "concurrent_workers": scenario.concurrent_workers,
        },
        "client_requests": client_requests,
        "objects_in_system": {
            "after_before_phase": before.objects_in_system,
            "after_after_phase": after.objects_in_system,
        },
        "per_operation": per_op,
        "totals": {
            "before_storage_ops": before_total,
            "after_storage_ops": after_total,
            "delta": after_total - before_total,
            "pct_change": _pct_change(before_total, after_total),
            "before_ops_per_client_request": before_total / client_requests
            if client_requests
            else 0,
            "after_ops_per_client_request": after_total / client_requests
            if client_requests
            else 0,
        },
        "by_shard": {
            "before": before.counters["storage_ops_by_shard"],
            "after": after.counters["storage_ops_by_shard"],
        },
        "latency_ms": {
            operation: {
                "before_p50": before.percentile(operation, 0.50),
                "before_p95": before.percentile(operation, 0.95),
                "after_p50": after.percentile(operation, 0.50),
                "after_p95": after.percentile(operation, 0.95),
            }
            for operation in OPERATIONS
            if operation in before.latencies_ms or operation in after.latencies_ms
        },
        "duration_seconds": {
            "before": before.duration_seconds,
            "after": after.duration_seconds,
        },
        "errors": {"before": before.errors, "after": after.errors},
        "projected_monthly_cost_usd": {
            "assumed_client_rps": projected_rps,
            "before": before_cost,
            "after": after_cost,
            "saved": before_cost - after_cost,
            "pct_saved": _pct_change(before_cost, after_cost),
        },
    }


def print_report(report: dict):
    """Print the comparison as a set of terminal tables."""
    scenario = report["scenario"]
    totals = report["totals"]

    print("\n" + "=" * 78)
    print("STORAGE OPERATION BENCHMARK — before vs. after the metadata layer")
    print("=" * 78)
    print(f"\nScenario:        {scenario['name']} ({scenario['key']}) — "
          f"{scenario['description']}")
    print(f"Client requests: {report['client_requests']}  "
          f"(mix: {', '.join(f'{op} {pct}%' for op, pct in scenario['mix'].items())})")
    print(f"Seeded objects:  {scenario['seed_objects']} "
          f"in {scenario['num_buckets']} buckets")
    print(f"Objects in system after the run: "
          f"{report['objects_in_system']['after_after_phase']} "
          f"(a shard-wide listing pages through these)")

    print("\n" + "-" * 78)
    print("REQUESTS THAT REACHED STORAGE (\"Azure\")")
    print("-" * 78)
    print(f"{'Operation':<10}{'Client reqs':>12}{'Before':>10}{'After':>10}"
          f"{'Delta':>10}{'Change':>10}{'Ops/req':>16}")
    print("-" * 78)

    for operation, row in report["per_operation"].items():
        if row["before_storage_ops"] == 0 and row["after_storage_ops"] == 0:
            continue
        change = f"{row['pct_change']:+.1f}%" if row["before_storage_ops"] else "—"
        amplification = (f"{row['before_amplification']:.2f} → "
                         f"{row['after_amplification']:.2f}")
        print(f"{operation:<10}{row['client_requests']:>12}"
              f"{row['before_storage_ops']:>10}{row['after_storage_ops']:>10}"
              f"{row['delta']:>+10}{change:>10}{amplification:>16}")

    print("-" * 78)
    total_amplification = (f"{totals['before_ops_per_client_request']:.2f} → "
                           f"{totals['after_ops_per_client_request']:.2f}")
    print(f"{'TOTAL':<10}{report['client_requests']:>12}"
          f"{totals['before_storage_ops']:>10}{totals['after_storage_ops']:>10}"
          f"{totals['delta']:>+10}{totals['pct_change']:>9.1f}%"
          f"{total_amplification:>16}")

    print("\n" + "-" * 78)
    print("PER SHARD")
    print("-" * 78)
    shards = sorted(
        set(report["by_shard"]["before"]) | set(report["by_shard"]["after"])
    )
    print(f"{'Shard':<20}{'Before':>12}{'After':>12}{'Change':>12}")
    print("-" * 78)
    for shard in shards:
        before_ops = sum(report["by_shard"]["before"].get(shard, {}).values())
        after_ops = sum(report["by_shard"]["after"].get(shard, {}).values())
        change = f"{_pct_change(before_ops, after_ops):+.1f}%" if before_ops else "—"
        print(f"{shard:<20}{before_ops:>12}{after_ops:>12}{change:>12}")

    print("\n" + "-" * 78)
    print("CLIENT-OBSERVED LATENCY (ms)")
    print("-" * 78)
    print(f"{'Operation':<12}{'Before p50':>13}{'Before p95':>13}"
          f"{'After p50':>13}{'After p95':>13}")
    print("-" * 78)
    for operation, row in report["latency_ms"].items():
        print(f"{operation:<12}{row['before_p50']:>13.1f}{row['before_p95']:>13.1f}"
              f"{row['after_p50']:>13.1f}{row['after_p95']:>13.1f}")

    cost = report["projected_monthly_cost_usd"]
    print("\n" + "-" * 78)
    print(f"PROJECTED MONTHLY REQUEST COST at {cost['assumed_client_rps']} client req/s")
    print("(Azure Blob hot/LRS list prices; storage and egress not included)")
    print("-" * 78)
    print(f"  Before: ${cost['before']:,.2f}/month")
    print(f"  After:  ${cost['after']:,.2f}/month")
    print(f"  Saved:  ${cost['saved']:,.2f}/month ({-cost['pct_saved']:.1f}%)")

    errors = report["errors"]
    if errors["before"] or errors["after"]:
        print(f"\n⚠️  Failed requests — before: {errors['before']}, "
              f"after: {errors['after']}")

    print("=" * 78 + "\n")


def _markdown_section(key: str, report: dict) -> List[str]:
    """Markdown for one scenario's results."""
    scenario = report["scenario"]
    totals = report["totals"]
    cost = report["projected_monthly_cost_usd"]

    lines = [
        f"## {scenario['name']} (`{key}`)",
        "",
        f"{scenario['description']}",
        "",
        f"- Client requests: **{report['client_requests']}** "
        f"({', '.join(f'{op} {pct}%' for op, pct in scenario['mix'].items())})",
        f"- Seeded objects: {scenario['seed_objects']} "
        f"in {scenario['num_buckets']} buckets, "
        f"{scenario['concurrent_workers']} concurrent clients",
        "",
        "| Operation | Client requests | Before | After | Delta | Change | Storage ops per request |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]

    for operation, row in report["per_operation"].items():
        if row["before_storage_ops"] == 0 and row["after_storage_ops"] == 0:
            continue
        change = f"{row['pct_change']:+.1f}%" if row["before_storage_ops"] else "—"
        lines.append(
            f"| {operation} | {row['client_requests']} | {row['before_storage_ops']} "
            f"| {row['after_storage_ops']} | {row['delta']:+} | {change} "
            f"| {row['before_amplification']:.2f} → {row['after_amplification']:.2f} |"
        )

    lines += [
        f"| **Total** | **{report['client_requests']}** "
        f"| **{totals['before_storage_ops']}** | **{totals['after_storage_ops']}** "
        f"| **{totals['delta']:+}** | **{totals['pct_change']:+.1f}%** "
        f"| **{totals['before_ops_per_client_request']:.2f} → "
        f"{totals['after_ops_per_client_request']:.2f}** |",
        "",
        "Client-observed latency (ms):",
        "",
        "| Operation | Before p50 | Before p95 | After p50 | After p95 |",
        "|---|---:|---:|---:|---:|",
    ]

    for operation, row in report["latency_ms"].items():
        lines.append(
            f"| {operation} | {row['before_p50']:.1f} | {row['before_p95']:.1f} "
            f"| {row['after_p50']:.1f} | {row['after_p95']:.1f} |"
        )

    lines += [
        "",
        f"Projected request cost at {cost['assumed_client_rps']} client req/s: "
        f"**${cost['before']:,.0f}/month → ${cost['after']:,.0f}/month** "
        f"(saves ${cost['saved']:,.0f}, {-cost['pct_saved']:.1f}%).",
        "",
    ]
    return lines


def write_markdown(reports: Dict[str, dict], path: str):
    """Write the comparison for every scenario as a Markdown report."""
    lines = [
        "# Storage Operation Benchmark",
        "",
        "How many operations reach the storage accounts when HEAD and LIST go "
        "straight to storage (**before**), versus when the gateway answers "
        "them from its metadata store (**after**). Both phases replay the "
        "identical request plan against the identical dataset.",
        "",
        "",
        "Storage ops per request for LIST is *shards × pages*: with no metadata layer every shard has to be enumerated, and each page of results is its own billable request, so the figure grows with how many objects the shards hold — orphaned blobs from overwrites included.",
        "",
        "## Summary",
        "",
        "| Scenario | Client requests | Storage ops before | Storage ops after | Change |",
        "|---|---:|---:|---:|---:|",
    ]

    for key, report in reports.items():
        totals = report["totals"]
        lines.append(
            f"| {report['scenario']['name']} (`{key}`) | {report['client_requests']} "
            f"| {totals['before_storage_ops']} | {totals['after_storage_ops']} "
            f"| {totals['pct_change']:+.1f}% |"
        )

    lines.append("")

    for key, report in reports.items():
        lines += _markdown_section(key, report)

    with open(path, "w") as handle:
        handle.write("\n".join(lines))
    print(f"Markdown report written to {path}")


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------


def create_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        description="Benchmark how many operations reach storage, with and "
                    "without the metadata layer answering HEAD/LIST",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Validate the harness
  python -m simulations.benchmark --scenario quick

  # Production-like mix, save both reports
  python -m simulations.benchmark --scenario realistic-mix \\
      --output results.json --markdown BENCHMARK_RESULTS.md

  # Run every scenario
  python -m simulations.benchmark --all
        """,
    )
    parser.add_argument(
        "--scenario",
        choices=list(BENCHMARK_SCENARIOS),
        default="realistic-mix",
        help="Scenario to run (default: realistic-mix)",
    )
    parser.add_argument(
        "--all", action="store_true", help="Run every scenario in sequence"
    )
    parser.add_argument(
        "--list-scenarios", action="store_true", help="List scenarios and exit"
    )
    parser.add_argument(
        "--url", default="http://localhost:8000", help="Gateway URL"
    )
    parser.add_argument(
        "--requests", type=int, help="Override the scenario's request count"
    )
    parser.add_argument(
        "--seed-objects", type=int, help="Override how many objects to seed"
    )
    parser.add_argument(
        "--workers", type=int, help="Override the number of concurrent workers"
    )
    parser.add_argument(
        "--bucket-prefix",
        default="bench",
        help="Bucket prefix for this run (default: bench)",
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="RNG seed for the request plan"
    )
    parser.add_argument(
        "--projected-rps",
        type=int,
        default=1000,
        help="Client req/s to project monthly cost at (default: 1000)",
    )
    parser.add_argument(
        "--purge",
        action="store_true",
        help="Delete every benchmark bucket before seeding, for a repeatable dataset",
    )
    parser.add_argument("--output", help="Write the full results as JSON to this path")
    parser.add_argument("--markdown", help="Write a Markdown report to this path")
    return parser


def list_scenarios():
    """Print the available scenarios."""
    print("\nBenchmark scenarios")
    print("=" * 78)
    for key, scenario in BENCHMARK_SCENARIOS.items():
        mix = ", ".join(f"{op} {pct}%" for op, pct in scenario.mix.items())
        print(f"\n{key}  —  {scenario.name}")
        print(f"  {scenario.description}")
        print(f"  {scenario.total_requests} requests | mix: {mix}")
        print(f"  seeds {scenario.seed_objects} objects "
              f"in {scenario.num_buckets} buckets")
    print("\n" + "=" * 78)
    print("\nUsage: python -m simulations.benchmark --scenario <name>\n")


async def run_scenario(key: str, args) -> dict:
    """Run one scenario and print its report."""
    scenario = BENCHMARK_SCENARIOS[key]

    if args.requests:
        scenario.total_requests = args.requests
    if args.seed_objects:
        scenario.seed_objects = args.seed_objects
        scenario.num_keys = max(scenario.num_keys, args.seed_objects)
    if args.workers:
        scenario.concurrent_workers = args.workers

    scenario.validate()

    print(f"\n🎯 {scenario.name}: {scenario.description}")

    async with BenchmarkRunner(
        scenario=scenario,
        gateway_url=args.url,
        bucket_prefix=f"{args.bucket_prefix}-{key}",
        seed=args.seed,
    ) as runner:
        results = await runner.run(
            purge_prefix=args.bucket_prefix if args.purge else None
        )

    report = build_report(key, scenario, results, args.projected_rps)
    print_report(report)
    return report


async def main_async(args):
    """Run the selected scenarios and write the requested outputs."""
    keys = list(BENCHMARK_SCENARIOS) if args.all else [args.scenario]

    reports = {}
    for key in keys:
        reports[key] = await run_scenario(key, args)

    if len(reports) > 1:
        print("=" * 78)
        print("SUMMARY ACROSS SCENARIOS")
        print("=" * 78)
        print(f"{'Scenario':<20}{'Before':>12}{'After':>12}{'Change':>12}")
        print("-" * 78)
        for key, report in reports.items():
            totals = report["totals"]
            print(f"{key:<20}{totals['before_storage_ops']:>12}"
                  f"{totals['after_storage_ops']:>12}"
                  f"{totals['pct_change']:>11.1f}%")
        print()

    if args.output:
        payload = reports if len(reports) > 1 else next(iter(reports.values()))
        with open(args.output, "w") as handle:
            json.dump(payload, handle, indent=2)
        print(f"JSON results written to {args.output}")

    if args.markdown:
        write_markdown(reports, args.markdown)


def main():
    """Entry point."""
    args = create_parser().parse_args()

    if args.list_scenarios:
        list_scenarios()
        return

    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        print("\nBenchmark interrupted")
        sys.exit(1)


if __name__ == "__main__":
    main()
