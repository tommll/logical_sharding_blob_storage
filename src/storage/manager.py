"""Storage account manager with health tracking."""
import random
from typing import List, Optional, Dict
from datetime import datetime
from sqlalchemy import select, update, and_
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy import Column, String, BigInteger, Integer, Boolean, DateTime

from src.config import settings
from src.models import StorageAccount
from src.storage.circuit_breaker import CircuitBreaker

Base = declarative_base()


class StorageAccountTable(Base):
    """SQLAlchemy model for storage accounts."""

    __tablename__ = "storage_accounts"

    account_id = Column(String(100), primary_key=True)
    endpoint = Column(String(255), nullable=False)
    access_key = Column(String(255), nullable=False)
    secret_key = Column(String(255), nullable=False)
    region = Column(String(100), nullable=True)
    current_size_bytes = Column(BigInteger, default=0)
    max_size_bytes = Column(BigInteger, nullable=False)
    current_qps = Column(Integer, default=0)
    max_qps = Column(Integer, nullable=False)
    max_bandwidth_gbps = Column(Integer, nullable=False)
    is_electable = Column(Boolean, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class StorageAccountManager:
    """Manages storage accounts and their health/capacity."""

    def __init__(
        self,
        connection_url: Optional[str] = None,
        circuit_breaker: Optional[CircuitBreaker] = None,
    ):
        """Initialize storage account manager.

        Args:
            connection_url: PostgreSQL connection URL
            circuit_breaker: Circuit breaker instance
        """
        self.connection_url = connection_url or settings.postgres_url
        self.engine = create_async_engine(
            self.connection_url,
            echo=settings.log_level == "DEBUG",
            pool_size=20,
            max_overflow=10,
        )
        self.async_session = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            failure_threshold=settings.circuit_breaker_failure_threshold,
            timeout_seconds=settings.circuit_breaker_timeout,
        )

    async def initialize(self):
        """Initialize database schema and load configured shards."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Load storage shards from configuration
        await self._load_configured_shards()

    async def _load_configured_shards(self):
        """Load storage shards from configuration."""
        shards = settings.parse_storage_shards()

        for shard_id, endpoint, access_key, secret_key, region in shards:
            await self.add_or_update_account(
                account_id=shard_id,
                endpoint=endpoint,
                access_key=access_key,
                secret_key=secret_key,
                region=region,
                max_size_bytes=settings.max_storage_size_gb * 1024 * 1024 * 1024,  # GB to bytes
                max_qps=settings.max_qps,
                max_bandwidth_gbps=settings.max_bandwidth_gbps,
            )

    async def add_or_update_account(
        self,
        account_id: str,
        endpoint: str,
        access_key: str,
        secret_key: str,
        region: Optional[str] = None,
        max_size_bytes: int = 5 * 1024 * 1024 * 1024 * 1024,  # 5 TB default
        max_qps: int = 20000,
        max_bandwidth_gbps: int = 60,
    ) -> StorageAccount:
        """Add or update a storage account."""
        async with self.async_session() as session:
            stmt = select(StorageAccountTable).where(
                StorageAccountTable.account_id == account_id
            )
            result = await session.execute(stmt)
            existing = result.scalar_one_or_none()

            now = datetime.utcnow()

            if existing:
                # Update existing
                existing.endpoint = endpoint
                existing.access_key = access_key
                existing.secret_key = secret_key
                existing.region = region
                existing.max_size_bytes = max_size_bytes
                existing.max_qps = max_qps
                existing.max_bandwidth_gbps = max_bandwidth_gbps
                existing.updated_at = now
                await session.commit()
                await session.refresh(existing)
                row = existing
            else:
                # Insert new
                row = StorageAccountTable(
                    account_id=account_id,
                    endpoint=endpoint,
                    access_key=access_key,
                    secret_key=secret_key,
                    region=region,
                    current_size_bytes=0,
                    max_size_bytes=max_size_bytes,
                    current_qps=0,
                    max_qps=max_qps,
                    max_bandwidth_gbps=max_bandwidth_gbps,
                    is_electable=True,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)

            return self._row_to_model(row)

    async def get_account(self, account_id: str) -> Optional[StorageAccount]:
        """Get a storage account by ID."""
        async with self.async_session() as session:
            stmt = select(StorageAccountTable).where(
                StorageAccountTable.account_id == account_id
            )
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()

            if row is None:
                return None

            return self._row_to_model(row)

    async def get_all_accounts(self) -> List[StorageAccount]:
        """Get all storage accounts."""
        async with self.async_session() as session:
            stmt = select(StorageAccountTable)
            result = await session.execute(stmt)
            rows = result.scalars().all()

            return [self._row_to_model(row) for row in rows]

    async def get_electable_accounts(
        self, preferred_region: Optional[str] = None
    ) -> List[StorageAccount]:
        """Get storage accounts eligible for new blob placement.

        Filters out accounts that are:
        - Not marked as electable
        - Near capacity (>90% size)
        - Near QPS limit (>80%)
        - Have open circuit breakers
        """
        async with self.async_session() as session:
            # Build query for electable accounts
            stmt = select(StorageAccountTable).where(
                and_(
                    StorageAccountTable.is_electable == True,
                )
            )

            result = await session.execute(stmt)
            rows = result.scalars().all()

            # Convert to models and apply additional filters
            accounts = []
            open_circuits = self.circuit_breaker.get_all_open_circuits()

            for row in rows:
                account = self._row_to_model(row)

                # Skip if near capacity
                if account.is_near_capacity:
                    continue

                # Skip if near QPS limit
                if account.is_near_qps_limit:
                    continue

                # Skip if circuit breaker is open
                if account.account_id in open_circuits:
                    continue

                accounts.append(account)

            return accounts

    async def update_size(self, account_id: str, size_delta: int):
        """Update current size for a storage account.

        Args:
            account_id: Storage account ID
            size_delta: Change in size (positive or negative)
        """
        async with self.async_session() as session:
            stmt = (
                update(StorageAccountTable)
                .where(StorageAccountTable.account_id == account_id)
                .values(
                    current_size_bytes=StorageAccountTable.current_size_bytes + size_delta,
                    updated_at=datetime.utcnow(),
                )
            )
            await session.execute(stmt)
            await session.commit()

    async def mark_electable(self, account_id: str, is_electable: bool):
        """Mark a storage account as electable or not."""
        async with self.async_session() as session:
            stmt = (
                update(StorageAccountTable)
                .where(StorageAccountTable.account_id == account_id)
                .values(is_electable=is_electable, updated_at=datetime.utcnow())
            )
            await session.execute(stmt)
            await session.commit()

    def record_success(self, account_id: str):
        """Record successful operation on a storage account."""
        self.circuit_breaker.record_success(account_id)

    def record_failure(self, account_id: str, error: Optional[Exception] = None):
        """Record failed operation on a storage account."""
        self.circuit_breaker.record_failure(account_id, error)

    def is_degraded(self, account_id: str) -> bool:
        """Check if a storage account is degraded (circuit breaker open)."""
        return self.circuit_breaker.is_open(account_id)

    async def get_health_status(self) -> Dict[str, dict]:
        """Get health status of all storage accounts."""
        accounts = await self.get_all_accounts()
        status = {}

        for account in accounts:
            circuit_status = self.circuit_breaker.get_status(account.account_id)
            status[account.account_id] = {
                "region": account.region,
                "is_electable": account.is_electable,
                "size_used_pct": (account.current_size_bytes / account.max_size_bytes * 100)
                if account.max_size_bytes > 0
                else 0,
                "qps_used_pct": (account.current_qps / account.max_qps * 100)
                if account.max_qps > 0
                else 0,
                "circuit_breaker": circuit_status,
            }

        return status

    def _row_to_model(self, row: StorageAccountTable) -> StorageAccount:
        """Convert database row to model."""
        return StorageAccount(
            account_id=row.account_id,
            endpoint=row.endpoint,
            access_key=row.access_key,
            secret_key=row.secret_key,
            region=row.region,
            current_size_bytes=row.current_size_bytes,
            max_size_bytes=row.max_size_bytes,
            current_qps=row.current_qps,
            max_qps=row.max_qps,
            max_bandwidth_gbps=row.max_bandwidth_gbps,
            is_electable=row.is_electable,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def close(self):
        """Close database connections."""
        await self.engine.dispose()
