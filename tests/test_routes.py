import json
import os

from conftest import login_as, make_farmer, make_stock, png_upload

import app as app_module
from models.booking import Booking
from models.complaint import Complaint
from models.farmer import AuditLog, Farmer, db

# --- web booking + payment verification ---------------------------------------------------

def test_cod_booking_is_confirmed_immediately(client, farmer, stock):
    login_as(client, farmer)
    response = client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea",
                                                  "num_bags": "2", "payment_method": "cod"})
    assert response.status_code == 302
    booking = Booking.query.one()
    assert (booking.status, booking.payment_method, booking.booking_method) == ("confirmed", "cod", "online")


def test_booking_page_and_season_api_render(client, farmer, stock):
    login_as(client, farmer)
    assert client.get("/user/booking").status_code == 200
    data = client.get("/api/booking-data/kharif").get_json()
    assert data["status"] == "success" and data["pesticides"][0]["name"] == "Urea"
    assert data["remaining_quota"] == 4 and data["seasonal_allotment"] == 12
    assert client.get("/api/booking-data/monsoon").status_code == 400


def test_over_quota_booking_is_rejected_with_a_message(client, farmer, stock):
    login_as(client, farmer)
    client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea", "num_bags": "99"})
    assert Booking.query.count() == 0


def test_online_payment_is_never_auto_approved(client, farmer, stock, admin):
    login_as(client, farmer)
    client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea", "num_bags": "2",
                                       "payment_method": "online"})
    booking = Booking.query.one()
    assert (booking.status, booking.payment_status, booking.amount_paise) == ("pending", "pending", 54000)
    assert client.get(f"/payment/{booking.id}").status_code == 200

    # No file / non-image: refused, nothing changes.
    missing = client.post("/payment/process", data={"booking_id": str(booking.id)})
    assert missing.status_code == 200 and b"payment screenshot" in missing.data
    fake = client.post("/payment/process", data={"booking_id": str(booking.id),
                       "payment_screenshot": (__import__("io").BytesIO(b"<?php ?>"), "x.png")},
                       content_type="multipart/form-data")
    assert fake.status_code == 200 and db.session.get(Booking, booking.id).payment_status == "pending"

    # A real image is only *submitted*; an administrator must approve.
    ok = client.post("/payment/process", data={"booking_id": str(booking.id),
                     "payment_screenshot": png_upload()}, content_type="multipart/form-data")
    assert ok.status_code == 200 and b"AWAITING ADMINISTRATOR VERIFICATION" in ok.data
    db.session.expire_all()
    booking = db.session.get(Booking, booking.id)
    assert (booking.payment_status, booking.status) == ("submitted", "pending")
    assert os.path.exists(os.path.join(app_module.app.config["PAYMENT_PROOF_DIR"], booking.payment_proof))

    # The farmer cannot approve their own payment.
    assert client.post(f"/admin/verify-payment/{booking.id}", data={"decision": "approve"}).status_code == 302
    db.session.expire_all()
    assert db.session.get(Booking, booking.id).payment_status == "submitted"

    admin_client = app_module.app.test_client()
    login_as(admin_client, admin)
    assert admin_client.get(f"/admin/payment-proof/{booking.id}").status_code == 200
    admin_client.post(f"/admin/verify-payment/{booking.id}", data={"decision": "approve"})
    db.session.expire_all()
    booking = db.session.get(Booking, booking.id)
    assert (booking.payment_status, booking.status) == ("paid", "confirmed")


def test_payment_pages_are_private_to_the_booking_owner(client, farmer, stock):
    login_as(client, farmer)
    client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea", "num_bags": "1",
                                       "payment_method": "online"})
    booking = Booking.query.one()
    other = make_farmer(phone="9000000009", name="Other")
    intruder = app_module.app.test_client()
    login_as(intruder, other)
    assert intruder.get(f"/payment/{booking.id}").status_code == 404
    assert intruder.post("/payment/process", data={"booking_id": str(booking.id),
                         "payment_screenshot": png_upload()}, content_type="multipart/form-data").status_code == 404
    anonymous = app_module.app.test_client()
    assert anonymous.get(f"/payment/{booking.id}").status_code == 302


def test_rejected_payment_can_be_resubmitted(client, farmer, stock, admin):
    login_as(client, farmer)
    client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea", "num_bags": "1",
                                       "payment_method": "online"})
    booking = Booking.query.one()
    client.post("/payment/process", data={"booking_id": str(booking.id), "payment_screenshot": png_upload()},
                content_type="multipart/form-data")
    admin_client = app_module.app.test_client()
    login_as(admin_client, admin)
    admin_client.post(f"/admin/verify-payment/{booking.id}", data={"decision": "reject"})
    db.session.expire_all()
    assert db.session.get(Booking, booking.id).payment_status == "rejected"
    assert client.get(f"/payment/{booking.id}").status_code == 200


