# Лабораторна робота №5: Продуктивність запитів у PostgreSQL — індекси, EXPLAIN ANALYZE, рівні ізоляції

**Дисципліна:** Програмна інженерія (Software Engineering)
**Варіант 4:** бібліотечна система, таблиця `loans` (5 млн рядків). Звіт: топ-20 читачів за кількістю успішно повернутих видач за поточний рік.
**Виконав:** Столяров Микита Андрійович, група МФ-51
**СУБД:** PostgreSQL 16.15, налаштування за замовчуванням (`shared_buffers = 128MB`, `work_mem = 4MB`)

## Запуск

```bash
docker compose up -d                                   # PostgreSQL 16, користувач/пароль/база = library
psql -h localhost -U library -d library -f sql/01_seed_loans.sql
pip install -r requirements.txt && python isolation_demo.py
```

## Файли

| Файл | Що містить |
|---|---|
| `sql/01_seed_loans.sql` | схема і детерміноване наповнення: `setseed(0.42)`, фіксована точка відліку часу |
| `sql/02_report_query.sql` | запит звіту (бізнес-логіку не змінено) |
| `sql/03_explain.sql` | `EXPLAIN (ANALYZE, BUFFERS)` запиту |
| `sql/04_create_index.sql` | `CREATE INDEX` + `VACUUM ANALYZE` |
| `sql/05_insert_cost.sql` | вимір вартості INSERT без індексу і з ним |
| `sql/06_isolation_two_sessions.sql`, `isolation_demo.py` | завдання 4 у двох сесіях |
| `results/explain_before.txt`, `results/explain_after.txt` | **повні, не скорочені** плани до і після |
| `results/candidate_*.txt` | плани для чотирьох варіантів індексу |
| `results/insert_cost.txt`, `results/isolation_demo_output.txt`, `results/environment.txt` | інші виміри |

Запит звіту:

```sql
SELECT reader_email, COUNT(*) AS returned_loans
FROM loans
WHERE status = 'returned' AND created_at >= '2026-01-01'
GROUP BY reader_email
ORDER BY returned_loans DESC
LIMIT 20;
```

Розподіл даних: 4 статуси по 25 %. Умові WHERE відповідає **597 003 рядки (11,9 %)**, після групування лишається 259 025 читачів.
Кожен час нижче — медіана 5 запусків поспіль.

> Одиниці: `cost=...` у плані — це умовні одиниці вартості планувальника (відносна оцінка, де 1,0 ≈ послідовне читання
> однієї сторінки), **а не мілісекунди**. `rows=` — оцінка кількості рядків. Фактичний час — лише `actual time=` і `Execution Time` у мс.

---

## Завдання 1. Діагностика до змін схеми

Повний план: `results/explain_before.txt`. Ключовий вузол:

```
->  Parallel Seq Scan on loans  (cost=0.00..84123.81 rows=247863 width=25) (actual time=4.253..156.861 rows=199001 loops=3)
      Filter: ((created_at >= '2026-01-01 00:00:00+02'::timestamp with time zone) AND (status = 'returned'::text))
      Rows Removed by Filter: 1467666
      Buffers: shared hit=13486 read=39388
...
Execution Time: 611.542 ms
```

* **Seq Scan один:** `Parallel Seq Scan on loans`, його виконують 3 процеси (лідер і 2 воркери, `loops=3`).
* **Планова кількість рядків** `rows=247863` на один процес, тобто близько 743,6 тис. загалом. **Фактична** `actual rows=199001`
  на процес, тобто 597 003 загалом. Кожен процес відкинув фільтром `1 467 666` рядків, разом близько 4,4 млн з 5 млн.
* **Час вузла:** `actual time=4.253..156.861` мс на процес: перший рядок через 4,3 мс, останній через 156,9 мс.
  **Execution Time всього запиту — 611,5 мс** (медіана; запуски 581,8–656,5 мс).
* Решту часу займають сортування за `reader_email`, яке не вмістилося у `work_mem` (`Sort Method: external merge Disk: 6912kB`
  на кожен процес), часткова і фінальна агрегація 259 тис. груп та top-N сортування.

