-- Lab 5, variant 4: library system, table "loans" (5 000 000 rows).
-- Deterministic: setseed() fixes the random() sequence and the time
-- anchor is a constant instead of now(), so every run gives the same data.
DROP TABLE IF EXISTS loans;

CREATE TABLE loans (
    id           BIGSERIAL PRIMARY KEY,
    reader_email TEXT        NOT NULL,
    book_id      INT         NOT NULL,
    status       TEXT        NOT NULL DEFAULT 'issued',   -- issued | returned | overdue | lost
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()       -- when the book was issued
);

SELECT setseed(0.42);

INSERT INTO loans (reader_email, book_id, status, created_at)
SELECT
    'reader' || (random() * 300000)::int || '@library.test',
    (random() * 50000)::int + 1,
    (ARRAY['issued', 'returned', 'overdue', 'lost'])[floor(random() * 4 + 1)],
    TIMESTAMPTZ '2026-12-16 00:00:00+02' - (random() * INTERVAL '730 days')
FROM generate_series(1, 5000000);

ANALYZE loans;
