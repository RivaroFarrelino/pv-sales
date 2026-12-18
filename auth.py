import logging
import secrets
from datetime import timedelta
from functools import wraps

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from db import db
from util import audit, now

log = logging.getLogger("pvs.auth")
bp = Blueprint("auth", __name__)

ROLE_LABEL = {"sales": "Sales", "atasan": "Atasan", "kasir": "Kasir", "super": "Super"} if Config.USE_ATASAN else {"super": "Super", "kasir": "Kasir", "sales": "Sales"}


def hash_pin(pin):
    return generate_password_hash(pin, method="pbkdf2:sha256:120000")


def seed_admin(d):
    r = d.one("SELECT COUNT(*) AS n FROM users")
    if r["n"] == 0 and Config.ADMIN_PIN:
        d.insert(
            "INSERT INTO users (username, pin_hash, name, role, must_change_pin) VALUES (%s,%s,%s,'super',0)",
            (Config.ADMIN_USERNAME.lower(), hash_pin(Config.ADMIN_PIN), "Administrator"),
        )
        log.info("seeded admin user %s", Config.ADMIN_USERNAME)


def is_api():
    return request.path.startswith("/api/")


def load_user():
    g.user = None
    if request.endpoint in (None, "static", "health"):
        return
    uid = session.get("uid")
    if not uid:
        return
    u = db().one("SELECT * FROM users WHERE id=%s AND active=1", (uid,))
    if not u or u.get("pin_hash", "")[-12:] != session.get("pv"):
        session.clear()
        return
    g.user = u


def csrf_token():
    t = session.get("csrf")
    if not t:
        t = secrets.token_urlsafe(24)
        session["csrf"] = t
    return t


def csrf_protect():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.path.startswith("/api/sync/"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf")
    if not sent or sent != session.get("csrf"):
        if is_api():
            return jsonify(error="Sesi berakhir, muat ulang halaman."), 403
        abort(403)


def has_role(*roles):
    u = g.get("user")
    return bool(u) and (u["role"] == "super" or u["role"] in roles)


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not g.get("user"):
            if is_api():
                return jsonify(error="Silakan masuk lagi."), 401
            return redirect(url_for("auth.login", next=request.full_path if request.query_string else request.path))
        if g.user["must_change_pin"] and request.endpoint not in ("auth.change_pin", "auth.logout"):
            if is_api():
                return jsonify(error="Ganti PIN dulu."), 403
            return redirect(url_for("auth.change_pin"))
        return fn(*a, **kw)

    return wrapper


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapper(*a, **kw):
            if not has_role(*roles):
                if is_api():
                    return jsonify(error="Akses tidak diizinkan."), 403
                abort(403)
            return fn(*a, **kw)

        return wrapper

    return deco


def _start_session(u):
    session.clear()
    session.permanent = True
    session["uid"] = u["id"]
    session["pv"] = u["pin_hash"][-12:]
    csrf_token()


def home_for(u):
    if u["role"] == "kasir":
        return url_for("kasir.index")
    if u["role"] == "atasan" and Config.USE_ATASAN:
        return url_for("atasan.index")
    if u["role"] == "super":
        return url_for("kasir.index")
    return url_for("sales.home")


@bp.route("/masuk", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(home_for(g.user))
    error = None
    username = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        pin = request.form.get("pin") or ""
        d = db()
        u = d.one("SELECT * FROM users WHERE username=%s", (username,))
        t = now()
        if u and u["locked_until"] and u["locked_until"] > t:
            mins = max(1, int((u["locked_until"] - t).total_seconds() // 60) + 1)
            error = f"Terlalu banyak percobaan. Coba lagi {mins} menit lagi."
        elif not u or not u["active"] or not check_password_hash(u["pin_hash"], pin):
            if u:
                fails = u["failed_logins"] + 1
                lock = t + timedelta(minutes=10) if fails >= 5 else None
                d.run("UPDATE users SET failed_logins=%s, locked_until=%s WHERE id=%s", (0 if lock else fails, lock, u["id"]))
            log.info("login failed username=%s ip=%s", username, request.remote_addr)
            error = "Username atau PIN salah."
        else:
            d.run("UPDATE users SET failed_logins=0, locked_until=NULL, last_login=%s WHERE id=%s", (t, u["id"]))
            _start_session(u)
            audit(d, u["id"], "login", "user", u["id"], {"ip": request.remote_addr})
            nxt = request.args.get("next") or ""
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = home_for(u)
            return redirect(nxt)
    return render_template("login.html", error=error, username=username, csrf=csrf_token())


@bp.route("/keluar", methods=["POST", "GET"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/akun/pin", methods=["GET", "POST"])
@login_required
def change_pin():
    error = None
    if request.method == "POST":
        old = request.form.get("old") or ""
        new = request.form.get("new") or ""
        rep = request.form.get("rep") or ""
        if not g.user["must_change_pin"] and not check_password_hash(g.user["pin_hash"], old):
            error = "PIN lama salah."
        elif len(new) < 6:
            error = "PIN baru minimal 6 karakter."
        elif new != rep:
            error = "Konfirmasi PIN tidak sama."
        elif check_password_hash(g.user["pin_hash"], new):
            error = "PIN baru harus beda dari PIN lama."
        else:
            h = hash_pin(new)
            db().run("UPDATE users SET pin_hash=%s, must_change_pin=0 WHERE id=%s", (h, g.user["id"]))
            audit(db(), g.user["id"], "change_pin", "user", g.user["id"])
            u = dict(g.user, pin_hash=h)
            _start_session(u)
            return redirect(home_for(u) + "?ok=pin")
    return render_template("pin.html", error=error, first=bool(g.user["must_change_pin"]))


@bp.route("/akun")
@login_required
def account():
    from services.claims import resolve_rekening

    rek = resolve_rekening(db(), g.user)
    atasan = None
    if g.user["atasan_id"]:
        atasan = db().one("SELECT name FROM users WHERE id=%s", (g.user["atasan_id"],))
    return render_template("account.html", rek=rek, atasan=atasan, role_label=ROLE_LABEL)