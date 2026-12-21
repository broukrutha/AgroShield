# AgroShield

Fertilizer distribution and farmer-support platform: farmers check eligibility, book subsidised
fertilizer from village stock (web, WhatsApp or a voice/IVR API), and administrators manage farmers,
stock, payments and complaints.

> Academic project by **R Broukrutha** (B.Tech, GRIET). It is a working prototype, not a certified
> government system. See [Known limitations](#known-limitations).

## What it does

| Area | Details |
| --- | --- |
| Farmers | Register, log in with phone + PIN, see eligibility, book fertilizer by season, view history, file complaints (text or audio), search village stock, chat with an assistant. |
| Administrators | Dashboard, farmers (add / edit / delete), bookings, stock by village, complaints, payment-proof review, central stock hub. |
| Channels | Web app, WhatsApp bot (Cloud API webhook), voice/IVR JSON API. All three create bookings through one function (`booking_service.create_booking`), so the rules are identical everywhere. |
| Allocation | Deterministic government-style rates per acre, crop and fertilizer (`allocation.py`). The RandomForest in `train_model.py` is an offline demo and is **not** used at runtime. |

## Quick start

```bash
git clone https://github.com/broukrutha/AgroShield.git
cd AgroShield
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt                       # includes face verification (heavy: TensorFlow)
# or, without face verification / admin face check:  pip install -r requirements-core.txt

cp .env.example .env                                  # then edit .env
python app.py                                         # http://127.0.0.1:5000
```

For local development set these in `.env`:

```
DEV_OTP_CONSOLE=1        # print the admin OTP to the console instead of sending it by Telegram
ADMIN_FACE_REQUIRED=0    # skip the server-side face match (needs DeepFace + a camera otherwise)
FLASK_DEBUG=1
```

Never enable `FLASK_DEBUG` on a server that is reachable from the internet (the Werkzeug debugger
allows remote code execution). `app.py` binds to `127.0.0.1` unless `HOST` is set.

The first start creates the database and a `data/` directory (SQLite database, private uploads, JSON
ledgers). Nothing in `data/` is committed.

### First administrator

Copy `seed/admin_details.example.json` to `data/admin_details.json` and edit it (name, phone,
`admin_id`, village, district, `face_image_path`). The admin account is synchronised from that file at
start-up and has no password. Administrator login is phone + admin ID, then an OTP sent to the
configured Telegram chat, then a face match against the photo at `face_image_path`.

## Configuration

All configuration comes from environment variables (`.env` is loaded automatically). See
`.env.example` for the complete, documented list. The important ones:

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Flask session signing. If unset a random key is generated per start (sessions do not survive restarts) and a warning is logged. |
| `DATABASE_URL`, `AGROSHIELD_DATA_DIR` | Database location and runtime data directory. |
| `TELEGRAM_BOT_TOKEN`, `ADMIN_CHAT_ID` | Where admin login OTPs are delivered. |
| `DEV_OTP_CONSOLE` | Development only: log OTPs when Telegram is not configured. |
| `ADMIN_FACE_REQUIRED` | Default on. Server-side face check for administrator login. |
| `CENTRAL_HUB_PIN`, `CENTRAL_HUB_PASSWORD` | Second factor for central stock edits. Edits are disabled while these are empty. |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` | WhatsApp Cloud API. The webhook rejects every request until the app secret is set, and verifies `X-Hub-Signature-256`. |
| `VOICE_API_KEY` | Optional shared secret (`X-API-Key`) for the voice API. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Assistant. Without a key the assistant answers that it is unavailable. |
| `MAIL_*` | Optional email notifications (use an app password). |
| `TRUST_PROXY`, `TRUSTED_ORIGINS` | Set when running behind ngrok / nginx. |

## Booking rules

Applied identically for web, WhatsApp and voice:

* at most **1 bag per acre** in a single booking;
* at most **3 bags per acre** per season, and never more than the farmer's total eligibility;
* cancelled bookings do not count against the quota;
* stock is reserved with a single conditional `UPDATE`, so two simultaneous bookings cannot oversell;
* money is stored as integer paise (`amount_paise`).

`allocation.py` uses `Decimal` with half-up rounding. An unknown fertilizer raises an error instead of
silently using a default rate.

## Payments

Online payment is a UPI screenshot flow, not a payment gateway:

1. The farmer books with payment method *online*; the booking is `pending / pending`.
2. The farmer pays by UPI and uploads the screenshot (validated by extension and magic bytes, stored
   outside `static/`).
3. The booking moves to `submitted`. **Nothing is marked paid automatically.**
4. An administrator opens the proof under *Bookings* and approves (`paid`) or rejects it.

Cash on delivery bookings are confirmed immediately.

## Security model

* No secrets in the repository; `.env` and `data/` are git-ignored.
* Passwords/PINs are hashed; PIN and OTP attempts are rate limited.
* Admin OTPs are generated with `secrets`, stored only as an HMAC in the database, expire, and are
  never placed in the session cookie.
* Role checks are server-side (`admin_required`, `farmer_required`); the farmer tab cannot sign in an
  administrator.
* State-changing actions are POST-only, with an Origin check and `SameSite=Lax` cookies.
* Uploaded photos, audio and payment proofs are served only through authenticated routes.
* Security headers on every response; `/health` for uptime checks.
* Logs never contain message bodies, PINs or OTPs.

## Scripts

```bash
python -m scripts.reset_farmer_pin <phone>     # prompts for the new PIN (hidden)
python -m scripts.dedupe_stock                 # report duplicate stock rows
python -m scripts.dedupe_stock --apply         # merge them
python train_model.py                          # optional demo model (needs requirements-extras.txt)
```

## Development

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

CI (`.github/workflows/ci.yml`) runs the same two commands on every push and pull request. The tests
cover allocation maths, OTP and login flows, booking rules and concurrency, payment verification,
access control, the voice API and the WhatsApp webhook.

## Project layout

```
app.py                Flask app, routes, start-up
config.py             Environment-driven configuration
booking_service.py    The single place bookings are created / cancelled
allocation.py         Per-acre rate calculation
otp_service.py        Server-side OTP issue / verify
security.py          Validators, rate limiter, safe uploads
whatsapp_bot.py       WhatsApp webhook blueprint
central_stock.py      Central stock JSON <-> database sync
face_verification.py  Optional DeepFace check (fails closed)
models/               SQLAlchemy models
templates/, static/   UI
scripts/              Operational helpers
seed/                 Example (fake) seed files
tests/                pytest suite
```

## Upgrading from the original version

* Secrets that used to be committed (API keys, bot and WhatsApp tokens, mail password, `SECRET_KEY`)
  are **still in git history**. Treat them as compromised and rotate every one of them.
* Move your own runtime files (`credentials.json`, `farmer_details.json`, `admin_details.json`,
  face photos, uploads, `database.db`) into `data/` before switching branches; they are no longer
  tracked. Old copies stay available with `git show main:<path>`.
* Existing databases are migrated in place at start-up (new payment columns and the OTP table).
* Registered PINs keep working. Online bookings that were previously auto-marked paid stay as they are.

## Known limitations

* Aadhaar numbers are stored in the database as entered; encrypt or tokenise them before real use.
* Online bookings that are never paid keep their stock reserved until cancelled or deleted.
* The payment QR (`static/my_qr.png`) is a sample image; replace it with your own UPI QR.
* Face verification needs TensorFlow/DeepFace and a camera; it is optional only in development.
* The default Gemini model name is configurable and not verified against your account.
* SQLite is fine for a single server; use `DATABASE_URL` with PostgreSQL for more.

## Author

**R Broukrutha** - B.Tech (3rd year), Gokaraju Rangaraju Institute of Engineering & Technology (GRIET)
