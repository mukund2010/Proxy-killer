import os
from functools import wraps
from datetime import datetime, timedelta

from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, Response, jsonify, session,
)

import config
import database as db
from face_engine import AttendanceCamera, encode_face_from_file

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config["UPLOAD_FOLDER"] = config.UPLOAD_FOLDER

camera_instance: AttendanceCamera | None = None


# ───────── Auth decorators ─────────

def teacher_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "teacher":
            flash("Please login as a teacher.", "error")
            return redirect(url_for("teacher_login"))
        return f(*args, **kwargs)
    return decorated


def student_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "student":
            flash("Please login as a student.", "error")
            return redirect(url_for("student_login"))
        return f(*args, **kwargs)
    return decorated


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in {"png", "jpg", "jpeg"}


# ───────── Landing page ─────────

@app.route("/")
def landing():
    if session.get("role") == "teacher":
        return redirect(url_for("teacher_dashboard"))
    if session.get("role") == "student":
        return redirect(url_for("student_dashboard"))
    return render_template("landing.html")


# ───────── Teacher auth ─────────

@app.route("/teacher/register", methods=["GET", "POST"])
def teacher_register():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"].strip()
        name = request.form["name"].strip()

        if not username or not password or not name:
            flash("All fields are required.", "error")
            return redirect(url_for("teacher_register"))
        if len(password) < 4:
            flash("Password must be at least 4 characters.", "error")
            return redirect(url_for("teacher_register"))

        try:
            db.register_teacher(username, password, name)
            flash("Registration successful! Please login.", "success")
            return redirect(url_for("teacher_login"))
        except Exception as e:
            if "UNIQUE" in str(e):
                flash("Username already taken.", "error")
            else:
                flash(str(e), "error")
            return redirect(url_for("teacher_register"))

    return render_template("teacher_register.html")


