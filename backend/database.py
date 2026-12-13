from pathlib import Path
import asyncpg
from backend.config import settings

pool: asyncpg.Pool | None = None

async def connect():
    global pool
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=4)
    await pool.execute(Path(__file__).with_name("schema.sql").read_text())

async def set_status(issue_id, status):
    await pool.execute("UPDATE issues SET status=$2, updated_at=now() WHERE id=$1", issue_id, status)
