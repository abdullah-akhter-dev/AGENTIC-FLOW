from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection, Error as PsycopgError
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings, get_settings


class DatabaseConfigurationError(RuntimeError):
    pass


class DatabaseOperationError(RuntimeError):
    pass


async def _configure_connection(conn: AsyncConnection[DictRow]) -> None:
    # Keep autocommit disabled so every tenant query runs inside an explicit
    # transaction and set_config(..., true) resets cleanly on commit/rollback.
    await conn.set_autocommit(False)


def create_db_pool(settings: Settings | None = None) -> AsyncConnectionPool[AsyncConnection[DictRow]]:
    cfg = settings or get_settings()
    dsn = cfg.database_url.get_secret_value().strip()
    if not dsn:
        raise DatabaseConfigurationError("DATABASE_URL must not be empty")

    statement_timeout_ms = int(cfg.db_command_timeout_seconds * 1000)
    return AsyncConnectionPool(
        conninfo=dsn,
        min_size=cfg.db_pool_min_size,
        max_size=cfg.db_pool_max_size,
        timeout=cfg.db_connect_timeout_seconds,
        kwargs={
            "row_factory": dict_row,
            "options": f"-c statement_timeout={statement_timeout_ms}",
        },
        configure=_configure_connection,
        open=False,
    )


@asynccontextmanager
async def with_tenant_tx(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    tenant_id: UUID,
) -> AsyncIterator[AsyncConnection[DictRow]]:
    if not isinstance(tenant_id, UUID):
        raise ValueError("tenant_id must be a valid UUID")

    tenant_str = str(tenant_id)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                # is_local=true scopes app.current_tenant_id strictly to this transaction
                # so PgBouncer connection reuse cannot leak tenant context across requests.
                await conn.execute(
                    "SELECT set_config('app.current_tenant_id', %s, true);",
                    (tenant_str,),
                )
                yield conn
    except PsycopgError as exc:
        raise DatabaseOperationError("Tenant transaction failed") from exc


@asynccontextmanager
async def with_system_tx(
    pool: AsyncConnectionPool[AsyncConnection[DictRow]],
) -> AsyncIterator[AsyncConnection[DictRow]]:
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                # Clear tenant context for system-ledger operations; RLS-enforced
                # tenant tables remain fail-closed when app.current_tenant_id is empty.
                await conn.execute("SELECT set_config('app.current_tenant_id', '', true);")
                yield conn
    except PsycopgError as exc:
        raise DatabaseOperationError("System transaction failed") from exc