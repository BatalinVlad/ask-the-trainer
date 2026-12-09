"""Start the app lifespan once so pack rows and demo accounts exist."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session", autouse=True)
def app_lifespan():
    with TestClient(app) as client:
        yield client
