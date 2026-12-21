"""WhatsApp Cloud API chatbot (book fertilizer, check status) as a Flask blueprint.

Security model
* The webhook only accepts POSTs signed by Meta (X-Hub-Signature-256, HMAC-SHA256 of the
  raw body with WHATSAPP_APP_SECRET). Without the secret configured the webhook is disabled.
* Message bodies are never logged: they contain farmers' PINs.
* PIN guessing is rate limited per WhatsApp sender and per phone number.
* Conversation state is kept in memory with an idle timeout (lost on restart; single process).
"""
import hashlib
import hmac
import logging
import threading
import time

import requests
from flask import Blueprint, current_app, request
from werkzeug.security import check_password_hash

import booking_service
from models.booking import Booking
from models.farmer import Farmer, db
from security import constant_time_eq, limiter

log = logging.getLogger(__name__)

bp = Blueprint("whatsapp", __name__)

SESSION_IDLE_SECONDS = 30 * 60
MAX_SESSIONS = 5000
PIN_FAILURE_LIMIT = 5
PIN_FAILURE_WINDOW = 15 * 60

_sessions = {}
_sessions_lock = threading.Lock()

BOT_MESSAGES = {
    'en': {
        'welcome': "🙏 *Namaste! Welcome to AgroShield* 🌾\n\nChoose your language:\n1️⃣ English\n2️⃣ Hindi\n3️⃣ Telugu",
        'ask_phone': "📱 Enter your registered phone number:\n\n💡 _Type 0 to cancel_",
        'phone_not_found': "❌ *Phone number not found*. Try again.\n\n💡 _Type 0 to cancel_",
        'ask_pin': "🔐 Enter your *6-digit Security PIN*:\n\n💡 _Type 0 to cancel_",
        'incorrect_pin': "❌ *Incorrect PIN*. Please try again.\n\n💡 _Type 0 to cancel_",
        'profile': "🙏 *Namaste {name}!* 🌾\n\nWelcome to *AgroShield Smart Pesticide System* 🚜\n\n👤 *Farmer Profile:*\n📍 Village: {village}\n🌱 Crop Type: {crop_type}\n📦 Eligible Bags: {eligible}\n\n👇 *Choose an option:*\n1️⃣ 📦 Book\n2️⃣ 📊 Status\n3️⃣ 🆘 Help\n4️⃣ 🚪 Logout",
        'select_season': "🌦️ *Select Season:*\n\n1️⃣ Kharif\n2️⃣ Rabi\n3️⃣ Zaid (Summer)\n\n✍️ Type season name\n💡 _Type 0 to cancel_",
        'no_stock': "❌ No stock available",
        'available_pesticides': "📦 *Available Pesticides ({season}):*\n\n{list}\n\n✍️ Type pesticide name\n💡 _Type 0 to cancel_",
        'invalid_pesticide': "❌ Invalid pesticide\n\n💡 _Type 0 to cancel_",
        'enter_bags': "📦 Enter number of bags (Max: {max})\n\n💡 _Type 0 to cancel_",
        'quota_exceeded': "❌ Only {remaining} bags allowed for {season}\n\n💡 _Type 0 to cancel_",
        'insufficient_stock': "❌ Only {stock} bags available\n\n💡 _Type 0 to cancel_",
        'booking_confirmed': "✅ *Booking Confirmed!*\n\n🌾 {pesticide}\n📦 Bags: {bags}\n🌦️ Season: {season}\n\n👇 Menu:\n1️⃣ Book\n2️⃣ Status\n3️⃣ Help\n4️⃣ Logout",
        'no_bookings': "📭 No bookings yet",
        'history_header': "📊 *Your Booking Details:*\n\n",
        'help': "🆘 *Help Menu*\n\n1️⃣ Book → Book pesticides\n2️⃣ Status → View bookings\n4️⃣ Logout → Exit account\n\n💡 _Type 0 or cancel anytime to exit_",
        'logout': "👋 Logged out successfully",
        'invalid_option': "❌ Invalid option",
        'session_ended': "👋 Session ended. Type *Hi* to start again."
    },
    'hi': {
        'welcome': "🙏 *नमस्ते! एग्रोशील्ड में आपका स्वागत है* 🌾\n\nअपनी भाषा चुनें:\n1️⃣ English\n2️⃣ हिंदी\n3️⃣ తెలుగు",
        'ask_phone': "📱 अपना पंजीकृत फ़ोन नंबर दर्ज करें:\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'phone_not_found': "❌ *फ़ोन नंबर नहीं मिला*। पुनः प्रयास करें।\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'ask_pin': "🔐 अपना *6 अंकों का सुरक्षा पिन* दर्ज करें:\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'incorrect_pin': "❌ *गलत पिन*। कृपया पुनः प्रयास करें।\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'profile': "🙏 *नमस्ते {name}!* 🌾\n\n*एग्रोशील्ड स्मार्ट कीटनाशक प्रणाली* में आपका स्वागत है 🚜\n\n👤 *किसान प्रोफ़ाइल:*\n📍 गाँव: {village}\n🌱 फसल का प्रकार: {crop_type}\n📦 पात्र बैग: {eligible}\n\n👇 *एक विकल्प चुनें:*\n1️⃣ 📦 बुक करें\n2️⃣ 📊 स्थिति\n3️⃣ 🆘 सहायता\n4️⃣ 🚪 लॉगआउट",
        'select_season': "🌦️ *सीजन चुनें:*\n\n1️⃣ खरीफ\n2️⃣ रबी\n3️⃣ जायद (गर्मी)\n\n✍️ सीजन का नाम टाइप करें\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'no_stock': "❌ कोई स्टॉक उपलब्ध नहीं है",
        'available_pesticides': "📦 *उपलब्ध कीटनाशक ({season}):*\n\n{list}\n\n✍️ कीटनाशक का नाम टाइप करें\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'invalid_pesticide': "❌ अमान्य कीटनाशक\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'enter_bags': "📦 बैगों की संख्या दर्ज करें (अधिकतम: {max})\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'quota_exceeded': "❌ {season} के लिए केवल {remaining} बैग की अनुमति है\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'insufficient_stock': "❌ केवल {stock} बैग उपलब्ध हैं\n\n💡 _रद्द करने के लिए 0 टाइप करें_",
        'booking_confirmed': "✅ *बुकिंग की पुष्टि हो गई!*\n\n🌾 {pesticide}\n📦 बैग: {bags}\n🌦️ सीजन: {season}\n\n👇 मेनू:\n1️⃣ बुक करें\n2️⃣ स्थिति\n3️⃣ सहायता\n4️⃣ लॉगआउट",
        'no_bookings': "📭 अभी तक कोई बुकिंग नहीं",
        'history_header': "📊 *आपके बुकिंग विवरण:*\n\n",
        'help': "🆘 *सहायता मेनू*\n\n1️⃣ बुक → कीटनाशक बुक करें\n2️⃣ स्थिति → बुकिंग देखें\n4️⃣ लॉगआउट → खाता बंद करें\n\n💡 _बाहर निकलने के लिए 0 टाइप करें_",
        'logout': "👋 सफलतापूर्वक लॉगआउट किया गया",
        'invalid_option': "❌ अमान्य विकल्प",
        'session_ended': "👋 सत्र समाप्त हुआ। फिर से शुरू करने के लिए *Hi* टाइप करें।"
    },
    'te': {
        'welcome': "🙏 *నమస్తే! ఆగ్రోషీల్డ్‌కు స్వాగతం* 🌾\n\nమీ భాషను ఎంచుకోండి:\n1️⃣ English\n2️⃣ హిందీ\n3️⃣ తెలుగు",
        'ask_phone': "📱 మీ రిజిస్టర్డ్ ఫోన్ నంబర్‌ను నమోదు చేయండి:\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'phone_not_found': "❌ *ఫోన్ నంబర్ కనుగొనబడలేదు*. మళ్ళీ ప్రయత్నించండి.\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'ask_pin': "🔐 మీ *6 అంకెల భద్రతా పిన్* నమోదు చేయండి:\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'incorrect_pin': "❌ *తప్పు పిన్*. దయచేసి మళ్ళీ ప్రయత్నించండి.\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'profile': "🙏 *నమస్తే {name}!* 🌾\n\n*ఆగ్రోషీల్డ్ స్మార్ట్ పెస్టిసైడ్ సిస్టమ్*కు స్వాగతం 🚜\n\n👤 *రైతు ప్రొఫైల్:*\n📍 గ్రామం: {village}\n🌱 పంట రకం: {crop_type}\n📦 అర్హత కలిగిన బ్యాగులు: {eligible}\n\n👇 *ఒక ఎంపికను ఎంచుకోండి:*\n1️⃣ 📦 బుక్ చేయండి\n2️⃣ 📊 స్థితి\n3️⃣ 🆘 సహాయం\n4️⃣ 🚪 లాగౌట్",
        'select_season': "🌦️ *సీజన్ ఎంచుకోండి:*\n\n1️⃣ ఖరీఫ్\n2️⃣ రబీ\n3️⃣ జైద్ (వేసవి)\n\n✍️ సీజన్ పేరు టైప్ చేయండి\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'no_stock': "❌ స్టాక్ అందుబాటులో లేదు",
        'available_pesticides': "📦 *అందుబాటులో ఉన్న పురుగుమందులు ({season}):*\n\n{list}\n\n✍️ పురుగుమందు పేరు టైప్ చేయండి\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'invalid_pesticide': "❌ చెల్లని పురుగుమందు\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'enter_bags': "📦 బ్యాగుల సంఖ్యను నమోదు చేయండి (గరిష్టంగా: {max})\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'quota_exceeded': "❌ {season} కోసం కేవలం {remaining} బ్యాగులు మాత్రమే అనుమతించబడతాయి\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'insufficient_stock': "❌ కేవలం {stock} బ్యాగులు మాత్రమే అందుబాటులో ఉన్నాయి\n\n💡 _రద్దు చేయడానికి 0 టైప్ చేయండి_",
        'booking_confirmed': "✅ *బుకింగ్ ధృవీకరించబడింది!*\n\n🌾 {pesticide}\n📦 బ్యాగులు: {bags}\n🌦️ సీజన్: {season}\n\n👇 మెనూ:\n1️⃣ బుక్ చేయండి\n2️⃣ స్థితి\n3️⃣ సహాయం\n4️⃣ లాగౌట్",
        'no_bookings': "📭 ఇంకా బుకింగ్‌లు లేవు",
        'history_header': "📊 *మీ బుకింగ్ వివరాలు:*\n\n",
        'help': "🆘 *సహాయం మెనూ*\n\n1️⃣ బుక్ → పురుగుమందులను బుక్ చేయండి\n2️⃣ స్థితి → బుకింగ్‌లను చూడండి\n4️⃣ లాగౌట్ → ఖాతా నుండి నిష్క్రమించండి\n\n💡 _నిష్క్రమించడానికి 0 టైప్ చేయండి_",
        'logout': "👋 విజయవంతంగా లాగౌట్ అయ్యారు",
        'invalid_option': "❌ చెల్లని ఎంపిక",
        'session_ended': "👋 సెషన్ ముగిసింది. మళ్ళీ ప్రారంభించడానికి *Hi* అని టైప్ చేయండి."
    }
}


