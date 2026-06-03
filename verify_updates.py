from app import app, db
from models.stock import Stock

with app.app_context():
    urea_stocks = Stock.query.filter_by(pesticide_name='Urea').all()
    if not urea_stocks:
        print("No Urea stock found in DB yet.")
    for s in urea_stocks:
        print(f"Village: {s.village}, Season: {s.season}, Price: {s.price_per_bag}")

from allocation import calculate_eligible_bags
print(f"Urea per acre: {calculate_eligible_bags(1, 'Rice', 'Urea')}")
