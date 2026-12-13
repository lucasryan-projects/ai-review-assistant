"""A fixed read-only connectivity probe, with no corporate-data queries."""

from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from .config import Settings
from .ai.diagnostics import Diagnostics


CONNECT_TIMEOUT_SECONDS = 3
STATEMENT_TIMEOUT_MS = 2000


class DatabaseUnavailable(Exception):
    """Sanitized failure of the database connectivity probe."""


class Database:
    def __init__(self, settings: Settings, *, presentation: bool = False) -> None:
        self._diagnostics_enabled = settings.demo_diagnostics
        url = make_url(settings.database_url.get_secret_value()).set(
            drivername="postgresql+psycopg"
        )
        self._engine = create_engine(
            url,
            **(dict(pool_size=4, max_overflow=4, pool_timeout=3, pool_pre_ping=True)
               if presentation else dict(poolclass=NullPool)),
            echo=False,
            hide_parameters=True,
            connect_args={
                "connect_timeout": CONNECT_TIMEOUT_SECONDS,
                "options": (
                    "-c default_transaction_read_only=on "
                    f"-c statement_timeout={STATEMENT_TIMEOUT_MS} "
                    f"-c lock_timeout={STATEMENT_TIMEOUT_MS}"
                ),
            },
        )

    def check(self) -> None:
        try:
            # Closing rolls back the read transaction before releasing the connection.
            with self._engine.connect() as connection:
                if connection.execute(text("SELECT 1")).scalar_one() != 1:
                    raise DatabaseUnavailable("Database unavailable")
        except SQLAlchemyError:
            # Driver exceptions may contain connection details; never return or log them.
            raise DatabaseUnavailable("Database unavailable") from None

    def close(self) -> None:
        self._engine.dispose()

    @contextmanager
    def read(self):
        """Bounded read-only transaction; sanitize all driver failures."""
        diagnostic = Diagnostics(self._diagnostics_enabled)
        connected = False
        try:
            with self._engine.connect() as connection:
                connected = True
                yield connection
        except SQLAlchemyError as error:
            # Only classify known SQLSTATEs; driver text can contain secrets/SQL.
            state = getattr(getattr(error, 'orig', None), 'sqlstate', None)
            reason = {
                '28P01': 'database_authentication', '28000': 'database_authentication',
                '57014': 'database_query_cancelled', '55P03': 'database_lock_timeout',
                '42501': 'database_permission_denied',
            }.get(state, 'database_query_failure' if connected else 'database_connection_failure')
            diagnostic.emit('database_read' if connected else 'database_connect',
                            'failure', diagnostic.started, reason=reason)
            raise DatabaseUnavailable("Database unavailable") from None
