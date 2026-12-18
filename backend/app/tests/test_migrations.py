"""Migrations run once, in order, and are recorded (app/db/migrate.py)."""
import asyncio
import logging

import asyncpg
import pytest

from app.core.config import settings
from app.db.migrate import Migration, MigrationError, load_migrations, run_migrations
from app.db.postgres import PostgresDB

SCHEMA = "migration_tests"


def migration(version: str, sql: str, name: str = "example") -> Migration:
    return Migration(version, f"{version}_{name}.sql", sql)


async def connect() -> asyncpg.Connection:
    conn = await asyncpg.connect(settings.database_url.replace("postgres://", "postgresql://", 1))
    await conn.execute(f"SET search_path TO {SCHEMA}")
    return conn


@pytest.fixture
async def conn(setup_test_db):
    """A connection to an empty schema, so these tests never touch the app's tables."""
    connection = await connect()
    await connection.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE; CREATE SCHEMA {SCHEMA}")
    yield connection
    await connection.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
    await connection.close()


async def recorded(conn):
    return [r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations ORDER BY version")]


# ----------------------------------------------------------------------
# The files (no database)
# ----------------------------------------------------------------------
def test_our_migrations_have_one_file_per_number():
    versions = [m.version for m in load_migrations()]
    assert versions == sorted(set(versions))
    assert versions[:8] == ["001", "002", "003", "004", "005", "006", "007", "008"]


def test_two_files_with_the_same_number_are_refused(tmp_path):
    (tmp_path / "009_topics.sql").write_text("SELECT 1")
    (tmp_path / "009_requests.sql").write_text("SELECT 1")
    with pytest.raises(MigrationError, match="009_requests.sql and 009_topics.sql both use number 009"):
        load_migrations(tmp_path)


@pytest.mark.parametrize("name", ["9_topics.sql", "topics.sql", "009-topics.sql", "009_Topics.sql"])
def test_wrong_file_names_are_refused(tmp_path, name):
    (tmp_path / name).write_text("SELECT 1")
    with pytest.raises(MigrationError, match="named like"):
        load_migrations(tmp_path)


def test_windows_and_linux_line_endings_have_the_same_checksum(tmp_path):
    (tmp_path / "001_a.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    (tmp_path / "002_a.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    windows, linux = load_migrations(tmp_path)
    assert windows.checksum == linux.checksum


# ----------------------------------------------------------------------
# Applying them
# ----------------------------------------------------------------------
async def test_each_migration_runs_once(conn):
    # Without IF NOT EXISTS, a second run would fail
    first = migration("001", "CREATE TABLE things (id INT)")
    second = migration("002", "INSERT INTO things VALUES (1)")
    assert await run_migrations(conn, [first, second]) == [first.filename, second.filename]
    assert await run_migrations(conn, [first, second]) == []
    assert await conn.fetchval("SELECT COUNT(*) FROM things") == 1
    assert await recorded(conn) == ["001", "002"]


async def test_a_failed_migration_is_undone_and_stops_the_next_ones(conn):
    good = migration("001", "CREATE TABLE things (id INT)")
    broken = migration("002", "INSERT INTO things VALUES (1); INSERT INTO missing VALUES (1)")
    after = migration("003", "INSERT INTO things VALUES (3)")
    with pytest.raises(MigrationError, match="002_example.sql failed"):
        await run_migrations(conn, [good, broken, after])
    assert await recorded(conn) == ["001"]
    assert await conn.fetchval("SELECT COUNT(*) FROM things") == 0

    # Once fixed, it carries on from there
    fixed = migration("002", "INSERT INTO things VALUES (2)")
    assert await run_migrations(conn, [good, fixed, after]) == [fixed.filename, after.filename]


async def test_a_lower_number_merged_later_is_still_applied(conn):
    mine = migration("012", "CREATE TABLE requests (id INT)")
    late = migration("009", "CREATE TABLE topics (id INT)")
    await run_migrations(conn, [mine])
    assert await run_migrations(conn, [late, mine]) == [late.filename]


async def test_a_number_used_by_another_file_is_an_error_not_a_silent_skip(conn):
    await run_migrations(conn, [migration("009", "CREATE TABLE topics (id INT)", "topics")])
    with pytest.raises(MigrationError, match="already used number 009 for 009_topics.sql"):
        await run_migrations(conn, [migration("009", "CREATE TABLE requests (id INT)", "requests")])


async def test_editing_an_applied_migration_only_warns(conn, caplog):
    await run_migrations(conn, [migration("001", "CREATE TABLE things (id INT)")])
    with caplog.at_level(logging.WARNING):
        assert await run_migrations(conn, [migration("001", "CREATE TABLE other (id INT)")]) == []
    assert "was edited after it was applied" in caplog.text
    assert await conn.fetchval("SELECT to_regclass('other')") is None


async def test_two_instances_starting_together_apply_it_once(conn):
    slow = migration("001", "CREATE TABLE things (id INT); SELECT pg_sleep(0.5)")
    others = [await connect() for _ in range(3)]
    try:
        results = await asyncio.gather(*(run_migrations(c, [slow]) for c in others))
    finally:
        for c in others:
            await c.close()
    assert sorted(len(r) for r in results) == [0, 0, 1]


async def test_a_database_from_before_tracking_is_brought_up_to_date(setup_test_db):
    """Production has the tables but no schema_migrations: each file runs one more time, data stays."""
    async with PostgresDB.get_pool().acquire() as conn:
        await conn.execute("DROP TABLE schema_migrations")
        await conn.execute("INSERT INTO users (email, display_name, user_type) VALUES ('a@example.com', 'Ada', 'patient')")
        assert len(await run_migrations(conn)) == len(load_migrations())
        assert await run_migrations(conn) == []
        assert await conn.fetchval("SELECT display_name FROM users WHERE email = 'a@example.com'") == "Ada"


async def test_the_sample_data_loads_on_a_new_database(setup_test_db):
    """A new database gets the sample data right after the migrations (init_db). It must load in full:
    a failure there is only logged, so a broken seed would go unnoticed."""
    from app.db.seed import seed_db

    async with PostgresDB.get_pool().acquire() as conn:
        await seed_db(conn)
        assert await conn.fetchval("SELECT COUNT(*) FROM organizations") == 5
        assert sorted(await conn.fetchval("SELECT array_agg(status) FROM requests")) == [
            "open", "pending_security_check", "responses_received",
        ]
        assert await conn.fetchval("SELECT COUNT(*) FROM marketplace_demand_logs WHERE event_type = 'submitted'") == 3
        assert await conn.fetchval("SELECT COUNT(*) FROM direct_messages") == 2
        assert await conn.fetchval("SELECT COUNT(*) FROM user_connections WHERE status = 'accepted'") == 1
        reports = await conn.fetch("SELECT source, escalation, escalation_sent_at IS NOT NULL AS sent FROM content_reports ORDER BY source")
        assert [tuple(r) for r in reports] == [("auto_filter", "pharmacovigilance", False), ("user", "legal", True)]
