import pytest
from fastapi.testclient import TestClient
from farewander.main import create_app
from farewander.storage import Base


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("ADMIN_TOKEN", "test-admin-" + "a" * 32)
    app = create_app(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as client:
        yield client
    app.state.engine.dispose()
