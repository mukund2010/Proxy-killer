# Proxy Killer - Automated Attendance System

CCTV-based face recognition attendance system that eliminates proxy attendance. Students are automatically identified via camera feed and marked present. Anyone arriving after the configurable cutoff (default 15 minutes) is marked **late**, and everyone else stays **absent** — no manual work needed.

## Features

- **Face Recognition** — Register students with photos; the system encodes and matches faces in real-time
- **Live CCTV Feed** — View the camera feed in-browser with bounding boxes around detected faces
- **Auto-Absent After Cutoff** — Students not detected within the cutoff window are automatically absent
- **Late Marking** — Students arriving after cutoff are marked "late" instead of "present"
- **Session Reports** — View per-session attendance with present/late/absent counts
- **Section Filtering** — Organize students by section/batch
- **No Manual Work** — Start a session, point the camera, and the system handles everything

## Prerequisites

- Python 3.10+
- A webcam or CCTV camera accessible via OpenCV
- macOS: `brew install cmake` (needed to build dlib)
- Ubuntu: `sudo apt install cmake build-essential libopenblas-dev liblapack-dev`

## Setup

```bash
# 1. Navigate to the project
cd "proxy killer"

# 2. Create a virtual environment
python3 -m venv venv
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the application
python app.py
```

Open **http://localhost:5000** in your browser.

## How It Works

1. **Register Students** — Go to *Students → Register*, upload a clear face photo for each student
2. **Start a Session** — From the Dashboard, enter the subject name and cutoff time, then click *Start Session*
3. **Camera Runs Automatically** — The system captures frames, detects faces, and matches them against registered students
4. **Attendance is Marked Live** — Present (before cutoff), Late (after cutoff), or Absent (never detected)
5. **End Session** — Click *End Session* to finalize. View the report anytime from the dashboard

## Configuration

Edit `config.py` to change:

| Setting | Default | Description |
|---------|---------|-------------|
| `LATE_CUTOFF_MINUTES` | 15 | Minutes after session start before marking late |
| `FACE_RECOGNITION_TOLERANCE` | 0.5 | Lower = stricter matching (0.4–0.6 recommended) |
| `CAMERA_INDEX` | 0 | OpenCV camera index (0 = default webcam) |

## Project Structure

```
proxy killer/
├── app.py              # Flask web application
├── config.py           # Configuration settings
├── database.py         # SQLite database models & helpers
├── face_engine.py      # Face detection, encoding & recognition
├── requirements.txt    # Python dependencies
├── templates/          # Jinja2 HTML templates
│   ├── base.html
│   ├── index.html      # Dashboard
│   ├── students.html   # Student list
│   ├── add_student.html# Registration form
│   ├── live_session.html# Live camera + attendance
│   └── report.html     # Session report
└── static/
    ├── css/style.css   # Stylesheet
    └── uploads/students/ # Student face photos
```

## Tech Stack

- **Backend:** Python, Flask
- **Face Recognition:** face_recognition (dlib), OpenCV
- **Database:** SQLite
- **Frontend:** HTML, CSS (custom dark theme), vanilla JavaScript
