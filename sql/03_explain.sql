EXPLAIN (ANALYZE, BUFFERS)
SELECT reader_email, COUNT(*) AS returned_loans
FROM loans
WHERE status = 'returned' AND created_at >= '2026-01-01'
GROUP BY reader_email
ORDER BY returned_loans DESC
LIMIT 20;