**Чому повний скан такий дорогий.** Таблиця займає **52 874 сторінки по 8 КБ = 413 МБ**. Seq Scan не може пропустити
жодної з них: щоб знайти 12 % потрібних рядків, він читає й фільтрує **всі** 5 млн рядків на всіх сторінках
(`Buffers: shared hit=13486 read=39388` — це всі 52 874 сторінки). `shared_buffers = 128MB` вміщує лише 16 384 сторінки,
тому 39 388 сторінок щоразу читаються повз кеш PostgreSQL. Час скану пропорційний кількості сторінок, поділеній на
пропускну здатність диска. У нашому середовищі таблиця лежить у кеші ОС, тому скан триває 157 мс. На «холодному»
диску чи в Docker на ноутбуці з пропускною здатністю близько 20 МБ/с ті самі 413 МБ читаються близько 20 с, що й дає
20–25 с з умови завдання.

## Завдання 2. Індекс

```sql
CREATE INDEX idx_loans_status_reader_created
    ON loans (status, reader_email, created_at);
VACUUM ANALYZE loans;   -- карта видимості для Index Only Scan
```

Перед вибором порівняно чотири варіанти. Кожен створювався окремо на тій самій таблиці, час — медіана 5 запусків:

| Індекс | Розмір | Вузол плану | Execution Time | vs без індексу (611,5 мс) |
|---|---|---|---|---|
| A: `(status, created_at)` | 161 MB | Bitmap Heap Scan, `Heap Blocks: exact=52873` | 732,0 мс | **повільніше** в 1,2 раза |
| B: `(status, created_at) INCLUDE (reader_email)` | 332 MB | Index Only Scan + Sort (на диск) | 340,8 мс | швидше в 1,8 раза |
| D: `(created_at) INCLUDE (reader_email) WHERE status = 'returned'` | 69 MB | Index Only Scan + Sort | 326,4 мс | швидше в 1,9 раза |
| **C: `(status, reader_email, created_at)`** | 309 MB | **Index Only Scan, без Sort** | **216,5 мс** | **швидше в 2,8 раза** |

**Чому B-Tree, а не Hash.** Hash-індекс у PostgreSQL підтримує лише оператор `=`, будується лише на одному стовпці,
не зберігає порядку ключів і самих значень (лише хеш-коди). Тому він:

* не може обслужити діапазон `created_at >= '2026-01-01'`;
* не віддає рядки впорядкованими за `reader_email`, тож не допоможе `GROUP BY` / `ORDER BY`;
* не може бути композитним і не дає Index Only Scan.

B-Tree підтримує `=`, `<`, `>=`, `BETWEEN`, зберігає ключі відсортованими й може бути композитним. Саме це потрібно для умови
«рівність + діапазон + групування».

**Чому порядок `(status, reader_email, created_at)`:**

1. `status` — перший, бо умова на ньому — **рівність**. Індекс одразу звужується до суцільного діапазону `status = 'returned'`
   (25 % записів). Якби першим стояв `reader_email` чи `created_at`, умову на `status` довелося б перевіряти по всьому індексу.
2. `reader_email` — другий, бо в межах `status = 'returned'` записи йдуть **відсортованими за `reader_email`**. Це ключ
   `GROUP BY`, тому PostgreSQL групує потоком (`GroupAggregate`) без жодного сортування 597 тис. рядків. Саме зовнішнє
   сортування на диск займало помітну частину часу у варіантах B і D.
3. `created_at` — останній. Діапазонна умова перевіряється всередині індексу (`Index Cond`), а не в таблиці, і разом з
   рештою стовпців робить індекс покривним: `Heap Fetches: 0`, таблицю взагалі не читаємо.

Класичне правило «спершу рівність, потім діапазон» дає варіант B. Він читає менше записів (лише 2026 рік), але потім
мусить сортувати результат за email. Варіант C читає всі записи `returned` (близько 1,25 млн), зате обходиться без
сортування, і на цьому запиті це вигідніше.

**Вплив на INSERT** (`results/insert_cost.txt`, 200 000 рядків у транзакції з ROLLBACK):

| | INSERT 200 000 рядків |
|---|---|
| без індексу (лише первинний ключ) | ≈ 294 мс |
| з `idx_loans_status_reader_created` | ≈ 1 820 мс (у 6,2 раза довше) |

