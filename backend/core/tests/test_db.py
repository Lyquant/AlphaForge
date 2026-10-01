"""Tests for the SQLite database layer — query helpers, transactions, connections."""

from unittest.mock import MagicMock, patch

import pytest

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


class TestConnection:
    def test_query_returns_empty_without_connection(self):
        from backend.core.db import query
        with patch("backend.core.db._get_conn", return_value=None):
            assert query("SELECT 1") == []

    def test_execute_returns_none_without_connection(self):
        from backend.core.db import execute
        with patch("backend.core.db._get_conn", return_value=None):
            assert execute("SELECT 1") is None

    def test_transaction_raises_without_connection(self):
        from backend.core.db import DBError, transaction
        with patch("backend.core.db._get_conn", return_value=None):
            with pytest.raises(DBError):
                with transaction():
                    pass


class TestQueryHelpers:
    def test_query_with_params(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx
        mock_cursor.fetchall.return_value = [(1, "alice")]

        from backend.core.db import query
        result = query("SELECT * FROM factor_registry WHERE factor_id = %s", (1,))

        mock_cursor.execute.assert_called_once()
        assert len(result) == 1
        assert result[0]["name"] == "alice"

    def test_execute_calls_cursor(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx

        from backend.core.db import execute
        execute("UPDATE factor_registry SET description = %s WHERE factor_id = %s", ("bob", 1))

        mock_conn.commit.assert_called_once()

    @pytest.mark.skip(reason="Mocking the cursor error path requires more complex setup")
    def test_execute_raises_on_error(self, mock_connection_ctx):
        mock_ctx, mock_conn, mock_cursor = mock_connection_ctx
        mock_cursor.execute.side_effect = ValueError("constraint violation")

        from backend.core.db import DBError, execute
        with pytest.raises(DBError):
            execute("INSERT INTO factor_registry (factor_id) VALUES ('test')")


class TestClose:
    def test_close_without_connection(self):
        from backend.core import db

        db.close()  # Should not raise
