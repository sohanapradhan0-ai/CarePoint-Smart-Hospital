import os
import uuid
import json
import re
import secrets
import smtplib
from email.message import EmailMessage
from datetime import date, datetime, time, timedelta
from functools import wraps
from time import sleep

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, send_file, send_from_directory, abort, jsonify
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

import mysql.connector
from mysql.connector import IntegrityError

from dotenv import load_dotenv
from google import genai
from google.genai import types

# Load .env before reading any environment variables.
load_dotenv()

app = Flask(__name__)

# DOCTOR PROFILE PHOTO CONFIGURATION

DOCTOR_UPLOAD_FOLDER = os.path.join(
    app.root_path,
    "static",
    "uploads",
    "doctors"
)

ALLOWED_DOCTOR_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

MAX_DOCTOR_PHOTO_SIZE = 2 * 1024 * 1024  # 2 MB

os.makedirs(DOCTOR_UPLOAD_FOLDER, exist_ok=True)


def allowed_doctor_photo(filename):
    return (
        "." in filename and
        filename.rsplit(".", 1)[1].lower()
        in ALLOWED_DOCTOR_EXTENSIONS
    )
app.secret_key = os.environ.get(
    "SECRET_KEY", "development-secret-change-before-production"
)

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "root",
    "database": "smart_hospital"
}

UPLOAD_FOLDER = os.path.join(app.root_path, "private_reports")
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
MAX_REPORT_SIZE = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["MAX_CONTENT_LENGTH"] = MAX_REPORT_SIZE

LANGUAGES = {
    "en": "English",
    "hi": "हिन्दी",
    "or": "ଓଡ଼ିଆ"
}

TEXTS = {
    "en": {
        "home": "Home",
        "dashboard": "Dashboard",
        "book": "Book Appointment",
        "queue": "Smart Queue",
        "assistant": "Health Assistant",
        "availability": "Doctor Availability",
        "analytics": "Analytics",
        "logout": "Logout"
    },
    "hi": {
        "home": "होम",
        "dashboard": "डैशबोर्ड",
        "book": "अपॉइंटमेंट बुक करें",
        "queue": "स्मार्ट कतार",
        "assistant": "हेल्थ असिस्टेंट",
        "availability": "डॉक्टर की उपलब्धता",
        "analytics": "एनालिटिक्स",
        "logout": "लॉगआउट"
    },
    "or": {
        "home": "ମୁଖ୍ୟ ପୃଷ୍ଠା",
        "dashboard": "ଡ୍ୟାସବୋର୍ଡ",
        "book": "ଆପଏଣ୍ଟମେଣ୍ଟ ବୁକ୍ କରନ୍ତୁ",
        "queue": "ସ୍ମାର୍ଟ କ୍ୟୁ",
        "assistant": "ହେଲ୍ଥ ଆସିଷ୍ଟାଣ୍ଟ",
        "availability": "ଡାକ୍ତରଙ୍କ ଉପଲବ୍ଧତା",
        "analytics": "ଆନାଲିଟିକ୍ସ",
        "logout": "ଲଗ୍ ଆଉଟ୍"
    }
}


@app.context_processor
def inject_language():
    lang = session.get("language", "en")
    return {
        "languages": LANGUAGES,
        "current_language": lang,
        "t": TEXTS.get(lang, TEXTS["en"])
    }


@app.template_filter("date_display")
def date_display(value):
    return value.strftime("%d-%m-%Y") if hasattr(value, "strftime") else value


def get_db():
    return mysql.connector.connect(**DB_CONFIG)


def query_db(sql, params=(), fetch="all"):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, params)

        if fetch == "one":
            return cur.fetchone()
        if fetch == "all":
            return cur.fetchall()

        conn.commit()
        return None
    finally:
        cur.close()
        conn.close()


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                flash("You do not have permission.", "danger")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def current_doctor():
    return query_db(
        "SELECT id FROM doctors WHERE user_id=%s",
        (session["user_id"],),
        "one"
    )


def allowed_report(filename):
    return (
        "." in filename and
        filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# ---------------------------------------------------------
# AI MEDICAL ANALYSIS STORAGE
# ---------------------------------------------------------
AI_ANALYSIS_MAX_FILE_SIZE = 5 * 1024 * 1024
AI_ANALYSIS_ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
AI_ANALYSIS_ALLOWED_REPORT_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
AI_ANALYSIS_ALLOWED_SCAN_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}

AI_ANALYSIS_UPLOAD_FOLDER = os.path.join(
    app.root_path, "private_reports", "ai_medical_analyses"
)
os.makedirs(AI_ANALYSIS_UPLOAD_FOLDER, exist_ok=True)


def ensure_ai_analysis_table():
    """Create the AI analysis table safely if it does not already exist."""
    query_db("""
        CREATE TABLE IF NOT EXISTS ai_medical_analyses (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
            patient_id BIGINT NOT NULL,
            patient_photo_path VARCHAR(500) NOT NULL,
            report_path VARCHAR(500) NOT NULL,
            scan_path VARCHAR(500) NOT NULL,
            summary TEXT NOT NULL,
            findings_json LONGTEXT NOT NULL,
            model_name VARCHAR(120) NOT NULL,
            doctor_review_status VARCHAR(30) NOT NULL DEFAULT 'Pending',
            consent_given TINYINT(1) NOT NULL DEFAULT 1,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_ai_analysis_patient_created (patient_id, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """, fetch="none")


def save_ai_analysis_upload(upload, allowed_extensions, label):
    """Validate and privately save one AI-analysis upload."""
    if not upload or not upload.filename:
        raise ValueError(f"Please select the {label} file.")

    original_name = secure_filename(upload.filename)
    if not original_name or "." not in original_name:
        raise ValueError(f"Invalid {label} filename.")

    extension = original_name.rsplit(".", 1)[1].lower()
    if extension not in allowed_extensions:
        allowed_text = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"{label.title()} must be one of: {allowed_text}.")

    content = upload.read()
    if not content:
        raise ValueError(f"{label.title()} file is empty.")
    if len(content) > AI_ANALYSIS_MAX_FILE_SIZE:
        raise ValueError(f"{label.title()} must be 5 MB or smaller.")

    mime_map = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp"
    }
    stored_name = f"{uuid.uuid4().hex}_{label}.{extension}"
    stored_path = os.path.join(AI_ANALYSIS_UPLOAD_FOLDER, stored_name)

    with open(stored_path, "wb") as output_file:
        output_file.write(content)

    return {
        "path": stored_path,
        "data": content,
        "mime_type": mime_map[extension],
        "original_name": original_name
    }


def parse_ai_analysis_json(raw_text):
    """Parse Gemini JSON output and normalize safe body-region labels."""
    text_value = (raw_text or "").strip()
    text_value = re.sub(r"^```(?:json)?\s*", "", text_value, flags=re.IGNORECASE)
    text_value = re.sub(r"\s*```$", "", text_value)

    try:
        result = json.loads(text_value)
    except (TypeError, json.JSONDecodeError):
        result = {
            "summary": text_value[:4000] or "No readable analysis was returned.",
            "findings": [],
            "body_regions": [],
            "limitations": "The AI response could not be parsed as structured data."
        }

    if not isinstance(result, dict):
        result = {}

    allowed_regions = {
        "head", "chest", "abdomen", "pelvis",
        "left_arm", "right_arm", "left_leg", "right_leg",
        "back", "other"
    }

    regions = result.get("body_regions", [])
    if not isinstance(regions, list):
        regions = []

    cleaned_regions = []
    for region in regions:
        if isinstance(region, str):
            name = region.strip().lower().replace(" ", "_").replace("-", "_")
        elif isinstance(region, dict):
            name = str(region.get("region", "")).strip().lower()
            name = name.replace(" ", "_").replace("-", "_")
        else:
            continue

        if name in allowed_regions and name not in cleaned_regions:
            cleaned_regions.append(name)

    result["body_regions"] = cleaned_regions

    allowed_organs = {
        "brain", "lungs", "heart", "liver", "stomach", "kidneys",
        "intestines", "pancreas", "spleen", "bladder", "spine",
        "bones", "muscles"
    }
    organs = result.get("organs", [])
    if not isinstance(organs, list):
        organs = []
    cleaned_organs = []
    for organ in organs:
        if isinstance(organ, str):
            name = organ.strip().lower().replace(" ", "_").replace("-", "_")
        elif isinstance(organ, dict):
            name = str(organ.get("organ", "")).strip().lower()
            name = name.replace(" ", "_").replace("-", "_")
        else:
            continue
        if name in allowed_organs and name not in cleaned_organs:
            cleaned_organs.append(name)
    result["organs"] = cleaned_organs

    if not isinstance(result.get("findings"), list):
        result["findings"] = []
    result["summary"] = str(
        result.get("summary") or "No summary was returned by the AI."
    )[:4000]
    result["limitations"] = str(
        result.get("limitations") or
        "AI-assisted information only. A qualified doctor must review the original records."
    )[:2000]

    return result


