"""
Database migrations. Each file in app/db/migrations/ runs once, in order, and is recorded
in the schema_migrations table. To add one, see app/db/migrations/README.md.
"""
import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_FILE_NAME = re.compile(r"(\d{3})_[a-z0-9_]+\.sql")
_LOCK_ID = 830_120  # any fixed number, the same on every backend instance
_TIMEOUT = 600      # seconds: changing a large table can take longer than a normal query

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(50) PRIMARY KEY,
    filename VARCHAR(255) NOT NULL,
    checksum VARCHAR(64),
    applied_at TIMESTAMPTZ DEFAULT NOW()
)
"""


class MigrationError(Exception):
    """A migration that can't be applied. The ones after it are not applied either."""


@dataclass(frozen=True)
class Migration:
    version: str
    filename: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def load_migrations(directory: Path = MIGRATIONS_DIR) -> List[Migration]:
    """Every migration file in order. Two files can't share a number."""
    found: Dict[str, Migration] = {}
    for path in sorted(directory.glob("*.sql")):
        name = _FILE_NAME.fullmatch(path.name)
        if not name:
            raise MigrationError(f"{path.name}: migrations are named like 009_topics.sql")
        version = name.group(1)
        if version in found:
            raise MigrationError(
                f"{found[version].filename} and {path.name} both use number {version}. "
                "Give one of them the next free number."
            )
        # read_text turns Windows line endings into \n, so the checksum is the same everywhere
        found[version] = Migration(version, path.name, path.read_text(encoding="utf-8"))
    return list(found.values())


async def run_migrations(conn, migrations: Optional[List[Migration]] = None) -> List[str]:
    """Apply the migrations this database doesn't have yet, and return their file names.

    Each one is applied and recorded in a single transaction: it is either fully applied or not
    at all. Raises MigrationError at the first one that fails.
    """
    if migrations is None:
        migrations = load_migrations()

    async with conn.transaction():
        await _wait_for_other_instances(conn)
        await conn.execute(_CREATE_TABLE)

    applied = []
    for migration in migrations:
        try:
            async with conn.transaction():
                await _wait_for_other_instances(conn)
                if await _already_applied(conn, migration):
                    continue
                await conn.execute(migration.sql, timeout=_TIMEOUT)
                await conn.execute(
                    "INSERT INTO schema_migrations (version, filename, checksum) VALUES ($1, $2, $3)",
                    migration.version, migration.filename, migration.checksum,
                )
        except MigrationError:
            raise
        except Exception as e:
            raise MigrationError(
                f"{migration.filename} failed, so it and the migrations after it were not applied: {e}"
            ) from e
        logger.info(f"✅ Migration applied: {migration.filename}")
        applied.append(migration.filename)
    return applied


async def _wait_for_other_instances(conn) -> None:
    """Several backend instances can start together: only one applies migrations at a time.
    The lock is released at the end of the transaction."""
    await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK_ID, timeout=_TIMEOUT)


async def _already_applied(conn, migration: Migration) -> bool:
    row = await conn.fetchrow(
        "SELECT filename, checksum FROM schema_migrations WHERE version = $1", migration.version
    )
    if not row:
        return False
    if row["filename"] != migration.filename:
        raise MigrationError(
            f"{migration.filename} was not applied: this database already used number "
            f"{migration.version} for {row['filename']}. Give the new file the next free number."
        )
    if row["checksum"] != migration.checksum:
        logger.warning(
            f"⚠️ {migration.filename} was edited after it was applied. The change has no effect here: "
            "put it in a new migration."
        )
    return True
