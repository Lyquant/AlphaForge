-- Factor workflow: track factor progression from discovery to production

CREATE TABLE IF NOT EXISTS factor_workflow_history (
    id          SERIAL PRIMARY KEY,
    factor_name TEXT NOT NULL,
    from_stage  TEXT NOT NULL,
    to_stage    TEXT NOT NULL,
    reason      TEXT DEFAULT '',
    created_by  TEXT DEFAULT 'system',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Add workflow_stage column if not exists
ALTER TABLE factor_library ADD COLUMN IF NOT EXISTS workflow_stage TEXT DEFAULT 'discovery';
ALTER TABLE factor_library ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;

-- Create index for workflow queries
CREATE INDEX IF NOT EXISTS idx_factor_workflow_factor ON factor_workflow_history(factor_name);
CREATE INDEX IF NOT EXISTS idx_factor_library_stage ON factor_library(workflow_stage);

-- Valid stages: discovery → evaluation → backtest → approved → production
