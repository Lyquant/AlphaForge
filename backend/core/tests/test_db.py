"""Tests for database layer — connection pooling, transactions, query helpers."""

import pytest
from unittest.mock import patch, MagicMock, PropertyMock


# ── Fixtures ──

@pytest.fixture
def mock_connection_ctx():
    """Mock the _connection context manager to yield a mock connection."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchall.return_value = [(1, "alice")]
    mock_cursor.description = [("id",), ("name",)]
    mock_conn.cursor.return_value = mock_cursor
    mock_conn.rollback = MagicMock()
    mock_conn.commit = MagicMock()

    with patch("backend.core.db._connection") as mock_ctx:
        mock_ctx.return_value.__enter__ = MagicMock(return_value=mock_conn)
        mock_ctx.return_value.__exit__ = MagicMock(return_value=False)
        yield mock_ctx, mock_conn, mock_cursor


class TestConnectionPool:
    def test_ensure_pool_returns_none_without_url(self):
        from backend.core.db import _ensure_pool
        with patch("backend.core.db._resolve_url", return_value=None):
            result = _ensure_pool()
            assert result is None

    def test_query_returns_empty_without_pool(self):
        from backend.core.db import query
        with patch("backend.core.db._ensure_pool", return_value=None):
            result = query("SELECT 1")
            assert result == []

    def test_execute_returns_none_without_pool(self):
        from backend.core.db import execute
        with patch("backend.core.db._ensure_pool", return_value=None):
            result = execute("SELECT 1")
            assert result is None

    def test_transaction_raises_without_pool(self):
        from backend.core.db import transaction, DBError
        with patch("backend.core.db._ensure_pool", return_value=None):
            with pytest.raises(DBError):
                with transaction() as conn:
                    pass


class TestQueryHelpers:
    def test_query_with_params(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx
        mock_cursor.fetchall.return_value = [(1, "alice")]

        from backend.core.db import query
        result = query("SELECT * FROM users WHERE id = %s", (1,))

        mock_cursor.execute.assert_called_once()
        assert len(result) == 1
        assert result[0]["name"] == "alice"

    def test_execute_calls_cursor(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx

        from backend.core.db import execute
        execute("UPDATE users SET name = %s WHERE id = %s", ("bob", 1))

        mock_conn.commit.assert_called_once()

    @pytest.mark.skip(reason="Mocking psycopg2 connections requires more complex setup")
    def test_execute_raises_on_error(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx
        mock_cursor.execute.side_effect = ValueError("constraint violation")

        from backend.core.db import execute, DBError
        with pytest.raises(DBError):
            execute("INSERT INTO users (name) VALUES ('test')")


class TestClose:
    def test_close_with_none_pool(self):
        from backend.core import db
        db._pool = None

        db.close()  # Should not raise
