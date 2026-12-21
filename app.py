"""AgroShield - fertilizer distribution and farmer support platform (Flask).

Configuration comes from environment variables (see config.py / .env.example).
Bookings go through booking_service.py; WhatsApp lives in whatsapp_bot.py.
"""
import base64
import binascii
import logging
import os
import secrets
import time
import uuid
from datetime import datetime
from functools import wraps
from urllib.parse import urlparse

import requests
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_cors import CORS
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from sqlalchemy import func, inspect, text
from sqlalchemy.exc import IntegrityError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import booking_service
import central_stock
import config
import face_verification
import whatsapp_bot
from allocation import SUPPORTED_CROPS, SUPPORTED_FERTILIZERS, get_total_eligible
from booking_service import BookingError, format_rupees, to_paise
from chatbot import get_chatbot_reply
from models.booking import Booking
from models.complaint import Complaint
from models.farmer import AuditLog, Farmer, db
from models.stock import Stock
from notifications import send_booking_confirmation, send_status_update
from otp_service import OtpCooldown, issue_otp, verify_otp
from prediction import predict_bags
from security import (
    AADHAAR_RE,
    EMAIL_RE,
    PHONE_RE,
    PIN_RE,
    UploadError,
    clean_text,
    constant_time_eq,
    escape_like,
    limiter,
    parse_float,
    remove_private_file,
    save_image_upload,
)
from storage import ensure_dirs, json_lock, read_json, write_json_atomic

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("agroshield")

# --- App setup ----------------------------------------------------------------
app = Flask(__name__)
app.config.from_object(config)
if config.TRUST_PROXY:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
if config.CORS_ALLOWED_ORIGINS:  # only the telephony API is meant to be called cross-origin
    CORS(app, resources={r"/api/voice-booking": {"origins": config.CORS_ALLOWED_ORIGINS}})

db.init_app(app)

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please login to continue.'

ALLOWED_AUDIO = {'mp3', 'wav', 'ogg', 'webm', 'm4a'}
BOOKING_STATUSES = {'pending', 'confirmed', 'cancelled'}
FACE_VALID_SECONDS = 600


def allowed_audio(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_AUDIO


@login_manager.user_loader
def load_user(user_id):
    try:
        farmer = db.session.get(Farmer, int(user_id))
    except (TypeError, ValueError):
        return None
    return farmer if farmer is not None and farmer.is_active is not False else None


# --- Access control -------------------------------------------------------------

def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role != 'admin':
            return redirect(url_for('user_home'))
        return view(*args, **kwargs)
    return wrapper


def farmer_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if current_user.role == 'admin':
            return redirect(url_for('admin_dashboard'))
        return view(*args, **kwargs)
    return wrapper


def api_admin_required(view):
    """Like admin_required, but answers with JSON instead of redirecting."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({"success": False, "error": "Please sign in as the administrator."}), 401
        if current_user.role != 'admin':
            return jsonify({"success": False, "error": "Administrator access required."}), 403
        return view(*args, **kwargs)
    return wrapper


# Server-to-server endpoints (no browser cookies) are exempt from the origin check.
ORIGIN_CHECK_EXEMPT = {'voice_booking', 'whatsapp.webhook'}


@app.before_request
def reject_cross_site_writes():
    """Defence in depth next to SameSite=Lax cookies: a browser POST must come from our own origin."""
    if request.method in ('GET', 'HEAD', 'OPTIONS') or request.endpoint in ORIGIN_CHECK_EXEMPT:
        return None
    origin = request.headers.get('Origin') or request.headers.get('Referer')
    if not origin:
        return None  # non-browser client; it cannot ride a victim's cookies
    allowed = {request.host, *config.TRUSTED_ORIGINS}
    if urlparse(origin).netloc not in allowed:
        log.warning("Blocked cross-site %s to %s", request.method, request.path)
        abort(403)
    return None


@app.after_request
def add_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    return response


@app.errorhandler(413)
def too_large(_error):
    return "Upload too large (maximum 16 MB).", 413


def client_ip():
    return request.remote_addr or 'unknown'


# --- Data ledgers ----------------------------------------------------------------

def load_admin_details():
    data = read_json(app.config['ADMIN_DETAILS_FILE'], {})
    return data if isinstance(data, dict) else {}


def admin_credentials_match(phone, admin_id):
    admin = load_admin_details()
    return bool(phone and admin_id
                and constant_time_eq(phone, admin.get('phone'))
                and constant_time_eq(admin_id, admin.get('admin_id')))


def load_farmer_ledger():
    data = read_json(app.config['FARMER_DETAILS_FILE'], [])
    if isinstance(data, dict):
        data = [data]
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def append_farmer_ledger(record):
    """Append a farmer to farmer_details.json. PINs and Aadhaar numbers are never written here."""
    with json_lock:
        ledger = load_farmer_ledger()
        ledger.append(record)
        write_json_atomic(app.config['FARMER_DETAILS_FILE'], ledger)


def remove_from_farmer_ledger(phone):
    with json_lock:
        ledger = [d for d in load_farmer_ledger() if d.get('phone') != phone]
        write_json_atomic(app.config['FARMER_DETAILS_FILE'], ledger)


def import_farmers_from_json():
    """Insert farmers listed in farmer_details.json that are not in the database yet.

    Import only: existing records are never overwritten (admin edits in the UI win).
    A record without a valid 'pin' gets an unusable random PIN until an admin resets it."""
    added = 0
    for fd in load_farmer_ledger():
        phone = clean_text(fd.get('phone'), 20)
        if not PHONE_RE.match(phone) or Farmer.query.filter_by(phone=phone).first():
            continue
        try:
            land_area = parse_float(fd.get('land_area', 1.0), 0.1, 1000)
        except ValueError:
            land_area = 1.0
        crop_type = fd.get('crop_type') if fd.get('crop_type') in SUPPORTED_CROPS else 'Other'
        pin = str(fd.get('pin', '')).strip()
        secret = pin if PIN_RE.match(pin) else secrets.token_urlsafe(24)
        aadhaar = str(fd.get('aadhaar', '')).strip()
        if not AADHAAR_RE.match(aadhaar) or Farmer.query.filter_by(aadhaar=aadhaar).first():
            aadhaar = None
        db.session.add(Farmer(
            name=clean_text(fd.get('name'), 100) or 'Unknown', phone=phone, aadhaar=aadhaar,
            password_hash=generate_password_hash(secret),
            email=fd.get('email') if EMAIL_RE.match(str(fd.get('email') or '')) else None,
            village=clean_text(fd.get('village'), 100) or 'Unknown',
            district=clean_text(fd.get('district'), 100) or 'Unknown',
            land_area=land_area, crop_type=crop_type,
            eligible_bags=get_total_eligible(land_area, crop_type), role='farmer'))
        added += 1
    if added:
        try:
            db.session.commit()
            log.info("Imported %d farmer(s) from the ledger", added)
        except IntegrityError:
            db.session.rollback()
            log.warning("Farmer import skipped because of a duplicate")
    return added


MIGRATIONS = (
    ('stocks', 'season', "VARCHAR(20) NOT NULL DEFAULT 'rabi'"),
    ('stocks', 'crop_type', "VARCHAR(50) NOT NULL DEFAULT 'Other'"),
    ('bookings', 'season', "VARCHAR(20) DEFAULT 'kharif'"),
    ('bookings', 'payment_proof', 'VARCHAR(255)'),
    ('bookings', 'amount_paise', 'INTEGER'),
)


def ensure_schema_migrations():
    """Add columns introduced after the first release to existing databases."""
    insp = inspect(db.engine)
    for table, column, ddl in MIGRATIONS:
        if insp.has_table(table) and column not in {c['name'] for c in insp.get_columns(table)}:
            log.info("Migrating: adding %s.%s", table, column)
            db.session.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}'))
    db.session.commit()


def sync_admin_account():
    """Mirror admin_details.json into the database (the admin signs in with OTP, never a password)."""
    details = load_admin_details()
    phone = clean_text(details.get('phone'), 20)
    if not PHONE_RE.match(phone):
        log.info("No valid admin_details.json; administrator login is disabled until it is created")
        return
    values = {
        'name': clean_text(details.get('name'), 100) or 'Administrator', 'phone': phone,
        'village': clean_text(details.get('village'), 100) or 'HQ',
        'district': clean_text(details.get('district'), 100) or 'HQ Center',
    }
    admin = Farmer.query.filter_by(role='admin').first()
    if admin is None:
        db.session.add(Farmer(
            password_hash=generate_password_hash(secrets.token_urlsafe(32)),  # unusable: OTP-only login
            land_area=0.0, crop_type='N/A', eligible_bags=0, role='admin', **values))
    else:
        for key, value in values.items():
            setattr(admin, key, value)
    db.session.commit()


def init_data():
    ensure_dirs(config.DATA_DIR, app.config['UPLOAD_FOLDER'], app.config['FARMER_PHOTO_DIR'],
                app.config['PAYMENT_PROOF_DIR'])
    with app.app_context():
        central_stock.seed_if_missing()
        db.create_all()
        ensure_schema_migrations()
        import_farmers_from_json()
        central_stock.sync_from_json()
        sync_admin_account()


# --- OTP delivery ------------------------------------------------------------------

def send_telegram_otp(phone, otp, who='Farmer'):
    """Send the OTP to the administrator's Telegram chat (the admin relays it to the user)."""
    token = app.config.get('TELEGRAM_BOT_TOKEN')
    chat_id = app.config.get('ADMIN_CHAT_ID')
    if not token or not chat_id:
        return False
    message = (
        f"🛡️ *AgroShield OTP Bot*\n━━━━━━━━━━━━━━━\n"
        f"👤 *{who}:* `{phone}`\n🔑 *OTP:* `{otp}`\n━━━━━━━━━━━━━━━\n"
        f"⏱️ _Valid for {app.config['OTP_TTL_SECONDS'] // 60} minutes._"
    )
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}, timeout=10)
    except requests.RequestException:
        log.warning("Telegram request failed")
        return False
    if response.status_code != 200:
        log.warning("Telegram API returned HTTP %s", response.status_code)
    return response.status_code == 200


