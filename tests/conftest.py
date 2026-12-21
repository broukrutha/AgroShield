"""Test harness: a throwaway data directory, a fresh database per test, no network."""
import io
import os
import sys
import tempfile
from pathlib import Path

import pytest
from flask import g

_DATA_DIR = tempfile.mkdtemp(prefix="agroshield-tests-")
os.environ["AGROSHIELD_DATA_DIR"] = _DATA_DIR
os.environ["SECRET_KEY"] = "test-secret-key"
for _name in ("TELEGRAM_BOT_TOKEN", "ADMIN_CHAT_ID", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN",
              "CENTRAL_HUB_PIN", "CENTRAL_HUB_PASSWORD", "VOICE_API_KEY", "DEV_OTP_CONSOLE",
              "GEMINI_API_KEY", "MAIL_USERNAME", "MAIL_PASSWORD", "DATABASE_URL"):
    os.environ.pop(_name, None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from werkzeug.security import generate_password_hash  # noqa: E402

import app as app_module  # noqa: E402
import whatsapp_bot  # noqa: E402
from models.booking import Booking  # noqa: E402,F401
from models.farmer import Farmer, db  # noqa: E402
from models.stock import Stock  # noqa: E402
from security import limiter  # noqa: E402

# The `app` fixture keeps one app context open for the whole test so tests can use the database
# directly. Flask-Login caches current_user on flask.g, which would then stick across requests
# (and across different test clients). Production creates a new context per request, so mimic that.


@app_module.app.before_request
def _fresh_login_cache():
    g.pop("_login_user", None)  # must return None, or Flask treats it as the response

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64
ADMIN_PHONE, ADMIN_ID = "9000000000", "ADM-TEST-1"


@pytest.fixture()
def app():
    flask_app = app_module.app
    flask_app.config.update(TESTING=True)
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
        yield flask_app
        db.session.remove()
    limiter._hits.clear()
    whatsapp_bot._sessions.clear()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def otp_capture(monkeypatch):
    """Replace OTP delivery and return the list of codes that would have been sent."""
    sent = []

    def fake_deliver(phone, code, who):
        sent.append(code)
        return True, False

    monkeypatch.setattr(app_module, "deliver_otp", fake_deliver)
    return sent


def make_farmer(phone="9000000001", pin="123456", village="Munipally", crop="Rice", land=4.0,
                name="Test Farmer", role="farmer", eligible=None):
    from allocation import get_total_eligible
    farmer = Farmer(
        name=name, phone=phone, password_hash=generate_password_hash(pin, method="pbkdf2:sha256:1000"),
        village=village, district="Test District", land_area=land, crop_type=crop,
        eligible_bags=eligible if eligible is not None else get_total_eligible(land, crop), role=role)
    db.session.add(farmer)
    db.session.commit()
    return farmer


def make_stock(village="Munipally", crop="Rice", season="kharif", fert="Urea", qty=100, price=270.0):
    stock = Stock(village=village, crop_type=crop, season=season, pesticide_name=fert, total_bags=qty,
                  remaining_bags=qty, booked_bags=0, price_per_bag=price)
    db.session.add(stock)
    db.session.commit()
    return stock


def make_admin():
    import json
    admin = make_farmer(phone=ADMIN_PHONE, role="admin", village="HQ", crop="N/A", land=0.0, eligible=0,
                        name="Admin")
    with open(app_module.app.config["ADMIN_DETAILS_FILE"], "w", encoding="utf-8") as fh:
        json.dump({"phone": ADMIN_PHONE, "admin_id": ADMIN_ID, "name": "Admin"}, fh)
    return admin


def login_as(client, user):
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
        sess["_fresh"] = True


def png_upload(name="proof.png"):
    return (io.BytesIO(PNG_BYTES), name)


@pytest.fixture()
def farmer(app):
    return make_farmer()


@pytest.fixture()
def stock(app):
    return make_stock()


@pytest.fixture()
def admin(app):
    return make_admin()
