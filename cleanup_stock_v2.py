
from app import app, db
from models.stock import Stock
from sqlalchemy import func

with app.app_context():
    # Let's just iterate through all unique (village, pesticide_name, season) combinations
    # and ensure only one remains.
    all_stocks = Stock.query.all()
    print(f"Total Stock Records Before: {len(all_stocks)}")
    
    seen = set()
    to_delete = []
    
    for s in all_stocks:
        key = (s.village.strip().lower(), s.pesticide_name.strip().lower(), s.season.strip().lower())
        if key in seen:
            to_delete.append(s)
        else:
            seen.add(key)
            
    print(f"Found {len(to_delete)} duplicates to remove.")
    
    for s in to_delete:
        db.session.delete(s)
        
    db.session.commit()
    print("Cleanup complete.")
    
    all_stocks_after = Stock.query.all()
    print(f"Total Stock Records After: {len(all_stocks_after)}")
