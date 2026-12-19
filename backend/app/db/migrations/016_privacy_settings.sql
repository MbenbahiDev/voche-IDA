-- Migration 016: Privacy settings
-- Rules for migrations: README.md in this folder.
--
-- An organisation's details, and a working group's, list their approved members to anyone.
-- Members can choose not to be on those lists. Everyone stays listed until they say otherwise.
-- Organisation admins still see all their members.
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS show_organization BOOLEAN NOT NULL DEFAULT TRUE;
