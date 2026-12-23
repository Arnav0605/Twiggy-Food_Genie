import os
import tempfile

# Must be set before the app is imported.
# TEST_DATABASE_URL runs the suite on an EMPTY Postgres database; default is a temp SQLite file.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"

import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
