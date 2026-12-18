import logging
import secrets

from flask import Blueprint, abort, g, jsonify, render_template, request, send_file

from auth import ROLE_LABEL, hash_pin, login_required, roles_required
from config import Config
from db import db
from services.claims import can_view
from services.storage import path_for
from util import audit, now, plain, verify_receipt_sig

log = logging.getLogger("pvs.admin")
admin_bp = Blueprint("admin", __name__)
sync_bp = Blueprint("sync", __name__)
files_bp = Blueprint("files", __name__)

USER_FIELDS = ("username", "name", "role", "atasan_id", "sales_code", "default_brand", "default_dept", "bank_name", "bank_account", "bank_holder", "active")


def _users(d):
    return d.all(
        "SELECT u.id, u.username, u.name, u.role, u.atasan_id, a.name AS atasan_name, u.sales_code, u.default_brand, u.default_dept, "
        "u.bank_name, u.bank_account, u.bank_holder, u.active, u.last_login, u.must_change_pin, "
        "mr.bank_name AS sync_bank_name, mr.bank_account AS sync_bank_account, mr.bank_holder AS sync_bank_holder "
        "FROM users u LEFT JOIN users a ON a.id=u.atasan_id LEFT JOIN master_rekening mr ON mr.sales_code=u.sales_code ORDER BY u.active DESC, u.name"
    )


@admin_bp.route("/admin/pengguna")
@roles_required("super")
def users_page():
    d = db()
    return render_template(
        "admin/users_admin.html",
        users=plain(_users(d)),
        brands=d.all("SELECT code, name FROM master_brand WHERE active=1 ORDER BY code"),
        depts=d.all("SELECT code, name FROM master_dept WHERE active=1 ORDER BY code"),
        roles=ROLE_LABEL,
    )


def _clean_user(body, creating):
    out = {}
    for f in USER_FIELDS:
        if f not in body:
            continue
        v = body.get(f)
        if f == "active":
            out[f] = 1 if v in (True, 1, "1", "true") else 0
        elif f == "atasan_id":
            out[f] = int(v) if str(v or "").isdigit() else None
        else:
            v = (str(v) if v is not None else "").strip()
            out[f] = v or None
    if "username" in out:
        out["username"] = (out["username"] or "").lower()
        if not out["username"] or not out["username"].replace(".", "").replace("_", "").isalnum():
            raise ValueError("Username hanya huruf, angka, titik atau garis bawah.")
    if creating and not out.get("name"):
        raise ValueError("Nama wajib diisi.")
    if "role" in out and out["role"] not in ROLE_LABEL:
        raise ValueError("Role tidak valid.")
    return out


