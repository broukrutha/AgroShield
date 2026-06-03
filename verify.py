import cv2
from deepface import DeepFace
import time
import numpy as np

# Put the path to the admin's reference image here
ADMIN_IMAGE_PATH = "admin_face.png"

def verify_admin_face(snapshot_bytes=None):
    """
    Takes an image snapshot (in bytes) and checks if it matches the 
    reference image stored in admin_details.json using DeepFace.
    """
    import json
    import os
    
    # 1. Load Admin Reference Path
    admin_image_path = "admin_face.png" # Default fallback
    admin_file = 'admin_details.json'
    if os.path.exists(admin_file):
        try:
            with open(admin_file, 'r') as f:
                admin_data = json.load(f)
                admin_image_path = admin_data.get('face_image_path', admin_image_path)
        except:
            pass
    try:
        if snapshot_bytes is None:
            return False
            
        print("Initializing Web DeepFace verification...")
        
        # Decode the snapshot image from bytes received from frontend
        nparr = np.frombuffer(snapshot_bytes, np.uint8)
        snapshot_image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        
        if snapshot_image is None:
            return False
            
        # Compare the web frame against the reference image
        result = DeepFace.verify(
            img1_path=admin_image_path,
            img2_path=snapshot_image,
            model_name="SFace", 
            enforce_detection=False
        )
        
        if result.get("verified", False):
            print("✅ Admin face verified successfully!")
            return True
        else:
            print("❌ Face verification failed.")
            return False
            
    except Exception as e:
        print(f"An error occurred during face verification: {e}")
        return False

if __name__ == "__main__":
    is_verified = verify_admin_face()
    print(f"Final Verification Result: {is_verified}")
