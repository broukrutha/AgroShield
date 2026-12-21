"""Central stock hub: keeps the Stock table and the central_stock.json master in step."""
import logging
import os
import shutil

from flask import current_app

from models.farmer import db
from models.stock import Stock
from storage import json_lock, read_json, write_json_atomic

log = logging.getLogger(__name__)

# Indicative price per bag (INR) by fertilizer; unknown fertilizers use DEFAULT_PRICE.
PRICES = {'urea': 270.0, 'dap': 1400.0, 'mop': 1750.0}
DEFAULT_PRICE = 250.0


def seed_if_missing():
    """Create data/central_stock.json from the synthetic seed on first run."""
    path = current_app.config['CENTRAL_STOCK_FILE']
    seed = current_app.config['CENTRAL_STOCK_SEED']
    if not os.path.exists(path) and os.path.exists(seed):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(seed, path)


def sync_from_json():
    """Upsert Stock rows from the central JSON master. Returns the number of rows touched."""
    data = read_json(current_app.config['CENTRAL_STOCK_FILE'], None)
    if not isinstance(data, dict):
        return 0
    touched = 0
    try:
        existing = {
            (s.village.strip().lower(), s.pesticide_name.strip().lower(),
             s.crop_type.strip().lower(), s.season.strip().lower()): s
            for s in Stock.query.all()
        }
        for season_name, villages in data.items():
            season_key = str(season_name).lower().strip()
            for village, crops in (villages or {}).items():
                for crop_type, fertilizers in (crops or {}).items():
                    for fert, qty in (fertilizers or {}).items():
                        try:
                            qty = int(qty)
                        except (TypeError, ValueError):
                            continue
                        if qty < 0:
                            continue
                        key = (village.strip().lower(), fert.strip().lower(),
                               crop_type.strip().lower(), season_key)
                        price = PRICES.get(key[1], DEFAULT_PRICE)
                        stock = existing.get(key)
                        if stock:
                            stock.total_bags = qty
                            stock.remaining_bags = max(0, qty - (stock.booked_bags or 0))
                            stock.price_per_bag = price
                        else:
                            stock = Stock(
                                village=village.strip(), pesticide_name=fert.strip(),
                                crop_type=crop_type.strip(), season=season_key,
                                total_bags=qty, remaining_bags=qty, booked_bags=0,
                                price_per_bag=price,
                            )
                            db.session.add(stock)
                            existing[key] = stock
                        touched += 1
        db.session.commit()
    except Exception:
        db.session.rollback()
        log.exception("Central stock sync failed")
        raise
    return touched


def checkpoint_to_json():
    """Write remaining stock back to the JSON master and fold booked bags into totals."""
    with json_lock:
        try:
            data = {}
            for s in Stock.query.all():
                data.setdefault(s.season.capitalize(), {}) \
                    .setdefault(s.village, {}).setdefault(s.crop_type, {})[s.pesticide_name] = s.remaining_bags
                s.total_bags = s.remaining_bags
                s.booked_bags = 0
            db.session.commit()
            write_json_atomic(current_app.config['CENTRAL_STOCK_FILE'], data)
        except Exception:
            db.session.rollback()
            log.exception("Could not checkpoint central stock")
