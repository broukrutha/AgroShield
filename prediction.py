from allocation import calculate_eligible_bags


def predict_bags(land_area, crop_type, season='kharif', fertilizer='Urea'):
    """Bags needed for a farm. This is the deterministic government-rate formula
    (see allocation.py); the RandomForest in train_model.py is a demo and is not used."""
    return calculate_eligible_bags(land_area, crop_type, fertilizer)
