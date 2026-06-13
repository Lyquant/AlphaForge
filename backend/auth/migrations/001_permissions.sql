-- 001_permissions.sql: Role-based module permissions
-- Simplified: only can_access (menu visibility + full module access).
-- Run once after deploying new auth code.

-- Drop old table if exists (for re-migration)
DROP TABLE IF EXISTS role_permissions CASCADE;
DROP TABLE IF EXISTS user_permissions CASCADE;

-- Role-level permissions
CREATE TABLE role_permissions (
    role        VARCHAR(50)  NOT NULL,
    module      VARCHAR(50)  NOT NULL,  -- 'factor','data','ml','live','paper','system'
    can_access  BOOLEAN      NOT NULL DEFAULT true,  -- menu visibility + full access
    PRIMARY KEY (role, module)
);

-- Default: admin has all modules
INSERT INTO role_permissions (role, module, can_access) VALUES
    ('admin', 'factor', true),
    ('admin', 'data', true),
    ('admin', 'ml', true),
    ('admin', 'live', true),
    ('admin', 'paper', true),
    ('admin', 'system', true);

-- Default: viewer - limited module visibility, read-only where visible
INSERT INTO role_permissions (role, module, can_access) VALUES
    ('viewer', 'factor', true),
    ('viewer', 'data', true),
    ('viewer', 'ml', true),
    ('viewer', 'live', false),
    ('viewer', 'paper', true),
    ('viewer', 'system', false);
