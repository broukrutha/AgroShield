import sqlite3

def recreate_stocks_table():
    try:
        conn = sqlite3.connect('database.db')
        c = conn.cursor()
        
        # Drop the existing stocks table
        c.execute("DROP TABLE IF EXISTS stocks")
        
        # Create the new stocks table with crop_type column
        # matching the Stock model in models/stock.py
        c.execute("""
            CREATE TABLE stocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                village VARCHAR(100) NOT NULL,
                pesticide_name VARCHAR(100) NOT NULL,
                crop_type VARCHAR(50) NOT NULL DEFAULT 'Other',
                season VARCHAR(20) NOT NULL DEFAULT 'kharif',
                total_bags INTEGER DEFAULT 0,
                booked_bags INTEGER DEFAULT 0,
                remaining_bags INTEGER DEFAULT 0,
                price_per_bag FLOAT DEFAULT 0.0,
                updated_at DATETIME
            )
        """)
        
        conn.commit()
        conn.close()
        print("✅ Stocks table recreated with crop_type column.")
    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == '__main__':
    recreate_stocks_table()
