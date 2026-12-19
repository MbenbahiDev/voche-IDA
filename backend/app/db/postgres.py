import asyncpg
from app.core.config import settings


class PostgresDB:
    __pool: asyncpg.Pool | None = None

    @classmethod
    def get_pool(cls) -> asyncpg.Pool:
        if cls.__pool is None:
            raise RuntimeError("There is no Database Connection found")
        return cls.__pool

    @classmethod
    async def connect(cls):
        dsn = settings.database_url
        if dsn.startswith("postgres://"):
            dsn = dsn.replace("postgres://", "postgresql://", 1)
        cls.__pool = await asyncpg.create_pool(
            dsn=dsn,
            min_size=5,
            max_size=20,
            command_timeout=60,
            # Close unused connections after a minute. Neon puts the database to sleep after 5 quiet
            # minutes and drops its connections; by then we hold none, so nobody is handed a dead one.
            max_inactive_connection_lifetime=60,
        )

    @classmethod
    async def disconnect(cls):
        if cls.__pool:
            try:
                await cls.__pool.close()
            except Exception:
                pass
            finally:
                cls.__pool = None

    @classmethod
    async def execute(cls, query: str, *args):
        """Use for INSERT, UPDATE, DELETE"""
        pool = cls.get_pool()
        async with pool.acquire() as conn:
            return await conn.execute(query, *args)

    @classmethod
    async def fetch_one(cls, query: str, *args):
        """Use for SELECTing a single row"""
        pool = cls.get_pool()
        async with pool.acquire() as conn:
            return await conn.fetchrow(query, *args)

    @classmethod
    async def fetch_all(cls, query: str, *args):
        """Use for SELECTing multiple rows"""
        pool = cls.get_pool()
        async with pool.acquire() as conn:
            return await conn.fetch(query, *args)
