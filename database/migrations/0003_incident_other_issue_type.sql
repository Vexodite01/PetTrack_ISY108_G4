-- =====================================================================
-- PetTrack V5.1 | Migration 0003 - "Other" issue type for inventory incidents
--
-- Adds the issue type 'Other' with a required short description
-- (defect_logs.issue_other). NON-DESTRUCTIVE: existing incidents keep their
-- issue types, quantities, stock effects and statuses. Choosing 'Other' does
-- not change how stock is deducted (existing-inventory incidents still deduct
-- exactly once when they are logged).
-- =====================================================================

ALTER TABLE defect_logs ADD COLUMN issue_other VARCHAR(120);

ALTER TABLE defect_logs DROP CONSTRAINT chk_defect_type;
ALTER TABLE defect_logs ADD CONSTRAINT chk_defect_type
    CHECK (issue_type IN ('Damaged in Delivery', 'Missing', 'Expired', 'Pest Damage', 'Broken', 'Other'));

-- 'Other' needs a non-empty description; the predefined types never carry one.
ALTER TABLE defect_logs ADD CONSTRAINT chk_defect_other CHECK (
    (issue_type = 'Other' AND issue_other IS NOT NULL AND btrim(issue_other) <> '')
    OR (issue_type <> 'Other' AND issue_other IS NULL)
);

COMMENT ON COLUMN defect_logs.issue_other IS
    'Description entered when issue_type = ''Other'' (V5.1). NULL for the predefined issue types.';
