-- Migration: Add profile_tags to UserProfile
-- Date: 2026-04-03

-- Run this migration against the movies database, which owns profile data.
-- 1. Add profile_tags column to the existing SQLModel userprofile table
ALTER TABLE public.userprofile
ADD COLUMN IF NOT EXISTS profile_tags JSONB DEFAULT '{}'::jsonb;

COMMENT ON COLUMN public.userprofile.profile_tags IS '结构化标签数组，包含 tag, tag_hash, source, confidence, merge_count, merged_at, last_session_id';

-- 2. Create session_profile table
CREATE TABLE IF NOT EXISTS public.session_profile (
    id SERIAL PRIMARY KEY,
    session_id INTEGER NOT NULL,
    user_id VARCHAR NOT NULL,
    profile_tags JSONB DEFAULT '{}'::jsonb,
    profile_text TEXT DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Create indexes
CREATE INDEX IF NOT EXISTS idx_session_profile_session_id ON public.session_profile(session_id);
CREATE INDEX IF NOT EXISTS idx_session_profile_user_id ON public.session_profile(user_id);
CREATE INDEX IF NOT EXISTS idx_session_profile_updated_at ON public.session_profile(updated_at);

COMMENT ON TABLE public.session_profile IS '会话画像表 - 存储每个会话的用户画像';
COMMENT ON COLUMN public.session_profile.profile_tags IS '结构化标签数组';
COMMENT ON COLUMN public.session_profile.profile_text IS '会话画像的纯文本描述';

-- 3. Create trigger to auto-update updated_at
CREATE OR REPLACE FUNCTION public.update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

DROP TRIGGER IF EXISTS update_session_profile_updated_at ON public.session_profile;
CREATE TRIGGER update_session_profile_updated_at
    BEFORE UPDATE ON public.session_profile
    FOR EACH ROW
    EXECUTE FUNCTION public.update_updated_at_column();
