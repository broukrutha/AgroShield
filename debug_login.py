"""
Run this to debug login issue:
    python debug_login.py
"""
from app import app
from models.farmer import db, Farmer
from werkzeug.security import generate_password_hash, check_password_hash

with app.app_context():
    # Show all users
    all_users = Farmer.query.all()
    print("=== ALL USERS IN DATABASE ===")
    for u in all_users:
        print(f"  ID: {u.id} | Phone: '{u.phone}' | Role: {u.role} | Active: {u.is_active}")

    print("\n=== TESTING ADMIN LOGIN ===")
    admin = Farmer.query.filter_by(phone='admin').first()
    if admin:
        print(f"  Admin found: {admin.name}")
        print(f"  Role: {admin.role}")
        print(f"  Is Active: {admin.is_active}")
        result = check_password_hash(admin.password_hash, 'admin123')
        print(f"  Password 'admin123' matches: {result}")
    else:
        print("  ERROR: No admin found in database!")

    print("\n=== FIXING ADMIN NOW ===")
    # Force delete and recreate
    Farmer.query.filter_by(phone='admin').delete()
    db.session.commit()

    admin = Farmer(
        name          = 'Administrator',
        phone         = 'admin',
        password_hash = generate_password_hash('admin123', method='pbkdf2:sha256'),
        village       = 'HQ',
        district      = 'HQ',
        land_area     = 0.0,
        crop_type     = 'N/A',
        eligible_bags = 0,
        role          = 'admin',
        is_active     = True
    )
    db.session.add(admin)
    db.session.commit()

    # Verify
    admin = Farmer.query.filter_by(phone='admin').first()
    check = check_password_hash(admin.password_hash, 'admin123')
    print(f"  Admin recreated. Password check: {check}")
    print("\nDone! Now run python app.py and login with admin / admin123")