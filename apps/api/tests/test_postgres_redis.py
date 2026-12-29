"""Real service interoperability; CI supplies disposable PostgreSQL and Redis."""
import os
import subprocess
import sys
from pathlib import Path
import pytest
from sqlalchemy import select, text
from farewander.cache import SearchCache
from farewander.models import Search
from farewander.storage import User, make_database


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="Disposable PostgreSQL not configured")
def test_postgres_migration_persistence_and_redis(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, cwd=Path(__file__).parents[1])
    subprocess.run([sys.executable, "-m", "alembic", "check"], check=True, cwd=Path(__file__).parents[1])
    engine, sessions = make_database(url)
    with sessions() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0011"
        task_columns = {
            row.column_name: row.character_maximum_length
            for row in db.execute(
                text(
                    "SELECT column_name, character_maximum_length "
                    "FROM information_schema.columns "
                    "WHERE table_name = 'scan_tasks'"
                )
            )
        }
        assert task_columns["state"] == 32
        assert task_columns["last_failure_code"] == 64
        assert "provider_diagnostic" in task_columns
        user = User(id="integration", username="integration", password="not-a-real-password")
        db.add(user)
        db.commit()
    with sessions() as db:
        user = db.scalar(select(User).where(User.id == "integration"))
        assert user.username == "integration"
        db.delete(user)
        db.commit()
    engine.dispose()
    cache = SearchCache(os.environ["TEST_REDIS_URL"])
    key = cache.key(Search(party=9))
    cache.put(key, {"demo": True})
    assert SearchCache(os.environ["TEST_REDIS_URL"]).get(key) == {"demo": True}
    cache.redis.delete(key)
