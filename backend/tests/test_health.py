from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from sqlalchemy.exc import SQLAlchemyError

import main

client = TestClient(main.app)


def test_real_dependencies():
    assert client.get("/api/v1/health/ready").json() == {"status": "ready"}


@pytest.mark.parametrize("target, error", [
    ("main.database_ready", SQLAlchemyError("private")),
    ("main.cache.ping", ConnectionError("private")),
])
def test_dependency_failure(target, error):
    with patch(target, side_effect=error):
        assert client.get("/api/v1/health/live").status_code == 200
        result = client.get("/api/v1/health/ready")
        assert result.status_code == 503
        assert result.json() == {"status": "unavailable"}


def test_runtime_role_cannot_bypass_isolation():
    from sqlalchemy import text

    with main.engine.connect() as connection:
        role = connection.execute(text(
            "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )).one()
        assert tuple(role) == ("aether_app", False, False)
