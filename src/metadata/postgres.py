"""PostgreSQL implementation of metadata store."""
import asyncio
from typing import List, Optional
from uuid import UUID, uuid4
from datetime import datetime
from sqlalchemy import select, delete, and_, func
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy import Column, String, BigInteger, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID as PGUUID, JSONB

from src.config import settings
from src.models import BlobMetadata
from src.metadata.store import MetadataStore

Base = declarative_base()


class BlobMetadataTable(Base):
    """SQLAlchemy model for blob metadata."""

    __tablename__ = "blob_metadata"

    bucket_name = Column(String(255), primary_key=True, nullable=False)
    blob_key = Column(String(1024), primary_key=True, nullable=False)
    version_id = Column(PGUUID(as_uuid=True), nullable=False, default=uuid4)
    storage_account_id = Column(String(100), nullable=False, index=True)
    physical_blob_name = Column(String(1024), nullable=False)
    size_bytes = Column(BigInteger, nullable=False)
    etag = Column(String(128), nullable=False)
    content_type = Column(String(255), nullable=True)
    custom_metadata = Column(JSONB, nullable=False, default={})
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("idx_blob_storage_account", "storage_account_id"),
        Index("idx_blob_version", "version_id"),
        Index("idx_blob_listing", "bucket_name", "blob_key"),
        Index("idx_blob_created_at", "created_at"),
    )


