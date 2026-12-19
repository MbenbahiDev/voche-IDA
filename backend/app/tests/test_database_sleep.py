"""The free database plan counts the hours the database is awake, and it sleeps after 5 quiet minutes.
Nothing that runs by itself may keep it awake, and waking it must go unnoticed."""
import asyncio

import asyncpg

from app.core.config import settings
from app.core.cron_manager import cron_manager
from app.db.postgres import PostgresDB

HEALTH = "/api/v1/health"


async def connections(watcher, name):
    return await watcher.fetchval("SELECT COUNT(*) FROM pg_stat_activity WHERE application_name = $1", name)


async def test_the_health_check_leaves_the_database_alone(client, monkeypatch):
    def no_database():
        raise AssertionError("the health check used the database")
    monkeypatch.setattr(PostgresDB, "get_pool", no_database)

    res = await client.get(HEALTH)  # the host calls this every few seconds
    assert res.status_code == 200
    assert res.json()["status"] == "healthy" and res.json()["database"] == "not checked"

    res = await client.get(HEALTH, params={"database": "true"})  # asked for, and it can't be reached
    assert res.status_code == 200
    assert res.json()["status"] == "degraded" and res.json()["database"] == "disconnected"


def test_no_job_runs_more_often_than_hourly():
    assert cron_manager.jobs
    assert {job.name: job.interval for job in cron_manager.jobs if job.interval < 3600} == {}


async def test_unused_connections_are_closed_before_the_database_sleeps(monkeypatch):
    asked = {}

    async def create_pool(**options):
        asked.update(options)
    monkeypatch.setattr(asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(PostgresDB, "_PostgresDB__pool", None)
    await PostgresDB.connect()
    assert 0 < asked["max_inactive_connection_lifetime"] <= 120  # the database sleeps after 300


async def test_the_pool_comes_back_after_idling_and_after_the_server_drops_it(setup_test_db):
    """What happens around a sleep: our side closes idle connections, or the server cuts them."""
    name = "voche-sleep-test"
    watcher = await asyncpg.connect(settings.database_url)
    pool = await asyncpg.create_pool(settings.database_url, min_size=3, max_size=5, max_inactive_connection_lifetime=0.3,
                                     server_settings={"application_name": name})
    try:
        before = await pool.fetchval("SELECT pg_backend_pid()")
        async with asyncio.timeout(10):
            while await connections(watcher, name):
                await asyncio.sleep(0.05)
        assert await pool.fetchval("SELECT pg_backend_pid()") != before  # a new connection, without an error
    finally:
        await pool.close()

    pool = await asyncpg.create_pool(settings.database_url, min_size=3, max_size=5,
                                     server_settings={"application_name": name})
    try:
        await watcher.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = $1", name)
        async with asyncio.timeout(10):
            while await connections(watcher, name):
                await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)  # let the pool hear about it
        assert await pool.fetchval("SELECT 1") == 1
    finally:
        await pool.close()
        await watcher.close()


async def test_an_expired_sign_in_is_refused_without_the_database(setup_test_db, monkeypatch):
    """A forgotten tab can retry all night with the sign-in that ran out."""
    from app.api.v1 import notifications as ws_routes
    from app.core.security import create_jwt
    from app.tests.test_live_notifications import open_socket

    def no_database():
        raise AssertionError("an expired sign-in used the database")
    monkeypatch.setattr(PostgresDB, "get_pool", no_database)
    expired = create_jwt({"sub": "00000000-0000-0000-0000-000000000001"}, expires_minutes=-1)
    for token in (expired, "not-a-real-token"):
        socket, task = await open_socket(token)
        await asyncio.wait_for(task, timeout=3)
        assert socket.closed[0] == ws_routes.CLOSE_UNAUTHORIZED
