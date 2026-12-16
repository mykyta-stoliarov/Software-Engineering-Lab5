-- Cost of INSERT: 200 000 new loans inside a transaction that is rolled back,
-- so the table stays the same. Run once without and once with the index.
\timing on
BEGIN;
INSERT INTO loans (reader_email, book_id, status, created_at)
SELECT 'reader' || (random() * 300000)::int || '@library.test',
       (random() * 50000)::int + 1,
       (ARRAY['issued', 'returned', 'overdue', 'lost'])[floor(random() * 4 + 1)],
       now()
FROM generate_series(1, 200000);
ROLLBACK;
