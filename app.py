import logging
import os

from flask import Flask, abort, jsonify, render_template

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("pvsales")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev")

MENU = [
    {"slug": "klaim", "title": "PV Klaim", "icon": "receipt"},
    {"slug": "kasbon", "title": "Kasbon", "icon": "wallet"},
    {"slug": "pj-kasbon", "title": "PJ Kasbon", "icon": "check"},
]
MENU_BY_SLUG = {m["slug"]: m for m in MENU}


@app.get("/")
def index():
    return render_template("index.html", menu=MENU)


@app.get("/<slug>")
def form(slug):
    item = MENU_BY_SLUG.get(slug)
    if not item:
        abort(404)
    return render_template("soon.html", item=item)


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.errorhandler(404)
def not_found(_):
    return render_template("soon.html", item=None), 404


@app.errorhandler(Exception)
def server_error(e):
    log.exception("unhandled error: %s", e)
    return render_template("soon.html", item=None, error=True), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5090)), debug=False)
