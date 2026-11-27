"""Login system: student and teacher accounts (SQLite + hashed passwords + CSRF protection)."""
import os
import re
import secrets
import sqlite3
import time
from functools import wraps

from flask import (abort, flash, g, redirect, render_template, request, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DATA_DIR") or os.path.join(BASE, "data")   # set DATA_DIR to a persistent disk on a server
DB_PATH = os.path.join(DATA, "users.db")
CODE_PATH = os.path.join(DATA, "teacher_code.txt")
KEY_PATH = os.path.join(DATA, "secret.key")

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,30}$")
MIN_PASSWORD = 8
MAX_FAILS, LOCK_SECONDS = 5, 300
_fails = {}          # (ip, username) -> [count, first_failure_time]


# ------------------------------------------------------------------ storage
def get_secret_key():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    os.makedirs(DATA, exist_ok=True)
    if not os.path.exists(KEY_PATH):
        with open(KEY_PATH, "w") as fh:
            fh.write(secrets.token_hex(32))
    with open(KEY_PATH) as fh:
        return fh.read().strip()


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


def init_db():
    os.makedirs(DATA, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('student','teacher')),
        password_hash TEXT NOT NULL,
        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    con.commit()
    con.close()
    if not os.path.exists(CODE_PATH):
        new_teacher_code()


def new_teacher_code():
    code = secrets.token_hex(4).upper()
    with open(CODE_PATH, "w") as fh:
        fh.write(code)
    return code


def teacher_code():
    if os.environ.get("TEACHER_CODE"):
        return os.environ["TEACHER_CODE"].strip().upper()
    with open(CODE_PATH) as fh:
        return fh.read().strip()


# --------------------------------------------------------------- decorators
def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if g.user is None:
            return redirect(url_for("login", next=request.full_path if request.method == "GET" else None))
        return fn(*a, **kw)
    return wrapper


def teacher_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if g.user is None:
            return redirect(url_for("login"))
        if g.user["role"] != "teacher":
            abort(403)
        return fn(*a, **kw)
    return wrapper


def safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target.rstrip("?")
    return url_for("index")


# -------------------------------------------------------------------- setup
def init_auth(app):
    app.secret_key = get_secret_key()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=60 * 60 * 12)
    init_db()

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            row = db().execute("SELECT id, username, name, role FROM users WHERE id=?", (uid,)).fetchone()
            if row:
                g.user = row
            else:
                session.clear()

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            token = session.get("csrf")
            sent = request.form.get("csrf_token", "")
            if not token or not secrets.compare_digest(token, sent):
                abort(400, "Your session expired. Go back, refresh the page and try again.")

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.after_request
    def no_cache(resp):
        if g.get("user") is not None:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.context_processor
    def inject():
        def csrf():
            if "csrf" not in session:
                session["csrf"] = secrets.token_urlsafe(24)
            return Markup(f'<input type="hidden" name="csrf_token" value="{session["csrf"]}">')
        return dict(csrf=csrf, current_user=g.get("user"))

    # ------------------------------------------------------------ routes
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            key = (request.remote_addr, username)
            rec = _fails.get(key)
            if rec and rec[0] >= MAX_FAILS and time.time() - rec[1] < LOCK_SECONDS:
                flash("Too many failed attempts. Please wait 5 minutes and try again.")
                return render_template("login.html"), 429
            row = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if row and check_password_hash(row["password_hash"], password):
                _fails.pop(key, None)
                session.clear()
                session.permanent = True
                session["uid"] = row["id"]
                session["csrf"] = secrets.token_urlsafe(24)
                return redirect(safe_next(request.args.get("next")))
            if not rec or time.time() - rec[1] >= LOCK_SECONDS:
                _fails[key] = [1, time.time()]
            else:
                rec[0] += 1
            flash("Incorrect username or password.")
            return render_template("login.html"), 401
        if g.user:
            return redirect(url_for("index"))
        return render_template("login.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            role = request.form.get("role", "student")
            name = request.form.get("name", "").strip()
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")
            error = None
            if role not in ("student", "teacher"):
                error = "Choose student or teacher."
            elif not name or len(name) > 60:
                error = "Please enter your name (up to 60 characters)."
            elif not USERNAME_RE.match(username):
                error = "Username must be 3–30 characters: lowercase letters, digits, dot, dash or underscore."
            elif len(password) < MIN_PASSWORD:
                error = f"Password must be at least {MIN_PASSWORD} characters."
            elif password != confirm:
                error = "Passwords do not match."
            elif role == "teacher" and not secrets.compare_digest(
                    request.form.get("code", "").strip().upper(), teacher_code()):
                error = "Invalid teacher code. Ask the school administrator or see the code printed in the terminal."
            if error:
                flash(error)
                return render_template("register.html", form=request.form), 400
            try:
                db().execute("INSERT INTO users (username, name, role, password_hash) VALUES (?,?,?,?)",
                             (username, name, role, generate_password_hash(password)))
                db().commit()
            except sqlite3.IntegrityError:
                flash("That username is already taken.")
                return render_template("register.html", form=request.form), 400
            flash("Account created. Please log in.")
            return redirect(url_for("login"))
        return render_template("register.html", form={})

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/users")
    @teacher_required
    def users():
        rows = db().execute("SELECT id, username, name, role, created FROM users ORDER BY role, name").fetchall()
        return render_template("users.html", rows=rows, code=teacher_code())

    @app.route("/users/<int:uid>/reset", methods=["POST"])
    @teacher_required
    def reset_password(uid):
        pw = request.form.get("password", "")
        if len(pw) < MIN_PASSWORD:
            flash(f"New password must be at least {MIN_PASSWORD} characters.")
        else:
            db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), uid))
            db().commit()
            flash("Password updated.")
        return redirect(url_for("users"))

    @app.route("/users/<int:uid>/delete", methods=["POST"])
    @teacher_required
    def delete_user(uid):
        if uid == g.user["id"]:
            flash("You cannot delete your own account.")
        else:
            db().execute("DELETE FROM users WHERE id=?", (uid,))
            db().commit()
            flash("Account deleted.")
        return redirect(url_for("users"))

    @app.route("/users/code", methods=["POST"])
    @teacher_required
    def regenerate_code():
        new_teacher_code()
        flash("New teacher code generated.")
        return redirect(url_for("users"))

    if not os.environ.get("WERKZEUG_RUN_MAIN"):
        print(f"\n  Teacher sign-up code: {teacher_code()}  (also saved in data/teacher_code.txt)\n")