CANCEL_WORDS = {"cancel", "logout", "exit", "quit", "0"}
START_WORDS = {"hi", "hello", "start", "namaste"}


def _get_session(sender):
    now = time.monotonic()
    with _sessions_lock:
        if len(_sessions) > MAX_SESSIONS:
            for key in [k for k, v in _sessions.items() if now - v["ts"] > SESSION_IDLE_SECONDS]:
                _sessions.pop(key, None)
            while len(_sessions) > MAX_SESSIONS:
                _sessions.pop(next(iter(_sessions)))
        sess = _sessions.get(sender)
        if sess and now - sess["ts"] > SESSION_IDLE_SECONDS:
            _sessions.pop(sender, None)
            sess = None
        if sess:
            sess["ts"] = now
        return sess


def _new_session(sender, **values):
    sess = {"ts": time.monotonic(), "state": None, "lang": "en"}
    sess.update(values)
    with _sessions_lock:
        _sessions[sender] = sess
    return sess


def _end_session(sender):
    with _sessions_lock:
        _sessions.pop(sender, None)


def send_whatsapp_message(to, text):
    token = current_app.config.get("WHATSAPP_ACCESS_TOKEN")
    phone_id = current_app.config.get("WHATSAPP_PHONE_NUMBER_ID")
    if not token or not phone_id:
        log.warning("WhatsApp send skipped: WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set")
        return False
    try:
        response = requests.post(
            f"https://graph.facebook.com/v18.0/{phone_id}/messages",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}},
            timeout=10,
        )
        if response.status_code != 200:
            log.warning("WhatsApp API returned HTTP %s", response.status_code)
        return response.status_code == 200
    except requests.RequestException:
        log.warning("WhatsApp API request failed")
        return False


