"""
Standalone AI Bag Predictor
Predicts the number of pesticide/fertilizer bags needed based on
number of acres and crop name. Uses the trained ML model (model.pkl).
"""
import pickle
import os

MODEL_PATH = os.path.join(os.path.dirname(__file__), 'model.pkl')

# Supported crop types for the predictor input
SUPPORTED_CROPS = [
    'Rice', 'Cotton', 'Sugarcane', 'Wheat', 'Maize',
    'Groundnut', 'Chilli', 'Tomato', 'Sunflower', 'Other'
]


def predict_bags_for_farmer(acres, crop_name, max_allowed, season='kharif', fertilizer='Urea'):
    """
    Predict bags needed for given acres and crop name.
    Result is capped at max_allowed (the farmer's eligible_bags limit).

    Args:
        acres (float): Number of acres of land
        crop_name (str): Name of the crop
        max_allowed (int): Maximum bags the farmer is eligible for
        season (str): Season name (kharif/rabi/zaid)
        fertilizer (str): Fertilizer type

    Returns:
        dict: {
            'predicted_bags': int,
            'capped': bool,        # True if prediction was capped
            'raw_prediction': int  # Uncapped prediction value
        }
    """
    from prediction import predict_bags

    raw_predicted = predict_bags(acres, crop_name, season, fertilizer)
    capped = raw_predicted > max_allowed
    final = min(raw_predicted, max_allowed)

    return {
        'predicted_bags': final,
        'capped': capped,
        'raw_prediction': raw_predicted
    }


if __name__ == '__main__':
    # Quick test
    print("=== AI Bag Predictor Test ===")
    result = predict_bags_for_farmer(
        acres=5.0,
        crop_name='Rice',
        max_allowed=10,
        season='kharif',
        fertilizer='Urea'
    )
    print(f"Acres: 5.0, Crop: Rice, Max Allowed: 10")
    print(f"Raw Prediction: {result['raw_prediction']}")
    print(f"Final (capped): {result['predicted_bags']}")
    print(f"Was capped: {result['capped']}")
