
from app import app, db
from models.stock import Stock
from sqlalchemy import func

with app.app_context():
    # Find all duplicates
    duplicates = db.session.query(
        Stock.village, Stock.pesticide_name, Stock.season, func.count('*')
    ).group_by(
        Stock.village, Stock.pesticide_name, Stock.season
    ).having(func.count('*') > 1).all()

    print(f"Found {len(duplicates)} duplicate combinations.")

    for village, pesticide, season, count in duplicates:
        print(f"Processing {village} - {pesticide} - {season} ({count} records)...")
        # Get all records for this combination
        records = Stock.query.filter_by(
            village=village, pesticide_name=pesticide, season=season
        ).order_by(Stock.id.asc()).all()
        
        # Keep the first one, delete the rest
        to_keep = records[0]
        to_delete = records[1:]
        
        for r in to_delete:
            db.session.delete(r)
        
        print(f"  Kept ID {to_keep.id}, deleted {len(to_delete)} duplicates.")

    db.session.commit()
    print("Database cleanup complete.")
