import tempfile
from pathlib import Path

import pytest

from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient


@pytest.fixture
def db_url():
    with tempfile.TemporaryDirectory(prefix="imperial-stage1-") as directory:
        yield f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"


@pytest.fixture
def client(db_url):
    app = create_app(db_url)
    try:
        yield SyncASGIClient(app)
    finally:
        app.state.database.dispose()