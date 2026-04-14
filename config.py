import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DATABASE = os.path.join(BASE_DIR, "proxy_killer.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads", "students")
SECRET_KEY = os.urandom(24).hex()

LATE_CUTOFF_MINUTES = 15
FACE_RECOGNITION_TOLERANCE = 0.5
CAMERA_INDEX = 0

# Minimum presence: student must stay this % of class duration to count as present.
# e.g. 83 means 50 min out of 60 min class.
MIN_PRESENCE_PERCENT = 83
