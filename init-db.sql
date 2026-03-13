-- Initialize blob metadata database

-- Table for tracking blob metadata
CREATE TABLE IF NOT EXISTS blob_metadata (
    bucket_name VARCHAR(255) NOT NULL,
    blob_key VARCHAR(1024) NOT NULL,
    version_id UUID NOT NULL DEFAULT gen_random_uuid(),
    storage_account_id VARCHAR(100) NOT NULL,
    physical_blob_name VARCHAR(1024) NOT NULL,
    size_bytes BIGINT NOT NULL,
    etag VARCHAR(128) NOT NULL,
    content_type VARCHAR(255),
    custom_metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    PRIMARY KEY (bucket_name, blob_key)
);

-- Index for fast lookups by storage account
CREATE INDEX idx_blob_storage_account ON blob_metadata(storage_account_id);

-- Index for fast lookups by version
CREATE INDEX idx_blob_version ON blob_metadata(version_id);

-- Index for listing blobs with prefix
CREATE INDEX idx_blob_listing ON blob_metadata(bucket_name, blob_key);

-- Index for created_at for cleanup queries
CREATE INDEX idx_blob_created_at ON blob_metadata(created_at);

-- Table for tracking storage account health and capacity
CREATE TABLE IF NOT EXISTS storage_accounts (
    account_id VARCHAR(100) PRIMARY KEY,
    endpoint VARCHAR(255) NOT NULL,
    access_key VARCHAR(255) NOT NULL,
    secret_key VARCHAR(255) NOT NULL,
    region VARCHAR(100),
    current_size_bytes BIGINT DEFAULT 0,
    max_size_bytes BIGINT NOT NULL,
    current_qps INTEGER DEFAULT 0,
    max_qps INTEGER NOT NULL,
    max_bandwidth_gbps INTEGER NOT NULL,
    is_electable BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Table for tracking circuit breaker state
CREATE TABLE IF NOT EXISTS circuit_breaker_events (
    id SERIAL PRIMARY KEY,
    account_id VARCHAR(100) NOT NULL REFERENCES storage_accounts(account_id),
    event_type VARCHAR(50) NOT NULL, -- 'failure', 'success', 'open', 'closed'
    error_message TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Index for circuit breaker queries
CREATE INDEX idx_circuit_breaker_account ON circuit_breaker_events(account_id, created_at DESC);

-- Table for tracking orphaned blobs to cleanup
CREATE TABLE IF NOT EXISTS orphaned_blobs (
    id SERIAL PRIMARY KEY,
    storage_account_id VARCHAR(100) NOT NULL,
    physical_blob_name VARCHAR(1024) NOT NULL,
    discovered_at TIMESTAMP NOT NULL DEFAULT NOW(),
    cleaned_up_at TIMESTAMP,
    UNIQUE(storage_account_id, physical_blob_name)
);

-- Index for cleanup queries
CREATE INDEX idx_orphaned_cleanup ON orphaned_blobs(cleaned_up_at, discovered_at);

-- Function to update updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger to automatically update updated_at
CREATE TRIGGER update_blob_metadata_updated_at
    BEFORE UPDATE ON blob_metadata
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_storage_accounts_updated_at
    BEFORE UPDATE ON storage_accounts
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Grant permissions
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO postgres;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO postgres;
