import logging
import os
from datetime import timedelta

from flask import Flask, g, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

import db as dbm
from auth import ROLE_LABEL, bp as auth_bp, csrf_protect, csrf_token, has_role, load_user
from config import Config
from routes_admin import admin_bp, files_bp, sync_bp
from routes_review import atasan_bp, kasir_bp
from routes_sales import bp as sales_bp
from util import CATEGORIES, initials, rupiah, tgl

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s [%(threadName)s] %(message)s")
log = logging.getLogger("pvs")


def create_app():
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config.update(
        SECRET_KEY=Config.SECRET_KEY,
        MAX_CONTENT_LENGTH=Config.MAX_UPLOAD_MB * 1024 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(days=Config.SESSION_DAYS),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=Config.COOKIE_SECURE,
        SESSION_COOKIE_NAME="pvs",
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=7),
    )
    app.json.sort_keys = False
    app.json.ensure_ascii = False
    app.teardown_appcontext(dbm.close)
    app.before_request(load_user)
    app.before_request(csrf_protect)

    for bp in (auth_bp, sales_bp, atasan_bp, kasir_bp, admin_bp, sync_bp, files_bp):
        app.register_blueprint(bp)

    asset_v = str(int(os.path.getmtime(__file__)))

    @app.context_processor
    def inject():
        return {
            "me": g.get("user"),
            "csrf": csrf_token() if g.get("user") else "",
            "has_role": has_role,
            "role_label": ROLE_LABEL,
            "categories": CATEGORIES,
            "v": asset_v,
            "initials": initials,
            "use_atasan": Config.USE_ATASAN,
        }

    app.add_template_filter(rupiah, "rupiah")
    app.add_template_filter(tgl, "tgl")
    app.add_template_filter(initials, "initials")

    @app.get("/favicon.ico")
    def favicon():
        return app.send_static_file("img/favicon.ico")

    @app.get("/apple-touch-icon.png")
    def apple_icon():
        return app.send_static_file("img/apple-touch-icon.png")

    @app.get("/health")
    def health():
        try:
            dbm.db().one("SELECT 1 AS ok")
            return jsonify(status="ok")
        except Exception as e:
            log.error("health db error: %s", e)
            return jsonify(status="db_error"), 503

    def _err(code, title, msg):
        if request.path.startswith("/api/"):
            return jsonify(error=msg), code
        return render_template("error.html", title=title, msg=msg), code

    @app.errorhandler(403)
    def e403(_):
        return _err(403, "Tidak ada akses", "Halaman ini bukan untuk akunmu.")

    @app.errorhandler(404)
    def e404(_):
        return _err(404, "Tidak ditemukan", "Halaman atau data tidak ada.")

    @app.errorhandler(413)
    def e413(_):
        return _err(413, "File terlalu besar", f"Maksimal {Config.MAX_UPLOAD_MB} MB per foto.")

    @app.errorhandler(500)
    def e500(e):
        log.exception("500 on %s %s", request.method, request.path)
        return _err(500, "Terjadi kendala", "Coba lagi beberapa saat.")

    @app.errorhandler(Exception)
    def eall(e):
        from werkzeug.exceptions import HTTPException

        if isinstance(e, HTTPException):
            return _err(e.code or 500, "Terjadi kendala", "Coba lagi beberapa saat.")
        log.exception("unhandled on %s %s", request.method, request.path)
        return _err(500, "Terjadi kendala", "Coba lagi beberapa saat.")

    try:
        os.makedirs(Config.UPLOAD_DIR, exist_ok=True)
        dbm.ensure_schema()
    except Exception:
        log.exception("startup init failed, will retry on next start")
    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False, threaded=True)