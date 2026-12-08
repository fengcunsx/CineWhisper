-- Apply to the movies database after restoring imported data.
BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Advance the sequence without moving it backwards or changing existing users.
LOCK TABLE public.users IN SHARE ROW EXCLUSIVE MODE;
SELECT setval(
    'public.users_id_seq',
    GREATEST(
        (SELECT COALESCE(MAX(id), 1) FROM public.users),
        (SELECT last_value FROM public.users_id_seq)
    ),
    true
);
COMMIT;