@app.route("/")
def home():
    doctors = query_db("""
        SELECT
            d.id,
            d.profile_photo,
            d.specialization,
            u.full_name
        FROM doctors d
        JOIN users u ON u.id = d.user_id
        ORDER BY u.full_name
    """)

    return render_template(
        "index.html",
        doctors=doctors
    )

@app.route("/language/<lang>")
def change_language(lang):
    if lang not in LANGUAGES:
        flash("Unsupported language.", "warning")
    else:
        session["language"] = lang
    return redirect(request.referrer or url_for("home"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or len(password) < 8:
            flash("Enter all details. Password needs 8 characters.", "danger")
            return render_template("register.html")

        try:
            query_db("""
                INSERT INTO users
                (full_name, email, password_hash, role)
                VALUES (%s, %s, %s, 'patient')
            """, (
                name, email, generate_password_hash(password)
            ), "none")

            flash("Registration successful. Please login.", "success")
            return redirect(url_for("login"))

        except IntegrityError:
            flash("This email is already registered.", "danger")
        except mysql.connector.Error:
            app.logger.exception("Registration database error")
            flash("Database error. Check MySQL settings.", "danger")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = query_db(
            "SELECT * FROM users WHERE email=%s",
            (email,), "one"
        )

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["full_name"]
            session["role"] = user["role"]
            session["language"] = "en"
            return redirect(url_for("dashboard"))

        flash("Incorrect email or password.", "danger")

    return render_template("login.html")


# ---------------------------------------------------------
# SECURE FORGOT PASSWORD WITH EMAIL OTP
# ---------------------------------------------------------

def ensure_password_reset_table():
    query_db("""
        CREATE TABLE IF NOT EXISTS password_reset_otps (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            otp_hash VARCHAR(255) NOT NULL,
            expires_at DATETIME NOT NULL,
            attempts INT NOT NULL DEFAULT 0,
            used_at DATETIME NULL,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_reset_user_created (user_id, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """, fetch="none")


def send_reset_otp_email(receiver_email, otp):
    mail_username = os.getenv("MAIL_USERNAME", "").strip()
    mail_password = os.getenv("MAIL_PASSWORD", "").replace(" ", "")
    mail_server = os.getenv("MAIL_SERVER", "smtp.gmail.com").strip()
    mail_port = int(os.getenv("MAIL_PORT", "587"))

    if not mail_username or not mail_password:
        raise RuntimeError("MAIL_USERNAME or MAIL_PASSWORD is missing from .env.")

    message = EmailMessage()
    message["Subject"] = "CarePoint Password Reset OTP"
    message["From"] = mail_username
    message["To"] = receiver_email
    message.set_content(
        "Hello,\n\n"
        "We received a request to reset your CarePoint password.\n"
        f"Your 6-digit OTP is: {otp}\n\n"
        "This OTP is valid for 5 minutes and can be used only once.\n"
        "If you did not request this, ignore this email.\n\n"
        "CarePoint Healthcare Team"
    )

    with smtplib.SMTP(mail_server, mail_port, timeout=20) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(mail_username, mail_password)
        server.send_message(message)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email:
            flash("Please enter your registered email.", "danger")
            return render_template("forgot_password.html")

        try:
            ensure_password_reset_table()
            user = query_db(
                "SELECT id, email FROM users WHERE email=%s LIMIT 1",
                (email,), "one"
            )

            # Use the same public response for unknown email addresses.
            if not user:
                flash("If this email is registered, an OTP will be sent.", "info")
                return redirect(url_for("forgot_password"))

            recent = query_db("""
                SELECT id FROM password_reset_otps
                WHERE user_id=%s AND created_at >= %s
                ORDER BY id DESC LIMIT 1
            """, (user["id"], datetime.now() - timedelta(seconds=60)), "one")

            if recent:
                flash("Please wait 60 seconds before requesting another OTP.", "warning")
                return render_template("forgot_password.html")

            otp = f"{secrets.randbelow(1000000):06d}"

            # Send before inserting, so SMTP failure does not create a dead OTP.
            send_reset_otp_email(user["email"], otp)

            query_db("""
                UPDATE password_reset_otps
                SET used_at=NOW()
                WHERE user_id=%s AND used_at IS NULL
            """, (user["id"],), "none")

            query_db("""
                INSERT INTO password_reset_otps
                    (user_id, otp_hash, expires_at, attempts)
                VALUES (%s, %s, %s, 0)
            """, (
                user["id"], generate_password_hash(otp),
                datetime.now() + timedelta(minutes=5)
            ), "none")

            session.pop("password_reset_user_id", None)
            session.pop("password_reset_otp_id", None)
            session.pop("password_reset_verified", None)
            session["password_reset_user_id"] = user["id"]

            flash("OTP sent to your registered email. It is valid for 5 minutes.", "success")
            return redirect(url_for("verify_reset_otp"))

        except Exception:
            app.logger.exception("Password reset OTP request failed")
            flash("Unable to send OTP. Check Gmail settings in .env and try again.", "danger")

    return render_template("forgot_password.html")


@app.route("/verify-reset-otp", methods=["GET", "POST"])
def verify_reset_otp():
    user_id = session.get("password_reset_user_id")
    if not user_id:
        flash("Please request a password reset OTP first.", "warning")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        otp = request.form.get("otp", "").strip()
        if not otp.isdigit() or len(otp) != 6:
            flash("Enter a valid 6-digit OTP.", "danger")
            return render_template("verify_otp.html")

        try:
            ensure_password_reset_table()
            reset = query_db("""
                SELECT id, otp_hash, expires_at, attempts
                FROM password_reset_otps
                WHERE user_id=%s AND used_at IS NULL
                ORDER BY id DESC LIMIT 1
            """, (user_id,), "one")

            if not reset:
                flash("OTP not found. Please request a new OTP.", "danger")
                return redirect(url_for("forgot_password"))

            if reset["expires_at"] <= datetime.now():
                query_db("UPDATE password_reset_otps SET used_at=NOW() WHERE id=%s",
                         (reset["id"],), "none")
                flash("OTP expired. Please request a new one.", "warning")
                return redirect(url_for("forgot_password"))

            if reset["attempts"] >= 5:
                query_db("UPDATE password_reset_otps SET used_at=NOW() WHERE id=%s",
                         (reset["id"],), "none")
                flash("Too many incorrect attempts. Request a new OTP.", "danger")
                return redirect(url_for("forgot_password"))

            if not check_password_hash(reset["otp_hash"], otp):
                query_db("""
                    UPDATE password_reset_otps SET attempts=attempts+1 WHERE id=%s
                """, (reset["id"],), "none")
                flash("Incorrect OTP. Please try again.", "danger")
                return render_template("verify_otp.html")

            session["password_reset_verified"] = True
            session["password_reset_otp_id"] = reset["id"]
            return redirect(url_for("reset_password"))

        except Exception:
            app.logger.exception("Password reset OTP verification failed")
            flash("Could not verify OTP. Please try again.", "danger")

    return render_template("verify_otp.html")


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    user_id = session.get("password_reset_user_id")
    otp_id = session.get("password_reset_otp_id")

    if not user_id or not otp_id or not session.get("password_reset_verified"):
        flash("Please verify your email OTP first.", "warning")
        return redirect(url_for("forgot_password"))

    try:
        ensure_password_reset_table()
        reset = query_db("""
            SELECT id, expires_at, used_at
            FROM password_reset_otps
            WHERE id=%s AND user_id=%s LIMIT 1
        """, (otp_id, user_id), "one")

        if (not reset or reset["used_at"] is not None
                or reset["expires_at"] <= datetime.now()):
            session.pop("password_reset_user_id", None)
            session.pop("password_reset_otp_id", None)
            session.pop("password_reset_verified", None)
            flash("Your OTP session expired. Please request a new OTP.", "warning")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if len(password) < 8:
                flash("Password must contain at least 8 characters.", "danger")
                return render_template("reset_password.html")
            if password != confirm_password:
                flash("Passwords do not match.", "danger")
                return render_template("reset_password.html")

            query_db("""
                UPDATE users SET password_hash=%s WHERE id=%s
            """, (generate_password_hash(password), user_id), "none")

            query_db("""
                UPDATE password_reset_otps SET used_at=NOW()
                WHERE id=%s AND user_id=%s AND used_at IS NULL
            """, (otp_id, user_id), "none")

            session.pop("password_reset_user_id", None)
            session.pop("password_reset_otp_id", None)
            session.pop("password_reset_verified", None)
            flash("Password changed successfully. Please login with your new password.", "success")
            return redirect(url_for("login"))

    except Exception:
        app.logger.exception("Password reset operation failed")
        flash("Unable to reset password. Please try again.", "danger")

    return render_template("reset_password.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required
def dashboard():
    role = session["role"]

    if role == "admin":
        stats = {
            "patients": query_db(
                "SELECT COUNT(*) AS n FROM users WHERE role='patient'",
                fetch="one"
            )["n"],
            "doctors": query_db(
                "SELECT COUNT(*) AS n FROM doctors", fetch="one"
            )["n"],
            "appointments": query_db(
                "SELECT COUNT(*) AS n FROM appointments", fetch="one"
            )["n"],
            "pending": query_db(
                "SELECT COUNT(*) AS n FROM appointments WHERE status='Pending'",
                fetch="one"
            )["n"]
        }

        appointments = query_db("""
            SELECT a.*, p.full_name AS patient_name,
                   du.full_name AS doctor_name
            FROM appointments a
            JOIN users p ON p.id=a.patient_id
            JOIN doctors d ON d.id=a.doctor_id
            JOIN users du ON du.id=d.user_id
            ORDER BY a.appointment_date DESC, a.appointment_time DESC
        """)

        return render_template(
            "admin_dashboard.html",
            stats=stats,
            appointments=appointments
        )

    if role == "doctor":
        doctor = current_doctor()
        if not doctor:
            flash("Ask the admin to complete your doctor profile.", "warning")
            return redirect(url_for("home"))

        appointments = query_db("""
            SELECT a.*, p.full_name AS patient_name
            FROM appointments a
            JOIN users p ON p.id=a.patient_id
            WHERE a.doctor_id=%s
            ORDER BY a.appointment_date, a.appointment_time
        """, (doctor["id"],))

        return render_template(
            "doctor_dashboard.html",
            appointments=appointments
        )

    appointments = query_db("""
        SELECT a.*, u.full_name AS doctor_name, d.specialization
        FROM appointments a
        JOIN doctors d ON d.id=a.doctor_id
        JOIN users u ON u.id=d.user_id
        WHERE a.patient_id=%s
        ORDER BY a.appointment_date DESC, a.appointment_time DESC
    """, (session["user_id"],))

    return render_template(
        "patient_dashboard.html",
        appointments=appointments
    )

# ---------------------------------------------------------
# EXISTING APPOINTMENT BOOKING + AUTOMATIC TOKEN
# ---------------------------------------------------------
@app.route("/book", methods=["GET", "POST"])
@login_required
def book():
    if session["role"] != "patient":
        flash("Only patients can book appointments.", "danger")
        return redirect(url_for("dashboard"))

    doctors = query_db("""
        SELECT
            d.id,
            d.user_id,
            d.specialization,
            d.phone,
            d.profile_photo,
            u.full_name,
            u.email
        FROM doctors d
        JOIN users u ON u.id = d.user_id
        ORDER BY u.full_name
    """)

    if request.method == "POST":
        try:
            doctor_id = int(request.form.get("doctor_id", ""))
            appt_date = date.fromisoformat(
                request.form.get("appointment_date", "")
            )
            raw_time = request.form.get("appointment_time", "").strip()
            reason = request.form.get("reason", "").strip()[:500]

            if not raw_time:
                raise ValueError()

            appt_time = time.fromisoformat(raw_time)

            if appt_date < date.today():
                flash("Select today or a future date.", "danger")
            elif not any(d["id"] == doctor_id for d in doctors):
                flash("Select a valid doctor.", "danger")
            else:
                conn = get_db()
                cur = conn.cursor(dictionary=True)
                try:
                    conn.start_transaction()

                    # Prevent two requests assigning the same token at once.
                    cur.execute("""
                        SELECT COALESCE(MAX(token_number), 0) + 1 AS next_token
                        FROM appointments
                        WHERE doctor_id=%s AND appointment_date=%s
                        FOR UPDATE
                    """, (doctor_id, appt_date))
                    token = cur.fetchone()["next_token"]

                    cur.execute("""
                        INSERT INTO appointments
                        (patient_id, doctor_id, appointment_date,
                         appointment_time, reason, token_number, queue_status)
                        VALUES (%s, %s, %s, %s, %s, %s, 'Waiting')
                    """, (
                        session["user_id"], doctor_id, appt_date,
                        appt_time, reason, token
                    ))

                    conn.commit()
                    flash(
                        f"Appointment booked. Your token number is {token}.",
                        "success"
                    )
                    return redirect(url_for("queue"))
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    cur.close()
                    conn.close()

        except IntegrityError:
            flash("That doctor has already been booked for this time.", "danger")
        except (ValueError, TypeError):
            flash("Please enter valid appointment details.", "danger")
        except mysql.connector.Error:
            app.logger.exception("Appointment booking error")
            flash("Database error. Please try again.", "danger")

    return render_template(
        "book.html",
        doctors=doctors,
        today=date.today().isoformat()
    )


# ---------------------------------------------------------
# PATIENT VIEW: PUBLIC DOCTOR PROFILE
# ---------------------------------------------------------
@app.route("/doctor/<int:doctor_id>/public-profile")
@login_required
def public_doctor_profile(doctor_id):
    if session.get("role") != "patient":
        flash("Only patients can view this doctor profile.", "warning")
        return redirect(url_for("dashboard"))

    doctor = query_db("""
        SELECT
            d.id,
            d.user_id,
            d.specialization,
            d.phone,
            d.profile_photo,
            u.full_name,
            u.email
        FROM doctors d
        JOIN users u ON u.id = d.user_id
        WHERE d.id = %s
    """, (doctor_id,), "one")

    if not doctor:
        flash("Doctor profile not found.", "danger")
        return redirect(url_for("book"))

    # Availability is optional; do not depend on an unknown table schema.
    return render_template(
        "doctor_public_profile.html",
        doctor=doctor,
        availability=[]
    )


# Backward-compatible URL for doctor photos saved with /uploads/doctors/... paths.
@app.route("/uploads/doctors/<path:filename>")
def uploaded_doctor_photo(filename):
    return send_from_directory(DOCTOR_UPLOAD_FOLDER, filename)


# ---------------------------------------------------------
# SMART QUEUE
# ---------------------------------------------------------
@app.route("/queue")
@login_required
def queue():
    role = session["role"]

    if role == "patient":
        rows = query_db("""
            SELECT a.id, a.token_number, a.appointment_date,
                   a.appointment_time, a.status, a.queue_status,
                   u.full_name AS doctor_name, d.specialization
            FROM appointments a
            JOIN doctors d ON d.id=a.doctor_id
            JOIN users u ON u.id=d.user_id
            WHERE a.patient_id=%s
            ORDER BY a.appointment_date DESC, a.token_number
        """, (session["user_id"],))

    elif role == "doctor":
        doctor = current_doctor()
        if not doctor:
            flash("Doctor profile not found.", "warning")
            return redirect(url_for("dashboard"))

        rows = query_db("""
            SELECT a.*, p.full_name AS patient_name
            FROM appointments a
            JOIN users p ON p.id=a.patient_id
            WHERE a.doctor_id=%s AND a.appointment_date=%s
            ORDER BY a.token_number
        """, (doctor["id"], date.today()))

    else:
        rows = query_db("""
            SELECT a.*, p.full_name AS patient_name,
                   du.full_name AS doctor_name
            FROM appointments a
            JOIN users p ON p.id=a.patient_id
            JOIN doctors d ON d.id=a.doctor_id
            JOIN users du ON du.id=d.user_id
            WHERE a.appointment_date=%s
            ORDER BY a.doctor_id, a.token_number
        """, (date.today(),))

    return render_template("queue.html", appointments=rows)


@app.route("/queue/status/<int:appointment_id>", methods=["POST"])
@login_required
@role_required("doctor", "admin")
def update_queue_status(appointment_id):
    new_status = request.form.get("queue_status")
    allowed = {"Waiting", "Serving", "Done", "Skipped"}

    if new_status not in allowed:
        flash("Invalid queue status.", "danger")
        return redirect(url_for("queue"))

    if session["role"] == "admin":
        query_db("""
            UPDATE appointments SET queue_status=%s WHERE id=%s
        """, (new_status, appointment_id), "none")
    else:
        doctor = current_doctor()
        if not doctor:
            abort(403)
        query_db("""
            UPDATE appointments SET queue_status=%s
            WHERE id=%s AND doctor_id=%s
        """, (new_status, appointment_id, doctor["id"]), "none")

    flash("Queue updated.", "success")
    return redirect(url_for("queue"))


# ---------------------------------------------------------
# CANCEL APPOINTMENT
# ---------------------------------------------------------
@app.route("/cancel/<int:appointment_id>", methods=["POST"])
@login_required
def cancel(appointment_id):
    if session["role"] != "patient":
        flash("Only patients can cancel requests.", "danger")
        return redirect(url_for("dashboard"))

    query_db("""
        UPDATE appointments SET status='Cancelled'
        WHERE id=%s AND patient_id=%s AND status='Pending'
    """, (appointment_id, session["user_id"]), "none")

    flash("Pending appointment cancelled if it belonged to you.", "info")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------
# DOCTOR AVAILABILITY
# day_of_week: Monday=0, Sunday=6
# ---------------------------------------------------------
@app.route("/doctor/availability", methods=["GET", "POST"])
@login_required
@role_required("doctor")
def doctor_availability():
    doctor = current_doctor()
    if not doctor:
        flash("Doctor profile not found.", "danger")
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        try:
            day = int(request.form["day_of_week"])
            start = time.fromisoformat(request.form["start_time"])
            end = time.fromisoformat(request.form["end_time"])
            slot = int(request.form.get("slot_minutes", "30"))

            if day not in range(7) or start >= end or slot not in (15, 20, 30, 45, 60):
                raise ValueError()

            query_db("""
                INSERT INTO doctor_availability
                (doctor_id, day_of_week, start_time, end_time, slot_minutes)
                VALUES (%s, %s, %s, %s, %s)
            """, (doctor["id"], day, start, end, slot), "none")

            flash("Availability added.", "success")

        except (ValueError, KeyError):
            flash("Enter valid availability details.", "danger")
        except mysql.connector.Error:
            app.logger.exception("Availability save error")
            flash("Could not save availability. Check database migration.", "danger")

    slots = query_db("""
        SELECT * FROM doctor_availability
        WHERE doctor_id=%s
        ORDER BY day_of_week, start_time
    """, (doctor["id"],))

    return render_template("doctor_availability.html", slots=slots)


# ---------------------------------------------------------
# RESCHEDULE
# Patient can reschedule own Pending appointment.
# Admin can reschedule any appointment.
# ---------------------------------------------------------
@app.route("/reschedule/<int:appointment_id>", methods=["GET", "POST"])
@login_required
def reschedule(appointment_id):
    role = session["role"]

    if role not in ("patient", "admin"):
        flash("Only the patient or admin can reschedule.", "danger")
        return redirect(url_for("dashboard"))

    if role == "patient":
        appt = query_db("""
            SELECT * FROM appointments
            WHERE id=%s AND patient_id=%s AND status='Pending'
        """, (appointment_id, session["user_id"]), "one")
    else:
        appt = query_db("""
            SELECT * FROM appointments WHERE id=%s
        """, (appointment_id,), "one")

    if not appt:
        flash("Appointment not found or cannot be rescheduled.", "danger")
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        try:
            new_date = date.fromisoformat(request.form["appointment_date"])
            new_time = time.fromisoformat(request.form["appointment_time"])

            if new_date < date.today():
                raise ValueError()

            conn = get_db()
            cur = conn.cursor()
            try:
                conn.start_transaction()

                cur.execute("""
                    SELECT id FROM appointments
                    WHERE doctor_id=%s
                      AND appointment_date=%s
                      AND appointment_time=%s
                      AND status <> 'Cancelled'
                      AND id <> %s
                    FOR UPDATE
                """, (
                    appt["doctor_id"], new_date, new_time, appointment_id
                ))

                if cur.fetchone():
                    conn.rollback()
                    flash("That doctor is already booked at this time.", "danger")
                else:
                    cur.execute("""
                        INSERT INTO appointment_reschedule_history
                        (appointment_id, old_date, old_time, new_date,
                         new_time, changed_by)
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """, (
                        appointment_id,
                        appt["appointment_date"],
                        appt["appointment_time"],
                        new_date, new_time, session["user_id"]
                    ))

                    cur.execute("""
                        UPDATE appointments
                        SET appointment_date=%s, appointment_time=%s
                        WHERE id=%s
                    """, (new_date, new_time, appointment_id))

                    conn.commit()
                    flash("Appointment rescheduled.", "success")
                    return redirect(url_for("dashboard"))
            finally:
                cur.close()
                conn.close()

        except (ValueError, KeyError):
            flash("Enter a valid future date and time.", "danger")
        except mysql.connector.Error:
            app.logger.exception("Rescheduling error")
            flash("Could not reschedule. Please check the database.", "danger")

    return render_template("reschedule.html", appointment=appt)


# ---------------------------------------------------------
# PRESCRIPTION
# Doctor can create; patient can view their own.
# ---------------------------------------------------------
@app.route("/prescription/<int:appointment_id>", methods=["GET", "POST"])
@login_required
def prescription(appointment_id):
    role = session["role"]

    appt = query_db("""
        SELECT a.*, d.id AS doctor_profile_id
        FROM appointments a
        JOIN doctors d ON d.id=a.doctor_id
        WHERE a.id=%s
    """, (appointment_id,), "one")

    if not appt:
        abort(404)

    if role == "patient" and appt["patient_id"] != session["user_id"]:
        abort(403)

    if role == "doctor":
        doctor = current_doctor()
        if not doctor or doctor["id"] != appt["doctor_id"]:
            abort(403)

    if role not in ("doctor", "patient", "admin"):
        abort(403)

    if request.method == "POST":
        if role != "doctor":
            abort(403)

        diagnosis = request.form.get("diagnosis", "").strip()[:255]
        medicines = request.form.get("medicines", "").strip()[:5000]
        instructions = request.form.get("instructions", "").strip()[:3000]

        if not medicines:
            flash("Enter prescription medicines.", "danger")
        else:
            query_db("""
                INSERT INTO prescriptions
                (appointment_id, doctor_id, patient_id,
                 diagnosis, medicines, instructions)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    diagnosis=VALUES(diagnosis),
                    medicines=VALUES(medicines),
                    instructions=VALUES(instructions),
                    doctor_id=VALUES(doctor_id),
                    patient_id=VALUES(patient_id)
            """, (
                appointment_id, appt["doctor_id"], appt["patient_id"],
                diagnosis, medicines, instructions
            ), "none")

            flash("Prescription saved.", "success")

    record = query_db("""
        SELECT * FROM prescriptions WHERE appointment_id=%s
    """, (appointment_id,), "one")

    return render_template(
        "prescription.html", appointment=appt, prescription=record
    )


# ---------------------------------------------------------
# MEDICAL REPORT UPLOAD AND SECURE DOWNLOAD
# Allowed: PDF, PNG, JPG/JPEG; maximum 5 MB.
# ---------------------------------------------------------
@app.route("/reports", methods=["GET", "POST"])
@login_required
def reports():
    role = session["role"]

    if request.method == "POST":
        if role not in ("patient", "doctor", "admin"):
            abort(403)

        title = request.form.get("title", "").strip()[:150]
        upload = request.files.get("report_file")
        patient_id_raw = request.form.get("patient_id", "").strip()

        if role == "patient":
            patient_id = session["user_id"]
        else:
            try:
                patient_id = int(patient_id_raw)
            except ValueError:
                flash("Enter a valid patient ID.", "danger")
                return redirect(url_for("reports"))

        patient = query_db("""
            SELECT id FROM users WHERE id=%s AND role='patient'
        """, (patient_id,), "one")

        if not title or not upload or not upload.filename or not patient:
            flash("Enter a title, valid patient ID and select a file.", "danger")
            return redirect(url_for("reports"))

        if not allowed_report(upload.filename):
            flash("Only PDF, PNG, JPG and JPEG files are allowed.", "danger")
            return redirect(url_for("reports"))

        original = secure_filename(upload.filename)
        stored_name = f"{uuid.uuid4().hex}_{original}"
        stored_path = os.path.join(UPLOAD_FOLDER, stored_name)

        try:
            upload.save(stored_path)

            query_db("""
                INSERT INTO medical_reports
                (patient_id, uploaded_by, title, file_name, stored_path)
                VALUES (%s, %s, %s, %s, %s)
            """, (
                patient_id, session["user_id"], title,
                original, stored_path
            ), "none")

            flash("Medical report uploaded.", "success")

        except mysql.connector.Error:
            if os.path.exists(stored_path):
                os.remove(stored_path)
            app.logger.exception("Report upload database error")
            flash("Could not save report details.", "danger")

        return redirect(url_for("reports"))

    if role == "patient":
        rows = query_db("""
            SELECT r.*, u.full_name AS patient_name
            FROM medical_reports r
            JOIN users u ON u.id=r.patient_id
            WHERE r.patient_id=%s
            ORDER BY r.created_at DESC
        """, (session["user_id"],))
    elif role == "doctor":
        doctor = current_doctor()
        if not doctor:
            abort(403)

        # Doctors see only reports associated with their appointment patients.
        rows = query_db("""
            SELECT DISTINCT r.*, u.full_name AS patient_name
            FROM medical_reports r
            JOIN users u ON u.id=r.patient_id
            JOIN appointments a ON a.patient_id=r.patient_id
            WHERE a.doctor_id=%s
            ORDER BY r.created_at DESC
        """, (doctor["id"],))
    else:
        rows = query_db("""
            SELECT r.*, u.full_name AS patient_name
            FROM medical_reports r
            JOIN users u ON u.id=r.patient_id
            ORDER BY r.created_at DESC
        """)

    return render_template("reports.html", reports=rows, role=role)


def save_doctor_photo(upload):
    if not upload or not upload.filename:
        return None

    filename = secure_filename(upload.filename)

    if not filename or not allowed_doctor_photo(filename):
        raise ValueError("Only JPG, JPEG, PNG and WEBP images are allowed.")

    upload.stream.seek(0, os.SEEK_END)
    size = upload.stream.tell()
    upload.stream.seek(0)

    if size == 0 or size > MAX_DOCTOR_PHOTO_SIZE:
        raise ValueError("Photo must be smaller than 2 MB.")

    extension = filename.rsplit(".", 1)[1].lower()
    new_filename = f"{uuid.uuid4().hex}.{extension}"

    upload.save(os.path.join(DOCTOR_UPLOAD_FOLDER, new_filename))

    return f"uploads/doctors/{new_filename}"

@app.route("/reports/download/<int:report_id>")
@login_required
def download_report(report_id):
    report = query_db("""
        SELECT * FROM medical_reports WHERE id=%s
    """, (report_id,), "one")

    if not report:
        abort(404)

    role = session["role"]
    permitted = False

    if role == "admin":
        permitted = True
    elif role == "patient":
        permitted = report["patient_id"] == session["user_id"]
    elif role == "doctor":
        doctor = current_doctor()
        if doctor:
            permitted = query_db("""
                SELECT id FROM appointments
                WHERE doctor_id=%s AND patient_id=%s
                LIMIT 1
            """, (doctor["id"], report["patient_id"]), "one") is not None

    if not permitted:
        abort(403)

    path = report["stored_path"]
    if not os.path.isfile(path):
        abort(404)

    return send_file(
        path,
        as_attachment=True,
        download_name=report["file_name"]
    )


# ---------------------------------------------------------
# AI MEDICAL REPORT + SCAN ANALYSIS
# Patient-only upload; patient photo is stored privately but is NOT
# used to infer disease or internal medical conditions.
# ---------------------------------------------------------
@app.route("/health-timeline/analyze", methods=["POST"])
@login_required
@role_required("patient")
def analyze_medical_records():
    consent = request.form.get("consent")
    if consent != "yes":
        flash("Please confirm consent before uploading medical files.", "warning")
        return redirect(url_for("health_timeline"))

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_VISION_MODEL", "gemini-3.5-flash-lite").strip()
    if not api_key:
        flash("Gemini API key is missing. Check your .env file.", "danger")
        return redirect(url_for("health_timeline"))

    saved_paths = []
    client = None

    try:
        patient_photo = save_ai_analysis_upload(
            request.files.get("patient_photo"),
            AI_ANALYSIS_ALLOWED_IMAGE_EXTENSIONS,
            "patient_photo"
        )
        saved_paths.append(patient_photo["path"])

        medical_report = save_ai_analysis_upload(
            request.files.get("medical_report"),
            AI_ANALYSIS_ALLOWED_REPORT_EXTENSIONS,
            "medical_report"
        )
        saved_paths.append(medical_report["path"])

        scan_file = save_ai_analysis_upload(
            request.files.get("scan_file"),
            AI_ANALYSIS_ALLOWED_SCAN_EXTENSIONS,
            "scan"
        )
        saved_paths.append(scan_file["path"])

        total_size = (
            len(patient_photo["data"]) +
            len(medical_report["data"]) +
            len(scan_file["data"])
        )
        if total_size > AI_ANALYSIS_MAX_FILE_SIZE:
            raise ValueError("All three files together must be 5 MB or smaller.")

        # The patient's ordinary photo is intentionally not sent to Gemini.
        # It must never be used to infer internal disease or scan findings.
        prompt = """
You are assisting with a cautious, non-diagnostic medical-record summary.
Review the attached medical report and medical scan only.

IMPORTANT SAFETY RULES:
- Do not diagnose, predict disease, or prescribe treatment.
- Do not infer internal conditions from the patient's ordinary portrait.
- The patient portrait is not included in this AI request and must not be used.
- Prefer findings explicitly written in the medical report.
- If a scan has no radiologist report or is not interpretable, say so clearly.
- Do not claim certainty. Distinguish documented report findings from uncertain observations.
- Do not invent body regions, abnormalities, measurements, or clinical conclusions.
- The body_regions list must include only regions explicitly supported by the written report.
- The organs list must include only organs or structures explicitly named in the written report.
- Never infer an affected organ from a broad region (for example, chest does not automatically mean heart or lungs).
- Use only these organ labels: brain, lungs, heart, liver, stomach, kidneys, intestines, pancreas, spleen, bladder, spine, bones, muscles.
- If no organ is explicitly named, return an empty organs list.
- Explain that a qualified doctor/radiologist must review the original report and scan.

Return ONLY valid JSON in this exact structure:
{
  "summary": "short plain-language summary",
  "findings": [
    {
      "finding": "finding as stated in the report",
      "source": "medical report or scan",
      "body_region": "one region or unknown",
      "certainty": "documented / uncertain"
    }
  ],
  "body_regions": [
    "chest",
    "abdomen"
  ],
  "organs": [
    "lungs",
    "heart"
  ],
  "limitations": "what cannot be concluded and why doctor review is needed"
}
"""
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version="v1",
                timeout=60000
            )
        )

        contents = [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    types.Part.from_bytes(
                        data=medical_report["data"],
                        mime_type=medical_report["mime_type"]
                    ),
                    types.Part.from_bytes(
                        data=scan_file["data"],
                        mime_type=scan_file["mime_type"]
                    )
                ]
            }
        ]

        response = client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=1400
            )
        )

        analysis = parse_ai_analysis_json(
            getattr(response, "text", "") or ""
        )

        ensure_ai_analysis_table()
        query_db("""
            INSERT INTO ai_medical_analyses
            (patient_id, patient_photo_path, report_path, scan_path,
             summary, findings_json, model_name, doctor_review_status,
             consent_given)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'Pending', 1)
        """, (
            session["user_id"],
            patient_photo["path"],
            medical_report["path"],
            scan_file["path"],
            analysis["summary"],
            json.dumps(analysis, ensure_ascii=False),
            model_name
        ), "none")

        flash(
            "AI summary created. Please ask your doctor to review the original files.",
            "success"
        )

    except ValueError as exc:
        for saved_path in saved_paths:
            if os.path.isfile(saved_path):
                os.remove(saved_path)
        flash(str(exc), "danger")

    except Exception:
        for saved_path in saved_paths:
            if os.path.isfile(saved_path):
                os.remove(saved_path)
        app.logger.exception("AI medical analysis failed")
        flash(
            "AI analysis could not be completed. Check the Flask terminal, "
            "Gemini model access and uploaded file formats.",
            "danger"
        )

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                app.logger.debug("Gemini client cleanup failed.")

    return redirect(url_for("health_timeline"))


