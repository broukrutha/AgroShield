"""Crop-wise fertilizer allocation (bags per acre).

Rates are the project's configured subsidy rates. All arithmetic uses Decimal so a
farm of 1.1 acres is exactly 1.1 (not 1.1000000000000001) and ties round half-up
deterministically (Python's round() is banker's rounding: round(2.5) == 2).
"""
from decimal import ROUND_HALF_UP, Decimal

CROP_FERTILIZER_RATES = {
    'Rice':       {'Urea': 3, 'DAP': 1,   'MOP': 1},
    'Cotton':     {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Wheat':      {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Maize':      {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Sugarcane':  {'Urea': 3, 'DAP': 1.5, 'MOP': 1},
    'Sunflower':  {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Chilli':     {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Tomato':     {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Groundnut':  {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Soybean':    {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
    'Other':      {'Urea': 3, 'DAP': 1,   'MOP': 0.5},
}

SUPPORTED_CROPS = tuple(CROP_FERTILIZER_RATES)
SUPPORTED_FERTILIZERS = ('Urea', 'DAP', 'MOP')


def _round_half_up(value):
    return int(value.quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def calculate_eligible_bags(land_area, crop_type, fertilizer='Urea'):
    """Bags of *fertilizer* a farm is eligible for: acres x rate, half-up, minimum 1.

    Unknown crops use the 'Other' rates. An unknown fertilizer raises ValueError
    instead of silently guessing a rate."""
    crop_rates = CROP_FERTILIZER_RATES.get(crop_type, CROP_FERTILIZER_RATES['Other'])
    if fertilizer not in crop_rates:
        raise ValueError(f'Unknown fertilizer: {fertilizer!r}')
    bags = Decimal(str(land_area)) * Decimal(str(crop_rates[fertilizer]))
    return max(1, _round_half_up(bags))


def get_total_eligible(land_area, crop_type):
    """Total eligible bags across all fertilizer types for a crop (Urea + DAP + MOP)."""
    crop_rates = CROP_FERTILIZER_RATES.get(crop_type, CROP_FERTILIZER_RATES['Other'])
    total = sum(Decimal(str(land_area)) * Decimal(str(rate)) for rate in crop_rates.values())
    return max(1, _round_half_up(total))