def _signature_ok(secret, raw_body, header):
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):])


@bp.route("/webhook", methods=["GET", "POST"])
def webhook():
    cfg = current_app.config
    if request.method == "GET":
        verify_token = cfg.get("WHATSAPP_VERIFY_TOKEN")
        given = request.args.get("hub.verify_token", "")
        if verify_token and request.args.get("hub.mode") == "subscribe" and constant_time_eq(given, verify_token):
            return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
        return "Verification failed", 403

    secret = cfg.get("WHATSAPP_APP_SECRET")
    if not secret:
        return "WhatsApp webhook is not configured", 503
    if not _signature_ok(secret, request.get_data(), request.headers.get("X-Hub-Signature-256", "")):
        return "Invalid signature", 403

    data = request.get_json(silent=True) or {}
    try:
        value = data["entry"][0]["changes"][0]["value"]
        message = value["messages"][0]
        body = message["text"]["body"]
        sender = str(message["from"])
    except (KeyError, IndexError, TypeError):
        return "ok", 200  # delivery receipts, media, etc.

    try:
        reply = handle_message(sender, body.strip().lower())
    except Exception:
        db.session.rollback()
        log.exception("WhatsApp handler error")
        return "ok", 200
    if reply:
        send_whatsapp_message(sender, reply)
    return "ok", 200