# ---------------------------------------------------------
# ANALYTICS DASHBOARD (ADMIN ONLY)
# ---------------------------------------------------------
@app.route("/admin/analytics")
@login_required
@role_required("admin")
def analytics():
    totals = query_db("""
        SELECT
            COUNT(*) AS total,
            SUM(status='Pending') AS pending,
            SUM(status='Approved') AS approved,
            SUM(status='Completed') AS completed,
            SUM(status='Cancelled') AS cancelled
        FROM appointments
    """, fetch="one")

    daily = query_db("""
        SELECT appointment_date AS day, COUNT(*) AS total
        FROM appointments
        GROUP BY appointment_date
        ORDER BY appointment_date DESC
        LIMIT 14
    """)

    specializations = query_db("""
        SELECT d.specialization, COUNT(a.id) AS total
        FROM doctors d
        LEFT JOIN appointments a ON a.doctor_id=d.id
        GROUP BY d.id, d.specialization
        ORDER BY total DESC
    """)

    return render_template(
        "analytics.html",
        totals=totals,
        daily=list(reversed(daily)),
        specializations=specializations
    )



# ---------------------------------------------------------
# CAREPOINT ADVANCED GEMINI AI HEALTH ASSISTANT
# ---------------------------------------------------------

@app.route("/health-assistant", methods=["GET", "POST"])
@login_required
def health_assistant():
    """
    GET: render the chatbot page.
    POST: accept JSON {message, history} and return a Gemini answer.
    """
    if request.method == "GET":
        return render_template("health_assistant.html")

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "answer": "Invalid request. Please refresh the page and try again."
        }), 400

    question = str(data.get("message", "")).strip()[:1000]
    if not question:
        return jsonify({
            "success": False,
            "answer": "Please enter your question."
        }), 400

    # Detect the writing script so the assistant can follow the latest question.
    has_odia = any("\\u0B00" <= ch <= "\\u0B7F" for ch in question)
    has_hindi = any("\\u0900" <= ch <= "\\u097F" for ch in question)

    if has_odia:
        reply_language = (
            "ODIA. Write the complete answer in natural, correct Odia script "
            "(ଓଡ଼ିଆ). Do not answer in English or Hindi."
        )
    elif has_hindi:
        reply_language = (
            "HINDI. Write the complete answer in natural Hindi using Devanagari. "
            "Do not answer in English or Odia."
        )
    else:
        # For Latin-script questions, ask the model to distinguish English,
        # Romanized Hindi and Romanized Odia from the wording.
        reply_language = (
            "Match the language of the latest user message exactly. If it is "
            "English, answer in English. If it is Romanized Hindi, answer in "
            "Romanized Hindi. If it is Romanized Odia, answer in Romanized Odia. "
            "Do not switch to another language."
        )

    question_lower = question.lower()

    # Emergency safeguard only; this is not a medical triage system.
    emergency_words = [
        "chest pain", "can't breathe", "cannot breathe",
        "difficulty breathing", "severe bleeding", "unconscious",
        "heart attack", "stroke", "छाती में दर्द", "सांस नहीं",
        "सांस लेने में दिक्कत", "बेहोश", "ହୃଦୟ ଯନ୍ତ୍ରଣା",
        "ଛାତି ଯନ୍ତ୍ରଣା", "ନିଶ୍ୱାସ ନେବାରେ କଷ୍ଟ", "ଅଚେତ"
    ]

    if any(term in question_lower for term in emergency_words):
        if has_odia:
            emergency_answer = (
                "ଏହା ଏକ ଜରୁରୀ ଚିକିତ୍ସା ପରିସ୍ଥିତି ହୋଇପାରେ। "
                "ତୁରନ୍ତ ସ୍ଥାନୀୟ ଜରୁରୀକାଳୀନ ସେବା ସହିତ ଯୋଗାଯୋଗ "
                "କରନ୍ତୁ କିମ୍ବା ନିକଟସ୍ଥ ହସ୍ପିଟାଲର ଜରୁରୀ ବିଭାଗକୁ ଯାଆନ୍ତୁ।"
            )
        elif has_hindi:
            emergency_answer = (
                "यह मेडिकल इमरजेंसी हो सकती है। तुरंत स्थानीय आपातकालीन "
                "सेवाओं से संपर्क करें या नजदीकी अस्पताल के इमरजेंसी विभाग "
                "में जाएँ। AI के जवाब का इंतज़ार न करें।"
            )
        else:
            emergency_answer = (
                "This may be a medical emergency. Contact local emergency "
                "services or go to the nearest emergency department now. "
                "Do not wait for an AI response."
            )

        return jsonify({
            "success": True,
            "emergency": True,
            "specialty": None,
            "answer": emergency_answer
        })

    # General specialty hint only; it is not a diagnosis or triage.
    specialty = None
    specialty_keywords = {
        "Cardiologist": [
            "heart", "heartbeat", "palpitation", "cardiac",
            "दिल", "हृदय", "ହୃଦୟ"
        ],
        "Dermatologist": [
            "skin", "rash", "acne", "itching",
            "त्वचा", "खुजली", "ଚର୍ମ", "କୁଣ୍ଡେଇ"
        ],
        "General Physician": [
            "fever", "cold", "cough", "headache",
            "बुखार", "खांसी", "सिर दर्द",
            "ଜ୍ୱର", "କାଶ", "ମୁଣ୍ଡ ବିନ୍ଧା"
        ],
        "Gynaecologist": [
            "period", "menstrual", "pregnancy",
            "मासिक धर्म", "गर्भावस्था",
            "ମାସିକ", "ଗର୍ଭାବସ୍ଥା"
        ],
        "Orthopaedist": [
            "bone", "joint pain", "back pain",
            "घुटने", "जोड़ों का दर्द", "हड्डी",
            "ହାଡ଼", "ଗଣ୍ଠି ଯନ୍ତ୍ରଣା"
        ]
    }

    for doctor_type, keywords in specialty_keywords.items():
        if any(term in question_lower for term in keywords):
            specialty = doctor_type
            break

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    if not api_key:
        app.logger.error("GEMINI_API_KEY is missing from the environment.")
        return jsonify({
            "success": False,
            "answer": (
                "Gemini API key is not configured. Add GEMINI_API_KEY "
                "to the .env file beside app.py, then restart Flask."
            )
        }), 500

    # Keep only a small amount of valid recent history.
    history = data.get("history", [])
    if not isinstance(history, list):
        history = []

    contents = []
    for item in history[-4:]:
        if not isinstance(item, dict):
            continue

        role = item.get("role")
        message_text = item.get("text")

        if role not in ("user", "model"):
            continue
        if not isinstance(message_text, str) or not message_text.strip():
            continue

        contents.append({
            "role": role,
            "parts": [{"text": message_text.strip()[:800]}]
        })

    # The current question must always be the final user message.
    contents.append({
        "role": "user",
        "parts": [{"text": question}]
    })

    system_instruction = f"""
You are CarePoint AI, a multilingual general health information assistant.

STRICT LANGUAGE RULE:
{reply_language}
The latest user question determines the answer language, not the previous
conversation. Keep the entire answer in that language, including headings,
bullets, examples and warnings. Never start in one language and finish in
another. For Odia questions, use fluent, complete Odia script throughout.

ANSWER QUALITY:
- Give a complete and useful answer in simple language.
- Use 4 to 6 concise sentences or short bullet points when appropriate.
- Do not leave sentences unfinished.
- Answer follow-up questions using the supplied conversation history.
- If a question is unclear, ask one short clarification in the same language.

MEDICAL SAFETY:
- Provide general health information only.
- Do not diagnose diseases or prescribe medicines or dosages.
- Do not advise users to stop prescribed medicines.
- For severe or potentially life-threatening symptoms, advise urgent medical care.
- Encourage consultation with a qualified healthcare professional.
- You are not a doctor and do not replace professional care.
"""

    client = None
    try:
        app.logger.info(
            "CarePoint Gemini request started; model=%s; user_id=%s",
            model_name,
            session.get("user_id")
        )

        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version="v1",
                timeout=45000
            )
        )

        response = None
        # Retry only temporary server-capacity/deadline errors once.
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.2,
                        max_output_tokens=500
                    )
                )
                break
            except Exception as api_exc:
                status_code = (
                    getattr(api_exc, "code", None)
                    or getattr(api_exc, "status_code", None)
                )
                error_text = str(api_exc).lower()
                is_temporary = (
                    status_code in (503, 504)
                    or "503" in error_text
                    or "504" in error_text
                    or "unavailable" in error_text
                    or "deadline_exceeded" in error_text
                )

                if attempt == 0 and is_temporary:
                    app.logger.warning(
                        "Gemini temporary error; retrying once. Error: %s",
                        api_exc
                    )
                    sleep(2)
                    continue
                raise

        answer = (getattr(response, "text", None) or "").strip()
        if not answer:
            app.logger.error(
                "Gemini returned an empty response. model=%s",
                model_name
            )
            return jsonify({
                "success": False,
                "answer": (
                    "Gemini returned an empty answer. Please try again with "
                    "a shorter question."
                )
            }), 502

        app.logger.info("CarePoint Gemini response received successfully.")

        return jsonify({
            "success": True,
            "answer": answer,
            "emergency": False,
            "specialty": specialty
        })

    except Exception as exc:
        app.logger.exception("CarePoint Gemini API request failed")

        error_text = str(exc).lower()
        status_code = (
            getattr(exc, "code", None)
            or getattr(exc, "status_code", None)
        )

        if status_code == 503 or "503" in error_text or "unavailable" in error_text:
            user_message = (
                "Gemini is temporarily busy. Please wait a few seconds and try again."
            )
        elif status_code == 504 or "504" in error_text or "deadline_exceeded" in error_text:
            user_message = (
                "Gemini took too long to respond. Please try a shorter question."
            )
        elif "api key" in error_text or "permission" in error_text or "401" in error_text or "403" in error_text:
            user_message = (
                "Gemini API access failed. Check your API key, model access and quota."
            )
        else:
            user_message = (
                "The AI assistant could not complete the request. "
                "Check the Flask terminal for the detailed error."
            )

        return jsonify({
            "success": False,
            "answer": user_message
        }), 503

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                app.logger.debug("Gemini client cleanup was unsuccessful.")


