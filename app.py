import hashlib
import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request, send_from_directory, session
from flask_socketio import SocketIO, emit, join_room
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from state_store import TrackingConnection, restore_state, start_state_sync


BASE_DIR = Path(__file__).resolve().parent


def load_local_env():
    env_path = BASE_DIR / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_local_env()

DATABASE = Path(os.environ.get("RR_DATABASE", BASE_DIR / "rr.db"))
UPLOAD_FOLDER = Path(os.environ.get("RR_UPLOAD_FOLDER", BASE_DIR / "uploads"))
ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}

def session_secret():
    configured = os.environ.get("RR_SECRET_KEY", "").strip()
    if configured:
        return configured
    password = os.environ.get("RR_DEV_PASSWORD", "").strip()
    if password:
        return hashlib.sha256(b"rr-session-v1\n" + password.encode("utf-8")).hexdigest()
    return secrets.token_hex(32)


app = Flask(__name__)
app.config.update(
    SECRET_KEY=session_secret(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RR_SECURE_COOKIES") == "1",
    MAX_CONTENT_LENGTH=50 * 1024 * 1024,
)
socketio = SocketIO(app, cors_allowed_origins=[], async_mode="threading")

connected_users: dict[int, int] = {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        connection = sqlite3.connect(DATABASE)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        g.db = TrackingConnection(connection)
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATABASE)
    db.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            role TEXT NOT NULL DEFAULT 'user',
            is_banned INTEGER NOT NULL DEFAULT 0,
            is_chat_muted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            registration_ip TEXT
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            body TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            is_developer INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS blocks (
            blocker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            blocked_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (blocker_id, blocked_id)
        );

        CREATE TABLE IF NOT EXISTS mutes (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            muted_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, muted_id)
        );

        CREATE INDEX IF NOT EXISTS idx_messages_conversation
        ON messages(sender_id, recipient_id, id);

        CREATE TABLE IF NOT EXISTS streaks (
            user_low_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            user_high_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            streak_count INTEGER NOT NULL DEFAULT 0,
            last_streak_date TEXT,
            low_sent_date TEXT,
            high_sent_date TEXT,
            PRIMARY KEY (user_low_id, user_high_id)
        );

        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            image_name TEXT NOT NULL,
            caption TEXT NOT NULL DEFAULT '',
            filter_name TEXT NOT NULL DEFAULT 'none',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            target_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            action TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS helper_message_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            helper_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            target_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL
        );
        """
    )
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    if "role" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
        db.execute("UPDATE users SET role = 'developer' WHERE is_admin = 1")
    if "avatar_name" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN avatar_name TEXT")
    message_columns = {row[1] for row in db.execute("PRAGMA table_info(messages)")}
    if "reply_to" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN reply_to INTEGER")
    if "image_name" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN image_name TEXT")
    if "sound_id" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN sound_id INTEGER")
    if "sound_x" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN sound_x REAL")
    if "sound_y" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN sound_y REAL")
    if "video_volume" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN video_volume REAL")
    existing = db.execute(
        "SELECT id FROM users WHERE username = ? COLLATE NOCASE", ("RR",)
    ).fetchone()
    dev_password = os.environ.get("RR_DEV_PASSWORD", "").strip()
    if existing is None and dev_password:
        timestamp = now()
        db.execute(
            """INSERT INTO users
               (username, password_hash, is_admin, role, created_at, last_seen, registration_ip)
               VALUES (?, ?, 1, 'developer', ?, ?, ?)""",
            (
                "RR",
                generate_password_hash(dev_password, method="scrypt"),
                timestamp,
                timestamp,
                "system",
            ),
        )
    else:
        db.execute(
            "UPDATE users SET role = 'developer', is_admin = 1 WHERE username = 'RR' COLLATE NOCASE"
        )
    helper = db.execute(
        "SELECT id FROM users WHERE username = ? COLLATE NOCASE", ("روحي RR",)
    ).fetchone()
    if helper is None:
        renamed = db.execute(
            "UPDATE users SET username = ? WHERE username = ? COLLATE NOCASE",
            ("روحي RR", "روح المطوّر RR"),
        ).rowcount
        helper_password = os.environ.get("RR_HELPER_PASSWORD", "").strip()
        if not renamed and helper_password:
            timestamp = now()
            db.execute(
                """INSERT INTO users
                   (username, password_hash, role, created_at, last_seen, registration_ip)
                   VALUES (?, ?, 'helper', ?, ?, ?)""",
                (
                    "روحي RR",
                    generate_password_hash(helper_password, method="scrypt"),
                    timestamp,
                    timestamp,
                    "system",
                ),
            )
    db.commit()
    db.close()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def actor_user():
    actor_id = session.get("actor_id", session.get("user_id"))
    if not actor_id:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (actor_id,)).fetchone()


def user_payload(user, include_private=False):
    role = user["role"] if "role" in user.keys() else ("developer" if user["is_admin"] else "user")
    payload = {
        "id": user["id"],
        "username": user["username"],
        "is_admin": bool(user["is_admin"]),
        "role": role,
        "role_label": {
            "developer": "المطوّر RR",
            "helper": "روحي RR",
            "user": "مستخدم",
        }.get(role, "مستخدم"),
        "online": connected_users.get(user["id"], 0) > 0,
        "last_seen": user["last_seen"],
    }
    avatar_name = user["avatar_name"] if "avatar_name" in user.keys() else None
    if avatar_name:
        payload["avatar_url"] = f"/api/avatars/{avatar_name}"
    if include_private:
        payload.update(
            {
                "is_banned": bool(user["is_banned"]),
                "is_chat_muted": bool(user["is_chat_muted"]),
                "created_at": user["created_at"],
                "registration_ip": user["registration_ip"],
            }
        )
    return payload


def require_auth(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            return jsonify(error="يجب تسجيل الدخول أولاً"), 401
        if user["is_banned"]:
            session.clear()
            return jsonify(error="تم إيقاف هذا الحساب من قِبل المطوّر"), 403
        return view(*args, **kwargs)

    return wrapped


def require_admin(view):
    @wraps(view)
    @require_auth
    def wrapped(*args, **kwargs):
        actor = actor_user()
        if actor is None or actor["role"] != "developer":
            return jsonify(error="هذه الصفحة للمطوّر فقط"), 403
        return view(*args, **kwargs)

    return wrapped


def require_staff(view):
    @wraps(view)
    @require_auth
    def wrapped(*args, **kwargs):
        actor = actor_user()
        if actor is None or actor["role"] not in {"developer", "helper"}:
            return jsonify(error="هذه الصفحة للحسابات الإدارية فقط"), 403
        return view(*args, **kwargs)

    return wrapped


def audit(action, target_id=None, details=None):
    actor = actor_user()
    if actor is None:
        return
    get_db().execute(
        """INSERT INTO audit_logs (actor_id, target_id, action, details, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (actor["id"], target_id, action, details, now()),
    )


