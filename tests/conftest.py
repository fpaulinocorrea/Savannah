"""Every test runs against a scratch database and local stand-ins (tests/fakes/server.py) for Hospitable,
Stripe, Resend and Google. The real Savannah, its data and every outside service are never touched."""

import os
import socket
import tempfile
import threading
import time

import pytest

_port = None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_fakes() -> int:
    import uvicorn

    from tests.fakes.server import app as fake_app
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(fake_app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return port
        time.sleep(0.05)
    raise RuntimeError("the stand-in services didn't start")


# Set everything up before Savannah is imported: its settings are read at import time.
_port = _start_fakes()
FAKE = f"http://127.0.0.1:{_port}"
os.environ.update({
    "SAVANNAH_DATA": tempfile.mkdtemp(prefix="savannah-test-"),
    "SAVANNAH_TEST": "1",
    "HOSPITABLE_BASE_URL": f"{FAKE}/v2",
    "STRIPE_API_BASE": f"{FAKE}/v1",
    "RESEND_API_URL": f"{FAKE}/emails",
    "GOOGLE_AUTH_URL": f"{FAKE}/google/auth",
    "GOOGLE_TOKEN_URL": f"{FAKE}/google/token",
    "GOOGLE_JWKS_URL": f"{FAKE}/google/certs",
})

from tests.fakes import server as fakes  # noqa: E402

from tests import helpers  # noqa: E402,F401


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from server.app import app
    from tests.helpers import seed
    with TestClient(app, base_url="http://testserver", headers={"Origin": "http://testserver"}) as c:
        seed()
        yield c


@pytest.fixture(autouse=True)
def clean(client):
    """Each test starts with no guests, no bookings, no rate-limit history and fresh stand-ins."""
    from tests.helpers import wipe
    wipe()
    fakes.reset()
    yield


@pytest.fixture
def fake():
    return fakes.S
