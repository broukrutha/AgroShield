import pytest
from conftest import make_farmer, make_stock

import booking_service as bs
from booking_service import BookingError
from models.booking import Booking
from models.farmer import db


def book(farmer, bags, season="kharif", fert="Urea", **kw):
    return bs.create_booking(farmer, season, fert, bags, booking_method=kw.pop("method", "whatsapp"), **kw)


def test_booking_reserves_stock_and_records_amount(app, farmer, stock):
    booking = book(farmer, 2)
    db.session.refresh(stock)
    assert (stock.remaining_bags, booking.num_bags, booking.status) == (98, 2, "confirmed")
    assert booking.amount_paise == 2 * 27000  # integer paise, never float rupees


def test_per_booking_cap_is_one_bag_per_acre(app, farmer, stock):
    with pytest.raises(BookingError) as err:
        book(farmer, 5)  # 4 acres -> cap 4
    assert err.value.code == "per_booking_cap" and err.value.params["max"] == 4


def test_seasonal_allotment_is_three_bags_per_acre(app, farmer, stock):
    for _ in range(3):
        book(farmer, 4)  # 12 = 4 acres x 3
    with pytest.raises(BookingError) as err:
        book(farmer, 1)
    assert err.value.code == "quota_season" and err.value.params["remaining"] == 0


def test_total_eligibility_caps_across_seasons(app, farmer):
    for season in ("kharif", "rabi", "zaid"):
        make_stock(season=season)
    for _ in range(3):
        book(farmer, 4, "kharif")
    for _ in range(2):
        book(farmer, 4, "rabi")  # 12 + 8 = 20 = eligibility (4 acres x 5 bags)
    with pytest.raises(BookingError) as err:
        book(farmer, 1, "zaid")
    assert err.value.code == "quota_total"


def test_cancelled_bookings_free_the_quota(app, farmer, stock):
    bookings = [book(farmer, 4) for _ in range(3)]
    bs.cancel_booking(bookings[0])
    db.session.commit()
    assert book(farmer, 4).num_bags == 4


def test_insufficient_stock_is_refused_and_stock_is_untouched(app, farmer):
    stock = make_stock(qty=3)
    with pytest.raises(BookingError) as err:
        book(farmer, 4)
    assert err.value.code == "insufficient_stock" and err.value.params["available"] == 3
    db.session.refresh(stock)
    assert stock.remaining_bags == 3 and Booking.query.count() == 0


def test_stock_never_goes_negative(app, farmer):
    stock = make_stock(qty=5)
    book(farmer, 3)
    other = make_farmer(phone="9000000002", land=10)
    with pytest.raises(BookingError):
        book(other, 4)  # only 2 left
    db.session.refresh(stock)
    assert stock.remaining_bags == 2


def test_stock_is_matched_on_village_crop_and_season(app, farmer):
    make_stock(village="Elsewhere")
    make_stock(crop="Cotton")
    make_stock(season="rabi")
    with pytest.raises(BookingError) as err:
        book(farmer, 1)
    assert err.value.code == "no_stock"


def test_matching_is_case_and_whitespace_insensitive(app, farmer):
    make_stock(village="  munipally ", crop="rice", fert="UREA")
    assert book(farmer, 1, fert="urea").num_bags == 1


@pytest.mark.parametrize("bags", [0, -1, True, "2", 2.0, None])
def test_invalid_bag_counts(app, farmer, stock, bags):
    with pytest.raises(BookingError) as err:
        bs.create_booking(farmer, "kharif", "Urea", bags, booking_method="web")
    assert err.value.code == "invalid_bags"


def test_invalid_season(app, farmer, stock):
    with pytest.raises(BookingError) as err:
        book(farmer, 1, "summer")
    assert err.value.code == "invalid_season"


def test_deleting_a_booking_returns_stock(app, farmer, stock):
    booking = book(farmer, 3)
    bs.delete_booking(booking)
    db.session.commit()
    db.session.refresh(stock)
    assert stock.remaining_bags == 100 and Booking.query.count() == 0
    assert stock.total_bags - stock.remaining_bags == stock.booked_bags  # invariant holds after a checkpoint


def test_release_after_checkpoint_keeps_totals_consistent(app, farmer, stock):
    booking = book(farmer, 4)  # checkpoint folds booked into total: total 96, booked 0
    db.session.refresh(stock)
    assert (stock.total_bags, stock.booked_bags) == (96, 0)
    bs.cancel_booking(booking)
    db.session.commit()
    db.session.refresh(stock)
    assert (stock.total_bags, stock.remaining_bags, stock.booked_bags) == (100, 100, 0)


def test_online_booking_without_a_price_is_refused(app, farmer):
    make_stock(price=0.0)
    with pytest.raises(BookingError) as err:
        book(farmer, 1, payment_method="online", status="pending")
    assert err.value.code == "no_price"


def test_paise_helpers():
    assert bs.to_paise(270.0) == 27000
    assert bs.to_paise("1399.995") == 140000  # exact decimal, half-up
    assert bs.to_paise(None) == 0
    assert bs.format_rupees(12345678) == "123,456.78"
