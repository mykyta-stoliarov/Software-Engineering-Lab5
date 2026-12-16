-- Task 4 by hand: run the statements in two psql windows in this order.
-- (isolation_demo.py does exactly the same automatically.)

-- ===== Window 1: librarian =====
BEGIN ISOLATION LEVEL REPEATABLE READ;      -- or READ COMMITTED / SERIALIZABLE
SELECT book_id, status FROM loans WHERE id = 4;          -- #1: issued

-- ===== Window 2: self-service kiosk (autocommit) =====
UPDATE loans SET status = 'returned' WHERE id = 4;       -- commits immediately

-- ===== Window 1: librarian =====
SELECT book_id, status FROM loans WHERE id = 4;          -- #2: READ COMMITTED -> returned,
                                                         --     REPEATABLE READ -> issued
UPDATE loans SET status = 'overdue' WHERE id = 4;        -- REPEATABLE READ / SERIALIZABLE:
                                                         -- ERROR 40001 could not serialize access
ROLLBACK;

-- restore the row
UPDATE loans SET status = 'issued' WHERE id = 4;
