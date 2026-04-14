import os
import cv2
import dlib
import numpy as np
from datetime import datetime

import database as db
from config import FACE_RECOGNITION_TOLERANCE, BASE_DIR

MODELS_DIR = os.path.join(BASE_DIR, "models")
SHAPE_PREDICTOR_PATH = os.path.join(MODELS_DIR, "shape_predictor_68_face_landmarks.dat")
FACE_REC_MODEL_PATH = os.path.join(MODELS_DIR, "dlib_face_recognition_resnet_model_v1.dat")

_detector = dlib.get_frontal_face_detector()
_shape_predictor = dlib.shape_predictor(SHAPE_PREDICTOR_PATH)
_face_rec_model = dlib.face_recognition_model_v1(FACE_REC_MODEL_PATH)


def _get_face_encodings(rgb_image, face_locations=None):
    """Detect faces and return list of (128-d encoding, dlib rectangle) tuples."""
    if face_locations is None:
        face_locations = _detector(rgb_image, 1)

    results = []
    for rect in face_locations:
        shape = _shape_predictor(rgb_image, rect)
        encoding = np.array(_face_rec_model.compute_face_descriptor(rgb_image, shape))
        results.append((encoding, rect))
    return results


def encode_face_from_file(image_path):
    """Load an image file and return the first face encoding found, or None."""
    img = cv2.imread(image_path)
    if img is None:
        return None
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    results = _get_face_encodings(rgb)
    if results:
        return results[0][0]
    return None


def _face_distance(known_encodings, face_encoding):
    """Euclidean distance between a face encoding and a list of known encodings."""
    if len(known_encodings) == 0:
        return np.array([])
    return np.linalg.norm(np.array(known_encodings) - face_encoding, axis=1)


def recognize_faces(frame, known_ids, known_encodings, tolerance=FACE_RECOGNITION_TOLERANCE):
    """
    Given a BGR frame, detect faces and match against known encodings.
    Returns list of (student_id, (top, right, bottom, left)) for recognised faces,
    and list of (top, right, bottom, left) for unknown faces.
    """
    small = cv2.resize(frame, (0, 0), fx=0.5, fy=0.5)
    rgb_small = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)

    results = _get_face_encodings(rgb_small)

    recognised = []
    unknown_locs = []

    for enc, rect in results:
        top = rect.top() * 2
        right = rect.right() * 2
        bottom = rect.bottom() * 2
        left = rect.left() * 2

        if not known_encodings:
            unknown_locs.append((top, right, bottom, left))
            continue

        distances = _face_distance(known_encodings, enc)
        best_idx = int(np.argmin(distances))

        if distances[best_idx] <= tolerance:
            recognised.append((known_ids[best_idx], (top, right, bottom, left)))
        else:
            unknown_locs.append((top, right, bottom, left))

    return recognised, unknown_locs


def draw_annotations(frame, recognised, unknown_locs, id_name_map):
    """Draw bounding boxes and labels on the frame."""
    for student_id, (top, right, bottom, left) in recognised:
        name = id_name_map.get(student_id, "?")
        cv2.rectangle(frame, (left, top), (right, bottom), (0, 200, 0), 2)
        cv2.rectangle(frame, (left, bottom - 28), (right, bottom), (0, 200, 0), cv2.FILLED)
        cv2.putText(frame, name, (left + 6, bottom - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

    for top, right, bottom, left in unknown_locs:
        cv2.rectangle(frame, (left, top), (right, bottom), (0, 0, 220), 2)
        cv2.rectangle(frame, (left, bottom - 28), (right, bottom), (0, 0, 220), cv2.FILLED)
        cv2.putText(frame, "Unknown", (left + 6, bottom - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

    return frame


class AttendanceCamera:
    """Manages a camera feed, runs face recognition, and marks attendance."""

    def __init__(self, session_id, camera_index=0):
        self.session_id = session_id
        self.camera_index = camera_index
        self.cap = None
        self.running = False
        self._load_known_faces()

    def _load_known_faces(self):
        self.known_ids, self.known_names, self.known_encodings = db.load_known_faces()
        self.id_name_map = dict(zip(self.known_ids, self.known_names))

    def start(self):
        if self.cap is None or not self.cap.isOpened():
            self.cap = cv2.VideoCapture(self.camera_index)
        self.running = True

    def stop(self):
        self.running = False
        if self.cap and self.cap.isOpened():
            self.cap.release()
            self.cap = None

    def get_frame(self):
        """Capture one frame, run recognition, mark attendance, return annotated JPEG bytes."""
        if not self.running or self.cap is None:
            return None

        ret, frame = self.cap.read()
        if not ret:
            return None

        session = db.get_active_session()
        if session is None:
            self.running = False
            return None

        cutoff = datetime.fromisoformat(session["cutoff_at"])
        now = datetime.now()
        past_cutoff = now > cutoff

        recognised, unknown_locs = recognize_faces(frame, self.known_ids, self.known_encodings)

        for student_id, loc in recognised:
            db.record_sighting(self.session_id, student_id, is_late=past_cutoff)

        frame = draw_annotations(frame, recognised, unknown_locs, self.id_name_map)

        status_text = "LIVE"
        if past_cutoff:
            status_text = "LATE ARRIVALS (past cutoff)"
        cv2.putText(frame, status_text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)

        timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
        cv2.putText(frame, timestamp, (10, frame.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)

        _, jpeg = cv2.imencode(".jpg", frame)
        return jpeg.tobytes()
