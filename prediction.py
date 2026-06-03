import pickle
import os

MODEL_PATH = os.path.join(os.path.dirname(__file__), 'model.pkl')

def predict_bags(land_area, crop_type, season='kharif', fertilizer='Urea'):
    """
    Predict number of pesticide/fertilizer bags needed.
    Bypasses the ML model to enforce strict formula-based calculation (3 bags/acre for Urea).
    """
    from allocation import calculate_eligible_bags
    return calculate_eligible_bags(land_area, crop_type, fertilizer)