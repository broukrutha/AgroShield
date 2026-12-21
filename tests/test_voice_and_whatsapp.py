import hashlib
import hmac
import json
import logging

from conftest import make_farmer, make_stock

import app as app_module
import whatsapp_bot
from models.booking import Booking

# --- voice API ----------------------------------------------------------------------------------------

def voice(client, **body):
    return client.post("/api/voice-booking", json=body)


def test_voice_booking_success_for_single_fertilizer(client, farmer, stock):
    response = voice(client, phone=farmer.phone, pin="123456", season="kharif", bags=2)
    assert response.status_code == 200 and response.get_json()["success"] is True
    booking = Booking.query.one()
    assert (booking.booking_method, booking.pesticide_name, booking.num_bags) == ("voice", "Urea", 2)


def test_voice_booking_accepts_vendor_style_keys(client, farmer, stock):
    response = client.post("/api/voice-booking", data={"Phone": farmer.phone, "PIN": "123456", "Bags": "1"})
    assert response.status_code == 200


def test_voice_booking_asks_which_fertilizer_instead_of_guessing(client, farmer, stock):
    make_stock(fert="DAP")
    response = voice(client, phone=farmer.phone, pin="123456", season="kharif", bags=1)
    assert response.status_code == 400 and "DAP" in response.get_json()["message"]
    assert Booking.query.count() == 0
    chosen = voice(client, phone=farmer.phone, pin="123456", season="kharif", bags=1, fertilizer="dap")
    assert chosen.status_code == 200 and Booking.query.one().pesticide_name == "DAP"


def test_voice_booking_authenticates_against_the_pin_hash(client, farmer, stock):
    bad = voice(client, phone=farmer.phone, pin="000000", bags=1)
    unknown = voice(client, phone="9888888888", pin="123456", bags=1)
    assert bad.status_code == unknown.status_code == 401
    assert bad.get_json()["message"] == unknown.get_json()["message"]  # no account enumeration
    assert Booking.query.count() == 0


def test_voice_booking_locks_out_pin_guessing(client, farmer, stock):
    codes = [voice(client, phone=farmer.phone, pin=f"00000{i}", bags=1).status_code for i in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]
    assert voice(client, phone=farmer.phone, pin="123456", bags=1).status_code == 429  # even the right PIN waits


def test_voice_booking_enforces_the_same_quota_as_the_web(client, farmer, stock):
    over = voice(client, phone=farmer.phone, pin="123456", bags=50)
    assert over.status_code == 403
    assert voice(client, phone=farmer.phone, pin="123456", bags=0).status_code == 400


def test_voice_connection_test_and_optional_api_key(client, farmer, stock, app):
    assert voice(client).status_code == 200  # vendor "Test API" button
    app.config["VOICE_API_KEY"] = "shared-secret"
    try:
        assert voice(client, phone=farmer.phone, pin="123456", bags=1).status_code == 401
        ok = client.post("/api/voice-booking", json={"phone": farmer.phone, "pin": "123456", "bags": 1},
                         headers={"X-API-Key": "shared-secret"})
        assert ok.status_code == 200
    finally:
        app.config["VOICE_API_KEY"] = ""


