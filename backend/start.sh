#!/bin/sh
set -e

# Terminate stale connections from previous deployments so DDL migrations can
# acquire their locks without waiting forever.
python - <<'PYEOF'
import os, sys

url = os.environ.get("DATABASE_URL", "")
if url and "postgresql" in url:
    try:
        import psycopg2
        conn = psycopg2.connect(url)
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute("""
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = current_database()
              AND pid != pg_backend_pid()
              AND state != 'active'
        """)
        print(f"Terminated {cur.rowcount} stale DB connection(s)")
        conn.close()
    except Exception as exc:
        print(f"Warning: could not terminate stale connections: {exc}", file=sys.stderr)
PYEOF

# Run migrations; retry on transient failures (DB not ready, lock timeout, etc.)
until alembic upgrade head; do
    echo "Migration failed, retrying in 5s..."
    sleep 5
done

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