Кожен INSERT тепер оновлює ще один B-Tree на 309 МБ. Нові записи вставляються у **випадкові** місця дерева
(за `reader_email`), тож зростає кількість змінених сторінок, записів у WAL і розщеплень сторінок. Те саме стосується
UPDATE поля `status` (видача → повернення): змінений індексований стовпець вимикає HOT-оновлення.

**Чи виправдано для `loans`.** Так. Бібліотека створює щонайбільше тисячі видач на день, а 9 мкс додаткових на рядок
для одиничних INSERT непомітні, тоді як звіт пришвидшується в 2,5–2,8 раза. Якщо таблиця стане дуже «гарячою» на запис,
кращим компромісом буде частковий індекс D (69 МБ, оновлюється лише для повернених видач) або матеріалізоване подання,
яке перераховується раз на тиждень.

## Завдання 3. Повторний вимір

Повний план: `results/explain_after.txt`.

```
Limit  (cost=93236.48..93236.53 rows=20 width=33) (actual time=239.678..239.682 rows=20 loops=1)
  ->  Sort  ... Sort Method: top-N heapsort  Memory: 26kB
        ->  GroupAggregate  (cost=0.56..86380.13 rows=257664 width=33) (actual time=0.036..211.722 rows=259025 loops=1)
              Group Key: reader_email
              ->  Index Only Scan using idx_loans_status_reader_created on loans  (cost=0.56..80794.84 rows=601731 width=25) (actual time=0.031..128.304 rows=597003 loops=1)
                    Index Cond: ((status = 'returned'::text) AND (created_at >= '2026-01-01 00:00:00+02'::timestamp with time zone))
                    Heap Fetches: 0
Execution Time: 239.718 ms
```

**Новий вузол — `Index Only Scan`.** Чому не інший:

* Умова `status = 'returned' AND created_at >= ...` **малоселективна**: 11,9 % рядків. Для звичайного індексу
  планувальник обрав би **Bitmap Heap Scan** (варіант A). Але потрібні рядки розкидані по всій таблиці
  (`Heap Blocks: exact=52873` — усі сторінки), тож бітмап нічого не заощаджує, і запит стає повільнішим, ніж Seq Scan.
* **Index Scan** для близько 600 тис. рядків означав би стільки ж випадкових звернень до таблиці. Це найгірший варіант.
* У нашому індексі є всі стовпці, які потрібні запиту (`status`, `reader_email`, `created_at`), а після `VACUUM` усі сторінки
  позначені у карті видимості як all-visible. Тому PostgreSQL обирає **Index Only Scan** і не читає таблицю
  (`Heap Fetches: 0`). До того ж він віддає рядки впорядкованими за `reader_email`, тому `Sort` перед `GroupAggregate` зник.

**Прискорення:** Execution Time зменшився з **611,5 мс** до **239,7 мс** (медіани), тобто **у 2,55 раза**.
В окремому прогоні порівняння варіантів той самий індекс дав 216,5 мс (у 2,8 раза).

**Чому прискорення помірне, а не в десятки разів:**

1. Умова відбирає 12 % таблиці, а не частку відсотка: індекс усе одно перебирає близько 600 тис. записів, і запит групує
   259 тис. читачів. Ця робота лишається за будь-якого індексу.
2. Таблиця в нашому середовищі вже в кеші ОС, тому Seq Scan «до» був дешевим (157 мс замість десятків секунд з диска).
   На холодному диску виграш значно більший: читається близько 1/4 індексу замість 413 МБ таблиці.
3. «До» Seq Scan виконувався паралельно трьома процесами, а Index Only Scan «після» — одним.
4. Сам індекс великий (309 МБ), бо зберігає довгі текстові email-и.

Для ще більшого прискорення потрібна не індексація, а попередня агрегація (матеріалізоване подання чи таблиця-лічильник).

## Завдання 4. Рівні ізоляції

Сценарій варіанта 4: бібліотекар читає видачу (`SELECT book_id, status FROM loans WHERE id = $1`), щоб оформити штраф
за прострочення, і через кілька секунд читає той самий рядок ще раз перед `UPDATE`. Між двома читаннями кіоск
самообслуговування виконує `UPDATE loans SET status = 'returned' WHERE id = $1; COMMIT;`.
Відтворено на PostgreSQL 16 двома з'єднаннями (`isolation_demo.py`, `results/isolation_demo_output.txt`):