def test_voice_endpoint_does_not_write_a_request_debug_log(client, farmer, stock, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    voice(client, phone=farmer.phone, pin="123456", bags=1)
    assert not (tmp_path / "api_debug.log").exists()


# --- WhatsApp -----------------------------------------------------------------------------------------------

SECRET = "wa-app-secret"


def payload(sender, text):
    return {"entry": [{"changes": [{"value": {"messages": [{"from": sender, "text": {"body": text}}]}}]}]}


def signed_post(client, body, secret=SECRET, signature=None):
    raw = json.dumps(body).encode()
    sig = signature or "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post("/webhook", data=raw, content_type="application/json", headers={"X-Hub-Signature-256": sig})


def test_webhook_verification_handshake(client, app):
    app.config["WHATSAPP_VERIFY_TOKEN"] = "verify-me"
    try:
        ok = client.get("/webhook?hub.mode=subscribe&hub.verify_token=verify-me&hub.challenge=12345")
        assert ok.status_code == 200 and ok.data == b"12345"
        assert client.get("/webhook?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=1").status_code == 403
        app.config["WHATSAPP_VERIFY_TOKEN"] = ""
        assert client.get("/webhook?hub.mode=subscribe&hub.verify_token=&hub.challenge=1").status_code == 403
    finally:
        app.config["WHATSAPP_VERIFY_TOKEN"] = ""


def test_webhook_is_disabled_without_an_app_secret(client):
    assert signed_post(client, payload("91999", "hi")).status_code == 503


def test_webhook_rejects_unsigned_and_forged_requests(client, app, monkeypatch):
    sent = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: sent.append(text))
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        assert client.post("/webhook", json=payload("91999", "hi")).status_code == 403
        assert signed_post(client, payload("91999", "hi"), secret="wrong").status_code == 403
        assert signed_post(client, payload("91999", "hi"), signature="sha256=").status_code == 403
        assert sent == []
        assert signed_post(client, payload("91999", "hi")).status_code == 200
        assert len(sent) == 1
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""


def converse(client, sender, *messages):
    return [signed_post(client, payload(sender, m)).status_code for m in messages]


def test_full_whatsapp_booking_conversation(client, app, farmer, stock, monkeypatch):
    replies = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: replies.append(text))
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        converse(client, "91999", "Hi", "1", farmer.phone, "123456", "1", "1", "1", "2")
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    assert "Booking Confirmed" in replies[-1]
    booking = Booking.query.one()
    assert (booking.booking_method, booking.num_bags, booking.pesticide_name) == ("whatsapp", 2, "Urea")


def test_whatsapp_enforces_per_booking_cap(client, app, farmer, stock, monkeypatch):
    replies = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: replies.append(text))
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        converse(client, "91999", "hi", "1", farmer.phone, "123456", "1", "1", "1", "40")
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    assert Booking.query.count() == 0 and "Maximum 4" in replies[-1]


def test_whatsapp_pin_guessing_is_rate_limited(client, app, farmer, monkeypatch):
    replies = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: replies.append(text))
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        converse(client, "91999", "hi", "1", farmer.phone, *["000001", "000002", "000003", "000004", "000005"])
        converse(client, "91999", "123456")  # correct PIN, but locked out
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    assert "Too many attempts" in replies[-1]
    assert not any("Namaste" in r and farmer.name in r for r in replies)


def test_whatsapp_does_not_log_message_bodies_or_pins(client, app, farmer, monkeypatch, caplog, capsys):
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: None)
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        with caplog.at_level(logging.DEBUG):
            converse(client, "91999", "hi", "1", farmer.phone, "123456")
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    output = caplog.text + capsys.readouterr().out
    assert "123456" not in output and farmer.phone not in output


def test_whatsapp_state_ignores_strangers_and_admins(client, app, admin, monkeypatch):
    replies = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: replies.append(text))
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        converse(client, "91888", "1")  # no session yet
        converse(client, "91999", "hi", "1", "9000000000")  # admin phone must not be accepted as a farmer
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    assert "Session ended" in replies[0] and "not found" in replies[-1].lower()


def test_whatsapp_requires_a_registered_active_farmer(client, app, monkeypatch):
    replies = []
    monkeypatch.setattr(whatsapp_bot, "send_whatsapp_message", lambda to, text: replies.append(text))
    farmer = make_farmer()
    farmer.is_active = False
    app_module.db.session.commit()
    app.config["WHATSAPP_APP_SECRET"] = SECRET
    try:
        converse(client, "91999", "hi", "1", farmer.phone, "123456")
    finally:
        app.config["WHATSAPP_APP_SECRET"] = ""
    assert "Incorrect PIN" in replies[-1] or "गलत" in replies[-1] or "❌" in replies[-1]
