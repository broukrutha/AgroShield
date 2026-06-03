
from app import app, db
from models.stock import Stock
from models.farmer import Farmer
import json

with app.app_context():
    # Check all stocks
    stocks = Stock.query.all()
    stock_data = [s.to_dict() for s in stocks]
    print(f"Total Stock Records: {len(stocks)}")
    
    # Check if there are multiple entries for Munipally + Kharif + Urea
    munipally_urea = Stock.query.filter_by(village='Munipally', pesticide_name='Urea', season='kharif').all()
    print(f"Munipally Kharif Urea records: {len(munipally_urea)}")
    for m in munipally_urea:
        print(f"  ID: {m.id}, Remaining: {m.remaining_bags}")

    # Check a specific farmer's village
    farmer = Farmer.query.filter(Farmer.role == 'farmer').first()
    if farmer:
        print(f"Farmer: {farmer.name}, Village: '{farmer.village}'")
        
        # Test the query logic
        from sqlalchemy import func
        results = db.session.query(
            Stock.pesticide_name, 
            func.sum(Stock.remaining_bags).label('total_remaining')
        ).filter(
            func.lower(Stock.village) == func.lower(farmer.village.strip()),
            func.lower(Stock.season) == func.lower('kharif'),
            Stock.remaining_bags > 0
        ).group_by(Stock.pesticide_name).all()
        
        print("Query Results for this farmer's village (Kharif):")
        for r in results:
            print(f"  {r[0]}: {r[1]}")
    else:
        print("No farmer found in DB")
