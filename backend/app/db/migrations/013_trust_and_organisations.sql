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

-- 5. One verifications table for health workers, organisations and company reps -
-- doctor_verifications becomes verifications: every existing licence is kept as a health_worker row.
ALTER TABLE IF EXISTS doctor_verifications RENAME TO verifications;
DO $$
DECLARE c RECORD;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'verifications'::regclass AND conname LIKE 'doctor_verifications%' LOOP
        EXECUTE format('ALTER TABLE verifications RENAME CONSTRAINT %I TO %I',
                       c.conname, replace(c.conname, 'doctor_verifications', 'verifications'));
    END LOOP;
END $$;
ALTER INDEX IF EXISTS idx_doctor_verify_user_id RENAME TO idx_verifications_user_id;
ALTER INDEX IF EXISTS idx_doctor_verify_status RENAME TO idx_verifications_status;
ALTER INDEX IF EXISTS idx_doctor_verify_created_at RENAME TO idx_verifications_created_at;

ALTER TABLE verifications ADD COLUMN IF NOT EXISTS target_type VARCHAR(20) NOT NULL DEFAULT 'health_worker';
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS organisation_id UUID REFERENCES organizations(org_id) ON DELETE CASCADE;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS issuing_authority VARCHAR(255);
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS role_title VARCHAR(150);
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS conflicts_of_interest TEXT;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS review_notes TEXT;
-- Only health workers have these
ALTER TABLE verifications ALTER COLUMN institution DROP NOT NULL;
ALTER TABLE verifications ALTER COLUMN country DROP NOT NULL;
ALTER TABLE verifications ALTER COLUMN specialization DROP NOT NULL;

ALTER TABLE verifications DROP CONSTRAINT IF EXISTS check_verification_status;
ALTER TABLE verifications ADD CONSTRAINT check_verification_status
    CHECK (status IN ('pending', 'approved', 'rejected', 'revoked'));
ALTER TABLE verifications DROP CONSTRAINT IF EXISTS check_verification_target;
ALTER TABLE verifications ADD CONSTRAINT check_verification_target CHECK (
    target_type = 'health_worker'
    OR (target_type IN ('organisation', 'corporate_rep') AND organisation_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_verifications_status_target ON verifications(status, target_type);
CREATE INDEX IF NOT EXISTS idx_verifications_organisation ON verifications(organisation_id);

-- 6. Organisations: verification, conflicts of interest, IDA membership, types ----
ALTER TABLE organizations ADD COLUMN IF NOT EXISTS verification_status VARCHAR(20) NOT NULL DEFAULT 'unverified';
ALTER TABLE organizations DROP CONSTRAINT IF EXISTS check_org_verification_status;
ALTER TABLE organizations ADD CONSTRAINT check_org_verification_status
    CHECK (verification_status IN ('unverified', 'pending', 'verified', 'rejected'));
ALTER TABLE organizations ADD COLUMN IF NOT EXISTS conflicts_of_interest TEXT;
ALTER TABLE organizations ADD COLUMN IF NOT EXISTS is_ida_member BOOLEAN NOT NULL DEFAULT FALSE;
-- Organisations the team had already marked as verified
UPDATE organizations SET verification_status = 'verified'
WHERE membership_status = 'verified' AND verification_status = 'unverified';

-- New types from the database design. hospital and research_institution stay, so nothing is lost.
ALTER TABLE organizations DROP CONSTRAINT IF EXISTS check_org_type;
UPDATE organizations SET org_type = CASE org_type
        WHEN 'pharma' THEN 'corporate'
        WHEN 'advocacy_group' THEN 'patient_group'
        ELSE org_type
    END
WHERE org_type IN ('pharma', 'advocacy_group');
ALTER TABLE organizations ADD CONSTRAINT check_org_type CHECK (org_type IN (
    'hospital', 'research_institution', 'member_research', 'corporate', 'patient_group',
    'coalition', 'ngo', 'other'
));
CREATE INDEX IF NOT EXISTS idx_organizations_verification_status ON organizations(verification_status);
