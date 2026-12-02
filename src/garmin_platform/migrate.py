"""Apply numbered SQL migrations once."""

from __future__ import annotations

from pathlib import Path

from psycopg import Connection


def apply_migrations(conn: Connection, migrations_dir: Path) -> list[str]:
    """Apply each unapplied `.sql` file in order. A second call applies nothing."""
    applied_now: list[str] = []
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        cur.execute("SELECT version FROM schema_migrations")
        applied = {row[0] for row in cur.fetchall()}
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name in applied:
                continue
            for statement in split_sql(path.read_text()):
                cur.execute(statement)
            cur.execute(
                "INSERT INTO schema_migrations (version) VALUES (%s)",
                (path.name,),
            )
            applied_now.append(path.name)
    conn.commit()
    return applied_now


def split_sql(script: str) -> list[str]:
    """Split a migration on trailing semicolons. Comments and strings stay simple."""
    statements: list[str] = []
    current: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(current).strip().rstrip(";").strip()
            if statement:
                statements.append(statement)
            current = []
    tail = "\n".join(current).strip().rstrip(";").strip()
    if tail:
        statements.append(tail)
    return statements
