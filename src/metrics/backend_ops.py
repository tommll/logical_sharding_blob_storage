"""Counters for operations that actually reach the underlying storage.

Every call the gateway makes against a storage shard (Azure Blob / S3 / MinIO)
is a billable request against that account's QPS budget.  The counters here are
what the before/after benchmark reads to answer a single question: how many
requests did the workload push down to storage?
"""
import threading
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator, Optional


class BackendOpCounter:
    """Thread-safe tally of storage requests, split by op, shard and caller.

    The `source` dimension records which gateway request produced the storage
    call ("HEAD", "LIST", "GET", ...), so a LIST fan-out that issues many
    storage LIST pages is still attributable to the one client request.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._ops: Dict[str, int] = defaultdict(int)
        self._by_shard: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._by_source: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._client_requests: Dict[str, int] = defaultdict(int)

    def record(self, op: str, shard: str, count: int = 1, source: Optional[str] = None):
        """Record `count` storage requests of type `op` against `shard`.

        Args:
            op: Storage operation (PUT/GET/HEAD/LIST/DELETE)
            shard: Storage account id the request went to
            count: Number of requests (a paginated LIST costs one per page)
            source: Client-facing operation that triggered it (defaults to `op`)
        """
        source = source or op
        with self._lock:
            self._ops[op] += count
            self._by_shard[shard][op] += count
            self._by_source[source][op] += count

    def record_client_request(self, operation: str, count: int = 1):
        """Record a client request handled by the gateway (the denominator)."""
        with self._lock:
            self._client_requests[operation] += count

    def snapshot(self) -> dict:
        """Return a plain-dict copy of the current counters."""
        with self._lock:
            ops = dict(self._ops)
            by_shard = {s: dict(v) for s, v in self._by_shard.items()}
            by_source = {s: dict(v) for s, v in self._by_source.items()}
            client_requests = dict(self._client_requests)

        return {
            "total_storage_ops": sum(ops.values()),
            "storage_ops_by_type": ops,
            "storage_ops_by_shard": by_shard,
            "storage_ops_by_client_op": by_source,
            "client_requests": client_requests,
            "total_client_requests": sum(client_requests.values()),
        }

    def reset(self):
        """Zero every counter (called between benchmark phases)."""
        with self._lock:
            self._ops.clear()
            self._by_shard.clear()
            self._by_source.clear()
            self._client_requests.clear()


# Process-wide counter used by the gateway.
backend_ops = BackendOpCounter()

# The client operation currently being served.  A context var rather than a
# plain attribute so concurrent requests never steal each other's attribution.
current_client_op: ContextVar[Optional[str]] = ContextVar("current_client_op", default=None)


@contextmanager
def client_op(operation: str) -> Iterator[None]:
    """Attribute storage requests made in this block to `operation`."""
    token = current_client_op.set(operation)
    try:
        yield
    finally:
        current_client_op.reset(token)
