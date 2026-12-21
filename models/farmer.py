from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def utcnow():
    """Naive UTC timestamp (datetime.utcnow() is deprecated since Python 3.12)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Farmer(db.Model):
    __tablename__ = 'farmers'
    id            = db.Column(db.Integer, primary_key=True)
    name          = db.Column(db.String(100), nullable=False)
    phone         = db.Column(db.String(10), unique=True, nullable=False)
    aadhaar       = db.Column(db.String(12), unique=True, nullable=True)  # 12-digit Aadhaar
    password_hash = db.Column(db.String(200), nullable=False)  # hash of the PIN
    email         = db.Column(db.String(120), nullable=True)
    village       = db.Column(db.String(100), nullable=False)
    district      = db.Column(db.String(100), nullable=False)
    land_area     = db.Column(db.Float, nullable=False)
    crop_type     = db.Column(db.String(50), nullable=False)
    eligible_bags = db.Column(db.Integer, default=0)
    image_file    = db.Column(db.String(255), nullable=True)
    role          = db.Column(db.String(10), default='farmer')
    is_active     = db.Column(db.Boolean, default=True)
    created_at    = db.Column(db.DateTime, default=utcnow)

    bookings   = db.relationship('Booking',   backref='farmer', lazy=True, cascade='all, delete-orphan')
    complaints = db.relationship('Complaint', backref='farmer', lazy=True, cascade='all, delete-orphan')

    # Flask-Login required properties
    @property
    def is_authenticated(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_id(self):
        return str(self.id)


class AuditLog(db.Model):
    __tablename__ = 'audit_logs'
    id         = db.Column(db.Integer, primary_key=True)
    action     = db.Column(db.String(200))
    reason     = db.Column(db.Text)
    done_by    = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, default=utcnow)


class OtpChallenge(db.Model):
    """Server-side login OTP. Only an HMAC of the code is stored; the code itself is
    never placed in the (client-readable) session cookie."""
    __tablename__ = 'otp_challenges'
    id         = db.Column(db.Integer, primary_key=True)
    phone      = db.Column(db.String(20), nullable=False, index=True)
    purpose    = db.Column(db.String(10), nullable=False)  # 'farmer' | 'admin'
    code_hmac  = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts   = db.Column(db.Integer, default=0, nullable=False)
    consumed   = db.Column(db.Boolean, default=False, nullable=False)
