"""A throwaway Savannah for clicking through the guest portal in a browser, with every outside service
replaced by the local stand-ins (tests/fakes/server.py). Its database is a fresh temporary folder.

    uv run python -m tests.instance        → the website at http://127.0.0.1:8899/site/

It refuses to start if any service address isn't local, so it can never reach the real Hospitable,
Stripe, Resend or Google, or Savannah's own data.
"""

import os
import tempfile
import threading
import time

FAKE_PORT, PORT = 8898, 8899
FAKE = f"http://127.0.0.1:{FAKE_PORT}"
os.environ.update({
    "SAVANNAH_DATA": os.environ.get("PORTAL_TEST_DATA") or tempfile.mkdtemp(prefix="savannah-portal-"),
    "SAVANNAH_TEST": "1",
    "SAVANNAH_WEB_DIR": os.environ.get("PORTAL_TEST_WEB") or os.path.join(tempfile.gettempdir(), "savannah-portal-web"),
    "HOSPITABLE_BASE_URL": f"{FAKE}/v2", "STRIPE_API_BASE": f"{FAKE}/v1", "RESEND_API_URL": f"{FAKE}/emails",
    "GOOGLE_AUTH_URL": f"{FAKE}/google/auth", "GOOGLE_TOKEN_URL": f"{FAKE}/google/token", "GOOGLE_JWKS_URL": f"{FAKE}/google/certs",
})
for k in ("HOSPITABLE_BASE_URL", "STRIPE_API_BASE", "RESEND_API_URL", "GOOGLE_AUTH_URL", "GOOGLE_TOKEN_URL", "GOOGLE_JWKS_URL"):
    if not os.environ[k].startswith("http://127.0.0.1:"):
        raise SystemExit(f"{k} isn't local; refusing to start")
if os.path.realpath(os.environ["SAVANNAH_DATA"]).startswith(os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "data"))):
    raise SystemExit("refusing to use Savannah's real data folder")


def main():
    import uvicorn

    from tests.fakes.server import app as fake_app
    threading.Thread(target=lambda: uvicorn.run(fake_app, host="127.0.0.1", port=FAKE_PORT, log_level="warning"), daemon=True).start()
    time.sleep(0.5)
    from server.db import init_db
    init_db()
    from sqlmodel import Session

    from server.auth import save_password
    from server.db import engine, set_setting
    from tests.helpers import seed
    seed()
    with Session(engine) as db:
        set_setting(db, "owner_name", "Felipe")
        save_password(db, "test owner password")
    print(f"Guest portal test instance: http://127.0.0.1:{PORT}/site/  (data in {os.environ['SAVANNAH_DATA']})", flush=True)
    from server.app import app
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
