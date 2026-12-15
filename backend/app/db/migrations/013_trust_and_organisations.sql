-- Migration 013: trust and organisations (milestone 2.2)
-- Rules for migrations: README.md in this folder.

-- 1. VOCHE Team roles ---------------------------------------------------------
-- What someone may do on the platform, separate from who they are (user_type).
-- Security reviews verifications and Requests; admin can do everything Security can.
ALTER TABLE users ADD COLUMN IF NOT EXISTS platform_role VARCHAR(20) NOT NULL DEFAULT 'user';
ALTER TABLE users DROP CONSTRAINT IF EXISTS check_platform_role;
ALTER TABLE users ADD CONSTRAINT check_platform_role CHECK (platform_role IN ('user', 'security', 'admin'));
UPDATE users SET platform_role = 'admin' WHERE user_type = 'admin';

-- 2. Nine user types ----------------------------------------------------------
-- Old types: hcp is now healthcare_professional; org_member and admin are now other.
-- Former organisation members choose their type again at their next login.
ALTER TABLE users ADD COLUMN IF NOT EXISTS user_type_needs_review BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE users SET user_type_needs_review = TRUE WHERE user_type = 'org_member';

ALTER TABLE users DROP CONSTRAINT IF EXISTS check_user_type;
UPDATE users SET user_type = CASE user_type
        WHEN 'hcp' THEN 'healthcare_professional'
        ELSE 'other'
    END
WHERE user_type IN ('hcp', 'org_member', 'admin');
ALTER TABLE users ADD CONSTRAINT check_user_type CHECK (user_type IN (
    'patient', 'caregiver', 'healthcare_professional', 'researcher', 'student',
    'civil_society', 'policymaker', 'industry', 'other'
));

-- 3. Audience: worked out from the user type, so it can never disagree with it ----
ALTER TABLE users ADD COLUMN IF NOT EXISTS audience VARCHAR(20) GENERATED ALWAYS AS (
    CASE user_type
        WHEN 'patient' THEN 'patient'
        WHEN 'caregiver' THEN 'patient'
        WHEN 'healthcare_professional' THEN 'health_worker'
        WHEN 'researcher' THEN 'researcher'
        WHEN 'student' THEN 'researcher'
        WHEN 'industry' THEN 'corporate'
        WHEN 'civil_society' THEN 'everyone'
        WHEN 'policymaker' THEN 'everyone'
        WHEN 'other' THEN 'everyone'
    END
) STORED;

CREATE INDEX IF NOT EXISTS idx_users_audience ON users(audience);
CREATE INDEX IF NOT EXISTS idx_users_platform_role ON users(platform_role) WHERE platform_role <> 'user';

-- 4. Surveys aimed at the old types ---------------------------------------------
UPDATE surveys SET target_audience = (
    SELECT jsonb_agg(DISTINCT CASE value
        WHEN 'hcp' THEN 'healthcare_professional'
        WHEN 'org_member' THEN 'other'
        ELSE value
    END)
    FROM jsonb_array_elements_text(target_audience) AS value
)
WHERE target_audience ?| ARRAY['hcp', 'org_member'];
