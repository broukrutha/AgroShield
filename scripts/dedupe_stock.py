"""Merge duplicate stock rows (same village, fertilizer, crop and season, case-insensitive).

    python -m scripts.dedupe_stock          # report only
    python -m scripts.dedupe_stock --apply  # keep the oldest row, fold the others into it
"""
import sys

from app import app
from models.farmer import db
from models.stock import Stock


def main(argv):
    apply_changes = '--apply' in argv
    with app.app_context():
        groups = {}
        for stock in Stock.query.order_by(Stock.id).all():
            key = (stock.village.strip().lower(), stock.pesticide_name.strip().lower(),
                   stock.crop_type.strip().lower(), stock.season.strip().lower())
            groups.setdefault(key, []).append(stock)
        duplicates = {k: rows for k, rows in groups.items() if len(rows) > 1}
        print(f"{len(duplicates)} duplicated stock key(s) found.")
        for key, rows in duplicates.items():
            keeper, extras = rows[0], rows[1:]
            print(f"  {key}: keep id={keeper.id}, merge {[r.id for r in extras]}")
            if apply_changes:
                for extra in extras:
                    keeper.total_bags += extra.total_bags
                    keeper.booked_bags += extra.booked_bags
                    keeper.remaining_bags += extra.remaining_bags
                    db.session.delete(extra)
        if apply_changes:
            db.session.commit()
            print("Merged.")
        elif duplicates:
            print("Run again with --apply to merge them.")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
