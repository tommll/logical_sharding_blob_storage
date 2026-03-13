"""Circuit breaker implementation for storage accounts."""
import time
from typing import Dict, Optional
from dataclasses import dataclass, field
from threading import Lock


@dataclass
class CircuitBreakerState:
    """State for a circuit breaker."""

    account_id: str
    failure_count: int = 0
    last_failure_time: float = 0
    is_open: bool = False
    open_until: float = 0


class CircuitBreaker:
    """Circuit breaker for storage accounts.

    Opens (blocks traffic) after threshold failures within a time window.
    Automatically closes after a timeout period.
    """

    def __init__(
        self,
        failure_threshold: int = 3,
        timeout_seconds: int = 300,
        time_window_seconds: int = 60,
    ):
        """Initialize circuit breaker.

        Args:
            failure_threshold: Number of failures before opening circuit
            timeout_seconds: How long to keep circuit open (seconds)
            time_window_seconds: Time window for counting failures
        """
        self.failure_threshold = failure_threshold
        self.timeout_seconds = timeout_seconds
        self.time_window_seconds = time_window_seconds
        self.states: Dict[str, CircuitBreakerState] = {}
        self.lock = Lock()

    def _get_state(self, account_id: str) -> CircuitBreakerState:
        """Get or create state for an account."""
        if account_id not in self.states:
            self.states[account_id] = CircuitBreakerState(account_id=account_id)
        return self.states[account_id]

    def is_open(self, account_id: str) -> bool:
        """Check if circuit breaker is open for an account."""
        with self.lock:
            state = self._get_state(account_id)
            current_time = time.time()

            # Check if circuit should auto-close
            if state.is_open and current_time >= state.open_until:
                state.is_open = False
                state.failure_count = 0
                return False

            return state.is_open

    def record_success(self, account_id: str):
        """Record a successful operation."""
        with self.lock:
            state = self._get_state(account_id)
            current_time = time.time()

            # Reset failure count on success
            state.failure_count = 0
            state.last_failure_time = 0

            # Close circuit if it was open
            if state.is_open:
                state.is_open = False

    def record_failure(self, account_id: str, error: Optional[Exception] = None):
        """Record a failed operation.

        Args:
            account_id: Storage account identifier
            error: Optional exception that caused the failure
        """
        with self.lock:
            state = self._get_state(account_id)
            current_time = time.time()

            # Reset count if outside time window
            if (
                state.last_failure_time > 0
                and current_time - state.last_failure_time > self.time_window_seconds
            ):
                state.failure_count = 0

            state.failure_count += 1
            state.last_failure_time = current_time

            # Open circuit if threshold exceeded
            if state.failure_count >= self.failure_threshold:
                state.is_open = True
                state.open_until = current_time + self.timeout_seconds

    def get_status(self, account_id: str) -> dict:
        """Get current status of circuit breaker for an account."""
        with self.lock:
            state = self._get_state(account_id)
            current_time = time.time()

            return {
                "account_id": account_id,
                "is_open": state.is_open,
                "failure_count": state.failure_count,
                "seconds_until_close": max(0, state.open_until - current_time)
                if state.is_open
                else 0,
            }

    def reset(self, account_id: str):
        """Manually reset circuit breaker for an account."""
        with self.lock:
            if account_id in self.states:
                del self.states[account_id]

    def get_all_open_circuits(self) -> list[str]:
        """Get list of all account IDs with open circuit breakers."""
        with self.lock:
            current_time = time.time()
            open_circuits = []

            for account_id, state in self.states.items():
                # Auto-close if timeout expired
                if state.is_open and current_time >= state.open_until:
                    state.is_open = False
                    state.failure_count = 0

                if state.is_open:
                    open_circuits.append(account_id)

            return open_circuits
