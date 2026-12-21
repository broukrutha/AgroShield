"""Face matching via DeepFace (optional heavy dependency, imported lazily)."""
import logging
import os

log = logging.getLogger(__name__)


def verify_against(reference_path, snapshot_bytes):
    """True only if a face is detected in the snapshot and it matches the reference image.

    Fails closed: any missing dependency, missing file, undecodable image or
    "no face found" yields False (enforce_detection=True)."""
    if not snapshot_bytes or not reference_path or not os.path.isfile(reference_path):
        return False
    try:
        import cv2
        import numpy as np
        from deepface import DeepFace
    except ImportError:
        log.error("Face verification unavailable: install the face extras (see README).")
        return False
    try:
        frame = cv2.imdecode(np.frombuffer(snapshot_bytes, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return False
        result = DeepFace.verify(
            img1_path=reference_path, img2_path=frame,
            model_name="SFace", enforce_detection=True,
        )
        return bool(result.get("verified", False))
    except Exception:  # no face detected, model error, ... -> not verified
        log.warning("Face verification did not succeed", exc_info=False)
        return False
