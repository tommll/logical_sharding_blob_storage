"""Configuration management for the logical sharding layer."""
import os
from typing import List, Tuple
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Gateway Configuration
    gateway_host: str = Field(default="0.0.0.0", alias="GATEWAY_HOST")
    gateway_port: int = Field(default=8000, alias="GATEWAY_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # Comma-separated list of origins allowed to call the gateway from a
    # browser (the standalone UI app). "*" allows any origin.
    cors_origins: str = Field(default="*", alias="CORS_ORIGINS")

    # PostgreSQL Configuration
    postgres_host: str = Field(default="localhost", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    postgres_db: str = Field(default="blob_metadata", alias="POSTGRES_DB")
    postgres_user: str = Field(default="postgres", alias="POSTGRES_USER")
    postgres_password: str = Field(default="postgres", alias="POSTGRES_PASSWORD")

    # Redis Configuration
    redis_host: str = Field(default="localhost", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_db: int = Field(default=0, alias="REDIS_DB")

    # Storage Shards Configuration
    # Format: shard_id,endpoint,access_key,secret_key,region;...
    storage_shards: str = Field(
        default="shard-1,localhost:9000,minioadmin,minioadmin,us-east-1",
        alias="STORAGE_SHARDS"
    )

    # Circuit Breaker Configuration
    circuit_breaker_timeout: int = Field(default=300, alias="CIRCUIT_BREAKER_TIMEOUT")
    circuit_breaker_failure_threshold: int = Field(default=3, alias="CIRCUIT_BREAKER_FAILURE_THRESHOLD")

    # Storage Account Limits
    max_storage_size_gb: int = Field(default=5000, alias="MAX_STORAGE_SIZE_GB")
    max_qps: int = Field(default=20000, alias="MAX_QPS")
    max_bandwidth_gbps: int = Field(default=60, alias="MAX_BANDWIDTH_GBPS")

    # Cleanup Configuration
    cleanup_interval_hours: int = Field(default=24, alias="CLEANUP_INTERVAL_HOURS")
    cleanup_retention_hours: int = Field(default=48, alias="CLEANUP_RETENTION_HOURS")

    class Config:
        env_file = ".env"
        case_sensitive = False

    @property
    def postgres_url(self) -> str:
        """Get PostgreSQL connection URL."""
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        """Get Redis connection URL."""
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"

    def parse_cors_origins(self) -> List[str]:
        """Parse the allowed CORS origins into a list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def parse_storage_shards(self) -> List[Tuple[str, str, str, str, str]]:
        """Parse storage shards configuration.

        Returns:
            List of tuples: (shard_id, endpoint, access_key, secret_key, region)
        """
        shards = []
        for shard_config in self.storage_shards.split(";"):
            parts = shard_config.strip().split(",")
            if len(parts) == 5:
                shards.append(tuple(parts))
        return shards


# Global settings instance
settings = Settings()
