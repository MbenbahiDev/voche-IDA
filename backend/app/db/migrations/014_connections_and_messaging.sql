-- Migration 014: connections and messaging (milestone 2.3)
-- Rules for migrations: README.md in this folder.
--
-- Who may contact whom is decided in services/messaging_rules.py: each person's message_permission,
-- blocks, and the firewall between companies and patients or caregivers, who can only be in touch
-- inside a Request the VOCHE Team approved. Messages are text only and are never edited.

-- 1. Who can start a chat with me ---------------------------------------------
-- everyone; same_community (people in the same organisation or working group, and connections);
-- connections; nobody. People who answered one of my Requests can always write about it.
ALTER TABLE users ADD COLUMN IF NOT EXISTS message_permission VARCHAR(20) NOT NULL DEFAULT 'same_community';
ALTER TABLE users DROP CONSTRAINT IF EXISTS check_message_permission;
ALTER TABLE users ADD CONSTRAINT check_message_permission
    CHECK (message_permission IN ('everyone', 'same_community', 'connections', 'nobody'));
-- When we last emailed someone about their unread messages (services/message_digest.py)
ALTER TABLE users ADD COLUMN IF NOT EXISTS message_digest_sent_at TIMESTAMPTZ;

-- 2. Connections --------------------------------------------------------------
-- One row per pair, whoever asked first. Declined requests stay, so the same person can't ask again
-- and again; the person who declined can still ask later.
CREATE TABLE IF NOT EXISTS user_connections (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    requester_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    addressee_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    responded_at TIMESTAMPTZ,
    CONSTRAINT check_connection_status CHECK (status IN ('pending', 'accepted', 'declined')),
    CONSTRAINT check_connection_not_self CHECK (requester_id <> addressee_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS unique_connection_pair
    ON user_connections (LEAST(requester_id, addressee_id), GREATEST(requester_id, addressee_id));
CREATE INDEX IF NOT EXISTS idx_user_connections_addressee ON user_connections(addressee_id, status);
CREATE INDEX IF NOT EXISTS idx_user_connections_requester ON user_connections(requester_id, status);

-- 3. Blocks: one way, and they say who blocked whom ---------------------------
-- Either side blocking stops connection requests and messages both ways.
CREATE TABLE IF NOT EXISTS user_blocks (
    blocker_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    blocked_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (blocker_id, blocked_id),
    CONSTRAINT check_block_not_self CHECK (blocker_id <> blocked_id)
);
CREATE INDEX IF NOT EXISTS idx_user_blocks_blocked ON user_blocks(blocked_id);

-- 4. Chats --------------------------------------------------------------------
-- direct: two people, one chat per pair, or one per pair and Request when it is about a Request.
-- group_chat: a Request's author and people who answered it (at most 50).
-- community_chat: kept for group chats once groups exist.
CREATE TABLE IF NOT EXISTS chat_channels (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    channel_type VARCHAR(20) NOT NULL,
    request_id UUID REFERENCES requests(id) ON DELETE SET NULL,
    direct_key VARCHAR(80),                 -- direct chats: the two people's ids, in order
    title VARCHAR(150),
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_message_at TIMESTAMPTZ,
    CONSTRAINT check_channel_type CHECK (channel_type IN ('direct', 'group_chat', 'community_chat')),
    CONSTRAINT check_direct_key CHECK ((channel_type = 'direct') = (direct_key IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS unique_direct_channel
    ON chat_channels (direct_key, COALESCE(request_id, '00000000-0000-0000-0000-000000000000'::uuid))
    WHERE channel_type = 'direct';
CREATE INDEX IF NOT EXISTS idx_chat_channels_request ON chat_channels(request_id);

CREATE TABLE IF NOT EXISTS chat_members (
    channel_id UUID NOT NULL REFERENCES chat_channels(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL DEFAULT 'member',  -- owner: runs a group chat
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_read_at TIMESTAMPTZ,
    PRIMARY KEY (channel_id, user_id),
    CONSTRAINT check_chat_member_role CHECK (role IN ('owner', 'member'))
);
CREATE INDEX IF NOT EXISTS idx_chat_members_user ON chat_members(user_id);

-- 5. Messages: text only; the sender can delete one, nobody can edit ---------
CREATE TABLE IF NOT EXISTS direct_messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    channel_id UUID NOT NULL REFERENCES chat_channels(id) ON DELETE CASCADE,
    sender_id UUID REFERENCES users(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at TIMESTAMPTZ,
    CONSTRAINT check_message_body CHECK (is_deleted OR char_length(body) BETWEEN 1 AND 4000)
);
CREATE INDEX IF NOT EXISTS idx_direct_messages_channel ON direct_messages(channel_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_direct_messages_sender ON direct_messages(sender_id, created_at DESC);

-- 6. Notifications about connections ------------------------------------------
-- Adds connection_update to whatever types the database allows, so types added by other
-- migrations are kept.
DO $$
DECLARE
    definition TEXT;
BEGIN
    SELECT pg_get_constraintdef(oid) INTO definition
    FROM pg_constraint
    WHERE conname = 'check_notification_type' AND conrelid = 'notifications'::regclass;
    IF definition IS NOT NULL AND position('''connection_update''' IN definition) = 0 THEN
        ALTER TABLE notifications DROP CONSTRAINT check_notification_type;
        EXECUTE 'ALTER TABLE notifications ADD CONSTRAINT check_notification_type '
            || replace(definition, 'ARRAY[', 'ARRAY[''connection_update''::character varying, ');
    END IF;
END $$;