class PostgresMetadataStore(MetadataStore):
    """PostgreSQL-backed metadata store."""

    def __init__(self, connection_url: Optional[str] = None):
        """Initialize PostgreSQL metadata store.

        Args:
            connection_url: PostgreSQL connection URL. Uses settings if not provided.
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

    async def initialize(self):
        """Initialize database schema."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def get(self, bucket_name: str, blob_key: str) -> Optional[BlobMetadata]:
        """Get metadata for a specific blob."""
        async with self.async_session() as session:
            stmt = select(BlobMetadataTable).where(
                and_(
                    BlobMetadataTable.bucket_name == bucket_name,
                    BlobMetadataTable.blob_key == blob_key,
                )
            )
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()

            if row is None:
                return None

            return BlobMetadata(
                bucket_name=row.bucket_name,
                blob_key=row.blob_key,
                version_id=row.version_id,
                storage_account_id=row.storage_account_id,
                physical_blob_name=row.physical_blob_name,
                size_bytes=row.size_bytes,
                etag=row.etag,
                content_type=row.content_type,
                custom_metadata=row.custom_metadata or {},
                created_at=row.created_at,
                updated_at=row.updated_at,
            )

    async def put(
        self,
        bucket_name: str,
        blob_key: str,
        storage_account_id: str,
        physical_blob_name: str,
        size_bytes: int,
        etag: str,
        content_type: Optional[str] = None,
        custom_metadata: Optional[dict] = None,
    ) -> BlobMetadata:
        """Store or update metadata for a blob."""
        async with self.async_session() as session:
            # Check if blob exists
            stmt = select(BlobMetadataTable).where(
                and_(
                    BlobMetadataTable.bucket_name == bucket_name,
                    BlobMetadataTable.blob_key == blob_key,
                )
            )
            result = await session.execute(stmt)
            existing = result.scalar_one_or_none()

            version_id = uuid4()
            now = datetime.utcnow()

            if existing:
                # Update existing
                existing.version_id = version_id
                existing.storage_account_id = storage_account_id
                existing.physical_blob_name = physical_blob_name
                existing.size_bytes = size_bytes
                existing.etag = etag
                existing.content_type = content_type
                existing.custom_metadata = custom_metadata or {}
                existing.updated_at = now
                await session.commit()
                await session.refresh(existing)
                row = existing
            else:
                # Insert new
                row = BlobMetadataTable(
                    bucket_name=bucket_name,
                    blob_key=blob_key,
                    version_id=version_id,
                    storage_account_id=storage_account_id,
                    physical_blob_name=physical_blob_name,
                    size_bytes=size_bytes,
                    etag=etag,
                    content_type=content_type,
                    custom_metadata=custom_metadata or {},
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)

            return BlobMetadata(
                bucket_name=row.bucket_name,
                blob_key=row.blob_key,
                version_id=row.version_id,
                storage_account_id=row.storage_account_id,
                physical_blob_name=row.physical_blob_name,
                size_bytes=row.size_bytes,
                etag=row.etag,
                content_type=row.content_type,
                custom_metadata=row.custom_metadata or {},
                created_at=row.created_at,
                updated_at=row.updated_at,
            )

    async def delete(self, bucket_name: str, blob_key: str) -> bool:
        """Delete metadata for a blob."""
        async with self.async_session() as session:
            stmt = delete(BlobMetadataTable).where(
                and_(
                    BlobMetadataTable.bucket_name == bucket_name,
                    BlobMetadataTable.blob_key == blob_key,
                )
            )
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount > 0

    async def list(
        self,
        bucket_name: str,
        prefix: str = "",
        max_keys: int = 1000,
        continuation_token: Optional[str] = None,
    ) -> tuple[List[BlobMetadata], Optional[str]]:
        """List blobs in a bucket with optional prefix."""
        async with self.async_session() as session:
            # Build query
            stmt = select(BlobMetadataTable).where(
                BlobMetadataTable.bucket_name == bucket_name
            )

            if prefix:
                stmt = stmt.where(BlobMetadataTable.blob_key.startswith(prefix))

            if continuation_token:
                stmt = stmt.where(BlobMetadataTable.blob_key > continuation_token)

            stmt = stmt.order_by(BlobMetadataTable.blob_key).limit(max_keys + 1)

            result = await session.execute(stmt)
            rows = result.scalars().all()

            # Check if there are more results
            has_more = len(rows) > max_keys
            if has_more:
                rows = rows[:max_keys]
                next_token = rows[-1].blob_key
            else:
                next_token = None

            blobs = [
                BlobMetadata(
                    bucket_name=row.bucket_name,
                    blob_key=row.blob_key,
                    version_id=row.version_id,
                    storage_account_id=row.storage_account_id,
                    physical_blob_name=row.physical_blob_name,
                    size_bytes=row.size_bytes,
                    etag=row.etag,
                    content_type=row.content_type,
                    custom_metadata=row.custom_metadata or {},
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ]

            return blobs, next_token

    async def list_buckets(self) -> List[dict]:
        """List all buckets that currently hold at least one blob."""
        async with self.async_session() as session:
            stmt = (
                select(
                    BlobMetadataTable.bucket_name,
                    func.count().label("object_count"),
                    func.coalesce(func.sum(BlobMetadataTable.size_bytes), 0).label(
                        "total_bytes"
                    ),
                    func.max(BlobMetadataTable.updated_at).label("last_modified"),
                )
                .group_by(BlobMetadataTable.bucket_name)
                .order_by(BlobMetadataTable.bucket_name)
            )
            result = await session.execute(stmt)

            return [
                {
                    "bucket_name": row.bucket_name,
                    "object_count": int(row.object_count),
                    "total_bytes": int(row.total_bytes),
                    "last_modified": row.last_modified,
                }
                for row in result.all()
            ]

    async def get_shard_distribution(self) -> List[dict]:
        """Get blob counts and sizes grouped by storage account."""
        async with self.async_session() as session:
            stmt = (
                select(
                    BlobMetadataTable.storage_account_id,
                    func.count().label("object_count"),
                    func.coalesce(func.sum(BlobMetadataTable.size_bytes), 0).label(
                        "total_bytes"
                    ),
                )
                .group_by(BlobMetadataTable.storage_account_id)
                .order_by(BlobMetadataTable.storage_account_id)
            )
            result = await session.execute(stmt)

            return [
                {
                    "storage_account_id": row.storage_account_id,
                    "object_count": int(row.object_count),
                    "total_bytes": int(row.total_bytes),
                }
                for row in result.all()
            ]

    async def version_exists(self, version_id: UUID) -> bool:
        """Check if a version exists in metadata."""
        async with self.async_session() as session:
            stmt = select(func.count()).select_from(BlobMetadataTable).where(
                BlobMetadataTable.version_id == version_id
            )
            result = await session.execute(stmt)
            count = result.scalar_one()
            return count > 0

    async def get_blobs_by_storage_account(
        self, storage_account_id: str, limit: int = 1000
    ) -> List[BlobMetadata]:
        """Get all blobs stored on a specific storage account."""
        async with self.async_session() as session:
            stmt = (
                select(BlobMetadataTable)
                .where(BlobMetadataTable.storage_account_id == storage_account_id)
                .limit(limit)
            )
            result = await session.execute(stmt)
            rows = result.scalars().all()

            return [
                BlobMetadata(
                    bucket_name=row.bucket_name,
                    blob_key=row.blob_key,
                    version_id=row.version_id,
                    storage_account_id=row.storage_account_id,
                    physical_blob_name=row.physical_blob_name,
                    size_bytes=row.size_bytes,
                    etag=row.etag,
                    content_type=row.content_type,
                    custom_metadata=row.custom_metadata or {},
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ]

    async def close(self):
        """Close database connections."""
        await self.engine.dispose()
