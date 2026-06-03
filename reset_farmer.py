"""
Run this to reset a farmer password:
    python reset_farmer.py
"""
from app import app
from models.farmer import db, Farmer
from werkzeug.security import generate_password_hash, check_password_hash

with app.app_context():

    # Show all farmers
    print("=== ALL FARMERS IN DATABASE ===")
    farmers = Farmer.query.filter_by(role='farmer').all()
    if not farmers:
        print("  No farmers found! Please add a farmer from admin dashboard first.")
    else:
        for f in farmers:
            print(f"  ID: {f.id} | Name: {f.name} | Phone: '{f.phone}' | Active: {f.is_active}")

    print("\n=== RESETTING FARMER PASSWORD ===")
    phone  = input("Enter farmer phone number to reset: ").strip()
    farmer = Farmer.query.filter_by(phone=phone).first()

    if not farmer:
        print(f"No farmer found with phone: {phone}")
    else:
        new_password = input("Enter new password: ").strip()
        farmer.password_hash = generate_password_hash(new_password, method='pbkdf2:sha256')
        db.session.commit()

        # Verify
        check = check_password_hash(farmer.password_hash, new_password)
        print(f"\nPassword reset for {farmer.name}")
        print(f"Phone    : {farmer.phone}")
        print(f"Password : {new_password}")
        print(f"Verified : {check}")
        print("\nNow login with these credentials.")