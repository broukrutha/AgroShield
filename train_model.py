"""
Train an ML model for fertilizer bag prediction based on standard agriculture guidelines.
Run this file ONCE to train the ML model and save it as model.pkl
Command: python train_model.py
"""
import pickle
import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import LabelEncoder

# Base bag rate per acre for each fertilizer
FERTILIZER_BASE_RATES = {
    'Urea': 2.5,
    'DAP': 1.5,
    'MOP': 1.0,
    'NPK Complex': 2.0,
    'SSP': 2.0
}

# Crop multiplier
CROP_MULTIPLIERS = {
    'Rice': 1.2,
    'Cotton': 1.2,
    'Sugarcane': 1.3,
    'Wheat': 1.0,
    'Maize': 1.0,
    'Groundnut': 0.9,
    'Chilli': 1.1,
    'Tomato': 1.1,
    'Sunflower': 0.9,
    'Other': 1.0
}

# Season multiplier
SEASON_MULTIPLIERS = {
    'kharif': 1.1, # Monsoon, slightly more fertilizer runoff
    'rabi': 1.0,
    'zaid': 1.0
}

# Generate synthetic dataset
data = []
np.random.seed(42)

for _ in range(2000):
    crop = np.random.choice(list(CROP_MULTIPLIERS.keys()))
    fertilizer = np.random.choice(list(FERTILIZER_BASE_RATES.keys()))
    season = np.random.choice(list(SEASON_MULTIPLIERS.keys()))
    land_area = round(np.random.uniform(0.5, 20.0), 1)
    
    # Calculate base formula
    base = land_area * FERTILIZER_BASE_RATES[fertilizer] * CROP_MULTIPLIERS[crop] * SEASON_MULTIPLIERS[season]
    
    # Add random noise for the ML model to learn from (simulating real-world variance)
    noise = np.random.normal(0, 0.1 * base)
    bags = max(1, round(base + noise))
    
    data.append([land_area, crop, season, fertilizer, bags])

df = pd.DataFrame(data, columns=['land_area', 'crop_type', 'season', 'fertilizer', 'bags'])

# Encode categorical variables
crop_encoder = LabelEncoder()
season_encoder = LabelEncoder()
fert_encoder = LabelEncoder()

df['crop_encoded'] = crop_encoder.fit_transform(df['crop_type'])
df['season_encoded'] = season_encoder.fit_transform(df['season'])
df['fert_encoded'] = fert_encoder.fit_transform(df['fertilizer'])

X = df[['land_area', 'crop_encoded', 'season_encoded', 'fert_encoded']]
y = df['bags']

print("Training RandomForestRegressor on 2000 synthetic samples...")
model = RandomForestRegressor(n_estimators=100, max_depth=10, random_state=42)
model.fit(X, y)

# Save model and encoders
with open('model.pkl', 'wb') as f:
    pickle.dump({
        'model': model,
        'crop_encoder': crop_encoder,
        'season_encoder': season_encoder,
        'fert_encoder': fert_encoder
    }, f)

print("✅ Model trained and saved as model.pkl")
print(f"   Crops supported : {list(crop_encoder.classes_)}")
print(f"   Seasons supported : {list(season_encoder.classes_)}")
print(f"   Fertilizers supported : {list(fert_encoder.classes_)}")
