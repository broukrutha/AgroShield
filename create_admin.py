"""
Run this file ONCE to create the admin account:
    python create_admin.py
"""
from app import app
from models.farmer import db, Farmer
from werkzeug.security import generate_password_hash

with app.app_context():
    db.create_all()

    # Delete old admin if exists
    old = Farmer.query.filter_by(phone='admin').first()
    if old:
        db.session.delete(old)
        db.session.commit()
        print("Old admin deleted.")

    # Create fresh admin
    admin = Farmer(
        name          = 'Administrator',
        phone         = 'admin',
        password_hash = generate_password_hash('admin123', method='pbkdf2:sha256'),
        village       = 'HQ',
        district      = 'HQ',
        land_area     = 0,
        crop_type     = 'N/A',
        eligible_bags = 0,
        role          = 'admin',
        is_active     = True
    )
    db.session.add(admin)
    db.session.commit()
    print("Admin created successfully!")
    print("Username : admin")
    print("Password : admin123")