import sqlite3
import os

db_path = 'database.db'
if os.path.exists(db_path):
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        # Add the missing 'season' column
        cursor.execute("ALTER TABLE stocks ADD COLUMN season TEXT DEFAULT 'rabi'")
        conn.commit()
        print("SUCCESS: Added 'season' column to 'stocks' table.")
    except sqlite3.OperationalError as e:
        if "duplicate column name" in str(e).lower():
            print("INFO: Column 'season' already exists.")
        else:
            print(f"SQLITE OPERATIONAL ERROR: {e}")
    except Exception as e:
        print(f"ERROR: {e}")
    finally:
        conn.close()
else:
    print(f"ERROR: Database file '{db_path}' not found.")
