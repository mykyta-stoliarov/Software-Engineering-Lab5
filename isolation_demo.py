"""Task 4: librarian vs automatic status update, on a real PostgreSQL.

Librarian (T1) reads a loan, waits, reads it again and then updates it.
Between the two reads a self-service kiosk process (T2) runs
UPDATE loans SET status = 'returned' WHERE id = $1; COMMIT.

Run:  LIBRARY_DSN=postgresql://user:pass@localhost:5432/library python isolation_demo.py
"""
import os

import psycopg2
from psycopg2 import errors
from psycopg2.extensions import (ISOLATION_LEVEL_READ_COMMITTED,
                                 ISOLATION_LEVEL_REPEATABLE_READ,
                                 ISOLATION_LEVEL_SERIALIZABLE)

DSN = os.environ.get("LIBRARY_DSN", "postgresql://flights:flights@localhost:5432/library")

LEVELS = [("READ COMMITTED", ISOLATION_LEVEL_READ_COMMITTED),
          ("REPEATABLE READ", ISOLATION_LEVEL_REPEATABLE_READ),
          ("SERIALIZABLE", ISOLATION_LEVEL_SERIALIZABLE)]


def pick_loan(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM loans WHERE status = 'issued' ORDER BY id LIMIT 1")
        return cur.fetchone()[0]


def reset(conn, loan_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE loans SET status = 'issued' WHERE id = %s", (loan_id,))
    conn.commit()


def read(cur, loan_id):
    cur.execute("SELECT book_id, status FROM loans WHERE id = %s", (loan_id,))
    return cur.fetchone()


def scenario(name, level, loan_id):
    librarian = psycopg2.connect(DSN)
    kiosk = psycopg2.connect(DSN)
    reset(kiosk, loan_id)
    librarian.set_isolation_level(level)
    print(f"=== Librarian transaction: {name} ===")
    with librarian.cursor() as t1, kiosk.cursor() as t2:
        first = read(t1, loan_id)
        print(f"T1 librarian  SELECT #1 -> status = {first[1]}")

        t2.execute("UPDATE loans SET status = 'returned' WHERE id = %s", (loan_id,))
        kiosk.commit()
        print("T2 kiosk      UPDATE status = 'returned'; COMMIT")

        second = read(t1, loan_id)
        changed = "DIFFERENT -> non-repeatable read" if second != first else "same value"
        print(f"T1 librarian  SELECT #2 -> status = {second[1]}  ({changed})")
        try:
            t1.execute("UPDATE loans SET status = 'overdue' WHERE id = %s", (loan_id,))
            librarian.commit()
            print("T1 librarian  UPDATE status = 'overdue'; COMMIT -> OK "
                  "(kiosk's 'returned' is silently overwritten)")
        except errors.SerializationFailure as error:
            librarian.rollback()
            print(f"T1 librarian  UPDATE -> ERROR {error.pgcode}: {error.pgerror.splitlines()[0]}")
            print("              -> the application must ROLLBACK and RETRY the transaction")
    reset(kiosk, loan_id)
    librarian.close()
    kiosk.close()
    print()


def write_skew(name, level):
    """Side effect of SERIALIZABLE: an error even WITHOUT touching the same row.

    Library rule: a reader may have at most 1 issued book of the reading room.
    Two librarians check the rule for the same reader at the same time and
    each issues a DIFFERENT book (two INSERTs, no common row).
    """
    reader = "demo-reader@library.test"
    setup = psycopg2.connect(DSN)
    with setup.cursor() as cur:
        cur.execute("DELETE FROM loans WHERE reader_email = %s", (reader,))
    setup.commit()
    a, b = psycopg2.connect(DSN), psycopg2.connect(DSN)
    a.set_isolation_level(level)
    b.set_isolation_level(level)
    print(f"=== Write skew, both librarians in {name} ===")
    count_sql = "SELECT count(*) FROM loans WHERE reader_email = %s AND status = 'issued'"
    insert_sql = ("INSERT INTO loans (reader_email, book_id, status) "
                  "VALUES (%s, %s, 'issued')")
    with a.cursor() as ta, b.cursor() as tb:
        ta.execute(count_sql, (reader,))
        tb.execute(count_sql, (reader,))
        print(f"A and B: issued books of the reader = {ta.fetchone()[0]}, {tb.fetchone()[0]} "
              "-> both decide the rule allows one more")
        ta.execute(insert_sql, (reader, 101))
        tb.execute(insert_sql, (reader, 202))
        a.commit()
        print("A: INSERT book 101; COMMIT -> OK")
        try:
            b.commit()
            print("B: INSERT book 202; COMMIT -> OK  (rule broken: the reader now has 2 books)")
        except errors.SerializationFailure as error:
            b.rollback()
            print(f"B: COMMIT -> ERROR {error.pgcode}: {error.pgerror.splitlines()[0]}")
            print("   -> no row was shared, yet the application must still RETRY")
    with setup.cursor() as cur:
        cur.execute("DELETE FROM loans WHERE reader_email = %s", (reader,))
    setup.commit()
    for conn in (a, b, setup):
        conn.close()
    print()


def main():
    with psycopg2.connect(DSN) as conn:
        loan_id = pick_loan(conn)
    print(f"Loan id = {loan_id}\n")
    for name, level in LEVELS:
        scenario(name, level, loan_id)
    write_skew(*LEVELS[1])
    write_skew(*LEVELS[2])


if __name__ == "__main__":
    main()
