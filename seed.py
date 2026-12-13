import subprocess
import sys
from pathlib import Path
from backend.config import SANDBOX, settings

try:
    import psycopg as pg
except ImportError:
    import psycopg2 as pg


def reset_database() -> None:
    with pg.connect(settings.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public'
            """)
            existing = {row[0] for row in cur.fetchall()}

            targets = [
                t for t in (
                    "audit_logs",
                    "audit_log",
                    "issues",
                    "checkpoint_writes",
                    "checkpoint_blobs",
                    "checkpoints",
                )
                if t in existing
            ]
            if targets:
                cur.execute(
                    f"TRUNCATE TABLE {', '.join(targets)} RESTART IDENTITY CASCADE;"
                )
        conn.commit()
    print(f"[1/3] Database cleared: {', '.join(targets)}")


def reset_sandbox() -> None:
    subprocess.run(
        ["git", "checkout", "--", "sandbox_repo/"],
        check=False,
        capture_output=True,
        text=True,
    )
    tests_dir = Path(SANDBOX) / "tests"
    removed = 0
    if tests_dir.is_dir():
        for pattern in ("test_regression_*.py", "test_tmp_*.py", "tmp_test_*.py"):
            for f in tests_dir.glob(pattern):
                f.unlink(missing_ok=True)
                removed += 1
    print(f"[2/3] Sandbox restored (removed {removed} generated test file(s))")


def rebuild_index() -> None:
    res = subprocess.run(
        [sys.executable, "-m", "retrieval.indexer"],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        print("[3/3] FAISS index rebuilt successfully")
    else:
        print("[3/3] Indexer skipped/warning:", res.stderr.strip())


if __name__ == "__main__":
    reset_database()
    reset_sandbox()
    rebuild_index()
    print("Done! PR-Pilot is back to a clean demo state.")