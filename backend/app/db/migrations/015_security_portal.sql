-- Migration 015: Security portal, flagging and the audit trail (milestone 2.4)
-- Rules for migrations: README.md in this folder.
--
-- Possible medical advice and side effects are only ever flagged, never hidden or deleted:
-- they reach the VOCHE Team's queue with an escalation tag, and the team records when they
-- passed them on. The audit log can only grow: entries can't be changed or deleted by the app.

-- 1. Escalation tags on reports -----------------------------------------------
-- pharmacovigilance: a possible side effect or adverse event of a medicine or product.
-- legal: possible medical advice given to other members.
ALTER TABLE content_reports ADD COLUMN IF NOT EXISTS escalation VARCHAR(20);
ALTER TABLE content_reports DROP CONSTRAINT IF EXISTS check_report_escalation;
ALTER TABLE content_reports ADD CONSTRAINT check_report_escalation
    CHECK (escalation IS NULL OR escalation IN ('pharmacovigilance', 'legal'));

-- When the team passed it on, who did, and to whom (a name, team or reference number)
ALTER TABLE content_reports ADD COLUMN IF NOT EXISTS escalation_sent_at TIMESTAMPTZ;
ALTER TABLE content_reports ADD COLUMN IF NOT EXISTS escalation_sent_by UUID REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE content_reports ADD COLUMN IF NOT EXISTS escalation_note TEXT;

CREATE INDEX IF NOT EXISTS idx_content_reports_escalation
    ON content_reports(escalation, created_at DESC) WHERE escalation IS NOT NULL;

-- Reports sent before this migration with these reasons get their tag
UPDATE content_reports SET escalation = 'pharmacovigilance'
    WHERE escalation IS NULL AND reason = 'side_effect';
UPDATE content_reports SET escalation = 'legal'
    WHERE escalation IS NULL AND reason = 'medical_advice';

-- 2. The audit log can only grow ----------------------------------------------
-- Deleting an entry or changing it is refused. The one change allowed is the one the database
-- makes itself when an account is deleted: the entry stays, and its user_id becomes NULL.
CREATE OR REPLACE FUNCTION protect_audit_logs() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE'
       AND OLD.user_id IS NOT NULL AND NEW.user_id IS NULL
       AND (NEW.log_id, NEW.action, NEW.target_type, NEW.target_id, NEW.metadata, NEW.ip_address, NEW.created_at)
           IS NOT DISTINCT FROM
           (OLD.log_id, OLD.action, OLD.target_type, OLD.target_id, OLD.metadata, OLD.ip_address, OLD.created_at)
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Audit log entries can''t be changed or deleted'
        USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
CREATE TRIGGER audit_logs_append_only
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION protect_audit_logs();

-- Filters in the portal: by person, by kind of action and by date
CREATE INDEX IF NOT EXISTS idx_audit_logs_user_created ON audit_logs(user_id, created_at DESC);