# ---------------------------------------------------------
# ADMIN: ADD DOCTORS (EXISTING FUNCTIONALITY)
# ---------------------------------------------------------
@app.route("/admin/doctors", methods=["GET", "POST"])
@login_required
@role_required("admin")
def manage_doctors():

    if request.method == "POST":

        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        specialization = request.form.get("specialization", "").strip()
        phone = request.form.get("phone", "").strip()
        photo = request.files.get("profile_photo")

        if not all([name, email, specialization]) or len(password) < 8:
            flash("Complete all fields. Password needs 8 characters.", "danger")

        else:
            try:
                photo_path = save_doctor_photo(photo) if photo and photo.filename else None

                conn = get_db()
                cur = conn.cursor()

                try:
                    conn.start_transaction()

                    cur.execute("""
                        INSERT INTO users
                        (full_name, email, password_hash, role)
                        VALUES (%s, %s, %s, 'doctor')
                    """, (
                        name,
                        email,
                        generate_password_hash(password)
                    ))

                    user_id = cur.lastrowid

                    cur.execute("""
                        INSERT INTO doctors
                        (user_id, specialization, phone, profile_photo)
                        VALUES (%s, %s, %s, %s)
                    """, (
                        user_id,
                        specialization,
                        phone,
                        photo_path
                    ))

                    conn.commit()
                    flash("Doctor account created successfully.", "success")

                except Exception:
                    conn.rollback()
                    raise

                finally:
                    cur.close()
                    conn.close()

            except ValueError as e:
                flash(str(e), "danger")

            except IntegrityError:
                flash("This email is already registered.", "danger")

            except mysql.connector.Error:
                app.logger.exception("Doctor creation error")
                flash("Could not create doctor. Check database.", "danger")

    doctors = query_db("""
        SELECT
            d.id,
            d.profile_photo,
            d.specialization,
            d.phone,
            u.full_name,
            u.email
        FROM doctors d
        JOIN users u ON u.id = d.user_id
        ORDER BY u.full_name
    """)

    return render_template("manage_doctors.html", doctors=doctors)


