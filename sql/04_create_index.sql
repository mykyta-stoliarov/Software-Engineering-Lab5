-- Final index (see README for the comparison of four candidates).
-- B-Tree: equality on status, ordered reader_email for GROUP BY, created_at last
-- so the range condition is checked inside the index (Index Only Scan).
CREATE INDEX idx_loans_status_reader_created
    ON loans (status, reader_email, created_at);

-- Index Only Scan needs an up-to-date visibility map
VACUUM ANALYZE loans;
