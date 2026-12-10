-- Existing accounts retain their credentials, roles and history.
ALTER TABLE users ADD COLUMN profile_photo BYTEA
    CHECK (profile_photo IS NULL OR octet_length(profile_photo) BETWEEN 1 AND 524288);
