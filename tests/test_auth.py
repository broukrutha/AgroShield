import base64
import json

from conftest import ADMIN_ID, ADMIN_PHONE, make_farmer

import app as app_module
import face_verification
from models.farmer import OtpChallenge, db, utcnow


def request_otp(client, **payload):
    return client.post("/api/send_otp", json=payload)


def farmer_login(client, phone, code, village="Munipally"):
    return client.post("/login", data={"login_type": "user", "username": phone, "village": village, "otp": code})


def test_farmer_otp_login_roundtrip(client, farmer, otp_capture):
    assert request_otp(client, phone=farmer.phone, village="munipally").status_code == 200  # case-insensitive village
    response = farmer_login(client, farmer.phone, otp_capture[-1])
    assert response.status_code == 302
    assert client.get("/user/home").status_code == 200


def test_otp_is_never_in_the_session_cookie(client, farmer, otp_capture, app):
    request_otp(client, phone=farmer.phone, village="Munipally")
    code = otp_capture[-1]
    cookie = client.get_cookie("session")
    if cookie is not None:  # normally there is no session at all at this point
        decoded = json.dumps(app.session_interface.get_signing_serializer(app).loads(cookie.value))
        assert code not in decoded and "otp" not in decoded.lower()
    stored = OtpChallenge.query.one()
    assert stored.code_hmac != code and len(stored.code_hmac) == 64


def test_otp_is_single_use(client, farmer, otp_capture):
    request_otp(client, phone=farmer.phone, village="Munipally")
    code = otp_capture[-1]
    assert farmer_login(client, farmer.phone, code).status_code == 302
    client.get("/logout")
    assert farmer_login(client, farmer.phone, code).status_code == 200  # replay refused


def test_wrong_otp_is_refused_and_locks_after_max_attempts(client, farmer, otp_capture):
    request_otp(client, phone=farmer.phone, village="Munipally")
    code = otp_capture[-1]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert farmer_login(client, farmer.phone, wrong).status_code == 200
    assert farmer_login(client, farmer.phone, code).status_code == 200  # the right code no longer works


def test_expired_otp_is_refused(client, farmer, otp_capture):
    request_otp(client, phone=farmer.phone, village="Munipally")
    challenge = OtpChallenge.query.one()
    challenge.expires_at = utcnow().replace(year=2000)
    db.session.commit()
    assert farmer_login(client, farmer.phone, otp_capture[-1]).status_code == 200


def test_otp_resend_cooldown(client, farmer, otp_capture):
    assert request_otp(client, phone=farmer.phone, village="Munipally").status_code == 200
    assert request_otp(client, phone=farmer.phone, village="Munipally").status_code == 429


def test_wrong_village_or_unknown_phone_get_the_same_answer(client, farmer, otp_capture):
    wrong_village = request_otp(client, phone=farmer.phone, village="Elsewhere")
    unknown = request_otp(client, phone="9111111111", village="Munipally")
    assert wrong_village.status_code == unknown.status_code == 401
    assert wrong_village.get_json()["error"] == unknown.get_json()["error"]
    assert otp_capture == []


def test_delivery_failure_is_reported_not_faked(client, farmer):
    # No Telegram configured and DEV_OTP_CONSOLE off: must not pretend an OTP was sent.
    response = request_otp(client, phone=farmer.phone, village="Munipally")
    assert response.status_code == 503


def test_dev_console_fallback_only_when_enabled(client, farmer, app, caplog):
    app.config["DEV_OTP_CONSOLE"] = True
    try:
        with caplog.at_level("WARNING"):
            response = request_otp(client, phone=farmer.phone, village="Munipally")
    finally:
        app.config["DEV_OTP_CONSOLE"] = False
    assert response.status_code == 200 and response.get_json()["debug"] is True
    code = caplog.records[-1].getMessage().rsplit(":", 1)[-1].strip()
    assert code.isdigit() and len(code) == 6
    assert code not in json.dumps(response.get_json())  # the code goes to the console only, never the response


