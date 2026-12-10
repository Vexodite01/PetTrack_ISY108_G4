-- =====================================================================
-- PetTrack V5.1 | Migration 0002 - username sign-in
--
-- Adds users.username (unique, lowercase) and fills it in for every
-- existing account. NON-DESTRUCTIVE: user ids, emails, password hashes,
-- roles, statuses and all history are left exactly as they are.
--
-- Backfill rules (in this order):
--   1. "Samantha Reyes" (Owner) -> sam and "Miguel Dela Cruz" (Staff) -> miguel,
--      only when exactly one account matches.
--   2. Everyone else: first name ("paolo"), then first.last ("paolo.villanueva"),
--      then first name + user id ("paolo7") if the earlier choices are taken.
--   Accents are removed and only a-z / 0-9 are kept; very short names get the
--   user id appended so every username has at least 3 characters.
--
-- Applied once by scripts/init_db.py inside a transaction: if anything fails,
-- the whole file is rolled back and the database is unchanged.
-- =====================================================================

ALTER TABLE users ADD COLUMN username VARCHAR(30);

DO $$
DECLARE
    u            RECORD;
    first_part   TEXT;
    last_part    TEXT;
    candidate    TEXT;
    accented     CONSTANT TEXT := 'ÁÀÂÄÃÉÈÊËÍÌÎÏÓÒÔÖÕÚÙÛÜÑÇáàâäãéèêëíìîïóòôöõúùûüñç';
    plain        CONSTANT TEXT := 'AAAAAEEEEIIIIOOOOOUUUUNCaaaaaeeeeiiiiooooouuuunc';
BEGIN
    -- 1. Usernames requested for the existing demonstration accounts.
    IF (SELECT COUNT(*) FROM users WHERE lower(btrim(full_name)) = 'samantha reyes' AND role = 'Owner') = 1 THEN
        UPDATE users SET username = 'sam'
        WHERE lower(btrim(full_name)) = 'samantha reyes' AND role = 'Owner';
    END IF;
    IF (SELECT COUNT(*) FROM users WHERE lower(btrim(full_name)) = 'miguel dela cruz' AND role = 'Staff') = 1 THEN
        UPDATE users SET username = 'miguel'
        WHERE lower(btrim(full_name)) = 'miguel dela cruz' AND role = 'Staff';
    END IF;

    -- 2. Everyone else, oldest account first.
    FOR u IN SELECT user_id, full_name, email FROM users WHERE username IS NULL ORDER BY user_id LOOP
        first_part := regexp_replace(lower(translate(split_part(btrim(u.full_name), ' ', 1), accented, plain)),
                                     '[^a-z0-9]+', '', 'g');
        last_part  := regexp_replace(lower(translate(regexp_replace(btrim(u.full_name), '^.*\s', ''), accented, plain)),
                                     '[^a-z0-9]+', '', 'g');
        IF first_part = '' THEN
            first_part := regexp_replace(lower(split_part(u.email, '@', 1)), '[^a-z0-9]+', '', 'g');
        END IF;
        IF length(first_part) < 3 THEN
            first_part := first_part || u.user_id::text;
        END IF;
        IF length(first_part) < 3 THEN
            first_part := 'user' || u.user_id::text;
        END IF;
        first_part := left(first_part, 24);

        candidate := first_part;
        IF EXISTS (SELECT 1 FROM users WHERE username = candidate) AND last_part <> ''
           AND last_part <> first_part THEN
            candidate := left(first_part || '.' || last_part, 30);
        END IF;
        IF EXISTS (SELECT 1 FROM users WHERE username = candidate) THEN
            candidate := left(first_part, 30 - length(u.user_id::text)) || u.user_id::text;
        END IF;
        IF EXISTS (SELECT 1 FROM users WHERE username = candidate) THEN
            candidate := 'user' || u.user_id::text;
        END IF;

        UPDATE users SET username = candidate WHERE user_id = u.user_id;
    END LOOP;
END
$$;

ALTER TABLE users ALTER COLUMN username SET NOT NULL;
ALTER TABLE users ADD CONSTRAINT uq_users_username UNIQUE (username);
-- Lowercase letters, digits, dot, dash and underscore; 3-30 characters; starts with a letter or digit.
ALTER TABLE users ADD CONSTRAINT chk_users_username CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,29}$');

COMMENT ON COLUMN users.username IS
    'Sign-in name (V5.1). Lowercase, unique. Email is kept for account administration and recovery.';
COMMENT ON COLUMN login_attempts.email IS
    'Throttling key: the matched account''s email address (whether the person typed the username or the email), '
    'otherwise the name that was typed. One key per account, so switching between username and email '
    'cannot reset the failure count.';