@app.route("/doctor/profile", methods=["GET", "POST"])
@login_required
@role_required("doctor")
def doctor_profile():

    doctor = query_db("""
        SELECT
            d.*,
            u.full_name,
            u.email
        FROM doctors d
        JOIN users u ON u.id = d.user_id
        WHERE d.user_id = %s
    """, (session["user_id"],), "one")

    if not doctor:
        abort(404)

    if request.method == "POST":

        photo = request.files.get("profile_photo")

        if not photo or not photo.filename:
            flash("Please select a photo.", "warning")
            return redirect(url_for("doctor_profile"))

        try:
            photo_path = save_doctor_photo(photo)

            query_db("""
                UPDATE doctors
                SET profile_photo = %s
                WHERE user_id = %s
            """, (photo_path, session["user_id"]), "none")

            flash("Profile photo updated successfully.", "success")

        except ValueError as e:
            flash(str(e), "danger")

        except mysql.connector.Error:
            app.logger.exception("Doctor profile update error")
            flash("Could not update profile photo.", "danger")

        return redirect(url_for("doctor_profile"))

    return render_template("doctor_profile.html", doctor=doctor)

# ---------------------------------------------------------
# ADMIN: APPOINTMENT LIST
# ---------------------------------------------------------
@app.route("/admin/appointments")
@login_required
@role_required("admin")
def manage_appointments():
    appointments = query_db("""
        SELECT a.*, p.full_name AS patient_name,
               du.full_name AS doctor_name
        FROM appointments a
        JOIN users p ON p.id=a.patient_id
        JOIN doctors d ON d.id=a.doctor_id
        JOIN users du ON du.id=d.user_id
        ORDER BY a.appointment_date DESC, a.appointment_time DESC
    """)
    return render_template(
        "manage_appointments.html", appointments=appointments
    )


