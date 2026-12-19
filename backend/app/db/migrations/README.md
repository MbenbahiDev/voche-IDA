# Migrations

Each `.sql` file here runs **once** per database, in number order, when the backend starts. `schema_migrations` records what was applied. The code is in `app/db/migrate.py`.

## Adding one

1. Name it with the next number you were given: `009_topics.sql` (3 digits, lowercase, underscores).
2. Make the same change in `schema.sql` (and `indexes.sql`, `seed.py` if needed), so new databases match.
3. Use `IF NOT EXISTS` for tables, columns and indexes. A new database gets `schema.sql` first and then every migration.
4. For a list of allowed values, drop the old constraint and add the new one.

## Rules

- **Never edit a migration that is already on `main`.** It won't run again; you only get a warning in the logs. Write a new one.
- **Two files can't share a number.** The backend refuses to apply any migration until one is renumbered.
- A lower number merged later is still applied, so we don't have to merge in order.
- If one fails, it is rolled back and the ones after it wait. The backend still starts, and the log says which file failed and why.

## Numbers

| Numbers | Who |
|---|---|
| 001 to 008 | Applied before run-once tracking. 006 and 007 were two files each and are now one each |
| 009 to 011 | Gideon |
| 012 to 014 | Philip |
| 015 | Philip (Security portal) |
| 016 | Philip (Privacy settings) |