def validate_csrf():
    expected = session.get("csrf_token")
    supplied = request.headers.get("X-CSRF-Token")
    return bool(expected and supplied and secrets.compare_digest(expected, supplied))


@app.before_request
def protect_api():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.path in {"/api/login", "/api/register"}:
            return None
        if request.path.startswith("/api/") and not validate_csrf():
            return jsonify(error="انتهت صلاحية الجلسة، حدّث الصفحة"), 403
    return None


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'self'; "
        "connect-src 'self' ws: wss:; img-src 'self' data: blob:; media-src 'self' blob:"
    )
    return response


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/register")
def register():
    data = request.get_json(silent=True) or {}
    username = re.sub(r"\s+", " ", str(data.get("username", "")).strip())
    password = str(data.get("password", ""))
    if not 2 <= len(username) <= 24:
        return jsonify(error="الاسم يجب أن يكون بين حرفين و24 حرفًا"), 400
    if any(ch in username for ch in "<>/\\"):
        return jsonify(error="الاسم يحتوي على رموز غير مسموحة"), 400
    if len(password) < 8:
        return jsonify(error="كلمة المرور يجب ألا تقل عن 8 أحرف"), 400
    if len(password) > 128:
        return jsonify(error="كلمة المرور طويلة جدًا"), 400

    db = get_db()
    try:
        cursor = db.execute(
            """INSERT INTO users
               (username, password_hash, created_at, last_seen, registration_ip)
               VALUES (?, ?, ?, ?, ?)""",
            (
                username,
                generate_password_hash(password, method="scrypt"),
                now(),
                now(),
                request.headers.get("X-Forwarded-For", request.remote_addr),
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="هذا الاسم مستخدم بالفعل"), 409

    session.clear()
    session["user_id"] = cursor.lastrowid
    session["csrf_token"] = secrets.token_urlsafe(24)
    return jsonify(ok=True, csrf_token=session["csrf_token"]), 201


@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    user = get_db().execute(
        "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
    ).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return jsonify(error="الاسم أو كلمة المرور غير صحيحة"), 401
    if user["is_banned"]:
        return jsonify(error="تم إيقاف هذا الحساب من قِبل المطوّر"), 403

    session.clear()
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(24)
    get_db().execute("UPDATE users SET last_seen = ? WHERE id = ?", (now(), user["id"]))
    get_db().commit()
    return jsonify(ok=True, csrf_token=session["csrf_token"])


@app.post("/api/logout")
@require_auth
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
@require_auth
def me():
    user = current_user()
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(24)
    payload = user_payload(user, include_private=True)
    payload["impersonating"] = bool(session.get("actor_id"))
    if session.get("actor_id"):
        payload["actor"] = user_payload(actor_user())
    return jsonify(user=payload, csrf_token=session["csrf_token"])


AVATAR_FOLDER = UPLOAD_FOLDER / "avatars"
AVATAR_FOLDER.mkdir(parents=True, exist_ok=True)


def remove_avatar_file(name):
    try:
        (AVATAR_FOLDER / secure_filename(name)).unlink(missing_ok=True)
    except OSError:
        pass


@app.post("/api/me/avatar")
@require_auth
def update_avatar():
    image = request.files.get("avatar")
    if image is None or image.mimetype not in ALLOWED_IMAGE_TYPES:
        return jsonify(error="اختر صورة JPG أو PNG أو WebP"), 400
    data = image.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        return jsonify(error="الصورة كبيرة، الحد 5 ميغابايت"), 400
    filename = secure_filename(f"{uuid.uuid4().hex}{ALLOWED_IMAGE_TYPES[image.mimetype]}")
    (AVATAR_FOLDER / filename).write_bytes(data)
    user = current_user()
    old_name = user["avatar_name"] if user["avatar_name"] else None
    get_db().execute("UPDATE users SET avatar_name = ? WHERE id = ?", (filename, user["id"]))
    get_db().commit()
    if old_name:
        remove_avatar_file(old_name)
    socketio.emit("user:avatar", {"user_id": user["id"], "avatar_url": f"/api/avatars/{filename}"})
    return jsonify(ok=True, user=user_payload(current_user(), include_private=True))


@app.delete("/api/me/avatar")
@require_auth
def delete_avatar():
    user = current_user()
    old_name = user["avatar_name"] if user["avatar_name"] else None
    get_db().execute("UPDATE users SET avatar_name = NULL WHERE id = ?", (user["id"],))
    get_db().commit()
    if old_name:
        remove_avatar_file(old_name)
    socketio.emit("user:avatar", {"user_id": user["id"], "avatar_url": None})
    return jsonify(ok=True, user=user_payload(current_user(), include_private=True))


@app.get("/api/avatars/<path:filename>")
@require_auth
def avatar_file(filename):
    return send_from_directory(AVATAR_FOLDER, secure_filename(filename), max_age=3600)


@app.get("/api/users")
@require_auth
def users():
    me_id = current_user()["id"]
    db = get_db()
    rows = db.execute(
        """
        SELECT u.*,
          EXISTS(SELECT 1 FROM blocks b WHERE b.blocker_id = ? AND b.blocked_id = u.id) blocked,
          EXISTS(SELECT 1 FROM mutes m WHERE m.user_id = ? AND m.muted_id = u.id) muted,
          (SELECT COUNT(*) FROM messages msg
           WHERE msg.sender_id = u.id AND msg.recipient_id = ? AND msg.is_read = 0) unread
        FROM users u
        WHERE u.id != ? AND u.is_banned = 0
          AND (? = 'developer' OR u.role != 'helper')
        ORDER BY u.is_admin DESC, u.username COLLATE NOCASE
        """,
        (me_id, me_id, me_id, me_id, current_user()["role"]),
    ).fetchall()
    result = []
    for row in rows:
        item = user_payload(row)
        low, high = sorted((me_id, row["id"]))
        streak = db.execute(
            "SELECT streak_count FROM streaks WHERE user_low_id = ? AND user_high_id = ?",
            (low, high),
        ).fetchone()
        item.update(
            blocked=bool(row["blocked"]),
            muted=bool(row["muted"]),
            unread=row["unread"],
            streak_count=streak["streak_count"] if streak else 0,
        )
        result.append(item)
    return jsonify(users=result)


def decorate_message(db, message):
    item = dict(message)
    if item.get("image_name"):
        item["image_url"] = f"/api/message-images/{item['image_name']}"
    if item.get("reply_to"):
        parent = db.execute(
            "SELECT body, image_name FROM messages WHERE id = ?",
            (item["reply_to"],),
        ).fetchone()
        if parent is not None:
            item["reply_body"] = parent["body"] or "صورة"
    if item.get("sound_id"):
        sound = db.execute(
            "SELECT id, name FROM social_sounds WHERE id = ?",
            (item["sound_id"],),
        ).fetchone()
        if sound is not None:
            item["sound_name"] = sound["name"]
            item["sound_url"] = f"/api/social/sounds/{sound['id']}/file"
    return item


@app.get("/api/message-images/<filename>")
@require_auth
def message_image(filename):
    safe = secure_filename(filename)
    if not safe or safe != filename:
        return jsonify(error="الصورة غير موجودة"), 404
    user_id = current_user()["id"]
    row = get_db().execute(
        """SELECT 1 FROM messages
           WHERE image_name = ? AND (sender_id = ? OR recipient_id = ?)""",
        (safe, user_id, user_id),
    ).fetchone()
    if row is None:
        return jsonify(error="الصورة غير موجودة"), 404
    folder = UPLOAD_FOLDER / "chat"
    if not (folder / safe).is_file():
        return jsonify(error="الصورة غير موجودة"), 404
    return send_from_directory(folder, safe, max_age=3600)


@app.get("/api/messages/<int:other_id>")
@require_auth
def messages(other_id):
    user = current_user()
    after = max(0, request.args.get("after", 0, type=int))
    db = get_db()
    other = db.execute(
        "SELECT * FROM users WHERE id = ? AND is_banned = 0", (other_id,)
    ).fetchone()
    if other is None:
        return jsonify(error="المستخدم غير موجود"), 404
    rows = db.execute(
        """
        SELECT m.*, u.username sender_name, u.role sender_role
        FROM messages m JOIN users u ON u.id = m.sender_id
        WHERE ((m.sender_id = ? AND m.recipient_id = ?)
           OR (m.sender_id = ? AND m.recipient_id = ?))
          AND m.id > ?
        ORDER BY m.id ASC LIMIT 250
        """,
        (user["id"], other_id, other_id, user["id"], after),
    ).fetchall()
    db.execute(
        "UPDATE messages SET is_read = 1 WHERE sender_id = ? AND recipient_id = ?",
        (other_id, user["id"]),
    )
    db.commit()
    return jsonify(messages=[decorate_message(db, row) for row in rows])


def block_exists(db, first_id, second_id):
    return db.execute(
        """SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)""",
        (first_id, second_id, second_id, first_id),
    ).fetchone() is not None


def update_streak(db, sender_id, recipient_id):
    low, high = sorted((sender_id, recipient_id))
    today = datetime.now(timezone.utc).date().isoformat()
    sender_column = "low_sent_date" if sender_id == low else "high_sent_date"
    db.execute(
        """INSERT OR IGNORE INTO streaks (user_low_id, user_high_id)
           VALUES (?, ?)""",
        (low, high),
    )
    db.execute(
        f"UPDATE streaks SET {sender_column} = ? WHERE user_low_id = ? AND user_high_id = ?",
        (today, low, high),
    )
    streak = db.execute(
        "SELECT * FROM streaks WHERE user_low_id = ? AND user_high_id = ?",
        (low, high),
    ).fetchone()
    if streak["low_sent_date"] == today and streak["high_sent_date"] == today:
        if streak["last_streak_date"] != today:
            yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
            count = streak["streak_count"] + 1 if streak["last_streak_date"] == yesterday else 1
            db.execute(
                """UPDATE streaks SET streak_count = ?, last_streak_date = ?
                   WHERE user_low_id = ? AND user_high_id = ?""",
                (count, today, low, high),
            )
            return count
    return streak["streak_count"]


@app.post("/api/messages")
@require_auth
def send_message():
    sender = current_user()
    data = request.get_json(silent=True) or {}
    recipient_id = data.get("recipient_id")
    body = str(data.get("body", "")).strip()
    if not isinstance(recipient_id, int):
        return jsonify(error="اختر مستلم الرسالة"), 400
    if not body or len(body) > 2000:
        return jsonify(error="الرسالة يجب أن تكون بين 1 و2000 حرف"), 400
    reply_to = data.get("reply_to")
    if reply_to in (None, ""):
        reply_to = None
    elif not isinstance(reply_to, int):
        return jsonify(error="الرد غير صالح"), 400
    if sender["is_chat_muted"]:
        return jsonify(error="تم كتم حسابك من إرسال الرسائل"), 403

    db = get_db()
    recipient = db.execute(
        "SELECT * FROM users WHERE id = ? AND is_banned = 0", (recipient_id,)
    ).fetchone()
    if recipient is None or recipient_id == sender["id"]:
        return jsonify(error="المستلم غير صالح"), 404
    if block_exists(db, sender["id"], recipient_id):
        return jsonify(error="لا يمكن إرسال الرسالة بسبب وجود حظر"), 403
    if sender["role"] == "helper" and recipient["role"] != "developer":
        approved = db.execute(
            """SELECT 1 FROM helper_message_requests
               WHERE helper_id = ? AND target_id = ? AND status = 'approved'
               ORDER BY id DESC LIMIT 1""",
            (sender["id"], recipient_id),
        ).fetchone()
        if approved is None:
            return jsonify(
                error=f"تحتاج موافقة المطوّر RR لمراسلة {recipient['username']}"
            ), 403
    if reply_to is not None:
        parent = db.execute("SELECT * FROM messages WHERE id = ?", (reply_to,)).fetchone()
        pair = {sender["id"], recipient_id}
        if parent is None or {parent["sender_id"], parent["recipient_id"]} != pair:
            return jsonify(error="الرد غير صالح"), 400

    cursor = db.execute(
        """INSERT INTO messages
           (sender_id, recipient_id, body, is_developer, created_at, reply_to)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            sender["id"],
            recipient_id,
            body,
            int(sender["role"] in {"developer", "helper"}),
            now(),
            reply_to,
        ),
    )
    streak_count = update_streak(db, sender["id"], recipient_id)
    db.commit()
    message = db.execute(
        """SELECT m.*, u.username sender_name, u.role sender_role FROM messages m
           JOIN users u ON u.id = m.sender_id WHERE m.id = ?""",
        (cursor.lastrowid,),
    ).fetchone()
    payload = decorate_message(db, message)
    payload["streak_count"] = streak_count
    socketio.emit("message:new", payload, to=f"user_{recipient_id}")
    socketio.emit("message:sent", payload, to=f"user_{sender['id']}")
    return jsonify(message=payload), 201


@app.post("/api/users/<int:other_id>/block")
@require_auth
def toggle_block(other_id):
    user_id = current_user()["id"]
    if other_id == user_id:
        return jsonify(error="لا يمكنك حظر نفسك"), 400
    db = get_db()
    existing = db.execute(
        "SELECT 1 FROM blocks WHERE blocker_id = ? AND blocked_id = ?",
        (user_id, other_id),
    ).fetchone()
    if existing:
        db.execute(
            "DELETE FROM blocks WHERE blocker_id = ? AND blocked_id = ?",
            (user_id, other_id),
        )
        blocked = False
    else:
        db.execute(
            "INSERT INTO blocks (blocker_id, blocked_id, created_at) VALUES (?, ?, ?)",
            (user_id, other_id, now()),
        )
        blocked = True
    db.commit()
    return jsonify(blocked=blocked)


@app.post("/api/users/<int:other_id>/mute")
@require_auth
def toggle_mute(other_id):
    user_id = current_user()["id"]
    if other_id == user_id:
        return jsonify(error="لا يمكنك كتم نفسك"), 400
    db = get_db()
    existing = db.execute(
        "SELECT 1 FROM mutes WHERE user_id = ? AND muted_id = ?", (user_id, other_id)
    ).fetchone()
    if existing:
        db.execute(
            "DELETE FROM mutes WHERE user_id = ? AND muted_id = ?", (user_id, other_id)
        )
        muted = False
    else:
        db.execute(
            "INSERT INTO mutes (user_id, muted_id, created_at) VALUES (?, ?, ?)",
            (user_id, other_id, now()),
        )
        muted = True
    db.commit()
    return jsonify(muted=muted)


@app.get("/api/admin/users")
@require_staff
def admin_users():
    actor = actor_user()
    rows = get_db().execute(
        "SELECT * FROM users ORDER BY created_at DESC"
    ).fetchall()
    return jsonify(
        users=[
            user_payload(row, include_private=actor["role"] == "developer")
            for row in rows
        ],
        can_manage=actor["role"] == "developer",
    )


@app.post("/api/admin/users/<int:user_id>/<action>")
@require_admin
def admin_user_action(user_id, action):
    if action not in {"ban", "mute"}:
        return jsonify(error="الإجراء غير معروف"), 404
    admin = current_user()
    if user_id == admin["id"]:
        return jsonify(error="لا يمكنك تطبيق هذا الإجراء على حساب المطوّر"), 400
    db = get_db()
    column = "is_banned" if action == "ban" else "is_chat_muted"
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        return jsonify(error="المستخدم غير موجود"), 404
    value = 0 if user[column] else 1
    db.execute(f"UPDATE users SET {column} = ? WHERE id = ?", (value, user_id))
    audit(action, user_id, f"enabled={bool(value)}")
    db.commit()
    socketio.emit(
        "account:updated",
        {"action": action, "enabled": bool(value)},
        to=f"user_{user_id}",
    )
    return jsonify(ok=True, enabled=bool(value))


@app.post("/api/admin/users/<int:user_id>/reset-password")
@require_admin
def admin_reset_password(user_id):
    data = request.get_json(silent=True) or {}
    password = str(data.get("password", ""))
    if not 8 <= len(password) <= 128:
        return jsonify(error="كلمة المرور يجب أن تكون بين 8 و128 حرفًا"), 400
    target = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None or target["role"] != "user":
        return jsonify(error="يمكن إعادة تعيين حساب مستخدم عادي فقط"), 400
    get_db().execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password, method="scrypt"), user_id),
    )
    audit("reset_password", user_id)
    get_db().commit()
    return jsonify(ok=True)


@app.post("/api/admin/users/<int:user_id>/impersonate")
@require_admin
def admin_impersonate(user_id):
    target = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None or target["role"] != "user" or target["is_banned"]:
        return jsonify(error="لا يمكن الدخول إلى هذا الحساب"), 400
    developer = actor_user()
    audit("impersonate_start", user_id)
    get_db().commit()
    session["actor_id"] = developer["id"]
    session["user_id"] = target["id"]
    session["csrf_token"] = secrets.token_urlsafe(24)
    return jsonify(ok=True, csrf_token=session["csrf_token"])


@app.post("/api/admin/stop-impersonating")
@require_auth
def stop_impersonating():
    actor_id = session.get("actor_id")
    if not actor_id:
        return jsonify(error="وضع المساعدة غير نشط"), 400
    target_id = session.get("user_id")
    get_db().execute(
        """INSERT INTO audit_logs (actor_id, target_id, action, created_at)
           VALUES (?, ?, 'impersonate_stop', ?)""",
        (actor_id, target_id, now()),
    )
    get_db().commit()
    session["user_id"] = actor_id
    session.pop("actor_id", None)
    session["csrf_token"] = secrets.token_urlsafe(24)
    return jsonify(ok=True, csrf_token=session["csrf_token"])


@app.get("/api/admin/audit")
@require_admin
def admin_audit():
    rows = get_db().execute(
        """SELECT a.*, actor.username actor_name, target.username target_name
           FROM audit_logs a
           JOIN users actor ON actor.id = a.actor_id
           LEFT JOIN users target ON target.id = a.target_id
           ORDER BY a.id DESC LIMIT 100"""
    ).fetchall()
    return jsonify(logs=[dict(row) for row in rows])


@app.post("/api/helper/message-requests")
@require_auth
def create_helper_message_request():
    helper = current_user()
    if helper["role"] != "helper":
        return jsonify(error="هذا الإجراء لحساب روحي RR فقط"), 403
    data = request.get_json(silent=True) or {}
    target_id = data.get("target_id")
    target = get_db().execute(
        "SELECT * FROM users WHERE id = ? AND role = 'user' AND is_banned = 0",
        (target_id,),
    ).fetchone()
    if target is None:
        return jsonify(error="اختر مستخدمًا صالحًا"), 400
    existing = get_db().execute(
        """SELECT status FROM helper_message_requests
           WHERE helper_id = ? AND target_id = ? AND status IN ('pending', 'approved')
           ORDER BY id DESC LIMIT 1""",
        (helper["id"], target_id),
    ).fetchone()
    if existing:
        message = "الطلب بانتظار المطوّر" if existing["status"] == "pending" else "المراسلة مسموحة بالفعل"
        return jsonify(error=message), 409
    cursor = get_db().execute(
        """INSERT INTO helper_message_requests
           (helper_id, target_id, status, created_at)
           VALUES (?, ?, 'pending', ?)""",
        (helper["id"], target_id, now()),
    )
    get_db().commit()
    developer = get_db().execute(
        "SELECT id FROM users WHERE role = 'developer' ORDER BY id LIMIT 1"
    ).fetchone()
    if developer:
        socketio.emit(
            "helper-request:new",
            {
                "id": cursor.lastrowid,
                "helper_name": helper["username"],
                "target_name": target["username"],
            },
            to=f"user_{developer['id']}",
        )
    return jsonify(ok=True, target_name=target["username"]), 201


@app.get("/api/admin/message-requests")
@require_admin
def admin_message_requests():
    rows = get_db().execute(
        """SELECT r.*, helper.username helper_name, target.username target_name
           FROM helper_message_requests r
           JOIN users helper ON helper.id = r.helper_id
           JOIN users target ON target.id = r.target_id
           ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, r.id DESC
           LIMIT 100"""
    ).fetchall()
    return jsonify(requests=[dict(row) for row in rows])


@app.post("/api/admin/message-requests/<int:request_id>/<decision>")
@require_admin
def decide_helper_message_request(request_id, decision):
    if decision not in {"approve", "reject"}:
        return jsonify(error="القرار غير صالح"), 400
    row = get_db().execute(
        "SELECT * FROM helper_message_requests WHERE id = ? AND status = 'pending'",
        (request_id,),
    ).fetchone()
    if row is None:
        return jsonify(error="الطلب غير موجود أو تمت مراجعته"), 404
    status = "approved" if decision == "approve" else "rejected"
    developer = actor_user()
    get_db().execute(
        """UPDATE helper_message_requests
           SET status = ?, reviewed_at = ?, reviewed_by = ? WHERE id = ?""",
        (status, now(), developer["id"], request_id),
    )
    audit(f"helper_request_{status}", row["target_id"], f"request={request_id}")
    get_db().commit()
    socketio.emit(
        "helper-request:reviewed",
        {"request_id": request_id, "status": status},
        to=f"user_{row['helper_id']}",
    )
    return jsonify(ok=True, status=status)


@app.get("/api/posts")
@require_auth
def list_posts():
    rows = get_db().execute(
        """SELECT p.*, u.username, u.role, u.avatar_name
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE u.is_banned = 0 ORDER BY p.id DESC LIMIT 100"""
    ).fetchall()
    posts = []
    for row in rows:
        item = dict(row)
        avatar_name = item.pop("avatar_name", None)
        if avatar_name:
            item["avatar_url"] = f"/api/avatars/{avatar_name}"
        posts.append(item)
    return jsonify(posts=posts)


@app.post("/api/posts")
@require_auth
def create_post():
    if current_user()["role"] == "helper":
        return jsonify(error="حساب روحي RR مخصص للرسائل فقط"), 403
    image = request.files.get("image")
    caption = str(request.form.get("caption", "")).strip()
    filter_name = str(request.form.get("filter", "none"))
    allowed_filters = {"none", "warm", "mono", "bright", "rose"}
    if image is None or image.mimetype not in ALLOWED_IMAGE_TYPES:
        return jsonify(error="اختر صورة JPG أو PNG أو WebP"), 400
    if len(caption) > 280 or filter_name not in allowed_filters:
        return jsonify(error="بيانات الصورة غير صالحة"), 400
    suffix = ALLOWED_IMAGE_TYPES[image.mimetype]
    image_name = secure_filename(f"{uuid.uuid4().hex}{suffix}")
    image.save(UPLOAD_FOLDER / image_name)
    user = current_user()
    cursor = get_db().execute(
        """INSERT INTO posts (user_id, image_name, caption, filter_name, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (user["id"], image_name, caption, filter_name, now()),
    )
    get_db().commit()
    socketio.emit("post:new", {"id": cursor.lastrowid})
    return jsonify(ok=True, id=cursor.lastrowid), 201


@app.get("/api/uploads/<path:filename>")
@require_auth
def uploaded_image(filename):
    return send_from_directory(UPLOAD_FOLDER, secure_filename(filename), max_age=3600)


@app.delete("/api/posts/<int:post_id>")
@require_auth
def delete_post(post_id):
    post = get_db().execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post is None:
        return jsonify(error="الصورة غير موجودة"), 404
    user = current_user()
    actor = actor_user()
    if post["user_id"] != user["id"] and actor["role"] != "developer":
        return jsonify(error="لا تملك صلاحية حذف الصورة"), 403
    get_db().execute("DELETE FROM posts WHERE id = ?", (post_id,))
    if actor["role"] == "developer" and post["user_id"] != user["id"]:
        audit("delete_post", post["user_id"], f"post={post_id}")
    get_db().commit()
    try:
        (UPLOAD_FOLDER / post["image_name"]).unlink(missing_ok=True)
    except OSError:
        pass
    return jsonify(ok=True)


@socketio.on("connect")
def socket_connect():
    user = current_user()
    if user is None or user["is_banned"]:
        return False
    user_id = user["id"]
    join_room(f"user_{user_id}")
    connected_users[user_id] = connected_users.get(user_id, 0) + 1
    get_db().execute("UPDATE users SET last_seen = ? WHERE id = ?", (now(), user_id))
    get_db().commit()
    emit("presence:update", {"user_id": user_id, "online": True}, broadcast=True)


@socketio.on("disconnect")
def socket_disconnect():
    user = current_user()
    if user is None:
        return
    user_id = user["id"]
    connected_users[user_id] = max(0, connected_users.get(user_id, 1) - 1)
    if connected_users[user_id] == 0:
        connected_users.pop(user_id, None)
        get_db().execute("UPDATE users SET last_seen = ? WHERE id = ?", (now(), user_id))
        get_db().commit()
        socketio.emit("presence:update", {"user_id": user_id, "online": False})


@socketio.on("typing")
def socket_typing(data):
    user = current_user()
    if user is None or user["is_banned"]:
        return
    recipient_id = data.get("recipient_id") if isinstance(data, dict) else None
    if not isinstance(recipient_id, int):
        return
    emit(
        "typing:update",
        {"user_id": user["id"], "typing": bool(data.get("typing"))},
        to=f"user_{recipient_id}",
    )


def relay_call_event(event_name, data):
    user = current_user()
    if (
        user is None
        or user["is_banned"]
        or user["role"] == "helper"
        or not isinstance(data, dict)
    ):
        return
    recipient_id = data.get("recipient_id")
    if not isinstance(recipient_id, int) or recipient_id == user["id"]:
        return
    recipient = get_db().execute(
        "SELECT id FROM users WHERE id = ? AND is_banned = 0", (recipient_id,)
    ).fetchone()
    if recipient is None or block_exists(get_db(), user["id"], recipient_id):
        return
    payload = {key: value for key, value in data.items() if key != "recipient_id"}
    payload.update(user_id=user["id"], username=user["username"])
    emit(event_name, payload, to=f"user_{recipient_id}")


@socketio.on("call:offer")
def call_offer(data):
    relay_call_event("call:offer", data)


@socketio.on("call:answer")
def call_answer(data):
    relay_call_event("call:answer", data)


@socketio.on("call:ice")
def call_ice(data):
    relay_call_event("call:ice", data)


@socketio.on("call:end")
def call_end(data):
    relay_call_event("call:end", data)


@socketio.on("call:decline")
def call_decline(data):
    relay_call_event("call:decline", data)


restore_state(DATABASE, UPLOAD_FOLDER)
init_db()

from social_games import register_social_games

register_social_games(
    app=app,
    socketio=socketio,
    get_db=get_db,
    current_user=current_user,
    require_auth=require_auth,
    now=now,
    database_path=DATABASE,
    upload_root=UPLOAD_FOLDER,
    update_streak=update_streak,
)
start_state_sync(DATABASE, UPLOAD_FOLDER)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=os.environ.get("RR_DEBUG") == "1",
        allow_unsafe_werkzeug=True,
    )
