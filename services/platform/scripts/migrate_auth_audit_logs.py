"""Safe, idempotent migration to extend auth_audit_logs table with actor, target,
outcome, user_agent columns, and append-only database triggers.

Supports PostgreSQL and SQLite.
Safe to rerun multiple times.

Concurrency Protection:
    - PostgreSQL: Uses pg_advisory_xact_lock(406001) at the transaction level to serialize
      concurrent migration runs across multiple application instances. Acquires a
      SHARE ROW EXCLUSIVE table lock on auth_audit_logs to block concurrent application
      writes (including DELETE) while permitting concurrent reads (SELECT). Table schema
      and triggers are freshly inspected inside the lock.
    - SQLite: Uses BEGIN IMMEDIATE write transaction to serialize execution across
      concurrent processes and connections, preventing race conditions and deadlocks.

Append-Only Protection:
    - PostgreSQL: Creates a BEFORE UPDATE OR DELETE row-level trigger (trg_protect_auth_audit_logs)
      and a BEFORE TRUNCATE statement-level trigger (trg_protect_auth_audit_logs_truncate).
    - SQLite: Creates BEFORE UPDATE (trg_prevent_audit_log_update) and BEFORE DELETE
      (trg_prevent_audit_log_delete) triggers using RAISE(ABORT).
    - Triggers are preserved across idempotent reruns and only dropped/recreated if a legacy
      backfill update is actually required.

Usage:
    python scripts/migrate_auth_audit_logs.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure services/platform is on sys.path when script is run standalone
current_dir = Path(__file__).resolve().parent
platform_dir = current_dir.parent
if str(platform_dir) not in sys.path:
    sys.path.insert(0, str(platform_dir))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from app.database import engine as default_engine  # noqa: E402

# Unique 64-bit advisory lock key for PostgreSQL auth_audit_logs migration
AUTH_AUDIT_LOGS_PG_LOCK_KEY = 406001


def run_migration(engine: Engine | None = None) -> dict[str, int]:
    """Execute the auth_audit_logs schema extension and trigger migration against engine."""
    if engine is None:
        engine = default_engine

    dialect_name = engine.dialect.name
    if dialect_name not in ("sqlite", "postgresql"):
        raise RuntimeError(
            f"Unsupported database dialect: '{dialect_name}'. Only 'sqlite' and 'postgresql' are supported."
        )

    summary = {
        "columns_added": 0,
        "indices_created": 0,
        "triggers_installed": 0,
        "rows_backfilled": 0,
    }

    inspector = sa.inspect(engine)
    if not inspector.has_table("auth_audit_logs"):
        return summary

    if dialect_name == "postgresql":
        with engine.begin() as conn:
            # 1. Acquire transaction-level advisory lock to serialize concurrent migrations
            conn.execute(
                text(f"SELECT pg_advisory_xact_lock({AUTH_AUDIT_LOGS_PG_LOCK_KEY});")
            )

            # 2. Acquire table lock to block concurrent writes (INSERT, UPDATE, DELETE)
            # while permitting concurrent reads (SELECT). This ensures no application
            # DELETE operations can bypass append-only protection while triggers are
            # temporarily altered during backfill.
            conn.execute(
                text("LOCK TABLE auth_audit_logs IN SHARE ROW EXCLUSIVE MODE;")
            )

            # 3. Re-inspect schema inside the lock to guard against concurrent runs
            tx_inspector = sa.inspect(conn)
            tx_columns = {
                col["name"]: col for col in tx_inspector.get_columns("auth_audit_logs")
            }

            # 3. Add columns idempotently
            for col_name, col_ddl in [
                ("actor", "ALTER TABLE auth_audit_logs ADD COLUMN actor VARCHAR(255);"),
                (
                    "target",
                    "ALTER TABLE auth_audit_logs ADD COLUMN target VARCHAR(255);",
                ),
                (
                    "outcome",
                    "ALTER TABLE auth_audit_logs ADD COLUMN outcome VARCHAR(20) DEFAULT 'SUCCESS' NOT NULL;",
                ),
                (
                    "user_agent",
                    "ALTER TABLE auth_audit_logs ADD COLUMN user_agent VARCHAR(500);",
                ),
            ]:
                if col_name not in tx_columns:
                    conn.execute(text(col_ddl))
                    summary["columns_added"] += 1

            # 4. Validate indices: check whether actor and target are properly indexed
            existing_indexes = tx_inspector.get_indexes("auth_audit_logs")

            actor_idx = next(
                (
                    idx
                    for idx in existing_indexes
                    if idx.get("column_names") == ["actor"]
                ),
                None,
            )
            if not actor_idx:
                # If an index named ix_auth_audit_logs_actor exists with wrong columns, drop it
                if any(
                    idx["name"] == "ix_auth_audit_logs_actor"
                    for idx in existing_indexes
                ):
                    conn.execute(text("DROP INDEX IF EXISTS ix_auth_audit_logs_actor;"))
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_actor ON auth_audit_logs (actor);"
                    )
                )
                summary["indices_created"] += 1

            target_idx = next(
                (
                    idx
                    for idx in existing_indexes
                    if idx.get("column_names") == ["target"]
                ),
                None,
            )
            if not target_idx:
                # If an index named ix_auth_audit_logs_target exists with wrong columns, drop it
                if any(
                    idx["name"] == "ix_auth_audit_logs_target"
                    for idx in existing_indexes
                ):
                    conn.execute(
                        text("DROP INDEX IF EXISTS ix_auth_audit_logs_target;")
                    )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_target ON auth_audit_logs (target);"
                    )
                )
                summary["indices_created"] += 1

            # 5. Check existing PostgreSQL triggers via pg_catalog (information_schema.triggers
            # omits BEFORE TRUNCATE triggers in PostgreSQL).
            existing_pg_triggers = {
                row[0]
                for row in conn.execute(
                    text(
                        """
                        SELECT t.tgname
                        FROM pg_catalog.pg_trigger AS t
                        JOIN pg_catalog.pg_class AS c ON c.oid = t.tgrelid
                        JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
                        WHERE c.oid = to_regclass('auth_audit_logs')
                          AND NOT t.tgisinternal;
                        """
                    )
                ).fetchall()
            }

            # 6. Backfill actor from email for legacy rows where actor is NULL
            has_email = "email" in tx_columns
            needs_backfill = False
            if has_email:
                needs_backfill = (
                    conn.execute(
                        text(
                            "SELECT 1 FROM auth_audit_logs WHERE actor IS NULL AND email IS NOT NULL LIMIT 1;"
                        )
                    ).scalar()
                    is not None
                )

            if needs_backfill:
                # Temporarily drop UPDATE/DELETE trigger so backfill succeeds
                if "trg_protect_auth_audit_logs" in existing_pg_triggers:
                    conn.execute(
                        text(
                            "DROP TRIGGER IF EXISTS trg_protect_auth_audit_logs ON auth_audit_logs;"
                        )
                    )
                    existing_pg_triggers.discard("trg_protect_auth_audit_logs")
                result = conn.execute(
                    text(
                        "UPDATE auth_audit_logs SET actor = email WHERE actor IS NULL AND email IS NOT NULL;"
                    )
                )
                summary["rows_backfilled"] = result.rowcount or 0

            # 7. Install PostgreSQL append-only function and triggers idempotently
            conn.execute(
                text(
                    """
                    CREATE OR REPLACE FUNCTION prevent_auth_audit_logs_modification()
                    RETURNS TRIGGER AS $$
                    BEGIN
                        RAISE EXCEPTION 'auth_audit_logs is append-only: updates, deletes, and truncates are prohibited';
                    END;
                    $$ LANGUAGE plpgsql;
                    """
                )
            )

            if "trg_protect_auth_audit_logs" not in existing_pg_triggers:
                conn.execute(
                    text(
                        """
                        CREATE TRIGGER trg_protect_auth_audit_logs
                        BEFORE UPDATE OR DELETE ON auth_audit_logs
                        FOR EACH ROW EXECUTE FUNCTION prevent_auth_audit_logs_modification();
                        """
                    )
                )
                summary["triggers_installed"] += 1

            if "trg_protect_auth_audit_logs_truncate" not in existing_pg_triggers:
                conn.execute(
                    text(
                        """
                        CREATE TRIGGER trg_protect_auth_audit_logs_truncate
                        BEFORE TRUNCATE ON auth_audit_logs
                        FOR EACH STATEMENT EXECUTE FUNCTION prevent_auth_audit_logs_modification();
                        """
                    )
                )
                summary["triggers_installed"] += 1

    elif dialect_name == "sqlite":
        with engine.begin() as conn:
            # 1. Acquire immediate write transaction to serialize concurrent migrations
            conn.execute(text("BEGIN IMMEDIATE;"))

            # 2. Re-inspect schema inside the write lock
            tx_inspector = sa.inspect(conn)
            tx_columns = {
                col["name"]: col for col in tx_inspector.get_columns("auth_audit_logs")
            }

            # 3. Add columns idempotently
            for col_name, col_ddl in [
                ("actor", "ALTER TABLE auth_audit_logs ADD COLUMN actor VARCHAR(255);"),
                (
                    "target",
                    "ALTER TABLE auth_audit_logs ADD COLUMN target VARCHAR(255);",
                ),
                (
                    "outcome",
                    "ALTER TABLE auth_audit_logs ADD COLUMN outcome VARCHAR(20) DEFAULT 'SUCCESS' NOT NULL;",
                ),
                (
                    "user_agent",
                    "ALTER TABLE auth_audit_logs ADD COLUMN user_agent VARCHAR(500);",
                ),
            ]:
                if col_name not in tx_columns:
                    conn.execute(text(col_ddl))
                    summary["columns_added"] += 1

            # 4. Validate indices: check whether actor and target are properly indexed
            existing_indexes = tx_inspector.get_indexes("auth_audit_logs")

            actor_idx = next(
                (
                    idx
                    for idx in existing_indexes
                    if idx.get("column_names") == ["actor"]
                ),
                None,
            )
            if not actor_idx:
                # If an index named ix_auth_audit_logs_actor exists with wrong columns, drop it
                if any(
                    idx["name"] == "ix_auth_audit_logs_actor"
                    for idx in existing_indexes
                ):
                    conn.execute(text("DROP INDEX IF EXISTS ix_auth_audit_logs_actor;"))
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_actor ON auth_audit_logs (actor);"
                    )
                )
                summary["indices_created"] += 1

            target_idx = next(
                (
                    idx
                    for idx in existing_indexes
                    if idx.get("column_names") == ["target"]
                ),
                None,
            )
            if not target_idx:
                # If an index named ix_auth_audit_logs_target exists with wrong columns, drop it
                if any(
                    idx["name"] == "ix_auth_audit_logs_target"
                    for idx in existing_indexes
                ):
                    conn.execute(
                        text("DROP INDEX IF EXISTS ix_auth_audit_logs_target;")
                    )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_auth_audit_logs_target ON auth_audit_logs (target);"
                    )
                )
                summary["indices_created"] += 1

            # 5. Check existing SQLite triggers
            existing_sqlite_triggers = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'auth_audit_logs';"
                    )
                ).fetchall()
            }

            # 6. Backfill actor from email for legacy rows where actor is NULL
            has_email = "email" in tx_columns
            needs_backfill = False
            if has_email:
                needs_backfill = (
                    conn.execute(
                        text(
                            "SELECT 1 FROM auth_audit_logs WHERE actor IS NULL AND email IS NOT NULL LIMIT 1;"
                        )
                    ).scalar()
                    is not None
                )

            if needs_backfill:
                # Temporarily drop UPDATE trigger so backfill update succeeds
                if "trg_prevent_audit_log_update" in existing_sqlite_triggers:
                    conn.execute(
                        text("DROP TRIGGER IF EXISTS trg_prevent_audit_log_update;")
                    )
                    existing_sqlite_triggers.discard("trg_prevent_audit_log_update")
                result = conn.execute(
                    text(
                        "UPDATE auth_audit_logs SET actor = email WHERE actor IS NULL AND email IS NOT NULL;"
                    )
                )
                summary["rows_backfilled"] = result.rowcount or 0

            # 7. Install SQLite append-only triggers idempotently
            if "trg_prevent_audit_log_update" not in existing_sqlite_triggers:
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
                summary["triggers_installed"] += 1

            if "trg_prevent_audit_log_delete" not in existing_sqlite_triggers:
                conn.execute(
                    text(
                        """
                        CREATE TRIGGER trg_prevent_audit_log_delete
                        BEFORE DELETE ON auth_audit_logs
                        BEGIN
                            SELECT RAISE(ABORT, 'auth_audit_logs is append-only: deletes are prohibited');
                        END;
                        """
                    )
                )
                summary["triggers_installed"] += 1

    return summary


if __name__ == "__main__":
    res = run_migration()
    print(f"Migration completed: {res}")