@admin_bp.post("/api/admin/users")
@roles_required("super")
def create_user():
    d = db()
    try:
        data = _clean_user(request.get_json(silent=True) or {}, True)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if not data.get("username"):
        return jsonify(error="Username wajib diisi."), 400
    if d.one("SELECT 1 AS x FROM users WHERE username=%s", (data["username"],)):
        return jsonify(error="Username sudah dipakai."), 409
    pin = f"{secrets.randbelow(1000000):06d}"
    data.setdefault("role", "sales")
    cols = list(data.keys()) + ["pin_hash", "must_change_pin"]
    vals = list(data.values()) + [hash_pin(pin), 1]
    uid = d.insert(f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", vals)
    audit(d, g.user["id"], "user_create", "user", uid, {"username": data["username"], "role": data["role"]})
    return jsonify(ok=True, pin=pin, users=plain(_users(d)))


@admin_bp.patch("/api/admin/users/<int:uid>")
@roles_required("super")
def update_user(uid):
    d = db()
    try:
        data = _clean_user(request.get_json(silent=True) or {}, False)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    if data.get("atasan_id") == uid:
        return jsonify(error="Atasan tidak boleh diri sendiri."), 400
    if uid == g.user["id"] and (data.get("active") == 0 or (data.get("role") and data["role"] != "super")):
        return jsonify(error="Tidak bisa menonaktifkan atau menurunkan akun sendiri."), 400
    if "username" in data and d.one("SELECT 1 AS x FROM users WHERE username=%s AND id<>%s", (data["username"], uid)):
        return jsonify(error="Username sudah dipakai."), 409
    if data:
        d.run(f"UPDATE users SET {', '.join(f'{k}=%s' for k in data)} WHERE id=%s", list(data.values()) + [uid])
    audit(d, g.user["id"], "user_update", "user", uid, data)
    return jsonify(ok=True, users=plain(_users(d)))


@admin_bp.post("/api/admin/users/<int:uid>/reset-pin")
@roles_required("super")
def reset_pin(uid):
    d = db()
    pin = f"{secrets.randbelow(1000000):06d}"
    n = d.run("UPDATE users SET pin_hash=%s, must_change_pin=1, failed_logins=0, locked_until=NULL WHERE id=%s", (hash_pin(pin), uid))
    if not n:
        return jsonify(error="Pengguna tidak ditemukan."), 404
    audit(d, g.user["id"], "user_reset_pin", "user", uid)
    return jsonify(ok=True, pin=pin)


@admin_bp.route("/admin/master")
@roles_required("super")
def master_page():
    d = db()
    stats = {}
    for ent, table in (("brands", "master_brand"), ("projects", "master_project"), ("depts", "master_dept"), ("rekening", "master_rekening")):
        active_sql = "SUM(active=1)" if table != "master_rekening" else "COUNT(*)"
        stats[ent] = d.one(f"SELECT COUNT(*) AS n, {active_sql} AS active, MAX(synced_at) AS last FROM {table}")
    return render_template("admin/master_admin.html", stats=plain(stats), sync_ready=bool(Config.SYNC_TOKEN))


@admin_bp.get("/api/admin/master/<entity>")
@roles_required("super")
def master_list(entity):
    table = {"brands": "master_brand", "projects": "master_project", "depts": "master_dept"}.get(entity)
    if not table:
        abort(404)
    q = (request.args.get("q") or "").strip()
    sql = f"SELECT code, name, active, synced_at FROM {table}"
    args = []
    if q:
        sql += " WHERE code LIKE %s OR name LIKE %s"
        args = [f"%{q}%", f"%{q}%"]
    return jsonify(items=plain(db().all(sql + " ORDER BY active DESC, code LIMIT 100", args)))


SYNC = {
    "brands": ("master_brand", ("code", "name", "active"), "code"),
    "projects": ("master_project", ("code", "name", "brand_code", "active"), "code"),
    "depts": ("master_dept", ("code", "name", "active"), "code"),
    "rekening": ("master_rekening", ("sales_code", "bank_name", "bank_account", "bank_holder"), "sales_code"),
}


def _sync_auth():
    tok = request.headers.get("X-Sync-Token", "")
    return bool(Config.SYNC_TOKEN) and secrets.compare_digest(tok, Config.SYNC_TOKEN)


@sync_bp.post("/api/sync/<entity>")
def sync_upsert(entity):
    if not _sync_auth():
        return jsonify(ok=False, error="unauthorized"), 401
    spec = SYNC.get(entity)
    if not spec:
        return jsonify(ok=False, error="unknown entity"), 404
    table, cols, key = spec
    body = request.get_json(silent=True) or {}
    run_id = str(body.get("run_id") or "")[:40]
    rows = body.get("rows") or []
    if not run_id or not isinstance(rows, list):
        return jsonify(ok=False, error="run_id and rows required"), 400
    if len(rows) > 5000:
        return jsonify(ok=False, error="max 5000 rows per batch"), 413
    t = now()
    vals = []
    for r in rows:
        k = str(r.get(key) or "").strip()
        if not k:
            continue
        rec = []
        for c in cols:
            v = r.get(c)
            if c == "active":
                v = 0 if v is not None and str(v).strip().lower() in ("0", "false", "no") else 1
            else:
                v = (str(v).strip() if v is not None else "") or None
            rec.append(v)
        vals.append(tuple(rec) + (run_id, t))
    all_cols = list(cols) + ["run_id", "synced_at"]
    upd = ", ".join(f"{c}=VALUES({c})" for c in all_cols if c != key)
    d = db()
    n = d.many(
        f"INSERT INTO {table} ({', '.join(all_cols)}) VALUES ({', '.join(['%s'] * len(all_cols))}) ON DUPLICATE KEY UPDATE {upd}",
        vals,
    )
    d.run(
        "INSERT INTO sync_runs (entity, run_id, rows_in) VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE rows_in=rows_in+VALUES(rows_in)",
        (entity, run_id, len(vals)),
    )
    log.info("sync %s run=%s rows=%s affected=%s", entity, run_id, len(vals), n)
    return jsonify(ok=True, received=len(rows), upserted=len(vals))


@sync_bp.post("/api/sync/<entity>/finish")
def sync_finish(entity):
    if not _sync_auth():
        return jsonify(ok=False, error="unauthorized"), 401
    spec = SYNC.get(entity)
    if not spec:
        return jsonify(ok=False, error="unknown entity"), 404
    table, cols, key = spec
    run_id = str((request.get_json(silent=True) or {}).get("run_id") or "")[:40]
    d = db()
    run = d.one("SELECT * FROM sync_runs WHERE entity=%s AND run_id=%s", (entity, run_id))
    if not run or run["rows_in"] == 0:
        return jsonify(ok=False, error="run has no rows, skipped deactivation"), 409
    deact = 0
    if "active" in cols:
        deact = d.run(f"UPDATE {table} SET active=0 WHERE (run_id IS NULL OR run_id<>%s) AND active=1", (run_id,))
    d.run("UPDATE sync_runs SET finished_at=%s, deactivated=%s WHERE id=%s", (now(), deact, run["id"]))
    log.info("sync finish %s run=%s deactivated=%s", entity, run_id, deact)
    return jsonify(ok=True, rows=run["rows_in"], deactivated=deact)


@files_bp.route("/f/<int:rid>")
@login_required
def receipt_file(rid):
    d = db()
    r = d.one("SELECT r.file_name, c.* FROM receipts r JOIN claims c ON c.id=r.claim_id WHERE r.id=%s", (rid,))
    if not r or not can_view(r, g.user):
        abort(404)
    try:
        resp = send_file(path_for(r["file_name"], thumb=request.args.get("t") == "1"), mimetype="image/jpeg", max_age=86400)
    except FileNotFoundError:
        abort(404)
    resp.headers["Cache-Control"] = "private, max-age=86400, immutable"
    return resp


@files_bp.route("/public/r/<int:rid>")
def public_receipt(rid):
    if not verify_receipt_sig(rid, request.args.get("e"), request.args.get("s")):
        abort(404)
    r = db().one("SELECT file_name FROM receipts WHERE id=%s", (rid,))
    if not r:
        abort(404)
    try:
        return send_file(path_for(r["file_name"]), mimetype="image/jpeg", max_age=3600, download_name=f"struk-{rid}.jpg")
    except FileNotFoundError:
        abort(404)