```
Loan id = 4

=== Librarian transaction: READ COMMITTED ===
T1 librarian  SELECT #1 -> status = issued
T2 kiosk      UPDATE status = 'returned'; COMMIT
T1 librarian  SELECT #2 -> status = returned  (DIFFERENT -> non-repeatable read)
T1 librarian  UPDATE status = 'overdue'; COMMIT -> OK (kiosk's 'returned' is silently overwritten)

=== Librarian transaction: REPEATABLE READ ===
T1 librarian  SELECT #1 -> status = issued
T2 kiosk      UPDATE status = 'returned'; COMMIT
T1 librarian  SELECT #2 -> status = issued  (same value)
T1 librarian  UPDATE -> ERROR 40001: ERROR:  could not serialize access due to concurrent update
              -> the application must ROLLBACK and RETRY the transaction

=== Librarian transaction: SERIALIZABLE ===
T1 librarian  SELECT #1 -> status = issued
T2 kiosk      UPDATE status = 'returned'; COMMIT
T1 librarian  SELECT #2 -> status = issued  (same value)
T1 librarian  UPDATE -> ERROR 40001: ERROR:  could not serialize access due to concurrent update
              -> the application must ROLLBACK and RETRY the transaction

=== Write skew, both librarians in REPEATABLE READ ===
A and B: issued books of the reader = 0, 0 -> both decide the rule allows one more
A: INSERT book 101; COMMIT -> OK
B: INSERT book 202; COMMIT -> OK  (rule broken: the reader now has 2 books)

=== Write skew, both librarians in SERIALIZABLE ===
A and B: issued books of the reader = 0, 0 -> both decide the rule allows one more
A: INSERT book 101; COMMIT -> OK
B: COMMIT -> ERROR 40001: ERROR:  could not serialize access due to read/write dependencies among transactions
   -> no row was shared, yet the application must still RETRY
```

1. **Read Committed:** можливе **non-repeatable read** (неповторюване читання). Кожен оператор бачить знімок на момент
   свого початку, тому другий SELECT бачить уже закомічену зміну іншої транзакції. Так, оператор побачить **різні значення
   status**: `issued`, потім `returned`. Без перевірки його подальший UPDATE ще й мовчки перезапише зміну кіоску
   (втрачене оновлення). Dirty read у PostgreSQL неможливий на жодному рівні: незакомічені зміни не видно ніколи.
2. Потрібно явно встановити **`BEGIN ISOLATION LEVEL REPEATABLE READ`**. Він гарантує, що вся транзакція бачить один знімок,
   зроблений при першому запиті. Повторне читання того самого рядка дає те саме значення (немає non-repeatable read),
   а в PostgreSQL на цьому рівні немає й phantom read. Якщо транзакція спробує змінити рядок, який після її знімка
   змінила й закомітила інша транзакція, вона отримає помилку `40001 could not serialize access due to concurrent update`
   замість тихого перезапису.
3. **Побічний ефект Serializable.** Він дає ті самі гарантії плюс захист від усіх аномалій серіалізації, зокрема
   **write skew**. Ціна — помилки `40001 serialization_failure` виникають частіше й там, де транзакції не змінювали
   спільного рядка. У досліді два бібліотекарі видали одному читачеві різні книги: на Repeatable Read правило
   «не більше однієї» тихо порушено, на Serializable другий `COMMIT` впав з
   `could not serialize access due to read/write dependencies among transactions`. Отже, код застосунку **зобов'язаний
   мати цикл повтору всієї транзакції** (включно з помилкою на `COMMIT`), а не лише одного запиту. Також з'являються
   накладні витрати на предикатні блокування (SIREAD) і більше хибних відкатів під навантаженням.

---

## AI Usage

| Інструмент | Промпти та для чого використано |
|---|---|
| Claude (Anthropic) | 1. Надіслано файл завдання `Lab_05_Relational_DB_Task.pdf` (варіант 4). ШІ адаптував скрипт наповнення під таблицю `loans`, підняв PostgreSQL 16, виконав EXPLAIN ANALYZE до і після, порівняв чотири варіанти індексу, виміряв вартість INSERT, написав і запустив демонстрацію рівнів ізоляції, підготував цей README і чернетку звіту. Усі числа отримано реальними запусками. |
