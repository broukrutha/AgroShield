import cv2
from deepface import DeepFace
import time
import numpy as np

def verify_farmer_face(snapshot_bytes=None, reference_image_path=None):
    """
    Takes an image snapshot (in bytes) captured from the web browser, 
    and checks if it matches the reference_image_path using DeepFace.
    Returns True if matched, False otherwise.
    """
    try:
        if snapshot_bytes is None or reference_image_path is None:
            return False
            
        print(f"Initializing Web DeepFace verification against: {reference_image_path}")
        
        # Decode the snapshot image from bytes received from frontend
        nparr = np.frombuffer(snapshot_bytes, np.uint8)
        snapshot_image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        
        if snapshot_image is None:
            return False
            
        # Compare the web frame against the given reference image
        result = DeepFace.verify(
            img1_path=reference_image_path,
            img2_path=snapshot_image,
            model_name="SFace", 
            enforce_detection=False
        )
        
        if result.get("verified", False):
            print("✅ Farmer face verified successfully!")
            return True
        else:
            print("❌ Face verification failed.")
            return False
            
    except Exception as e:
        print(f"An error occurred during face verification: {e}")
        return False

if __name__ == "__main__":
    is_verified = verify_farmer_face()
    print(f"Final Verification Result: {is_verified}")
