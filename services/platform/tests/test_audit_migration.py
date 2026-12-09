"""Tests for RH2 security audit migration: transaction safety, concurrency,
append-only triggers, index validation, and idempotency.
"""

from __future__ import annotations

import os
import tempfile
import threading
from unittest.mock import Mock

import pytest
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from scripts.migrate_auth_audit_logs import (
    AUTH_AUDIT_LOGS_PG_LOCK_KEY,
    run_migration,
)


def _create_baseline_sqlite_db(path: str) -> sa.Engine:
    """Create a SQLite database with the baseline (pre-RH2) auth_audit_logs table."""
    engine = sa.create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE auth_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    event_type VARCHAR(50) NOT NULL,
                    email VARCHAR(255),
                    ip_address VARCHAR(100),
                    details TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
        )
    return engine


# ---------------------------------------------------------------------------
# 1. First migration execution
# ---------------------------------------------------------------------------
def test_first_migration_execution():
    """Verify first migration adds columns, creates indexes, and installs triggers."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        summary = run_migration(engine)
        assert summary["columns_added"] == 4
        assert summary["indices_created"] == 2
        assert summary["triggers_installed"] == 2

        insp = sa.inspect(engine)
        cols = {c["name"] for c in insp.get_columns("auth_audit_logs")}
        assert {"actor", "target", "outcome", "user_agent"}.issubset(cols)

        indexes = {i["name"] for i in insp.get_indexes("auth_audit_logs")}
        assert "ix_auth_audit_logs_actor" in indexes
        assert "ix_auth_audit_logs_target" in indexes

        with engine.connect() as conn:
            triggers = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert "trg_prevent_audit_log_update" in triggers
            assert "trg_prevent_audit_log_delete" in triggers
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 2. Repeated migration execution (Idempotency)
# ---------------------------------------------------------------------------
def test_repeated_migration_execution_idempotency():
    """Verify running the migration a second time produces 0 changes and preserves state."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        summary1 = run_migration(engine)
        assert summary1["columns_added"] == 4
        assert summary1["indices_created"] == 2
        assert summary1["triggers_installed"] == 2

        summary2 = run_migration(engine)
        assert summary2["columns_added"] == 0
        assert summary2["indices_created"] == 0
        assert summary2["triggers_installed"] == 0
        assert summary2["rows_backfilled"] == 0

        # Verify triggers are still present and were not unnecessarily dropped
        with engine.connect() as conn:
            triggers = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert "trg_prevent_audit_log_update" in triggers
            assert "trg_prevent_audit_log_delete" in triggers
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 3. Correct actor and target index definitions & repair
# ---------------------------------------------------------------------------
def test_correct_index_definitions_and_repair():
    """Verify indexes cover their intended columns, and malformed indexes are repaired."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        # Create malformed index where ix_auth_audit_logs_actor indexes 'email' instead of 'actor'
        with engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE auth_audit_logs ADD COLUMN actor VARCHAR(255);")
            )
            conn.execute(
                text(
                    "CREATE INDEX ix_auth_audit_logs_actor ON auth_audit_logs (email);"
                )
            )

        summary = run_migration(engine)
        assert summary["indices_created"] >= 1

        insp = sa.inspect(engine)
        indexes = {i["name"]: i for i in insp.get_indexes("auth_audit_logs")}

        assert indexes["ix_auth_audit_logs_actor"]["column_names"] == ["actor"]
        assert indexes["ix_auth_audit_logs_target"]["column_names"] == ["target"]
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 4. SQLite rollback after an intentionally forced migration failure
# ---------------------------------------------------------------------------
def test_sqlite_rollback_on_failure():
    """Verify transaction rollback in real run_migration() when failure is injected
    during the backfill step, after the UPDATE trigger is temporarily dropped.

    Asserts:
      - The failure aborts run_migration().
      - The migration transaction rolls back completely.
      - Original columns and existing records remain intact.
      - Both append-only triggers remain installed after rollback.
      - Direct SQL UPDATE and DELETE remain rejected.
    """
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        # 1. Run initial migration to install columns and triggers
        summary = run_migration(engine)
        assert summary["triggers_installed"] == 2

        # 2. Seed an existing record requiring backfill (actor IS NULL, email is set).
        # We temporarily drop the update trigger to create this test state, then restore it.
        with engine.begin() as conn:
            conn.execute(text("DROP TRIGGER IF EXISTS trg_prevent_audit_log_update;"))
            conn.execute(
                text(
                    "INSERT INTO auth_audit_logs (event_type, email, actor, details) "
                    "VALUES ('LOGIN_SUCCESS', 'test@user.com', NULL, 'original_details');"
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TRIGGER trg_prevent_audit_log_update
                    BEFORE UPDATE ON auth_audit_logs
                    BEGIN
                        SELECT RAISE(ABORT, 'auth_audit_logs is append-only: updates are prohibited');
                    END;
                    """
                )
            )

        # Confirm triggers exist prior to migration call
        with engine.connect() as conn:
            triggers_before = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert "trg_prevent_audit_log_update" in triggers_before
            assert "trg_prevent_audit_log_delete" in triggers_before

        # 3. Attach event listener to inject controlled failure during backfill UPDATE
        update_trigger_was_dropped_during_backfill = False

        def inject_backfill_failure(
            conn, cursor, statement, parameters, context, executemany
        ):
            nonlocal update_trigger_was_dropped_during_backfill
            if "UPDATE auth_audit_logs SET actor = email" in statement:
                # Query triggers within the active migration transaction
                active_triggers = {
                    r[0]
                    for r in conn.execute(
                        text(
                            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                        )
                    ).fetchall()
                }
                if "trg_prevent_audit_log_update" not in active_triggers:
                    update_trigger_was_dropped_during_backfill = True
                raise RuntimeError("Controlled injected backfill failure")

        sa.event.listen(engine, "before_cursor_execute", inject_backfill_failure)
        try:
            # 4. Invoke the real run_migration() function
            with pytest.raises(
                RuntimeError, match="Controlled injected backfill failure"
            ):
                run_migration(engine)
        finally:
            sa.event.remove(engine, "before_cursor_execute", inject_backfill_failure)

        # 5. Verify the failure occurred after dropping the UPDATE trigger
        assert update_trigger_was_dropped_during_backfill is True

        # 6. Verify that the migration transaction rolled back:
        # Existing record remains intact and actor was NOT updated
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT email, actor, details FROM auth_audit_logs WHERE email='test@user.com';"
                )
            ).first()
            assert row is not None
            assert row[0] == "test@user.com"
            assert row[1] is None  # rolled back: remains NULL
            assert row[2] == "original_details"

            # 7. Verify both append-only triggers remain installed after rollback
            triggers_after = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert "trg_prevent_audit_log_update" in triggers_after
            assert "trg_prevent_audit_log_delete" in triggers_after

            # 8. Verify direct SQL UPDATE and DELETE are still rejected after rollback
            with pytest.raises(
                SQLAlchemyError,
                match="auth_audit_logs is append-only: updates are prohibited",
            ):
                conn.execute(
                    text(
                        "UPDATE auth_audit_logs SET details = 'tampered' WHERE email = 'test@user.com';"
                    )
                )

            with pytest.raises(
                SQLAlchemyError,
                match="auth_audit_logs is append-only: deletes are prohibited",
            ):
                conn.execute(
                    text("DELETE FROM auth_audit_logs WHERE email = 'test@user.com';")
                )
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 5. Preservation of existing SQLite triggers after rollback
# ---------------------------------------------------------------------------
def test_preservation_of_existing_triggers_after_rollback():
    """Verify that custom pre-existing triggers on auth_audit_logs are preserved
    if run_migration() encounters an error during execution.
    """
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        # Pre-install a custom trigger
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TRIGGER trg_custom_audit_check
                    BEFORE INSERT ON auth_audit_logs
                    BEGIN
                        SELECT 1;
                    END;
                    """
                )
            )

        # Inject failure during column alteration inside real run_migration()
        def inject_alter_failure(
            conn, cursor, statement, parameters, context, executemany
        ):
            if "ALTER TABLE auth_audit_logs ADD COLUMN actor" in statement:
                raise RuntimeError("Controlled failure during schema migration")

        sa.event.listen(engine, "before_cursor_execute", inject_alter_failure)
        try:
            with pytest.raises(
                RuntimeError, match="Controlled failure during schema migration"
            ):
                run_migration(engine)
        finally:
            sa.event.remove(engine, "before_cursor_execute", inject_alter_failure)

        # Verify custom trigger is preserved
        with engine.connect() as conn:
            triggers = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert "trg_custom_audit_check" in triggers

        # Verify no columns were added
        insp = sa.inspect(engine)
        cols = {c["name"] for c in insp.get_columns("auth_audit_logs")}
        assert "actor" not in cols
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 6. SQLite UPDATE and DELETE rejection
# ---------------------------------------------------------------------------
def test_sqlite_update_and_delete_rejection():
    """Verify SQLite triggers prevent any direct SQL UPDATE or DELETE on auth_audit_logs."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        run_migration(engine)

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO auth_audit_logs (event_type, email, outcome) "
                    "VALUES ('LOGIN_SUCCESS', 'user@company.com', 'SUCCESS');"
                )
            )

        # Verify UPDATE is rejected
        with pytest.raises(
            SQLAlchemyError,
            match="auth_audit_logs is append-only: updates are prohibited",
        ):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE auth_audit_logs SET details = 'tampered' WHERE email = 'user@company.com';"
                    )
                )

        # Verify DELETE is rejected
        with pytest.raises(
            SQLAlchemyError,
            match="auth_audit_logs is append-only: deletes are prohibited",
        ):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "DELETE FROM auth_audit_logs WHERE email = 'user@company.com';"
                    )
                )
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 7. PostgreSQL UPDATE, DELETE, and TRUNCATE SQL generation & advisory lock
# ---------------------------------------------------------------------------
def test_postgresql_migration_sql_generation_and_mock_execution():
    """Verify PostgreSQL migration SQL statement generation and sequence via mock engine:
    - Transaction-level advisory lock (pg_advisory_xact_lock)
    - Table-level write lock (LOCK TABLE auth_audit_logs IN SHARE ROW EXCLUSIVE MODE)
    - Re-inspection inside the lock
    - Idempotent column additions
    - Idempotent index definitions
    - Row-level BEFORE UPDATE OR DELETE trigger (trg_protect_auth_audit_logs)
    - Statement-level BEFORE TRUNCATE trigger (trg_protect_auth_audit_logs_truncate)

    LIMITATION NOTICE: This unit test verifies PostgreSQL dialect SQL statement
    generation and ordering via mock engine execution. Live integration testing
    against a running PostgreSQL server was not executed because the local Python
    environment lacks PostgreSQL DBAPI drivers (psycopg2/asyncpg). Live trigger
    enforcement and transactional rollback are verified against SQLite.
    """
    executed_statements = []

    class MockConnection:
        def execute(self, statement, parameters=None):
            sql = str(statement).strip()
            executed_statements.append(sql)

            class MockResult:
                def fetchall(self):
                    return []

                def scalar(self):
                    return None

                @property
                def rowcount(self):
                    return 0

            return MockResult()

    class MockBeginContext:
        def __enter__(self):
            return MockConnection()

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

    class MockDialect:
        name = "postgresql"

    class MockEngine:
        dialect = MockDialect()

        def begin(self):
            return MockBeginContext()

    mock_engine = MockEngine()

    mock_inspector = Mock()
    mock_inspector.has_table.return_value = True
    mock_inspector.get_columns.return_value = [{"name": "id"}, {"name": "email"}]
    mock_inspector.get_indexes.return_value = []

    original_inspect = sa.inspect

    def custom_inspect(target):
        if target is mock_engine or isinstance(target, MockConnection):
            return mock_inspector
        return original_inspect(target)

    import scripts.migrate_auth_audit_logs as mig_mod

    mig_mod.sa.inspect = custom_inspect
    try:
        summary = run_migration(mock_engine)
        assert summary["columns_added"] == 4
        assert summary["indices_created"] == 2
        assert summary["triggers_installed"] == 2

        # 1. Advisory Lock verification
        lock_sql = f"SELECT pg_advisory_xact_lock({AUTH_AUDIT_LOGS_PG_LOCK_KEY});"
        assert lock_sql in executed_statements
        assert executed_statements[0] == lock_sql

        # 2. Table-level write lock verification (SHARE ROW EXCLUSIVE blocks concurrent writes/DELETEs)
        table_lock_sql = "LOCK TABLE auth_audit_logs IN SHARE ROW EXCLUSIVE MODE;"
        assert table_lock_sql in executed_statements
        assert executed_statements[1] == table_lock_sql

        # 3. Row-level update/delete trigger
        assert any(
            "CREATE TRIGGER trg_protect_auth_audit_logs" in s
            and "BEFORE UPDATE OR DELETE" in s
            for s in executed_statements
        )

        # 4. Statement-level TRUNCATE trigger
        assert any(
            "CREATE TRIGGER trg_protect_auth_audit_logs_truncate" in s
            and "BEFORE TRUNCATE" in s
            for s in executed_statements
        )
    finally:
        mig_mod.sa.inspect = original_inspect


