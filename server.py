import base64
import getpass
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import date, datetime, timezone
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pymysql
from pymysql.err import IntegrityError, MySQLError
from functools import partial

ROOT = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT
PUBLIC_DIR = ROOT
ASSETS_DIR = (ROOT / "assets").resolve()
SCHEMA_PATH = ROOT / "web-rsi.sql"


def load_env_file(path):
    """Membaca file .env sederhana (KEY=VALUE). Variabel yang sudah ada di terminal tidak ditimpa."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def env_setting(name, legacy_name, default):
    """Utamakan RSI_DB_*; bila tidak ada pakai DB_* dari .env."""
    return os.environ.get(name, os.environ.get(legacy_name, default))


load_env_file(ROOT / ".env")
DB_HOST = env_setting("RSI_DB_HOST", "DB_HOST", "localhost")
DB_PORT = int(env_setting("RSI_DB_PORT", "DB_PORT", "3306"))
DB_USER = env_setting("RSI_DB_USER", "DB_USER", "root")
DB_PASSWORD = env_setting("RSI_DB_PASSWORD", "DB_PASSWORD", "")
DB_NAME = env_setting("RSI_DB_NAME", "DB_NAME", "web-rsi")
PORT = int(os.environ.get("RSI_PORT", "8000"))
MAX_REQUEST_BYTES = 24 * 1024 * 1024
MAX_VIDEO_BYTES = 16 * 1024 * 1024
MAX_PROMO_IMAGE_BYTES = 8 * 1024 * 1024
DAY_NAMES = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
TIME_PATTERN = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d\Z")
IMAGE_PATTERN = re.compile(r"data:image/(?:jpeg|png|webp);base64,([A-Za-z0-9+/]*={0,2})\Z")
VIDEO_PATTERN = re.compile(r"data:video/(mp4|webm);base64,([A-Za-z0-9+/]*={0,2})\Z")
PUBLIC_FILES = {"index.html", "style.css", "script.js"}
STATIC_FILES = {
    "index.html",
    "login.html",
    "dashboard.html",
    "dokter.html",
    "jadwalDokter.html",
    "artikel.html",
    "promo.html",
    "reels.html",
    "index.css",
    "api.js",
    "logo-rsi.jpeg",
    "logoRSI.png",
}
ALLOWED_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
ALLOWED_ORIGINS.update(
    origin.strip() for origin in os.environ.get("RSI_ALLOWED_ORIGINS", "").split(",") if origin.strip()
)
ADMIN_PAGES = {
    "artikel.html",
    "dashboard.html",
    "dokter.html",
    "jadwalDokter.html",
    "promo.html",
    "reels.html",
}
DELETABLE_TABLES = {
    "articles": "articles",
    "doctors": "doctors",
    "reels": "reels",
    "promos": "promos",
}
SESSION_COOKIE = "rsi_session"
SESSION_TTL_SECONDS = int(os.environ.get("RSI_SESSION_HOURS", "8")) * 3600
COOKIE_SECURE = os.environ.get("RSI_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
ADMIN_USERNAME = os.environ.get("RSI_ADMIN_USERNAME", "aisya")
ADMIN_PASSWORD = os.environ.get("RSI_ADMIN_PASSWORD", "")
MAX_LOGIN_FAILURES = 5
LOGIN_LOCK_SECONDS = 300
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
login_failures = {}
login_failures_lock = threading.Lock()
DEFAULT_DOCTORS = [
    ("zulbahri", "dr. Zulbahri, Sp.B", "Bedah", "Dokter spesialis bedah dengan pengalaman......"),
    ("rina", "dr. Rina Sari, Sp.A", "Anak", "Dokter spesialis anak."),
    ("siti", "dr. Siti Aminah, Sp.PD", "Penyakit Dalam", "Dokter spesialis penyakit dalam."),
    ("budi", "dr. Budi Santoso, Sp.OG", "Kandungan", "Dokter spesialis kandungan."),
    ("maya", "dr. Maya Lestari, Sp.M", "Mata", "Dokter spesialis mata."),
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
        dklen=32, maxmem=64 * 1024 * 1024,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p),
            dklen=len(digest_hex) // 2, maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(digest, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False


DUMMY_PASSWORD_HASH = hash_password("dummy-password-for-timing")


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_login_locked(client):
    now = time.time()
    with login_failures_lock:
        attempts = [stamp for stamp in login_failures.get(client, []) if now - stamp < LOGIN_LOCK_SECONDS]
        login_failures[client] = attempts
        return len(attempts) >= MAX_LOGIN_FAILURES


def record_login_failure(client):
    with login_failures_lock:
        login_failures.setdefault(client, []).append(time.time())


def clear_login_failures(client):
    with login_failures_lock:
        login_failures.pop(client, None)


def session_cookie(token, max_age):
    parts = [f"{SESSION_COOKIE}={token}", "Path=/", f"Max-Age={max_age}", "HttpOnly", "SameSite=Strict"]
    if COOKIE_SECURE:
        parts.append("Secure")
    return "; ".join(parts)


def upsert_user(connection, username, password, role="admin"):
    password_hash = hash_password(password)
    existing = connection.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if existing:
        connection.execute("UPDATE users SET password_hash = ?, role = ? WHERE id = ?",
                           (password_hash, role, existing["id"]))
        connection.execute("DELETE FROM sessions WHERE user_id = ?", (existing["id"],))
        return "diperbarui"
    connection.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
        (f"user-{uuid.uuid4().hex}", username, password_hash, role, utc_now()),
    )
    return "dibuat"


def empty_schedule():
    return [{"day": day, "sessions": []} for day in DAY_NAMES]


def default_schedule():
    return [
        {
            "day": day,
            "sessions": [{"start": "08:00", "end": "14:00"}] if index in (0, 2, 4) else [],
        }
        for index, day in enumerate(DAY_NAMES)
    ]


@contextmanager
def database():
    raw_connection = pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=5,
        autocommit=False,
    )
    try:
        yield DatabaseConnection(raw_connection)
    except Exception:
        raw_connection.rollback()
        raise
    else:
        raw_connection.commit()
    finally:
        raw_connection.close()


class DatabaseResult:
    def __init__(self, rows, rowcount):
        self.rows = rows
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows = self.rows
        self.rows = []
        return rows


class DatabaseConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, parameters=()):
        cursor = self.connection.cursor()
        try:
            cursor.execute(query.replace("?", "%s"), parameters)
            rows = cursor.fetchall() if cursor.description else []
            return DatabaseResult(rows, cursor.rowcount)
        finally:
            cursor.close()


def initialize_database():
    """Memastikan database yang sudah ada dapat digunakan."""
    with database() as connection:
        required_tables = [
            "app_meta",
            "sessions",
            "users",
            "doctors",
            "doctor_schedules",
        ]

        for table in required_tables:
            result = connection.execute(
                "SHOW TABLES LIKE %s", (table,)
            ).fetchone()

            if not result:
                raise RuntimeError(
                    f"Tabel '{table}' tidak ditemukan di database '{DB_NAME}'."
                )

        connection.execute(
            "DELETE FROM sessions WHERE expires_at < ?",
            (int(time.time()),)
        )


def validate_image_data(value, max_bytes=None):
    if not isinstance(value, str):
        raise ValueError("Format gambar tidak valid.")
    if value == "":
        return value
    match = IMAGE_PATTERN.fullmatch(value)
    if not match:
        raise ValueError("Gambar harus berupa data URL JPEG, PNG, atau WebP.")
    try:
        image_data = base64.b64decode(match.group(1), validate=True)
    except ValueError as error:
        raise ValueError("Data gambar tidak valid.") from error
    if max_bytes is not None and len(image_data) > max_bytes:
        raise ValueError(f"Ukuran gambar maksimal {max_bytes // (1024 * 1024)} MB.")
    return value


def validate_promo(data):
    if not isinstance(data, dict):
        raise ValueError("Data promo tidak valid.")
    title = data.get("title")
    start_date = data.get("startDate")
    end_date = data.get("endDate")
    banner = data.get("banner")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Judul promo wajib diisi.")
    if not isinstance(start_date, str) or not isinstance(end_date, str):
        raise ValueError("Tanggal mulai dan selesai wajib dipilih.")
    try:
        parsed_start = date.fromisoformat(start_date)
        parsed_end = date.fromisoformat(end_date)
    except ValueError as error:
        raise ValueError("Tanggal promo harus menggunakan format YYYY-MM-DD.") from error
    if parsed_start.isoformat() != start_date or parsed_end.isoformat() != end_date:
        raise ValueError("Tanggal promo harus menggunakan format YYYY-MM-DD.")
    if parsed_end < parsed_start:
        raise ValueError("Tanggal selesai tidak boleh sebelum tanggal mulai.")
    banner = validate_image_data(banner, max_bytes=MAX_PROMO_IMAGE_BYTES)
    if not banner:
        raise ValueError("Gambar banner wajib dipilih.")
    image_match = IMAGE_PATTERN.fullmatch(banner)
    if image_match is None:
        raise ValueError("Gambar banner tidak valid.")
    image_data = base64.b64decode(image_match.group(1), validate=True)
    return {
        "id": f"promo-{uuid.uuid4().hex}",
        "title": title.strip(),
        "bannerMimeType": banner.split(";", 1)[0].split(":", 1)[1],
        "bannerData": image_data,
        "startDate": start_date,
        "endDate": end_date,
        "createdAt": utc_now(),
    }


def validate_reel(data):
    if not isinstance(data, dict):
        raise ValueError("Data reels tidak valid.")
    title = data.get("title")
    video = data.get("video")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Judul reels wajib diisi.")
    if not isinstance(video, str):
        raise ValueError("Video reels wajib dipilih.")
    match = VIDEO_PATTERN.fullmatch(video)
    if not match:
        raise ValueError("Video harus berformat MP4 atau WebM.")
    encoded_video = match.group(2)
    if len(encoded_video) > 4 * ((MAX_VIDEO_BYTES + 2) // 3):
        raise ValueError("Ukuran video maksimal 16 MB.")
    try:
        video_data = base64.b64decode(encoded_video, validate=True)
    except ValueError as error:
        raise ValueError("Data video tidak valid.") from error
    if not video_data:
        raise ValueError("File video kosong.")
    if len(video_data) > MAX_VIDEO_BYTES:
        raise ValueError("Ukuran video maksimal 16 MB.")
    return {
        "id": f"reel-{uuid.uuid4().hex}",
        "title": title.strip(),
        "mimeType": f"video/{match.group(1)}",
        "videoData": video_data,
        "createdAt": utc_now(),
    }


def validate_schedule(value):
    if not isinstance(value, list):
        raise ValueError("Jadwal harus berupa daftar hari.")

    provided = {}
    for entry in value:
        if not isinstance(entry, dict) or entry.get("day") not in DAY_NAMES:
            raise ValueError("Nama hari pada jadwal tidak valid.")
        day = entry["day"]
        if day in provided:
            raise ValueError(f"Jadwal {day} tercantum lebih dari sekali.")
        sessions = entry.get("sessions")
        if not isinstance(sessions, list):
            raise ValueError(f"Sesi jadwal {day} tidak valid.")

        normalized_sessions = []
        for session in sessions:
            if not isinstance(session, dict):
                raise ValueError(f"Sesi jadwal {day} tidak valid.")
            start = session.get("start")
            end = session.get("end")
            if not isinstance(start, str) or not TIME_PATTERN.fullmatch(start):
                raise ValueError(f"Jam mulai jadwal {day} tidak valid.")
            if not isinstance(end, str) or not TIME_PATTERN.fullmatch(end):
                raise ValueError(f"Jam selesai jadwal {day} tidak valid.")
            if start >= end:
                raise ValueError(f"Jam selesai jadwal {day} harus setelah jam mulai.")
            normalized_sessions.append({"start": start, "end": end})
        provided[day] = {"day": day, "sessions": normalized_sessions}

    return [provided.get(day, {"day": day, "sessions": []}) for day in DAY_NAMES]


def validate_article(data):
    if not isinstance(data, dict):
        raise ValueError("Data artikel tidak valid.")
    title = data.get("title")
    body = data.get("body")
    publish_date = data.get("date")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Judul artikel wajib diisi.")
    if not isinstance(body, str) or not body.strip():
        raise ValueError("Isi artikel wajib diisi.")
    if not isinstance(publish_date, str):
        raise ValueError("Tanggal artikel wajib dipilih.")
    try:
        date.fromisoformat(publish_date)
    except ValueError as error:
        raise ValueError("Tanggal artikel harus menggunakan format YYYY-MM-DD.") from error
    cover = validate_image_data(data.get("cover", ""))
    return {
        "id": str(data.get("id") or f"article-{uuid.uuid4().hex}"),
        "title": title.strip(),
        "body": body.strip(),
        "date": publish_date,
        "cover": cover,
        "createdAt": str(data.get("createdAt") or utc_now()),
    }


def validate_doctor(data):
    if not isinstance(data, dict):
        raise ValueError("Data dokter tidak valid.")
    name = data.get("name")
    specialty = data.get("specialty")
    bio = data.get("bio", "")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Nama dokter wajib diisi.")
    if not isinstance(specialty, str) or not specialty.strip():
        raise ValueError("Spesialisasi dokter wajib diisi.")
    if not isinstance(bio, str):
        raise ValueError("Bio dokter tidak valid.")
    return {"name": name.strip(), "specialty": specialty.strip(), "bio": bio.strip()}


def read_schedules(connection):
    rows = connection.execute("SELECT doctor_id, days_json FROM doctor_schedules").fetchall()
    return {row["doctor_id"]: json.loads(row["days_json"]) for row in rows}


def get_doctors(connection):
    schedules = read_schedules(connection)
    rows = connection.execute(
        """
        SELECT id, name, specialty, bio, photo_data_url, is_default, sort_order
        FROM doctors
        ORDER BY sort_order, name
        """
    ).fetchall()
    doctors = []
    for row in rows:
        schedule = schedules.get(row["id"], empty_schedule())
        practice_days = sum(1 for day in schedule if day.get("sessions"))
        doctors.append(
            {
                "id": row["id"],
                "name": row["name"],
                "specialty": row["specialty"],
                "bio": row["bio"],
                "photo": row["photo_data_url"],
                "isDefault": bool(row["is_default"]),
                "practiceDays": practice_days,
                "schedule": schedule,
            }
        )
    return doctors


def article_response(row):
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "date": row["publish_date"],
        "cover": row["cover_data_url"],
        "createdAt": row["created_at"],
    }


class APIHandler(SimpleHTTPRequestHandler):
    directory = str(FRONTEND_DIR)

    def end_headers(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Credentials", "true")
            if self.headers.get("Access-Control-Request-Private-Network") == "true":
                self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()

    def respond_json(self, status, payload, headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def session_token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE)
        return morsel.value if morsel else None

    def current_user(self):
        token = self.session_token()
        if not token:
            return None
        try:
            with database() as connection:
                row = connection.execute(
                    """
                    SELECT u.id, u.username, u.role, s.expires_at
                    FROM sessions s JOIN users u ON u.id = s.user_id
                    WHERE s.token_hash = ?
                    """,
                    (token_digest(token),),
                ).fetchone()
        except MySQLError as error:
            self.log_error("Database error saat cek sesi: %s", error)
            return None
        if row and row["expires_at"] > time.time():
            return row
        return None

    def require_user(self):
        if not self.origin_allowed():
            self.respond_json(403, {"error": "Asal permintaan tidak diizinkan."})
            return None
        user = self.current_user()
        if user is None:
            self.respond_json(401, {"error": "Silakan login terlebih dahulu."})
        return user

    def origin_allowed(self):
        origin = self.headers.get("Origin")
        return origin is None or origin in ALLOWED_ORIGINS

    def handle_login(self, payload):
        client = self.client_address[0]
        if is_login_locked(client):
            self.respond_json(429, {"error": "Terlalu banyak percobaan login. Coba lagi beberapa menit lagi."})
            return
        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ValueError("Username dan password wajib diisi.")
        username = username.strip()
        if not username or not password or len(username) > 100 or len(password) > 256:
            raise ValueError("Username dan password wajib diisi.")

        with database() as connection:
            user = connection.execute(
                "SELECT id, username, role, password_hash FROM users WHERE username = ?", (username,)
            ).fetchone()
            password_ok = verify_password(password, user["password_hash"] if user else DUMMY_PASSWORD_HASH)
            if user is None or not password_ok:
                record_login_failure(client)
                self.respond_json(401, {"error": "Username atau password salah."})
                return
            token = secrets.token_urlsafe(32)
            now = int(time.time())
            connection.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token_digest(token), user["id"], now, now + SESSION_TTL_SECONDS),
            )
        clear_login_failures(client)
        self.respond_json(
            200,
            {"username": user["username"], "role": user["role"]},
            {"Set-Cookie": session_cookie(token, SESSION_TTL_SECONDS)},
        )

    def handle_logout(self):
        token = self.session_token()
        if token:
            with database() as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))
        self.respond_json(200, {"loggedOut": True}, {"Set-Cookie": session_cookie("", 0)})

    def read_json(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Ukuran data tidak valid.") from error
        if content_length <= 0:
            raise ValueError("Data JSON wajib dikirim.")
        if content_length > MAX_REQUEST_BYTES:
            raise ValueError("Ukuran permintaan terlalu besar.")
        try:
            value = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Format JSON tidak valid.") from error
        if not isinstance(value, dict):
            raise ValueError("Data JSON harus berupa objek.")
        return value

    def handle_api_error(self, error):
        if isinstance(error, ValueError):
            self.respond_json(400, {"error": str(error)})
        elif isinstance(error, IntegrityError):
            self.respond_json(409, {"error": "Data dengan identitas tersebut sudah ada."})
        elif isinstance(error, MySQLError):
            self.log_error("Database error: %s", error)
            self.respond_json(500, {"error": "Operasi database gagal."})
        else:
            self.log_error("API error: %s", error)
            self.respond_json(500, {"error": "Terjadi kesalahan pada server."})

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def public_file(self, path):
        """Mengembalikan file situs publik (index.html, style.css, script.js, assets/*) atau None."""
        relative = unquote(path.lstrip("/")) or "index.html"
        if relative in PUBLIC_FILES:
            target = PUBLIC_DIR / relative
        elif relative.startswith("assets/"):
            target = (PUBLIC_DIR / relative).resolve()
            if ASSETS_DIR not in target.parents:
                return None
        else:
            return None
        return target if target.is_file() else None

    def send_public_file(self, target, head_only=False):
        data = target.read_bytes()
        mime_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if mime_type.startswith("text/") or mime_type == "application/javascript":
            mime_type += "; charset=utf-8"
        is_asset = target.parent == ASSETS_DIR
        self.send_response(200)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400" if is_asset else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def send_media(self, mime_type, data):
        """Kirim data biner dengan dukungan HTTP Range (wajib agar video bisa diputar/digeser di Safari & mobile)."""
        total = len(data)
        start, end, status = 0, total - 1, 200
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if match and (match.group(1) or match.group(2)) and total:
            first, last = match.groups()
            if first == "":
                start, end = max(total - int(last), 0), total - 1
            else:
                start = int(first)
                end = min(int(last), total - 1) if last else total - 1
            if start >= total or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{total}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", mime_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(data[start:end + 1])
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser membatalkan permintaan video; wajar saat pengguna menggeser video

    def do_GET(self):
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            target = self.public_file(path)
            if target is not None:
                self.send_public_file(target)
                return
            self.serve_static(path)
            return

        try:
            segments = [unquote(segment) for segment in path.split("/") if segment]
            if len(segments) == 4 and segments[:2] == ["api", "reels"] and segments[3] == "video":
                with database() as connection:
                    reel = connection.execute(
                        "SELECT mime_type, video_data FROM reels WHERE id = ?",
                        (segments[2],),
                    ).fetchone()
                if reel is None:
                    self.respond_json(404, {"error": "Reels tidak ditemukan."})
                    return
                self.send_media(reel["mime_type"], reel["video_data"])
                return
            if len(segments) == 4 and segments[:2] == ["api", "promos"] and segments[3] == "banner":
                with database() as connection:
                    promo = connection.execute(
                        "SELECT banner_mime_type, banner_data FROM promos WHERE id = ?",
                        (segments[2],),
                    ).fetchone()
                if promo is None:
                    self.respond_json(404, {"error": "Promo tidak ditemukan."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", promo["banner_mime_type"])
                self.send_header("Content-Length", str(len(promo["banner_data"])))
                self.send_header("Cache-Control", "private, max-age=3600")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(promo["banner_data"])
                return

            if path == "/api/me":
                user = self.current_user()
                if user is None:
                    self.respond_json(401, {"error": "Silakan login terlebih dahulu."})
                else:
                    self.respond_json(200, {"username": user["username"], "role": user["role"]})
                return

            with database() as connection:
                if path == "/api/health":
                    self.respond_json(200, {"status": "ok", "database": DB_NAME})
                elif path == "/api/articles":
                    rows = connection.execute(
                        """
                        SELECT id, title, body, publish_date, cover_data_url, created_at
                        FROM articles ORDER BY created_at DESC, id DESC
                        """
                    ).fetchall()
                    self.respond_json(200, [article_response(row) for row in rows])
                elif path == "/api/reels":
                    rows = connection.execute(
                        """
                        SELECT id, title, created_at
                        FROM reels ORDER BY created_at DESC, id DESC
                        """
                    ).fetchall()
                    self.respond_json(
                        200,
                        [
                            {
                                "id": row["id"],
                                "title": row["title"],
                                "videoPath": f"/api/reels/{row['id']}/video",
                                "createdAt": row["created_at"],
                            }
                            for row in rows
                        ],
                    )
                elif path == "/api/promos":
                    rows = connection.execute(
                        """
                        SELECT id, title, start_date, end_date, created_at
                        FROM promos ORDER BY created_at DESC, id DESC
                        """
                    ).fetchall()
                    today = date.today().isoformat()
                    self.respond_json(
                        200,
                        [
                            {
                                "id": row["id"],
                                "title": row["title"],
                                "bannerPath": f"/api/promos/{row['id']}/banner",
                                "startDate": row["start_date"],
                                "endDate": row["end_date"],
                                "createdAt": row["created_at"],
                                "isActive": row["start_date"] <= today <= row["end_date"],
                            }
                            for row in rows
                        ],
                    )
                elif path == "/api/doctors":
                    self.respond_json(200, get_doctors(connection))
                elif path == "/api/schedules":
                    self.respond_json(200, read_schedules(connection))
                else:
                    self.respond_json(404, {"error": "Endpoint tidak ditemukan."})
        except (ValueError, MySQLError) as error:
            self.handle_api_error(error)

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if path == "/api/login":
                if not self.origin_allowed():
                    self.respond_json(403, {"error": "Asal permintaan tidak diizinkan."})
                    return
                self.handle_login(self.read_json())
                return
            if path == "/api/logout":
                if not self.origin_allowed():
                    self.respond_json(403, {"error": "Asal permintaan tidak diizinkan."})
                    return
                self.handle_logout()
                return
            if self.require_user() is None:
                return
            payload = self.read_json()
            if path == "/api/articles":
                article = validate_article(payload)
                with database() as connection:
                    connection.execute(
                        """
                        INSERT INTO articles (id, title, body, publish_date, cover_data_url, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            article["id"],
                            article["title"],
                            article["body"],
                            article["date"],
                            article["cover"],
                            article["createdAt"],
                        ),
                    )
                self.respond_json(201, article)
            elif path == "/api/reels":
                reel = validate_reel(payload)
                with database() as connection:
                    connection.execute(
                        """
                        INSERT INTO reels (id, title, mime_type, video_data, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            reel["id"],
                            reel["title"],
                            reel["mimeType"],
                            reel["videoData"],
                            reel["createdAt"],
                        ),
                    )
                self.respond_json(
                    201,
                    {
                        "id": reel["id"],
                        "title": reel["title"],
                        "videoPath": f"/api/reels/{reel['id']}/video",
                        "createdAt": reel["createdAt"],
                    },
                )
            elif path == "/api/promos":
                promo = validate_promo(payload)
                with database() as connection:
                    connection.execute(
                        """
                        INSERT INTO promos
                            (id, title, banner_mime_type, banner_data, start_date, end_date, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            promo["id"],
                            promo["title"],
                            promo["bannerMimeType"],
                            promo["bannerData"],
                            promo["startDate"],
                            promo["endDate"],
                            promo["createdAt"],
                        ),
                    )
                self.respond_json(
                    201,
                    {
                        "id": promo["id"],
                        "title": promo["title"],
                        "bannerPath": f"/api/promos/{promo['id']}/banner",
                        "startDate": promo["startDate"],
                        "endDate": promo["endDate"],
                        "createdAt": promo["createdAt"],
                    },
                )
            elif path == "/api/doctors":
                doctor = validate_doctor(payload)
                photo = validate_image_data(payload.get("photo", ""))
                doctor_id = f"doctor-{uuid.uuid4().hex}"
                now = utc_now()
                with database() as connection:
                    sort_order_row = connection.execute(
                        "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_sort_order FROM doctors"
                    ).fetchone()
                    if sort_order_row is None:
                        raise RuntimeError("Gagal menentukan urutan dokter.")
                    sort_order = sort_order_row["next_sort_order"]
                    connection.execute(
                        """
                        INSERT INTO doctors
                            (id, name, specialty, bio, photo_data_url, is_default, sort_order, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                        """,
                        (doctor_id, doctor["name"], doctor["specialty"], doctor["bio"], photo, sort_order, now, now),
                    )
                    connection.execute(
                        "INSERT INTO doctor_schedules (doctor_id, days_json) VALUES (?, ?)",
                        (doctor_id, json.dumps(empty_schedule(), ensure_ascii=False)),
                    )
                    saved_doctor = next(item for item in get_doctors(connection) if item["id"] == doctor_id)
                self.respond_json(201, saved_doctor)
            elif path == "/api/legacy-import":
                self.import_legacy_data(payload)
            else:
                self.respond_json(404, {"error": "Endpoint tidak ditemukan."})
        except (ValueError, MySQLError) as error:
            self.handle_api_error(error)

    def do_PUT(self):
        path = urlsplit(self.path).path
        segments = [unquote(segment) for segment in path.split("/") if segment]
        try:
            if self.require_user() is None:
                return
            payload = self.read_json()
            if len(segments) == 3 and segments[:2] == ["api", "doctors"]:
                doctor_id = segments[2]
                doctor = validate_doctor(payload)
                with database() as connection:
                    result = connection.execute(
                        """
                        UPDATE doctors
                        SET name = ?, specialty = ?, bio = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (doctor["name"], doctor["specialty"], doctor["bio"], utc_now(), doctor_id),
                    )
                    if result.rowcount == 0:
                        self.respond_json(404, {"error": "Dokter tidak ditemukan."})
                        return
                    saved_doctor = next(item for item in get_doctors(connection) if item["id"] == doctor_id)
                self.respond_json(200, saved_doctor)
            elif len(segments) == 4 and segments[:2] == ["api", "doctors"] and segments[3] == "photo":
                doctor_id = segments[2]
                photo = validate_image_data(payload.get("photo", ""))
                with database() as connection:
                    result = connection.execute(
                        "UPDATE doctors SET photo_data_url = ?, updated_at = ? WHERE id = ?",
                        (photo, utc_now(), doctor_id),
                    )
                    if result.rowcount == 0:
                        self.respond_json(404, {"error": "Dokter tidak ditemukan."})
                        return
                self.respond_json(200, {"id": doctor_id, "photo": photo})
            elif len(segments) == 3 and segments[:2] == ["api", "schedules"]:
                doctor_id = segments[2]
                schedule = validate_schedule(payload.get("schedule"))
                with database() as connection:
                    exists = connection.execute("SELECT 1 FROM doctors WHERE id = ?", (doctor_id,)).fetchone()
                    if not exists:
                        self.respond_json(404, {"error": "Dokter tidak ditemukan."})
                        return
                    connection.execute(
                        """
                        INSERT INTO doctor_schedules (doctor_id, days_json)
                        VALUES (?, ?)
                        ON DUPLICATE KEY UPDATE days_json = VALUES(days_json)
                        """,
                        (doctor_id, json.dumps(schedule, ensure_ascii=False)),
                    )
                self.respond_json(200, {"doctorId": doctor_id, "schedule": schedule})
            else:
                self.respond_json(404, {"error": "Endpoint tidak ditemukan."})
        except (ValueError, MySQLError) as error:
            self.handle_api_error(error)

    def do_DELETE(self):
        path = urlsplit(self.path).path
        segments = [unquote(segment) for segment in path.split("/") if segment]
        try:
            if self.require_user() is None:
                return
            if len(segments) == 3 and segments[0] == "api" and segments[1] in DELETABLE_TABLES:
                table = DELETABLE_TABLES[segments[1]]
                item_id = segments[2]
                with database() as connection:
                    if table == "doctors":
                        connection.execute("DELETE FROM doctor_schedules WHERE doctor_id = ?", (item_id,))
                    result = connection.execute(f"DELETE FROM {table} WHERE id = ?", (item_id,))
                    if result.rowcount == 0:
                        self.respond_json(404, {"error": "Data tidak ditemukan."})
                        return
                self.respond_json(200, {"deleted": item_id})
            else:
                self.respond_json(404, {"error": "Endpoint tidak ditemukan."})
        except (ValueError, MySQLError) as error:
            self.handle_api_error(error)

    def import_legacy_data(self, payload):
        added_doctors = payload.get("addedDoctors", [])
        schedules = payload.get("schedules", {})
        photos = payload.get("photos", {})
        articles = payload.get("articles", [])
        if not isinstance(added_doctors, list) or not isinstance(schedules, dict):
            raise ValueError("Data dokter lama tidak valid.")
        if not isinstance(photos, dict) or not isinstance(articles, list):
            raise ValueError("Data migrasi lama tidak valid.")

        has_data = bool(added_doctors or schedules or photos or articles)
        if not has_data:
            self.respond_json(200, {"migrated": False, "reason": "Tidak ada data lama."})
            return

        with database() as connection:
            completed = connection.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = 'legacy_import_complete'"
            ).fetchone()
            if completed:
                self.respond_json(200, {"migrated": False, "reason": "Migrasi sudah pernah dilakukan."})
                return

            now = utc_now()
            imported_doctors = 0
            for item in added_doctors:
                doctor = validate_doctor(item)
                doctor_id = item.get("id")
                if not isinstance(doctor_id, str) or not doctor_id:
                    raise ValueError("Identitas dokter lama tidak valid.")
                sort_order_row = connection.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_sort_order FROM doctors"
                ).fetchone()
                if sort_order_row is None:
                    raise RuntimeError("Gagal menentukan urutan dokter.")
                sort_order = sort_order_row["next_sort_order"]
                result = connection.execute(
                    """
                    INSERT IGNORE INTO doctors
                        (id, name, specialty, bio, photo_data_url, is_default, sort_order, created_at, updated_at)
                    VALUES (?, ?, ?, ?, '', 0, ?, ?, ?)
                    """,
                    (doctor_id, doctor["name"], doctor["specialty"], doctor["bio"], sort_order, now, now),
                )
                imported_doctors += result.rowcount
                connection.execute(
                    "INSERT IGNORE INTO doctor_schedules (doctor_id, days_json) VALUES (?, ?)",
                    (doctor_id, json.dumps(empty_schedule(), ensure_ascii=False)),
                )

            imported_schedules = 0
            for doctor_id, schedule_data in schedules.items():
                exists = connection.execute("SELECT 1 FROM doctors WHERE id = ?", (doctor_id,)).fetchone()
                if not exists:
                    continue
                normalized = validate_schedule(schedule_data)
                connection.execute(
                    """
                    INSERT INTO doctor_schedules (doctor_id, days_json) VALUES (?, ?)
                    ON DUPLICATE KEY UPDATE days_json = VALUES(days_json)
                    """,
                    (doctor_id, json.dumps(normalized, ensure_ascii=False)),
                )
                imported_schedules += 1

            imported_photos = 0
            for doctor_id, photo in photos.items():
                photo = validate_image_data(photo)
                result = connection.execute(
                    "UPDATE doctors SET photo_data_url = ?, updated_at = ? WHERE id = ?",
                    (photo, now, doctor_id),
                )
                imported_photos += result.rowcount

            imported_articles = 0
            for item in articles:
                article = validate_article(item)
                result = connection.execute(
                    """
                    INSERT IGNORE INTO articles (id, title, body, publish_date, cover_data_url, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        article["id"],
                        article["title"],
                        article["body"],
                        article["date"],
                        article["cover"],
                        article["createdAt"],
                    ),
                )
                imported_articles += result.rowcount

            connection.execute(
                "INSERT INTO app_meta (meta_key, meta_value) VALUES ('legacy_import_complete', ?)",
                (now,),
            )

        self.respond_json(
            200,
            {
                "migrated": True,
                "doctors": imported_doctors,
                "schedules": imported_schedules,
                "photos": imported_photos,
                "articles": imported_articles,
            },
        )

    def serve_static(self, path):
        requested = unquote(path.lstrip("/")) or "login.html"
        if requested not in STATIC_FILES:
            self.send_error(404, "File tidak ditemukan.")
            return
        if requested in ADMIN_PAGES and self.current_user() is None:
            self.send_response(302)
            self.send_header("Location", "/login.html")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.path = "/" + requested
        super().do_GET()

    def do_HEAD(self):
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            target = self.public_file(path)
            if target is not None:
                self.send_public_file(target, head_only=True)
                return
        requested = unquote(path.lstrip("/")) or "login.html"
        if path.startswith("/api/") or requested not in STATIC_FILES:
            self.send_error(404, "File tidak ditemukan.")
            return
        self.path = "/" + requested
        super().do_HEAD()


def run_cli(arguments):
    command = arguments[0]
    if command not in {"create-user", "set-password"} or len(arguments) < 2:
        print("Pemakaian: python server.py create-user <username> [role]")
        print("           python server.py set-password <username>")
        return 1
    username = arguments[1].strip()
    role = arguments[2] if len(arguments) > 2 else "admin"
    password = getpass.getpass("Password baru: ")
    if len(password) < 8:
        print("Password minimal 8 karakter.")
        return 1
    if password != getpass.getpass("Ulangi password: "):
        print("Password tidak sama.")
        return 1
    initialize_database()
    with database() as connection:
        exists = connection.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if command == "set-password" and not exists:
            print(f"User {username} tidak ditemukan.")
            return 1
        print(f"User {username} berhasil {upsert_user(connection, username, password, role)}.")
    return 0


def main():
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv[1:]))
    initialize_database()
    server = ThreadingHTTPServer(
    ("127.0.0.1", PORT),
    partial(APIHandler, directory=str(FRONTEND_DIR)))
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Situs publik : http://127.0.0.1:{PORT}/")
    print(f"Admin (login): http://127.0.0.1:{PORT}/login.html")
    print(f"RSI server berjalan di port {PORT}")
    print(f"Database MySQL: {DB_NAME} di {DB_HOST}:{DB_PORT}")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()

if __name__ == "__main__":
    main()