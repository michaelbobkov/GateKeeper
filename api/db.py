"""Database connections (Supabase pooler safe: no prepared statements, short timeouts)."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from api.config import ApiSettings


class Database:
    def __init__(self, settings: ApiSettings) -> None:
        self._dsn = settings.database_url.get_secret_value()
        self._connect_timeout = settings.db_connect_timeout_s
        self._statement_timeout_ms = settings.db_statement_timeout_ms

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict[str, object]]]:
        """One connection per request; commits on success, rolls back on error."""
        with psycopg.connect(
            self._dsn,
            connect_timeout=self._connect_timeout,
            options=f"-c statement_timeout={self._statement_timeout_ms}",
            prepare_threshold=None,
            row_factory=dict_row,
            application_name="gatekeeper-api",
        ) as conn:
            yield conn
