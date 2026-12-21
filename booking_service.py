"""Single source of truth for fertilizer bookings.

The web UI, the voice API and the WhatsApp bot all create bookings through
`create_booking`, so quota and stock rules cannot drift between channels:

* at most 1 bag per acre per booking
* at most 3 bags per acre per season
* at most the farmer's total eligibility (cancelled bookings do not count)
* stock is reserved with an atomic conditional UPDATE, so it can never go negative
"""
import logging
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func

import central_stock
from models.booking import Booking
from models.farmer import db
from models.stock import Stock

log = logging.getLogger(__name__)

SEASONS = ('kharif', 'rabi', 'zaid')


class BookingError(Exception):
    """A booking was refused. `code` is stable; `params` fill the message template."""

    def __init__(self, code, **params):
        super().__init__(code)
        self.code = code
        self.params = params


MESSAGES = {
    'invalid_season': 'Please choose a valid season (Kharif, Rabi or Zaid).',
    'invalid_bags': 'Please enter a valid number of bags.',
    'per_booking_cap': 'Maximum {max} bag(s) allowed per booking (1 bag per acre).',
    'quota_total': 'Your total eligibility is reached. {remaining} bag(s) remaining.',
    'quota_season': 'Only {remaining} bag(s) allowed for the {season} season.',
    'no_stock': 'No stock is available for your village, crop and season.',
    'insufficient_stock': 'Only {available} bag(s) available. Please try a smaller quantity.',
    'no_price': 'This item has no price set, so it cannot be booked for online payment.',
    'ambiguous_fertilizer': 'Please say which fertilizer you want: {options}.',
}


def describe(error):
    template = MESSAGES.get(error.code, 'Booking could not be completed.')
    try:
        return template.format(**error.params)
    except (KeyError, IndexError):
        return template


def to_paise(price):
    """INR price (float/str/None) -> integer paise using exact decimal arithmetic."""
    return int((Decimal(str(price or 0)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def format_rupees(paise):
    paise = int(paise or 0)
    return f"{paise // 100:,}.{paise % 100:02d}"


def _norm(value):
    return (value or '').strip().lower()


def booked_bags(farmer_id, season=None):
    query = db.session.query(func.coalesce(func.sum(Booking.num_bags), 0)).filter(
        Booking.farmer_id == farmer_id, Booking.status != 'cancelled')
    if season:
        query = query.filter(func.lower(Booking.season) == _norm(season))
    return int(query.scalar() or 0)


def limits(farmer, season):
    """Quota snapshot for a farmer and season."""
    per_booking = max(1, int(farmer.land_area))
    allotment = max(1, int(farmer.land_area * 3))
    remaining_total = max(0, int(farmer.eligible_bags or 0) - booked_bags(farmer.id))
    remaining_season = max(0, allotment - booked_bags(farmer.id, season))
    return {
        'per_booking': per_booking,
        'seasonal_allotment': allotment,
        'remaining_total': remaining_total,
        'remaining_season': remaining_season,
        'max_bags': min(per_booking, remaining_total, remaining_season),
    }


def _stock_query(farmer, season):
    return Stock.query.filter(
        func.lower(func.trim(Stock.village)) == _norm(farmer.village),
        func.lower(func.trim(Stock.crop_type)) == _norm(farmer.crop_type),
        func.lower(Stock.season) == _norm(season),
    )


def available_stock(farmer, season):
    return _stock_query(farmer, season).filter(Stock.remaining_bags > 0) \
        .order_by(Stock.pesticide_name).all()


def find_stock(farmer, season, fertilizer):
    return _stock_query(farmer, season).filter(
        func.lower(func.trim(Stock.pesticide_name)) == _norm(fertilizer)).first()


def _reserve(stock_id, bags):
    updated = Stock.query.filter(Stock.id == stock_id, Stock.remaining_bags >= bags).update(
        {Stock.remaining_bags: Stock.remaining_bags - bags,
         Stock.booked_bags: Stock.booked_bags + bags},
        synchronize_session=False)
    return updated == 1


def create_booking(farmer, season, fertilizer, bags, *, booking_method,
                   payment_method='cod', status='confirmed'):
    """Validate and create a booking, reserving stock atomically. Raises BookingError."""
    season = _norm(season)
    if season not in SEASONS:
        raise BookingError('invalid_season')
    if isinstance(bags, bool) or not isinstance(bags, int) or bags <= 0:
        raise BookingError('invalid_bags')

    lim = limits(farmer, season)
    if bags > lim['per_booking']:
        raise BookingError('per_booking_cap', max=lim['per_booking'])
    if bags > lim['remaining_total']:
        raise BookingError('quota_total', remaining=lim['remaining_total'])
    if bags > lim['remaining_season']:
        raise BookingError('quota_season', remaining=lim['remaining_season'], season=season.title())

    stock = find_stock(farmer, season, fertilizer)
    if stock is None:
        raise BookingError('no_stock')
    amount = bags * to_paise(stock.price_per_bag)
    if payment_method == 'online' and amount <= 0:
        raise BookingError('no_price')
    available = stock.remaining_bags
    try:
        if not _reserve(stock.id, bags):
            db.session.rollback()
            raise BookingError('insufficient_stock', available=max(0, available))
        booking = Booking(
            farmer_id=farmer.id, pesticide_name=stock.pesticide_name, num_bags=bags,
            season=season, booking_method=booking_method, payment_method=payment_method,
            payment_status='pending', status=status, amount_paise=amount)
        db.session.add(booking)
        db.session.commit()
    except BookingError:
        raise
    except Exception:
        db.session.rollback()
        raise
    central_stock.checkpoint_to_json()
    return booking


def release_stock(booking):
    """Return a booking's bags to stock (cancellation / deletion). Idempotent per call site:
    callers must not release a booking that is already cancelled."""
    farmer = booking.farmer
    stock = find_stock(farmer, booking.season, booking.pesticide_name)
    if stock is None:
        return False
    bags = booking.num_bags
    stock.remaining_bags = (stock.remaining_bags or 0) + bags
    if (stock.booked_bags or 0) >= bags:
        stock.booked_bags -= bags
    else:  # a checkpoint already folded these bags into total_bags
        stock.total_bags = (stock.total_bags or 0) + (bags - (stock.booked_bags or 0))
        stock.booked_bags = 0
    return True


def cancel_booking(booking):
    if booking.status != 'cancelled':
        release_stock(booking)
        booking.status = 'cancelled'


def delete_booking(booking):
    if booking.status != 'cancelled':
        release_stock(booking)
    db.session.delete(booking)