def deliver_otp(phone, code, who):
    """Return (delivered, dev_console). The console fallback exists for local development only."""
    if send_telegram_otp(phone, code, who):
        return True, False
    if app.config['DEV_OTP_CONSOLE']:
        log.warning("DEV OTP for %s: %s", phone, code)
        return True, True
    return False, False


def face_recently_verified(phone):
    record = session.get('admin_face') or {}
    return record.get('phone') == phone and time.time() - record.get('ts', 0) <= FACE_VALID_SECONDS


# --- Auth routes ----------------------------------------------------------------------

@app.route('/')
def index():
    if current_user.is_authenticated:
        if current_user.role == 'admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('user_home'))
    return render_template('homepage.html')


@app.route('/health')
def health():
    return jsonify({"status": "ok"})


@app.route('/api/send_otp', methods=['POST'])
def send_otp_api():
    """Validate the identity and send a 6-digit OTP to the administrator's Telegram."""
    data = request.get_json(silent=True) or {}
    phone = clean_text(data.get('phone'), 20)
    village = clean_text(data.get('village'))
    admin_id = clean_text(data.get('admin_id'))

    if not PHONE_RE.match(phone):
        return jsonify({"success": False, "error": "Enter a valid 10-digit phone number."}), 400
    if not (limiter.allow(f'otp-ip:{client_ip()}', 10, 600) and limiter.allow(f'otp-phone:{phone}', 5, 600)):
        return jsonify({"success": False, "error": "Too many requests. Please wait a few minutes."}), 429

    if admin_id:
        if not admin_credentials_match(phone, admin_id):
            return jsonify({"success": False, "error": "Invalid administrator credentials."}), 401
        purpose, who = 'admin', 'Administrator'
    else:
        farmer = Farmer.query.filter_by(phone=phone, role='farmer').first()
        if (farmer is None or farmer.is_active is False or not village
                or farmer.village.strip().lower() != village.lower()):
            return jsonify({"success": False,
                            "error": "No matching farmer record. Check your phone number and village."}), 401
        purpose, who = 'farmer', 'Farmer'

    try:
        code = issue_otp(phone, purpose)
    except OtpCooldown as wait:
        return jsonify({"success": False,
                        "error": f"Please wait {wait.retry_after}s before requesting another OTP."}), 429

    delivered, dev_console = deliver_otp(phone, code, who)
    if not delivered:
        return jsonify({"success": False,
                        "error": "OTP delivery is not configured. Contact the administrator."}), 503
    if dev_console:
        return jsonify({"success": True, "debug": True,
                        "message": "OTP generated (local development: see the server console)."})
    return jsonify({"success": True, "message": "OTP sent to your administrator's Telegram."})


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'GET':
        session.pop('_flashes', None)  # drop stale messages from earlier pages
        return render_template('login.html')

    login_type = 'admin' if request.form.get('login_type') == 'admin' else 'user'
    phone = clean_text(request.form.get('username'), 20)
    village = clean_text(request.form.get('village'))
    admin_id = clean_text(request.form.get('admin_id'))
    otp = clean_text(request.form.get('otp'), 10)

    def fail(message):
        flash(message, 'error')
        return render_template('login.html', active_tab=login_type)

    if not PHONE_RE.match(phone):
        return fail('Enter a valid 10-digit phone number.')
    if not limiter.allow(f'login-ip:{client_ip()}', 20, 900):
        return fail('Too many attempts. Please wait a few minutes.')

    if login_type == 'admin':
        if not admin_credentials_match(phone, admin_id):
            return fail('Invalid administrator credentials.')
        if app.config['ADMIN_FACE_REQUIRED'] and not face_recently_verified(phone):
            return fail('Face verification is required for administrator login.')
        user = Farmer.query.filter_by(role='admin').first()
        purpose = 'admin'
    else:
        user = Farmer.query.filter_by(phone=phone, role='farmer').first()
        if user is None or not village or user.village.strip().lower() != village.lower():
            return fail('No matching farmer record. Check your phone number and village.')
        purpose = 'farmer'

    if user is None:
        return fail('Account not found. Ask the administrator to set it up.')

    outcome = verify_otp(phone, purpose, otp)
    if outcome != 'ok':
        return fail({
            'missing': 'Request an OTP first.',
            'expired': 'OTP has expired. Please request a new one.',
            'locked': 'Too many wrong OTP attempts. Please request a new OTP.',
            'invalid': 'Invalid OTP. Please check and try again.',
        }[outcome])
    if user.is_active is False:
        return fail('Your account has been deactivated.')

    session.pop('admin_face', None)
    login_user(user)
    return redirect(url_for('index'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'GET':
        return render_template('register.html')

    name = clean_text(request.form.get('name'))
    phone = clean_text(request.form.get('phone'), 20)
    pin = request.form.get('pin', '').strip()
    village = clean_text(request.form.get('village'))
    district = clean_text(request.form.get('district'))
    crop_type = request.form.get('crop_type', 'Other')
    try:
        land_area = parse_float(request.form.get('land_area', 1), 0.1, 1000)
    except ValueError:
        flash('Land area must be a number between 0.1 and 1000 acres.', 'error')
        return redirect(url_for('register'))

    problem = None
    if len(name) < 2 or not village or not district:
        problem = 'Name, village and district are required.'
    elif not PHONE_RE.match(phone):
        problem = 'Enter a valid 10-digit phone number.'
    elif not PIN_RE.match(pin):
        problem = 'Choose a PIN of 4 to 6 digits.'
    elif crop_type not in SUPPORTED_CROPS:
        problem = 'Please select a crop.'
    elif Farmer.query.filter_by(phone=phone).first():
        problem = 'Phone number already registered. Please login.'
    if problem:
        flash(problem, 'error')
        return redirect(url_for('register'))

    eligible = get_total_eligible(land_area, crop_type)
    db.session.add(Farmer(
        name=name, phone=phone, password_hash=generate_password_hash(pin), village=village,
        district=district, land_area=land_area, crop_type=crop_type, eligible_bags=eligible, role='farmer'))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash('Phone number already registered. Please login.', 'error')
        return redirect(url_for('register'))
    append_farmer_ledger({
        'name': name, 'phone': phone, 'village': village, 'district': district,
        'land_area': land_area, 'crop_type': crop_type, 'eligible_bags': eligible,
        'season': request.form.get('season', 'Kharif'),
        'registered_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    })
    flash('Registration successful! Please login.', 'success')
    return redirect(url_for('login'))


@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('login'))


# --- Admin: dashboard & stock ------------------------------------------------------------

@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    return render_template(
        'admin_dashboard.html',
        total_farmers=Farmer.query.filter_by(role='farmer').count(),
        total_bookings=Booking.query.count(),
        pending_bookings=Booking.query.filter_by(status='pending').count(),
        open_complaints=Complaint.query.filter_by(status='open').count(),
        recent_bookings=Booking.query.order_by(Booking.created_at.desc()).limit(10).all(),
        low_stock=Stock.query.filter(Stock.remaining_bags <= 10).order_by(Stock.remaining_bags).all(),
        all_stock=Stock.query.all())


@app.route('/admin/central-hub')
@admin_required
def admin_central_hub():
    global_stock = db.session.query(
        Stock.pesticide_name,
        func.sum(Stock.total_bags).label('total'),
        func.sum(Stock.booked_bags).label('booked'),
        func.sum(Stock.remaining_bags).label('remaining'),
    ).group_by(Stock.pesticide_name).all()
    detailed = Stock.query.order_by(Stock.village, Stock.pesticide_name).all()
    return render_template('admin_central_hub.html', global_stock=global_stock, detailed_stock=detailed)


@app.route('/admin/central-stock', methods=['GET'])
def admin_central_stock():
    """Public read-only view of the allocation master; edits need an admin session + hub credentials."""
    data = read_json(app.config['CENTRAL_STOCK_FILE'], {})
    rows = []
    if isinstance(data, dict):
        for season, villages in data.items():
            for village, crops in (villages or {}).items():
                for crop, fertilizers in (crops or {}).items():
                    for fert, qty in (fertilizers or {}).items():
                        rows.append({'season': season, 'village': village, 'crop_type': crop,
                                     'fertilizer': fert, 'quantity': qty})
    return render_template('central_stock.html', central_data=rows)


@app.route('/admin/api/manage-central-stock', methods=['POST'])
@api_admin_required
def api_manage_central_stock():
    """Add / update / delete central allocations. Needs an admin session AND the hub PIN + password."""
    req = request.get_json(silent=True) or {}
    hub_pin, hub_pass = app.config['CENTRAL_HUB_PIN'], app.config['CENTRAL_HUB_PASSWORD']
    if not hub_pin or not hub_pass:
        return jsonify({"success": False,
                        "error": "Central hub editing is disabled: set CENTRAL_HUB_PIN and CENTRAL_HUB_PASSWORD."}), 503
    fail_key = f'hub-fail:{current_user.id}'
    if limiter.is_blocked(fail_key, 5, 900):
        return jsonify({"success": False, "error": "Too many failed attempts. Try again later."}), 429
    if not (constant_time_eq(req.get('pin'), hub_pin) and constant_time_eq(req.get('password'), hub_pass)):
        limiter.record(fail_key, 900)
        return jsonify({"success": False, "error": "Invalid Security Credentials. Management Access Denied."}), 401

    action = req.get('action')
    season = clean_text(req.get('season'), 20)
    village = clean_text(req.get('village'))
    crop = clean_text(req.get('crop') or 'Other', 50)
    fertilizer = clean_text(req.get('fertilizer'), 50)

    with json_lock:
        data = read_json(app.config['CENTRAL_STOCK_FILE'], {})
        if not isinstance(data, dict):
            data = {}
        if action == 'update':
            try:
                quantity = int(req.get('quantity'))
                if not 0 <= quantity <= 1_000_000:
                    raise ValueError
            except (TypeError, ValueError):
                return jsonify({"success": False, "error": "Quantity must be a whole number from 0 to 1,000,000."}), 400
            if season.lower() not in booking_service.SEASONS or not village or not fertilizer:
                return jsonify({"success": False, "error": "Season, village and fertilizer are required."}), 400
            data.setdefault(season, {}).setdefault(village, {}).setdefault(crop, {})[fertilizer] = quantity
            message = f"Successfully updated {fertilizer} for {crop} in {village} ({season})."
        elif action == 'delete':
            try:
                del data[season][village][crop][fertilizer]
            except KeyError:
                return jsonify({"success": False, "error": "Record not found."}), 404
            for parent, key in ((data[season][village], crop), (data[season], village), (data, season)):
                if not parent[key]:
                    del parent[key]
            message = f"Deleted {fertilizer} for {crop} from {village} ({season})."
        elif action == 'delete_all':
            data = {}
            Stock.query.delete()
            db.session.commit()
            message = "Deleted all village stock successfully."
        else:
            return jsonify({"success": False, "error": "Invalid action."}), 400
        write_json_atomic(app.config['CENTRAL_STOCK_FILE'], data)
    central_stock.sync_from_json()
    return jsonify({"success": True, "message": message})


# --- Admin: farmers ----------------------------------------------------------------------------

@app.route('/admin/farmers')
@admin_required
def admin_farmers():
    import_farmers_from_json()
    q = request.args.get('q', '').strip()[:50]
    query = Farmer.query.filter_by(role='farmer')
    if q:
        like = f'%{escape_like(q)}%'
        query = query.filter(db.or_(Farmer.name.ilike(like, escape='\\'),
                                    Farmer.phone.ilike(like, escape='\\'),
                                    Farmer.village.ilike(like, escape='\\')))
    return render_template('admin_farmers.html', farmers=query.order_by(Farmer.created_at.desc()).all())


@app.route('/admin/farmer-photo/<path:filename>')
@admin_required
def farmer_photo(filename):
    response = send_from_directory(app.config['FARMER_PHOTO_DIR'], filename)
    response.headers['Cache-Control'] = 'private, max-age=300'
    return response


def _farmer_form_values(existing=None):
    """Validate the add/edit farmer form. Returns (values, error)."""
    form = request.form
    values = {
        'name': clean_text(form.get('name')),
        'phone': clean_text(form.get('phone'), 20),
        'village': clean_text(form.get('village')),
        'district': clean_text(form.get('district')),
        'crop_type': form.get('crop_type', 'Other'),
        'aadhaar': clean_text(form.get('aadhaar'), 12) or None,
        'pin': form.get('pin', '').strip(),
    }
    if not (values['name'] and values['village'] and values['district']):
        return None, 'Name, Village and District are required.'
    if not PHONE_RE.match(values['phone']):
        return None, 'Enter a valid 10-digit phone number.'
    if values['crop_type'] not in SUPPORTED_CROPS:
        return None, 'Please select a valid crop.'
    if values['aadhaar'] and not AADHAAR_RE.match(values['aadhaar']):
        return None, 'Aadhaar must be exactly 12 digits.'
    if values['pin'] and not PIN_RE.match(values['pin']):
        return None, 'PIN must be 4 to 6 digits.'
    raw_area = form.get('land_area', '').strip()
    try:
        values['land_area'] = parse_float(raw_area, 0.1, 1000) if raw_area else (existing.land_area if existing else 1.0)
    except ValueError:
        return None, 'Land area must be a number between 0.1 and 1000 acres.'
    return values, None


@app.route('/admin/add-farmer', methods=['GET', 'POST'])
@admin_required
def admin_add_farmer():
    if request.method == 'GET':
        return render_template('admin_add_farmer.html')
    values, error = _farmer_form_values()
    if error:
        flash(error, 'error')
        return redirect(url_for('admin_add_farmer'))
    if Farmer.query.filter_by(phone=values['phone']).first():
        flash('Phone number already exists.', 'error')
        return redirect(url_for('admin_add_farmer'))
    if values['aadhaar'] and Farmer.query.filter_by(aadhaar=values['aadhaar']).first():
        flash('Aadhaar number already registered to another farmer.', 'error')
        return redirect(url_for('admin_add_farmer'))

    image_name = None
    photo = request.files.get('image_file')
    if photo and photo.filename:
        try:
            image_name = save_image_upload(photo, app.config['FARMER_PHOTO_DIR'], values['phone'])
        except UploadError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('admin_add_farmer'))

    pin = values['pin'] or f"{secrets.randbelow(10 ** 6):06d}"
    eligible = get_total_eligible(values['land_area'], values['crop_type'])
    db.session.add(Farmer(
        name=values['name'], phone=values['phone'], aadhaar=values['aadhaar'],
        password_hash=generate_password_hash(pin), village=values['village'], district=values['district'],
        land_area=values['land_area'], crop_type=values['crop_type'], eligible_bags=eligible,
        role='farmer', image_file=image_name))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        remove_private_file(app.config['FARMER_PHOTO_DIR'], image_name)
        flash('A farmer with this phone or Aadhaar already exists.', 'error')
        return redirect(url_for('admin_add_farmer'))
    append_farmer_ledger({
        'name': values['name'], 'phone': values['phone'], 'village': values['village'],
        'district': values['district'], 'land_area': values['land_area'], 'crop_type': values['crop_type'],
        'season': request.form.get('season', ''), 'eligible_bags': eligible,
        'registered_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    })
    note = '' if values['pin'] else f" Temporary PIN: {pin} (share it with the farmer; it is not stored)."
    flash(f"Farmer {values['name']} registered. Eligible bags: {eligible}.{note}", 'success')
    return redirect(url_for('admin_farmers'))


@app.route('/admin/edit-farmer/<int:id>', methods=['GET', 'POST'])
@admin_required
def admin_edit_farmer(id):
    farmer = db.session.get(Farmer, id)
    if farmer is None or farmer.role != 'farmer':
        flash('Farmer not found.', 'error')
        return redirect(url_for('admin_farmers'))
    if request.method == 'GET':
        return render_template('admin_edit_farmer.html', farmer=farmer, pin_value='')

    values, error = _farmer_form_values(existing=farmer)
    if error:
        flash(error, 'error')
        return redirect(url_for('admin_edit_farmer', id=id))
    clash = Farmer.query.filter(Farmer.phone == values['phone'], Farmer.id != farmer.id).first()
    if clash:
        flash('Another farmer already uses this phone number.', 'error')
        return redirect(url_for('admin_edit_farmer', id=id))
    if values['aadhaar'] and Farmer.query.filter(Farmer.aadhaar == values['aadhaar'], Farmer.id != farmer.id).first():
        flash('Aadhaar number already registered to another farmer.', 'error')
        return redirect(url_for('admin_edit_farmer', id=id))

    old_photo = farmer.image_file
    photo = request.files.get('image_file')
    if photo and photo.filename:
        try:
            farmer.image_file = save_image_upload(photo, app.config['FARMER_PHOTO_DIR'], values['phone'])
        except UploadError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('admin_edit_farmer', id=id))

    old_phone = farmer.phone
    farmer.name, farmer.phone, farmer.aadhaar = values['name'], values['phone'], values['aadhaar']
    farmer.village, farmer.district = values['village'], values['district']
    farmer.land_area, farmer.crop_type = values['land_area'], values['crop_type']
    farmer.eligible_bags = get_total_eligible(farmer.land_area, farmer.crop_type)
    if values['pin']:
        farmer.password_hash = generate_password_hash(values['pin'])
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash('Could not save: phone or Aadhaar already in use.', 'error')
        return redirect(url_for('admin_edit_farmer', id=id))
    if old_photo and old_photo != farmer.image_file:
        remove_private_file(app.config['FARMER_PHOTO_DIR'], old_photo)
    if old_phone != farmer.phone:
        with json_lock:
            ledger = load_farmer_ledger()
            for record in ledger:
                if record.get('phone') == old_phone:
                    record['phone'] = farmer.phone
            write_json_atomic(app.config['FARMER_DETAILS_FILE'], ledger)
    flash('Farmer updated successfully.', 'success')
    return redirect(url_for('admin_farmers'))


@app.route('/admin/delete-farmer/<int:id>', methods=['POST'])
@admin_required
def admin_delete_farmer(id):
    farmer = db.session.get(Farmer, id)
    if farmer is None or farmer.role != 'farmer':
        flash('Farmer not found.', 'error')
        return redirect(url_for('admin_farmers'))
    reason = clean_text(request.form.get('reason'), 500)
    if not reason:
        flash('A deletion reason is required for the audit log.', 'error')
        return redirect(url_for('admin_farmers'))

    phone, name = farmer.phone, farmer.name
    for booking in list(farmer.bookings):  # give reserved stock back
        if booking.status != 'cancelled':
            booking_service.release_stock(booking)
    photo = farmer.image_file
    audio_files = [c.audio_file for c in farmer.complaints if c.audio_file]
    proofs = [b.payment_proof for b in farmer.bookings if b.payment_proof]
    db.session.add(AuditLog(action=f'Deleted farmer: {name} (Phone: {phone})', reason=reason,
                            done_by=current_user.name))
    db.session.delete(farmer)
    db.session.commit()

    remove_private_file(app.config['FARMER_PHOTO_DIR'], photo)  # data minimisation
    for filename in audio_files:
        remove_private_file(app.config['UPLOAD_FOLDER'], filename)
    for filename in proofs:
        remove_private_file(app.config['PAYMENT_PROOF_DIR'], filename)
    remove_from_farmer_ledger(phone)
    central_stock.checkpoint_to_json()
    flash(f'Farmer {name} deleted. Reason saved in audit log.', 'success')
    return redirect(url_for('admin_farmers'))


# --- Admin: bookings, payments ----------------------------------------------------------------------

@app.route('/admin/bookings', methods=['GET'])
@admin_required
def admin_bookings():
    method = request.args.get('method', '')
    query = Booking.query
    if method:
        query = query.filter_by(booking_method=method)
    return render_template('admin_bookings.html', bookings=query.order_by(Booking.created_at.desc()).all())


@app.route('/admin/update-booking-status/<int:id>', methods=['POST'])
@admin_required
def admin_update_booking_status(id):
    booking = db.session.get(Booking, id)
    if booking is None:
        flash('Booking not found.', 'error')
        return redirect(url_for('admin_bookings'))
    status = request.form.get('status', booking.status)
    if status not in BOOKING_STATUSES:
        flash('Invalid booking status.', 'error')
        return redirect(url_for('admin_bookings'))
    if status == 'cancelled':
        booking_service.cancel_booking(booking)
    else:
        booking.status = status
    db.session.commit()
    central_stock.checkpoint_to_json()
    send_status_update(booking.farmer, booking)
    flash('Booking status updated.', 'success')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/payment-proof/<int:id>')
@admin_required
def admin_payment_proof(id):
    booking = db.session.get(Booking, id)
    if booking is None or not booking.payment_proof:
        abort(404)
    response = send_from_directory(app.config['PAYMENT_PROOF_DIR'], booking.payment_proof)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@app.route('/admin/verify-payment/<int:id>', methods=['POST'])
@admin_required
def admin_verify_payment(id):
    booking = db.session.get(Booking, id)
    if booking is None or booking.payment_status != 'submitted':
        flash('No submitted payment to verify.', 'error')
        return redirect(url_for('admin_bookings'))
    approve = request.form.get('decision') == 'approve'
    booking.payment_status = 'paid' if approve else 'rejected'
    if approve:
        booking.status = 'confirmed'
    db.session.commit()
    send_status_update(booking.farmer, booking)
    flash('Payment approved and booking confirmed.' if approve
          else 'Payment rejected. The farmer can upload a new proof.', 'success')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/delete-booking/<int:id>', methods=['POST'])
@admin_required
def admin_delete_booking(id):
    booking = db.session.get(Booking, id)
    if booking is None:
        flash('Booking not found.', 'error')
        return redirect(url_for('admin_bookings'))
    farmer_name, proof = booking.farmer.name, booking.payment_proof
    booking_service.delete_booking(booking)
    db.session.commit()
    remove_private_file(app.config['PAYMENT_PROOF_DIR'], proof)
    central_stock.checkpoint_to_json()
    flash(f'Booking for {farmer_name} deleted successfully.', 'success')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/delete-all-bookings', methods=['POST'])
@admin_required
def admin_delete_all_bookings():
    try:
        count = 0
        for booking in Booking.query.all():
            remove_private_file(app.config['PAYMENT_PROOF_DIR'], booking.payment_proof)
            booking_service.delete_booking(booking)
            count += 1
        db.session.commit()
        central_stock.checkpoint_to_json()
        flash(f'Successfully deleted all {count} booking records.' if count else 'No booking records found to delete.',
              'success' if count else 'info')
    except Exception:
        db.session.rollback()
        log.exception("Could not delete bookings")
        flash('An error occurred while deleting bookings.', 'error')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/stock')
@admin_required
def admin_stock():
    stocks = Stock.query.filter_by(village=current_user.village).order_by(Stock.village).all()
    villages = {}
    for s in stocks:
        villages.setdefault(f"{s.village} ({s.season.title()})", []).append(s)
    return render_template('admin_stock.html', villages=villages)


@app.route('/admin/add-stock', methods=['POST'])
@admin_required
def admin_add_stock():
    flash("Restricted Access: Manual stock updates are disabled to prevent corruption. "
          "Please update through the Central Hub coordinator.", "error")
    return redirect(url_for('admin_stock'))


@app.route('/admin/delete-village-stock', methods=['POST'])
@admin_required
def admin_delete_village_stock():
    village = clean_text(request.form.get('village'))
    stocks = Stock.query.filter_by(village=village).all() if village else []
    if not stocks:
        flash('No stock found for this village.', 'warning')
        return redirect(url_for('admin_stock'))
    for stock in stocks:
        db.session.delete(stock)
    db.session.commit()
    flash(f'All stock records for {village} have been deleted successfully.', 'success')
    return redirect(url_for('admin_stock'))


@app.route('/admin/delete-all-stock', methods=['POST'])
@admin_required
def admin_delete_all_stock():
    try:
        count = Stock.query.delete()
        db.session.commit()
        flash(f'Successfully deleted all {count} stock records.' if count else 'No stock records found to delete.',
              'success' if count else 'info')
    except Exception:
        db.session.rollback()
        log.exception("Could not delete stock")
        flash('An error occurred while deleting stock records.', 'error')
    return redirect(url_for('admin_stock'))


@app.route('/admin/stock-map')
@admin_required
def admin_stock_map():
    village_data = {}
    for s in Stock.query.order_by(Stock.village).all():
        entry = village_data.setdefault(s.village, {'total': 0, 'remaining': 0, 'items': []})
        entry['total'] += s.total_bags
        entry['remaining'] += s.remaining_bags
        entry['items'].append(s)
    for data in village_data.values():
        pct = int(data['remaining'] / data['total'] * 100) if data['total'] > 0 else 0
        data['status'], data['color'] = (('critical', '#E74C3C') if pct <= 20
                                         else ('medium', '#F4B400') if pct <= 50 else ('sufficient', '#34A853'))
        data['pct'] = pct
    return render_template('admin_stock_map.html', village_data=village_data)


# --- Admin: complaints ------------------------------------------------------------------------------

@app.route('/admin/complaints')
@admin_required
def admin_complaints():
    return render_template(
        'admin_complaints.html',
        complaints=Complaint.query.order_by(Complaint.created_at.desc()).all(),
        open_count=Complaint.query.filter_by(status='open').count())


@app.route('/admin/resolve-complaint/<int:id>', methods=['POST'])
@admin_required
def admin_resolve_complaint(id):
    complaint = db.session.get(Complaint, id)
    if complaint is None:
        flash('Complaint not found.', 'error')
    else:
        complaint.status = 'resolved'
        db.session.commit()
        flash('Complaint marked as resolved.', 'success')
    return redirect(url_for('admin_complaints'))


@app.route('/admin/delete-complaint/<int:id>', methods=['POST'])
@admin_required
def admin_delete_complaint(id):
    complaint = db.session.get(Complaint, id)
    if complaint:
        audio = complaint.audio_file
        db.session.delete(complaint)
        db.session.commit()
        remove_private_file(app.config['UPLOAD_FOLDER'], audio)
        flash('Complaint deleted successfully.', 'success')
    return redirect(url_for('admin_complaints'))


@app.route('/uploads/<path:filename>')
@login_required
def uploaded_file(filename):
    """Complaint audio: visible to the administrator and to the farmer who recorded it."""
    complaint = Complaint.query.filter_by(audio_file=filename).first()
    if complaint is None or (current_user.role != 'admin' and complaint.farmer_id != current_user.id):
        abort(404)
    response = send_from_directory(app.config['UPLOAD_FOLDER'], filename)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


# --- Farmer pages --------------------------------------------------------------------------------------

@app.route('/user/home')
@farmer_required
def user_home():
    fid = current_user.id
    return render_template(
        'user_home.html',
        total_bookings=Booking.query.filter_by(farmer_id=fid).count(),
        bags_booked=db.session.query(func.sum(Booking.num_bags)).filter_by(farmer_id=fid).scalar() or 0,
        confirmed_bookings=Booking.query.filter_by(farmer_id=fid, status='confirmed').count(),
        my_complaints=Complaint.query.filter_by(farmer_id=fid).count(),
        recent_bookings=Booking.query.filter_by(farmer_id=fid).order_by(Booking.created_at.desc()).limit(5).all())


@app.route('/user/ai-predictor', methods=['GET', 'POST'])
@farmer_required
def user_ai_predictor():
    result = None
    if request.method == 'POST':
        try:
            land_area = parse_float(request.form.get('land_area', current_user.land_area), 0.1, 1000)
        except ValueError:
            land_area = current_user.land_area
        crop_type = request.form.get('crop_type', current_user.crop_type)
        season = request.form.get('season', 'kharif')
        fertilizer = request.form.get('fertilizer', 'Urea')
        if fertilizer not in SUPPORTED_FERTILIZERS:
            fertilizer = 'Urea'
        result = {'bags': predict_bags(land_area, crop_type, season, fertilizer), 'land_area': land_area,
                  'crop_type': crop_type, 'season': season.title(), 'fertilizer': fertilizer}
    return render_template('user_ai_predictor.html', prediction_result=result)


def _seasonal_booked(farmer):
    return {s: booking_service.booked_bags(farmer.id, s) for s in booking_service.SEASONS}


@app.route('/user/booking', methods=['GET', 'POST'])
@farmer_required
def user_booking():
    if request.method == 'POST':
        raw_bags = request.form.get('num_bags', '1').strip()
        bags = int(raw_bags) if raw_bags.isdigit() and len(raw_bags) <= 6 else 0
        online = request.form.get('payment_method') == 'online'
        try:
            booking = booking_service.create_booking(
                current_user, request.form.get('season', ''), request.form.get('pesticide_name', ''), bags,
                booking_method='online', payment_method='online' if online else 'cod',
                status='pending' if online else 'confirmed')
        except BookingError as error:
            flash(booking_service.describe(error), 'error')
            return redirect(url_for('user_booking'))
        send_booking_confirmation(current_user, booking)
        if online:
            return redirect(url_for('payment_page', booking_id=booking.id))
        flash(f'Booking confirmed! {booking.num_bags} bags of {booking.pesticide_name} booked. '
              f'Payment on delivery.', 'success')
        return redirect(url_for('user_my_bookings'))

    initial_season = 'kharif'
    booked = _seasonal_booked(current_user)
    lim = booking_service.limits(current_user, initial_season)
    available = [{'pesticide_name': s.pesticide_name, 'remaining_bags': s.remaining_bags}
                 for s in booking_service.available_stock(current_user, initial_season)]
    return render_template(
        'user_booking.html', available_pesticides=available, initial_quota=lim['max_bags'],
        initial_season=initial_season, booked_kharif=booked['kharif'], booked_rabi=booked['rabi'],
        booked_zaid=booked['zaid'], transaction_limit=lim['per_booking'],
        seasonal_allotment=lim['seasonal_allotment'])


@app.route('/api/booking-data/<season>')
@login_required
def get_booking_data(season):
    season = season.lower()
    if season not in booking_service.SEASONS:
        return jsonify({'status': 'error', 'message': 'Unknown season'}), 400
    lim = booking_service.limits(current_user, season)
    return jsonify({
        'status': 'success', 'remaining_quota': lim['max_bags'],
        'seasonal_allotment': lim['seasonal_allotment'], 'booked': _seasonal_booked(current_user),
        'pesticides': [{'name': s.pesticide_name, 'remaining': s.remaining_bags}
                       for s in booking_service.available_stock(current_user, season)],
    })


def _own_booking_or_404(booking_id):
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.farmer_id != current_user.id:
        abort(404)
    return booking


def _booking_amount_paise(booking):
    if booking.amount_paise is not None:
        return booking.amount_paise
    stock = booking_service.find_stock(booking.farmer, booking.season, booking.pesticide_name)
    return booking.num_bags * to_paise(stock.price_per_bag if stock else 0)


@app.route('/payment/<int:booking_id>')
@farmer_required
def payment_page(booking_id):
    booking = _own_booking_or_404(booking_id)
    if booking.payment_method != 'online' or booking.payment_status in ('submitted', 'paid') \
            or booking.status == 'cancelled':
        flash('No payment is due for this booking.', 'info')
        return redirect(url_for('user_history'))
    if _booking_amount_paise(booking) <= 0:
        flash('The amount for this booking could not be determined. Please contact the administrator.', 'error')
        return redirect(url_for('user_history'))
    return render_template('payment_page.html', booking=booking,
                           amount=format_rupees(_booking_amount_paise(booking)))


@app.route('/payment/process', methods=['POST'])
@farmer_required
def process_payment():
    """Store the payment proof; an administrator verifies it. Nothing is marked paid automatically."""
    raw_id = request.form.get('booking_id', '')
    booking = _own_booking_or_404(int(raw_id)) if raw_id.isdigit() else abort(404)
    if booking.payment_method != 'online' or booking.payment_status in ('submitted', 'paid') \
            or booking.status == 'cancelled':
        flash('No payment is due for this booking.', 'info')
        return redirect(url_for('user_history'))
    if _booking_amount_paise(booking) <= 0:
        flash('The amount for this booking could not be determined. Please contact the administrator.', 'error')
        return redirect(url_for('user_history'))

    amount = format_rupees(_booking_amount_paise(booking))
    proof = request.files.get('payment_screenshot')
    try:
        if not proof or not proof.filename:
            raise UploadError('Please upload a payment screenshot to proceed.')
        filename = save_image_upload(proof, app.config['PAYMENT_PROOF_DIR'], f'booking{booking.id}')
    except UploadError as exc:
        return render_template('payment_page.html', booking=booking, amount=amount, error=str(exc))

    remove_private_file(app.config['PAYMENT_PROOF_DIR'], booking.payment_proof)
    booking.payment_proof = filename
    booking.payment_status = 'submitted'
    booking.amount_paise = _booking_amount_paise(booking)
    db.session.commit()
    return render_template('payment_success.html', booking=booking, amount=amount)


@app.route('/user/my-bookings')
@farmer_required
def user_my_bookings():
    return redirect(url_for('user_history'))


@app.route('/user/history')
@farmer_required
def user_history():
    bookings = Booking.query.filter_by(farmer_id=current_user.id).order_by(Booking.created_at.desc()).all()
    return render_template('user_history.html', bookings=bookings)


@app.route('/user/complaint', methods=['GET', 'POST'])
@farmer_required
def user_complaint():
    if request.method == 'POST':
        message = clean_text(request.form.get('message'), 2000)
        audio_file = request.files.get('audio_file')
        audio_name = None
        if audio_file and audio_file.filename and allowed_audio(audio_file.filename):
            audio_name = f"{uuid.uuid4().hex}_{secure_filename(audio_file.filename)}"
            audio_file.save(os.path.join(app.config['UPLOAD_FOLDER'], audio_name))
        if not message and not audio_name:
            flash('Please provide a text message or audio recording.', 'error')
            return redirect(url_for('user_complaint'))
        db.session.add(Complaint(farmer_id=current_user.id, message=message, audio_file=audio_name))
        db.session.commit()
        flash('Complaint submitted successfully. Admin will review it soon.', 'success')
        return redirect(url_for('user_complaint'))
    mine = Complaint.query.filter_by(farmer_id=current_user.id).order_by(Complaint.created_at.desc()).all()
    return render_template('user_complaint.html', my_complaints=mine)


@app.route('/user/delete-complaint/<int:id>', methods=['POST'])
@farmer_required
def user_delete_complaint(id):
    complaint = db.session.get(Complaint, id)
    if complaint and complaint.farmer_id == current_user.id:
        audio = complaint.audio_file
        db.session.delete(complaint)
        db.session.commit()
        remove_private_file(app.config['UPLOAD_FOLDER'], audio)
        flash('Complaint deleted successfully.', 'success')
    return redirect(url_for('user_complaint'))


@app.route('/user/delete-booking/<int:id>', methods=['POST'])
@farmer_required
def user_delete_booking(id):
    booking = db.session.get(Booking, id)
    if booking and booking.farmer_id == current_user.id:
        proof = booking.payment_proof
        try:
            booking_service.delete_booking(booking)
            db.session.commit()
            remove_private_file(app.config['PAYMENT_PROOF_DIR'], proof)
            central_stock.checkpoint_to_json()
            flash('Booking cancelled and stock restored successfully.', 'success')
        except Exception:
            db.session.rollback()
            log.exception("Could not cancel booking")
            flash('Could not cancel the booking. Please try again.', 'error')
    return redirect(url_for('user_history'))


@app.route('/user/stock-search')
@farmer_required
def user_stock_search():
    return render_template('user_stock_search.html')


# --- JSON APIs -----------------------------------------------------------------------------------------

@app.route('/api/stock-search')
def api_stock_search():
    village = request.args.get('village', '').strip()[:50]
    if len(village) < 2:
        return jsonify({'results': []})
    if not limiter.allow(f'stock-search:{client_ip()}', 60, 60):
        return jsonify({'results': [], 'error': 'Too many requests'}), 429
    results = Stock.query.filter(Stock.village.ilike(f'%{escape_like(village)}%', escape='\\'),
                                 Stock.remaining_bags > 0).limit(100).all()
    return jsonify({'results': [s.to_dict() for s in results]})


@app.route('/api/farmer-search')
@api_admin_required
def api_farmer_search():
    phone = request.args.get('phone', '').strip()
    farmer = Farmer.query.filter_by(phone=phone, role='farmer').first()
    if not farmer:
        return jsonify({'farmer': None})
    return jsonify({'farmer': {
        'id': farmer.id, 'name': farmer.name, 'village': farmer.village, 'land_area': farmer.land_area,
        'crop_type': farmer.crop_type, 'eligible_bags': farmer.eligible_bags}})


@app.route('/chatbot', methods=['POST'])
@login_required
def chatbot():
    question = clean_text((request.get_json(silent=True) or {}).get('question'), 500)
    if not question:
        return jsonify({'reply': 'Please ask a question.'})
    if not limiter.allow(f'chat:{current_user.id}', 20, 60):
        return jsonify({'reply': 'You are asking too fast. Please wait a moment.'}), 429
    return jsonify({'reply': get_chatbot_reply(question)})


@app.route('/predict', methods=['POST'])
@login_required
def predict():
    data = request.get_json(silent=True) or {}
    try:
        land_area = parse_float(data.get('land_area', current_user.land_area), 0.1, 1000)
    except ValueError:
        return jsonify({'error': 'land_area must be a number between 0.1 and 1000'}), 400
    fertilizer = data.get('fertilizer', 'Urea')
    if fertilizer not in SUPPORTED_FERTILIZERS:
        return jsonify({'error': f"fertilizer must be one of {', '.join(SUPPORTED_FERTILIZERS)}"}), 400
    from predictor import predict_bags_for_farmer
    return jsonify(predict_bags_for_farmer(
        acres=land_area, crop_name=data.get('crop_type', current_user.crop_type),
        max_allowed=current_user.eligible_bags, season=str(data.get('season', 'kharif')).lower(),
        fertilizer=fertilizer))


def _decode_image(data):
    """Decode a base64 data-URL/JPEG payload from the camera; None if invalid or oversized."""
    image = (data or {}).get('image')
    if not isinstance(image, str) or len(image) > 7_000_000:
        return None
    if ',' in image:
        image = image.split(',', 1)[1]
    try:
        return base64.b64decode(image, validate=True)
    except (binascii.Error, ValueError):
        return None


def _admin_face_reference():
    path = load_admin_details().get('face_image_path') or str(config.DATA_DIR / 'admin_face.png')
    return path if os.path.isabs(path) else str(config.BASE_DIR / path)


@app.route('/api/verify_admin_face', methods=['POST'])
def api_verify_admin_face():
    data = request.get_json(silent=True) or {}
    phone, admin_id = clean_text(data.get('phone'), 20), clean_text(data.get('admin_id'))
    if not limiter.allow(f'face-ip:{client_ip()}', 15, 600):
        return jsonify({'verified': False, 'error': 'Too many attempts. Please wait.'}), 429
    if not admin_credentials_match(phone, admin_id):
        return jsonify({'verified': False, 'error': 'Invalid administrator credentials.'}), 401
    if not app.config['ADMIN_FACE_REQUIRED']:
        return jsonify({'verified': True, 'skipped': True})
    image_bytes = _decode_image(data)
    if image_bytes is None:
        return jsonify({'verified': False, 'error': 'No valid image provided.'}), 400
    verified = face_verification.verify_against(_admin_face_reference(), image_bytes)
    if verified:
        session['admin_face'] = {'phone': phone, 'ts': time.time()}
    return jsonify({'verified': verified})


@app.route('/api/verify_farmer_face', methods=['POST'])
@api_admin_required
def api_verify_farmer_face():
    """Administrator-assisted face check of a farmer against the stored reference photo."""
    data = request.get_json(silent=True) or {}
    farmer = Farmer.query.filter_by(phone=clean_text(data.get('phone'), 20), role='farmer').first()
    if farmer is None or not farmer.image_file:
        return jsonify({'verified': False, 'error': 'No reference image registered for this farmer.'}), 404
    image_bytes = _decode_image(data)
    if image_bytes is None:
        return jsonify({'verified': False, 'error': 'No valid image provided.'}), 400
    reference = os.path.join(app.config['FARMER_PHOTO_DIR'], os.path.basename(farmer.image_file))
    return jsonify({'verified': face_verification.verify_against(reference, image_bytes)})


@app.route('/api/voice-booking', methods=['POST', 'OPTIONS'])
def voice_booking():
    """Telephony / AI voice-caller integration. JSON, form or query: phone, pin, season, bags[, fertilizer]."""
    if request.method == 'OPTIONS':
        return jsonify({"status": "ok"}), 200
    api_key = app.config['VOICE_API_KEY']
    if api_key and not constant_time_eq(request.headers.get('X-API-Key', ''), api_key):
        return jsonify({"success": False, "message": "Unauthorized."}), 401

    data = {}
    data.update(request.get_json(silent=True) or {})
    data.update(request.form.to_dict())
    data.update(request.args.to_dict())
    lowered = {str(k).lower().replace('_', ''): v for k, v in data.items()}

    phone = str(lowered.get('phone') or '').strip()
    pin = str(lowered.get('pin') or '').strip()
    season = str(lowered.get('season') or 'kharif').strip().lower()
    fertilizer = str(lowered.get('fertilizer') or '').strip()
    try:
        bags = int(str(lowered.get('bags') or '0').strip())
    except ValueError:
        bags = 0

    if not phone and not pin and bags <= 0:  # the vendor's "Test API" button sends nothing
        return jsonify({"success": True, "message": "AgroShield gateway connection test successful."}), 200
    if not PHONE_RE.match(phone) or not pin or bags <= 0:
        return jsonify({"success": False, "message": "phone, pin and a positive number of bags are required."}), 400

    keys = (f'voice-fail-phone:{phone}', f'voice-fail-ip:{client_ip()}')
    if any(limiter.is_blocked(k, 5, 900) for k in keys):
        return jsonify({"success": False, "message": "Too many failed attempts. Try again later."}), 429
    farmer = Farmer.query.filter_by(phone=phone, role='farmer').first()
    if farmer is None or farmer.is_active is False or not check_password_hash(farmer.password_hash, pin):
        for k in keys:
            limiter.record(k, 900)
        return jsonify({"success": False, "message": "Invalid phone number or PIN."}), 401
    for k in keys:
        limiter.clear(k)

    if not fertilizer:
        options = booking_service.available_stock(farmer, season)
        if len(options) == 1:
            fertilizer = options[0].pesticide_name
        elif options:
            error = BookingError('ambiguous_fertilizer', options=', '.join(s.pesticide_name for s in options))
            return jsonify({"success": False, "message": booking_service.describe(error)}), 400

    try:
        booking = booking_service.create_booking(
            farmer, season, fertilizer, bags, booking_method='voice', payment_method='cod', status='confirmed')
    except BookingError as error:
        code = {'no_stock': 404, 'insufficient_stock': 409, 'per_booking_cap': 403, 'quota_total': 403,
                'quota_season': 403}.get(error.code, 400)
        return jsonify({"success": False, "message": booking_service.describe(error)}), code
    return jsonify({"success": True, "message": (
        f"Namaste {farmer.name}! Your booking for {booking.num_bags} bags of {booking.pesticide_name} "
        f"in the {booking.season.title()} season is confirmed.")})


app.register_blueprint(whatsapp_bot.bp)

init_data()

if __name__ == '__main__':
    app.run(host=os.environ.get('HOST', '127.0.0.1'), debug=config.DEBUG)