def test_user_cancelling_a_booking_restores_stock(client, farmer, stock):
    login_as(client, farmer)
    client.post("/user/booking", data={"season": "kharif", "pesticide_name": "Urea", "num_bags": "3"})
    booking = Booking.query.one()
    client.post(f"/user/delete-booking/{booking.id}")
    db.session.expire_all()
    assert Booking.query.count() == 0 and stock.remaining_bags == 100


# --- access control --------------------------------------------------------------------------------

def test_farmer_cannot_reach_admin_pages(client, farmer):
    login_as(client, farmer)
    for path in ("/admin/dashboard", "/admin/farmers", "/admin/bookings", "/admin/complaints"):
        assert client.get(path).headers["Location"].endswith("/user/home")


def test_destructive_admin_actions_are_post_only(client, admin, farmer):
    login_as(client, admin)
    assert client.get(f"/admin/delete-farmer/{farmer.id}").status_code == 405
    assert client.get("/admin/resolve-complaint/1").status_code == 405


def test_delete_farmer_needs_a_reason_and_cleans_up(client, admin, farmer, stock):
    login_as(client, admin)
    photo = os.path.join(app_module.app.config["FARMER_PHOTO_DIR"], "p.png")
    open(photo, "wb").write(b"x")
    farmer.image_file = "p.png"
    db.session.commit()
    client.post(f"/admin/delete-farmer/{farmer.id}", data={"reason": ""})
    assert db.session.get(Farmer, farmer.id) is not None
    client.post(f"/admin/delete-farmer/{farmer.id}", data={"reason": "duplicate record"})
    assert db.session.get(Farmer, farmer.id) is None and not os.path.exists(photo)
    assert AuditLog.query.one().reason == "duplicate record"


def test_farmer_photos_and_payment_proofs_are_admin_only(client, farmer, admin):
    path = os.path.join(app_module.app.config["FARMER_PHOTO_DIR"], "face.png")
    open(path, "wb").write(b"x")
    assert client.get("/admin/farmer-photo/face.png").status_code == 302  # anonymous -> login
    login_as(client, farmer)
    assert client.get("/admin/farmer-photo/face.png").status_code == 302  # farmer -> home
    admin_client = app_module.app.test_client()
    login_as(admin_client, admin)
    assert admin_client.get("/admin/farmer-photo/face.png").status_code == 200
    assert admin_client.get("/admin/farmer-photo/../../etc/passwd").status_code == 404


def test_complaint_audio_is_only_visible_to_owner_and_admin(client, farmer, admin):
    other = make_farmer(phone="9000000007", name="Other")
    name = "abc_complaint.webm"
    open(os.path.join(app_module.app.config["UPLOAD_FOLDER"], name), "wb").write(b"x")
    db.session.add(Complaint(farmer_id=farmer.id, message="m", audio_file=name))
    db.session.commit()
    owner, stranger, boss = (app_module.app.test_client() for _ in range(3))
    login_as(owner, farmer)
    login_as(stranger, other)
    login_as(boss, admin)
    assert owner.get(f"/uploads/{name}").status_code == 200
    assert boss.get(f"/uploads/{name}").status_code == 200
    assert stranger.get(f"/uploads/{name}").status_code == 404
    assert owner.get("/uploads/../config.py").status_code == 404


def test_complaint_lifecycle(client, farmer, admin):
    login_as(client, farmer)
    client.post("/user/complaint", data={"message": "No stock"})
    complaint = Complaint.query.one()
    admin_client = app_module.app.test_client()
    login_as(admin_client, admin)
    admin_client.post(f"/admin/resolve-complaint/{complaint.id}")
    db.session.expire_all()
    assert db.session.get(Complaint, complaint.id).status == "resolved"


# --- central hub ---------------------------------------------------------------------------------------

def hub(client, **body):
    return client.post("/admin/api/manage-central-stock", json=body)


def test_central_hub_requires_admin_session(client, farmer):
    assert hub(client, action="update").status_code == 401
    login_as(client, farmer)
    assert hub(client, action="update").status_code == 403


def test_central_hub_is_disabled_until_credentials_are_configured(client, admin):
    login_as(client, admin)
    assert hub(client, action="update", pin="admin", password="1234").status_code == 503  # old hard-coded pair is dead


def test_central_hub_checks_credentials_and_validates(client, admin, app):
    login_as(client, admin)
    app.config.update(CENTRAL_HUB_PIN="hub-pin", CENTRAL_HUB_PASSWORD="hub-pass")
    base = dict(pin="hub-pin", password="hub-pass", season="Kharif", village="Newtown", crop="Rice", fertilizer="Urea")
    assert hub(client, action="update", quantity=5, pin="admin", password="1234").status_code == 401
    assert hub(client, action="update", quantity="lots", **base).status_code == 400
    assert hub(client, action="update", quantity=-4, **base).status_code == 400
    assert hub(client, action="update", quantity=40, **{**base, "season": "Winter"}).status_code == 400
    assert hub(client, action="update", quantity=40, **base).get_json()["success"] is True
    data = json.loads(open(app.config["CENTRAL_STOCK_FILE"], encoding="utf-8").read())
    assert data["Kharif"]["Newtown"]["Rice"]["Urea"] == 40
    assert hub(client, action="delete", **base).get_json()["success"] is True
    assert hub(client, action="delete", **base).status_code == 404


