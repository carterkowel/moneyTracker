"""
Test setup, run before any test module is imported:

- src/ goes on the import path, as when running `python src/app.py`;
- the app runs in normal (prod) mode with its data in a temporary folder, so
  tests never read or change your own data, even if your .env says otherwise.
"""
import os
import shutil
import sys
import tempfile

import pytest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
SESSION_DATA = tempfile.mkdtemp(prefix="moneytracker-tests-")

os.environ["MONEYTRACKER_MODE"] = "prod"
os.environ["MONEYTRACKER_DATA_DIR"] = SESSION_DATA
sys.path.insert(0, SRC)

from config import settings  # noqa: E402
from core import db  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(SESSION_DATA, ignore_errors=True)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """A new, empty database in a temporary folder, used by everything the test calls."""
    monkeypatch.setattr(settings, "PERSONAL_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "moneytracker.db"))
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path / "backups"))
    db.init_db()
    return tmp_path


@pytest.fixture(scope="session")
def dash_app():
    import app as app_module  # src/app.py; importing it registers every page and callback
    return app_module.app


@pytest.fixture
def client(dash_app, data_dir):
    """Calls the app's callbacks like the browser does, against an empty database."""
    from support import DashClient
    return DashClient(dash_app.server.test_client())