# ---------------------------------------------------------
# UPDATE APPOINTMENT STATUS
# ---------------------------------------------------------
@app.route("/status/<int:appointment_id>", methods=["POST"])
@login_required
@role_required("admin", "doctor")
def update_status(appointment_id):
    status = request.form.get("status")
    allowed = ("Pending", "Approved", "Completed", "Cancelled")

    if status not in allowed:
        flash("Invalid status.", "danger")
        return redirect(url_for("dashboard"))

    if session["role"] == "admin":
        query_db("""
            UPDATE appointments SET status=%s WHERE id=%s
        """, (status, appointment_id), "none")
    else:
        doctor = current_doctor()
        if not doctor:
            abort(403)
        query_db("""
            UPDATE appointments SET status=%s
            WHERE id=%s AND doctor_id=%s
        """, (status, appointment_id, doctor["id"]), "none")

    flash("Appointment status updated where permitted.", "success")
    return redirect(url_for("dashboard"))


@app.errorhandler(413)
def file_too_large(error):
    return "File is too large. Maximum size is 5 MB.", 413


# ---------------------------------------------------------
# MYSQL AI CHAT HISTORY (USER-SPECIFIC)
# ---------------------------------------------------------
@app.route("/health-assistant/history", methods=["GET", "POST", "DELETE"])
@login_required
def health_assistant_history():
    user_id = str(session["user_id"])

    if request.method == "GET":
        rows = query_db("""
            SELECT role, message_text, created_at
            FROM ai_chat_history
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 30
        """, (user_id,))

        rows.reverse()

        return jsonify({
            "success": True,
            "history": [
                {
                    "role": row["role"],
                    "text": row["message_text"]
                }
                for row in rows
            ]
        })

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        messages = data.get("messages", [])

        if not isinstance(messages, list) or not messages:
            return jsonify({
                "success": False,
                "message": "No messages received."
            }), 400

        if len(messages) > 2:
            return jsonify({
                "success": False,
                "message": "Maximum two messages allowed."
            }), 400

        conn = None
        cur = None

        try:
            conn = get_db()
            cur = conn.cursor()

            for item in messages:
                if not isinstance(item, dict):
                    continue

                role = item.get("role")
                message = str(item.get("text", "")).strip()

                if role not in ("user", "model") or not message:
                    continue

                cur.execute("""
                    INSERT INTO ai_chat_history
                    (user_id, role, message_text)
                    VALUES (%s, %s, %s)
                """, (user_id, role, message[:5000]))

            conn.commit()

            return jsonify({
                "success": True,
                "message": "Chat saved successfully."
            })

        except Exception:
            if conn is not None:
                conn.rollback()

            app.logger.exception("AI chat history save error")

            return jsonify({
                "success": False,
                "message": "Unable to save chat history."
            }), 500

        finally:
            if cur is not None:
                cur.close()

            if conn is not None:
                conn.close()

    if request.method == "DELETE":
        query_db("""
            DELETE FROM ai_chat_history
            WHERE user_id = %s
        """, (user_id,), "none")

        return jsonify({
            "success": True,
            "message": "Chat history cleared."
        })



