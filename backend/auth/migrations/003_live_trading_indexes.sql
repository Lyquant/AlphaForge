-- Add unique constraint for order deduplication (upsert by order_id)
-- and index for faster queries.

-- Only add if constraint doesn't exist yet
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'live_orders_order_id_key'
    ) THEN
        ALTER TABLE live_orders ADD CONSTRAINT live_orders_order_id_key
            UNIQUE (order_id, account_type, account_id);
    END IF;
END $$;

-- Add indexes for common queries
CREATE INDEX IF NOT EXISTS idx_live_orders_account ON live_orders(account_type, account_id);
CREATE INDEX IF NOT EXISTS idx_live_pnl_account ON live_pnl(account_type, account_id, created_at);
CREATE INDEX IF NOT EXISTS idx_live_positions_account ON live_positions(account_type, account_id);
