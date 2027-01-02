# Changing a large table without a pause (T384)

A plain `create index` stops every write to its table until it is done. On a small table
nobody notices. On a large one, customers' messages wait.

## When to use `concurrently`

When the table is one that customers write to (`channel_messages`, `conversation_events`
and the like) and it has more than a few hundred thousand rows. Otherwise write the plain
form: it is all or nothing and needs no check afterwards.

Measured on 300,000 rows (195 MB, a 4-CPU cloud machine, `tests/load/large_index.py`,
output in `tasks/evidence/T384/index.txt`), worst of three runs:

| Build | Build time, up to | Longest single write during it |
|---|---|---|
| `create index` | 191 ms | 191 ms (no writes get through) |
| `create index concurrently` | 244 ms | 14 ms (about 270 writes stored meanwhile) |

## The migration file

One statement, in a file of its own. Comments are fine.

```sql
-- T999: the inbox reads by time.
create index concurrently channel_messages_received_idx
  on public.channel_messages (business_id, received_at);
```

or `drop index concurrently public.channel_messages_received_idx;`.

- Give the index a name and the table its schema.
- Never `if not exists`: it would skip over the broken index an interrupted build leaves,
  and the migration would count as done.
- Never beside another statement, and never inside a `do` block or a function. The CLI
  (3.4.0) applies a file with `create index concurrently` without a transaction, so a
  failure leaves the earlier statements in place and the file unrecorded.

`test_queue_schema.py` fails any other use of the word.

## After applying it

Apply it like any migration (`db-migration` skill). Then:

```
uv run --all-packages python scripts/check_indexes.py
```

It checks the local stack. For another database, put its URL in `INDEX_CHECK_DATABASE_URL`;
the URL is never printed. It refuses an address or a variable (`PGHOSTADDR`) that could
send it to another database than it says. Exit 0: every index can be used. Exit 1: it names those that
cannot. Exit 2: nothing was checked.

The build waits for transactions that were open when it started, so a forgotten open
session makes it wait, though writes go on.

## An interrupted build

A build that was cancelled, lost its connection or found duplicates (a unique index)
leaves an index marked not valid. No query uses it, it may still slow writes, and the
migration is not recorded, so applying it again says the index already exists.

1. Check that no build is still running (a running one looks the same):
   `select * from pg_stat_progress_create_index;` should return no row.
2. Remove the leftover, in `psql` as the database's owner, outside a transaction:
   `drop index concurrently public.<name>;`
3. For a unique index, remove the duplicates first.
4. Apply the migration again, then run the check.

An interrupted `drop index concurrently` also leaves an invalid index: apply it again.

## Other changes that can hold a large table

`concurrently` only covers indexes. These lock too, for as long as they take:

- **A column with a volatile default** (`gen_random_uuid()`, `clock_timestamp()`) rewrites
  the whole table. Add the column without a default, set the default in a second statement,
  and fill old rows in small batches. A constant default or `now()` is instant.
- **A check constraint or a foreign key** reads every row. Add it with `not valid` (quick;
  new rows are checked), then `alter table ... validate constraint ...` in a **second
  migration file**, which lets writes go on. In one file the first lock would be held
  until the second finished.
- **`set not null`** reads every row, unless a validated `check (col is not null)` is
  already there.
- **A unique constraint or primary key** builds an index: build the unique index
  concurrently first, then `add constraint ... unique using index`.
