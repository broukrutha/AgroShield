# ── Crop-wise Fertilizer Allocation Rates (bags per acre) ──────────
# Source: Government recommended rates for subsidized distribution
CROP_FERTILIZER_RATES = {
    'Rice':       {'Urea': 3,   'DAP': 1,   'MOP': 1},
    'Cotton':     {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Wheat':      {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Maize':      {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Sugarcane':  {'Urea': 3,   'DAP': 1.5, 'MOP': 1},
    'Sunflower':  {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Chilli':     {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Tomato':     {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Groundnut':  {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Soybean':    {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
    'Other':      {'Urea': 3,   'DAP': 1,   'MOP': 0.5},
}

def calculate_eligible_bags(land_area, crop_type, fertilizer='Urea'):
    """
    Calculate how many fertilizer bags a farmer is eligible for.
    Formula: land_area (acres) × rate_per_acre (crop + fertilizer specific)
    Returns an integer (rounded up, minimum 1).
    """
    crop_rates = CROP_FERTILIZER_RATES.get(crop_type, CROP_FERTILIZER_RATES['Other'])
    rate = crop_rates.get(fertilizer, 2.0)
    
    bags = land_area * rate
    return max(1, round(bags))

def get_total_eligible(land_area, crop_type):
    """
    Calculate total eligible bags across ALL fertilizer types for a crop.
    Used for overall eligibility display (Urea + DAP + MOP combined).
    """
    crop_rates = CROP_FERTILIZER_RATES.get(crop_type, CROP_FERTILIZER_RATES['Other'])
    total = sum(land_area * rate for rate in crop_rates.values())
    return max(1, round(total))