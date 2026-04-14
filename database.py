import sqlite3
import json
import math
from datetime import datetime

from werkzeug.security import generate_password_hash, check_password_hash

from config import DATABASE


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS teachers (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT    UNIQUE NOT NULL,
            password_hash TEXT    NOT NULL,
            name          TEXT    NOT NULL,
            created_at    TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS students (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            roll_no       TEXT    UNIQUE NOT NULL,
            password_hash TEXT    NOT NULL,
            name          TEXT    NOT NULL,
            section       TEXT    NOT NULL DEFAULT '',
            photo_path    TEXT,
            face_encoding TEXT,
            created_at    TEXT    DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id                    INTEGER PRIMARY KEY AUTOINCREMENT,
            teacher_id            INTEGER,
            subject               TEXT    NOT NULL,
            section               TEXT    NOT NULL DEFAULT '',
            started_at            TEXT    NOT NULL,
            cutoff_at             TEXT    NOT NULL,
            ended_at              TEXT,
            is_active             INTEGER DEFAULT 1,
            class_duration_minutes INTEGER NOT NULL DEFAULT 60,
            min_presence_minutes   INTEGER NOT NULL DEFAULT 50,
            FOREIGN KEY (teacher_id) REFERENCES teachers(id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id       INTEGER NOT NULL,
            student_id       INTEGER NOT NULL,
            status           TEXT    NOT NULL DEFAULT 'absent',
            marked_at        TEXT,
            first_seen_at    TEXT,
            last_seen_at     TEXT,
            presence_minutes REAL    DEFAULT 0,
            FOREIGN KEY (session_id) REFERENCES sessions(id),
            FOREIGN KEY (student_id) REFERENCES students(id),
            UNIQUE(session_id, student_id)
        );
    """)
    conn.commit()
    conn.close()


# --------------- Teacher helpers ---------------

def register_teacher(username, password, name):
    conn = get_db()
    conn.execute(
        "INSERT INTO teachers (username, password_hash, name) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), name),
    )
    conn.commit()
    conn.close()


def authenticate_teacher(username, password):
    conn = get_db()
    row = conn.execute("SELECT * FROM teachers WHERE username = ?", (username,)).fetchone()
    conn.close()
    if row and check_password_hash(row["password_hash"], password):
        return row
    return None


def get_teacher(teacher_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM teachers WHERE id = ?", (teacher_id,)).fetchone()
    conn.close()
    return row


# --------------- Student helpers ---------------

def add_student(roll_no, password, name, section, photo_path, face_encoding):
    conn = get_db()
    encoding_json = json.dumps(face_encoding.tolist()) if face_encoding is not None else None
    conn.execute(
        "INSERT INTO students (roll_no, password_hash, name, section, photo_path, face_encoding) VALUES (?, ?, ?, ?, ?, ?)",
        (roll_no, generate_password_hash(password), name, section, photo_path, encoding_json),
    )
    conn.commit()
    conn.close()


def authenticate_student(roll_no, password):
    conn = get_db()
    row = conn.execute("SELECT * FROM students WHERE roll_no = ?", (roll_no,)).fetchone()
    conn.close()
    if row and check_password_hash(row["password_hash"], password):
        return row
    return None


def get_student_by_roll(roll_no):
    conn = get_db()
    row = conn.execute("SELECT * FROM students WHERE roll_no = ?", (roll_no,)).fetchone()
    conn.close()
    return row


def get_all_students(section=None):
    conn = get_db()
    if section:
        rows = conn.execute("SELECT * FROM students WHERE section = ? ORDER BY roll_no", (section,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM students ORDER BY roll_no").fetchall()
    conn.close()
    return rows


def get_student(student_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    conn.close()
    return row


def delete_student(student_id):
    conn = get_db()
    conn.execute("DELETE FROM attendance WHERE student_id = ?", (student_id,))
    conn.execute("DELETE FROM students WHERE id = ?", (student_id,))
    conn.commit()
    conn.close()


def load_known_faces():
    """Return (ids, names, encodings) for all registered students."""
    import numpy as np

    conn = get_db()
    rows = conn.execute("SELECT id, name, face_encoding FROM students WHERE face_encoding IS NOT NULL").fetchall()
    conn.close()

    ids, names, encodings = [], [], []
    for r in rows:
        ids.append(r["id"])
        names.append(r["name"])
        encodings.append(np.array(json.loads(r["face_encoding"])))
    return ids, names, encodings


# --------------- Session helpers ---------------

def create_session(subject, section, started_at, cutoff_at, class_duration_minutes, min_presence_minutes, teacher_id=None):
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO sessions
           (teacher_id, subject, section, started_at, cutoff_at, class_duration_minutes, min_presence_minutes)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (teacher_id, subject, section, started_at, cutoff_at, class_duration_minutes, min_presence_minutes),
    )
    session_id = cur.lastrowid

    students = get_all_students(section if section else None)
    for s in students:
        conn.execute(
            "INSERT INTO attendance (session_id, student_id, status) VALUES (?, ?, 'absent')",
            (session_id, s["id"]),
        )
    conn.commit()
    conn.close()
    return session_id


def get_active_session():
    conn = get_db()
    row = conn.execute("SELECT * FROM sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return row


def end_session(session_id):
    conn = get_db()
    conn.execute(
        "UPDATE sessions SET is_active = 0, ended_at = ? WHERE id = ?",
        (datetime.now().isoformat(), session_id),
    )
    conn.commit()
    conn.close()


def get_all_sessions():
    conn = get_db()
    rows = conn.execute("SELECT * FROM sessions ORDER BY id DESC").fetchall()
    conn.close()
    return rows


# --------------- Attendance helpers ---------------

def record_sighting(session_id, student_id, is_late=False):
    """
    Called every time a student's face is recognised in a frame.
    - Sets first_seen_at on the first detection.
    - Always updates last_seen_at to the current time.
    - Updates presence_minutes = (last_seen - first_seen).
    - Sets status to 'present' or 'late' (late only on first detection after cutoff).
    """
    conn = get_db()
    now = datetime.now().isoformat()

    row = conn.execute(
        "SELECT first_seen_at, status FROM attendance WHERE session_id = ? AND student_id = ?",
        (session_id, student_id),
    ).fetchone()

    if row is None:
        conn.close()
        return

    first_seen = row["first_seen_at"]
    current_status = row["status"]

    if first_seen is None:
        # First time seeing this student in this session
        new_status = "late" if is_late else "present"
        conn.execute(
            """UPDATE attendance
               SET first_seen_at = ?, last_seen_at = ?, marked_at = ?, status = ?, presence_minutes = 0
               WHERE session_id = ? AND student_id = ?""",
            (now, now, now, new_status, session_id, student_id),
        )
    else:
        # Already seen before — update last_seen and recalculate duration
        first_dt = datetime.fromisoformat(first_seen)
        now_dt = datetime.now()
        minutes = (now_dt - first_dt).total_seconds() / 60.0

        conn.execute(
            """UPDATE attendance
               SET last_seen_at = ?, presence_minutes = ?
               WHERE session_id = ? AND student_id = ?""",
            (now, round(minutes, 1), session_id, student_id),
        )

    conn.commit()
    conn.close()


def finalize_attendance(session_id):
    """
    Called when a session ends.
    Downgrades students who were detected but didn't stay long enough
    to status 'short_stay' (treated as absent).
    """
    conn = get_db()
    session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if session is None:
        conn.close()
        return

    min_minutes = session["min_presence_minutes"]

    # Anyone who was seen but stayed less than the minimum
    conn.execute(
        """UPDATE attendance
           SET status = 'short_stay'
           WHERE session_id = ?
             AND status IN ('present', 'late')
             AND presence_minutes < ?""",
        (session_id, min_minutes),
    )
    conn.commit()
    conn.close()


def get_session_attendance(session_id):
    conn = get_db()
    rows = conn.execute("""
        SELECT a.*, s.name, s.roll_no, s.section
        FROM attendance a
        JOIN students s ON a.student_id = s.id
        WHERE a.session_id = ?
        ORDER BY s.roll_no
    """, (session_id,)).fetchall()
    conn.close()
    return rows


def get_student_attendance(student_id):
    conn = get_db()
    rows = conn.execute("""
        SELECT a.*, ss.subject, ss.started_at
        FROM attendance a
        JOIN sessions ss ON a.session_id = ss.id
        WHERE a.student_id = ?
        ORDER BY ss.started_at DESC
    """, (student_id,)).fetchall()
    conn.close()
    return rows