def test_central_hub_locks_after_repeated_wrong_credentials(client, admin, app):
    login_as(client, admin)
    app.config.update(CENTRAL_HUB_PIN="hub-pin", CENTRAL_HUB_PASSWORD="hub-pass")
    codes = [hub(client, action="update", pin="x", password="y").status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]


# --- cross-site writes, ledger, misc ----------------------------------------------------------------

def test_cross_site_post_is_blocked_but_same_origin_passes(client):
    evil = client.post("/api/send_otp", json={}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    own = client.post("/api/send_otp", json={}, headers={"Origin": "http://localhost"})
    assert own.status_code == 400  # reached the handler (invalid phone)
    referer = client.post("/api/send_otp", json={}, headers={"Referer": "https://evil.example/x"})
    assert referer.status_code == 403


def test_trusted_origins_setting_allows_a_tunnel_domain(client, app, monkeypatch):
    monkeypatch.setattr(app_module.config, "TRUSTED_ORIGINS", ["farm.example.org"])
    assert client.post("/api/send_otp", json={}, headers={"Origin": "https://farm.example.org"}).status_code == 400


def test_ledger_import_never_overwrites_admin_edits(client, app, admin):
    login_as(client, admin)
    with open(app.config["FARMER_DETAILS_FILE"], "w", encoding="utf-8") as fh:
        json.dump([{"name": "From File", "phone": "9333333333", "pin": "654321", "village": "Munipally",
                    "district": "D", "land_area": 2, "crop_type": "Rice"}], fh)
    client.get("/admin/farmers")
    farmer = Farmer.query.filter_by(phone="9333333333").one()
    assert farmer.eligible_bags == 10
    farmer.name = "Edited By Admin"
    db.session.commit()
    client.get("/admin/farmers")
    db.session.expire_all()
    assert Farmer.query.filter_by(phone="9333333333").one().name == "Edited By Admin"


def test_imported_farmer_without_pin_cannot_log_in_with_a_default_pin(app):
    with open(app.config["FARMER_DETAILS_FILE"], "w", encoding="utf-8") as fh:
        json.dump([{"name": "No Pin", "phone": "9444444444", "village": "V", "district": "D",
                    "land_area": 1, "crop_type": "Rice"}], fh)
    app_module.import_farmers_from_json()
    from werkzeug.security import check_password_hash
    farmer = Farmer.query.filter_by(phone="9444444444").one()
    assert not any(check_password_hash(farmer.password_hash, guess) for guess in ("123456", "000000", "1234"))


def test_stock_search_is_wildcard_safe(client, stock):
    assert client.get("/api/stock-search?village=Mun").get_json()["results"]
    assert client.get("/api/stock-search?village=%25%25").get_json()["results"] == []


def test_farmer_search_is_admin_only(client, farmer, admin):
    login_as(client, farmer)
    assert client.get(f"/api/farmer-search?phone={farmer.phone}").status_code == 403
    admin_client = app_module.app.test_client()
    login_as(admin_client, admin)
    assert admin_client.get(f"/api/farmer-search?phone={farmer.phone}").get_json()["farmer"]["name"] == "Test Farmer"


def test_security_headers_present(client):
    headers = client.get("/").headers
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["X-Frame-Options"] == "DENY"


def test_predict_validates_input(client, farmer):
    login_as(client, farmer)
    assert client.post("/predict", json={"land_area": "abc"}).status_code == 400
    assert client.post("/predict", json={"land_area": 2, "fertilizer": "Gold"}).status_code == 400
    ok = client.post("/predict", json={"land_area": 2, "crop_type": "Rice", "fertilizer": "Urea"}).get_json()
    assert ok["raw_prediction"] == 6 and ok["predicted_bags"] == 6


def test_chatbot_without_api_key_degrades_gracefully(client, farmer):
    login_as(client, farmer)
    assert "unable to answer" in client.post("/chatbot", json={"question": "hi"}).get_json()["reply"]
    assert make_stock() is not None


def test_payment_is_blocked_when_the_amount_is_unknown(client, farmer, stock):
    """A legacy booking with no stored amount and no matching stock must not show a Rs 0 payment page."""
    login_as(client, farmer)
    booking = Booking(farmer_id=farmer.id, pesticide_name="Unknown Fertilizer", num_bags=1, season="kharif",
                      booking_method="online", payment_method="online", payment_status="pending", status="pending")
    db.session.add(booking)
    db.session.commit()
    assert client.get(f"/payment/{booking.id}").status_code == 302
    response = client.post("/payment/process", data={"booking_id": str(booking.id), "payment_screenshot": png_upload()},
                           content_type="multipart/form-data")
    assert response.status_code == 302
    db.session.expire_all()
    assert db.session.get(Booking, booking.id).payment_status == "pending"
