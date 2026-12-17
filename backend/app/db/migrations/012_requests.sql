-- Migration 012: the Request marketplace (milestone 2.1)
-- Rules for migrations: README.md in this folder.
-- Databases that already have 013 apply this one after it, so it uses nothing 013 adds.

-- requests: what people ask for or offer (the 8 types are seeking or offering)
-- Lifecycle: draft -> pending_security_check (when needed) -> open -> responses_received
--            -> matched -> closed -> feedback_completed. Security can send it back
--            (changes_requested) or refuse it (rejected); the author can cancel it at any stage.
CREATE TABLE IF NOT EXISTS requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_type VARCHAR(30) NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    target_audience VARCHAR(20) NOT NULL,
    offer_summary TEXT,                               -- what responders get: a certificate, travel costs, a course...
    compensation_amount NUMERIC(12, 2),               -- recorded only: VOCHE never processes payments
    compensation_currency CHAR(3),
    compensation_details TEXT,
    participants_needed INTEGER NOT NULL DEFAULT 1,   -- it closes once this many people are matched
    is_sponsored BOOLEAN NOT NULL DEFAULT FALSE,      -- posted by industry or for a corporate organisation
    trust_label VARCHAR(40),                          -- set by the platform when it is submitted
    status VARCHAR(30) NOT NULL DEFAULT 'draft',
    posted_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    organisation_id UUID REFERENCES organizations(org_id) ON DELETE SET NULL,
    security_reviewed_by UUID REFERENCES users(id) ON DELETE SET NULL,
    security_reviewed_at TIMESTAMPTZ,
    security_note TEXT,                               -- Security's written reason, fair pay included
    deadline_at TIMESTAMPTZ,                          -- closed automatically once it has passed
    language VARCHAR(10) NOT NULL DEFAULT 'en',
    place_codes TEXT[] NOT NULL DEFAULT '{}',         -- ISO 3166 country or region codes: KE, EAST_AFRICA
    topic_ids UUID[] NOT NULL DEFAULT '{}',           -- topics(id) once the topics table exists
    submitted_at TIMESTAMPTZ,
    opened_at TIMESTAMPTZ,
    closed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT check_request_type CHECK (request_type IN (
        'participants', 'patient_input', 'partner', 'speaker', 'translator',
        'course', 'mentoring', 'funding'
    )),
    CONSTRAINT check_request_status CHECK (status IN (
        'draft', 'pending_security_check', 'changes_requested', 'rejected', 'open',
        'responses_received', 'matched', 'closed', 'feedback_completed', 'cancelled'
    )),
    CONSTRAINT check_request_audience CHECK (target_audience IN (
        'patient', 'health_worker', 'researcher', 'corporate', 'everyone'
    )),
    CONSTRAINT check_request_trust_label CHECK (trust_label IS NULL OR trust_label IN (
        'verified_health_worker', 'verified_organisation', 'lived_experience',
        'expert_reviewed', 'sponsored', 'automated_feed'
    )),
    CONSTRAINT check_request_language CHECK (language IN ('en', 'fr', 'es', 'ar')),
    CONSTRAINT check_request_participants CHECK (participants_needed BETWEEN 1 AND 10000),
    CONSTRAINT check_request_compensation CHECK (compensation_amount IS NULL OR compensation_amount >= 0),
    CONSTRAINT check_request_currency CHECK (compensation_currency IS NULL OR compensation_currency ~ '^[A-Z]{3}$')
);

COMMENT ON TABLE requests IS 'Request marketplace: what members and organisations ask for or offer';

-- request_responses: answers to a Request. Enablers (VOCHE Team staff) can point the author to one.
CREATE TABLE IF NOT EXISTS request_responses (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_id UUID NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    responder_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    suggested_by_enabler_id UUID REFERENCES users(id) ON DELETE SET NULL,
    pitch_text TEXT NOT NULL,
    availability TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'submitted',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT check_request_response_status CHECK (status IN (
        'submitted', 'shortlisted', 'matched', 'declined', 'withdrawn'
    )),
    CONSTRAINT unique_request_response UNIQUE (request_id, responder_user_id)
);

-- request_response_files: attachments to a response, kept in private storage
CREATE TABLE IF NOT EXISTS request_response_files (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    response_id UUID NOT NULL REFERENCES request_responses(id) ON DELETE CASCADE,
    file_key VARCHAR(500) NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    content_type VARCHAR(100) NOT NULL,
    file_size INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- request_feedback: once a Request is closed, each side of a match rates the other (1 to 5).
-- Only the two sides and the VOCHE Team can see it.
CREATE TABLE IF NOT EXISTS request_feedback (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_id UUID NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    from_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    to_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    rating SMALLINT NOT NULL,
    comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT check_request_feedback_rating CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT unique_request_feedback UNIQUE (request_id, from_user_id, to_user_id)
);

-- marketplace_demand_logs: one row per change in a Request's life, with no personal data,
-- so VOCHE can measure demand (per type and tag, time in each stage, match rate).
CREATE TABLE IF NOT EXISTS marketplace_demand_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    request_id UUID REFERENCES requests(id) ON DELETE SET NULL,
    event_type VARCHAR(40) NOT NULL,
    from_status VARCHAR(30),
    to_status VARCHAR(30),
    request_type VARCHAR(30) NOT NULL,
    audience VARCHAR(20) NOT NULL,
    language VARCHAR(10),
    topic_ids UUID[] NOT NULL DEFAULT '{}',
    place_codes TEXT[] NOT NULL DEFAULT '{}',
    has_compensation BOOLEAN NOT NULL DEFAULT FALSE,
    is_sponsored BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_requests_status_audience ON requests(status, target_audience);
CREATE INDEX IF NOT EXISTS idx_requests_posted_by ON requests(posted_by_user_id);
CREATE INDEX IF NOT EXISTS idx_requests_organisation ON requests(organisation_id);
CREATE INDEX IF NOT EXISTS idx_requests_deadline ON requests(deadline_at)
    WHERE status IN ('open', 'responses_received', 'matched');
CREATE INDEX IF NOT EXISTS idx_requests_place_codes ON requests USING GIN (place_codes);
CREATE INDEX IF NOT EXISTS idx_requests_topic_ids ON requests USING GIN (topic_ids);
CREATE INDEX IF NOT EXISTS idx_request_responses_request ON request_responses(request_id, status);
CREATE INDEX IF NOT EXISTS idx_request_responses_responder ON request_responses(responder_user_id);
CREATE INDEX IF NOT EXISTS idx_request_response_files_response ON request_response_files(response_id);
CREATE INDEX IF NOT EXISTS idx_request_feedback_request ON request_feedback(request_id);
CREATE INDEX IF NOT EXISTS idx_demand_logs_created ON marketplace_demand_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_demand_logs_request_type ON marketplace_demand_logs(request_type, event_type);

-- Notifications about Requests. Adds request_update to whatever types the database allows,
-- so types added by other migrations are kept.
DO $$
DECLARE
    definition TEXT;
BEGIN
    SELECT pg_get_constraintdef(oid) INTO definition
    FROM pg_constraint
    WHERE conname = 'check_notification_type' AND conrelid = 'notifications'::regclass;
    -- With its quotes: org_request_update must not count
    IF definition IS NOT NULL AND position('''request_update''' IN definition) = 0 THEN
        ALTER TABLE notifications DROP CONSTRAINT check_notification_type;
        EXECUTE 'ALTER TABLE notifications ADD CONSTRAINT check_notification_type '
            || replace(definition, 'ARRAY[', 'ARRAY[''request_update''::character varying, ');
    END IF;
END $$;
