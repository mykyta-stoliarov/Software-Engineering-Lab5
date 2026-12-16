-- Weekly report: top-20 readers by the number of successfully returned
-- loans in the current year (2026). Business logic must not change.
SELECT reader_email, COUNT(*) AS returned_loans
FROM loans
WHERE status = 'returned' AND created_at >= '2026-01-01'
GROUP BY reader_email
ORDER BY returned_loans DESC
LIMIT 20;
