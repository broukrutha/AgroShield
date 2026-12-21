"""Reset a farmer's PIN.

    python -m scripts.reset_farmer_pin <phone>

The new PIN is typed at a hidden prompt and is never printed or logged.
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

from app import app
from models.farmer import Farmer, db
from security import PHONE_RE, PIN_RE


def main(argv):
    if len(argv) != 2 or not PHONE_RE.match(argv[1]):
        print("usage: python -m scripts.reset_farmer_pin <10-digit phone>")
        return 2
    with app.app_context():
        farmer = Farmer.query.filter_by(phone=argv[1], role='farmer').first()
        if farmer is None:
            print("No farmer with that phone number.")
            return 1
        pin = getpass.getpass(f"New PIN for {farmer.name} (4-6 digits): ").strip()
        if not PIN_RE.match(pin):
            print("PIN must be 4 to 6 digits.")
            return 1
        farmer.password_hash = generate_password_hash(pin)
        db.session.commit()
        print("PIN updated.")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
