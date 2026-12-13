CREATE TABLE IF NOT EXISTS issues (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS patch_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    issue_id UUID NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    thread_id VARCHAR(255) NOT NULL,
    target_file VARCHAR(500) NOT NULL,
    target_function VARCHAR(255) NOT NULL,
    root_cause TEXT NOT NULL,
    proposed_code TEXT NOT NULL,
    regression_test TEXT NOT NULL,
    approval_decision VARCHAR(50) NOT NULL,
    pytest_passed BOOLEAN DEFAULT FALSE,
    pytest_output TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_patch_audit_issue ON patch_audit_logs(issue_id);
CREATE INDEX IF NOT EXISTS idx_patch_audit_thread ON patch_audit_logs(thread_id);
ALTER TABLE issues ADD COLUMN IF NOT EXISTS pr_url TEXT;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS repo TEXT;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS repo_id TEXT NOT NULL DEFAULT '';