# ---------------------------------------------------------
# SMART PATIENT HEALTH TIMELINE
# Patient-only view built from existing CarePoint records.
# ---------------------------------------------------------
@app.route("/health-timeline")
@login_required
def health_timeline():
    if session.get("role") != "patient":
        flash("The Health Timeline is available only to patients.", "warning")
        return redirect(url_for("dashboard"))

    patient_id = session["user_id"]
    events = []
    ensure_ai_analysis_table()

    def to_datetime(day_value, time_value=None):
        """Convert MySQL date/time values into a sortable datetime."""
        if isinstance(day_value, datetime):
            base = day_value
        elif isinstance(day_value, date):
            base = datetime.combine(day_value, time.min)
        elif isinstance(day_value, str) and day_value.strip():
            raw = day_value.strip()
            try:
                base = datetime.fromisoformat(raw)
            except ValueError:
                try:
                    base = datetime.combine(date.fromisoformat(raw), time.min)
                except ValueError:
                    base = datetime.min
        else:
            base = datetime.min

        if time_value is not None and not isinstance(day_value, datetime):
            if isinstance(time_value, time):
                base = datetime.combine(base.date(), time_value)
            elif isinstance(time_value, str) and time_value.strip():
                try:
                    parsed_time = time.fromisoformat(time_value.strip())
                    base = datetime.combine(base.date(), parsed_time)
                except ValueError:
                    pass
        return base

    def add_event(category, title, detail, day_value, time_value=None,
                  status=None, icon="•", report_id=None, extra=None,
                  body_regions=None, organ_labels=None, analysis_id=None):
        stamp = to_datetime(day_value, time_value)
        events.append({
            "category": category,
            "title": title,
            "detail": detail or "",
            "sort_at": stamp,
            "date_label": stamp.strftime("%d %b %Y") if stamp != datetime.min else "Date unavailable",
            "time_label": stamp.strftime("%I:%M %p") if time_value and stamp != datetime.min else "",
            "status": status,
            "icon": icon,
            "report_id": report_id,
            "extra": extra or "",
            "body_regions": body_regions or [],
            "organ_labels": organ_labels or [],
            "analysis_id": analysis_id
        })

    # Appointment records (including completed and cancelled appointments).
    appointment_rows = query_db("""
        SELECT a.id, a.appointment_date, a.appointment_time, a.status,
               a.reason, u.full_name AS doctor_name, d.specialization
        FROM appointments a
        JOIN doctors d ON d.id = a.doctor_id
        JOIN users u ON u.id = d.user_id
        WHERE a.patient_id = %s
        ORDER BY a.appointment_date DESC, a.appointment_time DESC
    """, (patient_id,))

    for row in appointment_rows:
        reason = row.get("reason")
        add_event(
            "appointment",
            "Doctor Appointment",
            f"Dr. {row.get('doctor_name') or 'Doctor'} · {row.get('specialization') or 'Specialist'}" +
            (f" · Reason: {reason}" if reason else ""),
            row.get("appointment_date"),
            row.get("appointment_time"),
            row.get("status"),
            "calendar"
        )

    # Prescription records are dated using their linked consultation's date/time.
    prescription_rows = query_db("""
        SELECT p.id, p.diagnosis, p.medicines, p.instructions,
               a.appointment_date, a.appointment_time,
               u.full_name AS doctor_name
        FROM prescriptions p
        JOIN appointments a ON a.id = p.appointment_id
        JOIN doctors d ON d.id = a.doctor_id
        JOIN users u ON u.id = d.user_id
        WHERE p.patient_id = %s
        ORDER BY a.appointment_date DESC, a.appointment_time DESC
    """, (patient_id,))

    for row in prescription_rows:
        parts = []
        if row.get("diagnosis"):
            parts.append(f"Diagnosis: {row['diagnosis']}")
        if row.get("medicines"):
            parts.append(f"Medicines: {row['medicines']}")
        if row.get("instructions"):
            parts.append(f"Instructions: {row['instructions']}")
        add_event(
            "prescription",
            "Prescription Added",
            f"Issued by Dr. {row.get('doctor_name') or 'Doctor'}",
            row.get("appointment_date"),
            row.get("appointment_time"),
            "Available",
            "prescription",
            extra="\n".join(parts)
        )

    # Uploaded medical reports. Download uses the existing permission-checked route.
    report_rows = query_db("""
        SELECT id, title, file_name, created_at
        FROM medical_reports
        WHERE patient_id = %s
        ORDER BY created_at DESC
    """, (patient_id,))

    for row in report_rows:
        add_event(
            "report",
            "Medical Report Uploaded",
            f"{row.get('title') or 'Medical report'} · {row.get('file_name') or 'File'}",
            row.get("created_at"),
            status="Uploaded",
            icon="file",
            report_id=row.get("id")
        )

    # Existing reschedule history table is already written by the reschedule route.
    reschedule_rows = query_db("""
        SELECT h.appointment_id, h.old_date, h.old_time,
               h.new_date, h.new_time,
               u.full_name AS doctor_name, d.specialization
        FROM appointment_reschedule_history h
        JOIN appointments a ON a.id = h.appointment_id
        JOIN doctors d ON d.id = a.doctor_id
        JOIN users u ON u.id = d.user_id
        WHERE a.patient_id = %s
        ORDER BY h.new_date DESC, h.new_time DESC
    """, (patient_id,))

    for row in reschedule_rows:
        old_stamp = to_datetime(row.get("old_date"), row.get("old_time"))
        old_label = old_stamp.strftime("%d %b %Y, %I:%M %p") if old_stamp != datetime.min else "previous slot"
        add_event(
            "reschedule",
            "Appointment Rescheduled",
            f"Dr. {row.get('doctor_name') or 'Doctor'} · {row.get('specialization') or 'Specialist'}",
            row.get("new_date"),
            row.get("new_time"),
            "Updated",
            "reschedule",
            extra=f"Previous appointment: {old_label}"
        )

    # AI medical summaries created by this patient.
    ai_rows = query_db("""
        SELECT id, summary, findings_json, doctor_review_status, created_at
        FROM ai_medical_analyses
        WHERE patient_id = %s
        ORDER BY created_at DESC
    """, (patient_id,))

    for row in ai_rows:
        try:
            analysis_data = json.loads(row.get("findings_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            analysis_data = {}

        region_labels = analysis_data.get("body_regions", [])
        if not isinstance(region_labels, list):
            region_labels = []

        organ_labels = analysis_data.get("organs", [])
        if not isinstance(organ_labels, list):
            organ_labels = []

        findings = analysis_data.get("findings", [])
        finding_lines = []
        if isinstance(findings, list):
            for finding in findings[:8]:
                if isinstance(finding, dict):
                    finding_lines.append(
                        str(finding.get("finding") or "Finding not specified")
                    )

        extra_text = str(row.get("summary") or "No summary available.")
        if finding_lines:
            extra_text += "\\n\\nDocumented findings:\\n- " + "\\n- ".join(finding_lines)
        extra_text += (
            "\\n\\nAI-assisted summary only. Doctor review is required."
        )

        add_event(
            "ai_analysis",
            "AI Medical Record Analysis",
            "Report and scan summary · Body map based on documented report regions",
            row.get("created_at"),
            status=row.get("doctor_review_status") or "Pending Doctor Review",
            icon="activity",
            extra=extra_text,
            body_regions=region_labels,
            organ_labels=organ_labels,
            analysis_id=row.get("id")
        )

    events.sort(key=lambda item: item["sort_at"], reverse=True)

    allowed_categories = {
        "all", "appointment", "prescription", "report",
        "reschedule", "ai_analysis"
    }
    selected_category = request.args.get("type", "all").lower()
    if selected_category not in allowed_categories:
        selected_category = "all"

    start_date = request.args.get("from", "").strip()
    end_date = request.args.get("to", "").strip()
    try:
        start_filter = date.fromisoformat(start_date) if start_date else None
    except ValueError:
        start_filter = None
        start_date = ""
    try:
        end_filter = date.fromisoformat(end_date) if end_date else None
    except ValueError:
        end_filter = None
        end_date = ""

    filtered_events = []
    for event in events:
        event_day = event["sort_at"].date() if event["sort_at"] != datetime.min else None
        if selected_category != "all" and event["category"] != selected_category:
            continue
        if start_filter and (event_day is None or event_day < start_filter):
            continue
        if end_filter and (event_day is None or event_day > end_filter):
            continue
        filtered_events.append(event)

    counts = {
        "all": len(events),
        "appointment": sum(e["category"] == "appointment" for e in events),
        "prescription": sum(e["category"] == "prescription" for e in events),
        "report": sum(e["category"] == "report" for e in events),
        "reschedule": sum(e["category"] == "reschedule" for e in events),
        "ai_analysis": sum(e["category"] == "ai_analysis" for e in events)
    }

    return render_template(
        "health_timeline.html",
        events=filtered_events,
        counts=counts,
        selected_category=selected_category,
        start_date=start_date,
        end_date=end_date
    )


# ---------------------------------------------------------
# INTERACTIVE 3D HUMAN ANATOMY EXPLORER
# Educational schematic only; not a diagnostic visualization.
# ---------------------------------------------------------
@app.route("/anatomy-explorer")
@login_required
def anatomy_explorer():
    return render_template("anatomy_explorer.html")



if __name__ == "__main__":
    app.run(debug=True)
