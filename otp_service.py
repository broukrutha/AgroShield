"""Login OTPs: generated with `secrets`, stored server-side as an HMAC, single use,
expiring, attempt-limited and rate-limited. The code never touches the session cookie."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from flask import current_app

from models.farmer import OtpChallenge, db, utcnow


class OtpCooldown(Exception):
    def __init__(self, retry_after):
        super().__init__("cooldown")
        self.retry_after = retry_after


def _digest(purpose, phone, code):
    key = current_app.config["SECRET_KEY"].encode("utf-8")
    return hmac.new(key, f"{purpose}:{phone}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def issue_otp(phone, purpose):
    """Create a fresh OTP for (phone, purpose) and return the plaintext code to deliver."""
    cfg = current_app.config
    now = utcnow()
    last = (OtpChallenge.query.filter_by(phone=phone, purpose=purpose)
            .order_by(OtpChallenge.created_at.desc()).first())
    if last is not None:
        age = (now - last.created_at).total_seconds()
        if age < cfg["OTP_RESEND_COOLDOWN_SECONDS"]:
            raise OtpCooldown(int(cfg["OTP_RESEND_COOLDOWN_SECONDS"] - age) + 1)
    OtpChallenge.query.filter_by(phone=phone, purpose=purpose, consumed=False).update({"consumed": True})
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.session.add(OtpChallenge(
        phone=phone, purpose=purpose, code_hmac=_digest(purpose, phone, code),
        created_at=now, expires_at=now + timedelta(seconds=cfg["OTP_TTL_SECONDS"]),
    ))
    db.session.commit()
    return code


def verify_otp(phone, purpose, code):
    """Return one of: 'ok', 'missing', 'expired', 'locked', 'invalid'. A correct code is consumed."""
    cfg = current_app.config
    code = (code or "").strip()
    challenge = (OtpChallenge.query.filter_by(phone=phone, purpose=purpose, consumed=False)
                 .order_by(OtpChallenge.created_at.desc()).first())
    if challenge is None:
        return "missing"
    if utcnow() > challenge.expires_at:
        challenge.consumed = True
        db.session.commit()
        return "expired"
    if challenge.attempts >= cfg["OTP_MAX_ATTEMPTS"]:
        challenge.consumed = True
        db.session.commit()
        return "locked"
    challenge.attempts += 1
    if hmac.compare_digest(challenge.code_hmac, _digest(purpose, phone, code)):
        challenge.consumed = True
        db.session.commit()
        return "ok"
    if challenge.attempts >= cfg["OTP_MAX_ATTEMPTS"]:
        challenge.consumed = True
        db.session.commit()
        return "locked"
    db.session.commit()
    return "invalid"
