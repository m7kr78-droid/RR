import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request, session
from flask_socketio import SocketIO, emit, join_room
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("RR_DATABASE", BASE_DIR / "rr.db"))

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("RR_SECRET_KEY", secrets.token_hex(32)),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RR_SECURE_COOKIES") == "1",
    MAX_CONTENT_LENGTH=64 * 1024,
)
socketio = SocketIO(app, cors_allowed_origins=[], async_mode="threading")

connected_users: dict[int, int] = {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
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
        """
    )
    existing = db.execute(
        "SELECT id FROM users WHERE username = ? COLLATE NOCASE", ("RR",)
    ).fetchone()
    if existing is None:
        timestamp = now()
        db.execute(
            """INSERT INTO users
               (username, password_hash, is_admin, created_at, last_seen, registration_ip)
               VALUES (?, ?, 1, ?, ?, ?)""",
            (
                "RR",
                generate_password_hash("i love you R", method="scrypt"),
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


def user_payload(user, include_private=False):
    payload = {
        "id": user["id"],
        "username": user["username"],
        "is_admin": bool(user["is_admin"]),
        "online": connected_users.get(user["id"], 0) > 0,
        "last_seen": user["last_seen"],
    }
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
        if not current_user()["is_admin"]:
            return jsonify(error="هذه الصفحة للمطوّر فقط"), 403
        return view(*args, **kwargs)

    return wrapped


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
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'self'; "
        "connect-src 'self' ws: wss:; img-src 'self' data:"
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
    return jsonify(user=user_payload(user, include_private=True), csrf_token=session["csrf_token"])


@app.get("/api/users")
@require_auth
def users():
    me_id = current_user()["id"]
    rows = get_db().execute(
        """
        SELECT u.*,
          EXISTS(SELECT 1 FROM blocks b WHERE b.blocker_id = ? AND b.blocked_id = u.id) blocked,
          EXISTS(SELECT 1 FROM mutes m WHERE m.user_id = ? AND m.muted_id = u.id) muted,
          (SELECT COUNT(*) FROM messages msg
           WHERE msg.sender_id = u.id AND msg.recipient_id = ? AND msg.is_read = 0) unread
        FROM users u
        WHERE u.id != ? AND u.is_banned = 0
        ORDER BY u.is_admin DESC, u.username COLLATE NOCASE
        """,
        (me_id, me_id, me_id, me_id),
    ).fetchall()
    result = []
    for row in rows:
        item = user_payload(row)
        item.update(blocked=bool(row["blocked"]), muted=bool(row["muted"]), unread=row["unread"])
        result.append(item)
    return jsonify(users=result)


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
        SELECT m.*, u.username sender_name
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
    return jsonify(messages=[dict(row) for row in rows])


def block_exists(db, first_id, second_id):
    return db.execute(
        """SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)""",
        (first_id, second_id, second_id, first_id),
    ).fetchone() is not None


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

    cursor = db.execute(
        """INSERT INTO messages
           (sender_id, recipient_id, body, is_developer, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (sender["id"], recipient_id, body, int(sender["is_admin"]), now()),
    )
    db.commit()
    message = db.execute(
        """SELECT m.*, u.username sender_name FROM messages m
           JOIN users u ON u.id = m.sender_id WHERE m.id = ?""",
        (cursor.lastrowid,),
    ).fetchone()
    payload = dict(message)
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
@require_admin
def admin_users():
    rows = get_db().execute(
        "SELECT * FROM users ORDER BY created_at DESC"
    ).fetchall()
    return jsonify(users=[user_payload(row, include_private=True) for row in rows])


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
    db.commit()
    socketio.emit(
        "account:updated",
        {"action": action, "enabled": bool(value)},
        to=f"user_{user_id}",
    )
    return jsonify(ok=True, enabled=bool(value))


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


init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    socketio.run(
        app,
        host="0.0.0.0",
        port=port,
        debug=os.environ.get("RR_DEBUG") == "1",
        allow_unsafe_werkzeug=True,
    )
