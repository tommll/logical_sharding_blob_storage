"""Placement algorithm for blob sharding."""
import random
from typing import Optional
import structlog

from src.models import StorageAccount
from src.storage.manager import StorageAccountManager

logger = structlog.get_logger()


class PlacementAlgorithm:
    """Algorithm for selecting storage accounts for blob placement."""

    def __init__(self, storage_manager: StorageAccountManager):
        """Initialize placement algorithm.

        Args:
            storage_manager: Storage account manager instance
        """
        self.storage_manager = storage_manager

    async def select_shard(
        self,
        bucket_name: str,
        blob_key: str,
        preferred_region: Optional[str] = None,
    ) -> StorageAccount:
        """Select a storage account for a new blob.

        Algorithm:
        1. Get all electable accounts (not near limits, no open circuit breakers)
        2. If all circuit breakers are open, pick a random account anyway
        3. Prefer accounts in the preferred region if specified
        4. Otherwise pick a random electable account

        Args:
            bucket_name: Bucket name (not currently used in selection, but available for future logic)
            blob_key: Blob key (not currently used in selection, but available for future logic)
            preferred_region: Preferred region for placement

        Returns:
            Selected storage account

        Raises:
            RuntimeError: If no storage accounts are available
        """
        # Get electable accounts
        electable = await self.storage_manager.get_electable_accounts(preferred_region)

        # If no electable accounts, fall back to all accounts (circuit breakers all open)
        if not electable:
            logger.warning(
                "no_electable_accounts",
                bucket=bucket_name,
                key=blob_key,
                msg="All circuit breakers open or accounts at capacity, falling back to random selection",
            )
            all_accounts = await self.storage_manager.get_all_accounts()
            if not all_accounts:
                raise RuntimeError("No storage accounts configured")
            return random.choice(all_accounts)

        # Prefer regional accounts if specified
        if preferred_region:
            regional = [a for a in electable if a.region == preferred_region]
            if regional:
                selected = random.choice(regional)
                logger.info(
                    "shard_selected",
                    bucket=bucket_name,
                    key=blob_key,
                    shard=selected.account_id,
                    region=selected.region,
                    selection_type="regional",
                )
                return selected

        # Fallback to any electable account
        selected = random.choice(electable)
        logger.info(
            "shard_selected",
            bucket=bucket_name,
            key=blob_key,
            shard=selected.account_id,
            region=selected.region,
            selection_type="random",
        )
        return selected

    async def select_shard_with_retry(
        self,
        bucket_name: str,
        blob_key: str,
        preferred_region: Optional[str] = None,
        exclude_shards: Optional[set] = None,
    ) -> StorageAccount:
        """Select a shard, excluding previously failed shards.

        Args:
            bucket_name: Bucket name
            blob_key: Blob key
            preferred_region: Preferred region
            exclude_shards: Set of shard IDs to exclude from selection

        Returns:
            Selected storage account

        Raises:
            RuntimeError: If no suitable shards are available
        """
        exclude_shards = exclude_shards or set()

        # Get electable accounts
        electable = await self.storage_manager.get_electable_accounts(preferred_region)

        # Filter out excluded shards
        available = [a for a in electable if a.account_id not in exclude_shards]

        if not available:
            logger.warning(
                "no_available_shards_after_exclusion",
                bucket=bucket_name,
                key=blob_key,
                excluded=list(exclude_shards),
                msg="No available shards after exclusion, trying all accounts",
            )
            # Try all accounts, excluding failed ones
            all_accounts = await self.storage_manager.get_all_accounts()
            available = [a for a in all_accounts if a.account_id not in exclude_shards]

            if not available:
                raise RuntimeError(
                    f"No storage accounts available after excluding: {exclude_shards}"
                )

        # Prefer regional if specified
        if preferred_region:
            regional = [a for a in available if a.region == preferred_region]
            if regional:
                return random.choice(regional)

        return random.choice(available)