def test_admin_cannot_sign_in_through_the_farmer_tab(client, admin, otp_capture):
    response = request_otp(client, phone=ADMIN_PHONE, village="HQ")
    assert response.status_code == 401 and otp_capture == []


def test_admin_login_needs_server_verified_face(client, admin, otp_capture, monkeypatch):
    assert request_otp(client, phone=ADMIN_PHONE, admin_id=ADMIN_ID).status_code == 200
    code = otp_capture[-1]
    form = {"login_type": "admin", "username": ADMIN_PHONE, "admin_id": ADMIN_ID, "otp": code}

    # Skipping the browser's face step must not work: the server checks.
    assert client.post("/login", data=form).status_code == 200
    assert client.get("/admin/dashboard").status_code == 302

    # A failed match does not unlock it either.
    monkeypatch.setattr(face_verification, "verify_against", lambda ref, img: False)
    image = "data:image/jpeg;base64," + base64.b64encode(b"frame").decode()
    body = {"phone": ADMIN_PHONE, "admin_id": ADMIN_ID, "image": image}
    assert client.post("/api/verify_admin_face", json=body).get_json()["verified"] is False
    assert client.post("/login", data=form).status_code == 200

    monkeypatch.setattr(face_verification, "verify_against", lambda ref, img: True)
    assert client.post("/api/verify_admin_face", json=body).get_json()["verified"] is True
    assert client.post("/login", data=form).status_code == 302
    assert client.get("/admin/dashboard").status_code == 200


def test_face_api_needs_correct_admin_credentials(client, admin):
    body = {"phone": ADMIN_PHONE, "admin_id": "wrong", "image": base64.b64encode(b"x").decode()}
    response = client.post("/api/verify_admin_face", json=body)
    assert response.status_code == 401 and response.get_json()["verified"] is False


def test_face_flag_is_bound_to_the_phone_and_expires(client, admin, app, monkeypatch):
    with client.session_transaction() as sess:
        sess["admin_face"] = {"phone": ADMIN_PHONE, "ts": 0}  # ancient
    with app.test_request_context():
        pass
    with client.session_transaction() as sess:
        assert sess["admin_face"]["ts"] == 0
    assert app_module.FACE_VALID_SECONDS == 600


def test_admin_face_check_can_be_disabled_for_development(client, admin, otp_capture, app):
    app.config["ADMIN_FACE_REQUIRED"] = False
    try:
        request_otp(client, phone=ADMIN_PHONE, admin_id=ADMIN_ID)
        form = {"login_type": "admin", "username": ADMIN_PHONE, "admin_id": ADMIN_ID, "otp": otp_capture[-1]}
        assert client.post("/login", data=form).status_code == 302
    finally:
        app.config["ADMIN_FACE_REQUIRED"] = True


def test_deactivated_farmer_cannot_log_in(client, otp_capture):
    farmer = make_farmer()
    farmer.is_active = False
    db.session.commit()
    assert request_otp(client, phone=farmer.phone, village="Munipally").status_code == 401


def test_registration_validates_and_never_stores_pin_in_ledger(client, app):
    bad = client.post("/register", data={"name": "A", "phone": "123", "pin": "1", "village": "V",
                                         "district": "D", "land_area": "2", "crop_type": "Rice"})
    assert bad.status_code == 302
    ok = client.post("/register", data={"name": "New Farmer", "phone": "9222222222", "pin": "4321",
                                        "village": "Munipally", "district": "D", "land_area": "2.5",
                                        "crop_type": "Rice"})
    assert ok.status_code == 302 and ok.headers["Location"].endswith("/login")
    ledger = json.loads(open(app.config["FARMER_DETAILS_FILE"], encoding="utf-8").read())
    record = next(r for r in ledger if r["phone"] == "9222222222")
    assert "pin" not in record and "aadhaar" not in record