# ---------------------------------------------------------------------------
# 8. Two concurrent migration executions
# ---------------------------------------------------------------------------
def test_concurrent_migration_executions():
    """Verify that two concurrent threads running run_migration on SQLite complete safely."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)

    errors = []
    summaries = []

    def run_worker():
        try:
            res = run_migration(engine)
            summaries.append(res)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    try:
        t1 = threading.Thread(target=run_worker)
        t2 = threading.Thread(target=run_worker)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Both should complete without unhandled race exceptions
        assert len(errors) == 0
        assert len(summaries) == 2

        # Exactly one thread adds columns and triggers; the second sees them already present
        total_cols = sum(s["columns_added"] for s in summaries)
        total_triggers = sum(s["triggers_installed"] for s in summaries)
        assert total_cols == 4
        assert total_triggers == 2

        insp = sa.inspect(engine)
        cols = {c["name"] for c in insp.get_columns("auth_audit_logs")}
        assert {"actor", "target", "outcome", "user_agent"}.issubset(cols)
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 9. Existing audit records remain intact
# ---------------------------------------------------------------------------
def test_existing_audit_records_remain_intact():
    """Verify existing rows are preserved and actor is backfilled from email."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO auth_audit_logs (event_type, email, details) VALUES "
                    "('LOGIN_SUCCESS', 'alice@company.com', '{\"browser\": \"chrome\"}'), "
                    "('LOGIN_FAILURE', 'bob@company.com', '{\"browser\": \"firefox\"}');"
                )
            )

        summary = run_migration(engine)
        assert summary["rows_backfilled"] == 2

        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT email, actor, details FROM auth_audit_logs ORDER BY id;")
            ).fetchall()
            assert len(rows) == 2
            assert rows[0][0] == "alice@company.com"
            assert rows[0][1] == "alice@company.com"
            assert rows[0][2] == '{"browser": "chrome"}'
            assert rows[1][0] == "bob@company.com"
            assert rows[1][1] == "bob@company.com"
            assert rows[1][2] == '{"browser": "firefox"}'
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 10. Normal audit log insertion still works
# ---------------------------------------------------------------------------
def test_normal_audit_log_insertion_still_works():
    """Verify INSERT succeeds after triggers are installed."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        run_migration(engine)

        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO auth_audit_logs
                    (event_type, actor, target, outcome, email, user_agent, details)
                    VALUES
                    ('TOKEN_REFRESH', 'alice@company.com', 'alice@company.com', 'SUCCESS',
                     'alice@company.com', 'Mozilla/5.0', '{\"session\": 123}');
                    """
                )
            )

        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT event_type, actor, outcome FROM auth_audit_logs WHERE actor='alice@company.com';"
                )
            ).first()
            assert row is not None
            assert row[0] == "TOKEN_REFRESH"
            assert row[1] == "alice@company.com"
            assert row[2] == "SUCCESS"
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------------------
# 11. Regression: PostgreSQL pg_catalog trigger detection & repeated runs
# ---------------------------------------------------------------------------
def test_postgresql_pg_catalog_trigger_detection_and_repeated_execution():
    """Regression test for PostgreSQL 16 trigger detection via pg_catalog.pg_trigger.

    Verifies that BOTH trg_protect_auth_audit_logs (BEFORE UPDATE OR DELETE) and
    trg_protect_auth_audit_logs_truncate (BEFORE TRUNCATE) are detected via pg_trigger
    joined to pg_class and pg_namespace using to_regclass('auth_audit_logs') with
    internal triggers excluded, so repeated executions never attempt duplicate CREATE
    TRIGGER statements (including during legacy backfill).
    """
    state = {
        "columns": [{"name": "id"}, {"name": "email"}],
        "indexes": [],
        "triggers": set(),
        "needs_backfill": False,
    }
    run_statements: list[str] = []

    class StatefulPGConnection:
        def execute(self, statement, parameters=None):
            sql = str(statement).strip()
            run_statements.append(sql)

            class StatefulResult:
                def __init__(self, rows=None, scalar_val=None, rc=0):
                    self._rows = rows or []
                    self._scalar = scalar_val
                    self._rc = rc

                def fetchall(self):
                    return self._rows

                def scalar(self):
                    return self._scalar

                @property
                def rowcount(self):
                    return self._rc

            assert "information_schema.triggers" not in sql

            if "FROM pg_catalog.pg_trigger" in sql:
                assert "pg_catalog.pg_class" in sql
                assert "pg_catalog.pg_namespace" in sql
                assert "to_regclass('auth_audit_logs')" in sql
                assert "NOT t.tgisinternal" in sql
                # Return non-internal triggers currently installed on auth_audit_logs
                return StatefulResult(
                    rows=[(name,) for name in sorted(state["triggers"])]
                )

            if sql.startswith("ALTER TABLE auth_audit_logs ADD COLUMN"):
                col_name = sql.split("ADD COLUMN ")[1].split()[0]
                state["columns"].append({"name": col_name})
                return StatefulResult()

            if "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_actor" in sql:
                state["indexes"].append(
                    {"name": "ix_auth_audit_logs_actor", "column_names": ["actor"]}
                )
                return StatefulResult()

            if "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_target" in sql:
                state["indexes"].append(
                    {"name": "ix_auth_audit_logs_target", "column_names": ["target"]}
                )
                return StatefulResult()

            if "WHERE actor IS NULL AND email IS NOT NULL LIMIT 1" in sql:
                return StatefulResult(scalar_val=1 if state["needs_backfill"] else None)

            if (
                "DROP TRIGGER IF EXISTS trg_protect_auth_audit_logs ON auth_audit_logs"
                in sql
            ):
                state["triggers"].discard("trg_protect_auth_audit_logs")
                return StatefulResult()

            if sql.startswith("UPDATE auth_audit_logs SET actor = email"):
                if "trg_protect_auth_audit_logs" in state["triggers"]:
                    raise RuntimeError(
                        "Update attempted while protection trigger present"
                    )
                state["needs_backfill"] = False
                return StatefulResult(rc=2)

            if "CREATE TRIGGER trg_protect_auth_audit_logs_truncate" in sql:
                if "trg_protect_auth_audit_logs_truncate" in state["triggers"]:
                    raise RuntimeError(
                        'trigger "trg_protect_auth_audit_logs_truncate" already exists'
                    )
                state["triggers"].add("trg_protect_auth_audit_logs_truncate")
                return StatefulResult()

            if "CREATE TRIGGER trg_protect_auth_audit_logs" in sql:
                if "trg_protect_auth_audit_logs" in state["triggers"]:
                    raise RuntimeError(
                        'trigger "trg_protect_auth_audit_logs" already exists'
                    )
                state["triggers"].add("trg_protect_auth_audit_logs")
                return StatefulResult()

            return StatefulResult()

    class StatefulBeginContext:
        def __enter__(self):
            return StatefulPGConnection()

        def __exit__(self, exc_type, exc_val, exc_tb):
            pass

    class StatefulPGDialect:
        name = "postgresql"

    class StatefulPGEngine:
        dialect = StatefulPGDialect()

        def begin(self):
            return StatefulBeginContext()

    mock_engine = StatefulPGEngine()

    mock_inspector = Mock()
    mock_inspector.has_table.return_value = True
    mock_inspector.get_columns.side_effect = lambda _tbl: list(state["columns"])
    mock_inspector.get_indexes.side_effect = lambda _tbl: list(state["indexes"])

    original_inspect = sa.inspect

    def custom_inspect(target):
        if target is mock_engine or isinstance(target, StatefulPGConnection):
            return mock_inspector
        return original_inspect(target)

    import scripts.migrate_auth_audit_logs as mig_mod

    mig_mod.sa.inspect = custom_inspect
    try:
        # Run 1: initial migration installs columns, indexes, and BOTH triggers
        first = run_migration(mock_engine)
        assert first == {
            "columns_added": 4,
            "indices_created": 2,
            "triggers_installed": 2,
            "rows_backfilled": 0,
        }
        assert state["triggers"] == {
            "trg_protect_auth_audit_logs",
            "trg_protect_auth_audit_logs_truncate",
        }

        # Run 2: repeated execution sees BOTH triggers and skips CREATE TRIGGER cleanly
        run_statements.clear()
        second = run_migration(mock_engine)
        assert second == {
            "columns_added": 0,
            "indices_created": 0,
            "triggers_installed": 0,
            "rows_backfilled": 0,
        }
        assert not any("CREATE TRIGGER" in s for s in run_statements)

        # Run 3: legacy backfill only drops/recreates UPDATE/DELETE trigger, not TRUNCATE
        state["needs_backfill"] = True
        run_statements.clear()
        third = run_migration(mock_engine)
        assert third == {
            "columns_added": 0,
            "indices_created": 0,
            "triggers_installed": 1,
            "rows_backfilled": 2,
        }
        assert not any(
            "CREATE TRIGGER trg_protect_auth_audit_logs_truncate" in s
            for s in run_statements
        )
        assert state["triggers"] == {
            "trg_protect_auth_audit_logs",
            "trg_protect_auth_audit_logs_truncate",
        }
    finally:
        mig_mod.sa.inspect = original_inspect


def test_sqlite_repeated_migration_preserves_both_triggers_and_records():
    """Verify repeated SQLite migrations preserve both triggers without recreation."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = _create_baseline_sqlite_db(path)
    try:
        first = run_migration(engine)
        assert first["triggers_installed"] == 2

        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO auth_audit_logs "
                    "(event_type, actor, target, outcome, email) "
                    "VALUES ('LOGIN_SUCCESS', 'u@company.com', 'u@company.com', 'SUCCESS', 'u@company.com');"
                )
            )

        second = run_migration(engine)
        assert second == {
            "columns_added": 0,
            "indices_created": 0,
            "triggers_installed": 0,
            "rows_backfilled": 0,
        }

        with engine.connect() as conn:
            triggers = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'trigger' AND tbl_name = 'auth_audit_logs';"
                    )
                ).fetchall()
            }
            assert triggers == {
                "trg_prevent_audit_log_update",
                "trg_prevent_audit_log_delete",
            }
    finally:
        engine.dispose()
        if os.path.exists(path):
            os.remove(path)