def _farmer_for(sess):
    farmer = db.session.get(Farmer, sess.get("farmer_id")) if sess.get("farmer_id") else None
    if farmer is None or not farmer.is_active or farmer.role != "farmer":
        return None
    return farmer


def _season_from(msg):
    if msg in ("kharif", "1"):
        return "kharif"
    if msg in ("rabi", "2"):
        return "rabi"
    if msg in ("zaid", "3", "summer"):
        return "zaid"
    return None


def _booking_error_reply(lang, error, season):
    msgs = BOT_MESSAGES[lang]
    if error.code in ("quota_total", "quota_season"):
        return msgs["quota_exceeded"].format(remaining=error.params["remaining"], season=season)
    if error.code == "insufficient_stock":
        return msgs["insufficient_stock"].format(stock=error.params["available"])
    if error.code == "no_stock":
        return msgs["no_stock"]
    return "❌ " + booking_service.describe(error) + "\n\n💡 _Type 0 to cancel_"


def handle_message(sender, msg):
    """Advance the conversation for *sender* and return the reply text (or None)."""
    sess = _get_session(sender)
    lang = sess["lang"] if sess else "en"
    state = sess["state"] if sess else None

    if msg in CANCEL_WORDS:
        _end_session(sender)
        return BOT_MESSAGES[lang]["session_ended"]

    if msg in START_WORDS:
        _new_session(sender, state="select_lang")
        return BOT_MESSAGES["en"]["welcome"]

    if sess is None:
        return BOT_MESSAGES["en"]["session_ended"]

    messages = BOT_MESSAGES[lang]

    if state == "select_lang":
        chosen = {"1": "en", "english": "en", "en": "en", "2": "hi", "hindi": "hi", "hi": "hi",
                  "3": "te", "telugu": "te", "te": "te"}.get(msg)
        if chosen is None:
            return "❌ Invalid choice. Please choose 1, 2 or 3.\n\n1️⃣ English\n2️⃣ Hindi\n3️⃣ Telugu"
        sess.update(lang=chosen, state="awaiting_phone")
        return BOT_MESSAGES[chosen]["ask_phone"]

    if state == "awaiting_phone":
        if limiter.is_blocked(f"wa-pin:{sender}", PIN_FAILURE_LIMIT, PIN_FAILURE_WINDOW):
            return "⛔ Too many attempts. Please try again later."
        farmer = Farmer.query.filter_by(phone=msg, role="farmer").first()
        if farmer is None:
            limiter.record(f"wa-pin:{sender}", PIN_FAILURE_WINDOW)
            return messages["phone_not_found"]
        sess.update(phone=msg, state="awaiting_password")
        return messages["ask_pin"]

    if state == "awaiting_password":
        phone = sess.get("phone")
        keys = (f"wa-pin:{sender}", f"wa-pin-phone:{phone}")
        if any(limiter.is_blocked(k, PIN_FAILURE_LIMIT, PIN_FAILURE_WINDOW) for k in keys):
            return "⛔ Too many attempts. Please try again later."
        farmer = Farmer.query.filter_by(phone=phone, role="farmer").first()
        if farmer and farmer.is_active and check_password_hash(farmer.password_hash, msg):
            for k in keys:
                limiter.clear(k)
            sess.update(farmer_id=farmer.id, state="menu")
            return messages["profile"].format(
                name=farmer.name or "Farmer", village=farmer.village or "N/A",
                crop_type=farmer.crop_type or "N/A", eligible=farmer.eligible_bags or 0)
        for k in keys:
            limiter.record(k, PIN_FAILURE_WINDOW)
        return messages["incorrect_pin"]

    farmer = _farmer_for(sess)
    if farmer is None:
        _end_session(sender)
        return BOT_MESSAGES["en"]["session_ended"]

    if state == "menu":
        if msg in ("1", "book"):
            sess["state"] = "select_season"
            return messages["select_season"]
        if msg in ("2", "status"):
            bookings = Booking.query.filter_by(farmer_id=farmer.id).order_by(Booking.created_at.desc()).limit(10).all()
            if not bookings:
                return messages["no_bookings"]
            reply = messages["history_header"]
            for b in bookings:
                date = b.created_at.strftime("%d-%m-%Y") if b.created_at else "N/A"
                reply += ("━━━━━━━━━━━━━━━\n"
                          f"🌾 {b.pesticide_name}\n📦 {b.num_bags}\n📅 {date}\n"
                          f"🌦️ {b.season}\n📌 {b.status}\n"
                          "━━━━━━━━━━━━━━━\n\n")
            return reply
        if msg in ("3", "help"):
            return messages["help"]
        if msg in ("4", "logout"):
            _end_session(sender)
            return messages["logout"]
        return messages["invalid_option"]

    if state == "select_season":
        season = _season_from(msg)
        if season is None:
            return messages["invalid_option"]
        stocks = booking_service.available_stock(farmer, season)
        if not stocks:
            return messages["no_stock"]
        sess.update(season=season, state="select_pesticide")
        listing = "".join(f"{i}. {s.pesticide_name} ({s.remaining_bags})\n" for i, s in enumerate(stocks, 1))
        return messages["available_pesticides"].format(season=season.title(), list=listing)

    if state == "select_pesticide":
        stocks = booking_service.available_stock(farmer, sess["season"])
        chosen = None
        if msg.isdigit() and 1 <= int(msg) <= len(stocks):
            chosen = stocks[int(msg) - 1]
        else:
            chosen = next((s for s in stocks if s.pesticide_name.strip().lower() == msg), None)
        if chosen is None:
            return messages["invalid_pesticide"]
        sess.update(pesticide=chosen.pesticide_name, state="enter_bags")
        return messages["enter_bags"].format(max=booking_service.limits(farmer, sess["season"])["per_booking"])

    if state == "enter_bags":
        if not msg.isdigit() or int(msg) <= 0 or len(msg) > 6:
            return "❌ Please enter a valid number of bags.\n\n💡 _Type 0 to cancel_"
        try:
            booking = booking_service.create_booking(
                farmer, sess["season"], sess["pesticide"], int(msg),
                booking_method="whatsapp", payment_method="cod", status="confirmed")
        except booking_service.BookingError as error:
            return _booking_error_reply(lang, error, sess["season"])
        sess["state"] = "menu"
        return messages["booking_confirmed"].format(
            pesticide=booking.pesticide_name, bags=booking.num_bags, season=booking.season)

    return messages["session_ended"]