@app.route("/teacher/login", methods=["GET", "POST"])
def teacher_login():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"].strip()
        teacher = db.authenticate_teacher(username, password)
        if teacher:
            session["role"] = "teacher"
            session["user_id"] = teacher["id"]
            session["user_name"] = teacher["name"]
            flash(f"Welcome, {teacher['name']}!", "success")
            return redirect(url_for("teacher_dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("teacher_login.html")


# ───────── Student auth ─────────

@app.route("/student/register", methods=["GET", "POST"])
def student_register():
    if request.method == "POST":
        roll_no = request.form["roll_no"].strip()
        password = request.form["password"].strip()
        name = request.form["name"].strip()
        section = request.form.get("section", "").strip()
        photo = request.files.get("photo")

        if not roll_no or not password or not name:
            flash("Roll number, password, and name are required.", "error")
            return redirect(url_for("student_register"))
        if len(password) < 4:
            flash("Password must be at least 4 characters.", "error")
            return redirect(url_for("student_register"))
        if not photo or not allowed_file(photo.filename):
            flash("Please upload a valid face photo (jpg/png).", "error")
            return redirect(url_for("student_register"))

        filename = f"{roll_no}_{photo.filename}"
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        photo.save(filepath)

        encoding = encode_face_from_file(filepath)
        if encoding is None:
            os.remove(filepath)
            flash("No face detected. Please upload a clear, front-facing photo.", "error")
            return redirect(url_for("student_register"))

        try:
            db.add_student(roll_no, password, name, section, filepath, encoding)
            flash("Registration successful! Please login.", "success")
            return redirect(url_for("student_login"))
        except Exception as e:
            os.remove(filepath)
            if "UNIQUE" in str(e):
                flash(f"Roll number {roll_no} already registered.", "error")
            else:
                flash(str(e), "error")
            return redirect(url_for("student_register"))

    return render_template("student_register.html")


@app.route("/student/login", methods=["GET", "POST"])
def student_login():
    if request.method == "POST":
        roll_no = request.form["roll_no"].strip()
        password = request.form["password"].strip()
        student = db.authenticate_student(roll_no, password)
        if student:
            session["role"] = "student"
            session["user_id"] = student["id"]
            session["user_name"] = student["name"]
            session["roll_no"] = student["roll_no"]
            flash(f"Welcome, {student['name']}!", "success")
            return redirect(url_for("student_dashboard"))
        flash("Invalid roll number or password.", "error")
    return render_template("student_login.html")


# ───────── Logout ─────────

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("landing"))


# ───────── Teacher dashboard ─────────

@app.route("/teacher/dashboard")
@teacher_required
def teacher_dashboard():
    active = db.get_active_session()
    students = db.get_all_students()
    sessions = db.get_all_sessions()
    return render_template("teacher_dashboard.html", active_session=active, students=students, sessions=sessions)


@app.route("/teacher/students")
@teacher_required
def teacher_students():
    section = request.args.get("section", "")
    students = db.get_all_students(section if section else None)
    return render_template("teacher_students.html", students=students, current_section=section)


@app.route("/teacher/students/<int:student_id>/delete", methods=["POST"])
@teacher_required
def delete_student(student_id):
    student = db.get_student(student_id)
    if student and student["photo_path"] and os.path.exists(student["photo_path"]):
        os.remove(student["photo_path"])
    db.delete_student(student_id)
    flash("Student deleted.", "success")
    return redirect(url_for("teacher_students"))


# ───────── Sessions (teacher only) ─────────

@app.route("/teacher/session/start", methods=["POST"])
@teacher_required
def start_session():
    global camera_instance

    active = db.get_active_session()
    if active:
        flash("A session is already running. End it first.", "error")
        return redirect(url_for("teacher_dashboard"))

    subject = request.form.get("subject", "General").strip()
    section = request.form.get("section", "").strip()
    cutoff_min = int(request.form.get("cutoff_minutes", config.LATE_CUTOFF_MINUTES))
    class_duration = int(request.form.get("class_duration", 60))
    min_presence = int(request.form.get("min_presence", round(class_duration * config.MIN_PRESENCE_PERCENT / 100)))

    now = datetime.now()
    cutoff_at = now + timedelta(minutes=cutoff_min)

    session_id = db.create_session(
        subject, section, now.isoformat(), cutoff_at.isoformat(),
        class_duration, min_presence, teacher_id=session.get("user_id"),
    )

    camera_instance = AttendanceCamera(session_id, config.CAMERA_INDEX)
    camera_instance.start()

    flash(f"Session started! {class_duration} min class, must stay {min_presence} min.", "success")
    return redirect(url_for("live_session"))


@app.route("/teacher/session/end", methods=["POST"])
@teacher_required
def end_session():
    global camera_instance

    active = db.get_active_session()
    if active:
        db.finalize_attendance(active["id"])
        db.end_session(active["id"])

    if camera_instance:
        camera_instance.stop()
        camera_instance = None

    flash("Session ended. Attendance finalized.", "success")
    return redirect(url_for("teacher_dashboard"))


@app.route("/teacher/session/live")
@teacher_required
def live_session():
    active = db.get_active_session()
    if not active:
        flash("No active session.", "error")
        return redirect(url_for("teacher_dashboard"))
    attendance = db.get_session_attendance(active["id"])
    return render_template("live_session.html", session=active, attendance=attendance)


@app.route("/teacher/session/<int:session_id>/report")
@teacher_required
def session_report(session_id):
    all_sessions = db.get_all_sessions()
    sess = None
    for s in all_sessions:
        if s["id"] == session_id:
            sess = s
            break
    if not sess:
        flash("Session not found.", "error")
        return redirect(url_for("teacher_dashboard"))
    attendance = db.get_session_attendance(session_id)
    present = sum(1 for a in attendance if a["status"] == "present")
    late = sum(1 for a in attendance if a["status"] == "late")
    absent = sum(1 for a in attendance if a["status"] == "absent")
    short_stay = sum(1 for a in attendance if a["status"] == "short_stay")
    return render_template("report.html", session=sess, attendance=attendance,
                           present=present, late=late, absent=absent, short_stay=short_stay)


# ───────── Student dashboard ─────────

@app.route("/student/dashboard")
@student_required
def student_dashboard():
    student = db.get_student(session["user_id"])
    records = db.get_student_attendance(session["user_id"])
    total = len(records)
    present = sum(1 for r in records if r["status"] == "present")
    late = sum(1 for r in records if r["status"] == "late")
    absent = sum(1 for r in records if r["status"] in ("absent", "short_stay"))
    percentage = round((present + late) / total * 100, 1) if total > 0 else 0
    return render_template("student_dashboard.html", student=student, records=records,
                           total=total, present=present, late=late, absent=absent, percentage=percentage)


# ───────── Video feed ─────────

def gen_frames():
    global camera_instance
    while camera_instance and camera_instance.running:
        frame_bytes = camera_instance.get_frame()
        if frame_bytes is None:
            break
        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n")


@app.route("/video_feed")
def video_feed():
    return Response(gen_frames(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/api/attendance/<int:session_id>")
def api_attendance(session_id):
    rows = db.get_session_attendance(session_id)
    data = [{
        "roll_no": r["roll_no"], "name": r["name"], "status": r["status"],
        "marked_at": r["marked_at"], "presence_minutes": r["presence_minutes"],
    } for r in rows]
    return jsonify(data)


# ───────── Boot ─────────

if __name__ == "__main__":
    db.init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
